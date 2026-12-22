"""Studio 小红书 3:4 多页图卡 Deck 端点处理器（B6-1，L3 Presentation）。

路由映射（由 Wave 5 集成者登记至 studio/routing.py & studio/actions.py）：
  - GET  /api/xhs_deck              → _xhs_deck_payload
  - POST /api/xhs_deck/build        → _action_xhs_deck_build
  - POST /api/xhs_deck/render       → _action_xhs_deck_render (异步 job kind=xhs_deck_render)
  - POST /api/xhs_deck/render_slide → _action_xhs_deck_render_slide (同步单卡重绘)

图卡 PNG 引用形态（2026-12-03 0.9.1 修复）：`/media/<root 内相对路径>?v=<版本>`
——走 B3 媒体静态面（`assets._media_static_response`，双域白名单只读）。此前误拼
`/api/file?path=`（该路由不存在）→ 界面缩略图与讲解视频全裂（旧测试只断言字符串
形态、没真取）。`slide_count`/`slide_hard_max`/`slide_overflow` 三个读面字段供界面
显式提示「候选张数超小红书单帖上限」——确定性拆卡**不截断**（设计明写「绝不丢弃
任何 H2 标题」，见 `deck.build_deck_outline` 文档串），越限只提示、由人精选。
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..core.visual.cards import deck as deck_core
from ..core.visual.cards.deck import XHS_HARD_MAX_SLIDES
from ..services import xhs_deck_service
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _rel,
    _require_str,
    _resolve_file,
)


def _first(query: dict[str, list[str]], key: str) -> str:
    vals = query.get(key)
    return vals[0] if vals else ""


def _deck_media_url(rel_png: str, version: int) -> str:
    """图卡 PNG → `/media/<rel>?v=<版本>`（斜杠保留：/media/<rel> 是路径即身份的旁路面）。"""
    return f"/media/{quote(rel_png, safe='/')}?v={version}"


def _slide_shape_meta(deck_data: dict[str, Any] | None) -> dict[str, Any]:
    """读面：候选张数 vs 单帖上限（供界面提示；不改写 deck 本体）。"""
    n = len(deck_data.get("slides") or []) if deck_data else 0
    return {
        "slide_count": n,
        "slide_hard_max": XHS_HARD_MAX_SLIDES,
        "slide_overflow": n > XHS_HARD_MAX_SLIDES,
    }


def _enrich_slides_for_ui(
    ctx: _StudioContext,
    article_path: Any,
    deck_data: dict[str, Any],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for slide in deck_data.get("slides") or []:
        sid = str(slide.get("slide_id") or "")
        png = xhs_deck_service.slide_png_path(article_path, sid)
        version = int(slide.get("version") or 1)
        item = dict(slide)
        if png.is_file():
            rel_png = _rel(ctx.root, png)
            item["png_exists"] = True
            item["png_path"] = rel_png
            item["png_url"] = _deck_media_url(rel_png, version)
        else:
            item["png_exists"] = False
            item["png_path"] = None
            item["png_url"] = None
        out.append(item)
    return out


def _xhs_deck_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/xhs_deck?article=<rel>：读取 `<stem>.xhs_deck/deck.json` 与各卡图 URL/版本号。

    B3-S1：返回体新增 ``style_lock``（dict|null）与 ``overflow_issues``
    （``deck_core.check_deck_overflow`` 的确定性预检告警列表，零 I/O）。
    """
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    deck_data = xhs_deck_service.load_deck(article_path)
    if deck_data is None:
        return {
            "ok": True,
            "exists": False,
            "article": _rel(ctx.root, article_path),
            "deck": None,
            "slides": [],
            "style_lock": None,
            "overflow_issues": [],
            **_slide_shape_meta(None),
        }
    return {
        "ok": True,
        "exists": True,
        "article": _rel(ctx.root, article_path),
        "deck": deck_data,
        "slides": _enrich_slides_for_ui(ctx, article_path, deck_data),
        # B3-S1：跨载体视觉锚点 + 溢出预检（纯计算，不改写 deck 本体）
        "style_lock": deck_data.get("style_lock"),
        "overflow_issues": deck_core.check_deck_overflow(deck_data),
        **_slide_shape_meta(deck_data),
    }


def _action_xhs_deck_build(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/xhs_deck/build {article, mode?, theme?, ratio?, brand?, slides?, style_lock?}。

    B3-S1：``style_lock`` 可选——校验并持久化（违例 400）；返回含
    ``style_lock`` 与 ``overflow_issues``。``{}`` / ``{"clear": true}`` 清除锁定。
    """
    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    mode = str(data.get("mode") or "deterministic").strip().lower()
    if mode not in ("deterministic", "ai"):
        raise _HttpError(400, "mode 必须是 deterministic 或 ai")
    theme = str(data.get("theme") or "lapis").strip() or "lapis"
    ratio = str(data.get("ratio") or "3:4").strip() or "3:4"
    brand = data.get("brand")
    if brand is not None and not isinstance(brand, dict):
        raise _HttpError(400, "brand 必须是 JSON 对象")
    slides = data.get("slides")
    if slides is not None and not isinstance(slides, list):
        raise _HttpError(400, "slides 必须是数组")
    style_lock = data.get("style_lock")
    if style_lock is not None and not isinstance(style_lock, dict):
        raise _HttpError(400, "style_lock 必须是 JSON 对象或 null")
    brand_kit_id = str(data.get("brand_kit_id") or "").strip() or None

    try:
        res = xhs_deck_service.build_deck(
            article_path,
            mode=mode,
            theme=theme,
            ratio=ratio,
            brand=brand,
            slides=slides,
            article_rel=_rel(ctx.root, article_path),
            style_lock=style_lock,
            brand_kit_id=brand_kit_id,
        )
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    except OSError as exc:
        return _error_payload(exc, ctx.root)

    deck_data = res["deck"]
    out: dict[str, Any] = {
        "ok": True,
        "mode": res["mode"],
        "deck": deck_data,
        "slides": _enrich_slides_for_ui(ctx, article_path, deck_data),
        # B3-S1：风格锁回显 + 溢出预检
        "style_lock": deck_data.get("style_lock"),
        "overflow_issues": deck_core.check_deck_overflow(deck_data),
        **_slide_shape_meta(deck_data),
    }
    if res.get("fallback_reason"):
        out["fallback_reason"] = res["fallback_reason"]
    return out


def _action_xhs_deck_render(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/xhs_deck/render {article} → 异步 job (kind=xhs_deck_render)。"""
    from .actions import _submit

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    if xhs_deck_service.is_rendering(article_path):
        raise _HttpError(409, "该文章正在渲染小红书图卡，请稍候")

    def _body(_job_id: str) -> dict[str, Any]:
        res = xhs_deck_service.render_deck(article_path)
        return {
            "renderer": res["renderer"],
            "slides_total": res["slides_total"],
            "rendered_n": res["rendered_n"],
            "overflow_warnings": res["overflow_warnings"],
            "slides_dir": _rel(ctx.root, xhs_deck_service.slides_dir(article_path)),
        }

    return _submit(ctx, "xhs_deck_render", {"article": article_rel}, _body)


def _action_xhs_deck_render_slide(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/xhs_deck/render_slide {article, slide_id, updates?} → 同步单卡重绘。"""
    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    slide_id = _require_str(data, "slide_id")
    updates = data.get("updates")
    if updates is not None and not isinstance(updates, dict):
        raise _HttpError(400, "updates 必须是 JSON 对象")

    try:
        res = xhs_deck_service.render_single_slide(
            article_path, slide_id, updates=updates
        )
    except xhs_deck_service.DeckBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except (ValueError, FileNotFoundError) as exc:
        raise _HttpError(400, str(exc)) from None
    except OSError as exc:
        return _error_payload(exc, ctx.root)

    rel_png = _rel(ctx.root, xhs_deck_service.slide_png_path(article_path, slide_id))
    return {
        "ok": True,
        "slide_id": res["slide_id"],
        "version": res["version"],
        "overflow_warn": res["overflow_warn"],
        "renderer": res["renderer"],
        "png_path": rel_png,
        "png_url": _deck_media_url(rel_png, res["version"]),
    }


__all__ = [
    "_action_xhs_deck_build",
    "_action_xhs_deck_render",
    "_action_xhs_deck_render_slide",
    "_xhs_deck_payload",
]
