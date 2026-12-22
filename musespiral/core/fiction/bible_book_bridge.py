"""Story Bible ↔ 素材库差异对比（出口 A）与 `#book` 写作台桥接（出口 D）L2 纯内核。

设计正典：《musespiral-出口A增量更新与直通写作台详细设计-2026-12-15》§二。
全模块零 I/O、零网络、零 LLM、仅 stdlib + 既有 L2 纯模型（`core/entities`、`core/fiction/hooks`）：
- 出口 A：`diff_material_projection` 输出语义字段级前后对比（供前端差异抽屉逐卡决策）；
- 出口 D：`codex_type_for_bible_card`、`sanitize_codex_id`、`resolve_codex_id`、
  `project_bible_card_to_entity`（`skeleton` 骨架借鉴防串戏 vs `full` 完整设定）、
  `project_bible_hook_to_record`（落为 `planned` 态零误报 + `origin/source_uri` 幂等溯源）。
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ..entities.model import CardField, ENTITY_ID_RE, EntityCard
from .hooks import HookRecord

__all__ = [
    "IMPORT_MODES",
    "MAX_HOOKS_PER_IMPORT",
    "bible_hooks_list",
    "codex_type_for_bible_card",
    "diff_material_projection",
    "project_bible_card_to_entity",
    "project_bible_hook_to_record",
    "resolve_codex_id",
    "sanitize_codex_id",
]

IMPORT_MODES: tuple[str, ...] = ("skeleton", "full")
MAX_HOOKS_PER_IMPORT = 100

_NON_ID_RE = re.compile(r"[^a-z0-9_]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")

_WORLD_CATEGORY_TO_CODEX: dict[str, str] = {
    "locations": "location",
    "factions": "faction",
    "items_and_cheats": "object",
    "power_system": "lore",
    "world_rules": "lore",
}

_MATERIAL_DIFF_FIELDS: tuple[tuple[str, str], ...] = (
    ("title", "名称"),
    ("role", "角色定位"),
    ("appearance", "外貌特征"),
    ("personality", "性格特征"),
    ("speech_style", "语言风格"),
    ("relations", "人物关系"),
    ("summary", "核心摘要"),
    ("text", "素材正文"),
)


def _str(val: Any) -> str:
    return str(val or "").strip()


def _short_sha(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _format_relations(raw: Any) -> str:
    if not isinstance(raw, list):
        return _str(raw)
    parts: list[str] = []
    for item in raw:
        if isinstance(item, Mapping):
            target = _str(item.get("to") or item.get("target_name") or item.get("target"))
            rel = _str(item.get("relation") or item.get("trajectory") or item.get("kind"))
            if target:
                parts.append(f"{target}（{rel}）" if rel else target)
        elif _str(item):
            parts.append(_str(item))
    return "；".join(parts)


def _extract_material_field(row: Mapping[str, Any], field: str) -> str:
    payload = row.get("payload") if isinstance(row.get("payload"), Mapping) else {}
    meta = payload.get("meta") if isinstance(payload.get("meta"), Mapping) else {}
    if field == "title":
        return _str(row.get("title"))
    if field == "text":
        return _str(payload.get("text"))
    if field == "relations":
        return _format_relations(meta.get("relations"))
    val = meta.get(field)
    if isinstance(val, list):
        return "；".join(_str(x) for x in val if _str(x))
    return _str(val)


def diff_material_projection(
    existing_row: Mapping[str, Any],
    candidate_row: Mapping[str, Any],
) -> list[dict[str, str]]:
    """比较素材库现存快照与最新投影行 → 语义字段级变更列表（仅返回有变化的字段）。"""
    diffs: list[dict[str, str]] = []
    for field, label in _MATERIAL_DIFF_FIELDS:
        before = _extract_material_field(existing_row, field)
        after = _extract_material_field(candidate_row, field)
        if before != after:
            diffs.append({
                "field": field,
                "label": label,
                "before": before[:400],
                "after": after[:400],
            })
    return diffs


# ── 出口 D：Story Bible → Codex EntityCard ────────────────────────────────


def codex_type_for_bible_card(sub_type: str, card: Mapping[str, Any]) -> str | None:
    """Story Bible 卡片 → Codex 7 类之一（``craft_element`` / ``hook_ledger`` 返回 None）。"""
    st = _str(sub_type).lower()
    if st == "character":
        return "character"
    if st == "plotline":
        return "subplot"
    if st == "world_lore":
        cat = _str(card.get("category")).lower()
        return _WORLD_CATEGORY_TO_CODEX.get(cat, "lore")
    return None


def sanitize_codex_id(sub_type: str, item_id: str) -> str:
    """将任意 Story Bible item_id 确定性归一化为合法 Codex id（``^[a-z0-9][a-z0-9_]{0,39}$``）。"""
    raw = _str(item_id)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", _NON_ID_RE.sub("_", raw.lower())).strip("_")
    digest = hashlib.sha1(f"{sub_type}:{raw}".encode("utf-8")).hexdigest()[:8]
    if not cleaned or not cleaned[0].isalnum():
        prefix = _NON_ID_RE.sub("", _str(sub_type).lower())[:4] or "sb"
        cleaned = f"sb_{prefix}_{digest}"
    if len(cleaned) > 40:
        cleaned = f"{cleaned[:31].rstrip('_')}_{digest}"
    if not ENTITY_ID_RE.fullmatch(cleaned):
        cleaned = f"sb_{digest}"
    return cleaned


def resolve_codex_id(
    base_id: str,
    source_uri: str,
    existing_cards: Sequence[EntityCard],
) -> tuple[str, str, str]:
    """解析目标 Codex id → ``(target_id, relation, renamed_from)``。

    - 同源卡已存在（``card.extra.get("source_uri") == source_uri``）：复用其现有 ``id``，
      ``relation = "same_source"``；
    - 异源碰撞（目标书已有作者手建同 id 卡）：顺延 ``<base>_sb2`` / ``_sb3``…，
      ``relation = "rename_create"``，绝不覆盖作者手建设定；
    - 空闲：直接用 ``base_id``，``relation = "create"``。
    """
    for card in existing_cards:
        if _str(card.extra.get("source_uri")) == source_uri:
            return card.id, "same_source", ""
    occupied = {card.id for card in existing_cards}
    if base_id not in occupied:
        return base_id, "create", ""
    for seq in range(2, 100):
        suffix = f"_sb{seq}"
        candidate = f"{base_id[: 40 - len(suffix)].rstrip('_')}{suffix}"
        if candidate not in occupied and ENTITY_ID_RE.fullmatch(candidate):
            return candidate, "rename_create", base_id
    fallback = f"sb_{hashlib.sha1(source_uri.encode('utf-8')).hexdigest()[:10]}"
    return fallback, "rename_create", base_id


def _notes_from_bible_card(
    card: Mapping[str, Any],
    *,
    book_title: str,
    mode: str,
) -> str:
    """构造作者参考笔记（`EntityCard.notes` 永不进 AI 上下文，天然防串戏）。"""
    lines: list[str] = [f"来源拆书：《{book_title or '未命名'}》（导入模式：{mode}）"]
    chapters = [c for c in (card.get("evidence_chapters") or []) if isinstance(c, int)]
    if chapters:
        span = f"第 {min(chapters)}–{max(chapters)} 章" if min(chapters) != max(chapters) else f"第 {chapters[0]} 章"
        lines.append(f"原著证据范围：{span}（共 {len(chapters)} 处）")
    if mode == "skeleton":
        for key, label in (
            ("summary", "原著摘要"),
            ("appearance", "原著外貌"),
            ("personality", "原著性格"),
            ("speech_style", "原著语言风格"),
            ("narrative_function", "原著叙事功能"),
        ):
            val = _str(card.get(key))
            if val:
                lines.append(f"{label}：{val}")
        rels = _format_relations(card.get("relations"))
        if rels:
            lines.append(f"原著关系：{rels}")
        progs = card.get("progressions") or []
        if isinstance(progs, list) and progs:
            prog_lines = []
            for p in progs[:12]:
                if isinstance(p, Mapping):
                    ch = _str(p.get("chapter_span") or p.get("chapters") or p.get("at") or p.get("stage"))
                    st = _str(p.get("state") or p.get("summary") or p.get("value") or p.get("change"))
                    if st:
                        prog_lines.append(f"- [{ch}] {st}" if ch else f"- {st}")
            if prog_lines:
                lines.append("原著阶段弧光：\n" + "\n".join(prog_lines))
    quotes = card.get("quotes") or []
    if isinstance(quotes, list) and quotes:
        q_lines = []
        for q in quotes[:6]:
            if isinstance(q, Mapping):
                qt = _str(q.get("text"))
                qc = q.get("chapter")
                if qt:
                    q_lines.append(f"- 第{qc}章：「{qt}」" if isinstance(qc, int) else f"- 「{qt}」")
            elif _str(q):
                q_lines.append(f"- 「{_str(q)}」")
        if q_lines:
            lines.append("原著逐字引证：\n" + "\n".join(q_lines))
    return "\n".join(lines).strip()


def _fields_and_body(
    sub_type: str,
    card: Mapping[str, Any],
    *,
    mode: str,
) -> tuple[dict[str, CardField], str]:
    """按 skeleton / full 模式构造 AI 可见的 `fields` 与 `body`。"""
    fields: dict[str, CardField] = {}
    body_parts: list[str] = []

    if sub_type == "character":
        role = _str(card.get("role"))
        if role:
            fields["role"] = CardField(type="line", ai="always", value=role)
        arch = _str(card.get("narrative_function") or card.get("importance"))
        if arch:
            fields["archetype"] = CardField(type="line", ai="always", value=arch)
        if mode == "full":
            for key in ("appearance", "personality", "speech_style"):
                val = _str(card.get(key))
                if val:
                    fields[key] = CardField(type="text", ai="always", value=val)
            rels = _format_relations(card.get("relations"))
            if rels:
                fields["relations"] = CardField(type="text", ai="always", value=rels)
            summary = _str(card.get("summary"))
            if summary:
                body_parts.append(summary)
    elif sub_type == "plotline":
        kind = "主线" if (_str(card.get("kind")).lower() == "main" or _str(card.get("id")) == "main") else "支线"
        fields["plot_kind"] = CardField(type="line", ai="always", value=kind)
        if mode == "full":
            summary = _str(card.get("summary"))
            if summary:
                body_parts.append(summary)
    elif sub_type == "world_lore":
        cat = _str(card.get("category"))
        if cat:
            fields["category"] = CardField(type="line", ai="always", value=cat)
        if mode == "full":
            summary = _str(card.get("summary") or card.get("rules"))
            if summary:
                body_parts.append(summary)
            entries = card.get("entries") or card.get("items") or []
            if isinstance(entries, list):
                for entry in entries[:20]:
                    if isinstance(entry, Mapping):
                        term = _str(entry.get("term") or entry.get("name"))
                        desc = _str(entry.get("summary") or entry.get("text") or entry.get("description"))
                        if term and desc:
                            body_parts.append(f"- {term}：{desc}")
                    elif _str(entry):
                        body_parts.append(f"- {_str(entry)}")
    return fields, "\n".join(body_parts).strip()


def project_bible_card_to_entity(
    card: Mapping[str, Any],
    *,
    sub_type: str,
    item_id: str,
    book_hash: str,
    book_title: str,
    mode: str = "skeleton",
    target_id: str = "",
) -> EntityCard | None:
    """Story Bible 设定卡 → `#book` `EntityCard`（不支持的类型如 craft_element 返回 None）。"""
    if mode not in IMPORT_MODES:
        raise ValueError(f"导入模式非法: {mode!r}（可选 {'/'.join(IMPORT_MODES)}）")
    ctype = codex_type_for_bible_card(sub_type, card)
    if ctype is None:
        return None
    cid = target_id or sanitize_codex_id(sub_type, item_id)
    name = _str(card.get("canonical") or card.get("name") or item_id)
    importance_str = _str(card.get("importance")).lower()
    is_main = sub_type == "plotline" and (_str(card.get("kind")).lower() == "main" or item_id == "main")
    include = "always" if (importance_str == "protagonist" or is_main) else "detect"
    importance_num = 5 if (importance_str == "protagonist" or is_main) else (4 if importance_str in ("major", "antagonist") else 3)

    labels: list[str] = ["story_bible"]
    if sub_type == "character" and importance_str:
        labels.append(importance_str)
    elif sub_type == "plotline":
        labels.append("main_plot" if is_main else "subplot")
    elif sub_type == "world_lore" and _str(card.get("category")):
        labels.append(_str(card.get("category")))

    raw_aliases = [
        _str(a) for a in (card.get("aliases") or [])
        if _str(a) and _str(a) != name
    ]
    aliases = tuple(raw_aliases[:6]) if mode == "full" else ()
    fields, body = _fields_and_body(sub_type, card, mode=mode)
    notes = _notes_from_bible_card(card, book_title=book_title, mode=mode)
    source_uri = f"bible://{book_hash}/{sub_type}/{item_id}"
    fingerprint = _short_sha({
        "mode": mode, "type": ctype, "name": name, "aliases": list(aliases),
        "fields": {k: v.value for k, v in fields.items()}, "body": body, "notes": notes,
    })
    return EntityCard(
        id=cid,
        type=ctype,
        name=name,
        aliases=aliases,
        include=include,
        track=True,
        importance=importance_num,
        labels=tuple(dict.fromkeys(labels)),
        notes=notes,
        fields=fields,
        progressions=(),  # 恒置空：原著章序不污染新书动态上下文
        extra={
            "origin": "story_bible",
            "source_uri": source_uri,
            "source_book": _str(book_title) or str(book_hash),
            "source_mode": mode,
            "source_sha256": fingerprint,
        },
        body=body,
    )


# ── 出口 D：Story Bible 伏笔 → `#book` HookRecord ─────────────────────────


def bible_hooks_list(
    hooks_card: Mapping[str, Any] | None = None,
    resolution: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """归一提取设定集中的规范伏笔列表（优先 Phase 2D/3 聚合后的 canonical hooks）。"""
    raw_list: list[Any] = []
    if isinstance(hooks_card, Mapping):
        for key in ("hooks", "major_hooks", "items"):
            if isinstance(hooks_card.get(key), list) and hooks_card[key]:
                raw_list = list(hooks_card[key])
                break
    if not raw_list and isinstance(resolution, Mapping) and isinstance(resolution.get("hooks"), list):
        raw_list = list(resolution["hooks"])
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, row in enumerate(raw_list, 1):
        if not isinstance(row, Mapping):
            continue
        src_id = _str(row.get("id") or row.get("local_id") or f"hook_{idx:03d}")
        title = _str(row.get("title") or row.get("summary") or row.get("text"))
        if not title or src_id in seen:
            continue
        seen.add(src_id)
        tier = _str(row.get("tier") or "minor").lower()
        if tier not in ("major", "minor"):
            tier = "minor"
        plant_ch = [c for c in (row.get("plant_chapters") or []) if isinstance(c, int)]
        resolve_ch = [c for c in (row.get("resolve_chapters") or []) if isinstance(c, int)]
        entities = [_str(e) for e in (row.get("entities") or row.get("characters") or []) if _str(e)]
        out.append({
            "id": src_id,
            "title": title[:120],
            "summary": _str(row.get("summary") or row.get("text") or title),
            "tier": tier,
            "status": _str(row.get("status") or "open"),
            "entities": entities,
            "plant_chapters": plant_ch,
            "resolve_chapters": resolve_ch,
        })
    return out


def project_bible_hook_to_record(
    hook: Mapping[str, Any],
    *,
    hook_id: str,
    book_hash: str,
    book_title: str,
    entity_id_map: Mapping[str, str] | None = None,
) -> HookRecord:
    """Story Bible 伏笔条目 → `#book` `HookRecord`（落为 `planned` 态，零逾期误报）。"""
    src_id = _str(hook.get("id") or hook_id)
    title = _str(hook.get("title") or hook.get("summary") or src_id)[:120]
    tier = _str(hook.get("tier") or "minor").lower()
    priority = 1 if tier == "major" else 2
    plant_ch = [c for c in (hook.get("plant_chapters") or []) if isinstance(c, int)]
    resolve_ch = [c for c in (hook.get("resolve_chapters") or []) if isinstance(c, int)]
    ref_parts = [f"参考拆书《{book_title or book_hash}》"]
    if plant_ch:
        ref_parts.append(f"原著埋设第{min(plant_ch)}章")
    if resolve_ch:
        ref_parts.append(f"原著回收第{max(resolve_ch)}章")
    raw_summary = _str(hook.get("summary"))
    summary = f"{raw_summary}（{' · '.join(ref_parts)}）" if raw_summary else " · ".join(ref_parts)
    emap = entity_id_map or {}
    linked: list[str] = []
    for ent in hook.get("entities") or []:
        mapped = emap.get(_str(ent))
        if mapped and mapped not in linked:
            linked.append(mapped)
    return HookRecord(
        id=hook_id,
        title=title,
        summary=summary,
        priority=priority,
        status="open",
        planted=None,
        planted_scene="",
        target_chapter_index=None,
        linked_entities=tuple(linked),
        events=(),
        origin="story_bible",
        source_uri=f"bible://{book_hash}/hook_ledger/{src_id}",
    )
