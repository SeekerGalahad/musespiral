"""书籍取文与提炼管线服务（L3 编排门面，Phase 5C-4 Slice 2 自 1,363 行拆分）。

子模块分工：
  - `book_fetch_material.py`：常量、路径安全门、入参校验、素材行构造与 `_adopt`
  - `book_fetch_digest.py`：AI 章节提炼续跑循环与 `agent_runs` 进度回填
  - `book_fetch_runner.py`：`run_fetch_with_client` 取文主执行体
  - `book_fetch_export.py`：整书导出 UTF-8 TXT 与自动注册本地书架
  - `book_fetch_search.py`：跨源搜索去重归并、流式消费与任务提交
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from ..infra.bookengine import BookEngineClient, BookEngineUnavailable
from ..infra.engine_select import get_engine_client
from ..jobs.runner import JobFailure
from .book_fetch_digest import (
    MAX_CONSECUTIVE_AI_DEGRADES,
    ChatFn,
    _chapter_prompt,
    _chat_step,
    _digest_loop,
    _finish_progress_run,
    _run_digest_pass,
)
from .book_fetch_export import (
    _normalize_toc_chapters,
    export_book_txt_with_client,
    submit_export_txt_with_client,
)
from .book_fetch_material import (
    BOOK_BUNDLE_MAX_CHAPTERS,
    BOOK_CACHE_DIR,
    BOOK_EXPORT_MAX_CHAPTERS,
    BOOK_SOURCE_ID,
    BOOK_URI_SCHEME,
    BookFetchError,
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
    resolve_original_ref,
)
from .book_fetch_runner import run_fetch_with_client
from .book_fetch_search import (
    SEARCH_ITEMS_CAP,
    SEARCH_PAGE_SIZE,
    _merge_search_result,
    dedupe_search_items,
    run_search_stream_with_client,
    run_search_with_client,
    submit_search_with_client,
)


def run_fetch(
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]],
    *,
    digest: bool = True,
    mode: str = "chapters",
    client: BookEngineClient | None = None,
    chat_fn: ChatFn | None = None,
    on_phase: Callable[[str], None] | None = None,
    job_id: str = "book_fetch",
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """取文全链 → 计数 result（正文不进 job result）。"""
    cli = client if client is not None else get_engine_client()
    return run_fetch_with_client(
        source_url, book_url, book, chapters,
        digest=digest, mode=mode, cli=cli, chat_fn=chat_fn,
        on_phase=on_phase, job_id=job_id, should_stop=should_stop,
    )


def job_fn(
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: list[dict[str, Any]],
    *,
    digest: bool = True,
    mode: str = "chapters",
    runner: Any = None,
    client: BookEngineClient | None = None,
    chat_fn: ChatFn | None = None,
) -> Callable[[str], dict[str, Any]]:
    """把一次取文包成 jobs 闭包（runner 调 fn(job_id)；job_id 即 AI run_id）。"""

    def _run(job_id: str) -> dict[str, Any]:
        def _phase(text: str) -> None:
            if runner is not None:
                runner.set_phase(job_id, text)

        def _should_stop() -> bool:
            return bool(runner is not None and runner.is_cancelled(job_id))

        result = run_fetch(
            source_url,
            book_url,
            book,
            chapters,
            digest=digest,
            mode=mode,
            client=client,
            chat_fn=chat_fn,
            on_phase=_phase,
            job_id=job_id,
            should_stop=_should_stop,
        )
        if result.get("status") == "failed":
            raise JobFailure(str(result.get("error") or "取文失败"), result=result)
        return result

    return _run


def submit_to_runner(
    runner: Any,
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]],
    *,
    digest: bool = True,
    mode: str = "chapters",
    client: BookEngineClient | None = None,
) -> dict[str, Any]:
    """提交一次取文 job（kind=book_fetch）→ {job_id}。"""
    if not isinstance(source_url, str) or not source_url.strip():
        raise BookFetchError("缺少必填字段 sourceUrl（书源地址）")
    if not isinstance(book_url, str) or not book_url.strip():
        raise BookFetchError("缺少必填字段 bookUrl（书籍详情页地址）")
    items = _check_chapters_input(chapters, digest=digest, mode=mode)
    _check_book_meta(book)
    cli = client if client is not None else get_engine_client()
    if not cli.available():
        raise BookEngineUnavailable(
            "bookengine 未就绪——取文暂不可用（引擎服务 R1-R2 建设中或未运行）"
        )
    fn = job_fn(
        source_url.strip(),
        book_url.strip(),
        book,
        items,
        digest=digest,
        mode=mode,
        runner=runner,
        client=cli,
    )
    job_id = runner.submit(
        "book_fetch",
        {
            "sourceUrl": source_url.strip(),
            "bookUrl": book_url.strip(),
            "book": {"name": book["name"], "author": book.get("author") or ""},
            "chapters": items if mode == "chapters" else len(items),
            "digest": bool(digest),
            "mode": mode,
        },
        fn,
    )
    return {"job_id": job_id}


def export_book_txt(
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]] | None = None,
    *,
    register_local: bool = True,
    client: BookEngineClient | None = None,
    on_phase: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    cli = client if client is not None else get_engine_client()
    return export_book_txt_with_client(
        source_url, book_url, book, chapters,
        register_local=register_local, cli=cli, on_phase=on_phase, should_stop=should_stop,
    )


def submit_export_txt(
    runner: Any,
    source_url: str,
    book_url: str,
    book: dict[str, Any],
    chapters: Sequence[dict[str, Any]] | None = None,
    *,
    register_local: bool = True,
    client: BookEngineClient | None = None,
) -> dict[str, Any]:
    cli = client if client is not None else get_engine_client()
    return submit_export_txt_with_client(
        runner, source_url, book_url, book, chapters, register_local=register_local, cli=cli,
    )


def run_search(
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    client: BookEngineClient | None = None,
) -> dict[str, Any]:
    cli = client if client is not None else get_engine_client()
    return run_search_with_client(key, sources=sources, page=page, mode=mode, cli=cli)


def run_search_stream(
    runner: Any,
    job_id: str,
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    client: BookEngineClient | None = None,
) -> dict[str, Any]:
    cli = client if client is not None else get_engine_client()
    return run_search_stream_with_client(
        runner, job_id, key, sources=sources, page=page, mode=mode, cli=cli,
    )


def submit_search(
    runner: Any,
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    client: BookEngineClient | None = None,
) -> dict[str, Any]:
    cli = client if client is not None else get_engine_client()
    return submit_search_with_client(
        runner, key, sources=sources, page=page, mode=mode, cli=cli,
    )


__all__ = [
    "BOOK_BUNDLE_MAX_CHAPTERS",
    "BOOK_CACHE_DIR",
    "BOOK_EXPORT_MAX_CHAPTERS",
    "BOOK_SOURCE_ID",
    "BOOK_URI_SCHEME",
    "MAX_CONSECUTIVE_AI_DEGRADES",
    "SEARCH_ITEMS_CAP",
    "SEARCH_PAGE_SIZE",
    "BookFetchError",
    "cache_root",
    "chapter_cache_rel",
    "dedupe_search_items",
    "export_book_txt",
    "job_fn",
    "resolve_original_ref",
    "run_fetch",
    "run_search",
    "run_search_stream",
    "submit_export_txt",
    "submit_search",
    "submit_to_runner",
]
