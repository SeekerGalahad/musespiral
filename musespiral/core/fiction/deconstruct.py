"""拆书实验室 · 纯领域特征层门面（薄门面：实现拆至 deconstruct_schema / deconstruct_metrics / deconstruct_export）。"""
from __future__ import annotations

from .deconstruct_schema import *  # noqa: F401,F403
from .deconstruct_metrics import *  # noqa: F401,F403
from .deconstruct_export import *  # noqa: F401,F403

# 显式保留既有私有符号，确保外部单测与服务层零破坏
from .deconstruct_metrics import (  # noqa: F401
    _conflict_intensity,
    _dialogue_ratio,
    _extract_tension,
    _hook_kind,
    _loose_bool,
    _mean_chars,
    _paragraphs,
    _payoff_role,
    _punctuation_intensity,
    _scene_count,
    _sentence_lengths,
    _sentence_variation,
    _span_target,
    _split_raw,
    _text,
)
from .deconstruct_export import (  # noqa: F401
    _build_arc_span,
    _can_partition,
    _normalize_str_list,
    _snap_cut,
)

__all__ = [
    "TENSION_BASIS",
    "TENSION_WEIGHTS",
    "CONFLICT_WORDS",
    "HOOK_TYPES",
    "DEFAULT_TARGET_CHARS",
    "TIERS",
    "DEFAULT_GOLD_COUNT",
    "DEFAULT_PEAK_RATIO",
    "DEFAULT_ARC_MIN_LEN",
    "DEFAULT_ARC_MAX_LEN",
    "DEFAULT_CARRY_TAIL_CHARS",
    "DEFAULT_MAP_HEAD_CHARS",
    "DEFAULT_MAP_TAIL_CHARS",
    "PAYOFF_ROLES",
    "TierTag",
    "ArcSpan",
    "extract_structure",
    "compute_tension",
    "classify_hooks",
    "normalize_beats",
    "chapter_tension_score",
    "classify_chapter_tiers",
    "segment_story_arcs",
    "sample_chapter_head_tail",
    "extract_yaml_fence",
    "parse_map_card",
    "fallback_map_card",
    "build_carry_tail",
    "parse_arc_card",
    "fallback_arc_card",
    "compute_book_hash",
]

