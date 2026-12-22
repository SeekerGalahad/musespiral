"""书籍取文共享常量、路径校验、入参校验与素材构造（自 book_fetch_service.py 拆分）。"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Sequence

from .. import config
from ..core.agent.plans_builtin import BOOK_DIGEST_MAX_CHAPTERS
from ..core.localbook.export import sanitize_export_filename
from ..core.materials import model
from . import materials_service

BOOK_CACHE_DIR = "book_cache"
BOOK_BUNDLE_MAX_CHAPTERS = 2000
BOOK_EXPORT_MAX_CHAPTERS = 3000
_BUNDLE_TEXT_CAP = 12_000
_TITLE_MAX = 40

BOOK_SOURCE_ID = "book"
BOOK_URI_SCHEME = "book"


class BookFetchError(ValueError):
    """提交期校验失败（构造期即抛——零 job；studio 端点转 200 {ok:false}）。"""


def _book_hash(source_url: str, book_url: str) -> str:
    """书身份散列：sha1(sourceUrl|bookUrl) 前 16 位（缓存目录名）。"""
    return hashlib.sha1(f"{source_url}|{book_url}".encode("utf-8")).hexdigest()[:16]


def chapter_cache_rel(book_hash: str, index: int, title: str) -> str:
    """章节缓存相对路径（original_ref.path 的存值；设计 §2.1 ⑤）。"""
    safe = sanitize_export_filename(title, max_len=_TITLE_MAX, fallback="untitled")
    return f"{book_hash}/{index}-{safe}.txt"


def cache_root() -> Path:
    """章节缓存根目录（~/.musespiral/book_cache；随 MUSESPIRAL_HOME）。"""
    return config.home_dir() / BOOK_CACHE_DIR


def resolve_original_ref(ref: str) -> Path:
    """original_ref → book_cache 内绝对路径（相对路径 + 越界拒 + .txt 白名单）。"""
    raw = (ref or "").strip()
    if not raw:
        raise ValueError("ref 不能为空（章节缓存相对路径）")
    if "\x00" in raw:
        raise ValueError("ref 含非法字符（NUL）")
    if Path(raw).is_absolute():
        raise ValueError(f"只接受 book_cache 内相对路径（禁止绝对路径）: {raw}")
    root = cache_root().resolve()
    try:
        resolved = (root / raw).resolve()
    except (OSError, ValueError):
        raise ValueError(f"ref 路径非法: {raw}") from None
    if not resolved.is_relative_to(root):
        raise ValueError(f"ref 越界（必须仍在 book_cache 内）: {raw}")
    if resolved.suffix != ".txt":
        raise ValueError(f"只接受 .txt 章节缓存（白名单）: {raw}")
    return resolved


def _check_chapters_input(
    chapters: Sequence[dict[str, Any]],
    *,
    digest: bool,
    mode: str = "chapters",
    max_override: int | None = None,
) -> list[dict[str, Any]]:
    """入参章节形状校验：[{url:str, index:int, title:str}]，1..上限。"""
    if mode not in ("chapters", "bundle"):
        raise BookFetchError(f"mode 必须是 chapters 或 bundle，实际: {mode!r}")
    items = list(chapters)
    if not items:
        raise BookFetchError("chapters 不能为空（至少选择一章）")
    if mode == "bundle":
        if digest:
            raise BookFetchError(
                "整书聚合包模式不逐章 AI 提炼，请关闭 AI 提炼开关或切分章模式"
            )
        cap = BOOK_BUNDLE_MAX_CHAPTERS
    else:
        cap = BOOK_DIGEST_MAX_CHAPTERS if digest else 2 * BOOK_DIGEST_MAX_CHAPTERS
    if max_override is not None:
        cap = max_override
    if len(items) > cap:
        if mode == "bundle":
            raise BookFetchError(
                f"章节数超上限：{len(items)} 章（整书聚合包模式 ≤{cap} 章）"
            )
        raise BookFetchError(
            f"章节数超上限：{len(items)} 章（提炼模式 ≤{BOOK_DIGEST_MAX_CHAPTERS}、"
            f"原文直入 ≤{cap}；更多章请分批取文或切换整书聚合包模式）"
        )
    seen: set[int] = set()
    for i, ch in enumerate(items):
        if not isinstance(ch, dict):
            raise BookFetchError(f"chapters[{i}] 必须是对象（含 url/index/title）")
        for key in ("url", "title"):
            value = ch.get(key)
            if not isinstance(value, str) or not value.strip():
                raise BookFetchError(f"chapters[{i}].{key} 必须是非空字符串")
        index = ch.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise BookFetchError(f"chapters[{i}].index 必须是 ≥0 的整数，实际: {index!r}")
        if index in seen:
            raise BookFetchError(f"chapters[{i}].index 重复: {index}")
        seen.add(index)
    return items


def _check_book_meta(book: Any) -> dict[str, str]:
    """book 元数据归一：{name, author}（name 必填非空；author 宽容空串）。"""
    if not isinstance(book, dict):
        raise BookFetchError("book 必须是对象（含 name/author）")
    name = book.get("name")
    if not isinstance(name, str) or not name.strip():
        raise BookFetchError("book.name 必须是非空字符串（书名）")
    author = book.get("author")
    if author is not None and not isinstance(author, str):
        raise BookFetchError("book.author 必须是字符串或省略")
    return {"name": name.strip(), "author": (author or "").strip()}


def _source_name(source_url: str) -> str:
    """书源显示名：规范 JSON / 索引投影按 url 查（缺失空串——展示位非闸门）。"""
    from ..infra import booksource_store

    source = booksource_store.load_source(source_url)
    if source is not None:
        name = source.get("bookSourceName")
        if isinstance(name, str) and name.strip():
            return name.strip()
    for row in booksource_store.load_index():
        if isinstance(row, dict) and row.get("bookSourceUrl") == source_url:
            name = row.get("bookSourceName")
            if isinstance(name, str) and name.strip():
                return name.strip()
    return ""


def _make_chapter_material(
    *,
    source_url: str,
    book_hash: str,
    book_meta: dict[str, str],
    index: int,
    title: str,
    body: str,
    distilled: bool,
    cache_rel_path: str,
    original_chars: int,
    fetched_at: str,
) -> dict[str, Any]:
    """一章一条素材（分章默认形态——R4 正典 §4.3）。"""
    meta: dict[str, Any] = {
        "book": {
            "name": book_meta["name"],
            "author": book_meta["author"],
            "source_name": book_meta["source_name"],
            "chapter_index": index,
            "chapter_title": title,
            "original_chars": original_chars,
            "distilled": distilled,
        },
        "original_ref": {"path": cache_rel_path, "chars": original_chars},
    }
    license_value = "AI-GENERATED" if distilled else "UNKNOWN"
    if distilled:
        meta["ai_generated"] = True
    return model.make_material(
        mtype="text",
        source_id=BOOK_SOURCE_ID,
        uri=f"{BOOK_URI_SCHEME}://{book_hash}/{index}",
        title=f"《{book_meta['name']}》第 {index} 章 {title}".strip(),
        license=license_value,
        payload={"text": body, "meta": meta},
        provenance={"chain": [{"from_id": source_url, "op": "book_fetch"}], "derived_from": []},
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=fetched_at,
    )


def _make_synthesis_material(
    *,
    source_url: str,
    book_hash: str,
    book_meta: dict[str, str],
    chapter_count: int,
    body: str,
    fetched_at: str,
) -> dict[str, Any]:
    """全书综述素材（一条；meta.book.synthesis=true 标记综述态）。"""
    return model.make_material(
        mtype="text",
        source_id=BOOK_SOURCE_ID,
        uri=f"{BOOK_URI_SCHEME}://{book_hash}/synthesis",
        title=f"《{book_meta['name']}》全书综述",
        license="AI-GENERATED",
        payload={
            "text": body,
            "meta": {
                "book": {
                    "name": book_meta["name"],
                    "author": book_meta["author"],
                    "source_name": book_meta["source_name"],
                    "synthesis": True,
                    "chapters": chapter_count,
                },
                "ai_generated": True,
            },
        },
        provenance={"chain": [{"from_id": source_url, "op": "book_fetch"}], "derived_from": []},
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=fetched_at,
    )


def _make_book_bundle_material(
    *,
    source_url: str,
    book_url: str,
    book_hash: str,
    book_meta: dict[str, str],
    fetched: list[dict[str, Any]],
    total_chapters: int,
    fetched_at: str,
) -> dict[str, Any]:
    """整书聚合包主记录（1 条 text + sub_type=book_bundle，零 LLM）。"""
    fetched_n = len(fetched)
    total_chars = sum(len(ch["cleaned"]) for ch in fetched)
    bundle_chapters = [
        {
            "index": ch["index"],
            "title": ch["title"],
            "ref": ch["cache_rel"],
            "chars": len(ch["cleaned"]),
        }
        for ch in fetched
    ]
    lines = [
        f"# 《{book_meta['name']}》整书聚合包",
        f"- 作者：{book_meta['author'] or '未知'}",
        f"- 来源：{book_meta['source_name'] or source_url}",
        f"- 章节数：{fetched_n} / {total_chapters} 章",
        f"- 总字数：{total_chars}",
        "",
        "## 目录索引",
    ]
    for ch in fetched[:200]:
        lines.append(f"- 第 {ch['index']} 章 {ch['title']}（{len(ch['cleaned'])} 字）")
    if fetched_n > 200:
        lines.append(f"- ……其余 {fetched_n - 200} 章已缓存于 book_cache")
    lines.append("")
    lines.append("## 前三章摘录")
    for ch in fetched[:3]:
        excerpt = ch["cleaned"][:600].strip()
        lines.append(f"### 第 {ch['index']} 章 {ch['title']}\n{excerpt}")
    body = "\n".join(lines)[:_BUNDLE_TEXT_CAP]
    meta: dict[str, Any] = {
        "sub_type": "book_bundle",
        "is_book_root": True,
        "book": {
            "name": book_meta["name"],
            "author": book_meta["author"],
            "source_name": book_meta["source_name"],
            "chapter_index": 0,
            "chapter_title": "整书聚合包",
            "original_chars": total_chars,
            "distilled": False,
            "book_hash": book_hash,
            "source_url": source_url,
            "book_url": book_url,
            "total_chapters": total_chapters,
            "cached_chapters": fetched_n,
        },
        "bundle_chapters": bundle_chapters,
    }
    return model.make_material(
        mtype="text",
        source_id=BOOK_SOURCE_ID,
        uri=f"{BOOK_URI_SCHEME}://{book_hash}/bundle/{fetched_n}ch",
        title=f"《{book_meta['name']}》整书聚合包（{fetched_n} 章）",
        license="UNKNOWN",
        payload={"text": body, "meta": meta},
        provenance={"chain": [{"from_id": source_url, "op": "book_fetch"}], "derived_from": []},
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=fetched_at,
    )


def _adopt(row: dict[str, Any]) -> tuple[str, str]:
    """落一条素材 → (material_id, outcome)；outcome ∈ {added, conflict}。"""
    try:
        saved = materials_service.add_material(row)
    except ValueError as exc:
        if "immutable" in str(exc):
            return row["id"], "conflict"
        raise
    return saved["id"], "added"
