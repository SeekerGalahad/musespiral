"""Highlight sidecar 服务（P2-1 落盘单一持有者）——严守 materials.jsonl 不可变。

真源 = ``<home>/materials/highlights/<material_id>.json``（原子写）；本模块
**绝不写 materials.jsonl**（promote_spark 经既有 ``add_material`` 采纳写面）。
细粒度按素材锁序列化同一素材的增删改；宽容读（坏 JSON→空表，写前留
``.corrupt.<ts>`` 备份）；向量钩子全吞错不阻主写路径。
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from ... import config
from ...core.materials import highlights as hl_core
from ...core.materials import model
from ...infra.storage.filesystem import atomic_write_bytes
from ...jobs.store import now_iso as _now_iso
from .crud import MATERIALS_DIR, add_material, deleted_ids, get_material

HIGHLIGHTS_DIRNAME = "highlights"
_ID_12HEX_RE = re.compile(r"^[0-9a-f]{12}$")
_ID_SAFE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_LOCKS_GUARD = threading.Lock()
_MATERIAL_LOCKS: dict[str, threading.Lock] = {}


def make_highlight_id() -> str:
    """铸号 ``hl_<12hex>``（uuid4 随机源；形态契约见 core ``HIGHLIGHT_ID_RE``）。

    uuid 属随机面 I/O，按 core/materials 纯度白名单（tests/test_materials_model.py）
    只能驻服务层——设计 §1.1 L2 规则的「id 由 uuid4().hex[:12] 生成」在此落地。
    """
    return "hl_" + uuid.uuid4().hex[:12]


def _lock_for(material_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _MATERIAL_LOCKS.setdefault(material_id, threading.Lock())


def is_safe_material_id(material_id: Any) -> bool:
    return bool(
        isinstance(material_id, str)
        and material_id
        and "/" not in material_id
        and "\\" not in material_id
        and ".." not in material_id
        and (_ID_12HEX_RE.match(material_id) or _ID_SAFE_RE.match(material_id))
    )


def require_safe_material_id(material_id: Any) -> str:
    if not is_safe_material_id(material_id):
        raise ValueError(f"material_id 形态非法: {str(material_id)[:64]!r}")
    return str(material_id)


def highlights_sidecar_path(material_id: str, *, home_dir: Path | None = None) -> Path:
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    return base / MATERIALS_DIR / HIGHLIGHTS_DIRNAME / f"{material_id}.json"


def _read_sidecar(material_id: str) -> dict[str, Any]:
    path = highlights_sidecar_path(material_id)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return {"material_id": material_id, "highlights": []}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"material_id": material_id, "highlights": [], "_corrupt": True}
    if not isinstance(data, dict) or not isinstance(data.get("highlights"), list):
        return {"material_id": material_id, "highlights": [], "_corrupt": True}
    data.setdefault("material_id", material_id)
    return data


def _write_sidecar(material_id: str, sidecar: dict[str, Any]) -> None:
    path = highlights_sidecar_path(material_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and _read_sidecar(material_id).get("_corrupt"):
        backup = path.with_name(f"{path.name}.corrupt.{_now_iso().replace(':', '')}")
        try:
            atomic_write_bytes(backup, path.read_bytes())
        except OSError:
            pass
    clean = {k: v for k, v in sidecar.items() if not k.startswith("_")}
    clean["schema_version"] = 1
    clean["material_id"] = material_id
    clean["updated_at"] = _now_iso()
    atomic_write_bytes(path, (json.dumps(clean, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _rows(material_id: str) -> list[dict[str, Any]]:
    return [h for h in _read_sidecar(material_id)["highlights"] if isinstance(h, dict)]


def _notify_upsert(material_id: str, hl: dict[str, Any]) -> None:
    try:
        from .. import search_service

        search_service.on_highlight_upsert(material_id, hl)
    except Exception:
        pass


def _notify_delete(material_id: str, hl_id: str) -> None:
    try:
        from .. import search_service

        search_service.on_highlight_delete(material_id, hl_id)
    except Exception:
        pass


def list_highlights(material_id: str) -> list[dict[str, Any]]:
    require_safe_material_id(material_id)
    return _rows(material_id)


def get_highlight(material_id: Any, highlight_id: Any) -> dict[str, Any] | None:
    if not is_safe_material_id(material_id) or not isinstance(highlight_id, str):
        return None
    for hl in _rows(str(material_id)):
        if hl.get("id") == highlight_id:
            return hl
    return None


def count_highlights(material_id: Any) -> int:
    if not is_safe_material_id(material_id):
        return 0
    return len(_rows(str(material_id)))


def _resolve_material_text(material: dict[str, Any]) -> str:
    """正文解析回退链（OPT-08）：file_path → payload.text/local_path → payload.body →
    payload.excerpt → (local_book_id, chapter_n) 按需读原文。"""
    from .. import material_body

    payload = material.get("payload") or {}
    file_path = payload.get("file_path")
    if isinstance(file_path, str) and file_path.strip():
        fp = Path(file_path.strip())
        if fp.is_file():
            try:
                content = fp.read_text(encoding="utf-8", errors="replace").strip()
                if content:
                    return content
            except OSError:
                pass
    last_err: Exception | None = None
    try:
        content = material_body.material_text(material)
        if content:
            return content
    except material_body.MaterialTextError as exc:
        last_err = exc
    for key in ("body", "excerpt"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    local_meta = (payload.get("meta") or {}).get("local_book")
    local_meta = local_meta if isinstance(local_meta, dict) else {}
    book_id = payload.get("local_book_id") or local_meta.get("id")
    chapter_n = payload.get("chapter_n") if payload.get("chapter_n") is not None else local_meta.get("chapter_n")
    if (
        isinstance(book_id, str)
        and book_id.strip()
        and isinstance(chapter_n, int)
        and not isinstance(chapter_n, bool)
        and chapter_n >= 1
    ):
        try:
            from .. import localbook_service

            ch = localbook_service.book_chapter(book_id.strip(), chapter_n)
            content = str(ch.get("content") or "").strip()
            if content:
                return content
        except Exception:
            pass
    raise ValueError(str(last_err) if last_err is not None else "素材无可摘正文")


def _material_text_or_raise(material_id: str) -> tuple[dict[str, Any], str]:
    material = get_material(material_id)
    if material is None:
        raise ValueError(f"素材不存在: {material_id!r}")
    text = _resolve_material_text(material)
    return material, hl_core.normalize_source_text(text)


def add_highlight(
    material_id: str,
    *,
    quote: Any,
    start: Any = None,
    end: Any = None,
    context_prefix: Any = "",
    context_suffix: Any = "",
    note: Any = "",
    color: Any = "amber",
) -> dict[str, Any]:
    """新增一条高亮：父素材须有正文面；落 sidecar（materials.jsonl 零触碰）。"""
    mid = require_safe_material_id(material_id)
    _material, norm_text = _material_text_or_raise(mid)
    fields = hl_core.validate_highlight_fields(quote=quote, note=note, color=color, start=start, end=end)
    ctx_pre = hl_core.normalize_source_text(str(context_prefix or ""))[: hl_core.MAX_CONTEXT_CHARS]
    ctx_suf = hl_core.normalize_source_text(str(context_suffix or ""))[: hl_core.MAX_CONTEXT_CHARS]
    hl_start, hl_end = fields["start"], fields["end"]
    if hl_start is None or hl_end is None:
        anchor = hl_core.anchor_highlight(
            norm_text, {"quote": fields["quote"], "context_prefix": ctx_pre, "context_suffix": ctx_suf}
        )
        if anchor.get("anchored") and anchor.get("start") is not None and anchor.get("end") is not None:
            hl_start, hl_end = anchor["start"], anchor["end"]
            if not ctx_pre:
                ctx_pre = norm_text[max(0, hl_start - hl_core.MAX_CONTEXT_CHARS) : hl_start]
            if not ctx_suf:
                ctx_suf = norm_text[hl_end : hl_end + hl_core.MAX_CONTEXT_CHARS]
    now = _now_iso()
    hl: dict[str, Any] = {
        "id": make_highlight_id(),
        "quote": fields["quote"],
        "start": hl_start,
        "end": hl_end,
        "context_prefix": ctx_pre,
        "context_suffix": ctx_suf,
        "quote_sha256": hl_core.quote_sha256(fields["quote"]),
        "note": fields["note"],
        "color": fields["color"],
        "created_at": now,
        "updated_at": now,
    }
    with _lock_for(mid):
        sidecar = _read_sidecar(mid)
        rows = [h for h in sidecar.get("highlights", []) if isinstance(h, dict)]
        if len(rows) >= hl_core.MAX_HIGHLIGHTS_PER_MATERIAL:
            raise ValueError(
                f"单素材高亮上限 {hl_core.MAX_HIGHLIGHTS_PER_MATERIAL} 已满，请先整理"
            )
        rows.append(hl)
        sidecar["highlights"] = rows
        _write_sidecar(mid, sidecar)
    _notify_upsert(mid, hl)
    return hl


def update_highlight(material_id: str, highlight_id: str, *, note: Any = None, color: Any = None) -> dict[str, Any]:
    """仅允许改 note/color（quote 不可变）；不存在抛 LookupError。"""
    mid = require_safe_material_id(material_id)
    with _lock_for(mid):
        sidecar = _read_sidecar(mid)
        rows = [h for h in sidecar.get("highlights", []) if isinstance(h, dict)]
        target = next((h for h in rows if h.get("id") == highlight_id), None)
        if target is None:
            raise LookupError(f"高亮不存在: {highlight_id!r}")
        if color is not None and str(color) not in hl_core.HIGHLIGHT_COLORS:
            raise ValueError(f"color 必须是 {hl_core.HIGHLIGHT_COLORS} 之一: {color!r}")
        if note is not None and len(str(note)) > hl_core.MAX_NOTE_CHARS:
            raise ValueError(f"note 超过 {hl_core.MAX_NOTE_CHARS} 字符上限")
        if note is not None:
            target["note"] = str(note)
        if color is not None:
            target["color"] = str(color)
        target["updated_at"] = _now_iso()
        sidecar["highlights"] = rows
        _write_sidecar(mid, sidecar)
        updated = dict(target)
    _notify_upsert(mid, updated)
    return updated


def delete_highlight(material_id: str, highlight_id: str) -> str:
    mid = require_safe_material_id(material_id)
    with _lock_for(mid):
        sidecar = _read_sidecar(mid)
        rows = [h for h in sidecar.get("highlights", []) if isinstance(h, dict)]
        kept = [h for h in rows if h.get("id") != highlight_id]
        if len(kept) == len(rows):
            raise LookupError(f"高亮不存在: {highlight_id!r}")
        sidecar["highlights"] = kept
        _write_sidecar(mid, sidecar)
    _notify_delete(mid, highlight_id)
    return highlight_id


def list_all_highlights(
    *, q: str = "", color: str = "", limit: int = 50, home_dir: Path | None = None
) -> dict[str, Any]:
    """跨素材精选：扫描 sidecar 按 updated_at 倒序；父删标 material_deleted。"""
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    folder = base / MATERIALS_DIR / HIGHLIGHTS_DIRNAME
    deleted = deleted_ids()
    items: list[dict[str, Any]] = []
    if folder.is_dir():
        for path in folder.glob("*.json"):
            if ".corrupt." in path.name:
                continue
            mid = path.stem
            if not is_safe_material_id(mid):
                continue
            for hl in _rows(mid):
                if color and hl.get("color") != color:
                    continue
                if q and q not in str(hl.get("quote") or "") and q not in str(hl.get("note") or ""):
                    continue
                title = ""
                mat = get_material(mid) if mid not in deleted else None
                if isinstance(mat, dict):
                    title = str((mat.get("origin") or {}).get("title") or "")
                items.append({
                    **hl, "material_id": mid, "material_title": title,
                    "material_deleted": mid in deleted,
                })
    items.sort(key=lambda h: str(h.get("updated_at") or ""), reverse=True)
    total = len(items)
    lim = max(1, min(200, int(limit) if isinstance(limit, int) and not isinstance(limit, bool) else 50))
    return {"items": items[:lim], "total": total}


def anchored_highlights(material_id: str) -> dict[str, Any]:
    """单素材读面：sidecar + 现读父正文逐条锚定（父删/无正文诚实脱锚）。"""
    mid = require_safe_material_id(material_id)
    deleted = mid in deleted_ids()
    material = None if deleted else get_material(mid)
    text = ""
    if isinstance(material, dict):
        try:
            text = _resolve_material_text(material)
        except Exception:
            text = ""
    out: list[dict[str, Any]] = []
    for hl in _rows(mid):
        anchor = hl_core.anchor_highlight(text, hl) if text else {
            "anchored": False, "start": None, "end": None, "drifted": True, "match_kind": "unanchored"
        }
        out.append({**hl, **anchor})
    return {
        "ok": True, "material_id": mid, "material_deleted": deleted,
        "highlights": out, "total": len(out),
    }


def promote_spark(material_id: str, highlight_id: str, *, title: Any = "", fetched_at: str | None = None) -> dict[str, Any]:
    """高亮升灵感：type=text + meta.sub_type=spark + op=adopt，稳定 URI 幂等。"""
    mid = require_safe_material_id(material_id)
    hl = get_highlight(mid, highlight_id)
    if hl is None:
        raise LookupError(f"高亮不存在: {highlight_id!r}")
    uri = f"highlight://{mid}/{highlight_id}"
    new_id = model.make_material_id("manual", "text", uri)
    existing = get_material(new_id)
    if existing is not None:
        return {"material": existing, "dedup": True}
    text = str(hl.get("quote") or "")
    material = model.make_material(
        mtype="text",
        source_id="manual",
        uri=uri,
        title=str(title or "").strip() or text.replace("\n", " ")[:24],
        payload={
            "text": text,
            "meta": {
                "sub_type": "spark",
                "parent_material_id": mid,
                "highlight_id": highlight_id,
            },
        },
        provenance={"chain": [{"from_id": mid, "op": "adopt"}], "derived_from": []},
        fetched_at=fetched_at or _now_iso(),
    )
    errors = model.validate_material(material)
    if errors:
        raise ValueError("升灵感素材不合法: " + "; ".join(errors))
    row = add_material(material)
    return {"material": row, "dedup": False}
