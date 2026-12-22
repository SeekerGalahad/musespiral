"""视觉创作校验层：SVG 白名单复验（F72-T5）、背景双门与图层状态表执法（B2）。"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from ...core.visual.canvas import (
    BLEND_MODES,
    ELEMENT_WHITELIST,
    Background,
    CanvasDoc,
)

_LAYER_KEYS = ("i", "z", "opacity", "locked", "visible", "blend", "dx", "dy", "fill")
_LAYER_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

_SVG_TAGS: tuple[str, ...] = ELEMENT_WHITELIST + (
    "svg",
    "tspan",
    "defs",
    "linearGradient",
    "radialGradient",
    "stop",
    "pattern",
    "clipPath",
)
_URL_ATTRS: tuple[str, ...] = ("href", "style", "fill", "stroke", "clip-path")
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_CSS_URL_RE = re.compile(r"url\s*\(\s*['\"]?([^'\")\s]+)", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"@import\s+([^;]+);?", re.IGNORECASE)


def _apply_background(doc: CanvasDoc, meta: Any, bg_raw: object) -> None:
    """把设计稿 background（dict|None）落到 doc 上并过双门（字段校验 + 模板允许集）。"""
    if bg_raw is None:
        return
    bg = Background.from_dict(bg_raw)
    if bg.kind not in meta.backgrounds:
        raise ValueError(
            f"模板 {meta.id!r} 不允许背景种类 {bg.kind!r}"
            f"（允许: {'/'.join(meta.backgrounds)}）"
        )
    doc.background = bg


def _check_layers(elements: object, *, where: str = "elements") -> list[dict[str, Any]]:
    """design.json v2 elements（图层状态表）执法与归一化。"""
    if elements is None:
        return []
    if not isinstance(elements, list):
        raise ValueError(f"设计稿 {where} 应为数组（图层状态表）")
    out: list[dict[str, Any]] = []
    for n, raw in enumerate(elements):
        if not isinstance(raw, dict):
            raise ValueError(f"设计稿 {where}[{n}] 应为对象，得到 {type(raw).__name__}")
        unknown = [k for k in raw if k not in _LAYER_KEYS]
        if unknown:
            raise ValueError(
                f"设计稿 {where}[{n}] 未知键 {unknown}"
                f"（可选: {'/'.join(_LAYER_KEYS)}）"
            )
        row: dict[str, Any] = {}
        for key in ("i", "z", "dx", "dy"):
            v = raw.get(key, 0)
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValueError(f"设计稿 {where}[{n}].{key}: 应为整数，得到 {v!r}")
            if key == "i" and v < 0:
                raise ValueError(f"设计稿 {where}[{n}].i: 应为非负整数，得到 {v!r}")
            row[key] = v
        op = raw.get("opacity", 1.0)
        if isinstance(op, bool) or not isinstance(op, (int, float)) or not 0.0 <= op <= 1.0:
            raise ValueError(f"设计稿 {where}[{n}].opacity: 应在 0..1，得到 {op!r}")
        row["opacity"] = float(op)
        for key in ("locked", "visible"):
            v = raw.get(key, key != "locked")
            if not isinstance(v, bool):
                raise ValueError(f"设计稿 {where}[{n}].{key}: 应为布尔，得到 {v!r}")
            row[key] = v
        blend = raw.get("blend", "normal")
        if blend not in BLEND_MODES:
            raise ValueError(
                f"设计稿 {where}[{n}].blend: 非法混合模式 {blend!r}"
                f"（可选: {'/'.join(BLEND_MODES)}）"
            )
        row["blend"] = blend
        fill = raw.get("fill")
        if fill is not None:
            if not isinstance(fill, str) or not _LAYER_HEX.match(fill):
                raise ValueError(
                    f"设计稿 {where}[{n}].fill: 应为 hex 色（#rgb/#rrggbb/#rrggbbaa），"
                    f"得到 {fill!r}"
                )
            row["fill"] = fill
        out.append(row)
    return out


def _is_network_url(value: str) -> bool:
    """网络地址判定（大小写不敏感 + 协议相对地址一并算网络）。"""
    low = value.strip().lower()
    return low.startswith(("http:", "https:", "//"))


def _check_svg_url_values(raw: str, where: str) -> None:
    """属性值里的网络引用拒收（style 的 url()/@import、fill/stroke 的 url()）。"""
    text = str(raw)
    if _CSS_IMPORT_RE.search(text):
        raise ValueError(f"{where}: 禁止 @import（光栅不触网——外域样式表一律拒收）")
    for match in _CSS_URL_RE.finditer(text):
        target = match.group(1)
        if _is_network_url(target):
            raise ValueError(
                f"{where}: 禁止网络地址 {target!r}（光栅不触网——外域引用一律拒收）"
            )


def verify_svg(svg: str) -> str:
    """对原始 SVG 字符串重过白名单（标签/事件属性/网络引用四道；违规抛可读 ValueError）。"""
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError(f"SVG 解析失败（拒绝载入）: {exc}") from None
    for el in root.iter():
        tag = el.tag.split("}")[-1] if isinstance(el.tag, str) else ""
        if tag not in _SVG_TAGS:
            raise ValueError(
                f"SVG 元素越界: <{tag}>（元素白名单: {'/'.join(ELEMENT_WHITELIST)}）"
            )
        for attr in el.attrib:
            low = attr.lower()
            if low.startswith("on"):
                raise ValueError(f"SVG 属性越界: {attr}（事件属性禁止）")
        for attr_name in _URL_ATTRS:
            raw = el.attrib.get(attr_name)
            if raw is None and attr_name == "href":
                raw = el.attrib.get(_XLINK_HREF)
            if raw is None:
                continue
            text = str(raw)
            if attr_name in ("href",) and _is_network_url(text):
                raise ValueError("SVG href 禁止网络地址（光栅不触网）")
            _check_svg_url_values(text, f"SVG {tag}.{attr_name}")
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("SVG 根元素必须为 <svg>（拒绝载入）")
    return svg
