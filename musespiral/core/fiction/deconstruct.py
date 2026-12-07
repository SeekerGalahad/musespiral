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
from dataclasses import replace
from typing import Any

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
    "extract_structure",
    "compute_tension",
    "classify_hooks",
    "normalize_beats",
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
