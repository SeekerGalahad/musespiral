"""DOCX 写出器（01 §3.5；可选依赖 python-docx，`book` 组）。

关键坑与对策（设计 §3.5 ①–④）：

  ① 用 `style.name`（`Heading 1` / `Heading 2` / `Title` / `Normal`）取内置样式
     ——python-docx 默认模板已带全套，不另建 styles.xml；
  ② 中文只设 `run.font.name` 无效，须在 XML 层写 `w:rFonts w:eastAsia`；
  ③ 卷标题样式设 `page_break_before`（不堆 `add_page_break()`）；
  ④ 整段一个 Run，按章流式构建（正文不整本进内存再拼）。

未装 python-docx → `MissingDependencyError`（code=MISSING_DEP，可读安装指引），
由 job 转成 failed + 引导信息，不抛栈。
"""

from __future__ import annotations

import importlib.util

from .pipeline import Manuscript

__all__ = ["DOCX_DEP", "MissingDependencyError", "build_docx", "has_docx"]

DOCX_DEP = "python-docx"
_EAST_ASIAN_FONT = "PingFang SC"


class MissingDependencyError(RuntimeError):
    """可选依赖缺席（MISSING_DEP）：message 是可读安装指引，不是栈。"""

    def __init__(self, dep: str, purpose: str) -> None:
        super().__init__(
            f'MISSING_DEP: 未安装 {dep}（{purpose}）。安装：pip install "musespiral[book]"'
        )
        self.code = "MISSING_DEP"
        self.dep = dep


def _find(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ValueError, ModuleNotFoundError, ImportError):
        return False


def has_docx() -> bool:
    return _find("docx")


def build_docx(manuscript: Manuscript) -> bytes:
    """Manuscript → DOCX 字节（python-docx；缺席抛 MissingDependencyError）。"""
    if not has_docx():
        raise MissingDependencyError(DOCX_DEP, "DOCX 审稿版导出")
    import io

    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = _EAST_ASIAN_FONT
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), _EAST_ASIAN_FONT)
    volume_style = doc.styles["Heading 1"]
    volume_style.paragraph_format.page_break_before = True
    if manuscript.profile.front_matter and manuscript.title:
        doc.add_paragraph(manuscript.title, style="Title")
        if manuscript.author:
            doc.add_paragraph(manuscript.author, style="Normal")
        if manuscript.intro:
            doc.add_paragraph(manuscript.intro, style="Normal")
    for section in manuscript.sections:
        style = "Heading 1" if section.unit.level == 1 else "Heading 2"
        if section.heading:
            doc.add_paragraph(section.heading, style=style)
        if section.synopsis:
            doc.add_paragraph(f"【提要】{section.synopsis}", style="Normal")
        for para in section.body.split("\n"):
            if para.strip():
                doc.add_paragraph(para.strip(), style="Normal")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
