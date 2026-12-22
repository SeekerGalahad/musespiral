"""MCP 高阶媒体与研究工具（Wave 1 · Phase 1A：薄转发层）。

将 Wave D-1 / P2 已落地的 4 项高价值服务以标准 MCP 工具暴露给外部客户端
（Cursor / Claude Code / Obsidian），严格遵守只读优先与写/计费确认闸门：

  1. `material_highlights` (L0 纯只读，`--read-only` 可用：查单素材锚定高光或跨素材精选)
  2. `evidence_matrix_run` (L2 AI 多源证据矩阵：默认 confirm=false 仅 Dry-Run 预览；
                            confirm=true 受 `--read-only` 拒绝)
  3. `xhs_deck_build`      (L1/L2 小红书多页图卡大纲构建：默认 confirm=false 仅 Dry-Run；
                            confirm=true 受 `--read-only` 拒绝)
  4. `video_status`        (L0 纯只读，`--read-only` 可用：查文章讲解视频产物与分镜状态)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.agent.plans_builtin import PLAN_EVIDENCE_MATRIX
from ...core.visual.cards import deck as deck_core
from ...services import articles_service, materials_service, video_service, xhs_deck_service
from ...services.materials import highlights_service
from .protocol import INVALID_PARAMS, JsonRpcError

__all__ = ["MEDIA_HANDLERS", "MEDIA_TOOL_DEFINITIONS"]

_DEFAULT_MATRIX_COLUMNS = ["核心方法", "关键差异", "适用场景"]

MEDIA_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "material_highlights",
        "description": "查询素材文内高光摘录（提供 material_id 返回单素材带锚定状态的高光；省略则跨素材检索精选，纯只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "material_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "可选：指定素材 ID，返回该素材锚定后的全部高光",
                },
                "query": {
                    "type": "string",
                    "description": "可选：跨素材检索时按摘录/批注子串过滤",
                },
                "color": {
                    "type": "string",
                    "description": "可选：按高光色标过滤（如 amber / jade / vermilion）",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "evidence_matrix_run",
        "description": "对多篇素材运行反幻觉多源证据对比矩阵（evidence_matrix_v1；默认 confirm=false 仅返回 Dry-Run 计划，零计费）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "material_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": "参与对比的素材 ID 列表（2–12 篇）",
                },
                "topic": {
                    "type": "string",
                    "minLength": 1,
                    "description": "对比分析主题（≤120 字）",
                },
                "columns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 4,
                    "description": "对比维度列名（2–4 列，默认：核心方法/关键差异/适用场景）",
                },
                "include_summary": {
                    "type": "boolean",
                    "default": True,
                    "description": "是否生成跨源分歧综述",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "AI 计费闸门：false=仅返回 Dry-Run 预算预览；true=真实执行矩阵抽取（受 --read-only 拒绝）",
                },
            },
            "required": ["material_ids", "topic"],
            "additionalProperties": False,
        },
    },
    {
        "name": "xhs_deck_build",
        "description": "从文章构建小红书多页图卡 Deck 大纲（默认 confirm=false 仅 Dry-Run 预览；confirm=true 写入本地 deck.json）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "相对于 --root 的文章路径",
                },
                "mode": {
                    "type": "string",
                    "enum": ["deterministic", "ai"],
                    "default": "deterministic",
                    "description": "deterministic=零 LLM 规则拆页；ai=调用 LLM 生成拆页大纲",
                },
                "theme": {
                    "type": "string",
                    "default": deck_core.DEFAULT_THEME,
                    "description": "卡片配色主题名",
                },
                "ratio": {
                    "type": "string",
                    "enum": ["3:4", "4:5", "1:1"],
                    "default": deck_core.DEFAULT_RATIO,
                    "description": "画幅比例（默认 3:4）",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "写盘/AI 闸门：false=仅返回 Dry-Run 预览；true=写入本地 deck.json（受 --read-only 拒绝）",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "video_status",
        "description": "查询指定文章的讲解视频渲染状态、MP4/SRT 产物与分镜概览（纯只读，零 LLM）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "相对于 --root 的文章路径",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
]


def _handle_material_highlights(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    material_id = args.get("material_id")
    if material_id:
        try:
            return highlights_service.anchored_highlights(str(material_id))
        except ValueError as exc:
            raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
    return {
        "ok": True,
        **highlights_service.list_all_highlights(
            q=str(args.get("query") or ""),
            color=str(args.get("color") or ""),
            limit=max(1, min(int(args.get("limit", 50)), 200)),
        ),
    }


def _handle_evidence_matrix_run(args: dict[str, Any], _root: Path, read_only: bool) -> dict[str, Any]:
    raw_ids = [str(m).strip() for m in (args.get("material_ids") or []) if str(m).strip()]
    if not (2 <= len(raw_ids) <= 12):
        raise JsonRpcError(INVALID_PARAMS, "material_ids 必须包含 2–12 篇有效素材 ID")
    topic = str(args.get("topic") or "").strip()
    if not topic or len(topic) > 120:
        raise JsonRpcError(INVALID_PARAMS, "topic 必须为 1–120 字非空字符串")
    cols_raw = args.get("columns")
    columns = [str(c).strip() for c in cols_raw if str(c).strip()] if cols_raw else list(_DEFAULT_MATRIX_COLUMNS)
    if not (2 <= len(columns) <= 4):
        raise JsonRpcError(INVALID_PARAMS, "columns 列数必须为 2–4 列")
    include_summary = bool(args.get("include_summary", True))
    confirm = bool(args.get("confirm", False))

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 evidence_matrix_run(confirm=true)")

    missing = [mid for mid in raw_ids if materials_service.get_material(mid) is None]
    if missing:
        raise ValueError(f"素材不存在: {', '.join(missing)}")

    planned_calls = len(raw_ids) + (1 if include_summary else 0)
    if not confirm:
        return {
            "dry_run": True,
            "requires_confirm": True,
            "plan": PLAN_EVIDENCE_MATRIX,
            "topic": topic,
            "columns": columns,
            "material_ids": raw_ids,
            "include_summary": include_summary,
            "planned_llm_calls": planned_calls,
        }

    from ...services import agent_service

    params = {
        "topic": topic,
        "columns": "|".join(columns),
        "include_summary": "1" if include_summary else "0",
    }
    created = agent_service.create_run(PLAN_EVIDENCE_MATRIX, raw_ids, params=params)
    meta = agent_service._execute(
        created["run_id"],
        created["plan"],
        created["ctx"],
        created["material_ids"],
        chat_fn=None,
        ai_cfg=created.get("ai_cfg"),
    )
    detail = agent_service.read_run(created["run_id"]) or {}
    return {
        "dry_run": False,
        "run_id": created["run_id"],
        "status": meta.get("status"),
        "matrix": detail.get("matrix"),
        "error": meta.get("error"),
    }


def _handle_xhs_deck_build(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    rel_path = str(args["path"])
    mode = str(args.get("mode", "deterministic"))
    theme = str(args.get("theme") or deck_core.DEFAULT_THEME)
    ratio = str(args.get("ratio") or deck_core.DEFAULT_RATIO)
    confirm = bool(args.get("confirm", False))

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 xhs_deck_build(confirm=true)")

    root_resolved = root.expanduser().resolve()
    target = articles_service.resolve_article_path(root_resolved, rel_path, must_exist=True)
    rel_normalized = target.relative_to(root_resolved).as_posix()

    if not confirm:
        existing = xhs_deck_service.load_deck(target)
        existing_slides = len(existing.get("slides") or []) if isinstance(existing, dict) else 0
        return {
            "dry_run": True,
            "requires_confirm": True,
            "path": rel_normalized,
            "mode": mode,
            "theme": theme,
            "ratio": ratio,
            "existing_slides": existing_slides,
            "planned_llm_calls": 1 if mode == "ai" else 0,
        }

    res = xhs_deck_service.build_deck(
        target,
        mode=mode,
        theme=theme,
        ratio=ratio,
        article_rel=rel_normalized,
    )
    deck_obj = (
        res.get("deck")
        if isinstance(res, dict) and isinstance(res.get("deck"), dict)
        else res
    )
    slides = deck_obj.get("slides") if isinstance(deck_obj, dict) else []
    return {
        "dry_run": False,
        "path": rel_normalized,
        "mode": mode,
        "slide_count": len(slides) if isinstance(slides, list) else 0,
        "deck": deck_obj,
    }


def _handle_video_status(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    root_resolved = root.expanduser().resolve()
    target = articles_service.resolve_article_path(root_resolved, str(args["path"]), must_exist=True)
    rel_normalized = target.relative_to(root_resolved).as_posix()
    status = video_service.video_status(target)
    return {"path": rel_normalized, **status}


MEDIA_HANDLERS = {
    "material_highlights": _handle_material_highlights,
    "evidence_matrix_run": _handle_evidence_matrix_run,
    "xhs_deck_build": _handle_xhs_deck_build,
    "video_status": _handle_video_status,
}
