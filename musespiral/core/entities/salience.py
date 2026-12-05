"""召回与排序（Tier C 02 §2.4：零 LLM）。

召回顺序「先确定性后语义」：钉选 → 结构位 → 直接命中 → 关联 → 递归命中
（最多 2 跳）。排序分是 Generative Agents 公式的确定性移植：衰减单位由
「沙盒小时」换成章距，importance 由模型打分换成手工星级。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from .model import EntityCard

__all__ = ["MAX_HOPS", "Recalled", "rank", "recall"]

MAX_HOPS = 2
# 结构位权重（02 §2.4）：主位 3、在场 2
WEIGHT_PRIMARY = 3.0
WEIGHT_PRESENT = 2.0


@dataclass(frozen=True)
class Recalled:
    entity_id: str
    reason: str  # focus | primary | present | detect | linked | recursive:<n>
    weight: float
    hops: int = 0  # 0 = 直接；>0 = 递归第几跳


def recall(
    cards: Iterable[EntityCard],
    mentions: Mapping[str, int],
    *,
    focus: Iterable[str] = (),
    primary: str | None = None,
    present: Iterable[str] = (),
    linked: Iterable[str] = (),
) -> tuple[list[Recalled], dict[str, str]]:
    """选出进入候选的实体与进入原因。

    返回 (按排名排序的候选, 实体 id → 进入原因)。`include: never` 在任何
    路径下都不入选；`dont` 只在钉选或关联路径入选；`track: false` 关闭
    命中检测但 `always` 仍生效。递归只沿**已入选卡**的正文走，最多
    `MAX_HOPS` 跳，`prevent_recursion` 卡的正文不触发递归，直接命中恒排在
    递归命中之前。
    """
    by_id = {c.id: c for c in cards}
    weight: dict[str, float] = {}
    reason: dict[str, str] = {}
    hops: dict[str, int] = {}

    def _admit(cid: str, why: str, w: float, hop: int = 0) -> None:
        card = by_id.get(cid)
        if card is None or card.include == "never":
            return
        if card.include == "dont" and why not in ("focus", "linked"):
            return
        if w > weight.get(cid, -1.0):
            weight[cid] = w
            reason[cid] = why
            hops[cid] = hop

    for cid in focus:
        _admit(cid, "focus", WEIGHT_PRIMARY)
    if primary:
        _admit(primary, "primary", WEIGHT_PRIMARY)
    for cid in present:
        _admit(cid, "present", WEIGHT_PRESENT)
    peak = max(mentions.values(), default=0)
    for cid, count in mentions.items():
        card = by_id.get(cid)
        if card is not None and not card.track:
            continue
        _admit(cid, "detect", count / peak if peak else 0.0)
    for cid in linked:
        _admit(cid, "linked", WEIGHT_PRESENT)

    # 递归命中：对「已入选卡的正文」做别名扫描（复用 AliasIndex）
    from .alias import AliasIndex, scan

    index = AliasIndex.build(
        c for c in by_id.values() if c.include != "never" and not c.prevent_recursion
    )
    # 递归只沿「已入选、且未关闭递归」的卡的正文走（prevent_recursion 的正文不触发）
    frontier = [cid for cid, hop in hops.items() if hop == 0 and not by_id[cid].prevent_recursion]
    seen = set(hops)
    for hop in range(1, MAX_HOPS + 1):
        text = "\n".join(by_id[c].body for c in frontier if c in by_id)
        found = scan(index, text).mentions
        frontier = [cid for cid in found if cid not in seen]
        for cid in frontier:
            _admit(cid, f"recursive:{hop}", 0.5 / hop, hop)
        seen.update(frontier)

    ranked = rank(
        [Recalled(e, reason[e], weight[e], hops[e]) for e in weight],
        chapter_index=0,
        last_mention_chapter={e: 0 for e in weight},
        importance={e: by_id[e].importance for e in weight},
    )
    return ranked, {e: reason[e] for e in weight}


def rank(
    candidates: Iterable[Recalled],
    *,
    chapter_index: int,
    last_mention_chapter: Mapping[str, int],
    importance: Mapping[str, int],
    weights: tuple[float, float, float] = (0.5, 0.3, 0.2),
) -> list[Recalled]:
    """score = w1·结构与命中权重 + w2·(importance/5) + w3·0.9^章距。

    直接命中（hops=0）恒排在递归命中之前；同分按实体 id 字典序（确定性）。
    """
    w1, w2, w3 = weights

    def _score(r: Recalled) -> float:
        gap = max(0, chapter_index - last_mention_chapter.get(r.entity_id, chapter_index))
        return (
            w1 * min(r.weight, WEIGHT_PRIMARY) / WEIGHT_PRIMARY
            + w2 * importance.get(r.entity_id, 3) / 5
            + w3 * (0.9**gap)
        )

    return sorted(candidates, key=lambda r: (r.hops, -_score(r), r.entity_id))
