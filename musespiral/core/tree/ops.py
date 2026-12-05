"""结构操作（01 §1.3：全部返回新 TreeDoc，不原地修改）。

操作记录（{op, ts, args, before_sha, after_sha}）由服务层产出并追加进
`state/ops.jsonl`——core 不持时钟与哈希面。移动只改树里的位置：正文文件名
（= 不可变 id）不动，从结构上排除「拖拽重排致内容错乱」类事故
（Manuskript #719 判例）。
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Sequence

from .model import CHAPTER, NodeMeta, TreeDoc

__all__ = [
    "ancestors",
    "delete",
    "find",
    "flatten",
    "insert",
    "move",
    "next_node_id",
    "reorder",
    "replace_meta",
]


class TreeOpError(ValueError):
    """结构操作的可读失败（缺节点/缺父/越界/非叶删/成环移动）。"""


def find(tree: TreeDoc, node_id: str) -> NodeMeta | None:
    """按 id 查节点（含嵌套层）。"""
    for node in flatten(tree):
        if node.id == node_id:
            return node
    return None


def flatten(tree: TreeDoc) -> tuple[NodeMeta, ...]:
    """前序平铺（文档顺序即真值顺序）。"""
    out: list[NodeMeta] = []

    def _walk(nodes: Sequence[NodeMeta]) -> None:
        for node in nodes:
            out.append(node)
            _walk(node.children)

    _walk(tree.nodes)
    return tuple(out)


def ancestors(tree: TreeDoc, node_id: str) -> tuple[NodeMeta, ...]:
    """祖先链（根方向在前、直接父在后；不含自身；找不到节点返回空）。"""
    path: list[NodeMeta] = []
    found = False

    def _walk(nodes: Sequence[NodeMeta]) -> None:
        nonlocal found
        for node in nodes:
            if found:
                return
            if node.id == node_id:
                found = True
                return
            path.append(node)
            _walk(node.children)
            if not found:
                path.pop()

    _walk(tree.nodes)
    return tuple(path)


def _replace_at(
    nodes: Sequence[NodeMeta],
    node_id: str,
    fn: Callable[[NodeMeta], NodeMeta | None],
) -> tuple[tuple[NodeMeta, ...], bool]:
    """按 id 替换/移除单个节点（子树整体交给 fn 改写）。

    返回 (新节点序列, 是否命中)——命中态显式随返回值传播（子树内命中时
    外层也要知道，否则移动/删除会误判「节点不存在」）。`fn` 收命中节点，
    返回替换后的子树根；返回 None 表示删除该节点。
    """
    out: list[NodeMeta] = []
    hit = False
    for node in nodes:
        if node.id == node_id:
            hit = True
            replaced = fn(node)
            if replaced is not None:
                out.append(replaced)
            continue
        replaced_children, child_hit = _replace_at(node.children, node_id, fn)
        if child_hit:
            hit = True
            out.append(replace(node, children=replaced_children))
        else:
            out.append(node)
    return tuple(out), hit


def insert(tree: TreeDoc, parent_id: str | None, index: int, meta: NodeMeta) -> TreeDoc:
    """插入节点：parent_id=None 挂根层；index 为子序列中的插入位，越界即抛。"""
    if parent_id is None:
        roots = list(tree.nodes)
        _check_index(index, len(roots), "根层")
        roots.insert(index, meta)
        return replace(tree, nodes=tuple(roots))
    parent = find(tree, parent_id)
    if parent is None:
        raise TreeOpError(f"父节点不存在: {parent_id}")
    if parent.kind == CHAPTER:
        raise TreeOpError(f"章不能挂子节点（KIND_NESTING）: {parent_id}")
    _check_index(index, len(parent.children), parent_id)

    def _ins(node: NodeMeta) -> NodeMeta:
        kids = list(node.children)
        kids.insert(index, meta)
        return replace(node, children=tuple(kids))

    replaced, hit = _replace_at(tree.nodes, parent_id, _ins)
    assert hit
    return replace(tree, nodes=replaced)


def move(tree: TreeDoc, node_id: str, new_parent_id: str | None, index: int) -> TreeDoc:
    """移动/重排/换父：先摘下再挂载（同一次返回值内完成）。"""
    node = find(tree, node_id)
    if node is None:
        raise TreeOpError(f"节点不存在: {node_id}")
    if new_parent_id == node_id:
        raise TreeOpError(f"不能把节点挂到自身之下: {node_id}")
    if new_parent_id is not None:
        chain = {a.id for a in ancestors(tree, new_parent_id)}
        if node_id in chain:
            raise TreeOpError(
                f"不能把节点移动到自己的后代之下（会成环）: {node_id} → {new_parent_id}"
            )
        parent = find(tree, new_parent_id)
        if parent is None:
            raise TreeOpError(f"父节点不存在: {new_parent_id}")
        if parent.kind == CHAPTER:
            raise TreeOpError(f"章不能挂子节点（KIND_NESTING）: {new_parent_id}")
    removed, hit = _replace_at(tree.nodes, node_id, lambda _n: None)
    assert hit  # find 已命中
    stripped = replace(tree, nodes=removed)
    return insert(stripped, new_parent_id, index, node)


def replace_meta(tree: TreeDoc, node_id: str, **patch: object) -> TreeDoc:
    """改节点元数据（id 不可变；字段名非法即 TreeOpError）。"""
    node = find(tree, node_id)
    if node is None:
        raise TreeOpError(f"节点不存在: {node_id}")
    if not patch:
        raise TreeOpError("缺少要修改的字段")
    if "id" in patch and patch["id"] != node.id:
        raise TreeOpError(f"节点 id 不可变: {node.id} → {patch['id']}")
    try:
        new_node = replace(node, **patch)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TreeOpError(f"非法元数据字段: {exc}") from None
    replaced, hit = _replace_at(tree.nodes, node_id, lambda _n: new_node)
    assert hit
    return replace(tree, nodes=replaced)


def delete(tree: TreeDoc, node_id: str) -> TreeDoc:
    """删除节点：有子节点拒绝（先删子，或由调用方先落快照）。"""
    node = find(tree, node_id)
    if node is None:
        raise TreeOpError(f"节点不存在: {node_id}")
    if node.children:
        raise TreeOpError(f"节点含 {len(node.children)} 个子节点，先删除子节点: {node_id}")
    replaced, hit = _replace_at(tree.nodes, node_id, lambda _n: None)
    assert hit  # find 已命中
    return replace(tree, nodes=replaced)


def reorder(tree: TreeDoc, parent_id: str | None, ordered_ids: Sequence[str]) -> TreeDoc:
    """按给定 id 序重排某层的子节点（id 集必须与该层现有子节点恰一致）。"""
    if parent_id is None:
        current = list(tree.nodes)
        _check_cover(ordered_ids, current, "根层")
        by_id = {n.id: n for n in current}
        return replace(tree, nodes=tuple(by_id[i] for i in ordered_ids))
    parent = find(tree, parent_id)
    if parent is None:
        raise TreeOpError(f"父节点不存在: {parent_id}")
    _check_cover(ordered_ids, list(parent.children), parent_id)
    by_id = {n.id: n for n in parent.children}

    def _re(node: NodeMeta) -> NodeMeta:
        return replace(node, children=tuple(by_id[i] for i in ordered_ids))

    replaced, hit = _replace_at(tree.nodes, parent_id, _re)
    assert hit
    return replace(tree, nodes=replaced)


def next_node_id(tree: TreeDoc, *, next_seq: int | None = None) -> tuple[str, int]:
    """分配下一个节点 id：n + 6 位十进制，单调永不复用。

    next_seq 缺省时从现有最大 id 推进（自愈路径用）；返回 (新 id, 新游标)。
    """
    if next_seq is None:
        top = 0
        for node in flatten(tree):
            if node.id.startswith("n") and node.id[1:].isdigit():
                top = max(top, int(node.id[1:]))
        next_seq = top + 1
    if next_seq < 1 or next_seq > 10**6 - 1:
        raise TreeOpError(f"next_seq 越界（1..{10**6 - 1}）: {next_seq}")
    return f"n{next_seq:06d}", next_seq + 1


def _check_index(index: int, size: int, label: str) -> None:
    if index < 0 or index > size:
        raise TreeOpError(f"插入位越界（{label} 共 {size} 个子节点）: {index}")


def _check_cover(ordered_ids: Sequence[str], current: list[NodeMeta], label: str) -> None:
    if sorted(ordered_ids) != sorted(n.id for n in current) or len(ordered_ids) != len(
        set(ordered_ids)
    ):
        raise TreeOpError(
            f"重排 id 序必须恰为 {label} 现有子节点全集（无重复）: {list(ordered_ids)}"
        )
