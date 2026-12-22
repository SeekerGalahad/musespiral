"""MCP v1.2 工具模块（轨道 D1 + D2，7 个工具，严控 ≤ 400 行）。

对齐 v1.1 核心能力与跨仓资讯雷达飞轮：
  1. `studio_home_summary`       (L0 只读：`--read-only` 可用，工作台首页聚合摘要)
  2. `list_style_dna`            (L0 只读：`--read-only` 可用，列出全部 Style DNA)
  3. `bind_style_dna`            (L1 写入：默认 confirm=false 仅 Dry-Run；confirm=true 受 `--read-only` 拒绝)
  4. `list_writing_constraints`  (L0 只读：`--read-only` 可用，列出读者反馈写作约束)
  5. `distill_feedback_draft`    (L0/L2 零落盘草稿：绝不写盘；use_ai=true 受 `--read-only` 拒绝)
  6. `preview_video_storyboard`  (L0 只读：`--read-only` 可用，文章分镜预览与微调合并)
  7. `import_radar_digest`       (L1 写入：默认 confirm=false/dry_run=true 仅预览；confirm=true 受 `--read-only` 拒绝，硬隔离敏感归档)
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from ...core.radar_bridge import DEFAULT_TIERS, VALID_TIERS
from ...core.video.storyboard import VIDEO_RATIOS
from ...infra.ai import usage as usage_mod
from ...jobs.store import JobStore
from ...services import (
    articles_service,
    feedback_loop_service,
    materials_service,
    radar_bridge_service,
    style_dna_service,
    video_storyboard_service,
)
from ...services.book import store as book_store
from .protocol import INVALID_PARAMS, JsonRpcError

__all__ = ["V12_HANDLERS", "V12_TOOL_DEFINITIONS"]

V12_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "studio_home_summary",
        "description": "获取工作台今日汇总（最近文章/书稿、活跃任务、未读素材数与今日 AI 用量统计，纯只读零密钥）",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_style_dna",
        "description": "列出全部已保存的创作风格基因（Style DNA）及默认基因 ID（纯只读）",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "bind_style_dna",
        "description": "将指定 Style DNA 绑定到文章 frontmatter 或书稿 book.yaml（传空 dna_id 解绑；默认 confirm=false 仅 Dry-Run）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dna_id": {"type": "string", "description": "要绑定的 Style DNA ID；空串表示解绑"},
                "target_type": {"type": "string", "enum": ["article", "book"], "description": "绑定目标类型"},
                "target_id": {"type": "string", "minLength": 1, "description": "文章相对路径或书稿 slug"},
                "confirm": {"type": "boolean", "default": False, "description": "写盘确认闸门（受 --read-only 拒绝）"},
            },
            "required": ["target_type", "target_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_writing_constraints",
        "description": "列出读者反馈晋升沉淀的写作约束规则（纯只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "enabled_only": {"type": "boolean", "default": False, "description": "是否仅返回启用中的约束"},
                "scope": {"type": "string", "description": "可选：按适用范围过滤（global/article/book）"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "distill_feedback_draft",
        "description": "从读者反馈素材或原文提炼候选写作约束与下期选题草稿（严格零落盘，供人类审阅）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "feedback_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 30},
                "raw_text": {"type": "string", "description": "可选：直接传入的读者评论/反馈原文"},
                "use_ai": {"type": "boolean", "default": False, "description": "false=本地规则提炼；true=LLM 提炼（受 --read-only 拒绝）"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "preview_video_storyboard",
        "description": "前置预览文章的讲解视频确定性分镜切卡、已保存微调与 Style DNA 视频默认参数（纯只读零渲染）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "article": {"type": "string", "minLength": 1, "description": "相对于 --root 的文章路径"},
                "ratio": {"type": "string", "enum": list(VIDEO_RATIOS), "default": "16:9"},
                "theme": {"type": "string", "default": "lapis"},
            },
            "required": ["article"],
            "additionalProperties": False,
        },
    },
    {
        "name": "import_radar_digest",
        "description": "将 knowledge-hub 资讯雷达日报（仅合规条目，硬拒绝 99-敏感归档）预览或幂等导入素材池",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "可选：资讯雷达文件或目录路径"},
                "date": {"type": "string", "description": "可选：YYYY-MM-DD 日期"},
                "tiers": {"type": "array", "items": {"type": "string", "enum": list(VALID_TIERS)}, "maxItems": 4},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 15},
                "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
                "dry_run": {"type": "boolean", "default": False, "description": "true=强制仅预览不写盘"},
                "confirm": {"type": "boolean", "default": False, "description": "写盘确认闸门（受 --read-only 拒绝）"},
            },
            "additionalProperties": False,
        },
    },
]


def _today_usage_totals() -> dict[str, Any]:
    today_prefix = date.today().isoformat()
    totals = {"calls": 0, "hits": 0, "chars_in": 0, "chars_out": 0, "tokens_in": 0, "tokens_out": 0}
    try:
        rows = usage_mod.read_all()
    except Exception:  # noqa: BLE001
        rows = []
    for row in rows:
        ts = row.get("ts")
        if not isinstance(ts, str) or ts[:10] != today_prefix:
            continue
        if row.get("cache_hit") is True:
            totals["hits"] += 1
            continue
        totals["calls"] += 1
        for k in ("chars_in", "chars_out", "tokens_in", "tokens_out"):
            try:
                totals[k] += max(int(row.get(k) or 0), 0)
            except (TypeError, ValueError):
                continue
    total_events = totals["calls"] + totals["hits"]
    return {**totals, "cache_hit_rate": round(totals["hits"] / total_events, 3) if total_events else 0.0}


def _handle_studio_home_summary(_args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    root_resolved = root.expanduser().resolve()
    art_res = articles_service.list_articles(root_resolved)
    articles = art_res.get("items") or art_res.get("articles") or []
    recent_articles = [
        {"path": str(a.get("path") or ""), "title": str(a.get("title") or a.get("path") or ""), "status": str(a.get("status") or "draft")}
        for a in articles[:5]
        if isinstance(a, dict)
    ]
    pending_review = sum(1 for a in articles if isinstance(a, dict) and str(a.get("status") or "draft") == "draft")

    try:
        books = book_store.list_books(root_resolved)
    except Exception:  # noqa: BLE001
        books = []
    recent_books = [
        {"slug": str(b.get("slug") or ""), "title": str(b.get("title") or b.get("slug") or ""), "chars": int(b.get("chars") or 0)}
        for b in books[:3]
        if isinstance(b, dict)
    ]

    try:
        mats = materials_service.list_materials()
        unread_materials = sum(1 for m in mats if isinstance(m, dict) and not (m.get("triage") or {}).get("read"))
    except Exception:  # noqa: BLE001
        unread_materials = 0

    try:
        jobs = JobStore().list_jobs(limit=20)
    except Exception:  # noqa: BLE001
        jobs = []
    active_jobs = [
        {"id": j.get("id"), "kind": j.get("kind"), "status": j.get("status")}
        for j in jobs
        if isinstance(j, dict) and j.get("status") in ("queued", "running")
    ]

    return {
        "ok": True,
        "recent_articles": recent_articles,
        "recent_books": recent_books,
        "active_jobs": active_jobs[:10],
        "counts": {
            "unread_materials": unread_materials,
            "pending_review": pending_review,
            "total_articles": len(articles),
            "total_books": len(books),
            "active_jobs": len(active_jobs),
        },
        "today_usage": _today_usage_totals(),
    }


def _handle_list_style_dna(_args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    return style_dna_service.list_style_dna()


def _resolve_book_dir(root: Path, slug: str) -> Path:
    clean = slug.strip()
    if not clean or "/" in clean or "\\" in clean or clean in (".", ".."):
        raise JsonRpcError(INVALID_PARAMS, f"非法书稿 slug: {slug!r}")
    root_resolved = root.expanduser().resolve()
    book_dir = (root_resolved / clean).resolve()
    try:
        book_dir.relative_to(root_resolved)
    except ValueError:
        raise JsonRpcError(INVALID_PARAMS, f"书稿路径越界: {slug!r}") from None
    if not book_dir.is_dir():
        raise ValueError(f"书稿目录不存在: {clean}")
    return book_dir


def _handle_bind_style_dna(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    dna_id = str(args.get("dna_id") or "").strip() or None
    target_type = str(args["target_type"])
    target_id = str(args["target_id"]).strip()
    confirm = bool(args.get("confirm", False))

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 bind_style_dna(confirm=true)")

    root_resolved = root.expanduser().resolve()
    article_path: Path | None = None
    book_dir: Path | None = None
    if target_type == "article":
        article_path = articles_service.resolve_article_path(root_resolved, target_id, must_exist=True)
        normalized_target = article_path.relative_to(root_resolved).as_posix()
    else:
        book_dir = _resolve_book_dir(root_resolved, target_id)
        normalized_target = book_dir.name

    if not confirm:
        return {
            "dry_run": True,
            "requires_confirm": True,
            "dna_id": dna_id,
            "target_type": target_type,
            "target_id": normalized_target,
        }

    res = style_dna_service.bind_style_dna(dna_id, article_path=article_path, book_dir=book_dir)
    return {"dry_run": False, "target_type": target_type, "target_id": normalized_target, **res}


def _handle_list_writing_constraints(
    args: dict[str, Any], _root: Path, _read_only: bool
) -> dict[str, Any]:
    return feedback_loop_service.list_constraints(
        enabled_only=bool(args.get("enabled_only", False)),
        scope=str(args.get("scope") or "").strip() or None,
    )


def _handle_distill_feedback_draft(
    args: dict[str, Any], _root: Path, read_only: bool
) -> dict[str, Any]:
    use_ai = bool(args.get("use_ai", False))
    if use_ai and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 distill_feedback_draft(use_ai=true)")
    feedback_ids = args.get("feedback_ids")
    res = feedback_loop_service.distill_actions(
        feedback_ids=list(feedback_ids) if isinstance(feedback_ids, list) else None,
        raw_text=str(args.get("raw_text") or ""),
        use_ai=use_ai,
    )
    return {**res, "persisted": False}


def _handle_preview_video_storyboard(
    args: dict[str, Any], root: Path, _read_only: bool
) -> dict[str, Any]:
    root_resolved = root.expanduser().resolve()
    target = articles_service.resolve_article_path(root_resolved, str(args["article"]), must_exist=True)
    rel_normalized = target.relative_to(root_resolved).as_posix()
    return video_storyboard_service.preview_storyboard(
        target,
        article_rel=rel_normalized,
        ratio=str(args.get("ratio") or "16:9"),
        theme=str(args.get("theme") or "lapis"),
    )


def _handle_import_radar_digest(
    args: dict[str, Any], _root: Path, read_only: bool
) -> dict[str, Any]:
    dry_run_flag = bool(args.get("dry_run", False))
    confirm = bool(args.get("confirm", False))
    will_write = confirm and not dry_run_flag
    if will_write and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 import_radar_digest(confirm=true)")

    res = radar_bridge_service.import_radar_digest(
        args.get("source"),
        date=args.get("date"),
        tiers=args.get("tiers") or list(DEFAULT_TIERS),
        limit=int(args.get("limit", 15)),
        dry_run=not will_write,
        tags=args.get("tags") or [],
    )
    if not will_write:
        res["requires_confirm"] = not dry_run_flag
    return res


V12_HANDLERS = {
    "studio_home_summary": _handle_studio_home_summary,
    "list_style_dna": _handle_list_style_dna,
    "bind_style_dna": _handle_bind_style_dna,
    "list_writing_constraints": _handle_list_writing_constraints,
    "distill_feedback_draft": _handle_distill_feedback_draft,
    "preview_video_storyboard": _handle_preview_video_storyboard,
    "import_radar_digest": _handle_import_radar_digest,
}
