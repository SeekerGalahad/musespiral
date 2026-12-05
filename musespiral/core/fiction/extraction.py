"""章后状态抽取：提案 schema 与确定性校验（Tier C 02 §三）。

**裁决 ③：模型只产提案，采纳是作者动作**——本模块只定义提案的内存形态
（`StateProposal`）、来源锚定与确定性校验（`validate_extraction`）；写路径
只有 `services/fiction/extract_service.py` 的采纳事务（唯一真值路径）。

确定性校验（02 §3.3，零 LLM）：
  - `quote` 必须是本章正文的**逐字子串**（来源锚定）→ 不符丢弃并记
    `UNANCHORED_QUOTE`；
  - `entity` 必须存在或在同批 `new_entities` 里；`at` 场景必须存在；
  - `entity_changes` 的实体必须在本章 `present` 或命中集合里（未出场的
    角色不写进记忆）；
  - 与当前状态冲突（`replace` 目标字段自抽取快照后已变）→ 标
    `conflict`（UI 红标、默认不勾选），不丢弃。

严格模式（`extraction_samples: 3`）的多数一致过滤由
`majority_consensus` 提供（一致键 = 种类 + 实体/标题 + 动作 + 取值）。
纯 dataclass + 纯函数，零 I/O、零 LLM。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Sequence

from ..entities.model import ENTITY_ID_RE, ENTITY_TYPES

__all__ = [
    "PROPOSAL_KINDS",
    "PROPOSAL_STATUSES",
    "UNANCHORED_QUOTE",
    "UNKNOWN_ENTITY",
    "UNKNOWN_SCENE",
    "ENTITY_NOT_PRESENT",
    "BAD_ENTRY",
    "BAD_SCHEMA",
    "ENTITY_CHANGE",
    "NEW_ENTITY",
    "KNOWLEDGE_EVENT",
    "HOOK_EVENT",
    "TIMELINE",
    "ProposalSource",
    "StateProposal",
    "ExtractionSnapshot",
    "majority_consensus",
    "new_proposal_id",
    "proposal_key",
    "validate_extraction",
]

# 提案种类（02 §3.4；merge/split 类破坏性操作 V1 不做）
ENTITY_CHANGE = "entity_change"
NEW_ENTITY = "new_entity"
KNOWLEDGE_EVENT = "knowledge_event"
HOOK_EVENT = "hook_event"
TIMELINE = "timeline"
PROPOSAL_KINDS: tuple[str, ...] = (ENTITY_CHANGE, NEW_ENTITY, KNOWLEDGE_EVENT, HOOK_EVENT, TIMELINE)
# 提案状态机（00 §3.3）：pending → applied | rejected | stale；applied → superseded
PROPOSAL_STATUSES: tuple[str, ...] = ("pending", "applied", "rejected", "stale", "superseded")

# 确定性校验丢弃 / 标记码（02 §3.3）
UNANCHORED_QUOTE = "UNANCHORED_QUOTE"  # quote 不是本章逐字子串
UNKNOWN_ENTITY = "UNKNOWN_ENTITY"      # 实体不存在且不在同批 new_entities
UNKNOWN_SCENE = "UNKNOWN_SCENE"        # at 场景不存在
ENTITY_NOT_PRESENT = "ENTITY_NOT_PRESENT"  # 未出场实体的 entity_changes
BAD_ENTRY = "BAD_ENTRY"                # 条目形状 / 枚举非法
BAD_SCHEMA = "BAD_SCHEMA"              # 顶层不可解析 / 非映射


@dataclass(frozen=True)
class ProposalSource:
    """来源锚：原句 + 所在场景 + 字节区间 + 所在节点正文哈希。"""

    scene: str
    start: int
    end: int
    quote: str
    text_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene": self.scene,
            "start": self.start,
            "end": self.end,
            "quote": self.quote,
            "text_hash": self.text_hash,
        }


@dataclass
class StateProposal:
    """一条章后抽取提案（`state/patches/<node>-<ts>.json` 的一项）。"""

    id: str
    kind: str
    node: str
    cursor: tuple[int, int]
    source: ProposalSource
    payload: dict[str, Any]
    base_state_hash: str
    confidence: float | None = None  # 严格模式 = 一致采样比例；默认模式 None
    status: str = "pending"
    created_by: str = "llm"
    applied_at: str | None = None
    conflict: bool = False  # replace 目标自快照后已变（UI 红标、默认不勾选）

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "node": self.node,
            "cursor": f"{self.cursor[0]}/{self.cursor[1]}",
            "source": self.source.to_dict(),
            "payload": dict(self.payload),
            "confidence": self.confidence,
            "base_state_hash": self.base_state_hash,
            "status": self.status,
            "created_by": self.created_by,
            "applied_at": self.applied_at,
            "conflict": self.conflict,
        }

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "StateProposal":
        cursor = _cursor_of(row.get("cursor")) or (0, 0)
        src = row.get("source") or {}
        source = ProposalSource(
            scene=str(src.get("scene") or ""),
            start=int(src.get("start") or 0),
            end=int(src.get("end") or 0),
            quote=str(src.get("quote") or ""),
            text_hash=str(src.get("text_hash") or ""),
        )
        return cls(
            id=str(row.get("id") or ""),
            kind=str(row.get("kind") or ""),
            node=str(row.get("node") or ""),
            cursor=cursor,
            source=source,
            payload=dict(row.get("payload") or {}),
            base_state_hash=str(row.get("base_state_hash") or ""),
            confidence=None if row.get("confidence") is None else float(row["confidence"]),
            status=str(row.get("status") or "pending"),
            created_by=str(row.get("created_by") or "llm"),
            applied_at=row.get("applied_at"),
            conflict=bool(row.get("conflict") or False),
        )


@dataclass(frozen=True)
class ExtractionSnapshot:
    """校验时的确定性快照（02 §3.1/§3.3）。

    `field_values` 是抽取请求里给模型看的字段值（按游标折叠）；
    `current_values` 是校验时的现值——`replace` 目标两者不一致即判
    `conflict`。缺省两表相同（无冲突）。
    """

    node: str
    present: frozenset[str] = frozenset()
    mentioned: frozenset[str] = frozenset()
    entity_ids: frozenset[str] = frozenset()
    scene_refs: frozenset[str] = frozenset()  # n000123/s03 形态
    known_hooks: frozenset[str] = frozenset()
    field_values: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    current_values: Mapping[str, Mapping[str, str]] | None = None


def _cursor_of(value: Any) -> tuple[int, int] | None:
    from ..entities.progressions import parse_cursor

    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        return parse_cursor(value)
    return None


# ---- 提案 id：p_ + ULID（48bit 毫秒时间戳 + 80bit 随机，Crockford Base32）----

_ENCODING = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_proposal_id(now_ms: int | None = None) -> str:
    """`p_` + 26 字符 ULID（00 §3.2；单调性靠时间戳位，同毫秒靠随机位）。"""
    import secrets

    ts = int(now_ms if now_ms is not None else time.time() * 1000) & ((1 << 48) - 1)
    rand = secrets.randbits(80)
    raw = (ts << 80) | rand
    chars = []
    for shift in range(130 - 5, -1, -5):
        chars.append(_ENCODING[(raw >> shift) & 0x1F])
    return "p_" + "".join(chars)


def proposal_key(p: StateProposal) -> tuple[Any, ...]:
    """严格模式多数一致的同一性键（种类 + 实体/标题 + 动作 + 取值）。"""
    if p.kind == ENTITY_CHANGE:
        return (p.kind, p.payload.get("entity"), p.payload.get("field"), p.payload.get("mode"), p.payload.get("value"))
    if p.kind == NEW_ENTITY:
        return (p.kind, p.payload.get("name"))
    if p.kind == KNOWLEDGE_EVENT:
        return (p.kind, p.payload.get("fact"), tuple(p.payload.get("holders") or ()))
    if p.kind == HOOK_EVENT:
        return (p.kind, p.payload.get("hook") or p.payload.get("title"), p.payload.get("action"))
    return (p.kind, p.source.scene, p.payload.get("story_time"))


def majority_consensus(
    samples: Sequence[Iterable[StateProposal]], *, min_votes: int = 2, total: int | None = None
) -> list[StateProposal]:
    """严格模式：≥ min_votes 次采样一致的条目才入提案（Re3 的多数一致，
    只当过滤不当保证）；confidence = 票数 / 总采样数。"""
    denom = total if total is not None else len(samples)
    votes: dict[tuple[Any, ...], list[StateProposal]] = {}
    for sample in samples:
        seen: set[tuple[Any, ...]] = set()
        for p in sample:
            key = proposal_key(p)
            if key in seen:
                continue
            seen.add(key)
            votes.setdefault(key, []).append(p)
    out: list[StateProposal] = []
    for key, group in votes.items():
        n = len(group)
        if n >= min_votes:
            first = group[0]
            out.append(replace(first, confidence=round(n / denom, 4) if denom else None))
    out.sort(key=lambda p: (p.kind, p.id))
    return out


# ---- 确定性校验 ----


def _anchor(quote: str, chapter_text: str) -> tuple[int, int] | None:
    """quote 的逐字锚（来源锚定）：非空且是子串才返回 (start, end)。"""
    if not quote or len(quote) < 2:
        return None
    idx = chapter_text.find(quote)
    if idx < 0:
        return None
    return idx, idx + len(quote)


def _new_entity_ids(raw: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """同批 new_entities：显式 id 或 name → 条目（entity_changes 可引用）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in raw.get("new_entities") or ():
        if not isinstance(row, Mapping):
            continue
        eid = str(row.get("id") or "").strip()
        name = str(row.get("name") or "").strip()
        if eid and ENTITY_ID_RE.fullmatch(eid):
            out[eid] = dict(row)
        elif name:
            out.setdefault(name, dict(row))
    return out


def validate_extraction(
    raw: Any,
    chapter_text: str,
    snapshot: ExtractionSnapshot,
    *,
    base_state_hash: str = "",
    text_hash: str = "",
    created_by: str = "llm",
) -> tuple[list[StateProposal], list[dict[str, Any]]]:
    """抽取输出 → (提案清单, 问题清单)。不符项**逐条丢弃**并记码（02 §3.3）。

    `text_hash` = 所在节点正文哈希（采纳前的双陈旧检查② 用它对拍）。
    """
    issues: list[dict[str, Any]] = []
    if not isinstance(raw, Mapping):
        issues.append({"code": BAD_SCHEMA, "detail": "抽取输出顶层必须是映射"})
        return [], issues
    ids = new_proposal_id
    proposals: list[StateProposal] = []
    known = set(snapshot.entity_ids) | set(_new_entity_ids(raw))
    known_hooks = set(snapshot.known_hooks)

    def _drop(code: str, detail: str, entry: Mapping[str, Any]) -> None:
        issues.append({"code": code, "detail": detail, "entry": dict(entry)})

    def _source_of(entry: Mapping[str, Any]) -> ProposalSource | None:
        quote = str(entry.get("quote") or "")
        at = str(entry.get("at") or "")
        scene = at if (not snapshot.scene_refs or at in snapshot.scene_refs) else ""
        if at and not scene:
            return None  # at 场景不存在
        anchored = _anchor(quote, chapter_text)
        if anchored is None:
            return None  # quote 缺失或不是本章逐字子串
        start, end = anchored if anchored else (0, 0)
        fallback_scene = sorted(snapshot.scene_refs)[0] if snapshot.scene_refs else ""
        return ProposalSource(
            scene=scene or fallback_scene,
            start=start,
            end=end,
            quote=quote,
            text_hash=text_hash,
        )

    for entry in raw.get("entity_changes") or ():
        if not isinstance(entry, Mapping):
            _drop(BAD_ENTRY, "entity_changes 条目必须是映射", {"entry": entry})
            continue
        entity = str(entry.get("entity") or "")
        if entity not in known:
            _drop(UNKNOWN_ENTITY, f"实体不存在且不在同批 new_entities: {entity!r}", entry)
            continue
        if entity not in snapshot.present and entity not in snapshot.mentioned:
            _drop(ENTITY_NOT_PRESENT, f"实体未在本章出场（present/命中集合之外）: {entity!r}", entry)
            continue
        source = _source_of(entry)
        if source is None:
            if str(entry.get("at") or "") not in snapshot.scene_refs and snapshot.scene_refs:
                _drop(UNKNOWN_SCENE, f"at 场景不存在: {entry.get('at')!r}", entry)
            else:
                _drop(UNANCHORED_QUOTE, "quote 不是本章正文的逐字子串", entry)
            continue
        mode = str(entry.get("mode") or "addition")
        if mode not in ("replace", "addition"):
            _drop(BAD_ENTRY, f"mode 只能是 replace/addition: {mode!r}", entry)
            continue
        fid = str(entry.get("field") or "")
        if not fid:
            _drop(BAD_ENTRY, "entity_change 缺少 field", entry)
            continue
        conflict = False
        if mode == "replace":
            seen = (snapshot.field_values.get(entity) or {}).get(fid)
            current = (snapshot.current_values or snapshot.field_values).get(entity, {}).get(fid)
            if seen is not None and current is not None and seen != current:
                conflict = True  # replace 目标自抽取快照后已变 → 红标、默认不勾选
        proposals.append(
            StateProposal(
                id=ids(),
                kind=ENTITY_CHANGE,
                node=snapshot.node,
                cursor=_cursor_of(entry.get("at")) or (0, 0),
                source=source,
                payload={
                    "entity": entity,
                    "field": fid,
                    "mode": mode,
                    "value": str(entry.get("value") or ""),
                },
                base_state_hash=base_state_hash,
                conflict=conflict,
                created_by=created_by,
            )
        )

    for entry in raw.get("new_entities") or ():
        if not isinstance(entry, Mapping):
            _drop(BAD_ENTRY, "new_entities 条目必须是映射", {"entry": entry})
            continue
        ctype = str(entry.get("type") or "character")
        name = str(entry.get("name") or "").strip()
        if ctype not in ENTITY_TYPES:
            _drop(BAD_ENTRY, f"未知实体类型: {ctype!r}", entry)
            continue
        if not name:
            _drop(BAD_ENTRY, "new_entity 缺少 name", entry)
            continue
        proposals.append(
            StateProposal(
                id=ids(),
                kind=NEW_ENTITY,
                node=snapshot.node,
                cursor=_cursor_of(entry.get("at")) or (0, 0),
                source=ProposalSource(scene="", start=0, end=0, quote="", text_hash=text_hash),
                payload={
                    "id": str(entry.get("id") or ""),
                    "type": ctype,
                    "name": name,
                    "aliases": [str(a) for a in entry.get("aliases") or ()],
                    "identity": str(entry.get("identity") or ""),
                },
                base_state_hash=base_state_hash,
                created_by=created_by,
            )
        )

    for entry in raw.get("knowledge_events") or ():
        if not isinstance(entry, Mapping):
            _drop(BAD_ENTRY, "knowledge_events 条目必须是映射", {"entry": entry})
            continue
        kind = str(entry.get("kind") or "learn")
        if kind not in ("reveal", "learn", "forget", "belief_change"):
            _drop(BAD_ENTRY, f"未知知识事件种类: {kind!r}", entry)
            continue
        subject = str(entry.get("subject") or "")
        if subject and subject not in known:
            _drop(UNKNOWN_ENTITY, f"事实主体不存在且不在同批 new_entities: {subject!r}", entry)
            continue
        holders = tuple(str(h) for h in entry.get("holders") or () if str(h))
        unknown_holders = [h for h in holders if h not in known]
        if unknown_holders:
            _drop(UNKNOWN_ENTITY, f"持有人不存在且不在同批 new_entities: {unknown_holders}", entry)
            continue
        source = _source_of(entry)
        if source is None:
            if str(entry.get("at") or "") not in snapshot.scene_refs and snapshot.scene_refs:
                _drop(UNKNOWN_SCENE, f"at 场景不存在: {entry.get('at')!r}", entry)
            else:
                _drop(UNANCHORED_QUOTE, "quote 不是本章正文的逐字子串", entry)
            continue
        proposals.append(
            StateProposal(
                id=ids(),
                kind=KNOWLEDGE_EVENT,
                node=snapshot.node,
                cursor=_cursor_of(entry.get("at")) or (0, 0),
                source=source,
                payload={
                    "kind": kind,
                    "fact": str(entry.get("fact") or ""),
                    "subject": subject,
                    "holders": list(holders),
                },
                base_state_hash=base_state_hash,
                created_by=created_by,
            )
        )

    for entry in raw.get("hook_events") or ():
        if not isinstance(entry, Mapping):
            _drop(BAD_ENTRY, "hook_events 条目必须是映射", {"entry": entry})
            continue
        is_new = bool(entry.get("new"))
        action = str(entry.get("action") or "")
        hid = str(entry.get("hook") or "")
        if is_new:
            if action != "plant":
                _drop(BAD_ENTRY, "新伏笔的动作只能是 plant", entry)
                continue
            if not str(entry.get("title") or "").strip():
                _drop(BAD_ENTRY, "新伏笔缺少 title", entry)
                continue
        else:
            if hid not in known_hooks:
                _drop(BAD_ENTRY, f"伏笔不存在: {hid!r}", entry)
                continue
            if action not in ("advance", "reinforce", "payoff"):
                _drop(BAD_ENTRY, f"既有伏笔的动作只能是 advance/reinforce/payoff: {action!r}", entry)
                continue
        source = _source_of(entry)
        if source is None:
            if str(entry.get("at") or "") not in snapshot.scene_refs and snapshot.scene_refs:
                _drop(UNKNOWN_SCENE, f"at 场景不存在: {entry.get('at')!r}", entry)
            else:
                _drop(UNANCHORED_QUOTE, "quote 不是本章正文的逐字子串", entry)
            continue
        try:
            priority = int(entry.get("priority", 2))
        except (TypeError, ValueError):
            priority = 2
        proposals.append(
            StateProposal(
                id=ids(),
                kind=HOOK_EVENT,
                node=snapshot.node,
                cursor=_cursor_of(entry.get("at")) or (0, 0),
                source=source,
                payload={
                    "new": is_new,
                    "hook": hid,
                    "action": action,
                    "title": str(entry.get("title") or ""),
                    "summary": str(entry.get("summary") or ""),
                    "priority": min(max(priority, 1), 3),
                    "linked_entities": [str(x) for x in entry.get("linked_entities") or () if str(x) in known],
                },
                base_state_hash=base_state_hash,
                created_by=created_by,
            )
        )

    for entry in raw.get("timeline") or ():
        if not isinstance(entry, Mapping):
            _drop(BAD_ENTRY, "timeline 条目必须是映射", {"entry": entry})
            continue
        at = str(entry.get("at") or "")
        if snapshot.scene_refs and at not in snapshot.scene_refs:
            _drop(UNKNOWN_SCENE, f"at 场景不存在: {at!r}", entry)
            continue
        proposals.append(
            StateProposal(
                id=ids(),
                kind=TIMELINE,
                node=snapshot.node,
                cursor=_cursor_of(at) or (0, 0),
                source=ProposalSource(
                    scene=at,
                    start=0,
                    end=0,
                    quote="",
                    text_hash=text_hash,
                ),
                payload={"story_time": str(entry.get("story_time") or "")},
                base_state_hash=base_state_hash,
                created_by=created_by,
            )
        )

    proposals.sort(key=lambda p: (p.kind, p.id))
    return proposals, issues
