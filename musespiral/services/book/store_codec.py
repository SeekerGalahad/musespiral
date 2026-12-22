"""书稿存储编解码、并发锁与元数据底座（v1.4 Wave 3 自 services/book/store.py 拆出）。"""
from __future__ import annotations

import functools
import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

import yaml

from ...core.tree.model import Issue, NodeMeta, SceneSpan, TreeDoc
from ...infra.storage.tree_fs import BookFs
from ..article_apply import body_sha256

_SCHEMA_VERSION = 1
_NODE_DIR = "nodes"
_TOC_FILE = "ToC.md"
_TREE_FILE = "tree.yaml"
_TREE_BAK_FILE = "tree.yaml.bak"
_BOOK_FILE = "book.yaml"
_STATS_FILE = "state/stats.json"
_OPS_FILE = "state/ops.jsonl"
_BOOK_DEFAULTS: dict[str, Any] = {
    "schema_version": _SCHEMA_VERSION,
    "kind": "novel",
    "lang": "zh",
    "targets": {},
    "labels_def": [],
    "status_flow": ["outline", "drafting", "revising", "locked"],
    "compile_profiles": {},
    "fiction": {},
}
_NODE_FIELDS = frozenset(
    (
        "kind",
        "title",
        "status",
        "numbering",
        "compile",
        "labels",
        "synopsis",
        "target_chars",
        "scene_break",
        "notes",
    )
)
_IDENTITY_HEAD_KEYS = frozenset(("id", "title", "parent"))

_T = TypeVar("_T")

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _slug_lock(slug: str) -> threading.RLock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(slug)
        if lock is None:
            lock = _LOCKS[slug] = threading.RLock()
        return lock


def _serialized(fn: Callable[..., _T]) -> Callable[..., _T]:
    """写路径装饰器：slug=首参，读-改-写全程按书串行。"""

    @functools.wraps(fn)
    def wrapper(slug: str, *args: Any, **kwargs: Any) -> _T:
        with _slug_lock(str(slug)):
            return fn(slug, *args, **kwargs)

    return wrapper


class BookError(ValueError):
    """书稿域可读失败（表现层 400 语义）。"""


class BookExistsError(BookError):
    """同名书稿已存在（表现层 409 语义——资源冲突，非请求形状错）。"""


class BookNotFoundError(LookupError):
    """书或节点不存在（表现层 404 语义）。"""


@dataclass
class BookView:
    """`load_book` 读面：book.yaml + tree.yaml + stats（一次取齐）。"""

    slug: str
    root: Path
    book: dict[str, Any]
    doc: TreeDoc
    numbers: dict[str, str]
    stats: dict[str, Any]
    issues: tuple[Issue, ...] = ()
    recovered: str | None = None
    tree_sha: str = ""


@dataclass
class NodeView:
    """`load_node` 读面（01 §0.5 GET /api/book/node 的服务层形状）。"""

    node_id: str
    meta: NodeMeta
    text: str
    sha256: str
    scenes: tuple[SceneSpan | Issue, ...]
    scene_map: dict[str, SceneSpan]
    beats: dict[str, Any]
    identity_stale: bool = False
    issues: tuple[Issue, ...] = ()


def _dump_yaml(data: Any) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def _load_yaml(text: str) -> Any:
    return yaml.safe_load(text)


def _sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _node_to_row(meta: NodeMeta) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": meta.id,
        "kind": meta.kind,
        "title": meta.title,
        "status": meta.status,
        "numbering": meta.numbering,
        "compile": meta.compile,
    }
    if meta.labels:
        row["labels"] = list(meta.labels)
    if meta.synopsis:
        row["synopsis"] = meta.synopsis
    if meta.target_chars:
        row["target_chars"] = meta.target_chars
    row["scene_break"] = meta.scene_break
    if meta.notes:
        row["notes"] = meta.notes
    if meta.extra:
        row["extra"] = dict(meta.extra)
    return row


def tree_to_yaml(doc: TreeDoc) -> str:
    """TreeDoc → tree.yaml 文本（嵌套；children 空则省略）。"""

    def _row(meta: NodeMeta) -> dict[str, Any]:
        row = _node_to_row(meta)
        if meta.children:
            row["children"] = [_row(c) for c in meta.children]
        return row

    return _dump_yaml(
        {"schema_version": _SCHEMA_VERSION, "nodes": [_row(n) for n in doc.nodes]}
    )


def tree_from_yaml(text: str) -> TreeDoc:
    """tree.yaml 文本 → TreeDoc；未知键收进 extra（pov_default 等小说域元数据）。"""
    data = _load_yaml(text)
    if not isinstance(data, dict):
        raise BookError("tree.yaml 顶层不是映射")

    def _labels(value: Any) -> tuple[str, ...]:
        if isinstance(value, (list, tuple)):
            return tuple(str(x) for x in value)
        return ()

    def _node(row: Any) -> NodeMeta:
        if not isinstance(row, dict):
            return NodeMeta(id="", title="")
        known: dict[str, Any] = {}
        extra: dict[str, str] = {}
        for key, value in row.items():
            if key in ("id", "children"):
                continue
            if key == "extra" and isinstance(value, dict):
                extra.update({str(k): str(v) for k, v in value.items()})
            elif key in _NODE_FIELDS:
                known[key] = value
            else:
                extra[str(key)] = str(value)
        children_rows = row.get("children") or []
        return NodeMeta(
            id=str(row.get("id") or ""),
            title=str(known.get("title") or ""),
            kind=str(known.get("kind") or "chapter"),
            status=str(known.get("status") or "outline"),
            numbering=str(known.get("numbering") or "normal"),
            compile=str(known.get("compile") or "inherit"),
            labels=_labels(known.get("labels")),
            synopsis=str(known.get("synopsis") or ""),
            target_chars=_to_int(known.get("target_chars")),
            scene_break=str(known.get("scene_break") or "auto"),
            notes=str(known.get("notes") or ""),
            extra=extra,
            children=tuple(_node(c) for c in children_rows),
        )

    nodes_rows = data.get("nodes") or []
    if not isinstance(nodes_rows, list):
        raise BookError("tree.yaml 的 nodes 不是列表")
    return TreeDoc(
        schema_version=_to_int(data.get("schema_version"), _SCHEMA_VERSION),
        nodes=tuple(_node(r) for r in nodes_rows),
    )


def split_node_text(text: str) -> tuple[dict[str, str], str]:
    """节点文件 → (身份头, 正文)。无头文件按 ({}, 全文) 容忍。"""
    if not text.startswith("---\n"):
        return {}, text
    lines = text.split("\n")
    end: int | None = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    head: dict[str, str] = {}
    try:
        parsed = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError:
        parsed = None
    if isinstance(parsed, dict):
        head = {str(k): str(v) for k, v in parsed.items()}
    return head, "\n".join(lines[end + 1 :])


def _node_head_extras(text: str) -> dict[str, Any]:
    """节点文件 → 身份头里非身份键的原生值（供 `serialize_node_text.keep`）。"""
    if not text.startswith("---\n"):
        return {}
    lines = text.split("\n")
    end: int | None = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}
    try:
        parsed = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k): v for k, v in parsed.items() if str(k) not in _IDENTITY_HEAD_KEYS}


def serialize_node_text(
    meta: NodeMeta,
    parent_id: str | None,
    body: str,
    *,
    keep: Mapping[str, Any] | None = None,
) -> str:
    """身份头 + 正文（字节精确：文件 = 头块 + body 原样；body 为空则止于头块）。"""
    head: dict[str, Any] = {"id": meta.id, "title": meta.title}
    if parent_id:
        head["parent"] = parent_id
    if keep:
        for key, value in keep.items():
            name = str(key)
            if name not in _IDENTITY_HEAD_KEYS:
                head[name] = value
    return "---\n" + _dump_yaml(head) + "---\n" + body


def _append_op(fs: BookFs, record: dict[str, Any]) -> None:
    """结构操作记录追加（{op, ts, args, before_sha, after_sha}）。"""
    from ...jobs.store import now_iso

    row = {"ts": now_iso(), **record}
    path = fs.resolve(_OPS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _read_stats(fs: BookFs) -> dict[str, Any]:
    try:
        data = json.loads(fs.read_text(_STATS_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"nodes": {}, "total_chars": 0}
    return data if isinstance(data, dict) else {"nodes": {}, "total_chars": 0}


def _write_stats(fs: BookFs, stats: dict[str, Any]) -> None:
    from ...jobs.store import now_iso

    stats["updated_at"] = now_iso()
    fs.write_text_atomic(_STATS_FILE, json.dumps(stats, ensure_ascii=False, indent=1) + "\n")


def _refresh_stats_node(fs: BookFs, stats: dict[str, Any], node_id: str, body: str) -> None:
    from ...core.tree.count import count_chars

    nodes: dict[str, Any] = stats.setdefault("nodes", {})
    nodes[node_id] = {"sha256": body_sha256(body), "chars": count_chars(body)}
    stats["total_chars"] = sum(_to_int(n.get("chars")) for n in nodes.values())


def _refresh_toc(fs: BookFs, book: dict[str, Any], doc: TreeDoc, numbers: dict[str, str]) -> None:
    lines = [f"# {book.get('title') or fs.slug}", ""]
    stack: list[tuple[NodeMeta, int]] = [(n, 0) for n in reversed(doc.nodes)]
    while stack:
        meta, depth = stack.pop()
        label = numbers.get(meta.id) or ""
        title = f"{label} {meta.title}".strip() or meta.id
        lines.append(f"{'  ' * depth}- {meta.id} {title}")
        stack.extend((c, depth + 1) for c in reversed(meta.children))
    fs.write_text_atomic(_TOC_FILE, "\n".join(lines) + "\n")
