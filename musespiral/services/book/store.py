"""书稿存储服务（01 §2.2：读写与并发）。

唯一真值是磁盘文件：`book.yaml`（书级清单）+ `tree.yaml`（逻辑树）+
`nodes/<id>.md`（正文，身份头 + 正文）。索引与统计一律可重建：
`ToC.md`、`state/stats.json` 是缓存，`state/ops.jsonl` 是结构操作审计。

并发边界（01 §0.1 五问 Q5）：按 slug 的 RLock + `@_serialized` 装饰器
（沿 services/compose/store.py 先例）；正文保存用 `base_sha256` 乐观锁
（digest 口径 = services.article_apply.body_sha256，前后端共享），不匹配
即 ConflictError（表现层 409）。身份头与 tree.yaml 冲突时以 tree.yaml
为准——读面只标 `identity_stale`，下次保存正文时刷新身份头（01 §0.2）。
"""
from __future__ import annotations

import functools
import hashlib
import json
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

import yaml

from ...core.tree import ops, rows_to_tree, validate as _validate_tree
from ...core.tree.model import Issue, NodeMeta, SceneSpan, TreeDoc
from ...core.tree.numbering import compute_numbers
from ...core.tree.scene_parse import parse_scenes
from ...infra.storage.tree_fs import NODE_ID_RE, SLUG_RE, BookFs
from ..article_apply import ConflictError, body_sha256

__all__ = [
    "BookError",
    "BookExistsError",
    "BookNotFoundError",
    "BookView",
    "NodeView",
    "apply_node",
    "create_book",
    "load_book",
    "load_node",
    "list_books",
    "move_node",
    "save_node",
    "save_tree",
    "tree_from_yaml",
    "tree_to_yaml",
    "update_book",
]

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

_T = TypeVar("_T")

# ---- 按 slug 串行（compose/store.py 同款纪律）----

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


# ---- 错误 ----


class BookError(ValueError):
    """书稿域可读失败（表现层 400 语义）。"""


class BookExistsError(BookError):
    """同名书稿已存在（表现层 409 语义——资源冲突，非请求形状错）。

    专用子类而非裸 BookError：表现层只把这一种冲突映射为 409，其余
    BookError 仍是 400（B1 设计 §3.4 状态口径）。继承 BookError 保证既有
    `pytest.raises(BookError)` 与裸 `except BookError` 均不受影响。
    """


class BookNotFoundError(LookupError):
    """书或节点不存在（表现层 404 语义）。"""


# ---- 视图 ----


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
    recovered: str | None = None  # None | "tree"（bak 恢复）| "headers"（身份头重建）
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
    identity_stale: bool = False  # 身份头与 tree.yaml 冲突（保存时刷新）
    issues: tuple[Issue, ...] = ()


# ---- YAML 底座 ----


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


# ---- tree.yaml 双向 ----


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


# ---- 身份头（nodes/<id>.md）----

# 身份头严格 schema 的权威键（值恒由 tree.yaml/父链派生）；其余键 = 非权威扩展
_IDENTITY_HEAD_KEYS = frozenset(("id", "title", "parent"))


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
    """节点文件 → 身份头里**非身份键**的原生值（供 `serialize_node_text.keep`）。

    身份头严格 schema 只认 id/title/parent（恒由 tree.yaml 派生、权威覆盖）；此外
    的键（如引文溯源写入的 `sources`）是「非权威扩展」。`serialize_node_text` 若
    只按 meta 重建头块，会把这些扩展**静默擦除**（Wave B 缺口 #34）——故保存前置
    读既有头块并原样回写。走原生 YAML 值（不 str 化）以支持 list/dict 等结构化
    扩展。无头/坏头 → `{}`（零扩展，行为与旧版一致）。
    """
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
    """身份头 + 正文（字节精确：文件 = 头块 + body 原样；body 为空则止于头块）。

    `keep` = 既有头块的**非身份键原生值**（`_node_head_extras` 产出）——非权威
    扩展（如 `sources`）原样回写；身份键（id/title/parent）恒被 meta/parent_id
    权威覆盖。缺省 `None` 时输出与旧版逐字节一致（向后兼容；无扩展的旧节点
    读→存→读不变）。
    """
    head: dict[str, Any] = {"id": meta.id, "title": meta.title}
    if parent_id:
        head["parent"] = parent_id
    if keep:
        for key, value in keep.items():
            name = str(key)
            if name not in _IDENTITY_HEAD_KEYS:
                head[name] = value
    return "---\n" + _dump_yaml(head) + "---\n" + body


# ---- ops.jsonl / stats.json ----


def _append_op(fs: BookFs, record: dict[str, Any]) -> None:
    """结构操作记录追加（{op, ts, args, before_sha, after_sha}）。"""
    from ...jobs.store import now_iso  # 时间戳单一权威（架构门：不得内联）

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


# ---- ToC.md（生成物，Git 审阅用）----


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


# ---- 读面 ----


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
    # 节点文件缺失（索引有、磁盘无）→ MISSING_NODE error（01 §2.4：不自动删索引）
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


def _flatten(doc: TreeDoc) -> tuple[NodeMeta, ...]:
    return ops.flatten(doc)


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
        out.append(
            {
                "slug": slug,
                "title": str(book.get("title") or slug),
                "kind": str(book.get("kind") or "novel"),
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
    """节点读面：正文 + 元数据 + sha256 + 场景/锚解析结果 + issues。

    `view` 供已持有本书 `BookView` 的调用方复用（免二次 `load_book` 磁盘读）。
    """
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


# ---- 写面 ----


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
    """改 book.yaml（浅合并：dict 值按键合并、标量与列表整键替换）。

    字段白名单在表现层；`locked` 保留态校验（status_flow 须含 locked）也在
    表现层——本函数只做读-改-写的原子落盘。
    """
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


def write_book_skeleton(
    target_dir: Path,
    book: dict[str, Any],
    doc: TreeDoc,
    numbers: dict[str, str],
) -> None:
    """在**指定目录**落书骨架（导入的临时装配路径用；不动既有书目录）。

    节点正文文件由调用方先行写入 target_dir/nodes/——这里只落
    yaml / ToC / stats（stats 由盘上节点文件现算，全量重建语义）。
    """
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
    """保存正文：乐观锁（不匹配 → ConflictError）→ 备份 → 原子写（身份头刷新）→ 刷新 stats。

    身份头刷新时**保留**既有头块的**非身份键**（`_node_head_extras` → `keep`），
    避免扩展键（如 sources）被静默擦除（Wave B 缺口 #34）。
    """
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
    head_now = _node_head_extras(raw)  # 保留非身份键扩展（#34；同 save_node）
    _, body = split_node_text(raw)
    new_body, applied = apply_hunks(body, hunks=hunks, base_sha256=base_sha256)
    fs.backup_to_pool(node_id, body)  # 采纳前自动快照（01 §2.6）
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
        assert parent is not None  # 上方已校验父节点存在
        idx = len(parent.children) if index is None else index
    new_doc = ops.insert(view.doc, parent_id, idx, meta_new)
    out = save_tree(root, slug, new_doc, op="node_create", op_args={"node_id": new_id, "parent": parent_id})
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
        assert current is not None  # 上方已查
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
    out = save_tree(
        root,
        slug,
        new_doc,
        op="node_update",
        op_args={"node_id": node_id, "fields": sorted(k for k in named if k != "extra")},
    )
    return out


@_serialized
def move_node(
    root: str | Path,
    slug: str,
    node_id: str,
    parent_id: str | None,
    index: int,
) -> dict[str, Any]:
    """移动/重排/换父（只改 tree.yaml 位置；正文文件名 = 不可变 id 不动）。"""
    _load_book_fs(root, slug)  # 书不存在 → BookNotFoundError（先于任何读）
    view = load_book(root, slug)
    new_doc = ops.move(view.doc, node_id, parent_id, index)
    out = save_tree(
        root,
        slug,
        new_doc,
        op="node_move",
        op_args={"node_id": node_id, "parent": parent_id, "index": index},
    )
    return out


@_serialized
def delete_node(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """删除节点：必须无子节点；先落快照再删文件与索引行（01 §0.5）。"""
    fs = _load_book_fs(root, slug)
    view = load_book(root, slug)
    if ops.find(view.doc, node_id) is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    new_doc = ops.delete(view.doc, node_id)  # 有子节点在此拒绝（先于任何落盘）
    path = fs.node_path(node_id)
    if path.is_file():
        fs.backup_to_pool(node_id, split_node_text(path.read_text(encoding="utf-8"))[1])
        fs.remove_file(f"{_NODE_DIR}/{node_id}.md")
    out = save_tree(root, slug, new_doc, op="node_delete", op_args={"node_id": node_id})
    return out
