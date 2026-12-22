"""章后状态抽取读面、提案落盘与重开影响分析（extract_service 的内部拆分）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ...core.entities import fold_fields
from ...core.entities.knowledge import Fact, KnowledgeEvent
from ...core.fiction.extraction import (
    ExtractionSnapshot,
    StateProposal,
    validate_extraction,
)
from ...core.fiction.scenes import scene_present
from ...core.tree import ops
from ...infra.storage.tree_fs import BookFs
from ..article_apply import body_sha256
from ..book.store import BookNotFoundError, _slug_lock, load_book, load_node
from . import hooks_service
from .codex_service import load_cards, mentions_for_node
from .context_service import _read_ledger

PATCHES_DIR = "state/patches"
SUMMARIES_DIR = "state/summaries"
TIMELINE_FILE = "state/timeline.jsonl"
KNOWLEDGE_PREFIX = "state/knowledge"
MAX_STAGED_PROPOSALS = 20


class ExtractError(ValueError):
    """抽取请求不合法（表现层 400）。"""


class ExtractBusyError(RuntimeError):
    """同书已有抽取 job 在跑（表现层 409）。"""


def read_ledger(fs: BookFs) -> tuple[dict[str, Fact], list[KnowledgeEvent]]:
    """state/knowledge.jsonl → (事实表, 事件表)。"""
    facts, events = _read_ledger(fs)
    return facts, events


def state_hash(root: str | Path, slug: str) -> str:
    """Codex + 知识 + 伏笔的状态哈希（`base_state_hash`）。"""
    fs = BookFs(root, slug)
    cards = {c.id: c.revision for c in load_cards(root, slug)}
    facts, events = read_ledger(fs)
    ledger = {"facts": sorted(facts), "events": len(events), "last": events[-1].id if events else ""}
    hooks = [
        {"id": r.id, "status": r.status, "events": len(r.events)} for r in hooks_service.load_hooks(root, slug)
    ]
    payload = json.dumps(
        {"cards": cards, "ledger": ledger, "hooks": hooks}, ensure_ascii=False, sort_keys=True
    )
    return "sha256:" + body_sha256(payload)[:24]


def _scene_ref(node_id: str, sid: str) -> str:
    return f"{node_id}/{sid}"


def _build_snapshot(
    root: str | Path, slug: str, node_id: str, cursor: tuple[int, int]
) -> tuple[ExtractionSnapshot, str]:
    """抽取输入的确定性快照 + 当前状态哈希。"""
    cards = load_cards(root, slug)
    nv = load_node(root, slug, node_id)
    present: set[str] = set()
    scene_refs: set[str] = set()
    for span in nv.scene_map.values():
        present.update(scene_present(span))
        scene_refs.add(_scene_ref(node_id, span.sid))
    mentions = set(mentions_for_node(root, slug, node_id))
    field_values = {c.id: fold_fields(c, cursor)[0] for c in cards}
    snapshot = ExtractionSnapshot(
        node=node_id,
        present=frozenset(present),
        mentioned=frozenset(mentions),
        entity_ids=frozenset(c.id for c in cards),
        scene_refs=frozenset(scene_refs),
        known_hooks=frozenset(r.id for r in hooks_service.load_hooks(root, slug)),
        field_values=field_values,
        current_values=field_values,
    )
    return snapshot, state_hash(root, slug)


def propose_patches(
    root: str | Path,
    slug: str,
    node_id: str,
    raw: dict[str, Any],
    *,
    origin: str = "mcp:unknown",
    dry_run: bool = False,
) -> dict[str, Any]:
    """外部（MCP A/B 档）候选提案落 `state/patches/` 的唯一落点。"""
    nv = load_node(root, slug, node_id)
    if nv.meta.kind != "chapter":
        raise ExtractError("只有章节点可以提交状态提案")
    chapters = [m for m in ops.flatten(load_book(root, slug).doc) if m.kind == "chapter"]
    chapter_idx = next((i for i, m in enumerate(chapters) if m.id == node_id), 0)
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        snapshot, base_hash = _build_snapshot(root, slug, node_id, (chapter_idx, 0))
        proposals, issues = validate_extraction(
            raw,
            nv.text,
            snapshot,
            base_state_hash=base_hash,
            text_hash=nv.sha256,
            created_by=origin,
        )
        counts = {
            kind: sum(1 for p in proposals if p.kind == kind)
            for kind in ("entity_change", "new_entity", "knowledge_event", "hook_event", "timeline")
        }
        if not proposals:
            return {
                "ok": False,
                "written": False,
                "origin": origin,
                "issues": issues,
                "counts": counts,
            }
        if len(proposals) > MAX_STAGED_PROPOSALS:
            raise ExtractError(
                f"单次候选提案最多 {MAX_STAGED_PROPOSALS} 条（收到 {len(proposals)} 条）"
            )
        rows: list[dict[str, Any]] = []
        for p in proposals:
            row = p.to_dict()
            row["origin"] = origin
            rows.append(row)
        if dry_run:
            return {
                "ok": True,
                "written": False,
                "dry_run": True,
                "origin": origin,
                "proposals": [
                    {"id": r["id"], "kind": r["kind"], "status": r["status"]} for r in rows
                ],
                "issues": issues,
                "counts": counts,
            }
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        rel = f"{PATCHES_DIR}/{node_id}-{ts}.json"
        seq = 0
        while fs.exists(rel):
            seq += 1
            rel = f"{PATCHES_DIR}/{node_id}-{ts}-{seq}.json"
        payload = {
            "schema_version": 1,
            "node": node_id,
            "base_state_hash": base_hash,
            "text_hash": nv.sha256,
            "created": datetime.now().isoformat(timespec="seconds"),
            "samples": 0,
            "chapter_summary": "",
            "origin": origin,
            "channel": "mcp",
            "proposals": rows,
            "counts": counts,
        }
        fs.write_text_atomic(rel, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return {
        "ok": True,
        "written": True,
        "patch_file": rel,
        "origin": origin,
        "proposals": [
            {"id": r["id"], "kind": r["kind"], "status": r["status"]} for r in rows
        ],
        "issues": issues,
        "counts": counts,
    }


def list_patches(
    root: str | Path,
    slug: str,
    *,
    node_id: str | None = None,
    status: str | None = None,
) -> list[StateProposal]:
    """提案清单（跨提案文件平铺；按 node / status 过滤）。"""
    fs = BookFs(root, slug)
    out: list[StateProposal] = []
    for path in fs.list_dir(PATCHES_DIR):
        if not path.name.endswith(".json"):
            continue
        try:
            data = json.loads(fs.read_text(f"{PATCHES_DIR}/{path.name}"))
        except (json.JSONDecodeError, FileNotFoundError):
            continue
        if not isinstance(data, dict):
            continue
        for row in data.get("proposals") or ():
            if not isinstance(row, dict):
                continue
            try:
                p = StateProposal.from_dict(row)
            except (TypeError, ValueError):
                continue
            if node_id is not None and p.node != node_id:
                continue
            if status is not None and p.status != status:
                continue
            out.append(p)
    out.sort(key=lambda p: (p.node, p.id))
    return out


def enrich_proposals(
    root: str | Path,
    slug: str,
    proposals: list[StateProposal],
    *,
    node_id: str | None = None,
) -> list[dict[str, Any]]:
    """提案读面增强（纯读）：每条追加 `line_no` / `diff` / `stale_reason`。"""
    from ...core.fiction.surfacing import build_proposal_diff, char_offset_to_line_no

    cards = {c.id: c for c in load_cards(root, slug)}
    want_state = any(p.status == "pending" for p in proposals)
    cur_state_hash = state_hash(root, slug) if want_state else ""
    node_texts: dict[str, str] = {}
    node_hashes: dict[str, str] = {}

    def _node(nid: str) -> tuple[str, str]:
        if nid not in node_texts:
            try:
                nv = load_node(root, slug, nid)
                node_texts[nid] = nv.text
                node_hashes[nid] = nv.sha256
            except BookNotFoundError:
                node_texts[nid] = ""
                node_hashes[nid] = ""
        return node_texts[nid], node_hashes[nid]

    def _line_no(text: str, p: StateProposal) -> int | None:
        line = char_offset_to_line_no(text, p.source.start)
        if line is not None:
            return line
        idx = text.find(p.source.quote) if p.source.quote else -1
        return char_offset_to_line_no(text, idx) if idx >= 0 else None

    def _stale(p: StateProposal) -> str | None:
        if p.status != "pending":
            return None
        if p.source.text_hash and node_hashes.get(p.node, "") != p.source.text_hash:
            return "text_changed"
        if p.base_state_hash and p.base_state_hash != cur_state_hash:
            return "state_changed"
        return None

    out: list[dict[str, Any]] = []
    for p in proposals:
        text, _hash = _node(p.node) if p.node else ("", "")
        row = p.to_dict()
        row["line_no"] = _line_no(text, p)
        row["diff"] = build_proposal_diff(p, cards=cards, cursor=p.cursor)
        row["stale_reason"] = _stale(p)
        out.append(row)
    return out


def _patch_file_of(fs: BookFs, proposal_id: str) -> tuple[str, StateProposal] | None:
    for path in fs.list_dir(PATCHES_DIR):
        if not path.name.endswith(".json"):
            continue
        rel = f"{PATCHES_DIR}/{path.name}"
        try:
            data = json.loads(fs.read_text(rel))
        except (json.JSONDecodeError, FileNotFoundError):
            continue
        for row in data.get("proposals") or ():
            if isinstance(row, dict) and str(row.get("id")) == proposal_id:
                return rel, StateProposal.from_dict(row)
    return None


def _rewrite_proposal(fs: BookFs, rel: str, updated: StateProposal) -> None:
    data = json.loads(fs.read_text(rel))
    rows = data.get("proposals") or []
    for i, row in enumerate(rows):
        if isinstance(row, dict) and str(row.get("id")) == updated.id:
            rows[i] = updated.to_dict()
            break
    data["proposals"] = rows
    fs.write_text_atomic(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def reopen_mark_stale(root: str | Path, slug: str, node_id: str) -> list[str]:
    """重开联动：来源为本章的 pending 提案标 `stale` 待复核。"""
    touched: list[str] = []
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        for path in fs.list_dir(PATCHES_DIR):
            if not path.name.endswith(".json"):
                continue
            rel = f"{PATCHES_DIR}/{path.name}"
            try:
                data = json.loads(fs.read_text(rel))
            except (json.JSONDecodeError, FileNotFoundError):
                continue
            changed = False
            for i, row in enumerate(data.get("proposals") or ()):
                if (
                    isinstance(row, dict)
                    and str(row.get("node")) == node_id
                    and str(row.get("status")) == "pending"
                ):
                    row["status"] = "stale"
                    (data["proposals"])[i] = row
                    touched.append(str(row.get("id")))
                    changed = True
            if changed:
                fs.write_text_atomic(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return touched


def impact_patches(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：由本章产生的提案（按状态分组）。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in list_patches(root, slug, node_id=node_id):
        groups.setdefault(p.status, []).append(
            {"id": p.id, "kind": p.kind, "quote": p.source.quote[:60]}
        )
    return {"patches": {k: v for k, v in sorted(groups.items())}}


def impact_knowledge(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：本章登记过的知识事件。"""
    _facts, events = read_ledger(BookFs(root, slug))
    rows = [
        {
            "id": e.id,
            "kind": e.kind,
            "fact_id": e.fact_id,
            "holder": e.holder,
            "scene_ref": e.scene_ref,
        }
        for e in events
        if e.scene_ref.split("/")[0] == node_id
    ]
    return {"knowledge_events": rows}


def impact_timeline(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：本章登记过的故事内时间点。"""
    fs = BookFs(root, slug)
    rows: list[dict[str, Any]] = []
    try:
        raw = fs.read_text(TIMELINE_FILE)
    except FileNotFoundError:
        raw = ""
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and str(row.get("node")) == node_id:
            rows.append(row)
    return {"timeline": rows}
