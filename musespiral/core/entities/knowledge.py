"""知识作用域（Tier C 02 §1.3：纯函数、零 LLM）。

三档作用域 × 四态认知的追加日志折叠：`fold(events, at)` 得到「截至某场，
谁知道什么」——每次现算、不缓存（时点必填，缓存会让「谁在第几章知道
什么」失真）。本模块不解释「视角」：`actionable_known(view, holder, at)`
回答的是「某持有者在某时点可据以行动的知识」，由调用方决定持有者是谁。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

__all__ = [
    "SCOPES",
    "STATES",
    "UNDEFINED",
    "Fact",
    "KnowledgeEvent",
    "KnowledgeView",
    "actionable_known",
    "fold",
    "known_by",
    "reader_knows",
]

Cursor = tuple[int, int]  # (章下标, 场下标)，0 基

SCOPES: tuple[str, ...] = ("author", "canon", "character")
STATES: tuple[str, ...] = ("known", "suspected", "false_belief", "unknown")
EVENT_KINDS: tuple[str, ...] = ("reveal", "learn", "forget", "belief_change")
UNDEFINED = "undefined"


@dataclass(frozen=True)
class Fact:
    id: str
    subject: str
    predicate: str
    value: str
    scope: str  # author | canon | character
    holder: str | None  # character 档必填
    effective_from: Cursor
    effective_to: Cursor | None = None
    source_event: str | None = None
    confidence: float = 1.0


@dataclass(frozen=True)
class KnowledgeEvent:
    """追加到 state/knowledge.jsonl 的一行。"""

    id: str
    kind: str  # reveal | learn | forget | belief_change
    fact_id: str
    holder: str | None
    at: Cursor
    scene_ref: str
    quote: str
    text_hash: str
    created_by: str  # author | llm


@dataclass(frozen=True)
class KnowledgeView:
    """`fold` 的读模型：事实表 + (fact_id, holder) → state 的最新态。"""

    facts: Mapping[str, Fact] = field(default_factory=dict)
    states: Mapping[tuple[str, str], str] = field(default_factory=dict)

    def state_of(self, fact_id: str, holder: str | None) -> str:
        """某持有者对某事实的认知态；未记录返回 UNDEFINED（未定义 ≠ 不知道）。"""
        return self.states.get((fact_id, holder or ""), UNDEFINED)

    def visible_to(self, fact_id: str, holder: str | None) -> bool:
        """事实在该持有者面前是否可见（author 档对任何持有者都不可见）。"""
        fact = self.facts.get(fact_id)
        if fact is None:
            return False
        if fact.scope == "author":
            return False
        if fact.scope == "canon":
            return True
        return fact.holder == holder


def fold(events: Iterable[KnowledgeEvent], at: Cursor, facts: Iterable[Fact] = ()) -> KnowledgeView:
    """按游标折叠日志（`at` 之后的事件不参与）→ 截至该场的知识与认知态。"""
    fact_table: dict[str, Fact] = {f.id: f for f in facts}
    states: dict[tuple[str, str], str] = {}
    for ev in sorted((e for e in events if e.at <= at), key=lambda e: (e.at, e.id)):
        if ev.fact_id not in fact_table:
            continue
        key = (ev.fact_id, ev.holder or "")
        if ev.kind == "forget":
            states.pop(key, None)
            continue
        states[key] = {
            "reveal": "known",
            "learn": "known",
            "belief_change": "false_belief",
        }[ev.kind]
    # canon 事实对任何持有者都是「可知」的客观状态
    for fid, fact in fact_table.items():
        if fact.scope == "canon" and fact.effective_from <= at:
            states.setdefault((fid, ""), "known")
    return KnowledgeView(facts=fact_table, states=states)


def known_by(view: KnowledgeView, fact_id: str, at: Cursor) -> frozenset[str]:
    """截至 `at` 确实知道该事实的持有者集合（author 档无人可知）。"""
    fact = view.facts.get(fact_id)
    if fact is None or fact.scope == "author":
        return frozenset()
    if fact.effective_from > at or (fact.effective_to is not None and fact.effective_to < at):
        return frozenset()
    return frozenset(
        holder
        for (fid, holder), state in view.states.items()
        if fid == fact_id and holder and state == "known"
    )


def actionable_known(
    view: KnowledgeView, holder: str | None, at: Cursor
) -> dict[str, list[str]]:
    """持有者在 `at` 可据以行动 / 只可试探 / 必须保持写错的事实 id。"""
    out: dict[str, list[str]] = {"actionable": [], "probe_only": [], "must_stay_wrong": []}
    for fid, fact in view.facts.items():
        if fact.effective_from > at or (fact.effective_to is not None and fact.effective_to < at):
            continue
        state = view.state_of(fid, holder)
        if fact.scope == "author":
            continue
        if fact.scope == "canon":
            if state == "known":
                out["actionable"].append(fid)
            continue
        if fact.holder != holder:
            continue  # 他人的私有认知视同秘密
        bucket = {
            "known": "actionable",
            "suspected": "probe_only",
            "false_belief": "must_stay_wrong",
        }.get(state)
        if bucket:
            out[bucket].append(fid)
    for ids in out.values():
        ids.sort()
    return out


def reader_knows(view: KnowledgeView, at: Cursor) -> frozenset[str]:
    """读者已披露：截至 `at` 的任一场景里被正文直接写出的 canon 事实。

    V1 读模型（供剧透线与拆书/预告扩展），不参与装配。「直接写出」的
    数据面 = 持有者为空、态为 known 的事件（叙述者陈述）。
    """
    return frozenset(
        fid
        for (fid, holder), state in view.states.items()
        if not holder
        and state == "known"
        and fid in view.facts
        and view.facts[fid].scope == "canon"
    )
