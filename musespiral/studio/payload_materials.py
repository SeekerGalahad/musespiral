"""Studio 素材域 GET 端点载荷构造（v1.4 Wave 3 自 payload.py 拆出，行为零变更）。

覆盖：
  - `_materials_payload` / `_material_facets_payload` / `_material_search_payload`
  - `_material_detail_payload` / `_materials_render_payload` / `_material_file_response`
  - `_material_tags_payload` / `_material_books_payload` / `_material_collections_payload`
  - `_material_iterations_payload` / `_material_iterations_diff_payload`
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .annotations import _split_head_body
from .security import (
    _error_payload,
    _HttpError,
    _query_str,
    _sanitize_error,
    _StudioContext,
)

# 素材渲染截断门（查看器批：>3 万字先截断渲染，前端「加载全部」再 full=1）
RENDER_CAP = 30_000

# 内容寻址 id 永不变更 → 浏览器可永久缓存（正典 §二-F60）
_IMMUTABLE_CACHE = (("Cache-Control", "public, max-age=31536000, immutable"),)


def _query_bool(query: dict[str, list[str]], key: str) -> bool | None:
    """布尔 query 参数：true/false（大小写不敏感），缺省 None=不过滤。"""
    raw = _query_str(query, key)
    if raw is None:
        return None
    if raw.lower() == "true":
        return True
    if raw.lower() == "false":
        return False
    raise _HttpError(400, f"{key} 必须是 true/false: {raw}")


def _materials_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials：素材查询 + 评分现算 + drafted 推导（F56 数据面）。"""
    from ..services import materials_service
    from ..services.materials import search as _search

    kwargs: dict[str, Any] = {
        "articles_root": ctx.root,
        "starred": _query_bool(query, "starred"),
        "read": _query_bool(query, "read"),
        "enabled": _query_bool(query, "enabled"),
        "mtype": _query_str(query, "type"),
        "sub_type": _query_str(query, "sub_type"),
        "source_id": _query_str(query, "source"),
        "exclude_source": _query_str(query, "exclude_source"),
        "tag": _query_str(query, "tag"),
        "q": _query_str(query, "q"),
        "collection": _query_str(query, "collection"),
    }
    dom = _query_str(query, "domain")
    if dom is not None and dom not in _search.VALID_DOMAINS:
        raise _HttpError(400, f"domain 只支持 {'/'.join(_search.VALID_DOMAINS)}: {dom}")
    kwargs["domain"] = dom
    conf = _query_str(query, "confidence")
    if conf is not None and conf != "low":
        raise _HttpError(400, f"confidence 只支持 'low' 筛选: {conf}")
    kwargs["confidence"] = conf
    sort = _query_str(query, "sort")
    if sort is not None:
        if sort not in _search.SORT_MODES:
            raise _HttpError(400, f"sort 只支持 {'/'.join(_search.SORT_MODES)}: {sort}")
        kwargs["sort"] = sort
    limit_raw = _query_str(query, "limit")
    if limit_raw is not None:
        try:
            kwargs["limit"] = max(1, min(int(limit_raw), 500))
        except ValueError:
            raise _HttpError(400, f"limit 必须是整数: {limit_raw}") from None
    slim_raw = _query_str(query, "slim")
    if slim_raw is not None:
        low = slim_raw.lower()
        if low in ("1", "true"):
            kwargs["slim"] = True
        elif low in ("0", "false"):
            kwargs["slim"] = False
        else:
            raise _HttpError(400, f"slim 必须是 1/0/true/false: {slim_raw}")
    cursor_raw = _query_str(query, "cursor")
    if cursor_raw is not None:
        eff_sort = kwargs.get("sort", "recent")
        if eff_sort != "recent":
            raise _HttpError(400, "cursor 仅支持 sort=recent")
        try:
            _search.decode_cursor(cursor_raw)
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
        kwargs["cursor"] = cursor_raw
    try:
        return materials_service.query_scored(**kwargs)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    except Exception as exc:
        return _error_payload(exc, ctx.root)


def _material_facets_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/materials/facets：全库左轨真实聚合（总计/分诊/来源/类型/集合/标签）。"""
    from ..services import materials_service

    return materials_service.material_facets()


def _material_search_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/search?q=&mode=keyword|semantic|hybrid&limit=。"""
    q = _query_str(query, "q")
    if q is None:
        raise _HttpError(400, "缺少必填参数 q")
    mode = _query_str(query, "mode") or "hybrid"
    if mode not in ("keyword", "semantic", "hybrid"):
        raise _HttpError(400, f"mode 必须是 keyword/semantic/hybrid: {mode}")
    limit = 10
    raw_limit = _query_str(query, "limit")
    if raw_limit is not None:
        try:
            limit = max(1, min(int(raw_limit), 100))
        except ValueError:
            raise _HttpError(400, f"limit 必须是整数: {raw_limit}") from None
    raw_exclude = _query_str(query, "exclude_ids")
    exclude_ids: list[str] | None = None
    if raw_exclude is not None:
        exclude_ids = [p for p in (s.strip() for s in raw_exclude.split(",")) if p][:200] or None
    from ..infra.embedding import EmbeddingError
    from ..services import search_service

    try:
        if mode == "keyword":
            items = search_service.keyword_search(q, limit=limit, exclude_ids=exclude_ids)
        elif mode == "semantic":
            items = search_service.semantic_search(q, limit=limit, exclude_ids=exclude_ids)
        else:
            items = search_service.hybrid_search(q, limit=limit, exclude_ids=exclude_ids)
    except EmbeddingError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "mode": mode,
            "semantic_ready": False,
            "items": [],
            "total": 0,
        }
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    diag = None
    if not search_service.semantic_ready():
        from ..infra.embedding import embed_diagnose

        diag = embed_diagnose(timeout=3)
    return {
        "ok": True,
        "mode": mode,
        "semantic_ready": search_service.semantic_ready(),
        **({"semantic_hint": diag} if diag else {}),
        "items": items,
        "total": len(items),
    }


def _material_detail_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/detail?id=…：素材详情（血统引用就地状态）+ 删除连坐预览。"""
    from ..services import materials_service

    mid = _query_str(query, "id")
    if mid is None:
        raise _HttpError(400, "缺少必填参数 id")
    detail = materials_service.get_detail(mid)
    if detail is None:
        raise _HttpError(404, f"素材不存在或已删: {mid}")
    try:
        cascade = materials_service.cascade_preview(mid)
    except ValueError as exc:
        raise _HttpError(404, str(exc)) from None
    from ..services import search_service

    related = search_service.related(mid, limit=5)
    from ..services.materials import highlights_service

    try:
        highlights_count = highlights_service.count_highlights(mid)
    except Exception:
        highlights_count = 0
    return {
        "ok": True,
        "material": detail,
        "cascade": cascade,
        "related": related,
        "highlights_count": highlights_count,
    }


def _materials_render_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/render?id=&full?：素材正文 md→HTML（沙箱渲染数据面）。"""
    from ..services import materials_service

    mid = _query_str(query, "id")
    if mid is None:
        raise _HttpError(400, "缺少必填参数 id")
    full = _query_str(query, "full") == "1"
    material = materials_service.get_material(mid)
    if material is None:
        raise _HttpError(404, f"素材不存在或已删: {mid}")
    p = material.get("payload") or {}
    text = str(p.get("text") or "")
    uri = str((material.get("origin") or {}).get("uri") or "")
    if not text and p.get("local_path"):
        from .. import config as _cfg

        kroot = _cfg.knowledge_root()
        if kroot:
            _f = Path(kroot) / str(p["local_path"])
            if _f.is_file():
                text = _f.read_text(encoding="utf-8", errors="replace")
    if not text and uri.startswith("localbook:"):
        try:
            from ..services import localbook_service

            bid, _, n = uri[len("localbook:") :].partition("#")
            text = str(localbook_service.book_chapter(bid, int(n or 1)).get("content") or "")
        except Exception:
            text = str(p.get("excerpt") or "")
    if not text:
        raise _HttpError(404, f"该素材无可渲染正文（{material.get('type')} 类型或正文为空）")
    chars = len(text)
    truncated = not full and chars > RENDER_CAP
    if truncated:
        text = text[:RENDER_CAP]
    from ..core.content.parser import ParsedArticle, parse_blocks
    from ..core.content.renderer import Renderer

    title = str((material.get("origin") or {}).get("title") or material.get("title") or "")
    _, body = _split_head_body(text)
    article = ParsedArticle(metadata={"title": title}, blocks=parse_blocks(body), raw_body=body)
    html = Renderer().render(article)
    return {
        "ok": True,
        "html": html,
        "chars": chars,
        "rendered": len(text),
        "truncated": truncated,
        "plain": text,
    }


def _material_file_response(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> tuple[int, str, bytes, tuple[tuple[str, str], ...]]:
    """GET /api/materials/file?id=&variant=thumb|full：素材文件字节流（F60）。"""
    from ..services import materials_service

    mid = _query_str(query, "id")
    if mid is None:
        raise _HttpError(400, "缺少必填参数 id")
    variant = _query_str(query, "variant") or "thumb"
    try:
        body, ctype = materials_service.read_material_file(mid, variant)
    except FileNotFoundError as exc:
        raise _HttpError(404, _sanitize_error(exc, ctx.root)) from None
    except ValueError as exc:
        raise _HttpError(400, _sanitize_error(exc, ctx.root)) from None
    return 200, ctype, body, _IMMUTABLE_CACHE


def _material_tags_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/materials/tags：全库标签频次表（F63，count 降序全量现算）。"""
    from ..services import materials_service

    return {"tags": materials_service.tag_counts()}


def _material_books_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/books(?q=&book=&page=&page_size=)：素材库整书折叠聚合投影。"""
    from ..services.materials import books as material_books

    q = _query_str(query, "q") or ""
    book = _query_str(query, "book") or ""
    raw_page = _query_str(query, "page")
    raw_page_size = _query_str(query, "page_size")
    page = 1
    page_size = 50
    if raw_page is not None:
        try:
            page = int(raw_page)
        except ValueError:
            raise _HttpError(400, f"page 必须是整数: {raw_page!r}") from None
        if page < 1:
            raise _HttpError(400, f"page 必须 ≥1: {page}")
    if raw_page_size is not None:
        try:
            page_size = int(raw_page_size)
        except ValueError:
            raise _HttpError(400, f"page_size 必须是整数: {raw_page_size!r}") from None
        if page_size < 1:
            raise _HttpError(400, f"page_size 必须 ≥1: {page_size}")
    return material_books.list_material_books(
        q=q, book=book, page=page, page_size=page_size, root=ctx.root
    )


def _material_collections_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/materials/collections：手工集合清单（F62）。"""
    from ..services import collections_service

    return {"collections": collections_service.list_collections()}


def _material_iterations_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/materials/iterations?id=：打磨版本列表（P2 素材再加工循环）。"""
    from ..services import materials_service, refine_service

    mid = _query_str(query, "id")
    if mid is None:
        raise _HttpError(400, "缺少必填参数 id")
    if materials_service.get_material(mid) is None:
        raise _HttpError(404, f"素材不存在或已删: {mid}")
    try:
        return {"ok": True, **refine_service.list_iterations(mid)}
    except refine_service.RefineError as err:
        raise _HttpError(400, str(err)) from None


def _material_iterations_diff_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/materials/iterations/diff?a=&b=：两版对比（P2；纯读）。"""
    from ..services import materials_service, refine_service

    a, b = _query_str(query, "a"), _query_str(query, "b")
    if a is None or b is None:
        raise _HttpError(400, "a 与 b 必须同时给出（同链两版素材 id）")
    for mid in (a, b):
        if materials_service.get_material(mid) is None:
            raise _HttpError(404, f"素材不存在或已删: {mid}")
    try:
        return {"ok": True, **refine_service.diff_iterations(a, b)}
    except refine_service.RefineError as err:
        raise _HttpError(400, str(err)) from None
