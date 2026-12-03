"""文章目录扫描、元数据读取与路径安全校验服务（Tier B-1 B3）。

为 MCP Server（`musespiral/commands/mcp/`）及未来 Studio 读面提供统一的服务层门面
（Service 层 rank 2），严禁反向依赖 Presentation 层（`studio/` 或 `commands/`）。

安全红线：
  - 所有相对路径必须经 `resolve_article_path` 严格校验：拒绝空路径、NUL 字节、
    绝对路径以及解析后越出 `root` 的符号链接或 `..` 穿越。
  - 所有读操作均严格只读，绝不修改或覆写文章文件。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core import adaptation as adapt
from ..core.content.parser import parse_article
from ..platforms import list_platforms

# 已注册平台代码 ∪ adapt 变体平台代码 —— 变体文件名 <stem>.<code>.md 的识别集
_PLATFORM_CODES: frozenset[str] = frozenset(
    p.name for p in list_platforms()
) | frozenset(adapt.PLATFORM_SPECS)

# 衍生文件名后缀：不进文章队列，仅作源文章的附属产物
_DERIVED_SUFFIXES: tuple[str, ...] = (
    ".note.md",
    ".annotated.md",
    ".quality_fix.md",
) + tuple(f".{code}.md" for code in sorted(_PLATFORM_CODES))

_COMPOSE_DIR_SUFFIX = ".compose"
_EXCLUDED_DIR_SUFFIXES: tuple[str, ...] = (
    ".pack",
    _COMPOSE_DIR_SUFFIX,
    ".xhs_deck",
    ".video",
)
_COVER_EXTS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp")
_WS_RE = re.compile(r"\s+")


class ArticlePathError(ValueError):
    """文章路径非法或越出工作目录边界。"""


class ArticleNotFoundError(FileNotFoundError):
    """目标文章文件不存在。"""


def resolve_article_path(
    root: Path | str,
    rel_path: str,
    *,
    must_exist: bool = True,
) -> Path:
    """将相对于 `root` 的路径安全解析为绝对 Path；任何越界或非法形态抛出 ArticlePathError。"""
    root_resolved = Path(root).expanduser().resolve()
    raw = (rel_path or "").strip()
    if not raw:
        raise ArticlePathError("路径不能为空（需 root 内相对路径）")
    if "\x00" in raw:
        raise ArticlePathError("路径含非法字符（NUL）")
    if Path(raw).is_absolute():
        raise ArticlePathError("只接受 root 内相对路径（禁止绝对路径）")
    try:
        resolved = (root_resolved / raw).resolve()
    except (OSError, ValueError):
        raise ArticlePathError(f"路径非法: {raw}") from None
    if not resolved.is_relative_to(root_resolved):
        raise ArticlePathError(f"路径越界（必须仍在工作目录内）: {raw}")
    if must_exist and not resolved.is_file():
        raise ArticleNotFoundError(f"文章不存在: {raw}")
    return resolved


def _iter_article_files(root: Path) -> list[Path]:
    """扫描 `root` 下全部候选文章（排除隐藏目录、物料包、衍生文件与越界符号链接）。"""
    root_resolved = root.expanduser().resolve()
    if not root_resolved.is_dir():
        return []
    files: list[Path] = []
    seen: set[Path] = set()
    for path in sorted(root_resolved.rglob("*.md")):
        parts = path.relative_to(root_resolved).parts
        if any(part.startswith(".") for part in parts):
            continue
        if any(part.endswith(_EXCLUDED_DIR_SUFFIXES) for part in parts[:-1]):
            continue
        if path.name.endswith(_DERIVED_SUFFIXES):
            continue
        try:
            resolved = path.resolve()
        except (OSError, ValueError):
            continue
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        files.append(resolved)
    return files


def _word_count(body: str) -> int:
    """计算正文有效字数（去除空白字符后的字符长度，兼容中英文混排）。"""
    return len(_WS_RE.sub("", body or ""))


def _format_mtime(path: Path) -> str:
    """文件 mtime 转 UTC ISO-8601 秒级时间戳字符串。"""
    try:
        ts = path.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _detect_variants(path: Path) -> list[str]:
    """探测同目录下该文章的平台变体（<stem>.<code>.md）。"""
    codes: set[str] = set()
    try:
        entries = list(path.parent.iterdir())
    except OSError:
        return []
    prefix = f"{path.stem}."
    for entry in entries:
        if not entry.is_file() or not entry.name.startswith(prefix):
            continue
        for code in _PLATFORM_CODES:
            if entry.name == f"{path.stem}.{code}.md":
                codes.add(code)
                break
    return sorted(codes)


def _has_pack(path: Path) -> bool:
    """探测是否存在 `<stem>.*.pack/` 物料包目录。"""
    prefix, suffix = f"{path.stem}.", ".pack"
    try:
        return any(
            entry.is_dir() and entry.name.startswith(prefix) and entry.name.endswith(suffix)
            for entry in path.parent.iterdir()
        )
    except OSError:
        return False


def _has_cover(path: Path, metadata: dict[str, Any]) -> bool:
    """探测文章是否已有封面（frontmatter.cover 或同目录 <stem>.cover.*）。"""
    if str(metadata.get("cover") or "").strip():
        return True
    for ext in _COVER_EXTS:
        if path.with_name(f"{path.stem}.cover{ext}").is_file():
            return True
    return False


def _normalize_status(metadata: dict[str, Any]) -> str:
    value = str(metadata.get("status") or "").strip().lower()
    return value or "draft"


def _status_matches(actual: str, expected: str) -> bool:
    if expected == "all":
        return True
    if expected == "review":
        return actual in ("review", "reviewed")
    return actual == expected


def _load_annotations_lenient(path: Path) -> list[dict[str, Any]]:
    """宽容读取文章同目录 `<stem>.annotations.json` 与 `<stem>.editorial.json`。"""
    out: list[dict[str, Any]] = []
    annot_file = path.with_name(f"{path.stem}.annotations.json")
    if annot_file.is_file():
        try:
            data = json.loads(annot_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                out.extend(item for item in data if isinstance(item, dict))
        except (OSError, ValueError):
            pass
    editorial_file = path.with_name(f"{path.stem}.editorial.json")
    if editorial_file.is_file():
        try:
            data = json.loads(editorial_file.read_text(encoding="utf-8"))
            items = data.get("annotations") if isinstance(data, dict) else None
            if isinstance(items, list):
                out.extend(item for item in items if isinstance(item, dict))
        except (OSError, ValueError):
            pass
    return out


def list_articles(
    root: Path | str,
    *,
    status: str = "all",
    query: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """列出 `root` 下的文章清单（按更新时间倒序，支持状态和子串筛选）。"""
    root_resolved = Path(root).expanduser().resolve()
    status_filter = (status or "all").strip().lower()
    q = (query or "").strip().lower()
    clamped_limit = max(1, min(int(limit), 100))

    collected: list[tuple[float, dict[str, Any]]] = []
    for path in _iter_article_files(root_resolved):
        try:
            parsed = parse_article(path)
        except Exception:
            continue
        meta = parsed.metadata if isinstance(parsed.metadata, dict) else {}
        art_status = _normalize_status(meta)
        if not _status_matches(art_status, status_filter):
            continue
        rel = path.relative_to(root_resolved).as_posix()
        title = str(meta.get("title") or path.stem).strip()
        if q and q not in title.lower() and q not in rel.lower():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        collected.append(
            (
                mtime,
                {
                    "path": rel,
                    "title": title,
                    "status": art_status,
                    "updated_at": _format_mtime(path),
                    "word_count": _word_count(parsed.raw_body),
                    "has_cover": _has_cover(path, meta),
                    "variants": _detect_variants(path),
                    "has_pack": _has_pack(path),
                },
            )
        )

    collected.sort(key=lambda pair: (-pair[0], pair[1]["path"]))
    total = len(collected)
    items = [item for _, item in collected[:clamped_limit]]
    return {
        "root_name": root_resolved.name,
        "total": total,
        "items": items,
    }


def read_article(
    root: Path | str,
    rel_path: str,
    *,
    include_frontmatter: bool = True,
    include_annotations: bool = False,
) -> dict[str, Any]:
    """读取指定文章的结构化内容（frontmatter、正文、字数、行数与可选批注）。"""
    root_resolved = Path(root).expanduser().resolve()
    target = resolve_article_path(root_resolved, rel_path, must_exist=True)
    parsed = parse_article(target)
    body = parsed.raw_body or ""
    meta = dict(parsed.metadata) if (include_frontmatter and isinstance(parsed.metadata, dict)) else {}
    rel = target.relative_to(root_resolved).as_posix()
    result: dict[str, Any] = {
        "path": rel,
        "frontmatter": meta,
        "body": body,
        "word_count": _word_count(body),
        "line_count": len(body.splitlines()) if body else 0,
    }
    if include_annotations:
        result["annotations"] = _load_annotations_lenient(target)
    return result


def read_article_raw(root: Path | str, rel_path: str) -> str:
    """读取指定文章的完整 Markdown 原文（只读，供 MCP Resource 消费）。"""
    target = resolve_article_path(root, rel_path, must_exist=True)
    return target.read_text(encoding="utf-8")


__all__ = [
    "ArticleNotFoundError",
    "ArticlePathError",
    "list_articles",
    "read_article",
    "read_article_raw",
    "resolve_article_path",
]
