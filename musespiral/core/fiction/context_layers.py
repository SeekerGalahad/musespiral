"""九层上下文的 fiction 侧声明与可见性过滤（Tier C 02 §2.2 / §2.6 / §2.3）。

`core/entities/context.py` 只提供通用分层预算管线；本模块把**九层的定义**
（键、上限、最小值、是否收缩、收缩顺序）声明成 `LayerSpec` 注入进去，并
提供装配期执行的可见性过滤器——`core/entities` 因此不认识「视角」这个概念
（00 §2.1 词表门）。本模块零 I/O：卡片、账本、伏笔都由调用方解析后传入。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

from ..entities.knowledge import UNDEFINED, Fact, KnowledgeView
from ..entities.model import EntityCard
from ..entities.progressions import fold_fields
from ..tree.count import count_chars

__all__ = [
    "KEEP",
    "KEEP_WITH_BAN",
    "DROP",
    "CardDegradation",
    "LayerBudgets",
    "LayerDef",
    "character_card_text",
    "layer_specs",
    "visibility_filter",
]

KEEP = "keep"
KEEP_WITH_BAN = "keep_with_ban"
DROP = "drop"

# 九层的默认上限（字）与收缩属性（02 §2.2 表）。`min_chars` 取「绝不丢弃」
# 那部分的下限：主位卡 = 1 级降级的字段，其余固定层按 0（内容本就不多）。
@dataclass(frozen=True)
class LayerBudgets:
    style: int = 600
    world_rules: int = 400
    pov_card: int = 500
    facts: int = 600
    hooks: int = 600
    cast: int = 900
    places: int = 600
    recalled: int = 400
    recent: int = 800

    def as_dict(self) -> dict[str, int]:
        return {f: getattr(self, f) for f in self.__dataclass_fields__}


# 收缩顺序（数值越小越先收缩）：recent ① → places ② → cast ③
_ORDER = {"recent": 1, "places": 2, "cast": 3}
_NEVER_DROP = frozenset({"pov_card", "hooks"})
# 可执行下限（02 §2.2「固定层最小值 + 弹性层最小档」）——压到这些值仍超预算
# 即 overflow:true。固定层 / 永不丢弃层的最小值 = 它们不可放弃的那部分；
# 弹性层取最小档（recent 取档位表末档 150）。
_MIN = {
    "style": 200,
    "world_rules": 120,
    "pov_card": 120,
    "facts": 150,
    "hooks": 150,
    "cast": 300,
    "places": 200,
    "recent": 150,
}


@dataclass(frozen=True)
class LayerDef:
    """一层定义：键、上限、最小值、是否收缩、收缩顺序、是否条件层（不含 provider）。"""

    key: str
    cap: int
    min_chars: int
    shrinkable: bool
    never_drop: bool
    shrink_order: int
    optional: bool


def layer_specs(budgets: "LayerBudgets | None" = None) -> list[LayerDef]:
    """九层的声明表（键、cap、min_chars、shrinkable、never_drop、shrink_order、optional）。

    这里只出「层定义」，不含 provider——provider 需要已解析的卡片 / 账本 /
    伏笔，由 `services/fiction/context_service.py` 在拿到数据后逐层绑定。
    """
    b = budgets or LayerBudgets()
    return [
        LayerDef(
            key=key,
            cap=cap,
            min_chars=_MIN.get(key, 0),
            shrinkable=key in _ORDER,
            never_drop=key in _NEVER_DROP,
            shrink_order=_ORDER.get(key, 0),
            optional=key == "recalled",
        )
        for key, cap in b.as_dict().items()
    ]


# ---- 角色卡五级降级（02 §2.3）----
# 每级保留的字段名；级号越小越省。1 级永不丢弃 name / identity / status / speech。
_TIERS: tuple[tuple[str, ...], ...] = (
    ("identity", "status", "speech"),
    ("personality",),
    ("appearance",),
    ("faction", "secrecy"),
    ("body",),
)
MAX_TIER = len(_TIERS)


@dataclass(frozen=True)
class CardDegradation:
    text: str
    tier: int
    trimmed: tuple[str, ...]  # 被裁掉的字段名


def character_card_text(card: EntityCard, tier: int, values: Mapping[str, str]) -> CardDegradation:
    """把一张角色卡按降级级号渲染成上下文行。

    `values` 是按游标折叠后的字段值（`fold_fields` 的产物）。自由正文
    （第 5 级）截 200 字——这是设计明文的唯一一处截断，被截即记入 trimmed。
    """
    tier = max(1, min(tier, MAX_TIER))
    lines = [card.name]
    keep: set[str] = set()
    for level in range(tier):
        keep.update(_TIERS[level])
    trimmed: list[str] = []
    for name in card.fields:
        if name not in keep:
            trimmed.append(name)
    # 字段级可见性：ai: never 的字段给 AI 不可见（与降级级号无关）
    visible = {name: v for name, v in values.items() if card.fields.get(name) is not None and card.fields[name].ai == "always"}
    trimmed.extend(sorted(n for n, f in card.fields.items() if f.ai != "always"))
    for name in ("identity", "status", "speech", "personality"):
        if name in keep and visible.get(name):
            lines.append(f"{name}: {visible[name]}")
    if "appearance" in keep and visible.get("appearance"):
        lines.append(f"appearance: {visible['appearance'].split('。')[0]}")
    for name in ("faction", "secrecy"):
        if name in keep and visible.get(name):
            lines.append(f"{name}: {visible[name]}")
    if "body" in keep and card.body:
        body = card.body.strip()
        clipped = body[:200]
        if clipped != body:
            trimmed.append("body")
        if clipped:
            lines.append(body_to_line(clipped))
    if card.notes:
        trimmed.append("notes")  # 作者研究笔记永不进上下文
    return CardDegradation("\n".join(lines), tier, tuple(sorted(set(trimmed))))


def body_to_line(body: str) -> str:
    return " ".join(body.split())


# ---- 可见性过滤（02 §2.6）----

Item = Fact | EntityCard
Verdict = str  # KEEP | KEEP_WITH_BAN | DROP


def visibility_filter(
    holder: str | None,
    view: KnowledgeView,
    present: Iterable[str],
    *,
    mode: str = "strict",
) -> Callable[[Item], Verdict]:
    """装配期执行的可见性判定（由 context_service 注入装配器）。

    - 事实：holder 的 known → keep；suspected → keep（标注未证实）；
      false_belief → keep_with_ban；unknown / author 档 / 他人私有认知 → drop。
    - 卡片：在场实体的卡 → keep；其余（不在场、未被钉选/关联）→ drop。
    - `holder is None`（场景未设视角）：**不做知识过滤**，一切 keep
      （界面须显示「未设防」；02 §5.1 / 验收 #22）。
    - `mode="annotated"`：他人的私有认知改为 keep_with_ban（默认 strict 关闭）。
    """
    present_set = set(present)
    if holder is None:
        return lambda _item: KEEP

    def _judge(item: Item) -> Verdict:
        if isinstance(item, EntityCard):
            return KEEP if item.id in present_set else DROP
        if item.scope == "author":
            return DROP
        if item.scope == "canon":
            return KEEP  # 在场实体的客观状态：叙述者需要连续性
        if item.holder != holder:
            return KEEP_WITH_BAN if mode == "annotated" else DROP
        state = view.state_of(item.id, holder)
        if state == "false_belief":
            return KEEP_WITH_BAN
        if state in ("known", "suspected", UNDEFINED):
            return KEEP
        return DROP  # unknown：不可表现知情

    return _judge


def text_chars(text: str) -> int:
    """装配器与层共用的字数口径（非空白字符数，剔除 HTML 注释）。"""
    return count_chars(text)


def field_values(card: EntityCard, cursor: tuple[int, int] | None) -> dict[str, str]:
    return fold_fields(card, cursor)[0]


def ai_visible_fields(card: EntityCard, values: Mapping[str, str]) -> dict[str, str]:
    """只取 `ai: always` 的字段值（`never` 的字段给 AI 不可见）。"""
    return {
        name: values[name]
        for name, f in card.fields.items()
        if f.ai == "always" and values.get(name)
    }
