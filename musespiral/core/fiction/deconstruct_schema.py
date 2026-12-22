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

