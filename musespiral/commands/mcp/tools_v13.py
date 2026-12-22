"""MCP v1.3 工具模块（轨道 E1 + E2，2 个工具，严控 ≤ 250 行）。

  1. `draft_from_radar`          (L1 写入：默认 confirm=false 仅 Dry-Run；confirm=true 受 `--read-only` 拒绝，永只产 status: draft，硬隔离敏感归档)
  2. `manage_writing_constraint` (L1 写入：Wave 2 接入启用/暂停/更新/删除读者反馈写作约束；默认 confirm=false 仅 Dry-Run)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.radar_bridge import DEFAULT_TIERS, VALID_TIERS
from ...services import feedback_loop_service, radar_bridge_service, style_dna_service

__all__ = ["V13_HANDLERS", "V13_TOOL_DEFINITIONS"]

V13_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "draft_from_radar",
        "description": "从 knowledge-hub 资讯雷达合规条目串联 Style DNA 与读者反馈写作约束，生成 status: draft 文章初稿（默认 confirm=false 仅 Dry-Run，硬拒绝 99-敏感归档）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "可选：资讯雷达文件或目录路径"},
                "date": {"type": "string", "description": "可选：YYYY-MM-DD 日期"},
                "tiers": {"type": "array", "items": {"type": "string", "enum": list(VALID_TIERS)}, "maxItems": 4},
                "topic_index": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0},
                "uri": {"type": "string", "description": "可选：按精确条目 uri 定位（优先于 topic_index）"},
                "style_dna_id": {"type": "string", "description": "可选：指定 Style DNA ID（缺省使用默认基因）"},
                "use_ai": {"type": "boolean", "default": False, "description": "false=确定性结构化初稿；true=调用 AI 起稿（受 --read-only 拒绝）"},
                "confirm": {"type": "boolean", "default": False, "description": "写盘确认闸门（受 --read-only 拒绝）"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "manage_writing_constraint",
        "description": "启用、暂停、修订或删除已采纳的读者反馈写作约束（默认 confirm=false 仅 Dry-Run，写入受 --read-only 拒绝）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "minLength": 1, "description": "目标写作约束 ID"},
                "action": {"type": "string", "enum": ["enable", "disable", "update", "delete"], "description": "治理动作"},
                "rule_text": {"type": "string", "description": "可选：action=update 时的修订规则正文（1-240 字）"},
                "scope": {"type": "string", "description": "可选：action=update 时的适用作用域"},
                "confirm": {"type": "boolean", "default": False, "description": "写盘确认闸门（受 --read-only 拒绝）"},
            },
            "required": ["id", "action"],
            "additionalProperties": False,
        },
    },
]


def _handle_draft_from_radar(
    args: dict[str, Any], root: Path, read_only: bool
) -> dict[str, Any]:
    confirm = bool(args.get("confirm", False))
    use_ai = bool(args.get("use_ai", False))
    if (confirm or use_ai) and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 draft_from_radar 写入或 AI 调用")

    tiers = args.get("tiers") or list(DEFAULT_TIERS)
    topic_index = int(args.get("topic_index", 0))
    uri = str(args.get("uri") or "").strip() or None
    style_dna_id = str(args.get("style_dna_id") or "").strip() or None

    if not confirm:
        prev = radar_bridge_service.preview_radar_digest(
            args.get("source"),
            date=args.get("date"),
            tiers=tiers,
            limit=max(50 if uri else 15, topic_index + 1),
        )
        items = prev.get("items") or []
        chosen = None
        if uri:
            for it in items:
                if str(it.get("uri") or "") == uri:
                    chosen = it
                    break
            if chosen is None:
                raise ValueError(f"资讯雷达日报内未找到指定条目 uri: {uri}")
        else:
            if not items or topic_index >= len(items):
                raise ValueError(f"topic_index 越界: {topic_index}")
            chosen = items[topic_index]

        dna_list = style_dna_service.list_style_dna()
        resolved_dna_id = style_dna_id or dna_list.get("default_id")
        constraints = (feedback_loop_service.list_constraints(enabled_only=True).get("items") or [])
        return {
            "ok": True,
            "dry_run": True,
            "requires_confirm": True,
            "status": "draft",
            "source_file": prev.get("source_file"),
            "date": prev.get("date"),
            "title": chosen.get("title"),
            "uri": chosen.get("uri"),
            "style_dna_id": resolved_dna_id,
            "applied_constraint_ids": [str(c.get("id")) for c in constraints if isinstance(c, dict) and c.get("id")],
        }

    res = radar_bridge_service.draft_from_radar(
        root,
        path_or_dir=args.get("source"),
        date=args.get("date"),
        tiers=tiers,
        topic_index=topic_index,
        uri=uri,
        style_dna_id=style_dna_id,
        use_ai=use_ai,
    )
    return {"dry_run": False, **res}


def _handle_manage_writing_constraint(
    args: dict[str, Any], _root: Path, read_only: bool
) -> dict[str, Any]:
    cid = str(args["id"]).strip()
    action = str(args["action"]).strip()
    confirm = bool(args.get("confirm", False))
    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 manage_writing_constraint(confirm=true)")

    all_items = (feedback_loop_service.list_constraints(enabled_only=False).get("items") or [])
    target = next((it for it in all_items if isinstance(it, dict) and it.get("id") == cid), None)
    if target is None:
        raise ValueError(f"未找到指定写作约束: {cid}")

    if not confirm:
        return {
            "ok": True,
            "dry_run": True,
            "requires_confirm": True,
            "id": cid,
            "action": action,
            "current": target,
        }

    if action == "delete":
        res = feedback_loop_service.delete_constraint(cid)
        return {"dry_run": False, "action": action, **res}
    if action == "enable":
        res = feedback_loop_service.update_constraint(cid, enabled=True)
        return {"dry_run": False, "action": action, **res}
    if action == "disable":
        res = feedback_loop_service.update_constraint(cid, enabled=False)
        return {"dry_run": False, "action": action, **res}
    res = feedback_loop_service.update_constraint(
        cid,
        rule_text=args.get("rule_text"),
        scope=args.get("scope"),
    )
    return {"dry_run": False, "action": action, **res}


V13_HANDLERS = {
    "draft_from_radar": _handle_draft_from_radar,
    "manage_writing_constraint": _handle_manage_writing_constraint,
}
