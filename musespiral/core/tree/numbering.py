"""编号计算（01 §1.3：compute_numbers）。

卷、章各自从 1 起算、全书连续（章号不因换卷重置——「第三卷 第七章」的
网文惯例）；`unnumbered`（序章/尾声）占用位置但不计数；`hidden` 同样不
计数。输出中文数字标签（`第三卷` / `第七章`），无编号节点映射为空串。
树形深度界 = 2（根卷/根章 → 章；validate 的 KIND_NESTING 保证）。
"""
from __future__ import annotations

from .model import NodeMeta, TreeDoc

__all__ = ["compute_numbers", "cjk_numeral"]

_DIGITS = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")


def cjk_numeral(value: int) -> str:
    """正整数 → 中文数字（1..9999；域外原样返回阿拉伯数字）。"""
    if not 0 <= value <= 9_999:
        return str(value)
    if value == 0:
        return "零"
    out: list[str] = []
    thousands, rest = divmod(value, 1000)
    hundreds, r2 = divmod(rest, 100)
    tens, ones = divmod(r2, 10)
    if thousands:
        out.append(_DIGITS[thousands] + "千")
    if hundreds:
        out.append(_DIGITS[hundreds] + "百")
    elif out and (tens or ones):
        out.append("零")
    if tens:
        if tens == 1:
            out.append("一十" if (hundreds or thousands) else "十")
        else:
            out.append(_DIGITS[tens] + "十")
    elif ones and (hundreds or thousands):
        out.append("零")
    if ones:
        out.append(_DIGITS[ones])
    text = "".join(out)
    return text[1:] if text.startswith("一十") else text


def _mark_unnumbered(node: NodeMeta, numbers: dict[str, str]) -> None:
    numbers[node.id] = ""
    for child in node.children:
        numbers[child.id] = ""


def compute_numbers(tree: TreeDoc) -> dict[str, str]:
    """节点 id → 显示编号（卷 `第三卷`、章 `第七章`；无编号为空串）。"""
    numbers: dict[str, str] = {}
    volume_no = 0
    chapter_no = 0
    for node in tree.nodes:
        if node.numbering != "normal":
            _mark_unnumbered(node, numbers)
            continue
        if node.kind == "volume":
            volume_no += 1
            numbers[node.id] = "第" + cjk_numeral(volume_no) + "卷"
            for child in node.children:
                if child.numbering != "normal":
                    numbers[child.id] = ""
                    continue
                chapter_no += 1
                numbers[child.id] = "第" + cjk_numeral(chapter_no) + "章"
        else:
            chapter_no += 1
            numbers[node.id] = "第" + cjk_numeral(chapter_no) + "章"
    return numbers
