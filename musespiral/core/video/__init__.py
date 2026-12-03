"""B6-2 Track B V1 确定性文章→知识讲解视频域层（L1 Domain，零 I/O 库）。

模块职责：
  - storyboard.py：文章 → 确定性分镜幻灯片 + 朗读文本 + 静默估时 + unmapped 清单 + SRT/脚本导出
  - frame_burn.py：底图 Pillow 兜底渲染 + 字幕 Cue/进度条内存烙帧（优雅绕开 ffmpeg 缺 libass/drawtext）
"""
from __future__ import annotations

from .frame_burn import burn_subtitle_frame, render_slide_base_pillow
from .storyboard import (
    DEFAULT_INTER_SLIDE_GAP_S,
    VIDEO_RATIOS,
    Storyboard,
    StoryboardSlide,
    SubtitleCue,
    build_storyboard,
    format_timestamp_anchor,
    parse_srt,
    render_srt,
    render_storyboard_markdown,
)

__all__ = [
    "DEFAULT_INTER_SLIDE_GAP_S",
    "VIDEO_RATIOS",
    "Storyboard",
    "StoryboardSlide",
    "SubtitleCue",
    "build_storyboard",
    "burn_subtitle_frame",
    "format_timestamp_anchor",
    "parse_srt",
    "render_slide_base_pillow",
    "render_srt",
    "render_storyboard_markdown",
]
