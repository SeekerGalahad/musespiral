"""本地书架读面与下架：列表、详情、目录、单章现读现切、下架。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.localbook import toc as lb_toc
from ...core.localbook.reader import slice_chapter
from .storage import (
    LocalBookError,
    _book_dir,
    _load_index,
    _read_json,
    _save_index,
    read_book_text,
)


def list_books() -> dict[str, Any]:
    """书架清单（索引顺序=导入顺序）。"""
    rows = _load_index()
    return {"ok": True, "books": rows, "total": len(rows)}


def _load_meta(book_id: str) -> dict[str, Any]:
    """单书 meta（缺失 → LocalBookError 404 语义由端点层转）。"""
    meta = _read_json(_book_dir(book_id) / "meta.json")
    if not isinstance(meta, dict) or not meta.get("id"):
        raise LocalBookError(f"书不存在或未完成导入: {book_id!r}")
    return meta


def book_info(book_id: str) -> dict[str, Any]:
    """详情读面：meta + 章节数 + 规则命中 + 文件现存状态。"""
    meta = _load_meta(book_id)
    path = Path(str(meta.get("path") or ""))
    return {
        "ok": True,
        "book": meta,
        "file_ok": path.is_file(),
        "chapters": int(meta.get("chapters") or 0),
        "structure": meta.get("structure") or "",
        "unstructured": bool(meta.get("unstructured")),
    }


def _load_chapters(book_id: str) -> list[dict[str, Any]]:
    rows = _read_json(_book_dir(book_id) / "chapters.json")
    if not isinstance(rows, list):
        raise LocalBookError(f"章节索引缺失（请重解析）: {book_id!r}")
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("n"), int)]


def book_toc(
    book_id: str, *, offset: int = 0, limit: int | None = None
) -> dict[str, Any]:
    """目录读面 → bookengine 同形 `{chapters: [{title,index,url}], total}`（支持可选分页）。"""
    _load_meta(book_id)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise LocalBookError(f"offset 必须是 ≥0 的整数: {offset!r}")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise LocalBookError(f"limit 必须是 ≥0 的整数: {limit!r}")
    chapters = _load_chapters(book_id)
    toc = lb_toc.clean_toc(chapters, book_id)
    total = len(toc)
    if offset > 0 or limit is not None:
        end = offset + limit if limit is not None else None
        return {
            "ok": True,
            "status": "ok",
            "chapters": toc[offset:end],
            "total": total,
            "offset": offset,
            "limit": limit,
        }
    return {"ok": True, "status": "ok", "chapters": toc, "total": total}


def _read_chapter(meta: dict[str, Any], chapters: list[dict[str, Any]], n: int) -> dict[str, Any]:
    """现读现切一章（引用型：正文只在此刻存在，不落库）。"""
    row = next((c for c in chapters if int(c.get("n") or 0) == int(n)), None)
    if row is None:
        raise LocalBookError(f"章节不存在: 第 {n} 章（本书共 {len(chapters)} 个章节条目）")
    path = Path(str(meta.get("path") or ""))
    if not path.is_file():
        raise LocalBookError(f"原文件已不可读（可能被移动/删除）: {meta.get('path')}")
    text, _info = read_book_text(path)
    sliced = slice_chapter(text, int(row.get("start") or 0), int(row.get("end") or 0))
    return {
        "ok": True,
        "status": "ok",
        "n": int(n),
        "title": str(row.get("title") or ""),
        "content": sliced["content"],
        "chars": sliced["chars"],
        "orig_chars": sliced["orig_chars"],
        "truncated": sliced["truncated"],
    }


def book_chapter(book_id: str, n: int) -> dict[str, Any]:
    """单章读面（`GET /api/localbook/chapter?id=&n=` 的数据面）。"""
    meta = _load_meta(book_id)
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise LocalBookError(f"n 必须是 ≥1 的整数: {n!r}")
    return _read_chapter(meta, _load_chapters(book_id), n)


def remove_book(book_id: str) -> dict[str, Any]:
    """下架一本书：删 `<id>/` 目录 + 索引行（用户原文件零触碰）。"""
    meta = _load_meta(book_id)
    target = _book_dir(book_id)
    removed: list[str] = []
    for name in ("chapters.json", "meta.json"):
        path = target / name
        if path.is_file():
            path.unlink()
            removed.append(name)
    try:
        target.rmdir()
    except OSError:
        pass
    rows = [r for r in _load_index() if r.get("id") != book_id]
    _save_index(rows)
    return {"ok": True, "removed": book_id, "title": meta.get("title", ""), "files": removed}
