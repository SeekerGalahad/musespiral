"""Studio v1.1 今日工作台聚合读面（GET /api/studio/home，零写面）。

单次请求返回首屏「今日工作台 `#home`」所需的全部只读汇总：
  - recent_articles（最近 5 篇）
  - recent_books（最近 3 本书稿）
  - active_jobs（running/queued）与 recent_jobs（最近 5 条）
  - counts（unread_materials / pending_review / total_articles / total_books）
  - today_usage（今日 AI 计量汇总，复用 ai_payload.compute_usage_summary("today")，零正文零密钥）
"""
from __future__ import annotations

from typing import Any

from .ai_payload import compute_usage_summary
from .payload import _articles_payload, _jobs_payload
from .security import _StudioContext


def _safe_recent_books(ctx: _StudioContext, limit: int = 3) -> tuple[list[dict[str, Any]], int]:
    try:
        from ..services.book import store as book_store

        items = book_store.list_books(ctx.root)
    except Exception:  # noqa: BLE001
        return [], 0
    out: list[dict[str, Any]] = []
    for b in items[:limit]:
        if not isinstance(b, dict):
            continue
        chars = int(b.get("chars") or b.get("words") or 0)
        chapters = int(b.get("chapters") or b.get("chapter_count") or b.get("node_count") or 0)
        out.append(
            {
                "slug": str(b.get("slug") or ""),
                "title": str(b.get("title") or b.get("slug") or ""),
                "chars": chars,
                "words": chars,
                "chapters": chapters,
                "updated_at": str(b.get("updated_at") or ""),
            }
        )
    return out, len(items)


def _safe_materials_counts(ctx: _StudioContext) -> tuple[int, int]:
    try:
        from ..services import materials_service as mat_svc

        rows = mat_svc.list_materials()
        if isinstance(rows, list):
            unread = sum(1 for m in rows if isinstance(m, dict) and not (m.get("triage") or {}).get("read"))
            return unread, len(rows)
    except Exception:  # noqa: BLE001
        pass
    return 0, 0


def _safe_radar_summary() -> dict[str, Any]:
    try:
        from ..services import radar_bridge_service

        res = radar_bridge_service.preview_radar_digest(None, limit=15)
        return {
            "available": True,
            "date": str(res.get("date") or ""),
            "source_file": str(res.get("source_file") or ""),
            "source_id": str(res.get("source_id") or ""),
            "source_label": str(res.get("source_label") or ""),
            "selected": int(res.get("selected") or 0),
            "already_imported": int(res.get("already_imported") or 0),
            "would_import": int(res.get("would_import") or 0),
        }
    except Exception:  # noqa: BLE001
        return {
            "available": False,
            "date": "",
            "source_file": "",
            "source_id": "",
            "source_label": "",
            "selected": 0,
            "already_imported": 0,
            "would_import": 0,
        }


def _home_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/studio/home：今日工作台首屏单次聚合读面。"""
    art_res = _articles_payload(ctx, {})
    articles = art_res.get("articles") if isinstance(art_res, dict) else []
    if not isinstance(articles, list):
        articles = []

    recent_articles = [
        {
            "path": str(a.get("path") or ""),
            "title": str(a.get("title") or a.get("path") or ""),
            "status": str((a.get("frontmatter") or {}).get("status") or a.get("status") or "draft"),
            "updated_at": str(a.get("mtime") or a.get("updated_at") or ""),
        }
        for a in articles[:5]
        if isinstance(a, dict)
    ]
    pending_review = sum(
        1
        for a in articles
        if isinstance(a, dict)
        and str((a.get("frontmatter") or {}).get("status") or a.get("status") or "draft") == "draft"
    )

    recent_books, total_books = _safe_recent_books(ctx, limit=3)

    jobs_res = _jobs_payload()
    jobs = jobs_res.get("jobs") if isinstance(jobs_res, dict) else []
    if not isinstance(jobs, list):
        jobs = []
    active_jobs = [j for j in jobs if isinstance(j, dict) and j.get("status") in ("queued", "running")]

    try:
        totals = compute_usage_summary("today").get("totals") or {}
    except Exception:  # noqa: BLE001
        totals = {}

    unread_materials, materials_total = _safe_materials_counts(ctx)

    return {
        "ok": True,
        "recent_articles": recent_articles,
        "recent_books": recent_books,
        "active_jobs": active_jobs[:10],
        "recent_jobs": [j for j in jobs[:5] if isinstance(j, dict)],
        "counts": {
            "unread_materials": unread_materials,
            "materials_total": materials_total,
            "pending_review": pending_review,
            "total_articles": len(articles),
            "articles_total": len(articles),
            "total_books": total_books,
            "active_jobs": len(active_jobs),
        },
        "radar_summary": _safe_radar_summary(),
        "today_usage": {
            "calls": int(totals.get("calls") or 0),
            "hits": int(totals.get("hits") or 0),
            "cache_hit_rate": float(totals.get("cache_hit_rate") or 0.0),
            "chars_in": int(totals.get("chars_in") or 0),
            "chars_out": int(totals.get("chars_out") or 0),
            "tokens_in": int(totals.get("tokens_in") or 0),
            "tokens_out": int(totals.get("tokens_out") or 0),
        },
    }
