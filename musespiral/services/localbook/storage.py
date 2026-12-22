"""本地书架存储层：常量、异常、路径、索引/JSON 原子写、规则加载与文本解码。"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any

from ... import config
from ...core.localbook import charset as lb_charset
from ...core.localbook import rules as lb_rules
from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write

LOCALBOOKS_DIR = "localbooks"
EXPORTED_SUBDIR = "exported"
UPLOADED_SUBDIR = "uploaded"
EXTRACTED_FILE = "extracted.txt"
INDEX_FILE = "index.json"
RULES_DIR = "localbook-rules"

LOCALBOOK_SOURCE_ID = "localbook"
LOCALBOOK_URI_SCHEME = "localbook"

MAX_FILE_BYTES = 64 * 1024 * 1024
ALLOWED_SUFFIXES = (".txt", ".text", ".epub", ".md")
EXCERPT_CHARS = 500
MAX_MATERIALIZE_CHAPTERS = 32
BOOK_BUNDLE_MAX_CHAPTERS = 2000
_BUNDLE_TEXT_CAP = 12_000
_BUNDLE_EXCERPT_CHARS = 600

_LOCALBOOK_WRITE_LOCK = threading.RLock()

_ID_RE = re.compile(r"^[0-9a-f]{12}$")
_AUTHOR_RE = re.compile(r"^(?:作\s*者|著\s*者|著)[:：\s]*(.{1,40})$")
_TITLE_AUTHOR_SUFFIX_RE = re.compile(r"(?:\s*[-—_]*\s*)?作者[:：]\s*(\S+)$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class LocalBookError(ValueError):
    """书架操作的可读错误（服务层校验失败——studio 端点转 400）。"""


class LocalBookFormatError(LocalBookError):
    """文件格式门失败（魔数/NUL/EPUB 结构——表现层另转 415）。"""


def localbooks_root() -> Path:
    """书架根目录（~/.musespiral/localbooks；每次现读 home_dir）。"""
    return config.home_dir() / LOCALBOOKS_DIR


def exported_dir() -> Path:
    """网络书整本导出 TXT 落盘目录（~/.musespiral/localbooks/exported）。"""
    return localbooks_root() / EXPORTED_SUBDIR


def uploaded_dir() -> Path:
    """托管上传落盘目录（~/.musespiral/localbooks/uploaded；Wave E 手机传书）。"""
    return localbooks_root() / UPLOADED_SUBDIR


def rules_root() -> Path:
    """自定义规则目录（~/.musespiral/localbook-rules/*.json）。"""
    return config.home_dir() / RULES_DIR


def _book_dir(book_id: str) -> Path:
    """单书目录；id 必须在指纹白名单内（防路径逃逸——id 会进 URL 参数）。"""
    bid = (book_id or "").strip()
    if not _ID_RE.match(bid):
        raise LocalBookError(f"书 id 非法（须 12 位十六进制）: {book_id!r}")
    return localbooks_root() / bid


def _load_index() -> list[dict[str, Any]]:
    """宽容读索引（缺失/坏 JSON/非列表 → 空表，不崩读侧）。"""
    try:
        data = json.loads((localbooks_root() / INDEX_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("books") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("id"), str) and _ID_RE.match(row["id"]):
            out.append(row)
    return out


def _save_index(rows: list[dict[str, Any]]) -> None:
    """整文件原子写（tmp + os.replace；父目录自建）。"""
    path = localbooks_root() / INDEX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(
        path,
        (json.dumps({"books": rows}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )


def _write_json(path: Path, data: Any) -> None:
    """单文件原子写（meta.json / chapters.json 共用件）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(
        path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _book_id(path: Path) -> str:
    """书 id = sha1(resolve 后绝对路径)[:12]。"""
    return hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()[:12]


def _upsert_index(meta: dict[str, Any]) -> None:
    """索引行 upsert（同 id 覆盖原位——更新不重排书架）。"""
    rows = _load_index()
    row = {
        "id": meta["id"],
        "path": meta["path"],
        "title": meta["title"],
        "author": meta.get("author", ""),
        "charset": meta.get("charset", ""),
        "format": meta.get("format", ""),
        "content_sha256": meta.get("content_sha256", ""),
        "chapters": meta.get("chapters", 0),
        "structure": meta.get("structure", ""),
        "chars": meta.get("chars", 0),
        "size": meta.get("size", 0),
        "added_at": meta.get("added_at", ""),
    }
    for i, existing in enumerate(rows):
        if existing.get("id") == row["id"]:
            rows[i] = row
            break
    else:
        rows.append(row)
    _save_index(rows)


def _resolve_path(raw_path: str) -> Path:
    """用户给的路径 → 绝对 Path（展开 ~；存在性/后缀/大小三门）。"""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise LocalBookError("缺少必填字段 path（TXT 文件绝对路径）")
    path = Path(raw_path.strip()).expanduser()
    if not path.is_absolute():
        raise LocalBookError(f"只接受绝对路径（避免相对路径歧义）: {raw_path}")
    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        raise LocalBookError(
            f"只支持纯文本文件（{', '.join(ALLOWED_SUFFIXES)}）: {path.name}"
        )
    if not path.is_file():
        raise LocalBookError(f"文件不存在或不可读: {path}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise LocalBookError(f"文件不可读: {exc}") from None
    if size > MAX_FILE_BYTES:
        raise LocalBookError(
            f"文件过大（{size // (1024 * 1024)}MB > {MAX_FILE_BYTES // (1024 * 1024)}MB 上限）"
            "——本地书整本解析需入内存，超大文件请先切分"
        )
    if size == 0:
        raise LocalBookError("文件为空（0 字节）")
    return path


def resolve_book_file(book_id: str) -> tuple[Path, str]:
    """三道门解析已注册本地书文件 → ``(path, display_title)``。"""
    bid = (book_id or "").strip()
    if not _ID_RE.match(bid):
        raise LocalBookError(f"书 id 非法（须 12 位十六进制）: {book_id!r}")
    row = next((r for r in _load_index() if r.get("id") == bid), None)
    if row is None:
        raise LocalBookError(f"本地书架中不存在该书: {bid}")
    raw_path = str(row.get("path") or "").strip()
    path = _resolve_path(raw_path)
    title = str(row.get("title") or path.stem or "book").strip() or "book"
    return path, title


def load_rules() -> tuple[list[dict[str, Any]], int]:
    """`~/.musespiral/localbook-rules/*.json` → (自定义规则表, 坏条目数)。"""
    root = rules_root()
    if not root.is_dir():
        return [], 0
    texts: list[tuple[str, str]] = []
    for path in sorted(root.glob("*.json")):
        try:
            texts.append((path.name, path.read_text(encoding="utf-8")))
        except OSError:
            texts.append((path.name, ""))
    return lb_rules.load_rules_from_texts(texts)


def all_rules() -> dict[str, Any]:
    """规则 profile 清单（内置三档 + 用户自定义 + 坏条目计数）。"""
    custom, bad = load_rules()
    return {"rules": lb_rules.all_rules(custom), "bad": bad}


def _resolve_rule(rule_id: str | None) -> dict[str, Any]:
    custom, _bad = load_rules()
    return lb_rules.get_rule(rule_id, custom)


def read_book_text(path: Path) -> tuple[str, dict[str, Any]]:
    """读整书 → `(text, charset_info)`；解码失败按探测结果 replace 兜底。"""
    raw = path.read_bytes()
    info = lb_charset.detect_bytes(raw)
    try:
        text = raw.decode(info["charset"], errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
        info = {**info, "charset": "utf-8", "confidence": 0.3}
    text = text.lstrip("\ufeff")
    return text, info
