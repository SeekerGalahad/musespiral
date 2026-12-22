"""MCP 书稿域 6 个只读工具与 A/B 档 2 个候选写入工具处理器（自 mcp/tools.py 拆分）。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .protocol import INVALID_PARAMS, JsonRpcError


def _book_style_text(root: Path, slug: str) -> str:
    """书稿 style 层正文（与 Studio fiction_actions._style_text 同一合成：
    全局风格块 + 书级 style.md 覆盖；唯一注入口仍是 style_block）。"""
    from ...core.style.voice import parse_voice_markdown, voice_to_directives
    from ...infra.ai.habits_inject import style_block
    from ...services.voice_service import load_voice_profile

    data = load_voice_profile(scope_path=Path(root) / f"{slug}.book" / "style.md")
    profile, _warnings = parse_voice_markdown(str(data.get("markdown") or ""))
    directives = voice_to_directives(profile, str(data.get("active_persona") or "") or None)
    scope = str(data.get("scope_directives") or "").strip()
    parts = [part for part in (style_block((), voice_directives=directives), scope) if part]
    return "\n".join(parts)


def _handle_book_list(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.book.store import list_books

    return {"books": list_books(root)}


def _handle_book_tree(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.book.store import load_book

    slug = args["slug"]
    view = load_book(root, slug)
    chars = view.stats.get("nodes") if isinstance(view.stats, dict) else {}
    nodes: list[dict[str, Any]] = []

    def _walk(meta: Any, depth: int) -> None:
        row = {
            "id": meta.id,
            "kind": meta.kind,
            "title": meta.title,
            "status": meta.status,
            "depth": depth,
        }
        node_chars = (chars or {}).get(meta.id) if isinstance(chars, dict) else None
        if isinstance(node_chars, dict) and node_chars.get("chars") is not None:
            row["chars"] = node_chars.get("chars")
        nodes.append(row)
        for child in meta.children:
            _walk(child, depth + 1)

    for meta in view.doc.nodes:
        _walk(meta, 0)
    return {
        "slug": slug,
        "title": str(view.book.get("title") or slug),
        "total_chars": view.stats.get("total_chars") if isinstance(view.stats, dict) else 0,
        "nodes": nodes,
    }


def _handle_book_read_node(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...core.fiction.scenes import chapter_pov_default, scene_pov, scene_present
    from ...services.book.store import load_node

    slug, node_id = args["slug"], args["node_id"]
    nv = load_node(root, slug, node_id)
    out: dict[str, Any] = {
        "slug": slug,
        "node_id": node_id,
        "title": nv.meta.title,
        "status": nv.meta.status,
        "sha256": nv.sha256,
        "text": nv.text,  # 围栏原样（外部编辑器写同一份 Markdown）
    }
    if args.get("include_meta"):
        out["scenes"] = [
            {
                "sid": span.sid,
                "pov": scene_pov(span, chapter_pov_default(nv.meta)),
                "present": list(scene_present(span)),
            }
            for span in nv.scene_map.values()
        ]
    return out


def _handle_book_context(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.fiction.context_service import SceneRequest, assemble_context

    slug, node_id = args["slug"], args["node_id"]
    bundle = assemble_context(
        root,
        SceneRequest(
            slug=slug,
            node_id=node_id,
            scene_id=args.get("scene_id"),
            budget=args.get("budget"),
        ),
        style_text=_book_style_text(root, slug),
    )
    return {"slug": slug, "node_id": node_id, **bundle}


def _handle_codex_query(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.fiction.codex_service import list_cards

    slug = args["slug"]
    entity_id = args.get("entity_id")
    query = args.get("query")
    if not entity_id and not query:
        raise JsonRpcError(INVALID_PARAMS, "query 与 entity_id 至少给一个")
    cards = list_cards(root, slug)
    if entity_id:
        hits = [c for c in cards if c["id"] == entity_id]
        if not hits:
            return {"slug": slug, "cards": [], "found": False}
        return {"slug": slug, "found": True, "cards": hits}
    needle = str(query).strip()
    hits = []
    for c in cards:
        haystack = " ".join(
            [
                str(c.get("name") or ""),
                " ".join(c.get("aliases") or []),
                str((c.get("fields") or {}).get("identity", {}).get("value") or "")
                if isinstance(c.get("fields"), dict)
                else "",
                str(c.get("body") or ""),
            ]
        )
        if needle in haystack:
            hits.append(c)
    return {"slug": slug, "cards": hits}


def _handle_hooks_list(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...core.tree import ops
    from ...services.book.store import load_book
    from ...services.fiction import hooks_service

    slug = args["slug"]
    status = args.get("status")
    chapters = [m for m in ops.flatten(load_book(root, slug).doc) if m.kind == "chapter"]
    cursor = (len(chapters) - 1 if chapters else 0, 0)
    view = hooks_service.hooks_view(root, slug, cursor=cursor)
    if status:
        view["hooks"] = [h for h in view["hooks"] if h.get("status") == status]
    return view


# ── D3 MCP 写入面 A/B 档：候选提案（只写 state/patches/）──────────────────

_PROPOSAL_KIND_TO_ENTRIES: dict[str, str] = {
    "entity_change": "entity_changes",
    "new_entity": "new_entities",
    "knowledge_event": "knowledge_events",
    "hook_event": "hook_events",
    "timeline": "timeline",
}
CANDIDATE_TOOLS = frozenset({"propose_state", "stage_draft"})
_ORIGIN_UNSAFE_RE = re.compile(r"[^0-9A-Za-z._@-]+")


def _origin_of(client: str | None) -> str:
    """`mcp:<client>` 审计标记（客户端名净化 + 截断，写进提案文件与记录）。"""
    name = _ORIGIN_UNSAFE_RE.sub("-", str(client or "").strip()).strip("-")[:40]
    return f"mcp:{name or 'unknown'}"


def _candidate_raw(items: list[tuple[str, dict[str, Any]]]) -> dict[str, list[Any]]:
    """[(kind, entry)] → 章后抽取同形的 raw（validate_extraction 的输入）。"""
    raw: dict[str, list[Any]] = {key: [] for key in _PROPOSAL_KIND_TO_ENTRIES.values()}
    for kind, entry in items:
        raw[_PROPOSAL_KIND_TO_ENTRIES[kind]].append(entry)
    return raw


def _candidate_guard(tool: str, read_only: bool, confirm: bool, allow_candidates: bool) -> None:
    if read_only:
        raise PermissionError(f"只读模式（--read-only）禁止调用 {tool}（候选写入面在只读实例下关闭）")
    if confirm and not allow_candidates:
        raise PermissionError(
            f"{tool}(confirm=true) 需服务端启动时开启 --allow-candidates（候选写入闸门）"
        )


def _handle_propose_state(
    args: dict[str, Any], root: Path, read_only: bool, *, allow_candidates: bool, client: str | None
) -> dict[str, Any]:
    from ...services.fiction import extract_service

    confirm = bool(args.get("confirm", False))
    _candidate_guard("propose_state", read_only, confirm, allow_candidates)
    entry = args["entry"]
    if not isinstance(entry, dict) or not entry:
        raise JsonRpcError(INVALID_PARAMS, "entry 必须是非空对象")
    try:
        out = extract_service.propose_patches(
            root,
            args["slug"],
            args["node_id"],
            _candidate_raw([(args["kind"], entry)]),
            origin=_origin_of(client),
            dry_run=not confirm,
        )
    except extract_service.ExtractError as exc:
        raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
    return {"channel": "propose_state", "requires_confirm": True, **out}


def _handle_stage_draft(
    args: dict[str, Any], root: Path, read_only: bool, *, allow_candidates: bool, client: str | None
) -> dict[str, Any]:
    from ...services.fiction import extract_service

    confirm = bool(args.get("confirm", False))
    _candidate_guard("stage_draft", read_only, confirm, allow_candidates)
    items: list[tuple[str, dict[str, Any]]] = []
    for idx, item in enumerate(args["entries"]):
        if not isinstance(item, dict):
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}] 必须是对象")
        kind, entry = item.get("kind"), item.get("entry")
        if kind not in _PROPOSAL_KIND_TO_ENTRIES:
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}].kind 取值非法: {kind!r}")
        if not isinstance(entry, dict) or not entry:
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}].entry 必须是非空对象")
        items.append((str(kind), entry))
    try:
        out = extract_service.propose_patches(
            root,
            args["slug"],
            args["node_id"],
            _candidate_raw(items),
            origin=_origin_of(client),
            dry_run=not confirm,
        )
    except extract_service.ExtractError as exc:
        raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
    return {"channel": "stage_draft", "requires_confirm": True, **out}


BOOK_HANDLERS = {
    "book_list": _handle_book_list,
    "book_tree": _handle_book_tree,
    "book_read_node": _handle_book_read_node,
    "book_context": _handle_book_context,
    "codex_query": _handle_codex_query,
    "hooks_list": _handle_hooks_list,
    "propose_state": _handle_propose_state,
    "stage_draft": _handle_stage_draft,
}
