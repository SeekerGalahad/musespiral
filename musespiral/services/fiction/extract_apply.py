"""章后状态抽取单事务采纳与丢弃原语（extract_service 的内部拆分）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ...core.entities import CardField, EntityCard, Progression
from ...core.fiction.extraction import StateProposal
from ...core.fiction.hooks import HookEvent
from ...infra.events import default_bus
from ...infra.storage.tree_fs import BookFs
from ..article_apply import body_sha256
from ..book.store import BookNotFoundError, _slug_lock, split_node_text
from . import hooks_service
from .context_service import KNOWLEDGE_FILE
from .extract_query import (
    TIMELINE_FILE,
    ExtractError,
    _patch_file_of,
    _rewrite_proposal,
    read_ledger,
    state_hash,
)


def discard_patch(root: str | Path, slug: str, ids: list[str]) -> dict[str, Any]:
    """丢弃提案条目：只改提案状态（pending → rejected），不动任何设定。"""
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        rejected: list[str] = []
        missing: list[str] = []
        for pid in ids:
            got = _patch_file_of(fs, pid)
            if got is None:
                missing.append(pid)
                continue
            rel, p = got
            if p.status != "pending":
                missing.append(pid)
                continue
            _rewrite_proposal(fs, rel, StateProposal(**{**p.__dict__, "status": "rejected"}))
            rejected.append(pid)
    return {"ok": not missing, "rejected": rejected, "skipped": missing}


def adopt_patch(
    root: str | Path,
    slug: str,
    ids: list[str],
    *,
    after_each: Callable[[StateProposal], None] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """采纳提案条目（单事务）：双陈旧检查 → 快照 → 应用 → 标记。"""
    applied_ids: list[str] = []
    stale_ids: list[str] = []
    usable: list[tuple[str, StateProposal]] = []
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        located: list[tuple[str, StateProposal]] = []
        missing: list[str] = []
        for pid in ids:
            got = _patch_file_of(fs, pid)
            if got is None:
                missing.append(pid)
                continue
            located.append(got)
        pending = [(rel, p) for rel, p in located if p.status == "pending"]
        state_now = state_hash(root, slug)
        for rel, p in pending:
            text_ok = True
            if p.source.text_hash and p.node:
                try:
                    body = split_node_text(fs.read_text(f"nodes/{p.node}.md"))[1]
                    text_ok = body_sha256(body) == p.source.text_hash
                except (FileNotFoundError, ValueError):
                    text_ok = False
            state_ok = (not p.base_state_hash) or p.base_state_hash == state_now
            if state_ok and text_ok:
                usable.append((rel, p))
            else:
                marked = StateProposal(**{**p.__dict__, "status": "stale"})
                _rewrite_proposal(fs, rel, marked)
                stale_ids.append(p.id)
        if not usable:
            return {
                "ok": not missing,
                "adopted": [],
                "stale": stale_ids,
                "skipped": missing,
            }
        undo: list[tuple[str, str | None]] = []
        try:
            for rel, p in usable:
                undo.extend(_capture_undo(fs, p))
                _apply_one(fs, root, slug, p)
                applied_ids.append(p.id)
                marked = StateProposal(
                    **{
                        **p.__dict__,
                        "status": "applied",
                        "applied_at": now or datetime.now().isoformat(timespec="seconds"),
                    }
                )
                _rewrite_proposal(fs, rel, marked)
                if after_each is not None:
                    after_each(marked)
        except Exception:
            for snap_rel, old_text in reversed(undo):
                if old_text is None:
                    fs.remove_file(snap_rel)
                else:
                    fs.write_text_atomic(snap_rel, old_text)
            for rel, p in usable:
                if p.id in applied_ids:
                    _rewrite_proposal(
                        fs, rel, StateProposal(**{**p.__dict__, "status": "superseded"})
                    )
            raise
        node = usable[0][1].node
    try:
        default_bus().publish(
            "fiction.patch_applied", {"slug": slug, "node": node, "ids": applied_ids}
        )
    except Exception:  # noqa: BLE001
        pass
    return {"ok": not missing, "adopted": applied_ids, "stale": stale_ids, "skipped": missing}


def _capture_undo(fs: BookFs, p: StateProposal) -> list[tuple[str, str | None]]:
    """记录该提案将触碰的真值文件旧内容（内存副本，逐字节回退）。"""
    from .codex_service import _card_path, _find

    undo: list[tuple[str, str | None]] = []
    rels = list(_targets_of(p))
    if p.kind == "entity_change":
        card = _find(fs, str(p.payload.get("entity") or ""))
        if card is not None:
            rels.append(_card_path(card.type, card.id))
        else:
            raise BookNotFoundError(f"实体卡不存在: {p.payload.get('entity')!r}")
    if p.kind == "new_entity":
        entity_id = _new_entity_id(p)
        rels.append(f"codex/{p.payload.get('type')}/{entity_id}.md")
    for rel in rels:
        try:
            undo.append((rel, fs.read_text(rel)))
        except FileNotFoundError:
            undo.append((rel, None))
    return undo


def _new_entity_id(p: StateProposal) -> str:
    from ...core.entities import ENTITY_ID_RE
    from ..article_apply import body_sha256 as _sha

    proposed = str(p.payload.get("id") or "").strip()
    if proposed and ENTITY_ID_RE.fullmatch(proposed):
        return proposed
    return "ent_" + _sha(str(p.payload.get("name") or p.id))[:8]


def _apply_one(fs: BookFs, root: str | Path, slug: str, p: StateProposal) -> None:
    """应用一条提案（调用方持书锁）。"""
    from .codex_service import _find

    if p.kind == "entity_change":
        card = _find(fs, str(p.payload.get("entity") or ""))
        if card is None:
            raise BookNotFoundError(f"实体卡不存在: {p.payload.get('entity')!r}")
        fields = dict(card.fields)
        fid = str(p.payload.get("field") or "")
        if fid not in fields:
            fields[fid] = CardField(type="text", ai="always", value="")
        progression = Progression(
            at=f"{p.cursor[0]}/{p.cursor[1]}",
            scene=p.source.scene,
            field=fid,
            mode=str(p.payload.get("mode") or "addition"),
            value=str(p.payload.get("value") or ""),
        )
        new_card = EntityCard(
            **{
                **card.__dict__,
                "fields": fields,
                "progressions": card.progressions + (progression,),
            }
        )
        _write_card(root, slug, new_card)
    elif p.kind == "new_entity":
        entity_id = _new_entity_id(p)
        identity = str(p.payload.get("identity") or "")
        card = EntityCard(
            id=entity_id,
            type=str(p.payload.get("type") or "other"),
            name=str(p.payload.get("name") or entity_id),
            aliases=tuple(str(a) for a in p.payload.get("aliases") or ()),
            include="detect",
            fields={"identity": CardField(type="line", ai="always", value=identity)}
            if identity
            else {},
        )
        _write_card(root, slug, card)
    elif p.kind == "knowledge_event":
        _apply_knowledge_event(fs, p)
    elif p.kind == "hook_event":
        _apply_hook_event(root, slug, fs, p)
    else:
        row = {
            "node": p.node,
            "at": [p.cursor[0], p.cursor[1]],
            "scene_ref": p.source.scene,
            "story_time": str(p.payload.get("story_time") or ""),
            "patch": p.id,
        }
        path = fs.resolve(TIMELINE_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _write_card(root: str | Path, slug: str, card: EntityCard) -> None:
    """卡写入走 codex_service.save_card。"""
    from ..article_apply import ConflictError
    from .codex_service import _find, save_card

    current = _find(BookFs(root, slug), card.id)
    try:
        save_card(root, slug, card, base_revision=current.revision if current else None)
    except ConflictError as exc:  # pragma: no cover
        raise ExtractError(f"采纳冲突：{exc}") from None


def _apply_knowledge_event(fs: BookFs, p: StateProposal) -> None:
    """知识事件入账：新事实声明行 + 事件行。"""
    kind = str(p.payload.get("kind") or "learn")
    fact_text = str(p.payload.get("fact") or "")
    subject = str(p.payload.get("subject") or "")
    holders = [str(h) for h in p.payload.get("holders") or ()]
    holders = holders or [""]
    facts, _events = read_ledger(fs)
    rows: list[dict[str, Any]] = []
    for holder in holders:
        base = "f_" + body_sha256(f"{subject}|{fact_text}")[:10]
        fact_id = f"{base}_{holder}" if holder else base
        if fact_id not in facts:
            rows.append(
                {
                    "kind": "fact",
                    "fact": {
                        "id": fact_id,
                        "subject": subject,
                        "predicate": "",
                        "value": fact_text,
                        "scope": "character" if holder else "canon",
                        **({"holder": holder} if holder else {}),
                        "effective_from": [p.cursor[0], p.cursor[1]],
                    },
                }
            )
        rows.append(
            {
                "id": f"{p.id}_{holder}" if holder else p.id,
                "kind": kind,
                "fact_id": fact_id,
                "holder": holder or None,
                "at": [p.cursor[0], p.cursor[1]],
                "scene_ref": p.source.scene,
                "quote": p.source.quote,
                "text_hash": p.source.text_hash,
                "created_by": "llm",
            }
        )
    path = fs.resolve(KNOWLEDGE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _apply_hook_event(root: str | Path, slug: str, fs: BookFs, p: StateProposal) -> None:
    """伏笔事件落点：新伏笔建宿主记录；既有伏笔追加事件。"""
    event = HookEvent(
        action=str(p.payload.get("action") or "advance"),
        cursor=p.cursor,
        scene=p.source.scene,
        quote=p.source.quote,
        by="llm",
        patch=p.id,
    )
    if p.payload.get("new"):
        existing = hooks_service.load_hooks(root, slug)
        record = hooks_service.hook_from_data(
            {
                "id": hooks_service.next_hook_id(existing),
                "title": str(p.payload.get("title") or "未命名伏笔"),
                "summary": str(p.payload.get("summary") or p.source.quote),
                "priority": int(p.payload.get("priority") or 2),
                "status": "open",
                "planted": {"cursor": f"{p.cursor[0]}/{p.cursor[1]}", "scene": p.source.scene},
                "linked_entities": list(p.payload.get("linked_entities") or ()),
                "events": [event.to_dict()],
            }
        )
        rows = [r.to_dict() for r in existing]
        rows.append(record.to_dict())
        fs.write_text_atomic(
            hooks_service.HOOKS_FILE,
            json.dumps({"schema_version": 1, "hooks": rows}, ensure_ascii=False, indent=1) + "\n",
        )
    else:
        hooks_service.append_event(root, slug, str(p.payload.get("hook") or ""), event)


def _targets_of(p: StateProposal) -> list[str]:
    """该提案会触碰的真值文件。"""
    if p.kind == "knowledge_event":
        return [KNOWLEDGE_FILE]
    if p.kind == "hook_event":
        return [hooks_service.HOOKS_FILE]
    if p.kind == "timeline":
        return [TIMELINE_FILE]
    return []
