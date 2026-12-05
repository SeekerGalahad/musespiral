"""书稿目录文件系统薄层（01 §2.1）。

书目录 = `<root>/<slug>.book/`（sidecar 后缀形态，总控裁决 ③）——本层只做：
slug/id 形态校验、书内相对路径的越界防护（services 不 import studio，
`_resolve_inside` 同款校验在这里独立实现）、原子写（复用
filesystem.atomic_write_bytes）、快照池（`state/snapshots/<node_id>/
<ts>-<sha8>.md`，保 backup_keep_count 份，MUSESPIRAL_BAK_KEEP 同口径）。

不得出现任何「删除整书」接口：删书 = 使用者在文件系统里移走
`<slug>.book/` 目录（不可逆动作不做成代码路径）。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .filesystem import atomic_write_bytes, backup_keep_count

__all__ = [
    "BOOK_DIR_SUFFIX",
    "BookFsError",
    "BookFs",
    "NODE_ID_RE",
    "POOL_NAME_RE",
    "SLUG_RE",
    "book_dir",
]

# 书 slug：`^[a-z0-9][a-z0-9_-]{0,63}$`（00 §3.2；中文只在 book.yaml::title）
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# 节点 id：n + 6 位十进制
NODE_ID_RE = re.compile(r"^n\d{6}$")
# 快照池文件名：<ts>-<sha8>.md（ts=YYYYMMDD-HHMMSS，同秒冲突追加 -N 序号）
POOL_NAME_RE = re.compile(r"^(\d{8}-\d{6})(?:-(\d+))?-[0-9a-f]{8}\.md$")

BOOK_DIR_SUFFIX = ".book"
_NODE_DIR = "nodes"
_POOL_DIR = ("state", "snapshots")
_POOL_KEEP = backup_keep_count


class BookFsError(ValueError):
    """书目录层的可读失败（slug/id 非法、路径越界）。"""


def book_dir(root: str | Path, slug: str) -> Path:
    """校验 slug 后拼 `<root>/<slug>.book`（不要求存在；越界一律拒绝）。"""
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug or ""):
        raise BookFsError(
            f"非法书稿 slug（须匹配 ^[a-z0-9][a-z0-9_-]{{0,63}}$）: {slug!r}"
        )
    return Path(root).expanduser().resolve() / f"{slug}{BOOK_DIR_SUFFIX}"


@dataclass(frozen=True)
class PoolEntry:
    """快照池一项（文件名即元数据：ts + sha8，无索引文件）。"""

    name: str  # 含扩展名的文件名（<ts>-<sha8>.md）
    ts: str  # YYYYMMDD-HHMMSS
    seq: int  # 同秒序号（缺省 0）
    sha8: str  # 内容 sha256 前 8 位


class BookFs:
    """单本书的文件门面：所有路径以书目录为边界（越界 BookFsError）。"""

    def __init__(self, root: str | Path, slug: str) -> None:
        self.slug = slug
        self.dir = book_dir(root, slug)

    # ---- 路径防护 ----

    def resolve(self, rel: str) -> Path:
        """书内相对路径 → 绝对路径；`..`/绝对路径/NUL/越界一律拒绝。"""
        raw = (rel or "").strip()
        if not raw:
            raise BookFsError("书内相对路径不能为空")
        if "\x00" in raw:
            raise BookFsError("路径含非法字符（NUL）")
        if Path(raw).is_absolute() or raw.startswith(("/", "~")):
            raise BookFsError(f"只接受书目录内相对路径: {raw!r}")
        parts = Path(raw).parts
        if any(part in ("..", ".") for part in parts):
            raise BookFsError(f"路径不得含 .. / . 段: {raw!r}")
        resolved = (self.dir / raw).resolve()
        try:
            resolved.relative_to(self.dir)
        except ValueError:
            raise BookFsError(f"路径越界（必须仍在书目录内）: {raw!r}") from None
        return resolved

    # ---- 基础读写 ----

    def read_text(self, rel: str) -> str:
        path = self.resolve(rel)
        if not path.is_file():
            raise FileNotFoundError(f"书内文件不存在: {rel}")
        return path.read_text(encoding="utf-8")

    def write_text_atomic(self, rel: str, text: str) -> None:
        path = self.resolve(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, text.encode("utf-8"))

    def exists(self, rel: str) -> bool:
        return self.resolve(rel).exists()

    def list_dir(self, rel: str) -> list[Path]:
        """书内目录清单（文件，排序；目录缺失/非目录 → 空表）。"""
        path = self.resolve(rel)
        if not path.is_dir():
            return []
        return sorted(p for p in path.iterdir() if p.is_file())

    def remove_file(self, rel: str) -> None:
        """仅限书目录内的单文件删除（目录拒绝——整书删除不是本层职责）。"""
        path = self.resolve(rel)
        if path.is_dir():
            raise BookFsError(f"refusing to remove directory: {rel}")
        path.unlink(missing_ok=True)

    def node_path(self, node_id: str) -> Path:
        """节点正文文件路径（id 形态校验先行）。"""
        if not NODE_ID_RE.fullmatch(node_id or ""):
            raise BookFsError(f"非法节点 id（n + 6 位十进制）: {node_id!r}")
        return self.resolve(f"{_NODE_DIR}/{node_id}.md")

    # ---- 快照池 ----

    def backup_to_pool(
        self, node_id: str, text: str, *, keep: int | None = None
    ) -> PoolEntry:
        """当前正文入快照池并滚动保留（默认 backup_keep_count() 份）。"""
        if not NODE_ID_RE.fullmatch(node_id or ""):
            raise BookFsError(f"非法节点 id（n + 6 位十进制）: {node_id!r}")
        sha8 = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        pool_dir = self.dir.joinpath(*_POOL_DIR, node_id)
        pool_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        seq = 0
        name = f"{ts}-{sha8}.md"
        while (pool_dir / name).exists():
            seq += 1
            name = f"{ts}-{seq}-{sha8}.md"
        atomic_write_bytes(pool_dir / name, text.encode("utf-8"))
        self._prune_pool(node_id, keep if keep is not None else _POOL_KEEP())
        return PoolEntry(name=name, ts=ts, seq=seq, sha8=sha8)

    def list_pool(self, node_id: str) -> list[PoolEntry]:
        """快照池清单（新→旧；文件名字典序即时间序，非法名不认）。"""
        pool_dir = self.dir.joinpath(*_POOL_DIR, node_id)
        if not pool_dir.is_dir():
            return []
        entries: list[PoolEntry] = []
        for p in pool_dir.iterdir():
            m = POOL_NAME_RE.fullmatch(p.name)
            if m is None or not p.is_file():
                continue
            entries.append(
                PoolEntry(
                    name=p.name,
                    ts=m.group(1),
                    seq=int(m.group(2) or 0),
                    sha8=p.name.split("-")[-1].removesuffix(".md"),
                )
            )
        entries.sort(key=lambda e: (e.ts, e.seq), reverse=True)
        return entries

    def read_pool(self, node_id: str, name: str) -> str:
        """读一份快照（名字形态校验先行——拒绝借池名穿越）。"""
        if POOL_NAME_RE.fullmatch(name or "") is None:
            raise BookFsError(f"非法快照名: {name!r}")
        pool_dir = self.dir.joinpath(*_POOL_DIR, node_id)
        path = pool_dir / name
        resolved = path.resolve()
        try:
            resolved.relative_to(self.dir)
        except ValueError:
            raise BookFsError(f"路径越界: {name!r}") from None
        if not resolved.is_file():
            raise FileNotFoundError(f"快照不存在: {name}")
        return resolved.read_text(encoding="utf-8")

    def _prune_pool(self, node_id: str, keep: int) -> None:
        entries = self.list_pool(node_id)
        for old in entries[max(keep, 0) :]:
            path = self.dir.joinpath(*_POOL_DIR, node_id, old.name)
            try:
                resolved = path.resolve()
                resolved.relative_to(self.dir)
            except ValueError:  # pragma: no cover — 名单来自本池，防御性跳过
                continue
            if old.name.endswith(".md") and resolved.is_file():
                resolved.unlink(missing_ok=True)
