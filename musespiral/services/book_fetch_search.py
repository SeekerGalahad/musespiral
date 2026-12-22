"""书源聚合搜索去重、流式消费与任务提交（自 book_fetch_service.py 拆分）。"""
from __future__ import annotations

from typing import Any

from ..infra.bookengine import BookEngineClient, BookEngineUnavailable
from .book_fetch_material import BookFetchError

SEARCH_ITEMS_CAP = 2000
SEARCH_PAGE_SIZE = 30
_VARIANT_CAP = 12


def dedupe_search_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """跨源归并：按 (name, author) 分组 → 唯一书组 + variants 源清单。"""
    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for it in rows:
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        author = str(it.get("author") or "").strip()
        k = f"{name}\x1f{author}"
        v = {
            "name": name,
            "author": author,
            "origin": str(it.get("origin") or ""),
            "originName": str(it.get("originName") or it.get("origin") or ""),
            "bookUrl": str(it.get("bookUrl") or ""),
        }
        g = groups.get(k)
        if g is None:
            g = dict(it)
            g["variants"] = [v]
            g["sourceCount"] = 1
            groups[k] = g
            order.append(k)
            continue
        g["sourceCount"] = g["sourceCount"] + 1
        if len(g["variants"]) < _VARIANT_CAP:
            g["variants"].append(v)
    for g in groups.values():
        intro = g.get("intro")
        if isinstance(intro, str) and len(intro) > 400:
            g["intro"] = intro[:400] + "…"
    return [groups[k] for k in order]


def _merge_search_result(
    key: str, page: int, mode: str, rows: list[dict[str, Any]], searched: int
) -> dict[str, Any]:
    """搜索 result 统一形状：items=去重组（截 CAP）+ total/unique 诚实计数。"""
    groups = dedupe_search_items(rows)
    return {
        "ok": True,
        "key": key,
        "page": int(page),
        "mode": mode,
        "items": groups[:SEARCH_ITEMS_CAP],
        "total": len(rows),
        "unique": len(groups),
        "searched": searched,
    }


def run_search_with_client(
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    cli: BookEngineClient,
) -> dict[str, Any]:
    """聚合搜索一次（引擎代理）→ 计数 result（items 截断 SEARCH_ITEMS_CAP）。"""
    payload = cli.search(key, sources=sources, page=page)
    items = payload.get("items")
    rows = [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []
    return _merge_search_result(key, page, mode, rows, int(payload.get("searched", 0) or 0))


def run_search_stream_with_client(
    runner: Any,
    job_id: str,
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    cli: BookEngineClient,
) -> dict[str, Any]:
    """流式搜索 job 体：消费引擎 SSE 逐批，partial result 写回 running 行。"""
    items: list[dict[str, Any]] = []
    searched = 0
    for event in cli.search_stream(key, sources=sources, page=page, mode=mode):
        if event.get("type") == "batch":
            batch = event.get("items")
            if isinstance(batch, list):
                items.extend(it for it in batch if isinstance(it, dict))
            searched += 1
            runner.update_result(
                job_id,
                dict(_merge_search_result(key, page, mode, items, searched), partial=True),
            )
        elif event.get("type") == "done":
            searched = int(event.get("searched", searched) or searched)
    return _merge_search_result(key, page, mode, items, searched)


def submit_search_with_client(
    runner: Any,
    key: str,
    *,
    sources: Any = "all",
    page: int = 1,
    mode: str = "parallel",
    cli: BookEngineClient,
) -> dict[str, Any]:
    """提交一次搜索 job（kind=book_search）→ {job_id}。"""
    if not isinstance(key, str) or not key.strip():
        raise BookFetchError("缺少必填字段 key（搜索关键词）")
    if mode not in ("parallel", "serial"):
        raise BookFetchError("mode 必须是 parallel 或 serial")
    if not cli.available():
        raise BookEngineUnavailable(
            "bookengine 未就绪——搜索暂不可用（引擎服务 R1-R2 建设中或未运行）"
        )

    def _run(job_id: str) -> dict[str, Any]:
        return run_search_stream_with_client(
            runner, job_id, key.strip(), sources=sources, page=page, mode=mode, cli=cli
        )

    job_id = runner.submit(
        "book_search",
        {"key": key.strip(), "sources": sources, "page": page, "mode": mode},
        _run,
    )
    return {"job_id": job_id}
