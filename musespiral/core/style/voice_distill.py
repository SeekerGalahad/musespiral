"""从 3–10 篇历史佳作纯确定性文体计量蒸馏（B4 Track 1，L1 Domain 纯层）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §2.2。

- 严格纯函数：相同输入逐字节输出一致（零随机性、零 LLM 调用、零网络、零文件 I/O）。
- 输入篇数门禁：3–10 篇，越界抛出 ValueError（由 Service/Studio 转为 400 可读错误）。
"""
from __future__ import annotations

import math
import re
from typing import Sequence

from .voice import (
    BUILTIN_BLACKLIST,
    DEFAULT_CADENCE,
    DEFAULT_SLOP_THRESHOLD,
    VoicePersona,
    VoiceProfile,
)

MIN_DISTILL_ARTICLES = 3
MAX_DISTILL_ARTICLES = 10

_CONTENT_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_DIGIT_RE = re.compile(r"\d")


def _percentile(sorted_vals: list[int], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * pct
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _info_density(para: str) -> float:
    if not para:
        return 0.0
    content_n = len(_CONTENT_CHAR_RE.findall(para))
    digit_n = len(_DIGIT_RE.findall(para))
    # 实词/字符占比 + 具体数字加权
    return (content_n + digit_n * 1.5) / max(len(para), 1)


def _default_rules_from_stats(
    len_lo: int,
    len_hi: int,
    burstiness_min: float,
    para_len_max: int,
    excl_max: float,
) -> tuple[str, ...]:
    return (
        f"句长控制在 {len_lo}–{len_hi} 字区间，长短句交替推进（变异系数 ≥ {burstiness_min:.2f}）",
        f"单段不超过 {para_len_max} 字，每段只承接一个清晰论点",
        "用具体数字、路径或实测现象代替空泛评价词",
        f"克制标点情绪（感叹号密度 ≤ {excl_max:.1f}/千字），结尾不写总结腔升华",
    )


def distill_voice_stats(
    articles: Sequence[tuple[str, str]],
    *,
    persona_id: str = "custom",
    label: str = "个人专栏风格",
    slop_threshold: int = DEFAULT_SLOP_THRESHOLD,
    updated_at: str = "",
) -> VoiceProfile:
    """Track 1 纯确定性蒸馏：`[(source_name, markdown_text), ...]` -> `VoiceProfile`。

    相同输入保证 100% 确定性（含范文抽选排序键），方便单测逐字节对拍。
    """
    n = len(articles)
    if n < MIN_DISTILL_ARTICLES or n > MAX_DISTILL_ARTICLES:
        raise ValueError(
            f"文风蒸馏需要 {MIN_DISTILL_ARTICLES}–{MAX_DISTILL_ARTICLES} 篇文章，当前传入 {n} 篇"
        )

    from ..quality.slop import _extract_paragraphs, _extract_sentences, _preprocess_lines, score_slop

    all_sent_lens: list[int] = []
    all_para_lens: list[int] = []
    candidate_paras: list[str] = []
    total_chars = 0
    total_excl = 0
    source_names: list[str] = []

    for name, text in articles:
        source_names.append(str(name))
        lines = _preprocess_lines(text or "")
        for _, _, clean in lines:
            total_chars += len(_CONTENT_CHAR_RE.findall(clean))
            total_excl += clean.count("！") + clean.count("!")

        sents = _extract_sentences(lines)
        all_sent_lens.extend(s[2] for s in sents)

        paras, _ = _extract_paragraphs(lines)
        for _, _, p_text in paras:
            flat = " ".join(p_text.split())
            plen = len(flat)
            if plen >= 10:
                all_para_lens.append(plen)
                candidate_paras.append(flat)

    # 句长分布与 burstiness_min
    if all_sent_lens:
        sorted_sents = sorted(all_sent_lens)
        mean = sum(sorted_sents) / len(sorted_sents)
        std = math.sqrt(sum((x - mean) ** 2 for x in sorted_sents) / len(sorted_sents))
        cv = (std / mean) if mean > 0 else 0.40
        p25 = int(round(_percentile(sorted_sents, 0.25)))
        p75 = int(round(_percentile(sorted_sents, 0.75)))
        len_lo = max(8, min(32, p25))
        len_hi = min(40, max(len_lo + 4, p75))
        burstiness_min = round(max(0.28, min(0.48, cv * 0.85)), 2)
    else:
        len_lo, len_hi = 14, 28
        burstiness_min = 0.36

    # 段落字数 p90
    if all_para_lens:
        sorted_paras = sorted(all_para_lens)
        p90 = int(round(_percentile(sorted_paras, 0.90)))
        para_len_max = max(80, min(400, p90))
    else:
        para_len_max = 160

    # 感叹号千字密度
    excl_per_1k = total_excl / max(total_chars / 1000.0, 0.5)
    excl_max = round(max(1.0, min(5.0, excl_per_1k * 1.2 if excl_per_1k > 0 else 2.0)), 1)

    # 选取最多 3 段代表范文：优先 Slop < 15 且长度 40–140 字，按信息密度降序（同分按文本字典序防漂移）
    scored_primary: list[tuple[float, str]] = []
    scored_fallback: list[tuple[float, str]] = []
    seen_para: set[str] = set()
    for p_text in candidate_paras:
        if p_text in seen_para:
            continue
        seen_para.add(p_text)
        rep = score_slop(p_text)
        density = _info_density(p_text)
        if rep.score < 15 and 40 <= len(p_text) <= 140:
            scored_primary.append((density, p_text))
        elif rep.score < 25 and 25 <= len(p_text) <= 200:
            scored_fallback.append((density, p_text))

    scored_primary.sort(key=lambda item: (-round(item[0], 6), item[1]))
    chosen = [p for _, p in scored_primary[:3]]
    if len(chosen) < 3 and scored_fallback:
        scored_fallback.sort(key=lambda item: (-round(item[0], 6), item[1]))
        for _, p in scored_fallback:
            if len(chosen) >= 3:
                break
            chosen.append(p)

    rules = _default_rules_from_stats(len_lo, len_hi, burstiness_min, para_len_max, excl_max)
    persona = VoicePersona(
        id=persona_id,
        label=label,
        tone="基于历史定稿统计提炼的自然个人文风",
        sentence_len_target=(len_lo, len_hi),
        burstiness_min=burstiness_min,
        para_len_max=para_len_max,
        rhetoric_rules=rules,
        samples=tuple(chosen),
    )
    cadence = dict(DEFAULT_CADENCE)
    cadence["exclamation_per_1k_max"] = excl_max

    return VoiceProfile(
        version=1,
        active_persona=persona_id,
        slop_threshold=slop_threshold,
        personas={persona_id: persona},
        blacklist={k: tuple(v) for k, v in BUILTIN_BLACKLIST.items()},
        cadence=cadence,
        source_articles=tuple(source_names),
        updated_at=updated_at,
    )
