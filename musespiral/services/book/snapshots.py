"""节点快照（01 §2.6）：手动快照 / 清单 / 回滚。

池 = `state/snapshots/<node_id>/<ts>-<sha8>.md`（infra.storage.tree_fs 持有
命名与滚动保留，保 backup_keep_count 份）。回滚先把当前正文自动快照
（「撤销可撤销」），再以快照内容走保存路径（身份头随 tree.yaml 刷新、
stats 重算）。全部写路径按 slug 串行（store._serialized）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.tree import ops
from ...infra.storage.tree_fs import BookFs
from .store import (
    BookNotFoundError,
    _count_chars,
    _load_book_fs,
    _node_head_extras,
    _parent_id,
    _read_stats,
    _refresh_stats_node,
    _slug_lock,
    _write_stats,
    load_book,
    serialize_node_text,
    split_node_text,
)

__all__ = ["create_snapshot", "list_snapshots", "restore_snapshot"]


def list_snapshots(root: str | Path, slug: str, node_id: str) -> list[dict[str, Any]]:
    """快照清单（新→旧；文件名即元数据）。"""
    fs = _load_book_fs(root, slug)
    return [
        {"name": e.name, "ts": e.ts, "seq": e.seq, "sha8": e.sha8}
        for e in fs.list_pool(node_id)
    ]


def create_snapshot(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """手动快照当前正文（confirm 动作）。"""
    with _slug_lock(slug):
        return _snapshot_entry(_load_book_fs(root, slug), root, slug, node_id)


def restore_snapshot(root: str | Path, slug: str, node_id: str, name: str) -> dict[str, Any]:
    """回滚到快照：当前内容先自动快照，再覆盖正文 + 刷新 stats（01 §2.6）。

    两步在同一把书锁内完成——自动快照与覆盖之间不插其他写者。
    """
    with _slug_lock(slug):
        fs = _load_book_fs(root, slug)
        _snapshot_entry(fs, root, slug, node_id)
        return _restore_locked(fs, root, slug, node_id, name)


def _snapshot_entry(fs: BookFs, root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    view = load_book(root, slug)
    if ops.find(view.doc, node_id) is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    path = fs.node_path(node_id)
    if not path.is_file():
        raise BookNotFoundError(f"节点文件缺失: {node_id}")
    body = split_node_text(path.read_text(encoding="utf-8"))[1]
    entry = fs.backup_to_pool(node_id, body)
    return {"name": entry.name, "ts": entry.ts, "seq": entry.seq, "sha8": entry.sha8}


def _restore_locked(fs: BookFs, root: str | Path, slug: str, node_id: str, name: str) -> dict[str, Any]:
    from ..article_apply import body_sha256

    fs = _load_book_fs(root, slug)
    text = fs.read_pool(node_id, name)  # 名单外/缺失在这里拒绝
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    body = split_node_text(text)[1]  # 池内文件带身份头的按头剥（手工放进去的也容忍）
    # 回滚重建头块时保留**当前节点头块的非身份键**（池内是纯正文，无扩展键可保留；
    # 扩展键真值在现役节点文件上，见 store.serialize_node_text/#34）。
    keep: dict[str, Any] = {}
    node_path = fs.node_path(node_id)
    if node_path.is_file():
        keep = _node_head_extras(node_path.read_text(encoding="utf-8"))
    fs.write_text_atomic(
        f"nodes/{node_id}.md",
        serialize_node_text(meta, _parent_id(view.doc, node_id), body, keep=keep),
    )
    stats = _read_stats(fs)
    _refresh_stats_node(fs, stats, node_id, body)
    _write_stats(fs, stats)
    return {"sha256": body_sha256(body), "chars": _count_chars(body)}
