"""TXT 写出器（01 §3.5）：按 profile 序列化为纯文本。

编码：UTF-8 无 BOM（默认）| `gbk`（老脚本投稿，`encoding: gbk`）。卷标格式
取自 `volume_title` 模板；卷标与章标各自独立成行。正文只含管线产物——
Markdown 标记与注释已在 unit 阶段剥离。
"""

from __future__ import annotations

from .pipeline import Manuscript, concat

__all__ = ["to_txt"]

_FALLBACK_ENCODING = "gbk"


def render_txt(manuscript: Manuscript) -> str:
    """Manuscript → 纯文本（书名页可选；卷标 / 章标独立成行）。"""
    head: list[str] = []
    if manuscript.profile.front_matter and manuscript.title:
        head.append(manuscript.title)
        if manuscript.author:
            head.append(manuscript.author)
        if manuscript.intro:
            head.append(manuscript.intro)
    body = concat(manuscript.sections, volume_break=manuscript.profile.volume_break)
    return "\n\n".join(p for p in ("\n".join(head), body) if p) + "\n"


def to_txt(manuscript: Manuscript) -> bytes:
    """Manuscript → TXT 字节（编码按 profile；UTF-8 无 BOM）。"""
    text = render_txt(manuscript)
    encoding = manuscript.profile.encoding
    if encoding == "gbk":
        return text.encode(_FALLBACK_ENCODING, errors="replace")
    return text.encode("utf-8")
