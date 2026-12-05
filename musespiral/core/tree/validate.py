"""树不变量校验（01 §1.2）+ 平铺身份头行 → 树的重建（01 §0.2/§2.4）。

`validate(tree)`：任何写操作在落盘前必须零 error。平铺重建路径
（`rows_to_tree`）服务于「tree.yaml 丢失/损坏时用节点身份头重建」：
环路（CYCLE）与悬空父（DANGLING_PARENT）在平铺形态才可能出现——还原嵌套
前先查，命中即报 Issue 并把坏节点摘出（绝不无限递归）。
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Iterable, Mapping, Sequence

from .model import (
    CHAPTER,
    COMPILE_MODES,
    NODE_ID_PREFIX,
    NODE_ID_WIDTH,
    NUMBERINGS,
    SCENE_BREAKS,
    SEVERITY_ERROR,
    SEVERITY_WARNING,
    STATUSES,
    VOLUME,
    Issue,
    NodeMeta,
    TreeDoc,
)

# 校验码（01 §1.2 不变量表）
DUP_ID = "DUP_ID"
DANGLING_PARENT = "DANGLING_PARENT"
CYCLE = "CYCLE"
KIND_NESTING = "KIND_NESTING"
BAD_STATUS = "BAD_STATUS"
BAD_NUMBERING = "BAD_NUMBERING"
BAD_COMPILE = "BAD_COMPILE"
BAD_SCENE_BREAK = "BAD_SCENE_BREAK"
EMPTY_TITLE = "EMPTY_TITLE"
UNKNOWN_ENTITY_REF = "UNKNOWN_ENTITY_REF"
LOCKED_WITH_CHILDREN = "LOCKED_WITH_CHILDREN"
BAD_ID = "BAD_ID"

_META_FIELDS = frozenset(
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


def _issue(code: str, node_id: str, message: str, *, warning: bool = False) -> Issue:
    return Issue(
        code=code,
        node_id=node_id,
        message=message,
        severity=SEVERITY_WARNING if warning else SEVERITY_ERROR,
    )


def _walk_issues(nodes: Sequence[NodeMeta]) -> list[Issue]:
    """前序遍历 + 逐节点不变量检查（迭代实现，路径感知）。

    深度语义界 = 3（根卷/根章 → 章 → 无）：深度越界即 KIND_NESTING 且不再
    下探；id 在当前路径上重复出现（别名构造的环状结构）即 CYCLE 且不再
    下探——两者共同保证遍历对任何有限图终止。
    """
    issues: list[Issue] = []
    seen_ids: set[str] = set()
    # 栈项 = (节点, 深度 1 基, 路径上的祖先 id 集)
    stack: list[tuple[NodeMeta, int, frozenset[str]]] = [
        (n, 1, frozenset()) for n in reversed(nodes)
    ]
    while stack:
        node, depth, path_ids = stack.pop()
        if node.id in path_ids:
            issues.append(_issue(CYCLE, node.id, f"父子链成环: {node.id}"))
            continue
        if depth > 3:
            issues.append(
                _issue(KIND_NESTING, node.id, f"嵌套深度越界（根卷/根章 → 章）: {node.id}")
            )
            continue
        if node.id in seen_ids:
            issues.append(_issue(DUP_ID, node.id, f"节点 id 重复: {node.id}"))
        else:
            seen_ids.add(node.id)
        if not node.id.startswith(NODE_ID_PREFIX) or len(node.id) != NODE_ID_WIDTH + 1:
            issues.append(
                _issue(
                    BAD_ID,
                    node.id,
                    f"节点 id 形态非法（{NODE_ID_PREFIX} + {NODE_ID_WIDTH} 位十进制）: {node.id}",
                )
            )
        if node.kind == CHAPTER and node.children:
            issues.append(_issue(KIND_NESTING, node.id, f"章不能含子节点: {node.id}"))
        elif node.kind == VOLUME:
            for child in node.children:
                if child.kind != CHAPTER:
                    issues.append(
                        _issue(
                            KIND_NESTING,
                            child.id,
                            f"卷只能含章（{node.id} 下出现 {child.kind}）: {child.id}",
                        )
                    )
        elif node.kind not in (VOLUME, CHAPTER):
            issues.append(_issue(KIND_NESTING, node.id, f"未知节点种类: {node.kind}"))
        if node.status not in STATUSES:
            issues.append(_issue(BAD_STATUS, node.id, f"非法状态: {node.status}"))
        if node.numbering not in NUMBERINGS:
            issues.append(_issue(BAD_NUMBERING, node.id, f"非法编号模式: {node.numbering}"))
        if node.compile not in COMPILE_MODES:
            issues.append(_issue(BAD_COMPILE, node.id, f"非法成书开关: {node.compile}"))
        if node.scene_break not in SCENE_BREAKS:
            issues.append(_issue(BAD_SCENE_BREAK, node.id, f"非法分场方式: {node.scene_break}"))
        if not node.title.strip():
            issues.append(_issue(EMPTY_TITLE, node.id, f"标题为空: {node.id}", warning=True))
        if node.status == "locked" and node.kind == CHAPTER and node.children:
            issues.append(
                _issue(
                    LOCKED_WITH_CHILDREN,
                    node.id,
                    f"已定稿章下仍有子结构: {node.id}",
                    warning=True,
                )
            )
        if node.children:
            stack.extend(
                (c, depth + 1, path_ids | {node.id}) for c in reversed(node.children)
            )
    return issues


def validate(tree: TreeDoc) -> tuple[Issue, ...]:
    """嵌套树的全量不变量校验（01 §1.2：写路径落盘前必须零 error）。"""
    return tuple(_walk_issues(tree.nodes))


def unknown_refs(
    refs: Iterable[tuple[str, str]],
    exists: Callable[[str], bool],
) -> tuple[Issue, ...]:
    """被引用实体 id 的存在性检查（01 §1.2 UNKNOWN_ENTITY_REF）。

    refs 为 (节点 id, 被引用实体 id) 对；`exists` 由服务层注入——core 不认识
    任何实体存储（总控 D1 注入表）。命中失败的引用产出 warning（同一实体 id
    只报首次出现，避免同坏引用刷屏）。
    """
    issues: list[Issue] = []
    seen: set[str] = set()
    for node_id, ref in refs:
        if ref in seen:
            continue
        seen.add(ref)
        if not exists(ref):
            issues.append(
                _issue(
                    UNKNOWN_ENTITY_REF,
                    node_id,
                    f"引用了不存在的实体: {ref}",
                    warning=True,
                )
            )
    return tuple(issues)


def _row_meta(row: Mapping[str, object]) -> tuple[NodeMeta, str | None]:
    """平铺行（身份头 + 可选元数据）→ NodeMeta；返回 (meta, parent_id)。"""
    node_id = str(row.get("id") or "").strip()
    title = str(row.get("title") or "")
    parent = row.get("parent")
    parent_id = str(parent).strip() if isinstance(parent, str) and parent.strip() else None
    known: dict[str, object] = {}
    extra: dict[str, str] = {}
    for key, value in row.items():
        if key in ("id", "title", "parent"):
            continue
        if key in _META_FIELDS:
            known[key] = value
        else:
            extra[str(key)] = str(value)
    raw_labels = known.get("labels")
    labels: tuple[str, ...] = (
        tuple(str(x) for x in raw_labels) if isinstance(raw_labels, (list, tuple)) else ()
    )
    try:
        target_chars = int(known.get("target_chars") or 0)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        target_chars = 0
    meta = NodeMeta(
        id=node_id,
        title=title,
        kind=str(known.get("kind") or CHAPTER),
        status=str(known.get("status") or "outline"),
        numbering=str(known.get("numbering") or "normal"),
        compile=str(known.get("compile") or "inherit"),
        labels=labels,
        synopsis=str(known.get("synopsis") or ""),
        target_chars=target_chars,
        scene_break=str(known.get("scene_break") or "auto"),
        notes=str(known.get("notes") or ""),
        extra=extra,
    )
    return meta, parent_id


def _flat_issues(
    metas: Mapping[str, NodeMeta],
    parents: Mapping[str, str | None],
) -> list[Issue]:
    """平铺形态的结构校验：DUP_ID 已由调用方处理；这里查悬空父与环。"""
    issues: list[Issue] = []
    for node_id, parent_id in parents.items():
        if parent_id is not None and parent_id not in metas:
            issues.append(
                _issue(DANGLING_PARENT, node_id, f"父节点不存在: {node_id} → {parent_id}")
            )
    for node_id in parents:
        path: list[str] = []
        seen_in_path: set[str] = set()
        cur: str | None = node_id
        while cur is not None and cur in parents:
            if cur in seen_in_path:
                issues.append(_issue(CYCLE, cur, f"父子链成环: {' → '.join([*path, cur])}"))
                break
            seen_in_path.add(cur)
            path.append(cur)
            cur = parents[cur]
    return issues


def validate_rows(rows: Iterable[Mapping[str, object]]) -> tuple[Issue, ...]:
    """平铺身份头行的结构校验（DUP_ID / DANGLING_PARENT / CYCLE）。"""
    metas: dict[str, NodeMeta] = {}
    parents: dict[str, str | None] = {}
    issues: list[Issue] = []
    for row in rows:
        meta, parent_id = _row_meta(row)
        if not meta.id:
            issues.append(_issue(BAD_ID, "", "身份头缺少 id"))
            continue
        if meta.id in metas:
            issues.append(_issue(DUP_ID, meta.id, f"节点 id 重复: {meta.id}"))
            continue
        metas[meta.id] = meta
        parents[meta.id] = parent_id
    issues.extend(_flat_issues(metas, parents))
    return tuple(issues)


def rows_to_tree(
    rows: Iterable[Mapping[str, object]],
) -> tuple[TreeDoc | None, tuple[Issue, ...]]:
    """平铺身份头行 → 嵌套树（按 id 序还原嵌套；坏节点摘出不入树）。

    返回 (tree | None, issues)：结构坏点（悬空/环）被摘除后仍给出可用部分
    供自愈读面展示；枚举合法性与其余不变量复用同一套 `validate`（单实现）。
    全部行都坏（无可挂接节点）时树为空、issues 非空。
    """
    metas: dict[str, NodeMeta] = {}
    parents: dict[str, str | None] = {}
    issues: list[Issue] = []
    for row in rows:
        meta, parent_id = _row_meta(row)
        if not meta.id:
            issues.append(_issue(BAD_ID, "", "身份头缺少 id"))
            continue
        if meta.id in metas:
            issues.append(_issue(DUP_ID, meta.id, f"节点 id 重复: {meta.id}"))
            continue
        metas[meta.id] = meta
        parents[meta.id] = parent_id

    def _healthy(node_id: str) -> bool:
        """沿 parent 链可到达根（None）且途中无环。"""
        seen: set[str] = set()
        cur: str | None = node_id
        while cur is not None:
            if cur not in parents or cur in seen:
                return False
            seen.add(cur)
            cur = parents[cur]
        return True

    ok: set[str] = set(metas)
    for node_id in sorted(metas):
        if _healthy(node_id):
            continue
        ok.discard(node_id)
        parent_id = parents.get(node_id)
        if parent_id is not None and parent_id not in metas:
            issues.append(
                _issue(DANGLING_PARENT, node_id, f"父节点不存在（已摘除）: {node_id} → {parent_id}")
            )
        else:
            issues.append(_issue(CYCLE, node_id, f"父子链成环（节点已摘除）: {node_id}"))

    children_map: dict[str | None, list[NodeMeta]] = {}
    for node_id in sorted(ok):
        children_map.setdefault(parents.get(node_id), []).append(metas[node_id])

    def _attach(node: NodeMeta) -> NodeMeta:
        kids = children_map.get(node.id)
        if not kids:
            return node
        return replace(node, children=tuple(_attach(c) for c in kids))

    tree = TreeDoc(schema_version=1, nodes=tuple(_attach(n) for n in children_map.get(None, ())))
    issues.extend(validate(tree))
    return tree, tuple(issues)
