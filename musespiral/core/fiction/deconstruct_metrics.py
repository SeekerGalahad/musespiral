"""拆书实验室 · 单章特征与张力/钩子/节拍/分档计算（L2 Domain）。"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ..composition.novel import is_dialogue_line
from ..tree.count import count_chars
from .beats import BEAT_STATUSES, PURPOSES, Beat, BeatSheet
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


def _paragraphs(text: str) -> list[str]:
    """正文 → 非空段落列表（一行一段；结构注释行剥离，空行丢弃）。"""
    paragraphs: list[str] = []
    for raw in text.splitlines():
        line = _STRUCTURE_COMMENT.sub("", raw).strip()
        if line:
            paragraphs.append(line)
    return paragraphs


def _dialogue_ratio(paragraphs: list[str]) -> float:
    """对话段落数占比（0–1；空章 0.0）。"""
    if not paragraphs:
        return 0.0
    return sum(1 for p in paragraphs if is_dialogue_line(p)) / len(paragraphs)


def _scene_count(text: str) -> int:
    """场景数：有本仓围栏按开围栏计；外部 TXT 没有围栏就没有场景标记——
    全文非空记 1，空文记 0（不按空行块数猜：TXT 的一段一空行会把段落数
    冒充成场景数，那是伪造结构）。"""
    fences = text.count(_SCENE_FENCE)
    if fences:
        return fences
    return 1 if _paragraphs(text) else 0


def _mean_chars(paragraphs: list[str]) -> int:
    """均段字数（整数、四舍五入-half-up；整数算术不引入浮点）。"""
    count = len(paragraphs)
    if not count:
        return 0
    total = sum(count_chars(p) for p in paragraphs)
    return (2 * total + count) // (2 * count)


# ---- 张力四特征 ----


def _sentence_lengths(paragraph: str) -> list[int]:
    """段落 → 各句有效字数（按句末标点切；空句丢弃）。"""
    return [count_chars(part) for part in _SENTENCE_SPLIT.split(paragraph) if part.strip()]


def _sentence_variation(paragraph: str) -> float:
    """F1 句长变化 = 相邻句字数差均值 / 12，封顶 1（不足两句记 0）。"""
    lens = _sentence_lengths(paragraph)
    if len(lens) < 2:
        return 0.0
    diffs = [abs(lens[i + 1] - lens[i]) for i in range(len(lens) - 1)]
    return min(1.0, (sum(diffs) / len(diffs)) / SENT_DIFF_REF)


def _punctuation_intensity(paragraph: str) -> float:
    """F2 标点密度 = 强调符号数 / 句读符号总数（无标点记 0）。"""
    total = sum(1 for ch in paragraph if ch in _PUNCT_CHARS)
    if not total:
        return 0.0
    emph = sum(1 for ch in paragraph if ch in _EMPH_CHARS)
    return emph / total


def _conflict_intensity(paragraph: str) -> float:
    """F4 关键词强度 = 冲突词命中密度（次/百字）/ 4，封顶 1。"""
    chars = count_chars(paragraph)
    if chars <= 0:
        return 0.0
    hits = sum(paragraph.count(word) for word in CONFLICT_WORDS)
    return min(1.0, (hits * 100.0 / chars) / CONFLICT_DENSITY_REF)


# ---- 四个导出函数 ----


def extract_structure(text: str) -> dict[str, Any]:
    """单章结构特征（§3.2 `structure` 对象的四个字段，零 LLM）。

    返回 `{paragraph_count, dialogue_ratio, avg_paragraph_chars, scene_count}`；
    `dialogue_ratio` 保留 4 位小数（JSON 体积与跨机复算稳定）。
    """
    paragraphs = _paragraphs(text)
    return {
        "paragraph_count": len(paragraphs),
        "dialogue_ratio": round(_dialogue_ratio(paragraphs), 4),
        "avg_paragraph_chars": _mean_chars(paragraphs),
        "scene_count": _scene_count(text),
    }


def compute_tension(text: str) -> dict[str, Any]:
    """逐段张力曲线（§3.3 四特征加权；返回 `rhythm` 对象：`tension` + `tension_basis`）。

    每个 `tension[i]` 都是 0–1 的加权和，权重逐字取 §3.3 表格，
    结果保留 4 位小数——同一正文两次调用逐元素相等（§7.2 #2 的确定性判据）。
    """
    paragraphs = _paragraphs(text)
    if not paragraphs:
        return {"tension": [], "tension_basis": TENSION_BASIS}
    mean_dialogue = _dialogue_ratio(paragraphs)
    w_sent, w_punct, w_dialogue, w_conflict = TENSION_WEIGHTS
    values: list[float] = []
    for paragraph in paragraphs:
        dialogue_here = 1.0 if is_dialogue_line(paragraph) else 0.0
        score = (
            w_sent * _sentence_variation(paragraph)
            + w_punct * _punctuation_intensity(paragraph)
            + w_dialogue * abs(dialogue_here - mean_dialogue)
            + w_conflict * _conflict_intensity(paragraph)
        )
        values.append(round(score, 4))
    return {"tension": values, "tension_basis": TENSION_BASIS}


def classify_hooks(text: str) -> list[dict[str, Any]]:
    """钩子分类（§3.2 `hooks` 数组：type / line / quote_hash / quote_chars）。

    逐行判一类（命中多族取优先级先者）；**不落原句**——只留 1 基行号、
    原句 sha256 与字数，这是 §1.2 / 裁决 #4 的版权界线。
    """
    hooks: list[dict[str, Any]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = _STRUCTURE_COMMENT.sub("", raw).strip()
        if not line:
            continue
        kind = _hook_kind(line)
        if kind is None:
            continue
        hooks.append(
            {
                "type": kind,
                "line": lineno,
                "quote_hash": "sha256:" + hashlib.sha256(line.encode("utf-8")).hexdigest(),
                "quote_chars": count_chars(line),
            }
        )
    return hooks


def normalize_beats(raw: object) -> BeatSheet:
    """模型原始节拍行 → 合法 `BeatSheet`（§7.2 #4：validate_beats 零 error）。

    归一化动作（每一步都为了让 `beats.validate_beats` 零 error，或让模板
    可直接落盘）：

    - **id 重编 `b01..`**：模型给的 id 只在本章内有意义，重编保证唯一、
      有序，服务层按拍序回填 evidence_span；
    - **target_chars 兜底链**：`target_chars` > `evidence_span` 长度 >
      `DEFAULT_TARGET_CHARS`（`validate_beats` 要求 > 0，缺一不可）；
    - **purpose 回落 `setup`**：九类功能位之外的词不落进模板；
    - **hook_refs 清空**：拆的是外部作品，它的伏笔不在本书伏笔注册表里，
      带进来必然 `UNKNOWN_HOOK_REF`；
    - **末拍 handoff_to_next 清空**：末拍没有下一拍，留着必 `DANGLING_HANDOFF`；
    - 非映射行丢弃（宽容管线：坏行不阻塞整章）、空输入产出空表（不编造拍）。

    `evidence_span` 不进 `Beat`（Beat 是模板 schema，§3.1 零转换），偏移与
    sha256 留在章节 JSON 层——本函数只用它推导 target_chars。
    """
    rows, chapter, brief = _split_raw(raw)
    valid = [row for row in rows if isinstance(row, dict)]
    if not valid:
        return BeatSheet(chapter=chapter, brief=brief)
    base = sheet_from_data({"chapter": chapter, "brief": brief, "beats": valid})
    beats: list[Beat] = []
    for row, beat in zip(valid, base.beats):
        target = beat.target_chars if beat.target_chars > 0 else _span_target(row)
        if target <= 0:
            target = DEFAULT_TARGET_CHARS
        beats.append(
            Beat(
                id=f"b{len(beats) + 1:02d}",
                title=beat.title,
                purpose=beat.purpose if beat.purpose in PURPOSES else "setup",
                summary=beat.summary,
                target_chars=target,
                goal=beat.goal,
                conflict=beat.conflict,
                outcome=beat.outcome,
                must_include=beat.must_include,
                must_not_include=beat.must_not_include,
                delta=beat.delta,
                handoff_to_next=beat.handoff_to_next,
                hook_refs=(),
                cast_refs=beat.cast_refs,
                status=beat.status if beat.status in BEAT_STATUSES else "todo",
            )
        )
    if beats:
        beats[-1] = replace(beats[-1], handoff_to_next="")
    return BeatSheet(chapter=base.chapter, brief=base.brief, beats=tuple(beats))


# ---- 内部原语 ----


def _hook_kind(line: str) -> str | None:
    """单行钩子类型；无信号 → None。`other` 只给「无关键词但以省略号悬置的
    叙述句」——对话行里的问句/省略号不作为钩子（台词自带情绪，不是叙述钩子）。"""
    for kind, markers in (
        ("mystery", MYSTERY_MARKERS),
        ("threat", THREAT_MARKERS),
        ("promise", PROMISE_MARKERS),
    ):
        if any(marker in line for marker in markers):
            return kind
    if not is_dialogue_line(line) and line.endswith("…"):
        return "other"
    return None


def _split_raw(raw: object) -> tuple[list[object], str, str]:
    """原始输入 → (节拍行列表, chapter, brief)。接受三种形态：

    ① `{"beats": [...], "chapter": …, "brief": …}`（模型标准输出）
    ② 裸列表 `[{…}, …]`
    ③ 单个裸拍映射 `{purpose: …, target_chars: …}`（单拍退化形态）
    """
    if isinstance(raw, dict):
        chapter = _text(raw.get("chapter"))
        brief = _text(raw.get("brief"))
        rows = raw.get("beats")
        if isinstance(rows, (list, tuple)):
            return list(rows), chapter, brief
        if not rows and any(key in raw for key in _BEAT_ROW_KEYS):
            return [raw], chapter, brief
        return [], chapter, brief
    if isinstance(raw, (list, tuple)):
        return list(raw), "", ""
    return [], "", ""


def _span_target(row: dict[Any, Any]) -> int:
    """从 evidence_span `[start, end]` 推目标字数；形态非法/空区间 → 0。"""
    span = row.get("evidence_span")
    if not isinstance(span, (list, tuple)) or len(span) != 2:
        return 0
    try:
        start, end = int(span[0]), int(span[1])
    except (TypeError, ValueError):
        return 0
    return end - start if end > start >= 0 else 0


def _text(value: object) -> str:
    """可选文本字段 → str（非字符串一律当缺省）。"""
    return value.strip() if isinstance(value, str) else ""


def _payoff_role(value: object) -> str:
    """节奏角色归一：小写去空白后在 PAYOFF_ROLES 则保留，否则回退 transition。"""
    role = _text(value).lower()
    return role if role in PAYOFF_ROLES else "transition"


def _loose_bool(value: object) -> bool:
    """宽松布尔：bool 直取；字符串 true/yes/1/是 → True，其余 False（含缺省）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1", "是")
    return False


# ---- 四级漏斗纯函数（百万级长篇拆书详细设计 §4.1） ----


def chapter_tension_score(text: str) -> float:
    """单章综合张力分（0.0~1.0，4 位小数；空章 0.0）。"""
    vals = compute_tension(text)["tension"]
    if not vals:
        return 0.0
    return round(sum(vals) / len(vals), 4)


def _extract_tension(item: Mapping[str, Any]) -> float:
    """从章节统计映射提取张力分（优先 tension_score，兜底 mean，缺省 0.0）。"""
    raw = item.get("tension_score")
    if raw is None:
        raw = item.get("mean", 0.0)
    try:
        val = float(raw)
    except (TypeError, ValueError):
        val = 0.0
    return round(val, 4)


def classify_chapter_tiers(
    chapters_stats: Sequence[Mapping[str, Any]],
    *,
    gold_count: int = DEFAULT_GOLD_COUNT,
    peak_ratio: float = DEFAULT_PEAK_RATIO,
) -> list[TierTag]:
    """确定性章节分层：首 gold_count 章标 gold，其余按张力 Top peak_ratio 标 peak，余者 body。"""
    if gold_count < 0:
        raise ValueError(f"gold_count must be >= 0, got {gold_count}")
    if not (0.0 <= peak_ratio <= 1.0):
        raise ValueError(f"peak_ratio must be in [0.0, 1.0], got {peak_ratio}")
    total = len(chapters_stats)
    if total == 0:
        return []

    parsed: list[tuple[int, int, float]] = []
    for pos, item in enumerate(chapters_stats):
        idx = int(item.get("index", pos + 1))
        score = _extract_tension(item)
        parsed.append((pos, idx, score))

    if total <= gold_count:
        return [TierTag(index=idx, tier="gold", tension_score=score) for _, idx, score in parsed]

    rest = parsed[gold_count:]
    if peak_ratio == 0.0 or not rest:
        peak_k = 0
    else:
        peak_k = min(len(rest), max(1, round(total * peak_ratio)))

    peak_positions: set[int] = set()
    if peak_k > 0:
        ranked = sorted(rest, key=lambda row: (-row[2], row[1], row[0]))
        peak_positions = {row[0] for row in ranked[:peak_k]}

    tags: list[TierTag] = []
    for pos, idx, score in parsed:
        if pos < gold_count:
            tier = "gold"
        elif pos in peak_positions:
            tier = "peak"
        else:
            tier = "body"
        tags.append(TierTag(index=idx, tier=tier, tension_score=score))
    return tags

