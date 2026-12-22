"""拆书实验室 · 卷/弧切分、章节抽样、卡片解析与书稿哈希（L2 Domain）。"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import yaml

from .deconstruct_metrics import (
    _extract_tension,
    _loose_bool,
    _paragraphs,
    _payoff_role,
    _text,
    chapter_tension_score,
    classify_chapter_tiers,
    classify_hooks,
    extract_structure,
)
from .deconstruct_schema import *  # noqa: F401,F403
from .deconstruct_schema import (
    _BEAT_ROW_KEYS,
    _CHAR_LIST_SPLIT,
    _EMPH_CHARS,
    _PUNCT_CHARS,
    _SCENE_FENCE,
    _SENTENCE_SPLIT,
    _STRUCTURE_COMMENT,
    _YAML_FENCE_GENERIC,
    _YAML_FENCE_TYPED,
)


def _can_partition(length: int, min_len: int, max_len: int) -> bool:
    """判断剩余章数 length 能否严格切分为若干长度在 [min_len, max_len] 的单元。"""
    if length == 0:
        return True
    if length < min_len:
        return False
    min_chunks = (length + max_len - 1) // max_len
    return min_chunks * min_len <= length


def _build_arc_span(arc_index: int, segment: list[tuple[int, float]]) -> ArcSpan:
    indices = tuple(idx for idx, _ in segment)
    mean_tension = round(sum(score for _, score in segment) / len(segment), 4)
    peak_chapter = min(segment, key=lambda pair: (-pair[1], pair[0]))[0]
    return ArcSpan(
        arc_index=arc_index,
        start_chapter=indices[0],
        end_chapter=indices[-1],
        chapter_indices=indices,
        mean_tension=mean_tension,
        peak_chapter=peak_chapter,
    )


def segment_story_arcs(
    tension_curve: Sequence[float] | Sequence[Mapping[str, Any]],
    *,
    min_len: int = DEFAULT_ARC_MIN_LEN,
    max_len: int = DEFAULT_ARC_MAX_LEN,
    arc_shifts: Sequence[bool] | None = None,
) -> list[ArcSpan]:
    """按张力谷底（+ 可选副本切换标记）确定性切分 RAPTOR 单元（小书与尾部均衡处理）。

    ``arc_shifts`` 与张力序列等长对齐 pos 序：候选切点 c 在合法分区
    （剩余可被 [min_len, max_len] 切分）内按
    ``score = tension[c-1] - (0.35 if arc_shifts[c-1] else 0)`` 取最小；
    None/全 False 时退化为纯张力谷底算法（逐元素一致）。
    """
    if min_len < 1 or max_len < min_len:
        raise ValueError(f"invalid arc bounds: min_len={min_len}, max_len={max_len}")
    total = len(tension_curve)
    if arc_shifts is not None and len(arc_shifts) != total:
        raise ValueError(f"arc_shifts length {len(arc_shifts)} != tension_curve length {total}")
    if total == 0:
        return []

    entries: list[tuple[int, float]] = []
    for pos, item in enumerate(tension_curve, start=1):
        if isinstance(item, Mapping):
            idx = int(item.get("index", pos))
            score = _extract_tension(item)
        else:
            idx = pos
            score = round(float(item), 4)
        entries.append((idx, score))

    if total <= max_len:
        return [_build_arc_span(1, entries)]

    if total < 2 * min_len:
        mid = total // 2
        return [
            _build_arc_span(1, entries[:mid]),
            _build_arc_span(2, entries[mid:]),
        ]

    spans: list[ArcSpan] = []
    pos = 0
    while pos < total:
        rem = total - pos
        if rem <= max_len:
            spans.append(_build_arc_span(len(spans) + 1, entries[pos:total]))
            break
        lo = pos + min_len
        hi = min(pos + max_len, total - min_len)
        if hi < lo:
            cut = pos + rem // 2
        else:
            candidates = [c for c in range(lo, hi + 1) if _can_partition(total - c, min_len, max_len)]
            if not candidates:
                candidates = list(range(lo, hi + 1))

            shift_density = (
                sum(1 for flag in arc_shifts if flag) / total
                if (arc_shifts is not None and total > 0)
                else 0.0
            )
            shift_bonus = (
                0.35
                if shift_density <= 0.25
                else max(0.05, round(0.35 * (0.25 / shift_density), 4))
            )

            def _cut_score(c: int) -> tuple[float, int]:
                bonus = shift_bonus if (arc_shifts is not None and arc_shifts[c - 1]) else 0.0
                return (entries[c - 1][1] - bonus, c)

            cut = min(candidates, key=_cut_score)
        spans.append(_build_arc_span(len(spans) + 1, entries[pos:cut]))
        pos = cut
    return spans


def sample_chapter_head_tail(
    text: str,
    *,
    max_chars: int = 4_000,
    head_chars: int = DEFAULT_MAP_HEAD_CHARS,
    tail_chars: int = DEFAULT_MAP_TAIL_CHARS,
) -> str:
    """单章送模型正文的首尾保真采样：保留章首设定与章末高潮/钩子，中段省略标记。

    短章（``len(text) <= max_chars``）原样返回，逐元素兼容旧 ``[:max_chars]``
    口径。长章拼接结果长度严格 ``<= max_chars``：marker 先按真实省略字数
    定稿，再在可用预算内优先保尾收窄头（``head_budget`` 不足 1 时再缩尾），
    切点向 ``\\n``/句末标点回退微调（窗口 ≤ 120 字），关不严则硬切预算保证上限。
    """
    if head_chars <= 0 or tail_chars <= 0 or head_chars + tail_chars > max_chars:
        raise ValueError(
            f"invalid sampling budget: head={head_chars}, tail={tail_chars}, max={max_chars}"
        )
    if len(text) <= max_chars:
        return text
    omitted = len(text) - head_chars - tail_chars
    marker = f"\n\n[... 本章中段约 {omitted} 字省略，以下为章末高潮与钩子部分 ...]\n\n"
    avail = max_chars - len(marker)
    head_budget, tail_budget = head_chars, tail_chars
    if head_budget + tail_budget > avail:
        head_budget = max(1, avail - tail_chars)
        if head_budget < 1:
            head_budget = 1
        tail_budget = max(1, avail - head_budget)
    head = _snap_cut(text[:head_budget], forward=False)
    tail_src = text[len(text) - tail_budget :]
    marker = f"\n\n[... 本章中段约 {len(text) - len(head) - len(tail_src)} 字省略，以下为章末高潮与钩子部分 ...]\n\n"
    # marker 字数随省略数变化：重算预算后若超限，优先缩头保尾（尾钩不丢）。
    avail2 = max_chars - len(marker)
    if len(head) + len(tail_src) > avail2:
        head = head[: max(1, avail2 - len(tail_src))]
        if len(head) + len(tail_src) > avail2:
            tail_src = tail_src[-(avail2 - len(head)) :] if avail2 - len(head) > 0 else tail_src[:1]
            marker = f"\n\n[... 本章中段约 {len(text) - len(head) - len(tail_src)} 字省略，以下为章末高潮与钩子部分 ...]\n\n"
    result = head + marker + tail_src
    if len(result) > max_chars:  # ponytail: marker 位数抖动兜底硬切，保上限不保语义
        overflow = len(result) - max_chars
        result = head[: max(0, len(head) - overflow)] + marker + tail_src
    return result


def _snap_cut(segment: str, *, forward: bool) -> str:
    """在段内回退到最近的 ``\\n``/句末标点微调切点（窗口 ≤ 120）；无则原样。"""
    window = segment[-120:] if not forward else segment[:120]
    anchors = "\n。！？!?"
    if forward:
        for i, ch in enumerate(window):
            if ch in anchors:
                return segment[i + 1 :]
        return segment
    for i in range(len(window) - 1, -1, -1):
        if window[i] in anchors:
            return segment[: len(segment) - len(window) + i + 1]
    return segment


def extract_yaml_fence(raw: str) -> str:
    """从模型输出提取首个 yaml 围栏（或通用代码围栏）；无围栏返回去首尾空白原文。"""
    if not isinstance(raw, str):
        return ""
    match = _YAML_FENCE_TYPED.search(raw) or _YAML_FENCE_GENERIC.search(raw)
    if match:
        return match.group(1).strip()
    return raw.strip()


def _normalize_str_list(value: object) -> list[str]:
    """宽容归一化字符串列表（支持 list/tuple 或逗号/顿号分隔字符串，保序去重）。"""
    items: list[str] = []
    if isinstance(value, str):
        raw_items = _CHAR_LIST_SPLIT.split(value)
    elif isinstance(value, (list, tuple)):
        raw_items = [str(v) for v in value if isinstance(v, (str, int, float))]
    else:
        return []
    seen: set[str] = set()
    for part in raw_items:
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


def parse_map_card(
    raw: str,
    *,
    chapter_index: int,
    title: str,
    tier: str,
    tension_score: float,
    source_sha256: str,
) -> dict[str, Any]:
    """解析 Stage 1 单章事实卡 YAML；缺非空 summary 或形态非法抛 ValueError。"""
    body = extract_yaml_fence(raw)
    if not body:
        raise ValueError("map card output is empty")
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid map card yaml: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("map card yaml must be a mapping")
    summary = _text(data.get("summary"))
    if not summary:
        raise ValueError("map card missing non-empty summary")
    return {
        "chapter_index": int(chapter_index),
        "title": str(title),
        "tier": str(tier),
        "tension_score": round(float(tension_score), 4),
        "source_sha256": str(source_sha256),
        "summary": summary,
        "characters": _normalize_str_list(data.get("characters")),
        "conflict_type": _text(data.get("conflict_type")),
        "end_hook": _text(data.get("end_hook")),
        "value_shift": _text(data.get("value_shift"))[:40],
        "payoff_or_setup": _payoff_role(data.get("payoff_or_setup")),
        "arc_shift": _loose_bool(data.get("arc_shift")),
        "degraded": False,
    }


def fallback_map_card(
    text: str,
    *,
    chapter_index: int,
    title: str,
    tier: str,
    tension_score: float,
    source_sha256: str,
    structure: Mapping[str, Any] | None = None,
    hooks: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """确定性降级占位卡（degraded=True）：仅用结构与钩子统计，绝不摘抄原句。"""
    struct = dict(structure) if structure is not None else extract_structure(text)
    hook_list = list(hooks) if hooks is not None else classify_hooks(text)

    p_count = int(struct.get("paragraph_count", 0))
    avg_chars = int(struct.get("avg_paragraph_chars", 0))
    dlg_pct = round(float(struct.get("dialogue_ratio", 0.0)) * 100.0, 1)

    counts: dict[str, int] = {}
    for item in hook_list:
        kind = str(item.get("type", "other"))
        counts[kind] = counts.get(kind, 0) + 1
    if counts:
        hook_desc = "、".join(f"{k}:{counts[k]}" for k in HOOK_TYPES if k in counts)
        dominant = max(counts.items(), key=lambda kv: (kv[1], -HOOK_TYPES.index(kv[0]) if kv[0] in HOOK_TYPES else -99))[0]
        conflict_type = f"统计降级({dominant})"
        end_hook = f"检测到{len(hook_list)}处钩子信号（末类型：{hook_list[-1].get('type', 'other')}）"
    else:
        hook_desc = "无"
        conflict_type = "统计降级"
        end_hook = ""

    summary = (
        f"统计降级摘要：共{p_count}段，均段{avg_chars}字，"
        f"对话占比{dlg_pct}%，钩子分布[{hook_desc}]。"
    )
    return {
        "chapter_index": int(chapter_index),
        "title": str(title),
        "tier": str(tier),
        "tension_score": round(float(tension_score), 4),
        "source_sha256": str(source_sha256),
        "summary": summary,
        "characters": [],
        "conflict_type": conflict_type,
        "end_hook": end_hook,
        "value_shift": "",
        "payoff_or_setup": "transition",
        "arc_shift": False,
        "degraded": True,
    }


def build_carry_tail(
    prev_card: Mapping[str, Any] | None,
    *,
    max_chars: int = DEFAULT_CARRY_TAIL_CHARS,
) -> str:
    """将上一章事实卡压成 <= max_chars 字的滚动上下文尾巴。"""
    if not prev_card or max_chars <= 0:
        return ""
    parts: list[str] = []
    chars = _normalize_str_list(prev_card.get("characters"))
    if chars:
        parts.append(f"活跃角色: {'、'.join(chars)}")
    value_shift = _text(prev_card.get("value_shift"))
    if value_shift:
        parts.append(f"价值翻转: {value_shift[:40]}")
    end_hook = _text(prev_card.get("end_hook"))
    if end_hook:
        parts.append(f"章末悬念: {end_hook}")
    front = " | ".join(parts)
    summary = _text(prev_card.get("summary"))
    if summary:
        parts.append(f"上章摘要: {summary}")
    if not parts:
        return ""
    joined = " | ".join(parts)
    if len(joined) <= max_chars:
        return joined
    if front and len(front) < max_chars:
        # 超限只截摘要保钩子：前三段（角色/翻转/悬念）完整保留。
        room = max_chars - len(front) - len(" | 上章摘要: ") - 1
        if room > 0:
            return front + " | 上章摘要: " + summary[:room].rstrip() + "…"
        return front[: max_chars - 1].rstrip() + "…" if max_chars > 1 else joined[:1]
    if max_chars == 1:
        return joined[:1]
    return joined[: max_chars - 1].rstrip() + "…"


def parse_arc_card(
    raw: str,
    *,
    arc: ArcSpan,
    arc_sha256: str,
) -> dict[str, Any]:
    """解析 Stage 2 RAPTOR 单元卡 YAML；缺非空 progression_summary 抛 ValueError。"""
    body = extract_yaml_fence(raw)
    if not body:
        raise ValueError("arc card output is empty")
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid arc card yaml: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("arc card yaml must be a mapping")
    progression = _text(data.get("progression_summary"))
    if not progression:
        raise ValueError("arc card missing non-empty progression_summary")
    arc_title = _text(data.get("arc_title")) or f"第{arc.start_chapter}-{arc.end_chapter}章单元"
    return {
        "arc_index": arc.arc_index,
        "start_chapter": arc.start_chapter,
        "end_chapter": arc.end_chapter,
        "chapter_count": len(arc.chapter_indices),
        "mean_tension": round(float(arc.mean_tension), 4),
        "peak_chapter": arc.peak_chapter,
        "arc_sha256": str(arc_sha256),
        "arc_title": arc_title,
        "core_conflict": _text(data.get("core_conflict")),
        "payoff_type": _text(data.get("payoff_type")),
        "progression_summary": progression,
        "key_characters": _normalize_str_list(data.get("key_characters")),
        "degraded": False,
    }


def fallback_arc_card(
    map_cards: Sequence[Mapping[str, Any]],
    *,
    arc: ArcSpan,
    arc_sha256: str,
) -> dict[str, Any]:
    """确定性降级单元卡（degraded=True）：汇总子章事实卡角色、冲突与张力统计。"""
    seen_chars: set[str] = set()
    key_chars: list[str] = []
    conflicts: list[str] = []
    summaries: list[str] = []
    for card in map_cards:
        for ch in _normalize_str_list(card.get("characters")):
            if ch not in seen_chars:
                seen_chars.add(ch)
                key_chars.append(ch)
        ctype = _text(card.get("conflict_type"))
        if ctype and ctype not in conflicts:
            conflicts.append(ctype)
        summ = _text(card.get("summary"))
        if summ:
            summaries.append(summ)

    if summaries:
        head = summaries[0][:60]
        tail = summaries[-1][:60] if len(summaries) > 1 else ""
        detail = f"{head}；{tail}" if tail else head
        progression = (
            f"单元降级汇总（第{arc.start_chapter}-{arc.end_chapter}章，共{len(arc.chapter_indices)}章，"
            f"均张力{arc.mean_tension}，峰值第{arc.peak_chapter}章）：{detail}"
        )
    else:
        progression = (
            f"单元降级汇总（第{arc.start_chapter}-{arc.end_chapter}章，共{len(arc.chapter_indices)}章，"
            f"均张力{arc.mean_tension}，峰值第{arc.peak_chapter}章）。"
        )
    return {
        "arc_index": arc.arc_index,
        "start_chapter": arc.start_chapter,
        "end_chapter": arc.end_chapter,
        "chapter_count": len(arc.chapter_indices),
        "mean_tension": round(float(arc.mean_tension), 4),
        "peak_chapter": arc.peak_chapter,
        "arc_sha256": str(arc_sha256),
        "arc_title": f"第{arc.start_chapter}-{arc.end_chapter}章单元",
        "core_conflict": " / ".join(conflicts[:3]) if conflicts else "统计降级",
        "payoff_type": "统计降级",
        "progression_summary": progression,
        "key_characters": key_chars[:8],
        "degraded": True,
    }


def compute_book_hash(source: Mapping[str, Any]) -> str:
    """规范化来源键并计算 16 位十六进制 sha256 书目指纹。"""
    kind = _text(source.get("kind") or source.get("source") or source.get("type")).lower()
    if kind == "local" or (not kind and source.get("book_id")):
        book_id = _text(source.get("book_id") or source.get("id") or source.get("path"))
        canonical = f"local:{book_id}"
    elif (
        kind == "bookengine"
        or source.get("sourceUrl")
        or source.get("bookUrl")
        or source.get("source_url")
        or source.get("book_url")
    ):
        src_url = _text(source.get("sourceUrl") or source.get("source_url"))
        book_url = _text(source.get("bookUrl") or source.get("book_url"))
        canonical = f"bookengine:{src_url}|{book_url}"
    else:
        pairs = "|".join(f"{k}={source[k]}" for k in sorted(source))
        canonical = f"{kind or 'unknown'}:{pairs}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
