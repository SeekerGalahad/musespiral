"""持久化 Brand Kit 视觉资产包领域模型与纯函数校验（Wave 1 · Phase 1B，L1 Domain）。

纯 stdlib，零 I/O / 零网络：提供跨 `#design`、小红书 3:4 多页 Deck 与生图抽屉共享的
专栏/IP 级视觉配置（色板、字体、角标文案、风格参考素材锚点）。
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .cards import deck as deck_core

SCHEMA_VERSION = 1
DEFAULT_KIT_ID = "warm-paper"
MAX_KITS = 24
MAX_STYLE_REFS = 3

_KIT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_REF_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")

DEFAULT_PALETTE: dict[str, str] = {
    "bg": "#FAF7F2",
    "surface": "#FFFFFF",
    "ink": "#1D1B18",
    "accent": "#C84B31",
}

DEFAULT_FONTS: dict[str, str] = {
    "heading": "Songti SC, Noto Serif SC, serif",
    "body": "PingFang SC, Noto Sans SC, sans-serif",
}


def default_brand_kit() -> dict[str, Any]:
    """内置默认暖纸 Brand Kit（零落盘时作为回退基线）。"""
    return {
        "id": DEFAULT_KIT_ID,
        "name": "暖纸默认",
        "theme": deck_core.DEFAULT_THEME,
        "palette": dict(DEFAULT_PALETTE),
        "fonts": dict(DEFAULT_FONTS),
        "watermark": "",
        "style_ref_material_ids": [],
        "is_default": True,
    }


def _clean_str(value: Any, max_len: int) -> str:
    return str(value or "").strip()[:max_len]


def _normalize_palette(raw: Any) -> dict[str, str]:
    out = dict(DEFAULT_PALETTE)
    if isinstance(raw, Mapping):
        for key in DEFAULT_PALETTE:
            val = str(raw.get(key) or "").strip()
            if _HEX_COLOR_RE.fullmatch(val):
                out[key] = val.upper()
    return out


def _normalize_fonts(raw: Any) -> dict[str, str]:
    out = dict(DEFAULT_FONTS)
    if isinstance(raw, Mapping):
        for key in DEFAULT_FONTS:
            val = _clean_str(raw.get(key), 80)
            if val:
                out[key] = val
    return out


def _normalize_refs(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        val = str(item or "").strip()
        if not val or val in seen or not _REF_ID_RE.fullmatch(val):
            continue
        seen.add(val)
        out.append(val)
        if len(out) >= MAX_STYLE_REFS:
            break
    return out


def validate_brand_kit(raw: Any) -> list[str]:
    """校验待保存的 Brand Kit 载荷，返回可读错误清单（空列表=合法）。"""
    if not isinstance(raw, Mapping):
        return ["Brand Kit 必须是 JSON 对象"]
    errors: list[str] = []
    kit_id = str(raw.get("id") or "").strip().lower()
    if not _KIT_ID_RE.fullmatch(kit_id):
        errors.append("id 须为 1–48 位小写字母/数字/连字符/下划线，且以字母或数字开头")
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > 40:
        errors.append("name 必须为 1–40 字非空字符串")
    palette = raw.get("palette")
    if palette is not None:
        if not isinstance(palette, Mapping):
            errors.append("palette 必须是对象")
        else:
            for key in DEFAULT_PALETTE:
                val = palette.get(key)
                if val is not None and str(val).strip() and not _HEX_COLOR_RE.fullmatch(str(val).strip()):
                    errors.append(f"palette.{key} 必须是 #RGB 或 #RRGGBB 十六进制色值")
    watermark = raw.get("watermark")
    if watermark is not None and len(str(watermark).strip()) > 40:
        errors.append("watermark 长度不能超过 40 字")
    refs = raw.get("style_ref_material_ids")
    if refs is not None:
        if not isinstance(refs, list):
            errors.append("style_ref_material_ids 必须是数组")
        elif len(refs) > MAX_STYLE_REFS:
            errors.append(f"style_ref_material_ids 最多 {MAX_STYLE_REFS} 个参考素材")
        else:
            for idx, item in enumerate(refs):
                if not isinstance(item, str) or not _REF_ID_RE.fullmatch(item.strip()):
                    errors.append(f"style_ref_material_ids[{idx}] 格式非法")
    return errors


def normalize_brand_kit(raw: Mapping[str, Any]) -> dict[str, Any]:
    """将已校验的 Brand Kit 载荷归一为标准落盘结构。"""
    kit_id = str(raw.get("id") or "").strip().lower()
    name = _clean_str(raw.get("name"), 40)
    theme = _clean_str(raw.get("theme"), 32) or deck_core.DEFAULT_THEME
    return {
        "id": kit_id,
        "name": name,
        "theme": theme,
        "palette": _normalize_palette(raw.get("palette")),
        "fonts": _normalize_fonts(raw.get("fonts")),
        "watermark": _clean_str(raw.get("watermark"), 40),
        "style_ref_material_ids": _normalize_refs(raw.get("style_ref_material_ids")),
        "is_default": bool(raw.get("is_default", False)),
    }


def brand_kit_to_deck_brand(kit: Mapping[str, Any]) -> dict[str, Any]:
    """投影为小红书 Deck `brand` 字典（兼容 `deck._default_brand` 与 `xhs_deck_service.build_deck`）。"""
    palette = _normalize_palette(kit.get("palette"))
    fonts = _normalize_fonts(kit.get("fonts"))
    watermark = str(kit.get("watermark") or "").strip()
    return {
        "kit_id": str(kit.get("id") or ""),
        "name": str(kit.get("name") or ""),
        "watermark": watermark,
        "footer_text": watermark,
        "show_page_number": True,
        "accent": palette["accent"],
        "bg": palette["bg"],
        "ink": palette["ink"],
        "font_heading": fonts["heading"],
        "font_body": fonts["body"],
    }


_MATERIAL_HEX_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def brand_kit_to_style_lock(kit: Mapping[str, Any]) -> dict[str, Any]:
    """投影为 `#design` / Deck 可消费的 `style_lock` 字典。"""
    refs = _normalize_refs(kit.get("style_ref_material_ids"))
    lock: dict[str, Any] = {
        "theme": _clean_str(kit.get("theme"), 32) or deck_core.DEFAULT_THEME,
        "brand_kit_id": str(kit.get("id") or ""),
    }
    hex_ref = next((r for r in refs if _MATERIAL_HEX_ID_RE.fullmatch(r)), None)
    if hex_ref:
        lock["ref_material_id"] = hex_ref
    if refs:
        lock["style_ref_material_ids"] = refs
    return lock
