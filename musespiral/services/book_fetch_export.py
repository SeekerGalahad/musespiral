"""整书导出 UTF-8 TXT 与自动注册本地书架（自 book_fetch_service.py 拆分）。"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..core.booksource.clean import clean_chapter
from ..core.localbook.export import build_export_filename, format_book_txt
from ..infra.bookengine import BookEngineClient, BookEngineUnavailable
from ..infra.storage.filesystem import atomic_write_bytes as _atomic_write
from ..jobs.runner import JobFailure
from .book_fetch_material import (
    BOOK_EXPORT_MAX_CHAPTERS,
    BookFetchError,
    _book_hash,
    _check_book_meta,
    _check_chapters_input,
    cache_root,
    chapter_cache_rel,
)


def _normalize_toc_chapters(raw_chapters: Any) -> list[dict[str, Any]]:
    """将引擎目录输出规整为 [{url, index, title}]（截断至 BOOK_EXPORT_MAX_CHAPTERS）。"""
    if not isinstance(raw_chapters, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for pos, ch in enumerate(raw_chapters, 1):
        if not isinstance(ch, dict):
            continue
        url = str(ch.get("url") or "").strip()
        title = str(ch.get("title") or "").strip() or f"第{pos}章"
        if not url:
            continue
        idx = ch.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
            idx = pos
        while idx in seen:
            idx += 1
        seen.add(idx)
        out.append({"url": url, "index": idx, "title": title})
        if len(out) >= BOOK_EXPORT_MAX_CHAPTERS:
            break
    return out


def export_book_txt_with_client(
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]] | None = None,
    *,
    register_local: bool = True,
    cli: BookEngineClient,
    on_phase: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """逐章取文（优先复用 book_cache）→ 合并标准 UTF-8 TXT → 可选注册本地书架。"""
    from . import localbook_service

    book_meta = _check_book_meta(book)
    book_hash = _book_hash(source_url, book_url)

    def _stopped() -> bool:
        return bool(should_stop is not None and should_stop())

    if chapters:
        items = _check_chapters_input(
            chapters, digest=False, mode="chapters", max_override=BOOK_EXPORT_MAX_CHAPTERS
        )
    else:
        if on_phase is not None:
            on_phase("获取全书目录")
        toc_payload = cli.toc(source_url, book_url)
        items = _normalize_toc_chapters(toc_payload.get("chapters"))
        if not items:
            return {
                "ok": False,
                "status": "failed",
                "book_hash": book_hash,
                "error": "目录为空，无可导出章节",
            }

    total = len(items)
    fetched: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for i, chapter in enumerate(items, 1):
        if _stopped():
            break
        index, title, url = chapter["index"], chapter["title"].strip(), chapter["url"].strip()
        if on_phase is not None:
            on_phase(f"导出拉取 {i}/{total} 第 {index} 章")
        rel = chapter_cache_rel(book_hash, index, title)
        cpath = cache_root() / rel
        cleaned = ""
        if cpath.is_file():
            try:
                cached = cpath.read_text(encoding="utf-8", errors="replace").strip()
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
                failed.append({"index": index, "title": title, "reason": str(exc)})
                continue
            cpath.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(cpath, cleaned.encode("utf-8"))
        fetched.append({"index": index, "title": title, "cleaned": cleaned})

    cancelled = _stopped()
    if not fetched:
        if cancelled:
            return {
                "ok": True,
                "status": "done",
                "cancelled": True,
                "book_hash": book_hash,
                "filename": "",
                "localbook_id": None,
                "chapters_total": total,
                "chapters_ok": 0,
                "failed": failed,
                "bytes": 0,
                "download_url": "",
            }
        sample = "；".join(f"第 {r['index']} 章: {r['reason']}" for r in failed[:3])
        return {
            "ok": False,
            "status": "failed",
            "book_hash": book_hash,
            "chapters_total": total,
            "chapters_ok": 0,
            "failed": failed,
            "error": f"全部 {total} 章取文失败（{sample}…）",
        }

    if on_phase is not None:
        on_phase("合并写出 UTF-8 TXT")
    merged_text = format_book_txt(
        book_meta["name"],
        fetched,
        author=book_meta["author"],
    )
    merged_bytes = merged_text.encode("utf-8")

    out_dir = localbook_service.exported_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = build_export_filename(book_hash, book_meta["name"])
    out_path = out_dir / filename
    _atomic_write(out_path, merged_bytes)

    localbook_id: str | None = None
    if register_local:
        if on_phase is not None:
            on_phase("注册至本地书架")
        reg = localbook_service.add_book(
            str(out_path),
            title=book_meta["name"],
            author=book_meta["author"],
        )
        localbook_id = str(reg.get("id") or "") or None

    out: dict[str, Any] = {
        "ok": True,
        "status": "done",
        "book_hash": book_hash,
        "filename": filename,
        "localbook_id": localbook_id,
        "chapters_total": total,
        "chapters_ok": len(fetched),
        "failed": failed,
        "bytes": len(merged_bytes),
        "download_url": f"/api/book/export/file?id={localbook_id}" if localbook_id else "",
    }
    if cancelled:
        out["cancelled"] = True
    return out


def submit_export_txt_with_client(
    runner: Any,
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]] | None = None,
    *,
    register_local: bool = True,
    cli: BookEngineClient,
) -> dict[str, Any]:
    """提交一次整书导出 TXT job（kind=book_export_txt）→ {job_id}。"""
    if not isinstance(source_url, str) or not source_url.strip():
        raise BookFetchError("缺少必填字段 sourceUrl（书源地址）")
    if not isinstance(book_url, str) or not book_url.strip():
        raise BookFetchError("缺少必填字段 bookUrl（书籍详情页地址）")
    book_meta = _check_book_meta(book)
    checked_chapters: list[dict[str, Any]] | None = None
    if chapters is not None:
        if not isinstance(chapters, (list, tuple)):
            raise BookFetchError("chapters 必须是章节数组或省略")
        if len(chapters) > 0:
            checked_chapters = _check_chapters_input(
                chapters,
                digest=False,
                mode="chapters",
                max_override=BOOK_EXPORT_MAX_CHAPTERS,
            )
    if not cli.available():
        raise BookEngineUnavailable(
            "bookengine 未就绪——导出暂不可用（引擎服务未运行）"
        )

    def _run(job_id: str) -> dict[str, Any]:
        def _phase(text: str) -> None:
            if runner is not None:
                runner.set_phase(job_id, text)

        def _stop() -> bool:
            return bool(runner is not None and runner.is_cancelled(job_id))

        result = export_book_txt_with_client(
            source_url.strip(),
            book_url.strip(),
            book_meta,
            checked_chapters,
            register_local=register_local,
            cli=cli,
            on_phase=_phase,
            should_stop=_stop,
        )
        if result.get("status") == "failed":
            raise JobFailure(str(result.get("error") or "导出 TXT 失败"), result=result)
        return result

    job_id = runner.submit(
        "book_export_txt",
        {
            "sourceUrl": source_url.strip(),
            "bookUrl": book_url.strip(),
            "book": book_meta,
            "chapters_count": len(checked_chapters) if checked_chapters else 0,
            "register_local": bool(register_local),
        },
        _run,
    )
    return {"job_id": job_id}
