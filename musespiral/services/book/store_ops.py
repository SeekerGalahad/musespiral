"""书稿存储写面（v1.4 Wave 3 自 services/book/store.py 拆出，行为零变更）。"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from ...core.tree import ops, validate as _validate_tree
from ...core.tree.model import NodeMeta, TreeDoc
from ...core.tree.numbering import compute_numbers
from ...infra.storage.tree_fs import SLUG_RE, BookFs
from ..article_apply import ConflictError, body_sha256
from .store_codec import (
    _BOOK_DEFAULTS,
    _BOOK_FILE,
    _NODE_DIR,
    _NODE_FIELDS,
    _STATS_FILE,
    _TOC_FILE,
    _TREE_BAK_FILE,
    _TREE_FILE,
    BookError,
    BookExistsError,
    BookNotFoundError,
    BookView,
    _append_op,
    _dump_yaml,
    _load_yaml,
    _node_head_extras,
    _read_stats,
    _refresh_stats_node,
    _refresh_toc,
    _serialized,
    _sha_of,
    _to_int,
    _write_stats,
    serialize_node_text,
    split_node_text,
    tree_to_yaml,
)
from .store_read import _flatten, _load_book_fs, _parent_id, load_book


def create_book(
    root: str | Path,
    slug: str,
    title: str,
    *,
    kind: str = "novel",
    lang: str = "zh",
) -> BookView:
    """新建书目录（book.yaml + tree.yaml + 骨架）。同名已存在即拒绝。"""
    if not SLUG_RE.fullmatch(slug or ""):
        raise BookError(f"非法书稿 slug: {slug!r}")
    if not title.strip():
        raise BookError("缺少书名 title")
    fs = BookFs(root, slug)
    if fs.dir.exists():
        raise BookExistsError(f"同名书稿已存在: {slug}")
    fs.dir.mkdir(parents=True)
    fs.resolve(_NODE_DIR).mkdir(parents=True, exist_ok=True)
    fs.resolve("state").mkdir(parents=True, exist_ok=True)
    book = {
        **_BOOK_DEFAULTS,
        "slug": slug,
        "title": title.strip(),
        "kind": kind,
        "lang": lang,
        "next_seq": 1,
    }
    fs.write_text_atomic(_BOOK_FILE, _dump_yaml(book))
    fs.write_text_atomic(_TREE_FILE, tree_to_yaml(TreeDoc()))
    fs.write_text_atomic(_TOC_FILE, f"# {book['title']}\n")
    _write_stats(fs, {"nodes": {}, "total_chars": 0})
    return load_book(root, slug)


@_serialized
def update_book(root: str | Path, slug: str, patch: dict[str, Any]) -> dict[str, Any]:
    """改 book.yaml（浅合并：dict 值按键合并、标量与列表整键替换）。"""
    fs = _load_book_fs(root, slug)
    try:
        current = _load_yaml(fs.read_text(_BOOK_FILE))
    except (FileNotFoundError, yaml.YAMLError):
        current = {}
    if not isinstance(current, dict):
        current = {}
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(current.get(key), dict):
            current[key] = {**current[key], **value}
        else:
            current[key] = value
    fs.write_text_atomic(_BOOK_FILE, _dump_yaml(current))
    return {"book": current}


def _node_bodies(target_dir: Path, doc: TreeDoc) -> list[tuple[NodeMeta, str]]:
    out: list[tuple[NodeMeta, str]] = []
    for meta in _flatten(doc):
        path = target_dir / _NODE_DIR / f"{meta.id}.md"
        if path.is_file():
            out.append((meta, split_node_text(path.read_text(encoding="utf-8"))[1]))
    return out


def _count_chars(text: str) -> int:
    from ...core.tree.count import count_chars

    return count_chars(text)


def write_book_skeleton(
    target_dir: Path,
    book: dict[str, Any],
    doc: TreeDoc,
    numbers: dict[str, str],
) -> None:
    """在指定目录落书骨架（导入的临时装配路径用；不动既有书目录）。"""
    bodies = _node_bodies(target_dir, doc)
    (target_dir / _BOOK_FILE).write_text(_dump_yaml(book), encoding="utf-8")
    (target_dir / _TREE_FILE).write_text(tree_to_yaml(doc), encoding="utf-8")
    toc_lines = [f"# {book.get('title') or ''}", ""]
    stack: list[tuple[NodeMeta, int]] = [(n, 0) for n in reversed(doc.nodes)]
    while stack:
        meta, depth = stack.pop()
        label = numbers.get(meta.id) or ""
        title = f"{label} {meta.title}".strip() or meta.id
        toc_lines.append(f"{'  ' * depth}- {meta.id} {title}")
        stack.extend((c, depth + 1) for c in reversed(meta.children))
    (target_dir / _TOC_FILE).write_text("\n".join(toc_lines) + "\n", encoding="utf-8")
    (target_dir / "state").mkdir(exist_ok=True)
    (target_dir / _STATS_FILE).write_text(
        json.dumps(
            {
                "nodes": {
                    m.id: {"sha256": body_sha256(b), "chars": _count_chars(b)}
                    for m, b in bodies
                },
                "total_chars": sum(_count_chars(b) for _, b in bodies),
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )


@_serialized
def save_tree(
    root: str | Path,
    slug: str,
    new_tree: TreeDoc,
    base_sha: str | None = None,
    *,
    op: str = "save_tree",
    op_args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """保存逻辑树：零 error → 原子写 tree.yaml（旧文件入 .bak）→ 追加 ops.jsonl → 刷新 ToC.md。"""
    fs = _load_book_fs(root, slug)
    issues = _validate_tree(new_tree)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise BookError(
            "树校验未过（落盘前必须零 error）: "
            + "; ".join(f"{i.code}:{i.node_id}" for i in errors)
        )
    raw_now = fs.read_text(_TREE_FILE)
    if base_sha is not None and _sha_of(raw_now) != base_sha:
        raise ConflictError("树已被其他操作修改，请刷新后再保存")
    fs.write_text_atomic(_TREE_BAK_FILE, raw_now)
    new_raw = tree_to_yaml(new_tree)
    fs.write_text_atomic(_TREE_FILE, new_raw)
    book = _load_yaml(fs.read_text(_BOOK_FILE))
    _refresh_toc(fs, book if isinstance(book, dict) else {}, new_tree, compute_numbers(new_tree))
    _append_op(
        fs,
        {
            "op": op,
            "args": op_args or {},
            "before_sha": _sha_of(raw_now),
            "after_sha": _sha_of(new_raw),
        },
    )
    return {"tree_sha": _sha_of(new_raw), "issues": issues}


@_serialized
def save_node(
    root: str | Path,
    slug: str,
    node_id: str,
    text: str,
    base_sha256: str,
) -> dict[str, Any]:
    """保存正文：乐观锁（不匹配 → ConflictError）→ 备份 → 原子写（身份头刷新）→ 刷新 stats。"""
    fs = _load_book_fs(root, slug)
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    path = fs.node_path(node_id)
    head_now: dict[str, Any] = {}
    if path.is_file():
        raw_now = path.read_text(encoding="utf-8")
        head_now = _node_head_extras(raw_now)
        _, body_now = split_node_text(raw_now)
    else:
        body_now = ""
    if body_sha256(body_now) != base_sha256:
        raise ConflictError("正文已被修改（base_sha256 过期），请刷新后再保存")
    fs.backup_to_pool(node_id, body_now)
    new_raw = serialize_node_text(meta, _parent_id(view.doc, node_id), text, keep=head_now)
    fs.write_text_atomic(f"{_NODE_DIR}/{node_id}.md", new_raw)
    stats = _read_stats(fs)
    _refresh_stats_node(fs, stats, node_id, text)
    _write_stats(fs, stats)
    return {"sha256": body_sha256(text), "chars": _count_chars(text)}


@_serialized
def apply_node(
    root: str | Path,
    slug: str,
    node_id: str,
    hunks: list[dict[str, Any]],
    base_sha256: str,
) -> dict[str, Any]:
    """候选稿按 hunk 采纳（01 §4.3/§0.5）：乐观锁 → 自动快照 → 落盘 → ops 审计。"""
    from ..article_apply import apply_hunks

    fs = _load_book_fs(root, slug)
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None or not fs.node_path(node_id).is_file():
        raise BookNotFoundError(f"节点不存在: {node_id}")
    raw = fs.read_text(f"{_NODE_DIR}/{node_id}.md")
    head_now = _node_head_extras(raw)
    _, body = split_node_text(raw)
    new_body, applied = apply_hunks(body, hunks=hunks, base_sha256=base_sha256)
    fs.backup_to_pool(node_id, body)
    fs.write_text_atomic(
        f"{_NODE_DIR}/{node_id}.md",
        serialize_node_text(meta, _parent_id(view.doc, node_id), new_body, keep=head_now),
    )
    stats = _read_stats(fs)
    _refresh_stats_node(fs, stats, node_id, new_body)
    _write_stats(fs, stats)
    _append_op(
        fs,
        {
            "op": "node_apply",
            "args": {"node_id": node_id, "hunks": len(hunks)},
            "before_sha": body_sha256(body),
            "after_sha": body_sha256(new_body),
        },
    )
    return {"sha256": body_sha256(new_body), "applied": applied}


@_serialized
def create_node(
    root: str | Path,
    slug: str,
    parent_id: str | None,
    meta: NodeMeta,
    *,
    index: int | None = None,
) -> dict[str, Any]:
    """建卷/章：分配 id（next_seq 单调不复用）→ 插树保存 → 建空正文文件。"""
    fs = _load_book_fs(root, slug)
    book = _load_yaml(fs.read_text(_BOOK_FILE))
    if not isinstance(book, dict):
        book = {}
    view = load_book(root, slug)
    if parent_id is not None and ops.find(view.doc, parent_id) is None:
        raise BookNotFoundError(f"父节点不存在: {parent_id}")
    new_id, next_seq_new = ops.next_node_id(view.doc, next_seq=_to_int(book.get("next_seq"), 1))
    meta_new = replace(meta, id=new_id)
    if parent_id is None:
        idx = len(view.doc.nodes) if index is None else index
    else:
        parent = ops.find(view.doc, parent_id)
        assert parent is not None
        idx = len(parent.children) if index is None else index
    new_doc = ops.insert(view.doc, parent_id, idx, meta_new)
    out = save_tree(
        root, slug, new_doc, op="node_create", op_args={"node_id": new_id, "parent": parent_id}
    )
    fs.node_path(new_id).write_text(serialize_node_text(meta_new, parent_id, ""), encoding="utf-8")
    book["next_seq"] = next_seq_new
    fs.write_text_atomic(_BOOK_FILE, _dump_yaml(book))
    return {"node_id": new_id, "next_seq": next_seq_new, "tree_sha": out["tree_sha"]}


@_serialized
def update_node(root: str | Path, slug: str, node_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    """改节点元数据（title/status/labels/…；pov_default 等小说域键走 extra 合并）。"""
    _load_book_fs(root, slug)
    view = load_book(root, slug)
    if ops.find(view.doc, node_id) is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    named: dict[str, Any] = {}
    extra_patch: dict[str, Any] = {}
    for key, value in patch.items():
        if key == "id":
            raise BookError("节点 id 不可变")
        if key in _NODE_FIELDS:
            named["labels" if key == "labels" else key] = (
                tuple(str(x) for x in value or ()) if key == "labels" else value
            )
        else:
            extra_patch[key] = value
    if extra_patch:
        current = ops.find(view.doc, node_id)
        assert current is not None
        merged = dict(current.extra)
        for k, v in extra_patch.items():
            if v is None:
                merged.pop(str(k), None)
            else:
                merged[str(k)] = str(v)
        named["extra"] = merged
    if not named:
        raise BookError("缺少要修改的字段")
    new_doc = ops.replace_meta(view.doc, node_id, **named)
    return save_tree(
        root,
        slug,
        new_doc,
        op="node_update",
        op_args={"node_id": node_id, "fields": sorted(k for k in named if k != "extra")},
    )


@_serialized
def move_node(
    root: str | Path,
    slug: str,
    node_id: str,
    parent_id: str | None,
    index: int,
) -> dict[str, Any]:
    """移动/重排/换父（只改 tree.yaml 位置；正文文件名 = 不可变 id 不动）。"""
    _load_book_fs(root, slug)
    view = load_book(root, slug)
    new_doc = ops.move(view.doc, node_id, parent_id, index)
    return save_tree(
        root,
        slug,
        new_doc,
        op="node_move",
        op_args={"node_id": node_id, "parent": parent_id, "index": index},
    )


@_serialized
def delete_node(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """删除节点：必须无子节点；先落快照再删文件与索引行（01 §0.5）。"""
    fs = _load_book_fs(root, slug)
    view = load_book(root, slug)
    if ops.find(view.doc, node_id) is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    new_doc = ops.delete(view.doc, node_id)
    path = fs.node_path(node_id)
    if path.is_file():
        fs.backup_to_pool(node_id, split_node_text(path.read_text(encoding="utf-8"))[1])
        fs.remove_file(f"{_NODE_DIR}/{node_id}.md")
    return save_tree(root, slug, new_doc, op="node_delete", op_args={"node_id": node_id})
