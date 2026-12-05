"""PDF 写出器（01 §3.5；可选依赖 typst，`book` 组）。

- 已装 `typst`：按 `templates/book.typ` 渲染 PDF（CJK 走系统字体回退，零系统库）。
- 未装：**不崩**——降级输出「可打印 HTML」并在 result 里提示用浏览器打印
  （`MISSING_DEP` + `fallback: "html"`）。这是设计 §3.5 的明确降级口径，
  与 DOCX「缺席即 MISSING_DEP 失败」不同：PDF 有可用的零依赖替代物。

正文进 Typst 前做转义（`#` `$` `_` `*` `@` `<` `>` 等语法字符），标题同。
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from html import escape
from pathlib import Path

from .pipeline import Manuscript

__all__ = ["PDF_DEP", "PdfResult", "build_pdf", "has_typst", "render_typst_source"]

PDF_DEP = "typst"
_TEMPLATE = Path(__file__).with_name("templates") / "book.typ"
# Typst 标记字符：正文中出现即破坏排版，逐个反斜杠转义
_TYPST_MARKUP = ("\\", "#", "$", "_", "*", "@", "<", ">", "[", "]", "~", "`")


def _find(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ValueError, ModuleNotFoundError, ImportError):
        return False


def has_typst() -> bool:
    return _find("typst")


@dataclass(frozen=True)
class PdfResult:
    """PDF 写出结果：`data` 是 PDF 字节或降级 HTML 字节（`fallback="html"`）。"""

    data: bytes
    fallback: str = ""  # "" | "html"
    ext: str = "pdf"


def _typst_escape(text: str) -> str:
    out = text
    for ch in _TYPST_MARKUP:
        out = out.replace(ch, "\\" + ch)
    return out


def render_typst_source(manuscript: Manuscript) -> str:
    """Manuscript → Typst 源（模板占位符替换 + 正文转义）。"""
    template = _TEMPLATE.read_text(encoding="utf-8")
    body: list[str] = []
    for section in manuscript.sections:
        level = 1 if section.unit.level == 1 else 2
        if section.heading:
            body.append(f"{'=' * level} {_typst_escape(section.heading)}\n")
        if section.synopsis:
            body.append(f"// {_typst_escape(section.synopsis)}\n")
        for para in section.body.split("\n"):
            if para.strip():
                body.append(_typst_escape(para.strip()) + "\n")
    text = template
    for key, value in (
        ("{{TITLE}}", manuscript.title),
        ("{{AUTHOR}}", manuscript.author),
        ("{{LANG}}", manuscript.lang or "zh"),
        ("{{INTRO}}", _typst_escape(manuscript.intro)),
        ("{{BODY}}", "\n".join(body)),
    ):
        text = text.replace(key, value)
    return text


def _printable_html(manuscript: Manuscript) -> bytes:
    """降级产物：可打印 HTML（浏览器「打印 → 存为 PDF」）。"""
    parts = [
        '<!doctype html><html lang="',
        escape(manuscript.lang or "zh"),
        '"><head><meta charset="utf-8"><title>',
        escape(manuscript.title),
        "</title><style>body{font-family:'PingFang SC','Noto Sans CJK SC',serif;"
        "line-height:1.8;max-width:46em;margin:2em auto}h1,h2{page-break-before:always}"
        "p{text-indent:2em;margin:0}</style></head><body>",
    ]
    for section in manuscript.sections:
        level = 1 if section.unit.level == 1 else 2
        if section.heading:
            parts.append(f"<h{level}>{escape(section.heading)}</h{level}>")
        for para in section.body.split("\n"):
            if para.strip():
                parts.append(f"<p>{escape(para.strip())}</p>")
    parts.append("</body></html>")
    return "".join(parts).encode("utf-8")


def build_pdf(manuscript: Manuscript) -> PdfResult:
    """Manuscript → PDF 字节；typst 缺席则降级为可打印 HTML（不抛栈）。"""
    if not has_typst():
        return PdfResult(data=_printable_html(manuscript), fallback="html", ext="html")
    import typst

    source = render_typst_source(manuscript).encode("utf-8")
    return PdfResult(data=typst.compile(source), ext="pdf")
