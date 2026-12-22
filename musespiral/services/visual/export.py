"""视觉导出编排（B 浏览器光栅主 / C Pillow 兜底；多规格社媒批量与封面写回）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.visual import cover
from ...core.visual.canvas import (
    REGISTRY,
    CanvasDoc,
    layout_document,
    relayout_vertical,
    render_pillow,
    render_svg,
)
from ...core.visual.canvas.model import SPECS
from ...core.visual.cover import cover_filename
from .presets import KINDS
from .svg_check import _apply_background

_ROUTE_BROWSER = "browser"
_ROUTE_PILLOW = "pillow"


def export_file_name(
    article_path: str | Path,
    kind: str,
    *,
    platform: str | None = None,
    n: int | None = None,
) -> str:
    """导出产物名。"""
    article = Path(article_path)
    if kind == "cover":
        return cover_filename(platform)
    if kind == "social":
        return f"{article.stem}.social-{int(n or 1)}.png"
    if kind == "article":
        return f"{article.stem}.article.png"
    return f"{article.stem}.infographic.png"


def _raster_or_pillow(doc: CanvasDoc, out: Path, *, route: str | None) -> str:
    """doc → PNG：route=browser 走 B（缺浏览器降 C 并注记）；pillow 直走 C。"""
    size = (doc.width, doc.height)
    if route != _ROUTE_PILLOW:
        try:
            from ...browser.session import BrowserNotInstalled
            from ...infra.visual.raster import raster_svg

            raster_svg(render_svg(doc), out=out, size=size)
            return "B"
        except BrowserNotInstalled:
            pass
        except Exception:
            pass
    img = render_pillow(doc)
    img.save(out, format="PNG")
    return "C"


def _next_social_n(out_dir: Path, article: Path, kind: str) -> int | None:
    """social 产物命名递增：扫描既有 <stem>.social-<n>.png，取 max+1（不覆盖）。"""
    if kind != "social":
        return None
    n = 1
    while (out_dir / f"{article.stem}.social-{n}.png").exists():
        n += 1
    return n


def _platform_spec(platform: str) -> str:
    """平台 → 设计稿规格键。"""
    if platform == "mp":
        return "mp"
    if platform == "xhs":
        return "xhs-3x4"
    w, h = cover.cover_size(platform)
    return "square" if abs(w - h) <= 1 else "wide16x9"


def export_design(
    article_path: str | Path,
    *,
    kind: str,
    route: str | None = None,
    platform: str | None = None,
    theme: str = "lapis",
) -> dict[str, Any]:
    """按 design.json 导出单张 PNG（B 主 C 兜底，尺寸恒精确）。"""
    from .. import visual_service as vs

    kind = str(kind or "").strip()
    if kind not in KINDS:
        raise ValueError(f"kind 非法: {kind!r}（可选: {'/'.join(KINDS)}）")
    if route is not None and route not in (_ROUTE_BROWSER, _ROUTE_PILLOW):
        raise ValueError(f"route 非法: {route!r}（可选: browser/pillow）")
    article = Path(article_path)
    design = vs.load_design(article)
    if design is None:
        raise ValueError("无设计稿，先存稿（缺少 design.json）")
    meta = REGISTRY[design["template"]]
    doc = meta.build(design["params"], vs.theme_colors(theme), design["spec"])
    _apply_background(doc, meta, design.get("background"))
    layout_document(doc)
    relayout_vertical(doc)

    out_dir = article.parent
    name = export_file_name(article, kind, platform=platform, n=_next_social_n(out_dir, article, kind))
    actual = _raster_or_pillow(doc, out_dir / name, route=route)

    if kind == "cover" and platform in (None, "mp"):
        from .. import cover_service

        cover_service._write_back_cover(article, name)  # noqa: SLF001
    return {"png": str(out_dir / name), "size": [doc.width, doc.height], "route": actual}


def export_social_batch(
    article_path: str | Path,
    *,
    specs: list[str] | None = None,
    route: str | None = None,
    theme: str = "lapis",
) -> list[dict[str, Any]]:
    """F72-T4 社媒图多规格批量导出：同 params 逐 spec 重建（非拉伸）→ 递增命名。"""
    from .. import visual_service as vs

    article = Path(article_path)
    design = vs.load_design(article)
    if design is None:
        raise ValueError("无设计稿，先存稿（缺少 design.json）")
    meta = REGISTRY[design["template"]]
    chosen = specs or list(meta.specs)
    for spec in chosen:
        if spec not in SPECS or spec not in meta.specs:
            raise ValueError(f"规格 {spec!r} 不适用模板 {meta.id!r}（适用: {'/'.join(meta.specs)}）")
    results: list[dict[str, Any]] = []
    for spec in chosen:
        doc = meta.build(design["params"], vs.theme_colors(theme), spec)
        _apply_background(doc, meta, design.get("background"))
        layout_document(doc)
        relayout_vertical(doc)
        n = _next_social_n(article.parent, article, "social")
        name = export_file_name(article, "social", n=n)
        actual = _raster_or_pillow(doc, article.parent / name, route=route)
        results.append({"png": str(article.parent / name), "size": [doc.width, doc.height], "route": actual})
    return results


def generate_cover_from_design(
    article_path: str | Path,
    *,
    platform: str | None = None,
    theme: str = "lapis",
    route: str | None = None,
    write_back: bool = True,
) -> Path:
    """cover.ROUTES `from-design` 落点：设计稿 cover.svg → 规格 PNG → 写回（仅 mp）。"""
    from .. import visual_service as vs

    article = Path(article_path)
    design = vs.load_design(article)
    if design is None or design.get("kind") != "cover":
        raise FileNotFoundError(
            f"无封面设计稿: {vs.design_dir(article)}（先 musespiral design save --kind cover）"
        )
    meta = REGISTRY[design["template"]]
    if platform in (None, "mp"):
        spec = design["spec"] if design["spec"] in meta.specs else "mp"
    else:
        spec = _platform_spec(platform)
        if spec not in meta.specs:
            raise ValueError(
                f"平台规格 {spec!r} 不适用模板 {meta.id!r}（适用: {'/'.join(meta.specs)}）"
            )
    doc = meta.build(design["params"], vs.theme_colors(theme), spec)
    _apply_background(doc, meta, design.get("background"))
    layout_document(doc)
    relayout_vertical(doc)
    out = article.parent / cover_filename(platform)
    _raster_or_pillow(doc, out, route=route)
    if write_back and platform in (None, "mp"):
        from .. import cover_service

        cover_service._write_back_cover(article, out.name)  # noqa: SLF001
    return out
