"""第一方小说能力包 · domain 半边（总控 D1：core/fiction）。

C0 只落场景围栏的 typed 访问（01 §1.4）；节拍契约、伏笔注册表、视角
防火墙等在 C3/C4 各篇落位。允许出现小说词汇——词表门只锁 `core/tree` 与
`core/entities`。
"""
from .scenes import (
    beat_spans,
    chapter_pov_default,
    scene_place,
    scene_present,
    scene_pov,
    scene_time,
)

__all__ = [
    "beat_spans",
    "chapter_pov_default",
    "scene_place",
    "scene_present",
    "scene_pov",
    "scene_time",
]
