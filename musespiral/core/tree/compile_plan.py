"""编译计划（01 §1.5）：按树序展开「进成书」的节点。

纯函数、不含任何格式输出逻辑——格式输出在 services/book_compile/。继承
语义（Manuskript/Scrivener「Include in Compile」）：节点自身 `include` /
`exclude` 优先，`inherit`（默认）随最近一个有明确开关的祖先；卷级
`exclude` 即整卷不进成书（其下章的 `include` 不能覆盖——验收 #3）。
`hidden` 编号的节点不进成书（与「不计不显」一致）。
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import CHAPTER, NodeMeta, TreeDoc
from .numbering import compute_numbers

__all__ = ["CompileUnit", "plan"]

_EXCLUDE = "exclude"
_HIDDEN = "hidden"
_NORMAL = "normal"


@dataclass(frozen=True)
class CompileUnit:
    """进成书的一个节点：level 1=卷、2=章。"""

    node_id: str
    level: int
    title: str
    number: str  # 显示编号（`第三章`）；无编号为空串
    ordinal: int  # 同一编号的阿拉伯数字（3）；无编号为 0
    numbering: str  # normal | unnumbered
    scene_break: str
    synopsis: str
    kind: str


def _unit(meta: NodeMeta, level: int, numbers: dict[str, str], ordinal: int) -> CompileUnit:
    return CompileUnit(
        node_id=meta.id,
        level=level,
        title=meta.title,
        number=numbers.get(meta.id, ""),
        ordinal=ordinal,
        numbering=meta.numbering,
        scene_break=meta.scene_break,
        synopsis=meta.synopsis,
        kind=meta.kind,
    )


def plan(tree: TreeDoc) -> tuple[CompileUnit, ...]:
    """树 → 进成书的节点序列（树序；`numbering=hidden` 的节点连同其子树略过）。

    序号口径与 `compute_numbers` 一致：卷、章各自从 1 起算、全书连续；
    `unnumbered` 占位不计数。
    """
    numbers = compute_numbers(tree)
    out: list[CompileUnit] = []
    volume_no = 0
    chapter_no = 0

    def _chapter(meta: NodeMeta, inherited: bool) -> None:
        nonlocal chapter_no
        if meta.numbering == _HIDDEN or not _included(meta, inherited):
            return
        if meta.numbering == _NORMAL:
            chapter_no += 1
        out.append(_unit(meta, 2, numbers, chapter_no if meta.numbering == _NORMAL else 0))

    for node in tree.nodes:
        if not _included(node, True) or node.numbering == _HIDDEN:
            continue
        if node.kind == CHAPTER:
            _chapter(node, True)
            continue
        if node.numbering == _NORMAL:
            volume_no += 1
        out.append(_unit(node, 1, numbers, volume_no if node.numbering == _NORMAL else 0))
        for child in node.children:
            # 父卷已判定进成书 → 子章的 inherit 随父（卷 exclude 时整卷已被上方跳过）
            _chapter(child, True)
    return tuple(out)


def _included(node: NodeMeta, inherited_default: bool) -> bool:
    if node.compile == _EXCLUDE:
        return False
    if node.compile == "include":
        return True
    return inherited_default
