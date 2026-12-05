"""实体卡模型（Tier C 02 §1.1 / §1.4；跨场景 Core 原语）。

卡片落盘为 Markdown + YAML 头；类型固定七种（分类靠标签——避免类型蔓延
让装配规则无法穷举）。本模块只做类型与「卡片 ↔ 文本」双向转换，零 I/O
（读写由 service 层完成）。本包不得出现小说专属标识符，领域旗标一律经
通用的 `extra` 字典承载（词表门见 tests/test_architecture.py 的 D1 边界锁）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping

__all__ = [
    "AI_STATES",
    "CardField",
    "ENTITY_ID_RE",
    "ENTITY_TYPES",
    "EntityCard",
    "FIELD_TYPES",
    "INCLUDE_STATES",
    "PROGRESSION_MODES",
    "Progression",
    "card_from_yaml",
    "card_to_yaml",
    "dump_card",
    "load_card",
]

# 实体 id：裸 id，类型不进 id（00 §3.2）
ENTITY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,39}$")
ENTITY_TYPES: tuple[str, ...] = (
    "character",
    "location",
    "object",
    "faction",
    "lore",
    "subplot",
    "other",
)
FIELD_TYPES: tuple[str, ...] = ("line", "text", "enum", "ref")
# 字段级可见性
AI_STATES: tuple[str, ...] = ("always", "never")
# 进入上下文的四态（02 §2.1）
INCLUDE_STATES: tuple[str, ...] = ("always", "detect", "dont", "never")
# Progressions：replace 覆盖 / addition 追加一句（02 §1.4）
PROGRESSION_MODES: tuple[str, ...] = ("replace", "addition")

# 头部具名键（其余键收进 extra，round-trip 不丢）
_HEAD_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "type",
        "name",
        "aliases",
        "case_sensitive",
        "exclusions",
        "include",
        "track",
        "importance",
        "prevent_recursion",
        "labels",
        "lock_words",
        "notes",
        "fields",
        "progressions",
        "portraits",
        "revision",
    }
)


@dataclass(frozen=True)
class CardField:
    """字段模板：四种类型 line | text | enum | ref + 字段级 `ai: always | never`。"""

    type: str = "text"
    ai: str = "always"
    value: str = ""
    values: tuple[str, ...] = ()  # enum 候选


@dataclass(frozen=True)
class Progression:
    """字段增量的时间维：`at` 为 0 基游标「章下标/场下标」。"""

    at: str
    scene: str
    field: str
    mode: str
    value: str


@dataclass(frozen=True)
class EntityCard:
    """实体卡（不可变）。`notes` 是作者研究笔记，永不进上下文。"""

    id: str
    type: str = "other"
    name: str = ""
    aliases: tuple[str, ...] = ()
    case_sensitive: bool = False
    exclusions: tuple[str, ...] = ()
    include: str = "detect"
    track: bool = True
    importance: int = 3
    prevent_recursion: bool = False
    labels: tuple[str, ...] = ()
    lock_words: tuple[str, ...] = ()
    notes: str = ""
    fields: Mapping[str, CardField] = field(default_factory=dict)
    progressions: tuple[Progression, ...] = ()
    portraits: tuple[Mapping[str, Any], ...] = ()
    revision: int = 0
    # 领域旗标（如「可否持有视角」）的通用承载：core 不解释含义
    extra: Mapping[str, Any] = field(default_factory=dict)
    body: str = ""  # 自由正文（AI 可见的补充描述）


# ---- YAML 双向 ----


def _str_list(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(x) for x in value)
    if value is None or value == "":
        return ()
    return (str(value),)


def _field_from(row: Any, name: str) -> CardField:
    if not isinstance(row, dict):
        return CardField(value="" if row is None else str(row))
    ftype = str(row.get("type") or "text")
    if ftype not in FIELD_TYPES:
        raise ValueError(f"字段 {name}: 未知类型 {ftype!r}")
    values = _str_list(row.get("values"))
    if ftype == "enum" and not values:
        raise ValueError(f"字段 {name}: enum 须给出 values")
    ai = str(row.get("ai") or "always")
    if ai not in AI_STATES:
        raise ValueError(f"字段 {name}: 未知 ai 取值 {ai!r}")
    return CardField(type=ftype, ai=ai, value=str(row.get("value") or ""), values=values)


def _progressions_from(rows: Any) -> tuple[Progression, ...]:
    if rows is None:
        return ()
    if not isinstance(rows, list):
        raise ValueError("progressions 须为列表")
    out: list[Progression] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("progression 条目须为映射")
        mode = str(row.get("mode") or "replace")
        if mode not in PROGRESSION_MODES:
            raise ValueError(f"progression 模式未知: {mode!r}")
        out.append(
            Progression(
                at=str(row.get("at") or ""),
                scene=str(row.get("scene") or ""),
                field=str(row.get("field") or ""),
                mode=mode,
                value=str(row.get("value") or ""),
            )
        )
    return tuple(out)


def card_from_yaml(data: Mapping[str, Any]) -> EntityCard:
    """YAML 头映射 → EntityCard（未知头键收进 extra；形状错抛 ValueError）。"""
    if not isinstance(data, dict):
        raise ValueError("卡片头不是映射")
    cid = str(data.get("id") or "")
    if not ENTITY_ID_RE.fullmatch(cid):
        raise ValueError(f"非法实体 id（^[a-z0-9][a-z0-9_]{{0,39}}$）: {cid!r}")
    ctype = str(data.get("type") or "other")
    if ctype not in ENTITY_TYPES:
        raise ValueError(f"未知实体类型: {ctype!r}")
    include = str(data.get("include") or "detect")
    if include not in INCLUDE_STATES:
        raise ValueError(f"未知 include 取值: {include!r}")
    importance_raw = data.get("importance", 3)
    try:
        importance = int(importance_raw)
    except (TypeError, ValueError):
        raise ValueError(f"importance 须为 1–5 的整数: {importance_raw!r}") from None
    if not 1 <= importance <= 5:
        raise ValueError(f"importance 须为 1–5 的整数: {importance_raw!r}")
    fields_raw = data.get("fields") or {}
    if not isinstance(fields_raw, dict):
        raise ValueError("fields 须为映射")
    fields = {str(k): _field_from(v, str(k)) for k, v in fields_raw.items()}
    portraits_raw = data.get("portraits") or []
    if not isinstance(portraits_raw, list):
        raise ValueError("portraits 须为列表")
    try:
        revision = int(data.get("revision") or 0)
    except (TypeError, ValueError):
        raise ValueError("revision 须为整数") from None
    return EntityCard(
        id=cid,
        type=ctype,
        name=str(data.get("name") or cid),
        aliases=_str_list(data.get("aliases")),
        case_sensitive=bool(data.get("case_sensitive") or False),
        exclusions=_str_list(data.get("exclusions")),
        include=include,
        track=data.get("track", True) is not False,
        importance=importance,
        prevent_recursion=bool(data.get("prevent_recursion") or False),
        labels=_str_list(data.get("labels")),
        lock_words=_str_list(data.get("lock_words")),
        notes=str(data.get("notes") or ""),
        fields=fields,
        progressions=_progressions_from(data.get("progressions")),
        portraits=tuple(r for r in portraits_raw if isinstance(r, Mapping)),
        revision=revision,
        extra={str(k): v for k, v in data.items() if k not in _HEAD_KEYS},
    )


def card_to_yaml(card: EntityCard) -> dict[str, Any]:
    """EntityCard → YAML 头映射（具名键全量写出；extra 键回写，round-trip 稳定）。"""
    head: dict[str, Any] = {
        "id": card.id,
        "type": card.type,
        "name": card.name,
        "aliases": list(card.aliases),
        "case_sensitive": card.case_sensitive,
        "exclusions": list(card.exclusions),
        "include": card.include,
        "track": card.track,
        "importance": card.importance,
        "prevent_recursion": card.prevent_recursion,
        "labels": list(card.labels),
        "lock_words": list(card.lock_words),
        "notes": card.notes,
        "fields": {
            name: {
                "type": f.type,
                **({"values": list(f.values)} if f.values else {}),
                "ai": f.ai,
                "value": f.value,
            }
            for name, f in card.fields.items()
        },
        "progressions": [
            {
                "at": p.at,
                "scene": p.scene,
                "field": p.field,
                "mode": p.mode,
                "value": p.value,
            }
            for p in card.progressions
        ],
        "portraits": [dict(p) for p in card.portraits],
        "revision": card.revision,
    }
    head.update(card.extra)
    return head


def dump_card(card: EntityCard) -> str:
    """EntityCard → 卡片文本（YAML 头 + 自由正文）。"""
    import yaml

    head = yaml.safe_dump(card_to_yaml(card), allow_unicode=True, sort_keys=False)
    body = card.body.strip("\n")
    body_part = "\n" + body if body else ""
    return f"---\n{head}---\n{body_part}"


def load_card(text: str) -> EntityCard:
    """卡片文本 → EntityCard（无头文件按 ({}, 全文) 容忍；头形状错 ValueError）。"""
    import yaml

    if not text.startswith("---\n"):
        return EntityCard(id="", body=text)
    lines = text.split("\n")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("卡片 YAML 头未闭合")
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ValueError(f"卡片 YAML 头解析失败: {exc}") from None
    card = card_from_yaml(data if isinstance(data, dict) else {})
    return EntityCard(**{**card.__dict__, "body": "\n".join(lines[end + 1 :]).strip("\n")})
