"""人工改稿差分信号。纯函数，不写 VOICE.md。"""

from __future__ import annotations

import difflib
import re
import statistics
from dataclasses import dataclass, replace
from typing import Any, Sequence

from ..quality.slop import _extract_paragraphs, _extract_sentences, _preprocess_lines
from .voice import VoiceProfile

_CN = re.compile(r"[\u4e00-\u9fff]{2,}")


@dataclass(frozen=True)
class EditDiffSample:
    source_id: str
    article_key: str
    before_text: str
    after_text: str
    kind: str


@dataclass(frozen=True)
class DiffSignalSummary:
    sample_count: int
    unique_articles: int
    sufficient: bool
    deleted_phrases: list[dict[str, Any]]
    replacement_pairs: list[dict[str, Any]]
    discard_directions: list[str]
    cadence_metrics: dict[str, Any]
    existing_habits_count: int


def _phrases(fragment: str) -> list[str]:
    found: list[str] = []
    for run in _CN.findall(fragment or ""):
        if len(run) <= 8:
            found.append(run)
            continue
        for size in (4, 6, 8):
            for i in range(0, len(run) - size + 1, size):
                found.append(run[i:i + size])
    return found


def _deleted_and_pairs(before: str, after: str) -> tuple[list[str], list[tuple[str, str]]]:
    matcher = difflib.SequenceMatcher(a=before or "", b=after or "", autojunk=False)
    deleted: list[str] = []
    pairs: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in {"delete", "replace"}:
            deleted.extend(_phrases(before[i1:i2]))
        if tag == "replace":
            src = " ".join((before[i1:i2] or "").split())
            dst = " ".join((after[j1:j2] or "").split())
            if 1 <= len(src) <= 16 and 1 <= len(dst) <= 16:
                pairs.append((src, dst))
    return deleted, pairs


def _percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _cadence(text: str) -> dict[str, Any]:
    lines = _preprocess_lines(text)
    sentences = _extract_sentences(lines)
    lengths = [float(item[2]) for item in sentences]
    paras = _extract_paragraphs(lines)[0]
    para_lens = [float(len(p[2])) for p in paras]
    mean = statistics.fmean(lengths) if lengths else 0.0
    cv = (statistics.pstdev(lengths) / mean) if mean else 0.0
    excl = text.count("！") + text.count("!")
    per_1k = excl / max(len(text), 1) * 1000
    return {
        "sent_len_p25": round(_percentile(lengths, 0.25), 2),
        "sent_len_p75": round(_percentile(lengths, 0.75), 2),
        "burstiness_cv": round(cv, 3),
        "para_len_p90": round(_percentile(para_lens, 0.90), 2),
        "excl_per_1k": round(per_1k, 3),
    }


def extract_diff_signals(
    samples: Sequence[EditDiffSample],
    discard_notes: Sequence[tuple[str, str]],
    *,
    existing_blacklist: set[str] | None = None,
    habits_rules: Sequence[str] = (),
    min_samples: int = 5,
) -> DiffSignalSummary:
    blacklist = existing_blacklist or set()
    phrase_articles: dict[str, set[str]] = {}
    phrase_examples: dict[str, str] = {}
    pair_counts: dict[tuple[str, str], int] = {}
    afters: list[str] = []
    for sample in samples:
        afters.append(sample.after_text or "")
        deleted, pairs = _deleted_and_pairs(sample.before_text, sample.after_text)
        for phrase in deleted:
            if phrase in blacklist:
                continue
            phrase_articles.setdefault(phrase, set()).add(sample.article_key)
            phrase_examples.setdefault(phrase, sample.source_id)
        seen_pair: set[tuple[str, str]] = set()
        for pair in pairs:
            if pair in seen_pair:
                continue
            seen_pair.add(pair)
            pair_counts[pair] = pair_counts.get(pair, 0) + 1
    deleted_phrases = [
        {
            "phrase": phrase,
            "count": len(articles),
            "articles": sorted(articles),
            "examples": [phrase_examples[phrase]],
        }
        for phrase, articles in sorted(
            phrase_articles.items(),
            key=lambda kv: (-len(kv[1]), kv[0]),
        )
        if len(articles) >= 2
    ]
    directions: list[str] = []
    seen_dir: set[str] = set()
    for _key, text in reversed(list(discard_notes)):
        cleaned = " ".join((text or "").split())
        if not cleaned or cleaned in seen_dir:
            continue
        seen_dir.add(cleaned)
        directions.append(cleaned)
    trimmed: list[str] = []
    used = 0
    for item in directions:
        if used + len(item) > 3000:
            break
        trimmed.append(item)
        used += len(item)
    articles = {s.article_key for s in samples}
    return DiffSignalSummary(
        sample_count=len(samples),
        unique_articles=len(articles),
        sufficient=len(samples) >= min_samples,
        deleted_phrases=deleted_phrases,
        replacement_pairs=[
            {"from": src, "to": dst, "count": count}
            for (src, dst), count in sorted(
                pair_counts.items(),
                key=lambda kv: (-kv[1], kv[0][0], kv[0][1]),
            )
            if count >= 2
        ],
        discard_directions=trimmed,
        cadence_metrics=_cadence("\n\n".join(afters)),
        existing_habits_count=len(tuple(habits_rules)),
    )


def apply_proposal_to_profile(
    profile: VoiceProfile,
    proposal: dict[str, Any],
    accepted_ids: set[str],
) -> VoiceProfile:
    """只合并勾选条目，返回新档案。不写磁盘。"""
    blacklist = {key: tuple(words) for key, words in profile.blacklist.items()}
    personas = dict(profile.personas)
    for item in proposal.get("items") or []:
        if item.get("id") not in accepted_ids:
            continue
        kind = item.get("kind")
        if kind == "blacklist":
            value = str(item.get("value") or "").strip()
            if not value:
                continue
            custom = blacklist.get("custom", ())
            if value not in custom:
                blacklist["custom"] = custom + (value,)
        elif kind == "rhetoric":
            pid = str(item.get("persona_id") or profile.active_persona)
            persona = personas.get(pid)
            value = str(item.get("value") or "").strip()
            if persona is None or not value or value in persona.rhetoric_rules:
                continue
            personas[pid] = replace(persona, rhetoric_rules=persona.rhetoric_rules + (value,))
        elif kind == "cadence":
            pid = str(item.get("persona_id") or profile.active_persona)
            persona = personas.get(pid)
            if persona is None:
                continue
            target = item.get("sentence_len_target")
            burst = item.get("burstiness_min")
            kwargs: dict[str, Any] = {}
            if isinstance(target, (list, tuple)) and len(target) == 2:
                kwargs["sentence_len_target"] = (int(target[0]), int(target[1]))
            if burst is not None:
                kwargs["burstiness_min"] = float(burst)
            if kwargs:
                personas[pid] = replace(persona, **kwargs)
    return replace(profile, blacklist=blacklist, personas=personas)
