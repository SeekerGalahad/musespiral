"""拆书实验室 · 纯领域特征层（拆书设计 §3.2 / §3.3 / §四-L2）。

四个纯函数（喂字符串、断结构；零 I/O、零网络、零 LLM、零三方依赖）：

  extract_structure(text)  单章结构特征：段落数 / 对话占比 / 均段字数 / 场景数
  compute_tension(text)    四特征加权的逐段张力曲线（可复算，§3.3）
  classify_hooks(text)     钩子分类（mystery / threat / promise / other）
  normalize_beats(raw)     模型原始节拍行 → 合法 `BeatSheet`（§7.2 #4）

口径声明（全部确定性：同一正文两次调用逐元素相等）：

- **段落 = 一个非空行**——与 `services/book_compile/pipeline.normalize_paragraphs`
  的行段落口径、`core/quality/slop.py` 的行处理一致。中文网文与 TXT 书源普遍
  一行一段；按空行切会在「整章无空行」时退化成一段，张力曲线随之退化成单点。
- **对话段 = 含引号包裹片段的段落**——直接复用
  `core/composition/novel.py::is_dialogue_line`（全仓唯一的对话行定义；再写一条
  引号正则会与它漂移，两处的「对话占比」就会给出两个数）。
- **场景数**：带 `<!-- ms:scene` 围栏的书稿按开围栏计数（本仓自己的书稿形态）；
  外部 TXT 没有围栏时按空行分隔的块计数——没有结构标记就不假装看得见场景，
  块数只是上限。
- **张力单位 = 段落**：`tension[i]` 对应第 i 段（0 基），数组长度即段落数；
  章节级汇总由服务层做（§3.2 的 `rhythm` 对象原样吃本层返回）。

为什么张力不交给模型（§3.3 / §7.2 #2）：曲线要作为「可复算特征」参与模板对照，
模型打分不可复算。`tension_basis` 如实标 `deterministic`；将来若有 LLM 情绪判断
并入同一数组，由服务层改标 `mixed`——本层不产 mixed。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import yaml

from ..composition.novel import is_dialogue_line
from ..tree.count import count_chars
from .beats import (
    BEAT_STATUSES,
    PURPOSES,
    Beat,
    BeatSheet,
    sheet_from_data,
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

# 张力口径标记（§3.2 `rhythm.tension_basis`：deterministic | llm | mixed）
TENSION_BASIS = "deterministic"

# 四特征权重（§3.3 表格逐字：句长变化 / 标点密度 / 对话占比变化 / 关键词强度）
TENSION_WEIGHTS: tuple[float, float, float, float] = (0.3, 0.25, 0.25, 0.2)

# 归一化参考值（把无上界的原始量压到 0–1；取值口径写在这里而不是散在公式里）：
#   句长变化：相邻句字数差均值 12 字 = 满分（中文小说里 12 字的句长落差已经很跳）
#   关键词强度：冲突词密度 4 次/百字 = 满分（网文高强度段落实测量级）
SENT_DIFF_REF = 12.0
CONFLICT_DENSITY_REF = 4.0

# 冲突词表（§3.3 例：打/杀/惊/怒/颤/血…；单字词必然是启发式——「打开」「冷静」
# 也会计数。它是可复算代理量，不是语义判断，噪声由四特征加权摊薄）
CONFLICT_WORDS: tuple[str, ...] = (
    "杀",
    "死",
    "打",
    "惊",
    "怒",
    "颤",
    "血",
    "刀",
    "枪",
    "毒",
    "砍",
    "剁",
    "吼",
    "喝",
    "逼",
    "夺",
    "摔",
    "撞",
    "裂",
    "碎",
    "痛",
    "惧",
    "恐",
    "狠",
)

# 钩子类型（§7.2 #3：mystery / threat / promise / 其他；other = 无关键词但明显
# 悬置的叙述句——见 `_hook_kind`）
HOOK_TYPES: tuple[str, ...] = ("mystery", "threat", "promise", "other")

# 痕迹词族（顺序即优先级：命中多族时取先者。疑问是比威胁更强的牵引信号，
# 承诺最弱——它承诺的是「以后」，不压迫当下）
MYSTERY_MARKERS: tuple[str, ...] = (
    "为什么",
    "为何",
    "究竟",
    "到底",
    "秘密",
    "谜",
    "奇怪",
    "蹊跷",
    "诡异",
    "异样",
    "不知",
    "不明白",
    "想不通",
    "谁",
    "难道",
    "消失",
    "失踪",
    "不见了",
)
THREAT_MARKERS: tuple[str, ...] = (
    "杀",
    "死",
    "威胁",
    "警告",
    "否则",
    "要不然",
    "后果",
    "小心",
    "敢",
    "枪",
    "刀",
    "血",
    "毒",
    "砍",
    "剁",
    "灭",
    "宰",
)
PROMISE_MARKERS: tuple[str, ...] = (
    "答应",
    "承诺",
    "保证",
    "发誓",
    "约定",
    "诺言",
    "许下",
    "一定",
    "永远",
    "绝不会",
    "等我",
    "护你",
    "带你走",
)

# 拆书拍的目标字数兜底（模型既没给 target_chars 也没给 evidence_span 时用；
# 零 error 是 §7.2 #4 的硬要求，所以不允许 0——这是目标值不是测量值）
DEFAULT_TARGET_CHARS = 400

# 百万级长篇四级漏斗常量（详细设计 §4.1）
TIERS: tuple[str, ...] = ("gold", "peak", "body")
DEFAULT_GOLD_COUNT: int = 5
DEFAULT_PEAK_RATIO: float = 0.12
DEFAULT_ARC_MIN_LEN: int = 15
DEFAULT_ARC_MAX_LEN: int = 25
DEFAULT_CARRY_TAIL_CHARS: int = 300
DEFAULT_MAP_HEAD_CHARS: int = 2_600
DEFAULT_MAP_TAIL_CHARS: int = 1_400
PAYOFF_ROLES: tuple[str, ...] = ("setup", "escalate", "payoff", "transition")


@dataclass(frozen=True)
class TierTag:
    """章节分层采样标签（gold / peak / body）。"""

    index: int
    tier: str
    tension_score: float


@dataclass(frozen=True)
class ArcSpan:
    """RAPTOR 单元切分跨度（按张力谷底切分的章节区间）。"""

    arc_index: int
    start_chapter: int
    end_chapter: int
    chapter_indices: tuple[int, ...]
    mean_tension: float
    peak_chapter: int


_YAML_FENCE_TYPED = re.compile(r"```(?:ya?ml)[ \t]*\r?\n(.*?)```", re.IGNORECASE | re.DOTALL)
_YAML_FENCE_GENERIC = re.compile(r"```[ \t]*\r?\n(.*?)```", re.DOTALL)
_CHAR_LIST_SPLIT = re.compile(r"[,，、;；\n]+")
# 单拍行形态的识别键（裸映射输入时判断「这到底是一拍还是一张表」）
_BEAT_ROW_KEYS: tuple[str, ...] = (
    "purpose",
    "target_chars",
    "goal",
    "conflict",
    "outcome",
    "summary",
)
# 句读符号（标点密度的分母口径）：句末 + 句内停顿。引号/括号/书名号是排版
# 符号、不表达语气强度，不计入分母。
_PUNCT_CHARS = frozenset("。，、；：！？…—,.!?;:")
# 强调符号（分子）：感叹 / 疑问 / 省略 / 破折——四个「语气陡起」的记号
_EMPH_CHARS = frozenset("！？…—!?")

_SENTENCE_SPLIT = re.compile(r"[。！？!?；;]+")
_SCENE_FENCE = "<!-- ms:scene "
# 本仓结构注释（场景围栏 / 块锚）：不是正文，特征计算前剥离（与
# `core/tree/count.py::strip_comments` 的同一条口径——注释不进字数，
# 同样不该进段落数/对话占比/张力）
_STRUCTURE_COMMENT = re.compile(r"<!--\s*/?\s*ms:[^>]*-->")


# ---- 段落原语 ----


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

            def _cut_score(c: int) -> tuple[float, int]:
                bonus = 0.35 if (arc_shifts is not None and arc_shifts[c - 1]) else 0.0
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
