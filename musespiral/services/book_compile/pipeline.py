"""编译管线（01 §3.2：Scene → Join → Manuscript 三段式，纯计算）。

阶段与内置步骤（全部纯函数、text → text）：

  unit（每节点）   strip_comments（默认）· strip_scene_meta · strip_beats ·
                   keep_synopsis（审稿版）· title_template · renumber ·
                   normalize_paragraphs{indent, spacing}
  join             concat{volume_break, scene_break}（按节点 scene_break）
  manuscript       front_matter · toc · back_matter

`run` 是纯计算，产出 Manuscript（各格式写出器的唯一输入）；写盘由 job body
完成。步骤注册表 `STEPS` 是 name → 步骤描述；非法步骤名在 profile 解析期即拒。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ...core.tree.compile_plan import CompileUnit
from ...core.tree.scene_parse import strip_for_compile

__all__ = [
    "Manuscript",
    "Section",
    "Step",
    "STEPS",
    "concat",
    "normalize_paragraphs",
    "run",
    "title_template",
]


@dataclass(frozen=True)
class Step:
    name: str
    stage: str  # unit | join | manuscript


@dataclass(frozen=True)
class Section:
    """进成书的一个节点在稿件里的落点。"""

    unit: CompileUnit
    heading: str  # 套过模板的标题行（卷用 volume_title、章用 chapter_title）
    body: str  # 去注释、按 profile 规整后的正文
    synopsis: str  # 审稿版保留的提要（其余 profile 为空串）
    separator: str  # 本节点**之后**的分场分隔（join 阶段确定）


@dataclass(frozen=True)
class Manuscript:
    """管线产物：结构化稿件（写出器的唯一输入）。"""

    title: str
    author: str
    lang: str
    intro: str
    sections: tuple[Section, ...]
    toc: bool
    profile: Any
    profile_name: str = ""


# 步骤注册表：name → Step（白名单；profile.steps 只能从这里取）
STEPS: dict[str, Step] = {
    "strip_comments": Step("strip_comments", "unit"),
    "strip_scene_meta": Step("strip_scene_meta", "unit"),
    "strip_beats": Step("strip_beats", "unit"),
    "keep_synopsis": Step("keep_synopsis", "unit"),
    "title_template": Step("title_template", "unit"),
    "renumber": Step("renumber", "unit"),
    "normalize_paragraphs": Step("normalize_paragraphs", "unit"),
}

# 分场分隔（01 §3.2 join concat）
_BREAK_SOFT = "\n\n"
_BREAK_HARD = "* * *"
_FULLWIDTH_INDENT = "\u3000\u3000"


def title_template(unit: CompileUnit, template: str, numerals: str = "cjk") -> str:
    """套标题模板：$1=编号标签、$2=标题、$3=节点级数标记（卷 `#`、章 `##`）。

    `numerals="arabic"`：带编号节点把中文数字换成阿拉伯数字（`第三章` → `第3章`），
    无编号节点仍为空串——验收 #11「按配置取中文或阿拉伯数字」。
    """
    marks = "#" * unit.level
    number = unit.number
    if numerals == "arabic" and unit.ordinal:
        kind = "卷" if unit.level == 1 else "章"
        number = f"第{unit.ordinal}{kind}"
    out = template.replace("$3", marks).replace("$1", number).replace("$2", unit.title)
    return " ".join(out.split())


def normalize_paragraphs(text: str, *, indent: str = "none", spacing: str = "single") -> str:
    """按 profile 规整段落：缩进 none | fullwidth；段距 single（单换行）| blank（空行）。

    段落口径 = 非空行（围栏/锚剥离后每个非空行即一段；行内换行不存在），
    与 qidian_txt「段间单换行」、reader_txt「段间空一行 + 全角缩进」一致。
    """
    paragraphs = [" ".join(p.split()) for p in text.replace("\r\n", "\n").split("\n")]
    paragraphs = [p for p in paragraphs if p]
    if indent == "fullwidth":
        paragraphs = [_FULLWIDTH_INDENT + p for p in paragraphs]
    return ("\n\n" if spacing == "blank" else "\n").join(paragraphs)


def _scene_break_after(unit: CompileUnit, is_last: bool) -> str:
    """节点 scene_break → 本节点之后的分场分隔（auto：非末节点才分隔）。"""
    mode = unit.scene_break
    if mode == "append_to_prev":
        return ""
    if mode == "hard":
        return _BREAK_HARD
    if mode == "soft":
        return _BREAK_SOFT
    return "" if is_last else _BREAK_SOFT


def concat(
    sections: tuple[Section, ...],
    *,
    volume_break: str = "\n\n",
) -> str:
    """join 阶段：把各节点稿件按树序拼成连续文本（卷级分隔 + 节点分场分隔）。

    `Section.separator` 的语义是「本节点**之后**」的分隔——所以节点之间插的是
    **前一个**节点的 separator；卷标前一律改用 `volume_break`（卷标独立成行）。
    """
    out: str = ""
    for prev, section in zip((None,) + sections[:-1], sections):
        block = "\n".join(p for p in (section.heading, section.body) if p)
        if prev is None:
            out = block
            continue
        if section.unit.level == 1:
            out += volume_break
        elif prev.separator == _BREAK_HARD:
            out += "\n\n" + _BREAK_HARD + "\n\n"
        elif prev.separator:
            out += "\n" + prev.separator + "\n"
        # prev.separator 为空（append_to_prev）：接排，不插分隔
        out += block
    return out.rstrip() + "\n"


def join(sections: tuple[Section, ...], profile: Any) -> str:
    """join 阶段入口（按 profile 取卷级分隔）。"""
    return concat(sections, volume_break=profile.volume_break)


def run(
    plan_units: tuple[CompileUnit, ...],
    texts: Mapping[str, str],
    profile: Any,
    *,
    title: str = "",
    author: str = "",
    lang: str = "zh",
    intro: str = "",
    profile_name: str = "",
) -> Manuscript:
    """管线主入口：编译单元 + 各节点正文 → Manuscript（纯计算）。"""
    steps = set(profile.steps)
    keep = "keep_synopsis" in steps
    normalize = "normalize_paragraphs" in steps
    sections: list[Section] = []
    total = len(plan_units)
    for idx, unit in enumerate(plan_units):
        body = strip_for_compile(texts.get(unit.node_id, ""), keep_synopsis=keep)
        if normalize:
            body = normalize_paragraphs(body, indent=profile.indent, spacing=profile.spacing)
        if "title_template" in steps:
            template = profile.volume_title if unit.level == 1 else profile.chapter_title
            heading = title_template(unit, template, getattr(profile, "numerals", "cjk"))
        else:
            heading = unit.title
        sections.append(
            Section(
                unit=unit,
                heading=heading,
                body=body.strip("\n"),
                synopsis=unit.synopsis if keep else "",
                separator=_scene_break_after(unit, idx + 1 == total),
            )
        )
    return Manuscript(
        title=title,
        author=author,
        lang=lang,
        intro=intro,
        sections=tuple(sections),
        toc=profile.toc,
        profile=profile,
        profile_name=profile_name,
    )
