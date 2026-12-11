"""本场焦点 / 提案 Diff 的确定性投影（Tier C 02 §2.7 的读面增强，Wave B-1 §3.1）。

纯函数、零 I/O：`build_surfacing` 只折叠已读入内存的卡片 / 伏笔 / included /
excluded_secrets；`char_offset_to_line_no` 与 `build_proposal_diff` 是提案读面
的展示辅助。绝不触碰文件系统、网络、SQLite、subprocess。

**秘密零泄漏**是硬不变量：`pov_guard` 只复制被隔离的条数与持有人显示名，
任何 `fact.value` 都不进入返回结构（正文串在 JSON 响应中出现次数必须为 0）。
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..entities import EntityCard, fold_fields
from ..entities.progressions import parse_cursor
from .extraction import ENTITY_CHANGE, HOOK_EVENT, KNOWLEDGE_EVENT, NEW_ENTITY, StateProposal

__all__ = ["build_proposal_diff", "build_surfacing", "char_offset_to_line_no"]

_REASON_RANK = {"pov": 0, "present": 1, "focus": 2, "detect": 3}
_PROGRESSION_CAP = 60
_UNSET = "(无)"


def _reason_rank(reason: str) -> int:
    return 4 if reason.startswith("hook_ref") else _REASON_RANK.get(reason, 5)


def _latest_progression(card: EntityCard, cursor: tuple[int, int]) -> tuple[str | None, str | None]:
    """截至 cursor 的最后一条 progression → (摘要, 第N章显示)；无则 (None, None)。

    折叠口径与 `fold_fields` 一致（`at <= cursor` 才可见）；这里取最新一条
    增量本身（兼作「最近发生了什么」），不重复算字段现值。
    """
    best: tuple[tuple[int, int], Any] | None = None
    for prog in card.progressions:
        at = parse_cursor(prog.at)
        if at is not None and at <= cursor and (best is None or at > best[0]):
            best = (at, prog)
    if best is None:
        return None, None
    at, prog = best
    return f"{prog.field}: {prog.value}"[:_PROGRESSION_CAP], f"第{at[0] + 1}章"


def _entity_row(card: EntityCard, reason: str, cursor: tuple[int, int]) -> dict[str, Any]:
    identity = card.fields["identity"].value if "identity" in card.fields else ""
    latest, latest_at = _latest_progression(card, cursor)
    return {
        "id": card.id,
        "name": card.name or card.id,
        "type": card.type,
        "reason": reason,
        "identity": str(identity or ""),
        "latest_progression": latest,
        "latest_at": latest_at,
    }


def _hook_row(row: Mapping[str, Any]) -> dict[str, Any]:
    derived = str(row.get("derived") or "")
    target = row.get("planted_chapter_display")
    return {
        "id": str(row.get("id") or ""),
        "title": str(row.get("title") or row.get("id") or ""),
        "derived": derived,
        "priority": int(row.get("priority") or 2),
        "is_overdue": derived == "overdue",
        "planted_chapter_display": target if isinstance(target, int) else None,
        "linked_entities": tuple(str(e) for e in row.get("linked_entities") or ()),
    }


def build_surfacing(
    *,
    cards: Mapping[str, EntityCard],
    included: Sequence[Mapping[str, str]],
    cursor: tuple[int, int],
    pov: str | None,
    pov_source: str,
    excluded_secrets: Mapping[str, Any],
    hooks_rows: Sequence[Mapping[str, Any]],
    scene_entity_ids: set[str],
    max_entities: int = 8,
    max_hooks: int = 6,
) -> dict[str, Any]:
    """GET /api/book/context 的 surfacing 轻量摘要（纯函数，零秘密泄漏）。"""
    eligible = [
        r for r in included
        if r.get("id") in cards and cards[str(r["id"])].include != "never"
    ]
    eligible.sort(key=lambda r: (_reason_rank(str(r.get("reason") or "")), str(r.get("id") or "")))
    active_entities = [
        _entity_row(cards[str(r["id"])], str(r.get("reason") or ""), cursor)
        for r in eligible[: max(0, max_entities)]
    ]

    scene_ids = set(scene_entity_ids)
    candidates: list[dict[str, Any]] = []
    overdue_total = 0
    for row in hooks_rows:
        derived = str(row.get("derived") or "")
        if derived == "overdue":
            overdue_total += 1
        linked = {str(e) for e in row.get("linked_entities") or ()}
        if str(row.get("status") or "open") != "open" or not (linked & scene_ids or derived == "overdue"):
            continue
        candidates.append(_hook_row(row))
    candidates.sort(key=lambda r: (not r["is_overdue"], r["priority"], r["id"]))
    active_hooks = candidates[: max(0, max_hooks)]

    holders = [
        (cards[h].name or h) if h in cards else h
        for h in (str(x) for x in (excluded_secrets.get("holders") or ()) if x)
    ]
    pov_name: str | None = pov
    if pov is not None and pov in cards:
        pov_name = cards[pov].name or pov
    pov_guard = {
        "protected": pov is not None,
        "pov_id": pov,
        "pov_name": pov_name,
        "source": pov_source,
        "excluded_count": int(excluded_secrets.get("count") or 0),
        "excluded_holders": holders,
    }
    return {
        "active_entities": active_entities,
        "total_included": len(eligible),
        "active_hooks": active_hooks,
        "overdue_total": overdue_total,
        "pov_guard": pov_guard,
    }


def char_offset_to_line_no(text: str, start: int) -> int | None:
    """字符偏移 → 1 基行号；越界（<0 或 > len）回 None。"""
    if start < 0 or start > len(text):
        return None
    return text.count("\n", 0, start) + 1


def build_proposal_diff(
    proposal: StateProposal,
    *,
    cards: Mapping[str, EntityCard],
    cursor: tuple[int, int],
) -> dict[str, Any]:
    """单条提案的对照预览：{field_label, before, after, op}。"""
    payload = proposal.payload
    if proposal.kind == ENTITY_CHANGE:
        field = str(payload.get("field") or "")
        card = cards.get(str(payload.get("entity") or ""))
        before = fold_fields(card, cursor)[0].get(field) if card is not None else ""
        return {"field_label": field, "before": before or _UNSET,
                "after": str(payload.get("value") or ""), "op": str(payload.get("mode") or "")}
    if proposal.kind == NEW_ENTITY:
        identity = str(payload.get("identity") or "")
        name = str(payload.get("name") or "")
        after = f"{name}（{identity}）" if identity else name
        return {"field_label": "新建实体", "before": "(新建实体)", "after": after, "op": "create"}
    if proposal.kind == KNOWLEDGE_EVENT:
        holders = "、".join(str(h) for h in payload.get("holders") or ())
        kind = str(payload.get("kind") or "")
        after = f"{holders} {kind}: {str(payload.get('fact') or '')}".strip()
        return {"field_label": "知识账本", "before": "(未入账)", "after": after, "op": kind}
    if proposal.kind == HOOK_EVENT:
        action = str(payload.get("action") or "")
        title = str(payload.get("title") or payload.get("hook") or "")
        before = "(新伏笔)" if payload.get("new") else "(既有伏笔)"
        return {"field_label": "伏笔", "before": before, "after": f"{action}: {title}", "op": action}
    return {"field_label": "时间线", "before": _UNSET,
            "after": str(payload.get("story_time") or ""), "op": "append"}
