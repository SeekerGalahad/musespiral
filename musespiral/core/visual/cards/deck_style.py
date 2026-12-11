"""B3-S1 卡组风格锁与溢出预检纯函数（L1 Domain，零 I/O 零网络）。

设计正典：docs/项目方案/musespiral/musespiral-WaveB3-视觉多页图卡与媒体工作台-
详细设计-2026-12-07 §三 3.1.1（style_lock 不变量）/ §3.2（`estimate_slide_overflow`
与 `check_deck_overflow`）。

为什么独立成模块：`core/visual/cards/deck.py` 已是 754 行长文件（Wave B 总览
§四.2「新业务逻辑拆独立模块，单文件 ≤400 行」）——本切片的纯校验/纯估算逻辑
放这里，`deck.py` 只做一次 re-export（对外符号面与设计文档一致）。

分层纪律：本模块只 import `..canvas.model`（色槽白名单）、`.templates`（画幅与
安全边距）与标准库；零文件 I/O、零网络、零字体装载——溢出预检必须能在
无 Pillow 字体文件的机器上照常跑。
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from ..canvas.model import SEMANTIC_COLOR_SLOTS
from . import templates

DEFAULT_RATIO = "3:4"
DEFAULT_THEME = "lapis"

# 跨载体视觉锚点（§3.1.1）：theme ≤32 字、提示词前缀 strip 后 ≤300 字、
# ref_material_id 走 make_material_id 的 12 位小写十六进制（防路径穿越）
STYLE_LOCK_THEME_MAX = 32
STYLE_LOCK_PREFIX_MAX = 300
_MATERIAL_ID_RE = re.compile(r"^[0-9a-f]{12}$")

# 单卡容量上限（§4.1.2：正文 ≤180 汉字或 ≤4 条 bullet）
MAX_BODY_CHARS = 180
MAX_BULLETS_PER_SLIDE = 4

# 溢出缩字档位（默认 36px → 溢出降 1 档 30px → 仍溢出标记 overflow_warn=True）
BODY_FONT_STEPS: tuple[int, ...] = (36, 30)

# 版面常量（与 deck._draw_slide_pillow_once 同口径：页脚 72px、正文行高 1.65×、
# ASCII 半角折算 0.55 em——纯算术估算，不加载字体文件，零 I/O）
_FOOTER_H = 72
_TITLE_LINE_H = 60
_ASCII_EM = 0.55
_BODY_LINE_HEIGHT = 1.65
_BULLET_INDENT = 36


def normalize_style_lock(raw: Any) -> dict[str, Any] | None:
    """校验并归一 ``style_lock``（B3-S1 §3.1.1）；``None`` 原样返回 ``None``。

    - theme：非空字符串 ≤32 字（缺省 ``"lapis"``）；
    - color_slot：``None`` 或必须属于 ``SEMANTIC_COLOR_SLOTS``（严守 F72-T2
      色槽白名单，拒收任意 hex——任意 hex 一律 ValueError）；
    - ref_material_id：``None`` 或匹配 ``^[0-9a-f]{12}$``（防路径穿越）；
    - prompt_prefix：字符串，strip 后 ≤300 字（缺省 ``""``）；
    - locked_at：ISO 秒级字符串；缺省由调用方（服务层）补 ``now_iso()``。

    违例抛 ``ValueError``（可读中文，服务层映射 400）；未知键忽略（向前兼容）。
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError(f"style_lock 应为对象或 null，得到 {type(raw).__name__}")
    theme_raw = raw.get("theme", DEFAULT_THEME)
    theme = str(theme_raw if theme_raw is not None else "").strip() or DEFAULT_THEME
    if len(theme) > STYLE_LOCK_THEME_MAX:
        raise ValueError(
            f"style_lock.theme 过长（{len(theme)} 字符，上限 {STYLE_LOCK_THEME_MAX}）"
        )
    slot_raw = raw.get("color_slot")
    if slot_raw is None or str(slot_raw).strip() == "":
        color_slot: str | None = None
    else:
        color_slot = str(slot_raw).strip()
        if color_slot not in SEMANTIC_COLOR_SLOTS:
            raise ValueError(
                f"style_lock.color_slot 非法: {color_slot!r}"
                f"（可选: {'/'.join(SEMANTIC_COLOR_SLOTS)}）"
            )
    ref_raw = raw.get("ref_material_id")
    if ref_raw is None or str(ref_raw).strip() == "":
        ref_material_id: str | None = None
    else:
        ref_material_id = str(ref_raw).strip()
        if not _MATERIAL_ID_RE.match(ref_material_id):
            raise ValueError(
                "style_lock.ref_material_id 非法: "
                f"{ref_material_id!r}（须为 12 位小写十六进制素材 id）"
            )
    prefix_raw = raw.get("prompt_prefix", "")
    prefix = "" if prefix_raw is None else str(prefix_raw).strip()
    if len(prefix) > STYLE_LOCK_PREFIX_MAX:
        raise ValueError(
            f"style_lock.prompt_prefix 过长（{len(prefix)} 字符，上限 {STYLE_LOCK_PREFIX_MAX}）"
        )
    locked_raw = raw.get("locked_at")
    locked_at = "" if locked_raw is None else str(locked_raw).strip()
    return {
        "theme": theme,
        "color_slot": color_slot,
        "ref_material_id": ref_material_id,
        "prompt_prefix": prefix,
        "locked_at": locked_at,
    }


def _estimate_line_units(text: str) -> float:
    """字符串 → 等效全角字数（ASCII 按 0.55 em 折算；纯算术，零 I/O）。"""
    units = 0.0
    for ch in text:
        units += _ASCII_EM if ch.isascii() else 1.0
    return units


def estimate_slide_overflow(
    slide: Mapping[str, Any],
    *,
    ratio: str = DEFAULT_RATIO,
    font_size: int = BODY_FONT_STEPS[0],
) -> dict[str, Any] | None:
    """渲染前确定性溢出预检（纯计算，零 Playwright/字体文件 I/O）。

    按画幅尺寸、``SAFE_MARGIN``、字号与 CJK/ASCII 等效宽度估算正文行数，
    并同时校验单卡容量预算（正文 ≤180 字 / 要点 ≤4 条）；任一项超限时返回
    ``SlideOverflowIssue`` 形状字典，未溢出返回 ``None``。封面/结尾卡
    （非无限定高正文流）不参与正文容量判定。

    判定口径（可复算）：
      - 行宽（px）= 画幅宽 − 2×SAFE_MARGIN；要点行再减 36px 缩进；
      - 单行字数 = 行宽 / 字号（CJK 1 em）；估算行数 = Σ ceil(段等效字数 / 单行字数)；
      - 可用高度 = 画幅高 − 2×SAFE_MARGIN − 页脚 72 − 标题行（content 卡）；
      - max_lines = floor(可用高度 / (字号 × 1.65))。
    """
    if not isinstance(slide, Mapping):
        raise ValueError(f"slide 应为对象，得到 {type(slide).__name__}")
    kind = str(slide.get("kind") or "content")
    if kind != "content":
        return None

    w, h = templates.card_size(ratio)
    margin = templates.SAFE_MARGIN
    max_w = max(1, w - 2 * margin)
    body = [str(p) for p in (slide.get("body") or []) if str(p).strip()]
    bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
    title = str(slide.get("title") or "")

    estimated_chars = sum(len(p) for p in body) + sum(len(b) for b in bullets)
    chars_per_line = max(1.0, max_w / float(font_size))
    estimated_lines = 0
    for para in body:
        estimated_lines += max(1, math.ceil(_estimate_line_units(para) / chars_per_line))
    bullet_cpl = max(1.0, max(1, max_w - _BULLET_INDENT) / float(font_size))
    for b in bullets:
        estimated_lines += max(1, math.ceil(_estimate_line_units(b) / bullet_cpl))

    title_lines = max(1, math.ceil(_estimate_line_units(title) / chars_per_line))
    header_px = title_lines * _TITLE_LINE_H + 24
    usable_h = h - 2 * margin - _FOOTER_H - header_px
    line_h = font_size * _BODY_LINE_HEIGHT
    max_lines = max(1, int(usable_h // line_h))

    over_chars = estimated_chars > MAX_BODY_CHARS
    over_bullets = len(bullets) > MAX_BULLETS_PER_SLIDE
    over_lines = estimated_lines > max_lines
    if not (over_chars or over_bullets or over_lines):
        return None

    reasons: list[str] = []
    if over_chars:
        reasons.append(f"正文估算 {estimated_chars} 字超出单卡建议上限 {MAX_BODY_CHARS} 字")
    if over_bullets:
        reasons.append(f"要点 {len(bullets)} 条超出上限 {MAX_BULLETS_PER_SLIDE} 条")
    if over_lines:
        reasons.append(f"估算 {estimated_lines} 行超出安全区 {max_lines} 行")
    return {
        "slide_id": str(slide.get("slide_id") or ""),
        "index": int(slide.get("index") or 0),
        "estimated_chars": estimated_chars,
        "budget_chars": MAX_BODY_CHARS,
        "bullet_count": len(bullets),
        "budget_bullets": MAX_BULLETS_PER_SLIDE,
        "estimated_lines": estimated_lines,
        "max_lines": max_lines,
        "severity": "warn",
        "reason": "；".join(reasons),
    }


def check_deck_overflow(deck: Mapping[str, Any]) -> list[dict[str, Any]]:
    """整套 ``deck.slides`` 溢出预检：返回全部超预算告警（顺序与 slides 一致）。"""
    if not isinstance(deck, Mapping):
        raise ValueError(f"deck 应为对象，得到 {type(deck).__name__}")
    ratio = str(deck.get("ratio") or DEFAULT_RATIO)
    issues: list[dict[str, Any]] = []
    for slide in deck.get("slides") or []:
        issue = estimate_slide_overflow(slide, ratio=ratio)
        if issue is not None:
            issues.append(issue)
    return issues


def resolve_style_lock_merge(
    previous: Any,
    given: Any,
    theme: str,
) -> tuple[str, dict[str, Any] | None]:
    """Deck 侧风格锁三态判定（§3.3-2，纯函数）：→ (生效 theme, 归一锁 | None)。

    - ``given`` 为 ``None``（调用方未传）→ **保留旧锁**（``previous``），
      避免重建大纲意外丢失系列视觉锚点；
    - ``given`` 为 ``{}`` 或 ``{"clear": True}`` → 显式清除；
    - 其他 dict → 归一后覆盖；其 ``theme`` 有值且调用方 ``theme`` 仍是缺省值
      时以锁的 ``theme`` 为准（``theme`` 形参无法区分「显式传 lapis」与「没传」，
      按设计取前者语义）。

    本函数零 I/O：``previous`` 由调用方（L2）先读 deck.json 再传进来。
    """
    previous_lock = None
    if isinstance(previous, Mapping):
        previous_lock = normalize_style_lock(previous)
    if isinstance(given, Mapping) and (not given or given.get("clear") is True):
        return theme, None
    if given is None:
        lock = previous_lock
    else:
        lock = normalize_style_lock(given)
    effective_theme = theme
    if lock is not None and theme == DEFAULT_THEME:
        effective_theme = str(lock.get("theme") or theme)
    return effective_theme, lock


__all__ = [
    "BODY_FONT_STEPS",
    "DEFAULT_RATIO",
    "DEFAULT_THEME",
    "MAX_BODY_CHARS",
    "MAX_BULLETS_PER_SLIDE",
    "STYLE_LOCK_PREFIX_MAX",
    "STYLE_LOCK_THEME_MAX",
    "check_deck_overflow",
    "estimate_slide_overflow",
    "normalize_style_lock",
    "resolve_style_lock_merge",
]
