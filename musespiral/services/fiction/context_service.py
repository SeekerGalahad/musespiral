"""场景上下文装配（Tier C 02 §二：Service）。

把 `core/fiction/context_layers.py` 的九层声明绑定到真实数据（卡片 /
知识账本 / 伏笔 / 本章正文），注入装配期可见性过滤，交给
`core/entities/context.py::assemble` 算预算，最后把 manifest 落
`state/last_context.json`（供「上下文预览」与审计回放）。装配是**纯读**
（无锁，02 §0.2 Q5）。

伏笔注册表（`state/hooks.json`）的九态派生与告警属 C4；本 Wave 只读它的
宿主记录，供 `hooks` 层列出「未回收且与本场相关」的条目。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import yaml

from ...core.entities import (
    AliasIndex,
    ContextBundle,
    EntityCard,
    Fact,
    KnowledgeEvent,
    LayerContent,
    LayerSpec,
    actionable_known,
    assemble,
    fold,
    fold_fields,
    scan,
)
from ...core.entities.progressions import parse_cursor
from ...core.fiction.context_layers import (
    DROP,
    KEEP,
    KEEP_WITH_BAN,
    LayerBudgets,
    character_card_text,
    layer_specs,
    visibility_filter,
)
from ...core.fiction.hooks import (
    HookThresholds,
    HooksError,
    derive_hook_state,
    hook_from_data,
)
from ...core.fiction.scenes import chapter_pov_default, scene_pov, scene_present
from ...core.fiction.surfacing import build_surfacing
from ...core.tree import ops
from ...core.tree.count import count_chars
from ...core.tree.scene_parse import strip_for_compile
from ...core.tree.model import SceneSpan
from ...infra.storage.tree_fs import BookFs
from ..book.store import load_book, load_node
from .codex_service import load_cards
from .recall_service import recall

__all__ = [
    "DEFAULT_BUDGET",
    "LayerBudgets",
    "SceneRequest",
    "assemble_context",
    "load_last_context",
]

KNOWLEDGE_FILE = "state/knowledge.jsonl"
HOOKS_FILE = "state/hooks.json"
LAST_CONTEXT_FILE = "state/last_context.json"
HOOK_LINE_CHARS = 150
QUERY_CHARS = 600
DEFAULT_BUDGET = 4000

Cursor = tuple[int, int]


class ContextError(ValueError):
    """上下文装配的可读失败。"""


@dataclass(frozen=True)
class SceneRequest:
    """一次装配的定位：书 + 章 + 场景（`scene_id=None` 取章内第一场）。"""

    slug: str
    node_id: str
    scene_id: str | None = None
    budget: int | None = None


# ---- 数据读取 ----


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # 坏行跳过不塌
        if isinstance(row, dict):
            out.append(row)
    return out


def _cursor(value: Any) -> Cursor | None:
    if isinstance(value, str):
        return parse_cursor(value)
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
    return None


def _read_ledger(fs: BookFs) -> tuple[dict[str, Fact], list[KnowledgeEvent]]:
    """state/knowledge.jsonl → (事实表, 事件表)。行形态：`fact` 声明 + 四种事件。"""
    facts: dict[str, Fact] = {}
    events: list[KnowledgeEvent] = []
    for row in _read_jsonl(fs.resolve(KNOWLEDGE_FILE)):
        if row.get("kind") == "fact":
            raw = row.get("fact")
            if not isinstance(raw, dict) or "id" not in raw:
                continue
            facts[str(raw["id"])] = Fact(
                id=str(raw["id"]),
                subject=str(raw.get("subject") or ""),
                predicate=str(raw.get("predicate") or ""),
                value=str(raw.get("value") or ""),
                scope=str(raw.get("scope") or "canon"),
                holder=raw.get("holder"),
                effective_from=_cursor(raw.get("effective_from")) or (0, 0),
                effective_to=_cursor(raw.get("effective_to")),
            )
            continue
        try:
            events.append(
                KnowledgeEvent(
                    id=str(row["id"]),
                    kind=str(row["kind"]),
                    fact_id=str(row["fact_id"]),
                    holder=row.get("holder"),
                    at=_cursor(row.get("at")) or (0, 0),
                    scene_ref=str(row.get("scene_ref") or ""),
                    quote=str(row.get("quote") or ""),
                    text_hash=str(row.get("text_hash") or ""),
                    created_by=str(row.get("created_by") or "author"),
                )
            )
        except KeyError:
            continue
    return facts, events


def _read_hooks(fs: BookFs) -> list[dict[str, Any]]:
    try:
        data = json.loads(fs.read_text(HOOKS_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    rows = data.get("hooks") if isinstance(data, dict) else data
    return [h for h in (rows or []) if isinstance(h, dict)]


def _book_budget(fs: BookFs) -> int | None:
    """book.yaml::fiction.context_budget（缺省 / 坏值 → None，由调用方落默认）。"""
    try:
        book = yaml.safe_load(fs.read_text("book.yaml"))
    except (FileNotFoundError, yaml.YAMLError):
        return None
    fiction = book.get("fiction") if isinstance(book, dict) else None
    value = fiction.get("context_budget") if isinstance(fiction, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _scene_span(node_view: Any, scene_id: str | None) -> SceneSpan | None:
    if scene_id:
        return node_view.scene_map.get(scene_id)
    return next(iter(node_view.scene_map.values()), None)


def _scene_body(text: str, span: SceneSpan) -> str:
    """场景围栏内的正文（不含开/闭围栏行）。"""
    lines = text.split("\n")
    return "\n".join(lines[span.start_line : span.end_line - 1])


# ---- 装配 ----


def _derive_hook_rows(hooks: Sequence[Mapping[str, Any]], cursor: Cursor) -> list[dict[str, Any]]:
    """宿主记录 → hooks_view 同形行（`derived` / `planted_chapter_display`）。

    只读已读入内存的 hooks（零额外磁盘读）；坏行跳过不塌。`chapter_exists` /
    `known_hook_ids` 不注入（判据缺失按通过计），与 `hooks_view` 的缺省口径一致。
    """
    out: list[dict[str, Any]] = []
    for raw in hooks:
        try:
            record = hook_from_data(raw)
        except HooksError:
            continue
        derived = derive_hook_state(record, cursor, HookThresholds())
        out.append(
            {
                **record.to_dict(),
                "derived": derived,
                "planted_chapter_display": (record.planted[0] + 1) if record.planted else None,
            }
        )
    return out


def assemble_context(
    root: str | Path,
    req: SceneRequest,
    *,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
    available: bool | None = None,
    style_text: str = "",
) -> dict[str, Any]:
    """装配某场景的上下文 → {manifest, layers: {key: text}}。

    `embed_fn` / `available` 只供测试注入（零出网）；缺省走真实语义召回，
    Ollama 不可用时 `recalled` 层显式 `unavailable`，其余层不受影响。
    """
    book_view = load_book(root, req.slug)  # 一次读齐；书不存在 → BookNotFoundError
    node_view = load_node(root, req.slug, req.node_id, view=book_view)  # 节点不存在 → BookNotFoundError
    fs = BookFs(root, req.slug)
    span = _scene_span(node_view, req.scene_id)
    if span is None:
        raise ContextError("本章没有场景围栏" if req.scene_id is None else f"场景不存在: {req.scene_id!r}")
    doc = book_view.doc
    meta = ops.find(doc, req.node_id)
    chapters = [m for m in ops.flatten(doc) if m.kind == "chapter"]
    chapter_idx = next((i for i, m in enumerate(chapters) if m.id == req.node_id), 0)
    scene_idx = next(i for i, s in enumerate(node_view.scene_map.values()) if s.sid == span.sid)
    cursor: Cursor = (chapter_idx, scene_idx)
    pov = scene_pov(span, chapter_pov_default(meta) if meta else None)
    pov_source = (
        "scene"
        if span.attrs.get("pov", "").strip()
        else ("chapter_default" if meta and chapter_pov_default(meta) else "none")
    )
    present = scene_present(span)
    focus = tuple(span.attrs.get("focus", "").split())
    body = _scene_body(node_view.text, span)

    cards = {c.id: c for c in load_cards(root, req.slug)}
    mentions = scan(AliasIndex.build(cards.values()), body + "\n" + " ".join(span.attrs.values())).mentions
    facts, events = _read_ledger(fs)
    view = fold(events, cursor, facts.values())
    hooks = _read_hooks(fs)

    judge = visibility_filter(pov, view, present)
    verdicts = {fid: judge(f) for fid, f in view.facts.items()}

    rec = recall(body[:QUERY_CHARS], list(cards.values()), embed_fn=embed_fn, available=available)
    specs = _build_specs(
        cards=cards,
        pov=pov,
        present=present,
        focus=focus,
        cursor=cursor,
        mentions=mentions,
        facts=view.facts,
        verdicts=verdicts,
        hooks=hooks,
        recent_text=node_view.text,
        style_text=style_text,
        recall_result=rec,
    )
    budget = req.budget or _book_budget(fs) or DEFAULT_BUDGET
    bundle = assemble(specs, budget)
    bundle.included = _included(pov, present, focus, mentions, cards, hooks)
    secrets = [f for f in view.facts.values() if verdicts.get(f.id) == DROP and f.scope != "canon"]
    bundle.excluded_secrets = {
        "count": len(secrets),
        "holders": sorted({str(f.holder) for f in secrets if f.holder}),
    }
    bundle.recalled = {"ok": "ok", "empty": "ok"}.get(rec.status, rec.status)
    manifest = bundle.manifest()
    surfacing = build_surfacing(
        cards=cards,
        included=bundle.included,
        cursor=cursor,
        pov=pov,
        pov_source=pov_source,
        excluded_secrets=bundle.excluded_secrets,
        hooks_rows=_derive_hook_rows(hooks, cursor),
        scene_entity_ids=set(present) | ({pov} if pov else set()),
    )
    fs.write_text_atomic(LAST_CONTEXT_FILE, json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    return {"manifest": manifest, "layers": {lo.key: lo.text for lo in bundle.layers}, "surfacing": surfacing}


def load_last_context(root: str | Path, slug: str) -> dict[str, Any] | None:
    """最近一次装配的 manifest（上下文预览回放 / 审计）。"""
    try:
        data = json.loads(BookFs(root, slug).read_text(LAST_CONTEXT_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


# ---- 九层 provider 绑定 ----


def _fit(items: Sequence[tuple[str, str]], limit: int) -> LayerContent:
    """按顺序装入 limit 字；装不下的条目标识进 trimmed（可查回，不变量 I4）。"""
    out: list[str] = []
    used = 0
    trimmed: list[str] = []
    for ident, text in items:
        n = count_chars(text)
        if used + n > limit:
            trimmed.append(ident)
            continue
        out.append(text)
        used += n
    return LayerContent("\n".join(out), tuple(trimmed))


def _tail(text: str, limit: int) -> str:
    """取尾：末尾至多 limit 个非空白字符（按行回退，不把一行切成两半）。"""
    body = text.rstrip()
    if count_chars(body) <= limit:
        return body
    lines = body.split("\n")
    while len(lines) > 1 and count_chars("\n".join(lines)) > limit:
        lines.pop(0)
    return "\n".join(lines)


def _degrade(card: EntityCard, cursor: Cursor) -> list[tuple[str, tuple[str, ...]]]:
    """一张卡的五级降级文本（级 5 → 级 1），附各级的被裁字段。"""
    values = fold_fields(card, cursor)[0]
    out = []
    for tier in range(5, 0, -1):
        deg = character_card_text(card, tier, values)
        out.append((deg.text, deg.trimmed))
    return out


def _card_within(card: EntityCard, cursor: Cursor, limit: int) -> LayerContent:
    """取能装进 limit 的最高级（最丰富）降级；都装不进则取 1 级并记 trimmed。"""
    options = _degrade(card, cursor)
    for text, trimmed in options:
        if count_chars(text) <= limit:
            return LayerContent(text, tuple(f"{card.id}:{t}" for t in trimmed))
    text, trimmed = options[-1]
    return LayerContent(text, tuple(f"{card.id}:{t}" for t in trimmed))


def _hook_open(h: Mapping[str, Any]) -> bool:
    return h.get("status") in (None, "open")


def _related_hooks(
    hooks: Sequence[Mapping[str, Any]],
    related_ids: Iterable[str],
    cursor: Cursor,
) -> list[Mapping[str, Any]]:
    """与本场相关的未回收伏笔：关联了视角 / 在场 / 命中实体的，或已逾期的。"""
    related = set(related_ids)
    scored: list[tuple[int, int, int, Mapping[str, Any]]] = []
    for order, h in enumerate(hooks):
        if not _hook_open(h):
            continue
        linked = {str(e) for e in h.get("linked_entities") or []}
        target = h.get("target_chapter_index")
        overdue = isinstance(target, int) and cursor[0] > target
        if not (linked & related or overdue):
            continue
        # 危害排序：逾期的在前，其次 priority 小的在前（1 高 – 3 低）
        scored.append((0 if overdue else 1, int(h.get("priority") or 3), order, h))
    scored.sort(key=lambda t: t[:3])
    return [h for *_rank, h in scored]


def _hook_line(h: Mapping[str, Any]) -> str:
    return f"{h.get('title') or h.get('id')}：{h.get('summary') or ''}"


def _build_specs(
    *,
    cards: Mapping[str, EntityCard],
    pov: str | None,
    present: Sequence[str],
    focus: Sequence[str],
    cursor: Cursor,
    mentions: Mapping[str, int],
    facts: Mapping[str, Fact],
    verdicts: Mapping[str, str],
    hooks: Sequence[Mapping[str, Any]],
    recent_text: str,
    style_text: str,
    recall_result: Any,
) -> list[LayerSpec]:
    # include: never 的卡在任何路径下都不进上下文（验收 #9）——先整体剔除
    never = {c.id for c in cards.values() if c.include == "never"}
    cast_ids = [
        c for c in present
        if c != pov and c in cards and c not in never and cards[c].type == "character"
    ]
    # 场景 focus 的手工钉选：dont 卡默认不进，但被钉选后带入（02 §2.1）
    cast_ids += [
        c for c in focus
        if c in cards and c not in never and c not in cast_ids and c != pov
        and cards[c].type == "character"
    ]
    # include: always 的角色卡不论是否命中都进（核心主角）；track:false 关闭的是
    # 检测与高亮，不影响 always（02 §2.1）
    cast_ids += [
        c.id for c in cards.values()
        if c.include == "always" and c.type == "character" and c.id not in never
        and c.id not in cast_ids and c.id != pov
    ]
    place_ids = [
        c.id
        for c in cards.values()
        if c.type in ("location", "object", "faction") and c.id not in never
        and (c.id in mentions or c.id in focus)
    ]
    in_scene = set(present) | ({pov} if pov else set())

    def _world(limit: int) -> LayerContent:
        items = [
            (c.id, f"{c.name}：{c.fields['identity'].value}")
            for c in cards.values()
            if c.include == "always" and c.include != "never"
            and c.type in ("lore", "other") and c.fields.get("identity")
        ]
        return _fit(items, limit)

    def _pov_card(limit: int) -> LayerContent:
        card = cards.get(pov) if pov else None
        if card is None or card.include == "never":
            return LayerContent("")
        return _card_within(card, cursor, limit)

    def _facts(limit: int) -> LayerContent:
        items: list[tuple[str, str]] = []
        for fid, fact in facts.items():
            verdict = verdicts.get(fid)
            if verdict == KEEP:
                items.append((fid, f"{fact.subject} {fact.predicate} {fact.value}"))
            elif verdict == KEEP_WITH_BAN:
                items.append((fid, f"{fact.subject} {fact.predicate} {fact.value}（此时仍相信，不得写对）"))
        # 视角持有者的可行动事实在前，在场的客观状态在后
        items.sort(key=lambda kv: 0 if facts[kv[0]].scope == "character" else 1)
        return _fit(items, limit)

    def _hooks(limit: int) -> LayerContent:
        related = _related_hooks(hooks, in_scene | set(mentions) | set(focus), cursor)
        got = _fit([(str(h["id"]), _hook_line(h)) for h in related], limit)
        if got.trimmed:  # 放不下的只列标题（标题也进预算；仍放不下则如实进 trimmed）
            note = "另有未展开：" + "、".join(_hook_line(h) for h in related if str(h["id"]) in got.trimmed)
            if count_chars(got.text + "\n" + note) <= limit:
                return LayerContent(got.text + "\n" + note, ())
        return got

    def _cast(limit: int) -> LayerContent:
        return _fit_cards([cards[c] for c in cast_ids], cursor, limit)

    def _places(limit: int) -> LayerContent:
        return _fit_cards([cards[c] for c in place_ids], cursor, limit)

    def _recent(limit: int) -> LayerContent:
        # recent = 本章已写正文尾部；围栏/块锚是元数据不是正文，先剥掉
        return LayerContent(_tail(strip_for_compile(recent_text), limit))

    def _recalled(limit: int) -> LayerContent:
        if recall_result.status != "ok":
            return LayerContent("")  # 条件层显式缺席：manifest 标 absent
        return _fit([(f"recalled:{i}", t) for i, t in enumerate(recall_result.chunks)], limit)

    providers: dict[str, Callable[[int], LayerContent]] = {
        "style": lambda limit: _fit([("style", style_text)], limit),
        "world_rules": _world,
        "pov_card": _pov_card,
        "facts": _facts,
        "hooks": _hooks,
        "cast": _cast,
        "places": _places,
        "recalled": _recalled,
        "recent": _recent,
    }
    return [
        LayerSpec(
            key=d.key,
            provider=providers[d.key],
            cap=d.cap,
            min_chars=d.min_chars,
            shrinkable=d.shrinkable,
            never_drop=d.never_drop,
            shrink_order=d.shrink_order,
            optional=d.optional,
        )
        for d in layer_specs()
    ]


def _fit_cards(cards: Sequence[EntityCard], cursor: Cursor, limit: int) -> LayerContent:
    """一组卡统一降级到能整体装进 limit 的最高级；装不下的卡进 trimmed。"""
    if not cards:
        return LayerContent("")
    chosen: list[LayerContent] = []
    for tier in range(5, 0, -1):
        chosen = [_card_within_at(c, cursor, tier) for c in cards]
        if sum(count_chars(c.text) for c in chosen) <= limit:
            return LayerContent(
                "\n".join(c.text for c in chosen),
                tuple(t for c in chosen for t in c.trimmed),
            )
    got = _fit([(c.id, t.text) for c, t in zip(cards, chosen)], limit)
    return LayerContent(
        got.text,
        tuple(t for c in chosen for t in c.trimmed) + got.trimmed,
    )


def _card_within_at(card: EntityCard, cursor: Cursor, tier: int) -> LayerContent:
    deg = character_card_text(card, tier, fold_fields(card, cursor)[0])
    return LayerContent(deg.text, tuple(f"{card.id}:{t}" for t in deg.trimmed))


def _included(
    pov: str | None,
    present: Sequence[str],
    focus: Sequence[str],
    mentions: Mapping[str, int],
    cards: Mapping[str, EntityCard],
    hooks: Sequence[Mapping[str, Any]],
) -> list[dict[str, str]]:
    """进入上下文的实体与原因（02 §2.7 `included`）。"""
    reason: dict[str, str] = {}
    if pov:
        reason[pov] = "pov"
    for cid in present:
        if cid in cards:
            reason.setdefault(cid, "present")
    for cid in focus:
        if cid in cards:
            reason.setdefault(cid, "focus")
    for h in hooks:
        if _hook_open(h):
            for cid in h.get("linked_entities") or []:
                if cid in cards:
                    reason.setdefault(str(cid), f"hook_ref:{h.get('id')}")
    for cid in mentions:
        if cid in cards:
            reason.setdefault(cid, "detect")
    never = {c.id for c in cards.values() if c.include == "never"}
    return [
        {"id": cid, "reason": r}
        for cid, r in sorted(reason.items(), key=lambda kv: (kv[1], kv[0]))
        if cid not in never
    ]
