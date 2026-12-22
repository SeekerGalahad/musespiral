"""StoryBible 顶层编排（SB-M2；正典=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§4.1/§4.2/§5.3）。

四阶段编排（Phase 1 抽取 → Phase 2 消歧 → Phase 3 四轴合成 → Phase 4 核验体检）+ 出口 A「一键采纳」：
``plan`` 零 LLM 出计划；``submit_run`` 提交 job ``fiction_story_bible``（滞留 ``_ai_pool``）；``run_bible`` 顺序
驱动四阶段（``pause_after_resolve`` 默认 True → 停在 ``awaiting_review``，改表后 ``resume:true`` 续跑 Phase 3/4）；
``adopt`` 需显式 ``confirm: true``——未确认前对 ``<slug>.book/`` 与 ``materials.jsonl`` **零写入**，采纳走
``materials_crud.add_material`` + ``collections_service.append_members``（幂等 ``bible://<book_hash>/<sub_type>/<item_id>``
URI，``add_material`` 自动触发 ``_notify_indexed`` 入向量索引）。同 ``book_hash`` 持模块级互斥锁，冲突抛
``BibleBusyError``（表现层映射 409）。本文件零厂商/模型方言（F45）。
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ...core.fiction.bible_book_bridge import (
    IMPORT_MODES,
    MAX_HOOKS_PER_IMPORT,
    bible_hooks_list,
    codex_type_for_bible_card,
    diff_material_projection,
    project_bible_card_to_entity,
    project_bible_hook_to_record,
    resolve_codex_id,
    sanitize_codex_id,
)
from ...core.fiction.bible_incremental import diff_chapter_ledger, filter_pending_chapters
from ...core.fiction.bible_index import project_bible_item_to_material
from ...core.fiction.story_bible import pack_chapter_windows
from ...core.materials import model as material_model
from ...infra.ai import budget as ai_budget
from ...infra.ai.gateway import BudgetExceeded
from ...infra.storage.filesystem import atomic_write_bytes
from ...jobs.store import now_iso
from .. import collections_service
from ..book import store as book_store
from ..materials import crud as materials_crud
from . import bible_extract, bible_quota, bible_synthesize, codex_service, hooks_service
from .bible_extract import JOB_KIND, bible_dir, load_ledgers, run_phase1
from .bible_resolve import load_resolution, run_phase2

__all__ = [
    "BibleBusyError",
    "JOB_KIND",
    "adopt",
    "adopt_diff",
    "card_adopt_status",
    "import_to_book",
    "plan",
    "preview_book_import",
    "run_bible",
    "submit_run",
]

MANIFEST_FILE = "manifest.json"
SCORECARD_FILE = bible_synthesize.SCORECARD_FILE
SOURCE_ID = "story_bible"
COLLECTION_SUFFIX = "· 逆向设定集"
COLLECTION_COLOR = "indigo"
PLAN_MAX_CHAPTERS = 100_000  # 计划/运行时取全书；区间由 chapter_start/chapter_end 收窄

_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


class BibleBusyError(RuntimeError):
    """同一 book_hash 已有设定集任务在跑或正在采纳（表现层映射 409）。"""


def _manifest_path(root: str | Path, book_hash: str) -> Path:
    return bible_dir(root, book_hash) / MANIFEST_FILE


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _load_json(path: Path) -> dict[str, Any]:
    """宽容读 JSON 对象（缺失/损坏 → 空字典）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _manifest_update(root: str | Path, book_hash: str, **fields: Any) -> None:
    """刷新 ``manifest.json``（本模块是唯一写点，设计 §5.3#1）：读旧值 → 覆盖合并新字段 → 原子写。
    四阶段运行与每波次进度都经此落盘，状态不再滞留 ``planned``（GET overview 读的就是本文件）。"""
    path = _manifest_path(root, book_hash)
    _write_json(path, {**_load_json(path), **fields})


def _cache_fingerprint(root: str | Path, book_hash: str) -> dict[str, Any]:
    """缓存指纹（设计 §4.1）：跨 run 复用的 Phase 1 单章账本与 Phase 3 单卡缓存的规模 + 摘要（16 位）。"""
    ledgers, packs = load_ledgers(root, book_hash), bible_synthesize.load_cards(root, book_hash)
    engine = hashlib.sha256()
    for row in ledgers:
        engine.update(f"{int(row['chapter'])}:{row.get('source_sha256') or ''}|".encode("utf-8"))
    cards = hashlib.sha256()
    for pack in packs:
        cards.update(f"{pack['sub_type']}/{pack['item_id']}:{pack['card'].get('input_slice_sha256') or ''}|"
                     .encode("utf-8"))
    return {"ledger_chapters": len(ledgers), "ledger_digest": engine.hexdigest()[:16],
            "cards": len(packs), "cards_digest": cards.hexdigest()[:16]}


def _progress_hook(root: str | Path, book_hash: str, tracker: bible_quota.UsageTracker | None = None) -> Any:
    """波次进度外抛口（设计 §0.1-C8/§5.3#2）：刷新 manifest 进度与运行期消耗快照。"""
    def hook(*, phase: str, done: int, total: int, stage: str, meta: Mapping[str, Any] | None = None) -> None:
        pkey = bible_quota.phase_key_of(phase)
        snap = dict(meta) if isinstance(meta, Mapping) else (
            tracker.snapshot(phase_key=pkey) if tracker is not None else {"phase_key": pkey}
        )
        _manifest_update(
            root, book_hash, status="running", phase=str(phase), updated_at=now_iso(),
            progress={"phase": str(phase), "done": int(done), "total": int(total), "stage": str(stage), "meta": snap},
            usage=snap,
        )
    return hook


def _acquire(book_hash: str) -> None:
    with _LOCK:
        if book_hash in _ACTIVE:
            raise BibleBusyError(f"该书的设定集任务已在跑或正在采纳，请稍后再试（book_hash={book_hash}）")
        _ACTIVE.add(book_hash)


def _release(book_hash: str) -> None:
    with _LOCK:
        _ACTIVE.discard(book_hash)


def _chapters(ds: Any, root: str | Path, source: Mapping[str, Any],
              payload: Mapping[str, Any]) -> list[tuple[int, str]]:
    """来源 → ``[(章号, 正文)]``（区间由 ``chapter_start`` / ``chapter_end`` 收窄；复用拆书来源解析）。"""
    rows = ds._describe(root, source, PLAN_MAX_CHAPTERS)[2]
    lo, hi = payload.get("chapter_start"), payload.get("chapter_end")
    rows = [r for r in rows
            if (lo is None or int(r["index"]) >= int(lo)) and (hi is None or int(r["index"]) <= int(hi))]
    local_text = ds._read_local_text(source) if source.get("kind") == "local" else None
    return [(int(r["index"]), ds._chapter_text(source, r, local_text)) for r in rows]


# ── 计划与提交 ─────────────────────────────────────────────────────────────


def plan(root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """零费用设定集计划（零 LLM）：按真实字数、内容哈希增量差异与窗口打包估算调用数/耗时 + 日预算校验。"""
    from . import deconstruct_service as ds  # 函数内导入破环（deconstruct 入口转交本模块）
    source = ds._source_of(payload)
    book_hash = ds.compute_book_hash(source)
    chapters = _chapters(ds, root, source, payload)
    incremental = bool(payload.get("incremental", True))
    diff = diff_chapter_ledger(
        load_ledgers(root, book_hash), chapters,
        prompt_hash=bible_extract._PROMPT_HASH, incremental=incremental,
    )
    pending = filter_pending_chapters(chapters, diff)
    est = bible_quota.build_quota_plan(
        chapters, pending, has_resolution=load_resolution(root, book_hash) is not None,
    )
    estimated_calls = int(est["estimated_calls"])
    existing = _load_json(_manifest_path(root, book_hash))
    preserve_state = str(existing.get("status") or "") in ("ready", "awaiting_review", "running")
    now = now_iso()
    manifest: dict[str, Any] = dict(existing) if preserve_state else {}
    manifest.update({
        "schema_version": 1,
        "mode": "story_bible",
        "book_hash": book_hash,
        "created_at": str(existing.get("created_at") or now),
        "updated_at": now,
        "source": source,
        "label": str(source.get("label") or existing.get("label") or ""),
        "chapters_total": len(chapters),
        "chars_total": est["chars_total"],
        "planned_calls": estimated_calls,
        "cached_chapters": diff.skipped_chapters,
        "incremental": diff.incremental,
        "skipped_chapters": diff.skipped_chapters,
        "added_chapters": len(diff.added),
        "modified_chapters": len(diff.modified),
        "delta_chapters": diff.delta_chapters,
        "estimated_saved_ratio": diff.estimated_saved_ratio,
        "budget_ok": est["budget_ok"],
        "budget_warning": est["budget_warning"],
        "quota_plan": est["quota_plan"],
        "pause_after_resolve": bool(payload.get("pause_after_resolve", True)),
        "chapter_start": payload.get("chapter_start"),
        "chapter_end": payload.get("chapter_end"),
        "cache_fingerprint": _cache_fingerprint(root, book_hash),
    })
    if not preserve_state:
        manifest["status"] = "planned"
        manifest["progress"] = {"phase": "planned", "done": 0, "total": len(chapters),
                                "stage": "计划已生成，等待提交运行"}
    _write_json(_manifest_path(root, book_hash), manifest)
    return {"ok": True, "mode": "story_bible", "book_hash": book_hash, "book_title": manifest["label"],
            "chapters": len(chapters), "chars_total": est["chars_total"],
            "cached_chapters": diff.skipped_chapters, "cached_ledgers": diff.skipped_chapters,
            "incremental": diff.incremental, "skipped_chapters": diff.skipped_chapters,
            "added_chapters": len(diff.added), "modified_chapters": len(diff.modified),
            "delta_chapters": diff.delta_chapters, "estimated_saved_ratio": diff.estimated_saved_ratio,
            "planned_calls": estimated_calls, "estimated_calls": estimated_calls,
            "budget_ok": est["budget_ok"], "budget_warning": est["budget_warning"],
            "quota_plan": est["quota_plan"], "status": manifest["status"],
            "pause_after_resolve": manifest["pause_after_resolve"]}


def submit_run(runner: Any, root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """提交设定集 job（kind=`fiction_story_bible`）→ ``{job_id, book_hash}``；同书在跑 → ``BibleBusyError``。"""
    from . import deconstruct_service as ds
    run_payload: dict[str, Any] = dict(payload)
    if run_payload.get("retry_failed_cards") and run_payload.get("book_hash") and not run_payload.get("source"):
        book_hash = str(run_payload["book_hash"]).strip()
        existing = _load_json(_manifest_path(root, book_hash))
        if not existing or not isinstance(existing.get("source"), Mapping):
            raise ValueError(f"设定集不存在或缺少来源记录，无法重试失败卡: {book_hash}")
        run_payload["source"] = dict(existing["source"])
        if run_payload.get("chapter_start") is None and existing.get("chapter_start") is not None:
            run_payload["chapter_start"] = existing.get("chapter_start")
        if run_payload.get("chapter_end") is None and existing.get("chapter_end") is not None:
            run_payload["chapter_end"] = existing.get("chapter_end")
    else:
        source = ds._source_of(run_payload)
        book_hash = ds.compute_book_hash(source)
    _acquire(book_hash)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return run_bible(root, book_hash, payload=run_payload, runner=runner, job_id=job_id)
        finally:
            _release(book_hash)

    try:
        job_id = runner.submit(JOB_KIND, {"book_hash": book_hash}, _run)
    except BaseException:
        _release(book_hash)
        raise
    return {"job_id": job_id, "book_hash": book_hash}


# ── 四阶段编排 ─────────────────────────────────────────────────────────────


def run_bible(root: str | Path, book_hash: str, *, payload: Mapping[str, Any] | None = None,
              chapters: Sequence[tuple[int, str]] | None = None, chat_fn: Any = None,
              runner: Any = None, job_id: str | None = None) -> dict[str, Any]:
    """顺序驱动四阶段 → job.result 形状；异常必落盘状态（paused_budget/failed），取消立即中断。"""
    payload = payload or {}
    retry_failed = bool(payload.get("retry_failed_cards"))
    if retry_failed:
        if not load_ledgers(root, book_hash) or load_resolution(root, book_hash) is None:
            raise ValueError("缺少 Phase 1 账本或 Phase 2 消歧表，无法仅重试失败卡")
    if chapters is None:
        from . import deconstruct_service as ds
        if retry_failed:
            try:
                src = ds._source_of(payload) if payload.get("source") else _load_json(_manifest_path(root, book_hash)).get("source")
                chapters = _chapters(ds, root, src, payload) if isinstance(src, Mapping) else []
            except Exception:
                chapters = []
        else:
            chapters = _chapters(ds, root, ds._source_of(payload), payload)
    pairs = [(int(i), str(t)) for i, t in chapters]
    incremental = True if retry_failed else bool(payload.get("incremental", True))
    tracker = bible_quota.UsageTracker(run_id=f"bible:{book_hash}")
    hook = _progress_hook(root, book_hash, tracker)
    before_failed = (sum(1 for c in bible_synthesize.load_cards(root, book_hash)
                         if c["card"].get("synth_status") == "failed") if retry_failed else 0)
    _manifest_update(root, book_hash, status="running", phase="phase3" if retry_failed else "phase1",
                     incremental=incremental, started_at=now_iso(), updated_at=now_iso(), last_error="",
                     usage=tracker.snapshot(phase_key="phase3" if retry_failed else "phase1"))
    try:
        if retry_failed:
            phase1: dict[str, Any] = {"book_hash": str(book_hash), "phase": "phase1",
                                      "status": "reused", "reused": True}
            phase2: dict[str, Any] = {"book_hash": str(book_hash), "phase": "phase2",
                                      "status": "reused", "reused": True}
        else:
            # 限定区间（chapter_start/chapter_end）必须透传给 run_phase1：否则受控子集会被误判为
            # 「全书运行」，AUD-03 删章清理会误删区间外章账本（实测局部 1–2 章重跑删掉 3–5 章账本）。
            phase1 = run_phase1(root, book_hash, pairs, incremental=incremental, runner=runner, job_id=job_id,
                                chapter_start=payload.get("chapter_start"), chapter_end=payload.get("chapter_end"),
                                chat_fn=chat_fn, on_progress=hook, usage_tracker=tracker)
            if phase1.get("cancelled"):
                snap = tracker.snapshot(phase_key="phase1")
                _manifest_update(root, book_hash, status="cancelled", phase="phase1", updated_at=now_iso(),
                                 usage=snap, cache_fingerprint=_cache_fingerprint(root, book_hash))
                return {"book_hash": str(book_hash), "status": "cancelled", "phase1": phase1, "usage": snap}
            _manifest_update(root, book_hash, phase="phase2", updated_at=now_iso(),
                             usage=tracker.snapshot(phase_key="phase2"),
                             cache_fingerprint=_cache_fingerprint(root, book_hash))
            pause = bool(payload.get("pause_after_resolve", True))
            if payload.get("resume"):
                phase2 = {"book_hash": str(book_hash), "phase": "phase2",
                          "status": "reused", "reused": True}
            else:
                phase2 = run_phase2(root, book_hash, pause_after_resolve=pause, chat_fn=chat_fn, runner=runner,
                                    job_id=job_id, on_progress=hook, usage_tracker=tracker)
            if pause and not payload.get("resume"):
                snap = tracker.snapshot(phase_key="phase2")
                _manifest_update(root, book_hash, status="awaiting_review", phase="awaiting_review",
                                 updated_at=now_iso(), usage=snap)
                return {"book_hash": str(book_hash), "status": "awaiting_review",
                        "phase1": phase1, "phase2": phase2, "usage": snap}
        _manifest_update(root, book_hash, phase="phase3", updated_at=now_iso(),
                         usage=tracker.snapshot(phase_key="phase3"))
        phase3 = bible_synthesize.run_phase3(root, book_hash, incremental=incremental, chat_fn=chat_fn,
                                             runner=runner, job_id=job_id, on_progress=hook,
                                             usage_tracker=tracker)
        if phase3.get("cancelled"):
            snap = tracker.snapshot(phase_key="phase3")
            _manifest_update(root, book_hash, status="cancelled", phase="phase3", updated_at=now_iso(),
                             usage=snap, cache_fingerprint=_cache_fingerprint(root, book_hash))
            return {"book_hash": str(book_hash), "status": "cancelled", "phase1": phase1,
                    "phase2": phase2, "phase3": phase3, "usage": snap}
        _manifest_update(root, book_hash, phase="phase4", updated_at=now_iso(),
                         usage=tracker.snapshot(phase_key="phase4"))
        scorecard = bible_synthesize.run_phase4(root, book_hash, chapter_texts=dict(pairs))
        snap = tracker.snapshot(phase_key="phase4")
        _manifest_update(root, book_hash, status="ready", phase="ready", finished_at=now_iso(),
                         updated_at=now_iso(), cache_fingerprint=_cache_fingerprint(root, book_hash), usage=snap,
                         progress={"phase": "phase4", "done": len(pairs), "total": len(pairs),
                                   "stage": "四阶段完成（Phase 1/2/3 已落盘 + 体检卡已出）", "meta": snap})
        out: dict[str, Any] = {"book_hash": str(book_hash), "status": "ready", "phase1": phase1, "phase2": phase2,
                               "phase3": phase3, "scorecard": scorecard, "usage": snap}
        if retry_failed:
            out["retried_failed_cards"] = before_failed
        return out
    except BudgetExceeded as exc:
        _manifest_update(root, book_hash, status="paused_budget", updated_at=now_iso(),
                         usage=tracker.snapshot(), last_error=str(exc)[:300],
                         cache_fingerprint=_cache_fingerprint(root, book_hash))
        raise
    except Exception as exc:
        _manifest_update(root, book_hash, status="failed", updated_at=now_iso(),
                         usage=tracker.snapshot(), last_error=f"{type(exc).__name__}: {str(exc)[:300]}",
                         cache_fingerprint=_cache_fingerprint(root, book_hash))
        raise


# ── 出口 A：一键采纳（confirm 闸门 + 幂等 URI）────────────────────────────


def existing_materials_index() -> dict[str, dict[str, Any]]:
    """一次性加载当前有效素材索引（id → 行），避免多卡比对时重复全量扫描 materials.jsonl。"""
    return {str(m["id"]): m for m in materials_crud.list_materials() if m.get("id")}


def _material_row(
    pack: Mapping[str, Any],
    book_hash: str,
    title: str,
    ratio: float,
    existing_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    """设定卡 → (素材行, 现存同 id 素材行)；幂等 id 由 ``bible://`` URI 决定，``fetched_at`` 沿用既有行。"""
    card = pack["card"]
    proj = project_bible_item_to_material(card, sub_type=str(pack["sub_type"]), book_hash=book_hash,
                                          book_title=title, item_id=str(pack["item_id"]), grounding_ratio=ratio)
    uri = str(proj["origin"]["uri"])
    mid = material_model.make_material_id(SOURCE_ID, "text", uri)
    existing = existing_index.get(mid) if existing_index is not None else materials_crud.get_material(mid)
    row = material_model.make_material(
        mtype="text", source_id=SOURCE_ID, uri=uri,
        title=str(card.get("canonical") or card.get("name") or pack["item_id"]), payload=proj["payload"],
        fetched_at=str((existing or {}).get("fetched_at") or now_iso()))
    return row, existing


def _collection_name(title: Any) -> str:
    """集合名「《书名》· 逆向设定集」（书名按 ``MAX_NAME_CHARS`` 上限裁剪）。"""
    text = str(title or "").strip() or "未命名"
    room = max(1, collections_service.MAX_NAME_CHARS - len(f"《》{COLLECTION_SUFFIX}"))
    return f"《{text[:room]}》{COLLECTION_SUFFIX}"


def _collection(title: Any) -> str:
    """自动创建/复用集合 → 集合 id（同名复用，幂等）。"""
    name = _collection_name(title)
    for row in collections_service.list_collections():
        if row.get("name") == name:
            return str(row["id"])
    return str(collections_service.create_collection(name, COLLECTION_COLOR)["id"])


def _selection(payload: Mapping[str, Any]) -> set[tuple[str, str]] | None:
    """可选勾选集：``items=[{sub_type,item_id}]`` → 集合；缺省 None=全采。"""
    items = payload.get("items")
    if not isinstance(items, list):
        return None
    return {(str(i.get("sub_type") or ""), str(i.get("item_id") or i.get("id") or ""))
            for i in items if isinstance(i, Mapping)}


_CONFLICT_POLICIES: tuple[str, ...] = ("skip", "replace", "error")


def _same_material_content(existing: Mapping[str, Any], candidate: Mapping[str, Any]) -> bool:
    """比较两条素材行内容是否等价（忽略行级时间戳 fetched_at）。"""
    a = dict(material_model.normalize_material(dict(existing)) or existing)
    b = dict(material_model.normalize_material(dict(candidate)) or candidate)
    a.pop("fetched_at", None)
    b.pop("fetched_at", None)
    return a == b


def card_adopt_status(
    pack: Mapping[str, Any],
    book_hash: str,
    title: str,
    ratio: float,
    existing_index: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """单张设定卡与素材库的同步三态（纯读零写）：``none`` | ``synced`` | ``changed``。"""
    row, existing = _material_row(pack, book_hash, title, ratio, existing_index=existing_index)
    mid = str(row["id"])
    if existing is None:
        return {"status": "none", "material_id": ""}
    if _same_material_content(existing, row):
        return {"status": "synced", "material_id": mid}
    return {"status": "changed", "material_id": mid}


def adopt_diff(
    root: str | Path,
    book_hash: str,
    items: list[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """出口 A 冲突与变更预览（纯读零 LLM）：返回所选卡片的语义字段级前后差异。"""
    cards = bible_synthesize.load_cards(root, book_hash)
    wanted = _selection({"items": items}) if items is not None else None
    title = str(_load_json(_manifest_path(root, book_hash)).get("label") or book_hash)
    ratio = float(_load_json(bible_dir(root, book_hash) / SCORECARD_FILE).get("quote_grounding_ratio") or 0.0)
    chosen = [c for c in cards if wanted is None or (str(c["sub_type"]), str(c["item_id"])) in wanted]
    existing_index = existing_materials_index()
    rows: list[dict[str, Any]] = []
    new_cnt = synced_cnt = changed_cnt = 0
    for pack in chosen:
        candidate, existing = _material_row(pack, book_hash, title, ratio, existing_index=existing_index)
        mid = str(candidate["id"])
        card = pack["card"]
        label = str(card.get("canonical") or card.get("name") or pack["item_id"])
        if existing is None:
            new_cnt += 1
            rows.append({"sub_type": str(pack["sub_type"]), "item_id": str(pack["item_id"]),
                         "label": label, "material_id": "", "status": "none", "diffs": []})
        elif _same_material_content(existing, candidate):
            synced_cnt += 1
            rows.append({"sub_type": str(pack["sub_type"]), "item_id": str(pack["item_id"]),
                         "label": label, "material_id": mid, "status": "synced", "diffs": []})
        else:
            changed_cnt += 1
            rows.append({
                "sub_type": str(pack["sub_type"]), "item_id": str(pack["item_id"]),
                "label": label, "material_id": mid, "status": "changed",
                "diffs": diff_material_projection(existing, candidate),
            })
    return {
        "book_hash": str(book_hash),
        "items": rows,
        "summary": {"total": len(rows), "new": new_cnt, "synced": synced_cnt, "changed": changed_cnt},
    }


def _adopt_one(pack: Mapping[str, Any], book_hash: str, title: str, ratio: float,
               on_conflict: str,
               existing_index: Mapping[str, Mapping[str, Any]] | None = None) -> tuple[str, str | None, dict[str, Any] | None]:
    """采纳单张设定卡 → ``(status, material_id, conflict_info)``；status ∈ added|updated|skipped|conflict。"""
    row, existing = _material_row(pack, book_hash, title, ratio, existing_index=existing_index)
    mid = str(row["id"])
    if existing is None:
        return "added", materials_crud.add_material(row)["id"], None
    if _same_material_content(existing, row):
        materials_crud._notify_indexed(str(existing["id"]))
        return "skipped", str(existing["id"]), None
    if on_conflict == "skip":
        return "conflict", str(existing["id"]), {
            "sub_type": str(pack["sub_type"]), "item_id": str(pack["item_id"]), "material_id": mid,
        }
    if on_conflict == "replace":
        # 遵守 materials.jsonl append-only + immutable 红线：落墓碑再复活新快照
        materials_crud.delete_material(mid)
        return "updated", materials_crud.add_material(row)["id"], None
    raise ValueError(f"设定卡已采纳且内容已变更（可传 on_conflict='replace' 覆盖更新）: {pack['sub_type']}/{pack['item_id']}")


def adopt(root: str | Path, book_hash: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """出口 A：设定卡幂等入 ``#material``（需显式 ``confirm: true``；未确认则对 materials.jsonl 零写入）。

    ``on_conflict`` 控制已采纳卡内容变更时的默认行为（``skip``/``replace``/``error``）；
    ``per_item_policy``（可选映射 ``{"sub_type/item_id": "skip"|"replace"}``）支持差异抽屉逐卡覆盖。
    """
    payload = payload or {}
    if not payload.get("confirm"):
        raise ValueError("采纳入素材库需显式 confirm: true（未确认前对 materials.jsonl 零写入）")
    on_conflict = str(payload.get("on_conflict") or "skip").strip().lower()
    if on_conflict not in _CONFLICT_POLICIES:
        raise ValueError(f"on_conflict 取值非法: {on_conflict!r}（可选 {'/'.join(_CONFLICT_POLICIES)}）")
    per_raw = payload.get("per_item_policy")
    per_policy: dict[str, str] = {}
    if isinstance(per_raw, Mapping):
        for k, v in per_raw.items():
            pol = str(v or "").strip().lower()
            if pol not in _CONFLICT_POLICIES:
                raise ValueError(f"per_item_policy[{k!r}] 取值非法: {pol!r}")
            per_policy[str(k)] = pol
    _acquire(book_hash)
    try:
        cards = bible_synthesize.load_cards(root, book_hash)
        wanted = _selection(payload)
        title = str(payload.get("title") or (_load_json(_manifest_path(root, book_hash)).get("label") or book_hash))
        ratio = float(_load_json(bible_dir(root, book_hash) / SCORECARD_FILE).get("quote_grounding_ratio") or 0.0)
        chosen = [c for c in cards if wanted is None or (str(c["sub_type"]), str(c["item_id"])) in wanted]
        ids: list[str] = []
        added = updated = skipped = 0
        conflicts: list[dict[str, Any]] = []
        for c in chosen:
            key = f"{c['sub_type']}/{c['item_id']}"
            policy = per_policy.get(key, on_conflict)
            status, mid, conflict = _adopt_one(c, book_hash, title, ratio, policy)
            if mid:
                ids.append(mid)
            if status == "added":
                added += 1
            elif status == "updated":
                updated += 1
            elif status == "skipped":
                skipped += 1
            elif conflict is not None:
                conflicts.append(conflict)
        cid = _collection(title)
        if ids:
            collections_service.append_members(cid, ids)
        return {"book_hash": str(book_hash), "adopted": len(ids), "added": added, "updated": updated,
                "skipped": skipped, "conflicts": conflicts, "collection_id": cid,
                "material_ids": ids, "cards_total": len(cards)}
    finally:
        _release(book_hash)


# ── 出口 D：直通 #book 写作台（Codex + 伏笔注册表）─────────────────────────


def _existing_book_state(root: str | Path, slug: str) -> tuple[bool, list[Any], list[Any]]:
    if not slug:
        return False, [], []
    try:
        cards = codex_service.load_cards(root, slug)
        hooks = hooks_service.load_hooks(root, slug)
        return True, cards, hooks
    except book_store.BookNotFoundError:
        return False, [], []


def _hooks_pool(root: str | Path, book_hash: str, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hooks_card = next((c["card"] for c in cards if str(c.get("sub_type")) == "hook_ledger"), None)
    resolution = load_resolution(root, book_hash) or {}
    return bible_hooks_list(hooks_card, resolution)


def preview_book_import(
    root: str | Path,
    book_hash: str,
    *,
    slug: str = "",
    mode: str = "skeleton",
    on_conflict: str = "skip",
    items: list[Mapping[str, Any]] | None = None,
    hook_ids: list[str] | None = None,
) -> dict[str, Any]:
    """出口 D 零落盘 Dry-Run 预检：列出待写入的 Codex 卡与伏笔动作清单（纯读零 LLM）。"""
    mode = str(mode or "skeleton").strip().lower()
    if mode not in IMPORT_MODES:
        raise ValueError(f"导入模式非法: {mode!r}（可选 {'/'.join(IMPORT_MODES)}）")
    on_conflict = str(on_conflict or "skip").strip().lower()
    if on_conflict not in ("skip", "replace"):
        raise ValueError(f"on_conflict 取值非法: {on_conflict!r}（可选 skip/replace）")
    cards = bible_synthesize.load_cards(root, book_hash)
    title = str(_load_json(_manifest_path(root, book_hash)).get("label") or book_hash)
    wanted = _selection({"items": items}) if items is not None else None
    book_exists, existing_codex, existing_hooks = _existing_book_state(root, slug)
    by_uri_codex = {str(c.extra.get("source_uri") or ""): c for c in existing_codex if c.extra.get("source_uri")}
    by_uri_hooks = {str(h.source_uri): h for h in existing_hooks if h.source_uri}

    codex_rows: list[dict[str, Any]] = []
    counts = {"create": 0, "update": 0, "skip": 0, "rename_create": 0, "unsupported": 0}
    working_existing = list(existing_codex)
    for pack in cards:
        st, iid = str(pack["sub_type"]), str(pack["item_id"])
        if wanted is not None and (st, iid) not in wanted:
            continue
        card = pack["card"]
        label = str(card.get("canonical") or card.get("name") or iid)
        ctype = codex_type_for_bible_card(st, card)
        if ctype is None:
            counts["unsupported"] += 1
            continue
        source_uri = f"bible://{book_hash}/{st}/{iid}"
        base_id = sanitize_codex_id(st, iid)
        target_id, relation, renamed_from = resolve_codex_id(base_id, source_uri, working_existing)
        projected = project_bible_card_to_entity(
            card, sub_type=st, item_id=iid, book_hash=book_hash, book_title=title,
            mode=mode, target_id=target_id,
        )
        assert projected is not None
        if relation == "same_source":
            prev = by_uri_codex.get(source_uri)
            same_sha = bool(prev and prev.extra.get("source_sha256") == projected.extra.get("source_sha256"))
            action = "skip" if (same_sha or on_conflict == "skip") else "update"
        else:
            action = relation
            working_existing.append(projected)
        counts[action] += 1
        codex_rows.append({
            "sub_type": st, "item_id": iid, "label": label,
            "codex_type": ctype, "codex_id": target_id,
            "action": action, "renamed_from": renamed_from,
        })

    all_hooks = _hooks_pool(root, book_hash, cards)
    selected_set = set(hook_ids) if hook_ids is not None else {h["id"] for h in all_hooks if h["tier"] == "major"}
    hook_rows: list[dict[str, Any]] = []
    hook_counts = {"create": 0, "update": 0, "skip": 0}
    for h in all_hooks:
        src_uri = f"bible://{book_hash}/hook_ledger/{h['id']}"
        prev_h = by_uri_hooks.get(src_uri)
        selected = h["id"] in selected_set
        action = ("update" if on_conflict == "replace" else "skip") if prev_h is not None else "create"
        if selected:
            hook_counts[action] += 1
        hook_rows.append({
            **h, "selected": selected, "action": action,
            "existing_hook_id": prev_h.id if prev_h else "",
        })
    return {
        "book_hash": str(book_hash), "slug": slug, "book_exists": book_exists,
        "mode": mode, "on_conflict": on_conflict,
        "codex": codex_rows, "codex_counts": counts,
        "hooks": hook_rows[:MAX_HOOKS_PER_IMPORT], "hooks_total": len(all_hooks),
        "hook_counts": hook_counts,
    }


def import_to_book(root: str | Path, book_hash: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """出口 D：将 Story Bible 设定卡与主干伏笔事务性导入 `#book` 写作台（需 ``confirm: true``）。"""
    payload = payload or {}
    if not payload.get("confirm"):
        raise ValueError("导入写作台需显式 confirm: true（未确认前对书稿目录零写入）")
    slug = str(payload.get("slug") or "").strip()
    if not slug:
        raise ValueError("缺少必填字段 slug（目标书稿标识）")
    mode = str(payload.get("mode") or "skeleton").strip().lower()
    if mode not in IMPORT_MODES:
        raise ValueError(f"导入模式非法: {mode!r}（可选 {'/'.join(IMPORT_MODES)}）")
    on_conflict = str(payload.get("on_conflict") or "skip").strip().lower()
    if on_conflict not in ("skip", "replace"):
        raise ValueError(f"on_conflict 取值非法: {on_conflict!r}（可选 skip/replace）")
    hook_ids_raw = payload.get("hook_ids")
    if hook_ids_raw is not None:
        if not isinstance(hook_ids_raw, list):
            raise ValueError("hook_ids 须为字符串数组")
        if len(hook_ids_raw) > MAX_HOOKS_PER_IMPORT:
            raise ValueError(f"单次导入伏笔不得超过 {MAX_HOOKS_PER_IMPORT} 条")

    _acquire(book_hash)
    try:
        book_created = False
        initial_node_id = ""
        create_spec = payload.get("create_book")
        if isinstance(create_spec, Mapping) and create_spec:
            btitle = str(create_spec.get("title") or "").strip()
            if not btitle:
                raise ValueError("create_book 缺少必填字段 title")
            bkind = str(create_spec.get("kind") or "novel").strip() or "novel"
            book_store.create_book(root, slug, btitle, kind=bkind)
            book_created = True
            from ...core.tree.model import NodeMeta

            ch_res = book_store.create_node(
                root,
                slug,
                None,
                NodeMeta(id="", title="第一章", kind="chapter"),
            )
            initial_node_id = str(ch_res.get("node_id") or "")
            if initial_node_id:
                nv = book_store.load_node(root, slug, initial_node_id)
                book_store.save_node(
                    root,
                    slug,
                    initial_node_id,
                    "<!-- ms:scene s01 title=开篇 -->\n\n<!-- /ms:scene -->\n",
                    nv.sha256,
                )

        cards = bible_synthesize.load_cards(root, book_hash)
        title = str(payload.get("title") or (_load_json(_manifest_path(root, book_hash)).get("label") or book_hash))
        wanted = _selection(payload)
        existing_codex = codex_service.load_cards(root, slug)
        by_uri_codex = {str(c.extra.get("source_uri") or ""): c for c in existing_codex if c.extra.get("source_uri")}

        created = updated = skipped = renamed = 0
        codex_ids: list[str] = []
        entity_id_map: dict[str, str] = {}
        for prev in existing_codex:
            suri = str(prev.extra.get("source_uri") or "")
            if suri.startswith(f"bible://{book_hash}/character/"):
                entity_id_map[suri.split("/")[-1]] = prev.id
                entity_id_map[prev.name] = prev.id

        working_existing = list(existing_codex)
        for pack in cards:
            st, iid = str(pack["sub_type"]), str(pack["item_id"])
            if wanted is not None and (st, iid) not in wanted:
                continue
            card = pack["card"]
            if codex_type_for_bible_card(st, card) is None:
                continue
            source_uri = f"bible://{book_hash}/{st}/{iid}"
            base_id = sanitize_codex_id(st, iid)
            target_id, relation, _ = resolve_codex_id(base_id, source_uri, working_existing)
            entity = project_bible_card_to_entity(
                card, sub_type=st, item_id=iid, book_hash=book_hash, book_title=title,
                mode=mode, target_id=target_id,
            )
            if entity is None:
                continue
            if st == "character":
                entity_id_map[iid] = target_id
                entity_id_map[entity.name] = target_id
            if relation == "same_source":
                prev = by_uri_codex.get(source_uri)
                same_sha = bool(prev and prev.extra.get("source_sha256") == entity.extra.get("source_sha256"))
                if same_sha or on_conflict == "skip":
                    skipped += 1
                    codex_ids.append(target_id)
                    continue
                codex_service.save_card(root, slug, entity)
                updated += 1
                codex_ids.append(target_id)
            else:
                codex_service.save_card(root, slug, entity)
                working_existing.append(entity)
                created += 1
                if relation == "rename_create":
                    renamed += 1
                codex_ids.append(target_id)

        h_created = h_updated = h_skipped = 0
        imported_hook_ids: list[str] = []
        if hook_ids_raw:
            pool = {h["id"]: h for h in _hooks_pool(root, book_hash, cards)}
            existing_hooks = hooks_service.load_hooks(root, slug)
            by_uri_hooks = {str(h.source_uri): h for h in existing_hooks if h.source_uri}
            working_hooks = list(existing_hooks)
            for raw_hid in hook_ids_raw:
                src = pool.get(str(raw_hid))
                if src is None:
                    continue
                suri = f"bible://{book_hash}/hook_ledger/{src['id']}"
                prev_h = by_uri_hooks.get(suri)
                if prev_h is not None:
                    if on_conflict == "skip":
                        h_skipped += 1
                        imported_hook_ids.append(prev_h.id)
                        continue
                    rec = project_bible_hook_to_record(
                        src, hook_id=prev_h.id, book_hash=book_hash, book_title=title,
                        entity_id_map=entity_id_map,
                    )
                    hooks_service.save_hook(root, slug, rec.to_dict())
                    h_updated += 1
                    imported_hook_ids.append(prev_h.id)
                else:
                    new_hid = hooks_service.next_hook_id(working_hooks)
                    rec = project_bible_hook_to_record(
                        src, hook_id=new_hid, book_hash=book_hash, book_title=title,
                        entity_id_map=entity_id_map,
                    )
                    hooks_service.save_hook(root, slug, rec.to_dict())
                    working_hooks.append(rec)
                    h_created += 1
                    imported_hook_ids.append(new_hid)

        codex_service.rebuild_index(root, slug)
        out: dict[str, Any] = {
            "book_hash": str(book_hash), "slug": slug, "book_created": book_created,
            "initial_node_id": initial_node_id,
            "codex": {"created": created, "updated": updated, "skipped": skipped,
                      "renamed": renamed, "ids": codex_ids},
            "hooks": {"created": h_created, "updated": h_updated, "skipped": h_skipped,
                      "ids": imported_hook_ids},
            "jump_hash": f"#book?slug={slug}&tab=codex",
        }
        if created + updated + h_created + h_updated == 0:
            out["warning"] = "未投射任何设定卡或伏笔（设定集尚无可用卡片，请先完成设定集抽取与合成）"
        return out
    finally:
        _release(book_hash)
