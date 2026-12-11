"""整书导出 TXT 纯函数模块（L2 纯，零 I/O、零网络、零第三方依赖）。

与 core/localbook 其他模块共用同一条纯度纪律：只做文件名安全化与
标准 UTF-8 章节合并格式化（保证产出的 TXT 100% 可被 core/localbook/chapters.py
内置正则回切）；任何落盘、缓存读写与本地书架注册一律留在 services 层。
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

# 非法文件名字符（含路径分隔符、控制符、空白与标点）统一折叠为下划线
_SAFE_FILENAME_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)

DEFAULT_FILENAME_MAX_LEN = 40
DEFAULT_FILENAME_FALLBACK = "book"


def sanitize_export_filename(
    name: str,
    *,
    max_len: int = DEFAULT_FILENAME_MAX_LEN,
    fallback: str = DEFAULT_FILENAME_FALLBACK,
) -> str:
    """清洗书名/标题为安全文件名片段：去路径分隔与控制符，空白归一，空值回退 fallback。"""
    limit = max(1, int(max_len))
    raw = str(name or "").strip()
    safe = _SAFE_FILENAME_RE.sub("_", raw)[:limit].strip("._")
    return safe or fallback


def build_export_filename(
    book_hash: str,
    book_name: str,
    *,
    max_len: int = DEFAULT_FILENAME_MAX_LEN,
) -> str:
    """返回 '{book_hash}-{sanitize_export_filename(book_name)}.txt'。"""
    safe_hash = sanitize_export_filename(book_hash, max_len=32, fallback="export")
    safe_name = sanitize_export_filename(book_name, max_len=max_len)
    return f"{safe_hash}-{safe_name}.txt"


def format_book_txt(
    book_name: str,
    chapters: Sequence[Mapping[str, Any]],
    *,
    author: str = "",
) -> str:
    """按 localbook 内置正则 100% 可回切格式合并章节：

    《{book_name}》
    [作者：{author}]

    第{index}章 {title}

    {cleaned}
    """
    title_text = str(book_name or "").strip() or "未命名书籍"
    author_text = str(author or "").strip()
    parts: list[str] = [f"《{title_text}》"]
    if author_text:
        parts.append(f"作者：{author_text}")
    chunks: list[str] = ["\n".join(parts)]
    for pos, ch in enumerate(chapters, 1):
        raw_index = ch.get("index")
        index = pos if raw_index is None else raw_index
        ch_title = str(ch.get("title") or "").strip()
        heading = f"第{index}章 {ch_title}".rstrip()
        raw_body = (
            ch.get("cleaned")
            if "cleaned" in ch
            else ch.get("content")
            if "content" in ch
            else ch.get("text", "")
        )
        body = str(raw_body or "").strip()
        chunks.append(f"\n\n{heading}\n\n{body}")
    return "".join(chunks) + "\n"
