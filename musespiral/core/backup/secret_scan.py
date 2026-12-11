"""密钥与敏感路径硬阻断。零 I/O，命中时不回显明文。"""

from __future__ import annotations

import fnmatch
import re

MAX_BACKUP_FILE_BYTES = 5 * 1024 * 1024

_DIR_PARTS = frozenset({
    "cookies",
    "backup_repo",
    ".git",
    "book_cache",
    "media_preview",
    "__pycache__",
    "node_modules",
})
_EXACT_NAMES = frozenset({"ai.json", "credentials.json", "imagehost.json", "token.json"})
_BINARY_SUFFIXES = frozenset({
    ".mp3", ".mp4", ".m4b", ".wav", ".mov", ".mkv", ".webm",
    ".sqlite", ".sqlite3", ".db", ".zip", ".tar", ".gz",
    ".png", ".jpg", ".jpeg", ".webp",
})
_KEY_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx"})

_SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("openai_proj_key", re.compile(r"sk-proj-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    (
        "credential_assignment",
        re.compile(
            r"(?i)[\"']?(api[_-]?key|app[_-]?secret|access[_-]?token|client[_-]?secret|private[_-]?key)[\"']?"
            r"\s*[:=]\s*[\"']?[A-Za-z0-9_\-./+]{12,}"
        ),
    ),
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*")),
    ("cookie", re.compile(r"(?i)\b(Cookie|Set-Cookie)\s*:\s*[^\n]{16,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)


def _mask(secret: str) -> str:
    head = secret[:4]
    return f"{head}***"


def is_forbidden_path(rel_path: str) -> str | None:
    """命中返回阻断原因；安全路径返回 None。"""
    text = (rel_path or "").replace("\\", "/").strip()
    if not text or text in {".", "/"}:
        return "空路径"
    parts = [p for p in text.split("/") if p not in {"", "."}]
    if any(p == ".." for p in parts):
        return "路径穿越"
    for part in parts:
        if part.casefold() in _DIR_PARTS:
            return f"敏感目录 {part}"
    name = parts[-1]
    folded = name.casefold()
    if folded in _EXACT_NAMES or fnmatch.fnmatch(folded, "credentials*.json"):
        return f"敏感文件名 {name}"
    if folded == ".env" or (folded.startswith(".env.") and folded != ".env.example"):
        return f"敏感文件名 {name}"
    if folded.startswith("id_rsa") or folded.startswith("id_ed25519"):
        return f"私钥文件名 {name}"
    suffix = ""
    if "." in name:
        suffix = name[name.rfind("."):].casefold()
    if suffix in _KEY_SUFFIXES:
        return f"密钥后缀 {suffix}"
    if suffix in _BINARY_SUFFIXES:
        return f"二进制或大体积后缀 {suffix}"
    return None


def scan_text_for_secrets(rel_path: str, text: str) -> list[dict[str, object]]:
    """返回脱敏命中。preview 只有前 4 个字符。"""
    hits: list[dict[str, object]] = []
    body = text or ""
    for rule, pattern in _SECRET_RULES:
        for match in pattern.finditer(body):
            raw = match.group(0)
            line = body.count("\n", 0, match.start()) + 1
            hits.append({
                "path": rel_path,
                "line": line,
                "rule": rule,
                "masked_preview": _mask(raw),
            })
    return hits


def render_backup_gitignore() -> str:
    names = [
        "ai.json",
        "credentials.json",
        "credentials*.json",
        "imagehost.json",
        "token.json",
        ".env",
        ".env.*",
        "!.env.example",
        "*.pem",
        "*.key",
        "*.p12",
        "*.pfx",
        "id_rsa*",
        "id_ed25519*",
        "cookies/",
        "backup_repo/",
        "*.mp3",
        "*.mp4",
        "*.m4b",
        "*.wav",
    ]
    return "\n".join(names) + "\n"
