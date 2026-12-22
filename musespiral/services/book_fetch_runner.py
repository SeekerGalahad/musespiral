"""书籍取文主执行体 run_fetch_with_client（自 book_fetch_service.py 拆分）。"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..core.agent.plans_builtin import build_book_digest
from ..core.booksource.clean import clean_chapter
from ..infra.ai import ai_configured
from ..infra.bookengine import BookEngineClient, BookEngineUnavailable
from ..infra.storage.filesystem import atomic_write_bytes as _atomic_write
from ..jobs.store import now_iso as _now_iso
from .agent_service import open_attached_run
from .book_fetch_digest import ChatFn, _digest_loop, _finish_progress_run
from .book_fetch_material import (
    _adopt,
    _book_hash,
    _check_book_meta,
    _check_chapters_input,
    _make_book_bundle_material,
    _make_chapter_material,
    _make_synthesis_material,
    _source_name,
    cache_root,
    chapter_cache_rel,
)


def run_fetch_with_client(
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]],
    *,
    digest: bool = True,
    mode: str = "chapters",
    cli: BookEngineClient,
    chat_fn: ChatFn | None = None,
    on_phase: Callable[[str], None] | None = None,
    job_id: str = "book_fetch",
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """取文全链 → 计数 result（正文不进 job result）。"""
    items = _check_chapters_input(chapters, digest=digest, mode=mode)
    book_meta = _check_book_meta(book)
    book_hash = _book_hash(source_url, book_url)
    total = len(items)

    def _stopped() -> bool:
        return bool(should_stop is not None and should_stop())

    fetched: list[dict[str, Any]] = []
    fetch_failed: list[dict[str, Any]] = []
    for i, chapter in enumerate(items, 1):
        if _stopped():
            break
        index, title, url = chapter["index"], chapter["title"].strip(), chapter["url"].strip()
        if on_phase is not None:
            on_phase(f"取文 {i}/{total} 第 {index} 章")
        rel = chapter_cache_rel(book_hash, index, title)
        path = cache_root() / rel
        cleaned = ""
        if mode == "bundle" and path.is_file():
            try:
                cached = path.read_text(encoding="utf-8", errors="replace").strip()
                if cached:
                    cleaned = cached
            except OSError:
                cleaned = ""
        if not cleaned:
            try:
                payload = cli.content(source_url, book_url, url)
                text = payload.get("content")
                if not isinstance(text, str) or not text.strip():
                    raise BookEngineUnavailable("引擎返回空正文")
                cleaned = clean_chapter(text)
                if not cleaned:
                    raise BookEngineUnavailable("清洗后正文为空")
            except BookEngineUnavailable as exc:
                fetch_failed.append({"index": index, "title": title, "error": str(exc)})
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, cleaned.encode("utf-8"))
        fetched.append(
            {"index": index, "title": title, "url": url, "cleaned": cleaned, "cache_rel": rel}
        )

    cancelled = _stopped()
    if not fetched:
        if cancelled:
            return {
                "ok": True,
                "status": "done",
                "cancelled": True,
                "book": book_meta,
                "chapters_total": total,
                "fetched_n": 0,
                "fetch_failed": fetch_failed,
                "distilled_n": 0,
                "degraded_n": 0,
                "raw_n": 0,
                "materials": [],
                "synthesis": None,
                "skipped": [],
                "note": f"用户取消：已入库 0 章，未完成 {total - len(fetch_failed)} 章已放弃",
            }
        sample = "；".join(f"第 {r['index']} 章: {r['error']}" for r in fetch_failed[:3])
        return {
            "ok": False,
            "status": "failed",
            "book": book_meta,
            "chapters_total": total,
            "fetched_n": 0,
            "fetch_failed": fetch_failed,
            "error": f"全部 {total} 章取文失败（{sample}…）",
        }

    book_meta_full = {**book_meta, "source_name": _source_name(source_url)}

    if mode == "bundle":
        fetched_at = _now_iso()
        row = _make_book_bundle_material(
            source_url=source_url,
            book_url=book_url,
            book_hash=book_hash,
            book_meta=book_meta_full,
            fetched=fetched,
            total_chapters=total,
            fetched_at=fetched_at,
        )
        mid, outcome = _adopt(row)
        bundle_result: dict[str, Any] = {
            "ok": True,
            "status": "done",
            "mode": "bundle",
            "book": book_meta_full,
            "chapters_total": total,
            "fetched_n": len(fetched),
            "fetch_failed": fetch_failed,
            "distilled_n": 0,
            "degraded_n": 0,
            "raw_n": len(fetched),
            "materials": [mid] if outcome == "added" else [],
            "bundle_id": mid,
            "synthesis": None,
            "skipped": [0] if outcome == "conflict" else [],
        }
        if cancelled:
            bundle_result["cancelled"] = True
            bundle_result["note"] = f"用户取消：整书聚合包已缓存 {len(fetched)}/{total} 章"
        return bundle_result

    cards: dict[int, str] = {}
    degraded: list[dict[str, Any]] = []
    synthesis_text: str | None = None
    note = ""
    if digest and not cancelled:
        if ai_configured("chapter_digest"):
            open_attached_run(
                job_id,
                build_book_digest([{"url": ch["url"], "title": ch["title"]} for ch in fetched]),
            )
            try:
                cards, degraded, synthesis_text, progress_steps = _digest_loop(
                    fetched,
                    job_id=job_id,
                    chat_fn=chat_fn,
                    on_phase=on_phase,
                    should_stop=should_stop,
                )
            except BaseException as exc:
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                _finish_progress_run(job_id, {}, None, [], error=str(exc) or "提炼异常")
                raise
            _finish_progress_run(job_id, cards, synthesis_text, progress_steps)
        else:
            note = "AI 未配置（chapter_digest 无可用档案），全部章节按原始文本入库"
    elif not digest:
        note = "未开启 AI 提炼，全部章节按原始文本入库"

    cancelled = _stopped()
    fetched_at = _now_iso()
    material_ids: list[str] = []
    skipped: list[int] = []
    for chapter in fetched:
        index = chapter["index"]
        card = cards.get(index)
        distilled = card is not None
        if cancelled and not distilled:
            continue
        row = _make_chapter_material(
            source_url=source_url,
            book_hash=book_hash,
            book_meta=book_meta_full,
            index=index,
            title=chapter["title"],
            body=card if distilled else chapter["cleaned"],
            distilled=distilled,
            cache_rel_path=chapter["cache_rel"],
            original_chars=len(chapter["cleaned"]),
            fetched_at=fetched_at,
        )
        mid, outcome = _adopt(row)
        (skipped if outcome == "conflict" else material_ids).append(
            index if outcome == "conflict" else mid
        )
    synthesis_out: dict[str, Any] | None = None
    if synthesis_text:
        row = _make_synthesis_material(
            source_url=source_url,
            book_hash=book_hash,
            book_meta=book_meta_full,
            chapter_count=len(cards),
            body=synthesis_text,
            fetched_at=fetched_at,
        )
        mid, outcome = _adopt(row)
        if outcome == "added":
            synthesis_out = {"id": mid, "chars": len(synthesis_text)}
        else:
            skipped.append(-1)

    degraded_indexes = {r["index"] for r in degraded}
    landed_indexes = set(cards) if cancelled else {f["index"] for f in fetched}
    raw_n = sum(1 for f in fetched if f["index"] not in cards and f["index"] in landed_indexes)
    result: dict[str, Any] = {
        "ok": True,
        "status": "done",
        "book": book_meta_full,
        "chapters_total": total,
        "fetched_n": len(fetched),
        "fetch_failed": fetch_failed,
        "distilled_n": len(cards),
        "degraded_n": sum(1 for f in fetched if f["index"] in degraded_indexes),
        "raw_n": raw_n,
        "materials": material_ids,
        "synthesis": synthesis_out,
        "skipped": skipped,
    }
    if cancelled:
        abandoned = total - len(material_ids) - len(fetch_failed) - len(skipped)
        result["cancelled"] = True
        cancel_note = f"用户取消：已入库 {len(material_ids)} 章，未完成 {abandoned} 章已放弃"
        note = f"{note}；{cancel_note}" if note else cancel_note
    if note:
        result["note"] = note
    return result
