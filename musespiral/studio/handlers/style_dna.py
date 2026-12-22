"""Style DNA 风格基因库 Studio 端点处理器（轨道 C1，L3 Presentation）。

路由映射：
  - GET  /api/style-dna        → _style_dna_list_payload
  - POST /api/style-dna/save   → _action_style_dna_save
  - POST /api/style-dna/delete → _action_style_dna_delete
  - POST /api/style-dna/bind   → _action_style_dna_bind
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...services import style_dna_service
from ..security import _HttpError, _StudioContext, _resolve_file


def _style_dna_list_payload(ctx: _StudioContext, qs: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/style-dna — 列出全部风格基因与默认项（纯只读）。"""
    return style_dna_service.list_style_dna()


def _action_style_dna_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/style-dna/save {id, name, scope?, brand_kit_id?, voice_persona?, visual_lock?, video_defaults?, set_default?, confirm:true}。"""
    payload = data.get("item") if isinstance(data.get("item"), dict) else data
    set_default = bool(data.get("set_default", False))
    try:
        return style_dna_service.save_style_dna(payload, set_default=set_default)
    except style_dna_service.StyleDNAError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_style_dna_delete(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/style-dna/delete {id, confirm:true}。"""
    dna_id = str(data.get("id") or "").strip()
    if not dna_id:
        raise _HttpError(400, "缺少必填字段 id")
    try:
        return style_dna_service.delete_style_dna(dna_id)
    except style_dna_service.StyleDNAError as exc:
        raise _HttpError(400, str(exc)) from None


def _resolve_book_dir(root: Path, book_slug: str) -> Path:
    slug = str(book_slug or "").strip()
    if not slug or ".." in slug or "/" in slug or "\\" in slug:
        raise _HttpError(400, f"非法 book_slug: {book_slug!r}")
    candidate = root / f"{slug}.book"
    if not candidate.is_dir():
        raise _HttpError(404, f"书稿不存在: {slug}")
    return candidate


def _action_style_dna_bind(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/style-dna/bind {style_dna_id|id, article?, book_slug?, confirm:true}。"""
    dna_id = data.get("style_dna_id")
    if dna_id is None and "id" in data:
        dna_id = data.get("id")
    article_rel = str(data.get("article") or "").strip()
    book_slug = str(data.get("book_slug") or data.get("slug") or "").strip()
    if not article_rel and not book_slug:
        raise _HttpError(400, "article 与 book_slug 至少提供一项")

    art_path = _resolve_file(ctx.root, article_rel) if article_rel else None
    bdir = _resolve_book_dir(ctx.root, book_slug) if book_slug else None
    try:
        return style_dna_service.bind_style_dna(
            None if dna_id is None else str(dna_id),
            article_path=art_path,
            book_dir=bdir,
        )
    except style_dna_service.StyleDNAError as exc:
        raise _HttpError(400, str(exc)) from None


__all__ = [
    "_action_style_dna_bind",
    "_action_style_dna_delete",
    "_action_style_dna_save",
    "_style_dna_list_payload",
]
