"""拆书实验室 · 逆向设定集（Story Bible）L4 端点（SB-M3；正典=《musespiral-百万级长篇逆向设定集
详细设计-2026-12-12》§3.2.3 / §4.2 / §5.2）。

三端点（GET +1 / POST +2；``TASKS`` / ``KINDS`` 零新增——三键与 job kind 归 SB-M0/SB-M2）：

  GET  /api/deconstruct/bible?book_hash=&section=…  → overview（manifest + 体检卡 + 六栏索引）/
       resolution（消歧表原文）· card（单卡 YAML）· matrix（``PlotMatrixInput`` 同构——前端零改造
       复用 ``openPlotMatrix``，设计 C1/出口 B）
  POST /api/deconstruct/bible/resolve  {confirm, book_hash, yaml?, resume?}  → 消歧表校正落盘
       （``.bak.<ts>`` + 原子写）与/或 ``resume: true`` 续跑 Phase 3/4（Phase 1/2 零重跑，§3.2.3）
  POST /api/deconstruct/bible/adopt    {confirm, book_hash, items?}  → 勾选设定卡幂等入 ``#material``
       （``bible://`` URI；未确认前对 ``materials.jsonl`` 零写入）

三个 confirm 闸都在本层（契约 §1.2 凡 POST 必带）：resolve=改真值表+续跑计费、adopt=入素材真值；
错误映射：形状/表非法 → 400 · 无计划或设定卡不存在 → 404 · BibleBusyError（同书在跑）→ 409。
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..core.fiction.bible_index import build_inverted_index, project_plot_matrix
from ..services.book import store as book_store
from ..services.fiction import bible_extract, bible_library, bible_resolve, bible_service, deconstruct_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "bible_payload"]

_VOLUME_CHUNK = 50  # 卷/章两级树：每卷章数（Phase 2 大阶段名有覆盖时用作卷标题）
_LENSES = ("characters", "hooks", "locations")  # 与 book_plot_matrix_model.ts::MatrixAxis 同集合
_BOOK_HASH_RE = re.compile(r"^[0-9a-f]{16}$")  # 与 tools_deconstruct.BOOK_HASH_RE 同口径（防路径穿越）


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


def _book_hash(raw: Any) -> str:
    value = raw.strip().lower() if isinstance(raw, str) else ""
    if not _BOOK_HASH_RE.fullmatch(value):
        raise _HttpError(400, f"参数 book_hash 非法（须 16 位小写 hex）: {raw!r}")
    return value


def _runner() -> Any:
    from .actions import _runner as studio_runner  # 借用 Studio 共享 runner（首取即孤儿恢复）

    return studio_runner()


# ---- GET 读面（由 routing.py 以字面量分派）----


def _volume_nodes(chapters: list[int], phases: Any) -> list[dict[str, Any]]:
    """章号（+ Phase 2 大阶段名）→ 卷/章两级树（矩阵 ``nodes``；每 ``_VOLUME_CHUNK`` 章一卷）。"""
    if not chapters:
        return []
    lo, hi, have = min(chapters), max(chapters), set(chapters)
    nodes: list[dict[str, Any]] = []
    for i, start in enumerate(range(lo, hi + 1, _VOLUME_CHUNK), 1):
        end = min(start + _VOLUME_CHUNK - 1, hi)
        label = next((str(p.get("name") or p.get("label") or "") for p in (phases or [])
                      if isinstance(p, Mapping) and isinstance(p.get("chapter_start"), int)
                      and int(p["chapter_start"]) <= start <= int(p.get("chapter_end") or hi)), "")
        nodes.append({"id": f"v{i:03d}", "kind": "volume", "title": label or f"第 {start}~{end} 章",
                      "children": [{"id": f"ch{c}", "kind": "chapter", "title": f"第 {c} 章", "chapter": c}
                                   for c in range(start, end + 1) if c in have]})
    return nodes


def _matrix_locations(rows: list[dict[str, Any]], resolution: Mapping[str, Any]) -> list[dict[str, Any]]:
    """从 Phase 2 世界观地点表 + Phase 1 账本提取地点出场章号，供 2D 矩阵地点轴渲染。"""
    wl = resolution.get("world_lore") if isinstance(resolution.get("world_lore"), Mapping) else {}
    loc_entries = wl.get("locations") if isinstance(wl.get("locations"), list) else []
    term_to_loc: dict[str, str] = {}
    locs: dict[str, dict[str, Any]] = {}
    for i, entry in enumerate(loc_entries, 1):
        if not isinstance(entry, Mapping):
            continue
        lid = str(entry.get("id") or f"loc_{i}")
        canonical = str(entry.get("canonical") or entry.get("name") or lid).strip()
        if not canonical:
            continue
        locs[lid] = {"id": lid, "name": canonical, "chapters": []}
        for name in (canonical, *(entry.get("aliases") or [])):
            t = str(name or "").strip()
            if t:
                term_to_loc[t] = lid
    for r in rows:
        ch = r.get("chapter")
        if not isinstance(ch, int):
            continue
        for w in r.get("world_lore") or []:
            if not isinstance(w, Mapping):
                continue
            term = str(w.get("term") or w.get("name") or "").strip()
            lid = term_to_loc.get(term)
            if lid and (not locs[lid]["chapters"] or locs[lid]["chapters"][-1] != ch):
                locs[lid]["chapters"].append(ch)
    return list(locs.values())


def _matrix(root: Path, book_hash: str, lens: str | None) -> dict[str, Any]:
    """出口 B：账本 + 消歧表 → ``PlotMatrixInput`` 同构 JSON（零 LLM 零写，不读精拆 run 目录）。"""
    rows = bible_extract.load_ledgers(root, book_hash)
    resolution = bible_resolve.load_resolution(root, book_hash) or {}
    chapters = [int(r["chapter"]) for r in rows if isinstance(r.get("chapter"), int)]
    canonical_hooks = resolution.get("hooks") if isinstance(resolution.get("hooks"), list) else None
    if canonical_hooks:
        hooks = [h for h in canonical_hooks if isinstance(h, Mapping)]
    else:
        hooks = [
            {**h, "id": str(h.get("id") or h.get("local_id") or f"hk_c{int(r.get('chapter') or 0)}_{idx}"),
             "chapter": h.get("chapter") if isinstance(h.get("chapter"), int) else int(r.get("chapter") or 0)}
            for r in rows for idx, h in enumerate(r.get("hooks") or [], 1) if isinstance(h, Mapping)
        ]
    return project_plot_matrix(
        nodes=_volume_nodes(chapters, resolution.get("phases")),
        characters=build_inverted_index(rows, resolution).values(),
        hooks=hooks,
        locations=_matrix_locations(rows, resolution),
        axis=lens if lens in _LENSES else "characters",
    )


def _parse_items_query(raw: str | None) -> list[dict[str, str]] | None:
    if not raw:
        return None
    out: list[dict[str, str]] = []
    for part in raw.split(","):
        token = part.strip()
        if "/" in token:
            st, iid = token.split("/", 1)
            if st and iid:
                out.append({"sub_type": st, "item_id": iid})
    return out


def bible_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/deconstruct/bible：设定集只读读面（section 非法 400；纯读零 LLM 零写）。"""
    section = (_q(query, "section") or "overview").lower()
    if section == "list":
        return {"ok": True, "section": "list", "items": bible_library.list_bibles(ctx.root)}
    book_hash = _book_hash(_q(query, "book_hash"))
    if section == "matrix":
        return {"ok": True, "book_hash": book_hash, "section": section,
                **_matrix(ctx.root, book_hash, _q(query, "lens"))}
    if section == "resolution":
        path = bible_resolve.resolution_path(ctx.root, book_hash)
        try:
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
        except OSError:
            text = ""
        return {"ok": True, "book_hash": book_hash, "section": section, "yaml": text, "exists": path.is_file()}
    if section == "card":
        found = bible_library.card(ctx.root, book_hash, _q(query, "sub_type") or "", _q(query, "item_id") or "")
        if found is None:
            raise _HttpError(404, "设定卡不存在（核对 sub_type/item_id 与 Phase 3 是否已完成）")
        return {"ok": True, "book_hash": book_hash, "section": section, **found}
    if section == "adopt_diff":
        return {"ok": True, "section": section,
                **bible_service.adopt_diff(ctx.root, book_hash, _parse_items_query(_q(query, "items")))}
    if section == "book_preview":
        if "hook_ids" in query:
            raw_hooks = (query.get("hook_ids") or [""])[-1]
            hook_ids: list[str] | None = [h.strip() for h in raw_hooks.split(",") if h.strip()]
        else:
            hook_ids = None
        try:
            preview = bible_service.preview_book_import(
                ctx.root, book_hash,
                slug=_q(query, "slug") or "",
                mode=_q(query, "mode") or "skeleton",
                on_conflict=_q(query, "on_conflict") or "skip",
                items=_parse_items_query(_q(query, "items")),
                hook_ids=hook_ids,
            )
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
        return {"ok": True, "section": section, **preview}
    if section != "overview":
        raise _HttpError(
            400, f"section 取值非法: {section!r}（可选 list/overview/resolution/card/matrix/adopt_diff/book_preview）"
        )
    return {"ok": True, "section": "overview", **bible_library.library(ctx.root, book_hash)}


# ---- POST 写面 ----


def _resume_payload(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """manifest → 续跑载荷（``submit_run`` 用 ``_source_of`` 形状回填来源；区间/标题沿用计划）。"""
    source = manifest.get("source") if isinstance(manifest.get("source"), Mapping) else {}
    out: dict[str, Any] = {"mode": "story_bible", "resume": True, "pause_after_resolve": False,
                           "title": str(manifest.get("label") or "")}
    if str(source.get("kind")) == "local":
        out.update({"source": "local", "book_id": source.get("book_id")})
    else:
        out.update({"source": "bookengine", "sourceUrl": source.get("sourceUrl"),
                    "bookUrl": source.get("bookUrl")})
    out.update({k: manifest[k] for k in ("chapter_start", "chapter_end") if manifest.get(k) is not None})
    return out


def _action_bible_resolve(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/bible/resolve：消歧表校正落盘（yaml）与/或续跑 Phase 3/4（resume）。"""
    _require_confirm(data)
    book_hash = _book_hash(data.get("book_hash"))
    out: dict[str, Any] = {"ok": True, "book_hash": book_hash}
    if data.get("yaml") is not None:
        if not isinstance(data["yaml"], str) or not data["yaml"].strip():
            raise _HttpError(400, "yaml 需为非空字符串（消歧表全文）")
        try:
            out["saved"] = bible_resolve.save_resolution(ctx.root, book_hash, data["yaml"])
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
    if data.get("resume"):
        if bible_resolve.load_resolution(ctx.root, book_hash) is None:
            raise _HttpError(400, "尚无 resolution_map.yaml（先跑到 awaiting_review 再续跑）")
        manifest = bible_library.library(ctx.root, book_hash)["manifest"]
        if not manifest:
            raise _HttpError(404, f"设定集计划不存在（先 POST /api/deconstruct/plan + /run）: {book_hash}")
        try:
            submitted = bible_service.submit_run(_runner(), ctx.root, _resume_payload(manifest))
        except bible_service.BibleBusyError as exc:
            raise _HttpError(409, str(exc)) from None
        except (deconstruct_service.DeconstructError, ValueError) as exc:
            raise _HttpError(400, str(exc)) from None
        out.update({"resume": True, "job_id": submitted["job_id"]})
    if "saved" not in out and not out.get("resume"):
        raise _HttpError(400, "resolve 需给出 yaml（保存校正）或 resume:true（续跑 Phase 3/4）")
    return out


def _action_bible_adopt(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/bible/adopt：勾选设定卡幂等入 ``#material``（人工闸 confirm）。

    ``items`` 缺省=全采；**给出但形状非法 → 400**（不静默降级成全采——那会把「只想采两张卡」变成
    「把整本设定集写进素材库」）。
    """
    _require_confirm(data)
    book_hash = _book_hash(data.get("book_hash"))
    if data.get("items") is not None and not isinstance(data["items"], list):
        raise _HttpError(400, "items 需为数组（[{sub_type, item_id}]；缺省=全采）")
    try:
        return {"ok": True, **bible_service.adopt(ctx.root, book_hash, data)}
    except bible_service.BibleBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_bible_import_book(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/bible/import-book：出口 D 事务导入到 `#book` 写作台（confirm 闸）。"""
    _require_confirm(data)
    book_hash = _book_hash(data.get("book_hash"))
    if data.get("items") is not None and not isinstance(data["items"], list):
        raise _HttpError(400, "items 需为数组（[{sub_type, item_id}]；缺省=全量可映射卡）")
    try:
        return {"ok": True, **bible_service.import_to_book(ctx.root, book_hash, data)}
    except (bible_service.BibleBusyError, book_store.BookExistsError) as exc:
        raise _HttpError(409, str(exc)) from None
    except book_store.BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


# POST 动作注册片段（actions.py::_ACTION_ROUTES 合并）：3 条
ROUTES: dict[str, Any] = {
    "/api/deconstruct/bible/resolve": _action_bible_resolve,
    "/api/deconstruct/bible/adopt": _action_bible_adopt,
    "/api/deconstruct/bible/import-book": _action_bible_import_book,
}
