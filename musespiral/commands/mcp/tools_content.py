"""MCP 内容/素材/文风/文章/编审 6 个只读与分析处理器（自 mcp/tools.py 拆分）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ... import config
from ...core.content.parser import parse_article
from ...core.quality import checks as quality_checks
from ...infra import embedding
from ...services import (
    articles_service,
    material_body,
    materials_service,
    search_service,
)
from .tools_export import budget_remaining_calls


def _handle_search_materials(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    query: str = args["query"]
    mode: str = args.get("mode", "hybrid")
    limit: int = args.get("limit", 10)
    material_type: str | None = args.get("material_type")
    tag: str | None = args.get("tag")

    fetch_limit = min(limit * 4, 100) if (material_type or tag) else limit
    mode_used = mode
    degraded = False

    if mode == "keyword":
        raw_items = search_service.keyword_search(query, limit=fetch_limit)
    elif mode == "semantic":
        try:
            raw_items = search_service.semantic_search(query, limit=fetch_limit)
        except embedding.EmbeddingError:
            raw_items = search_service.keyword_search(query, limit=fetch_limit)
            mode_used = "keyword"
            degraded = True
    else:
        if not search_service.semantic_ready():
            mode_used = "keyword"
            degraded = True
        raw_items = search_service.hybrid_search(query, limit=fetch_limit)

    items: list[dict[str, Any]] = []
    for row in raw_items:
        if material_type and str(row.get("type") or "") != material_type:
            continue
        row_tags = row.get("tags") if isinstance(row.get("tags"), list) else []
        if tag and tag not in row_tags:
            continue
        snippet = ""
        mat = materials_service.get_material(str(row.get("id") or ""))
        if isinstance(mat, dict):
            payload = mat.get("payload") or {}
            raw_text = str(payload.get("text") or payload.get("summary") or "").strip()
            snippet = raw_text[:240]
        items.append(
            {
                "id": row.get("id"),
                "title": row.get("title", ""),
                "type": row.get("type", ""),
                "score": row.get("score"),
                "snippet": snippet,
                "tags": row_tags,
                "source_url": row.get("uri", ""),
                "created_at": row.get("fetched_at") or "",
            }
        )
        if len(items) >= limit:
            break

    return {
        "mode_used": mode_used,
        "degraded": degraded,
        "total": len(items),
        "items": items,
    }


def _handle_read_material(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    material_id: str = args["material_id"]
    max_chars: int = args.get("max_chars", 12000)

    mat = materials_service.get_material(material_id)
    if mat is None:
        raise ValueError(f"素材不存在: {material_id}")

    try:
        full_content = material_body.material_text(mat)
    except material_body.MaterialTextError:
        payload = mat.get("payload") or {}
        full_content = str(payload.get("summary") or payload.get("text") or "")

    total_chars = len(full_content)
    truncated = total_chars > max_chars
    content = full_content[:max_chars] if truncated else full_content

    origin = mat.get("origin") or {}
    triage = mat.get("triage") or {}
    tags = triage.get("tags") if isinstance(triage.get("tags"), list) else []

    return {
        "id": mat.get("id", material_id),
        "title": str(origin.get("title") or ""),
        "type": str(mat.get("type") or ""),
        "tags": [str(t) for t in tags],
        "source_url": str(origin.get("uri") or ""),
        "confidence": triage.get("confidence"),
        "verified": bool(triage.get("verified", False)),
        "content": content,
        "truncated": truncated,
        "total_chars": total_chars,
    }


def _handle_get_voice_profile(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    profile_name: str | None = args.get("profile")

    # 优先委托 B4 services/voice_service.py::load_voice_profile
    try:
        from ...services import voice_service  # type: ignore[attr-defined]

        loader = getattr(voice_service, "load_voice_profile", None)
        if callable(loader):
            loaded = loader(profile_name) if profile_name else loader()
            if isinstance(loaded, dict) and loaded:
                raw_source = str(loaded.get("source") or "VOICE.md").strip()
                is_legacy = bool(loaded.get("legacy_fallback", False)) or (
                    "style_samples" in raw_source.lower() or raw_source.lower() == "none"
                )
                norm_source = "style_samples.md" if is_legacy else "VOICE.md"
                raw_md = str(loaded.get("raw_markdown") or loaded.get("raw") or "")
                if not raw_md:
                    fallback_file = (
                        config.home_dir() / "style_samples.md"
                        if is_legacy
                        else config.home_dir() / "VOICE.md"
                    )
                    if fallback_file.is_file():
                        raw_md = fallback_file.read_text(encoding="utf-8")
                return {
                    "source": norm_source,
                    "legacy_fallback": is_legacy,
                    "profile": str(loaded.get("profile") or profile_name or "default"),
                    "persona": str(loaded.get("persona") or ""),
                    "target_sentence_len": list(loaded.get("target_sentence_len") or [12, 28]),
                    "banned_words": list(loaded.get("banned_words") or []),
                    "rhetoric_habits": list(loaded.get("rhetoric_habits") or []),
                    "raw_markdown": raw_md,
                }
    except ImportError:
        pass
    except FileNotFoundError:
        pass

    # 若 VOICE.md 存在但 voice_service 尚未合入，直接读取 VOICE.md
    voice_path = config.home_dir() / "VOICE.md"
    if voice_path.is_file():
        return {
            "source": "VOICE.md",
            "legacy_fallback": False,
            "profile": profile_name or "default",
            "persona": "",
            "target_sentence_len": [12, 28],
            "banned_words": [],
            "rhetoric_habits": [],
            "raw_markdown": voice_path.read_text(encoding="utf-8"),
        }

    # 自动降级读取 ~/.musespiral/style_samples.md
    legacy_path = config.home_dir() / "style_samples.md"
    raw_md = legacy_path.read_text(encoding="utf-8") if legacy_path.is_file() else ""
    return {
        "source": "style_samples.md",
        "legacy_fallback": True,
        "profile": profile_name or "default",
        "persona": "",
        "target_sentence_len": [12, 28],
        "banned_words": [],
        "rhetoric_habits": [],
        "raw_markdown": raw_md,
    }


def _handle_list_articles(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    return articles_service.list_articles(
        root,
        status=args.get("status", "all"),
        query=args.get("query", ""),
        limit=args.get("limit", 20),
    )


def _handle_read_article(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    return articles_service.read_article(
        root,
        args["path"],
        include_frontmatter=args.get("include_frontmatter", True),
        include_annotations=args.get("include_annotations", False),
    )


def _compute_slop_score(body: str) -> float | None:
    """若 B4 core/quality/slop.py 已存在则计算确定性 Slop 分，否则返回 None。"""
    try:
        from ...core.quality import slop  # type: ignore[attr-defined]

        scorer = getattr(slop, "score_slop", None)
        if callable(scorer):
            report = scorer(body, None)
            if isinstance(report, dict):
                val = report.get("score")
                return float(val) if val is not None else None
            val = getattr(report, "score", None)
            return float(val) if val is not None else None
    except ImportError:
        return None
    except Exception:
        return None
    return None


def _handle_run_editorial_check(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    rel_path: str = args["path"]
    mode: str = args.get("mode", "deterministic")
    confirm: bool = args.get("confirm", False)
    material_ids: list[str] | None = args.get("material_ids")

    if mode == "board" and confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 run_editorial_check(mode='board', confirm=true)")

    target = articles_service.resolve_article_path(root, rel_path, must_exist=True)
    parsed = parse_article(target)
    raw_checks = quality_checks.run_checks(parsed, target)
    checks_out = [
        {
            "rule": "checklist",
            "level": level,
            "message": message,
            "line": None,
        }
        for level, message in raw_checks
    ]
    slop_score = _compute_slop_score(parsed.raw_body or "")
    rel_normalized = target.relative_to(root.expanduser().resolve()).as_posix()

    if mode == "board":
        if not confirm:
            return {
                "dry_run": True,
                "requires_confirm": True,
                "path": rel_normalized,
                "mode": "board",
                "planned_llm_calls": 3,
                "roles": ["fact_checker", "devils_advocate", "style_editor"],
                "material_ids": material_ids or [],
                "budget_remaining": budget_remaining_calls(),
                "slop_score": slop_score,
                "checks": checks_out,
            }
        try:
            from ...services import editorial_service  # type: ignore[attr-defined]

            runner = getattr(editorial_service, "run_board", None)
            if not callable(runner):
                raise ImportError("editorial_service.run_board unavailable")
            board_res = runner(target, material_ids=material_ids, article_rel=rel_normalized)
            annotations = board_res.get("annotations", []) if isinstance(board_res, dict) else []
            board_slop = board_res.get("slop_score") if isinstance(board_res, dict) else None
            return {
                "dry_run": False,
                "path": rel_normalized,
                "mode_executed": "board",
                "slop_score": float(board_slop) if board_slop is not None else slop_score,
                "body_sha256": board_res.get("body_sha256") if isinstance(board_res, dict) else None,
                "role_status": board_res.get("role_status", {}) if isinstance(board_res, dict) else {},
                "checks": checks_out,
                "annotations": annotations,
            }
        except ImportError:
            return {
                "dry_run": False,
                "path": rel_normalized,
                "mode_executed": "deterministic",
                "capability_unavailable": True,
                "note": "editorial_service 尚未安装，已自动附带 deterministic 检查结果",
                "slop_score": slop_score,
                "checks": checks_out,
                "annotations": [],
            }

    return {
        "path": rel_normalized,
        "mode_executed": "deterministic",
        "slop_score": slop_score,
        "checks": checks_out,
        "annotations": [],
    }


CONTENT_HANDLERS = {
    "search_materials": _handle_search_materials,
    "read_material": _handle_read_material,
    "get_voice_profile": _handle_get_voice_profile,
    "list_articles": _handle_list_articles,
    "read_article": _handle_read_article,
    "run_editorial_check": _handle_run_editorial_check,
}
