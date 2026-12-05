"""场景围栏属性的 typed 访问（01 §1.4：纯函数）。

`core/tree/scene_parse.py` 只把属性原样收进 `attrs`；本模块负责语义解释：
`pov` / `present` 解析为实体 id，围栏缺省回落到章默认（`NodeMeta.extra`
的 `pov_default`，typed 读取在本模块——core/tree 不出现小说词汇）。
"""
from __future__ import annotations

from typing import Mapping

from ..tree.model import NodeMeta, SceneSpan, Span
from ..tree.scene_parse import anchor_spans

__all__ = [
    "beat_spans",
    "chapter_pov_default",
    "scene_place",
    "scene_present",
    "scene_pov",
    "scene_time",
]

# extra 里的章默认视角键（01 §0.3：YAML 照常写 pov_default，core 走 extra 承载）
POV_DEFAULT_KEY = "pov_default"


def chapter_pov_default(meta: NodeMeta) -> str | None:
    """章默认视角：`extra["pov_default"]`；缺失/空 → None。"""
    value = meta.extra.get(POV_DEFAULT_KEY)
    return value or None


def scene_pov(span: SceneSpan, chapter_default: str | None = None) -> str | None:
    """场景视角：围栏 `attrs["pov"]` 优先，缺省回落章默认，都没有则 None。"""
    value = span.attrs.get("pov", "").strip()
    if value:
        return value
    return chapter_default


def scene_present(span: SceneSpan) -> tuple[str, ...]:
    """在场实体 id 列表（空格分隔；缺省空）。"""
    return tuple(span.attrs.get("present", "").split())


def scene_place(span: SceneSpan) -> str | None:
    """场景地点 id（缺省 None）。"""
    value = span.attrs.get("place", "").strip()
    return value or None


def scene_time(span: SceneSpan) -> str | None:
    """故事内时间标记（缺省 None）。"""
    value = span.attrs.get("time", "").strip()
    return value or None


def beat_spans(text: str, scene_map: Mapping[str, SceneSpan]) -> dict[str, Span]:
    """节拍锚的绑定区间（= anchor_spans(…, kind="beat") 的薄别名）。"""
    return anchor_spans(text, scene_map, "beat")
