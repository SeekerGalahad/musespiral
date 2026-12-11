"""文风指纹与统计蒸馏（B4，L1 Domain 纯层）。

单一事实源为 `~/.musespiral/VOICE.md`（永不入 git）；缺失时向后兼容回退
`style_samples.md`。本包纯计算与文本解析，零网络与零数据库依赖（满足规则 3）。
"""
from __future__ import annotations

from .voice import (
    BUILTIN_BLACKLIST,
    DEFAULT_CADENCE,
    DEFAULT_PERSONA_ID,
    DEFAULT_SLOP_THRESHOLD,
    VOICE_FILE,
    VoicePersona,
    VoiceProfile,
    default_voice_profile,
    format_voice_markdown,
    load_voice_directives,
    list_personas,
    load_voice_profile_from_home,
    parse_voice_markdown,
    profile_to_dict,
    resolve_persona,
    voice_to_directives,
)

__all__ = [
    "BUILTIN_BLACKLIST",
    "DEFAULT_CADENCE",
    "DEFAULT_PERSONA_ID",
    "DEFAULT_SLOP_THRESHOLD",
    "VOICE_FILE",
    "VoicePersona",
    "VoiceProfile",
    "default_voice_profile",
    "format_voice_markdown",
    "load_voice_directives",
    "list_personas",
    "load_voice_profile_from_home",
    "parse_voice_markdown",
    "profile_to_dict",
    "resolve_persona",
    "voice_to_directives",
]
