"""书稿存储读面（v1.4 Wave 3 自 services/book/store.py 拆出，行为零变更）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from ...core.tree import ops, rows_to_tree, validate as _validate_tree
from ...core.tree.model import Issue, NodeMeta, SceneSpan, TreeDoc
from ...core.tree.numbering import compute_numbers
from ...core.tree.scene_parse import parse_scenes
from ...infra.storage.tree_fs import NODE_ID_RE, SLUG_RE, BookFs
from ..article_apply import body_sha256
from .store_codec import (
    _BOOK_DEFAULTS,
    _BOOK_FILE,
    _NODE_DIR,
    _STATS_FILE,
    _TREE_BAK_FILE,
    _TREE_FILE,
    BookError,
    BookNotFoundError,
    BookView,
    NodeView,
    _load_yaml,
    _read_stats,
    _sha_of,
    _to_int,
    split_node_text,
    tree_from_yaml,
)


def _load_book_fs(root: str | Path, slug: str) -> BookFs:
    if not SLUG_RE.fullmatch(slug or ""):
        raise BookNotFoundError(f"书不存在: {slug!r}")
    fs = BookFs(root, slug)
    if not fs.dir.is_dir():
        raise BookNotFoundError(f"书不存在: {slug}")
    return fs


def _read_tree(fs: BookFs) -> tuple[TreeDoc, str, str | None]:
    """读 tree.yaml：存在但解析失败 → 先试 .bak；文件缺失 → 身份头重建（01 §2.4）。"""
    try:
        raw = fs.read_text(_TREE_FILE)
    except FileNotFoundError:
        return _rebuild_from_headers(fs), "", "headers"
    sha = _sha_of(raw)
    try:
        return tree_from_yaml(raw), sha, None
    except (BookError, yaml.YAMLError):
        pass
    if fs.exists(_TREE_BAK_FILE):
        try:
            return tree_from_yaml(fs.read_text(_TREE_BAK_FILE)), sha, "tree"
        except (BookError, yaml.YAMLError):
            pass
    return _rebuild_from_headers(fs), sha, "headers"


def _rebuild_from_headers(fs: BookFs) -> TreeDoc:
    """节点身份头 → 树（按 id 序还原嵌套）。"""
    rows: list[dict[str, str]] = []
    for path in fs.list_dir(_NODE_DIR):
        head, _ = split_node_text(path.read_text(encoding="utf-8"))
        if head.get("id"):
            rows.append(
                {
                    "id": head["id"],
                    "title": head.get("title", ""),
                    "parent": head.get("parent", ""),
                }
            )
    doc, _issues = rows_to_tree(rows)
    return doc


def _flatten(doc: TreeDoc) -> tuple[NodeMeta, ...]:
    return ops.flatten(doc)


def load_book(root: str | Path, slug: str) -> BookView:
    """book.yaml + tree.yaml + stats.json 一次取齐（宽容：缺文件按默认补齐）。"""
    fs = _load_book_fs(root, slug)
    try:
        book = _load_yaml(fs.read_text(_BOOK_FILE))
    except (FileNotFoundError, yaml.YAMLError):
        book = {}
    if not isinstance(book, dict):
        book = {}
    merged = {**_BOOK_DEFAULTS, **book}
    doc, tree_sha, recovered = _read_tree(fs)
    issues = _validate_tree(doc)
    on_disk = {p.stem for p in fs.list_dir(_NODE_DIR)}
    if any(meta.id not in on_disk for meta in _flatten(doc)):
        issues = issues + tuple(
            Issue(code="MISSING_NODE", node_id=meta.id, message=f"节点文件缺失: {meta.id}")
            for meta in _flatten(doc)
            if meta.id not in on_disk
        )
    return BookView(
        slug=slug,
        root=Path(root).expanduser().resolve(),
        book=merged,
        doc=doc,
        numbers=compute_numbers(doc),
        stats=_read_stats(fs),
        issues=issues,
        recovered=recovered,
        tree_sha=tree_sha,
    )


def list_books(root: str | Path) -> list[dict[str, Any]]:
    """书架清单：扫根下 `*.book` 目录（宽容读；坏 book.yaml 跳过不塌）。"""
    base = Path(root).expanduser().resolve()
    out: list[dict[str, Any]] = []
    if not base.is_dir():
        return out
    for d in sorted(base.glob("*.book")):
        if not d.is_dir():
            continue
        try:
            book = yaml.safe_load((d / _BOOK_FILE).read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(book, dict):
            continue
        slug = d.name[: -len(".book")]
        stats: dict[str, Any] = {}
        try:
            loaded = json.loads((d / _STATS_FILE).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                stats = loaded
        except (OSError, json.JSONDecodeError):
            stats = {}
        total = _to_int(stats.get("total_chars"))
        target = _to_int((book.get("targets") or {}).get("total_chars"))
        last_node_id, last_mtime = "", 0.0
        nodes_dir = d / _NODE_DIR
        if nodes_dir.is_dir():
            for p in nodes_dir.glob("*.md"):
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                if mtime > last_mtime:
                    last_mtime, last_node_id = mtime, p.stem
        chapters = 0
        tree_file = d / _TREE_FILE
        if tree_file.is_file():
            try:
                doc = tree_from_yaml(tree_file.read_text(encoding="utf-8"))
                chapters = sum(1 for n in _flatten(doc) if n.kind == "chapter")
            except (OSError, BookError, yaml.YAMLError):
                chapters = 0
        out.append(
            {
                "slug": slug,
                "title": str(book.get("title") or slug),
                "kind": str(book.get("kind") or "novel"),
                "chapters": chapters,
                "chars": total,
                "progress": round(total / target, 4) if target > 0 else 0.0,
                "updated_at": str(stats.get("updated_at") or ""),
                "last_node_id": last_node_id,
            }
        )
    return out


def _parent_id(doc: TreeDoc, node_id: str) -> str | None:
    chain = ops.ancestors(doc, node_id)
    return chain[-1].id if chain else None


def _identity_of(meta: NodeMeta, parent_id: str | None) -> dict[str, str]:
    head = {"id": meta.id, "title": meta.title}
    if parent_id:
        head["parent"] = parent_id
    return head


def load_node(
    root: str | Path, slug: str, node_id: str, *, view: BookView | None = None
) -> NodeView:
    """节点读面：正文 + 元数据 + sha256 + 场景/锚解析结果 + issues。"""
    if not NODE_ID_RE.fullmatch(node_id or ""):
        raise BookNotFoundError(f"节点不存在: {node_id!r}")
    fs = _load_book_fs(root, slug)
    view = view if view is not None else load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    try:
        raw = fs.read_text(f"{_NODE_DIR}/{node_id}.md")
    except FileNotFoundError as exc:
        raise BookNotFoundError(f"节点文件缺失: {node_id}") from exc
    head, body = split_node_text(raw)
    canonical = _identity_of(meta, _parent_id(view.doc, node_id))
    stale = {k: v for k, v in head.items() if k in ("id", "title", "parent")} != canonical
    scenes = parse_scenes(body, node_id=node_id)
    scene_map = {s.sid: s for s in scenes if isinstance(s, SceneSpan)}
    from ...core.fiction import beat_spans

    return NodeView(
        node_id=node_id,
        meta=meta,
        text=body,
        sha256=body_sha256(body),
        scenes=scenes,
        scene_map=scene_map,
        beats=beat_spans(body, scene_map),
        identity_stale=stale,
        issues=view.issues,
    )
