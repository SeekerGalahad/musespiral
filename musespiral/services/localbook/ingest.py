"""本地书架入库层：引用导入、换规则重解析、EPUB 抽取与托管上传去重。"""
from __future__ import annotations

import hashlib
import os
import re
import zipfile
from pathlib import Path
from typing import Any, Sequence

from ...core.localbook import chapters as lb_chapters
from ...core.localbook import epub_parser
from ...core.localbook import toc as lb_toc
from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write
from ...jobs.store import now_iso as _now_iso
from .query import _load_meta
from .storage import (
    ALLOWED_SUFFIXES,
    EXTRACTED_FILE,
    LocalBookError,
    LocalBookFormatError,
    _AUTHOR_RE,
    _LOCALBOOK_WRITE_LOCK,
    _SHA256_RE,
    _TITLE_AUTHOR_SUFFIX_RE,
    _book_dir,
    _book_id,
    _load_index,
    _resolve_path,
    _resolve_rule,
    _upsert_index,
    _write_json,
    read_book_text,
    uploaded_dir,
)

_NUL_SAMPLE_BYTES = 8192
_NUL_RATIO_MAX = 0.3


def _guess_title(path: Path) -> str:
    """书名缺省=文件名去扩展名。"""
    return path.stem.strip() or path.name


def _guess_author(text: str) -> str:
    """作者猜测：前 30 行里找 `作者：XXX` / `著者：XXX`。"""
    for line in text.splitlines()[:30]:
        m = _AUTHOR_RE.match(line.strip())
        if m:
            author = m.group(1).strip()
            if author:
                return author[:40]
    return ""


def _clean_title_author(title: str, author: str) -> tuple[str, str]:
    """提取 author 后同步剥离 title 尾部的 `作者：xxx` 后缀（OPT-04）。"""
    t = (title or "").strip()
    a = (author or "").strip()
    m = _TITLE_AUTHOR_SUFFIX_RE.search(t)
    if not a and m:
        a = m.group(1).strip()[:40]
    if a and m:
        cleaned = t[: m.start()].strip()
        if cleaned:
            t = cleaned
    return t, a


def _parse_book(
    text: str, rule: dict[str, Any], *, disambiguate: bool = True
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, int, int]:
    """按规则切章 → (chapters 原始偏移, toc 规整目录, structure, hits, filtered_noise)。"""
    chapters, structure, hits, filtered_noise = lb_chapters.parse_with_rule_stats(
        text, rule, disambiguate=disambiguate
    )
    toc = lb_toc.clean_toc(chapters, book_id="")
    return chapters, toc, structure, hits, filtered_noise


def _toc_with_id(chapters: Sequence[dict[str, Any]], book_id: str) -> list[dict[str, Any]]:
    """目录的 url 需要 book id（`localbook:<id>#<n>` 伪 URL）——按 id 重算一遍。"""
    return lb_toc.clean_toc(chapters, book_id)


def _parse_and_store(
    book_id: str,
    text: str,
    rule: dict[str, Any],
    meta: dict[str, Any],
    *,
    disambiguate: bool = True,
) -> dict[str, Any]:
    """解析并落 chapters.json + meta 统计（add 与 reparse 共用的写面）。"""
    chapters, _toc, structure, hits, filtered_noise = _parse_book(
        text, rule, disambiguate=disambiguate
    )
    _write_json(_book_dir(book_id) / "chapters.json", chapters)
    meta = {
        **meta,
        "rule": rule["id"],
        "rule_name": rule["name"],
        "structure": structure,
        "chapters": len(chapters),
        "chapter_hits": hits,
        "filtered_noise_headings": filtered_noise,
        "chars": len(text),
        "unstructured": structure != "chapters",
        "parsed_at": _now_iso(),
    }
    _write_json(_book_dir(book_id) / "meta.json", meta)
    return meta


def _parse_epub_file(path: Path) -> dict[str, Any]:
    """EPUB 文件 → 解析结果（魔数预检 + 纯 stdlib 解析；失败 → LocalBookFormatError）。"""
    try:
        with path.open("rb") as fh:
            if fh.read(4) != epub_parser.EPUB_MAGIC:
                raise LocalBookFormatError(f"不是合法的 EPUB（缺 ZIP 魔数）: {path.name}")
            fh.seek(0)
            return epub_parser.parse_epub_bytes_or_file(fh)
    except epub_parser.EpubError as exc:
        raise LocalBookFormatError(str(exc)) from None
    except zipfile.BadZipFile as exc:
        raise LocalBookFormatError(f"EPUB 归档损坏: {exc}") from None
    except OSError as exc:
        raise LocalBookError(f"文件不可读: {exc}") from None


def _materialize_text(book_id: str, path: Path) -> tuple[str, dict[str, Any], Path]:
    """读物化文本 → `(text, charset_info, 读取路径)`。"""
    if path.suffix.lower() != ".epub":
        text, info = read_book_text(path)
        return text, info, path
    text = epub_parser.to_extracted_text(_parse_epub_file(path))
    if not text.strip():
        raise LocalBookFormatError(f"EPUB 未抽出任何正文: {path.name}")
    read_path = _book_dir(book_id) / EXTRACTED_FILE
    read_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(read_path, text.encode("utf-8"))
    return text, {"charset": "utf-8", "confidence": 1.0, "bom": False}, read_path


def add_book(raw_path: str, *, title: str = "", author: str = "", rule: str = "") -> dict[str, Any]:
    """导入一本书 → 统计 dict（同书重复导入 = 覆盖重解析，不产生第二本）。"""
    path = _resolve_path(raw_path)
    book_id = _book_id(path)
    text, info, read_path = _materialize_text(book_id, path)
    rule_row = _resolve_rule(rule or None)
    resolved_title, resolved_author = _clean_title_author(
        (title or "").strip() or _guess_title(path),
        (author or "").strip() or _guess_author(text),
    )
    base_meta = {
        "id": book_id,
        "path": str(read_path),
        "source_path": str(path),
        "title": resolved_title,
        "author": resolved_author,
        "format": path.suffix.lstrip(".").lower(),
        "managed": False,
        "charset": info["charset"],
        "charset_confidence": info["confidence"],
        "bom": info.get("bom", False),
        "size": path.stat().st_size,
        "added_at": _now_iso(),
    }
    meta = _parse_and_store(book_id, text, rule_row, base_meta)
    _upsert_index(meta)
    return meta


def _build_reparse_rule(rule: str, pattern: str, custom_regex: str) -> dict[str, Any]:
    """reparse 规则解析：优先使用 custom_regex / pattern 覆盖，否则按 rule id 解析。"""
    regex_override = (custom_regex or "").strip() or (pattern or "").strip()
    if not regex_override:
        return _resolve_rule(rule or None)
    try:
        re.compile(regex_override, re.IGNORECASE)
    except re.error as exc:
        raise LocalBookError(f"自定义章节正则编译失败: {exc}") from None
    return {
        "id": "custom-regex",
        "name": "自定义正则",
        "builtin": False,
        "encoding": [],
        "chapter_regex": regex_override,
        "toc_clean": "strip_index,dedupe",
        "min_chapters": 3,
        "mode": "regex",
    }


def reparse_book(
    book_id: str,
    *,
    rule: str = "",
    pattern: str = "",
    custom_regex: str = "",
    disambiguate: bool = True,
) -> dict[str, Any]:
    """换规则重解析（文本处理插件入口）——兼容 pattern/custom_regex 与 disambiguate 开关。"""
    meta = _load_meta(book_id)
    path = Path(str(meta.get("path") or ""))
    if not path.is_file():
        raise LocalBookError(f"原文件已不可读（可能被移动/删除）: {meta.get('path')}")
    text, info = read_book_text(path)
    rule_row = _build_reparse_rule(rule, pattern, custom_regex)
    cleaned_title, cleaned_author = _clean_title_author(
        str(meta.get("title") or ""),
        str(meta.get("author") or "") or _guess_author(text),
    )
    base = {
        **{
            k: meta.get(k)
            for k in (
                "id",
                "path",
                "source_path",
                "format",
                "content_sha256",
                "managed",
                "size",
                "added_at",
            )
            if k in meta
        },
        "title": cleaned_title,
        "author": cleaned_author,
        "charset": info["charset"],
        "charset_confidence": info["confidence"],
        "bom": info.get("bom", False),
    }
    updated = _parse_and_store(book_id, text, rule_row, base, disambiguate=disambiguate)
    _upsert_index(updated)
    return updated


def _safe_stem(name: str) -> str:
    """原始文件名 → 安全 stem（去目录段/控制字符/保留字符；空则 "book"）。"""
    stem = Path(name or "").stem
    stem = re.sub(r"[\x00-\x1f/\\:*?\"<>|]", "_", stem).strip(" .")
    return stem[:80] or "book"


def _sha256_file(path: Path) -> str:
    """流式算内容指纹。"""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _unlink_quiet(path: Path) -> None:
    """尽力删临时/半截文件。"""
    try:
        path.unlink()
    except OSError:
        pass


def _reject_binary_text(path: Path) -> None:
    """文本后缀伪装门：采样含大量 NUL（且非 UTF-16/32 BOM）→ LocalBookFormatError。"""
    try:
        with path.open("rb") as fh:
            sample = fh.read(_NUL_SAMPLE_BYTES)
    except OSError as exc:
        raise LocalBookError(f"文件不可读: {exc}") from None
    if not sample:
        raise LocalBookError("文件为空（0 字节）")
    if sample[:2] in (b"\xff\xfe", b"\xfe\xff") or sample[:4] == b"\xff\xfe\x00\x00":
        return
    if sample.count(0) > len(sample) * _NUL_RATIO_MAX:
        raise LocalBookFormatError(f"疑似二进制伪装文本（NUL 字节占比过高）: {path.name}")


def _find_uploaded_by_content(sha: str) -> dict[str, Any] | None:
    """内容指纹查重 → 已注册且文件仍在的书目索引行（否则 None）。"""
    for row in _load_index():
        if row.get("content_sha256") == sha:
            return row if Path(str(row.get("path") or "")).is_file() else None
    return None


def _register_uploaded(
    book_id: str,
    stored: Path,
    ext: str,
    sha: str,
    original_name: str,
    title: str,
    author: str,
    rule: str,
) -> dict[str, Any]:
    """托管文件 → 解析入库（meta.json + chapters.json + index.json）。"""
    if ext == ".epub":
        doc = _parse_epub_file(stored)
        text = epub_parser.to_extracted_text(doc)
        if not text.strip():
            raise LocalBookFormatError(f"EPUB 未抽出任何正文: {original_name}")
        read_path = _book_dir(book_id) / EXTRACTED_FILE
        read_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(read_path, text.encode("utf-8"))
        info: dict[str, Any] = {"charset": "utf-8", "confidence": 1.0, "bom": False}
        doc_title = str(doc.get("title") or "").strip()
        doc_author = str(doc.get("author") or "").strip()
    else:
        _reject_binary_text(stored)
        text, info = read_book_text(stored)
        read_path = stored
        doc_title = doc_author = ""
    rule_row = _resolve_rule(rule or None)
    resolved_title, resolved_author = _clean_title_author(
        (title or "").strip() or doc_title or _safe_stem(original_name),
        (author or "").strip() or doc_author or _guess_author(text),
    )
    base_meta = {
        "id": book_id,
        "path": str(read_path),
        "source_path": str(stored),
        "title": resolved_title,
        "author": resolved_author,
        "format": ext.lstrip("."),
        "content_sha256": sha,
        "managed": True,
        "charset": info["charset"],
        "charset_confidence": info["confidence"],
        "bom": info.get("bom", False),
        "size": stored.stat().st_size,
        "added_at": _now_iso(),
    }
    meta = _parse_and_store(book_id, text, rule_row, base_meta)
    _upsert_index(meta)
    return meta


def add_uploaded_book(
    tmp_path: str | Path,
    original_name: str,
    content_sha256: str,
    *,
    title: str = "",
    author: str = "",
    rule: str = "",
) -> dict[str, Any]:
    """托管上传一本书（手机传书主入口）→ 书目 meta + `deduplicated`。"""
    name = Path(original_name or "").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_SUFFIXES:
        raise LocalBookFormatError(f"只支持 {', '.join(ALLOWED_SUFFIXES)}: {original_name!r}")
    src = Path(tmp_path)
    if not src.is_file():
        raise LocalBookError(f"上传临时文件不存在: {src}")
    sha = str(content_sha256) if _SHA256_RE.match(str(content_sha256 or "")) else _sha256_file(src)
    book_id = sha[:12]
    with _LOCALBOOK_WRITE_LOCK:
        existing = _find_uploaded_by_content(sha)
        if existing is not None:
            _unlink_quiet(src)
            return {**_load_meta(existing["id"]), "deduplicated": True}
        target = uploaded_dir() / f"{book_id}-{_safe_stem(name)}{ext}"
        uploaded_dir().mkdir(parents=True, exist_ok=True)
        os.replace(src, target)
        try:
            meta = _register_uploaded(book_id, target, ext, sha, name, title, author, rule)
        except BaseException:
            _unlink_quiet(target)
            raise
        return {**meta, "deduplicated": False}
