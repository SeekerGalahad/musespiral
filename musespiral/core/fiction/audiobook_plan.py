"""有声书计划：行级缓存键、停顿、FFMETADATA 渲染（Tier C C5，TierC-03 §四）。

**三个可复用纯函数面**（00 §2.2 统一多模态 IP 扇出的公共面）：台词切分在
`core.tts.script.split_for_tts`；本模块给「行级合成缓存键」「章节元数据渲染」
「停顿计划」。全部确定性、零 I/O。

**裁决 ③-4**：有声书以**行**为合成与缓存粒度（一行一缓存解决换音色、断点
续跑、改稿增量）；M4B 走纯 ffmpeg（`infra/video_encode.mux_m4b`），**不引
`mutagen`**（GPL-2.0-or-later）。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

__all__ = [
    "CastError",
    "CastEntry",
    "DEFAULT_GAPS",
    "M4B_DISCLOSURE",
    "cast_entry_from_data",
    "line_cache_key",
    "normalize_line_text",
    "plan_pauses",
    "render_ffmetadata",
]

# 停顿时长（秒）默认值（TierC-03 §4.3：行间 0.3–0.6、段间 1.0–1.6、章间 2）
DEFAULT_GAPS: Mapping[str, float] = {
    "line_gap_s": 0.4,
    "para_gap_s": 1.2,
    "chapter_gap_s": 2.0,
}

# 有声书面板固定披露行（TierC-03 §4.3：非官方接口，稳定性与商用授权不保证）
M4B_DISCLOSURE = "语音来自 edge-tts（非官方接口）；稳定性与商用授权不由本项目保证。"

_WS_RE = re.compile(r"\s+")


class CastError(ValueError):
    """音色表形状非法（可读中文）。"""


@dataclass(frozen=True)
class CastEntry:
    """一个说话人的音色配置（narrator 或实体 id）。"""

    voice: str
    rate: str = "+0%"
    pitch: str = "+0Hz"


def normalize_line_text(text: str) -> str:
    """归一化文本：折叠连续空白为单空格 + 去首尾空白（缓存键的文本成分）。"""
    return _WS_RE.sub(" ", (text or "").strip())


def line_cache_key(voice: str, rate: str, pitch: str, volume: str, text: str) -> str:
    """行级缓存键 = sha1(voice, rate, pitch, volume, 归一化文本)（TierC-03 §4.3）。

    改一个字 → 归一化文本变 → 键变 → 只重合成该行；换音色/语速/音高/音量
    同理。返回 `sha1:` 前缀的短哈希（文件名安全，无路径分隔符）。
    """
    payload = "\x1f".join(
        [str(voice or ""), str(rate or ""), str(pitch or ""), str(volume or ""), normalize_line_text(text)]
    )
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
    return f"sha1:{digest[:40]}"


def cast_entry_from_data(data: Mapping[str, Any]) -> CastEntry:
    """音色表条目 dict → CastEntry（缺字段取缺省；非映射抛 CastError）。"""
    if not isinstance(data, Mapping):
        raise CastError("音色表条目必须是映射")
    return CastEntry(
        voice=str(data.get("voice") or ""),
        rate=str(data.get("rate") or "+0%"),
        pitch=str(data.get("pitch") or "+0Hz"),
    )


@dataclass(frozen=True)
class PausePlan:
    """停顿计划：每行之后的静音秒数（末行为章间/零，由调用方定）。"""

    after_line_s: tuple[float, ...] = ()
    total_gap_s: float = 0.0


def plan_pauses(
    line_paras: Sequence[int],
    *,
    defaults: Mapping[str, float] | None = None,
    is_last_of_chapter: Sequence[bool] | None = None,
) -> PausePlan:
    """按行段落归属排停顿：段内 → line_gap、跨段 → para_gap、跨章 → chapter_gap。

    `line_paras` 是每行的段/章标识（同段同值即可，如脚本行的 `para`）；
    `is_last_of_chapter` 标记某行是否为本章最后一行（章间停顿）。最后一个元素
    之后的停顿由调用方决定（通常 0 或章节表用），此处按规则算出。
    """
    gaps = dict(DEFAULT_GAPS)
    if defaults:
        gaps.update({k: float(v) for k, v in defaults.items() if isinstance(v, (int, float))})
    out: list[float] = []
    for i, para in enumerate(line_paras):
        if is_last_of_chapter is not None and i < len(is_last_of_chapter) and is_last_of_chapter[i]:
            out.append(gaps["chapter_gap_s"])
            continue
        if i > 0 and line_paras[i - 1] != para:
            out.append(gaps["para_gap_s"])
        else:
            out.append(gaps["line_gap_s"])
    return PausePlan(after_line_s=tuple(out), total_gap_s=round(sum(out), 3))


_FFMETA_ESCAPE = ("\\", "=", ";", "#")


def _escape_ffmeta(value: str) -> str:
    """FFMETADATA 值转义：`\\ = ; #` 与换行一律反斜杠转义（TierC-03 §4.3）。"""
    text = str(value or "")
    for ch in _FFMETA_ESCAPE:
        text = text.replace(ch, "\\" + ch)
    return text.replace("\n", "\\n").replace("\r", "\\r")


@dataclass(frozen=True)
class ChapterMark:
    """一个章节标记：标题 + 起止毫秒（TierC-03 §4.3）。"""

    title: str
    start_ms: int
    end_ms: int


def render_ffmetadata(
    chapters: Sequence[ChapterMark],
    *,
    title: str = "",
    author: str = "",
) -> str:
    """章节表 → FFMETADATA 文本（头 `;FFMETADATA1`；每章显式 `TIMEBASE=1/1000`）。

    `= ; # \\` 与换行在所有值里转义；START/END 为毫秒。
    """
    lines: list[str] = [";FFMETADATA1"]
    if title:
        lines.append(f"title={_escape_ffmeta(title)}")
    if author:
        lines.append(f"artist={_escape_ffmeta(author)}")
    for ch in chapters:
        lines.append("[CHAPTER]")
        lines.append("TIMEBASE=1/1000")
        lines.append(f"START={int(ch.start_ms)}")
        lines.append(f"END={int(ch.end_ms)}")
        lines.append(f"title={_escape_ffmeta(ch.title)}")
    return "\n".join(lines) + "\n"
