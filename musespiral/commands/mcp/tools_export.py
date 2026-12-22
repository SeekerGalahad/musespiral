"""MCP 生图与多平台本地打包处理器 + 预算查询（自 mcp/tools.py 拆分）。"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ...infra.ai import budget as ai_budget
from ...infra.ai import usage as ai_usage
from ...services import (
    articles_service,
    media_gen_service,
    media_prompt_service,
    pack_service,
)

# MCP 平台名 → pack_service 内部平台码映射
_MCP_TO_PACK_PLATFORM: dict[str, str] = {
    "wechat": "mp",
    "xiaohongshu": "xhs",
    "zhihu": "zhihu",
    "juejin": "juejin",
    "channels": "channels",
    "douyin": "douyin",
    "bilibili": "bilibili",
}


def budget_remaining_calls() -> int | None:
    """估算当日剩余 AI 调用额度（无法计算或无上限时返回 None）。"""
    try:
        cfg = ai_budget.load()
        daily_limit = cfg.get("daily_calls")
        if not isinstance(daily_limit, int) or daily_limit <= 0:
            return None
        today_prefix = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        used = sum(
            1
            for row in ai_usage.read_all()
            if str(row.get("ts") or "").startswith(today_prefix) and row.get("cache_hit") is not True
        )
        return max(0, daily_limit - used)
    except Exception:
        return None


def _handle_generate_image(args: dict[str, Any], _root: Path, read_only: bool) -> dict[str, Any]:
    prompt: str = args["prompt"]
    confirm: bool = args.get("confirm", False)
    aspect_ratio: str = args.get("aspect_ratio", "16:9")
    prompt_id: str | None = args.get("prompt_id")
    values: dict[str, str] | None = args.get("values")
    base_preview_id: str | None = args.get("base_preview_id")
    adopt_to_collection: str | None = args.get("adopt_to_collection")

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 generate_image(confirm=true)")

    resolved_prompt = prompt
    if prompt_id:
        plan = media_prompt_service.generation_plan(prompt_id, values=values or {})
        if isinstance(plan, dict) and plan.get("prompt"):
            resolved_prompt = str(plan["prompt"])

    mode = "edit" if base_preview_id else "generate"

    if not confirm:
        return {
            "dry_run": True,
            "resolved_prompt": resolved_prompt,
            "aspect_ratio": aspect_ratio,
            "mode": mode,
            "budget_remaining": budget_remaining_calls(),
            "requires_confirm": True,
        }

    preview_res = media_gen_service.preview(
        resolved_prompt,
        aspect_ratio=aspect_ratio,
        prompt_id=prompt_id or "",
        values=values,
        op="edit" if base_preview_id else None,
        parent_preview_id=base_preview_id or "",
        edit_instruction=resolved_prompt if base_preview_id else "",
    )
    preview_id = str(preview_res.get("preview_id") or "")
    adopted_material_id: str | None = None
    if adopt_to_collection and preview_id:
        adopted = media_gen_service.adopt(preview_id, collection_name=adopt_to_collection)
        if isinstance(adopted, dict):
            mat_obj = adopted.get("material")
            if isinstance(mat_obj, dict) and mat_obj.get("id"):
                adopted_material_id = str(mat_obj["id"])
            elif adopted.get("id"):
                adopted_material_id = str(adopted["id"])

    return {
        "dry_run": False,
        "preview_id": preview_id,
        "preview_url": str(preview_res.get("preview_url") or f"/api/media/preview?id={preview_id}"),
        "width": int(preview_res.get("width") or 0),
        "height": int(preview_res.get("height") or 0),
        "adopted_material_id": adopted_material_id,
    }


def _handle_export_pack(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    rel_path: str = args["path"]
    requested_platforms: list[str] | None = args.get("platforms")
    confirm: bool = args.get("confirm", False)

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 export_pack(confirm=true)")

    root_resolved = root.expanduser().resolve()
    target = articles_service.resolve_article_path(root_resolved, rel_path, must_exist=True)
    rel_normalized = target.relative_to(root_resolved).as_posix()

    platforms = requested_platforms if requested_platforms else ["wechat", "xiaohongshu", "zhihu"]
    warnings: list[str] = []

    if not confirm:
        planned_files: list[str] = []
        first_pack_dir = ""
        for plat in platforms:
            code = _MCP_TO_PACK_PLATFORM.get(plat, plat)
            pack_dir = target.parent / f"{target.stem}.{code}.pack"
            pack_rel = pack_dir.relative_to(root_resolved).as_posix()
            if not first_pack_dir:
                first_pack_dir = pack_rel
            planned_files.extend(
                [
                    f"{pack_rel}/README.md",
                    f"{pack_rel}/payload.md",
                    f"{pack_rel}/checks.txt",
                ]
            )
        return {
            "dry_run": True,
            "path": rel_normalized,
            "pack_dir": first_pack_dir,
            "platforms": platforms,
            "files": planned_files,
            "warnings": warnings,
        }

    generated_files: list[str] = []
    first_pack_dir = ""
    for plat in platforms:
        code = _MCP_TO_PACK_PLATFORM.get(plat, plat)
        try:
            pack_dir = pack_service.build_pack_for(target, code, overwrite=True)
        except Exception as exc:
            warnings.append(f"{plat}: {exc}")
            continue
        pack_rel = pack_dir.resolve().relative_to(root_resolved).as_posix()
        if not first_pack_dir:
            first_pack_dir = pack_rel
        for f in sorted(pack_dir.rglob("*")):
            if f.is_file():
                generated_files.append(f.resolve().relative_to(root_resolved).as_posix())

    return {
        "dry_run": False,
        "path": rel_normalized,
        "pack_dir": first_pack_dir,
        "platforms": platforms,
        "files": generated_files,
        "warnings": warnings,
    }


EXPORT_HANDLERS = {
    "generate_image": _handle_generate_image,
    "export_pack": _handle_export_pack,
}
