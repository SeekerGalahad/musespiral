"""讲解视频 V2：声明式 HTML/CSS 动效舞台编译器（Wave 3 · Phase 3B，L1 Domain 纯层）。

核心特性：
  - 零 I/O、零外部 URL/CDN、零 Node 运行时依赖；
  - 3 套暖纸/深墨编辑感声明式入场动效模板：
      1. `title_impact`（封面卡 `cover`）：标题滑入 + 墨线扫过 + 副标题渐显；
      2. `progressive_points`（正文/代码卡 `content`/`code`）：分节头 + 要点/段落错峰入场 + 深墨代码卡；
      3. `highlight_quote`（结尾/金句卡 `ending`）：编辑感引语居中揭示 + 标签胶囊；
  - 确定性时间冻结采样：通过 CSS `animation-delay: calc(var(--d, 0s) - var(--t, 0s))`
    与 `animation-play-state: paused` 将任意时刻 `t`（秒）冻结为确定性画面，
    支持 `16:9` (1920×1080) 与 `9:16` (1080×1920) 及可选 Brand Kit 配色覆盖。
"""
from __future__ import annotations

import html
import re
from typing import Any

from .storyboard import StoryboardSlide

RENDER_MODES: tuple[str, ...] = ("pillow", "html_motion")
DEFAULT_RENDER_MODE = "pillow"
DEFAULT_ENTRANCE_S = 0.6
DEFAULT_MOTION_FPS = 15

TEMPLATE_BY_KIND: dict[str, str] = {
    "cover": "title_impact",
    "content": "progressive_points",
    "code": "progressive_points",
    "ending": "highlight_quote",
}

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
_SAFE_FONT_RE = re.compile(r"^[a-zA-Z0-9\u4e00-\u9fff ,.'\"_-]{1,120}$")
_EXTERNAL_URL_RE = re.compile(
    r"""(?:src|href)\s*=\s*["']\s*(?:https?:|//)|url\(\s*["']?\s*(?:https?:|//)|@import\s+["']?\s*(?:https?:|//)""",
    re.IGNORECASE,
)

_WARM_DEFAULT_PALETTE: dict[str, str] = {
    "bg": "#FBF9F5",
    "surface": "#F3EFE7",
    "text": "#1E1B18",
    "muted": "#6B645C",
    "primary": "#B45309",
    "accent": "#0F766E",
    "border": "#E5DFD5",
    "code_bg": "#1B1E24",
    "code_text": "#E6EDF3",
    "font_family": "'PingFang SC', 'Noto Sans SC', 'Helvetica Neue', sans-serif",
    "watermark": "",
}


def normalize_render_mode(mode: str | None) -> str:
    """校验并归一视频渲染模式（空值回落 pillow，非法值抛 ValueError）。"""
    if mode is None:
        return DEFAULT_RENDER_MODE
    cleaned = str(mode).strip().lower()
    if not cleaned:
        return DEFAULT_RENDER_MODE
    if cleaned not in RENDER_MODES:
        raise ValueError(
            f"不支持的视频渲染模式: {mode!r}（可选: {', '.join(RENDER_MODES)}）"
        )
    return cleaned


def template_name_for_slide(slide: StoryboardSlide) -> str:
    """根据分镜卡片类型选择声明式动效模板名。"""
    return TEMPLATE_BY_KIND.get(str(slide.kind or "content"), "progressive_points")


def _safe_color(val: Any, fallback: str) -> str:
    text = str(val or "").strip()
    return text if _HEX_COLOR_RE.match(text) else fallback


def _safe_font(val: Any, fallback: str) -> str:
    text = str(val or "").strip()
    return text if _SAFE_FONT_RE.match(text) else fallback


def merge_brand_palette(
    palette: dict[str, str] | None,
    brand_kit: dict[str, Any] | None = None,
) -> dict[str, str]:
    """合并主题色板与可选 Brand Kit 视觉资产包（严格颜色/字体白名单校验）。"""
    src = palette if isinstance(palette, dict) else {}
    out = dict(_WARM_DEFAULT_PALETTE)
    out["bg"] = _safe_color(src.get("bg") or src.get("background"), out["bg"])
    out["surface"] = _safe_color(src.get("card_bg") or src.get("surface"), out["surface"])
    out["text"] = _safe_color(src.get("text") or src.get("fg"), out["text"])
    out["muted"] = _safe_color(src.get("muted") or src.get("subtext"), out["muted"])
    out["primary"] = _safe_color(src.get("primary") or src.get("accent"), out["primary"])
    out["accent"] = _safe_color(src.get("accent") or src.get("primary"), out["accent"])
    out["border"] = _safe_color(src.get("border"), out["border"])

    if isinstance(brand_kit, dict):
        pal = brand_kit.get("palette") if isinstance(brand_kit.get("palette"), dict) else {}
        colors = brand_kit.get("colors") if isinstance(brand_kit.get("colors"), dict) else {}
        fonts = brand_kit.get("fonts") if isinstance(brand_kit.get("fonts"), dict) else {}
        out["bg"] = _safe_color(pal.get("bg") or brand_kit.get("bg_color") or colors.get("bg") or colors.get("background"), out["bg"])
        out["surface"] = _safe_color(pal.get("surface") or colors.get("surface"), out["surface"])
        out["text"] = _safe_color(pal.get("ink") or brand_kit.get("text_color") or colors.get("text"), out["text"])
        out["primary"] = _safe_color(pal.get("accent") or brand_kit.get("primary_color") or colors.get("primary"), out["primary"])
        out["accent"] = _safe_color(pal.get("accent") or brand_kit.get("accent_color") or colors.get("accent"), out["accent"])
        out["font_family"] = _safe_font(fonts.get("body") or fonts.get("heading") or brand_kit.get("font_family") or brand_kit.get("font"), out["font_family"])
        out["watermark"] = str(brand_kit.get("watermark_text") or brand_kit.get("watermark") or "").strip()[:40]
    return out


def plan_motion_frames(
    duration_s: float,
    *,
    entrance_s: float = DEFAULT_ENTRANCE_S,
    fps: int = DEFAULT_MOTION_FPS,
) -> list[tuple[float, float]]:
    """规划单张卡片的确定性采样帧序列：返回 `[(sample_t_s, hold_duration_s), ...]`。

    前 `entrance_s`（默认 0.6s）按 `fps`（默认 15fps → 9 帧）等步采样，
    随后以稳态末帧（`t = entrance_s`）复用至卡片结束。总 hold 时长精确等于 `duration_s`。
    """
    dur = max(0.04, float(duration_s))
    ent = max(0.0, float(entrance_s))
    rate = max(1, int(fps))

    active_ent = min(ent, max(0.0, dur - 0.08))
    if active_ent < 0.08:
        return [(round(ent, 4), round(dur, 4))]

    n_steps = max(2, int(round(active_ent * rate)))
    dt = active_ent / n_steps
    frames: list[tuple[float, float]] = []
    used = 0.0
    for i in range(n_steps):
        t_sample = round(i * dt, 4)
        hold = round(dt, 4)
        frames.append((t_sample, hold))
        used += hold

    steady = round(max(0.04, dur - used), 4)
    frames.append((round(ent, 4), steady))
    return frames


def assert_zero_external_urls(html_text: str) -> None:
    """离线安全门禁：舞台 HTML 严禁包含任何外链 http(s):// 或协议相对 // 资源。"""
    m = _EXTERNAL_URL_RE.search(html_text)
    if m:
        raise ValueError(f"动效舞台 HTML 检测到非法外部资源引用: {m.group(0)!r}")


def _esc(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def _stage_css(width: int, height: int, pal: dict[str, str], t_sec: float) -> str:
    is_vertical = height > width
    pad_x = 84 if is_vertical else 128
    pad_y = 148 if is_vertical else 88
    h1_size = 76 if is_vertical else 72
    h2_size = 56 if is_vertical else 52
    body_size = 34 if is_vertical else 30
    code_size = 24 if is_vertical else 23
    return f"""
:root {{
  --bg: {pal['bg']};
  --surface: {pal['surface']};
  --text: {pal['text']};
  --muted: {pal['muted']};
  --primary: {pal['primary']};
  --accent: {pal['accent']};
  --border: {pal['border']};
  --code-bg: {pal['code_bg']};
  --code-text: {pal['code_text']};
  --font: {pal['font_family']};
  --t: {max(0.0, float(t_sec)):.4f}s;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {width}px; height: {height}px; overflow: hidden;
  background: var(--bg); color: var(--text); font-family: var(--font);
  -webkit-font-smoothing: antialiased;
}}
.ms-stage {{
  position: relative; width: {width}px; height: {height}px;
  padding: {pad_y}px {pad_x}px {pad_y + 96}px;
  display: flex; flex-direction: column; justify-content: center;
  background:
    radial-gradient(circle at 88% 12%, color-mix(in srgb, var(--primary) 9%, transparent), transparent 46%),
    radial-gradient(circle at 12% 88%, color-mix(in srgb, var(--accent) 7%, transparent), transparent 44%),
    var(--bg);
}}
.ms-topbar {{
  position: absolute; top: 44px; left: {pad_x}px; right: {pad_x}px;
  display: flex; justify-content: space-between; align-items: center;
  font-size: 22px; color: var(--muted); letter-spacing: 0.04em;
}}
.ms-badge {{
  display: inline-flex; align-items: center; gap: 10px;
  padding: 8px 20px; border-radius: 999px;
  background: color-mix(in srgb, var(--primary) 12%, var(--surface));
  color: var(--primary); font-weight: 600; font-size: 22px;
}}
.ms-rule {{
  width: 112px; height: 6px; border-radius: 3px; background: var(--primary);
  margin: 28px 0; transform-origin: left center;
}}
.ms-h1 {{ font-size: {h1_size}px; line-height: 1.22; font-weight: 800; letter-spacing: -0.02em; }}
.ms-h2 {{ font-size: {h2_size}px; line-height: 1.26; font-weight: 750; margin-bottom: 28px; }}
.ms-sub {{ font-size: {body_size + 4}px; line-height: 1.58; color: var(--muted); max-width: 92%; }}
.ms-body {{ display: flex; flex-direction: column; gap: 22px; max-height: {height - pad_y * 2 - 220}px; overflow: hidden; }}
.ms-para {{ font-size: {body_size}px; line-height: 1.62; color: var(--text); }}
.ms-list {{ list-style: none; display: flex; flex-direction: column; gap: 18px; }}
.ms-item {{
  display: flex; align-items: flex-start; gap: 18px;
  padding: 20px 26px; border-radius: 18px;
  background: var(--surface); border: 1px solid var(--border);
  font-size: {body_size}px; line-height: 1.5;
}}
.ms-dot {{
  flex: none; width: 14px; height: 14px; border-radius: 50%;
  background: var(--primary); margin-top: 16px;
}}
.ms-code {{
  background: var(--code-bg); color: var(--code-text);
  padding: 28px 32px; border-radius: 18px; font-family: 'SF Mono', Menlo, monospace;
  font-size: {code_size}px; line-height: 1.52; white-space: pre-wrap; word-break: break-word;
  border-left: 6px solid var(--primary);
}}
.ms-quote-box {{
  text-align: center; align-items: center; display: flex; flex-direction: column; gap: 24px;
  padding: 56px 48px; border-radius: 28px;
  background: var(--surface); border: 1px solid var(--border);
}}
.ms-qmark {{ font-size: 96px; line-height: 0.7; color: var(--primary); font-family: Georgia, serif; }}
.ms-tags {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 14px; margin-top: 12px; }}
.ms-tag {{
  padding: 10px 22px; border-radius: 999px; font-size: 24px; font-weight: 600;
  background: color-mix(in srgb, var(--accent) 12%, var(--bg)); color: var(--accent);
}}
.ms-wm {{
  position: absolute; right: {pad_x}px; bottom: 38px;
  font-size: 20px; color: var(--muted); opacity: 0.72;
}}
@keyframes msRise {{ from {{ opacity: 0; transform: translateY(34px); }} to {{ opacity: 1; transform: translateY(0); }} }}
@keyframes msSweep {{ from {{ opacity: 0; transform: scaleX(0); }} to {{ opacity: 1; transform: scaleX(1); }} }}
@keyframes msPop {{ from {{ opacity: 0; transform: scale(0.94); }} to {{ opacity: 1; transform: scale(1); }} }}
.anim-rise, .anim-sweep, .anim-pop {{
  animation-fill-mode: both; animation-play-state: paused;
  animation-delay: calc(var(--d, 0s) - var(--t, 0s));
}}
.anim-rise  {{ animation-name: msRise;  animation-duration: 0.34s; animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1); }}
.anim-sweep {{ animation-name: msSweep; animation-duration: 0.28s; animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1); }}
.anim-pop   {{ animation-name: msPop;   animation-duration: 0.36s; animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1); }}
"""


def _render_title_impact(slide: StoryboardSlide) -> str:
    sub_html = (
        f'<p class="ms-sub anim-rise" style="--d:0.22s">{_esc(slide.subtitle)}</p>'
        if slide.subtitle
        else ""
    )
    return (
        '<div class="ms-body">'
        '<span class="ms-badge anim-pop" style="--d:0.00s">✦ 知识讲解</span>'
        f'<h1 class="ms-h1 anim-rise" style="--d:0.06s">{_esc(slide.title)}</h1>'
        '<div class="ms-rule anim-sweep" style="--d:0.16s"></div>'
        f"{sub_html}"
        "</div>"
    )


def _render_progressive_points(slide: StoryboardSlide) -> str:
    parts: list[str] = [
        f'<h2 class="ms-h2 anim-rise" style="--d:0.02s">{_esc(slide.title)}</h2>'
    ]
    delay = 0.10
    for p in slide.paragraphs:
        parts.append(
            f'<p class="ms-para anim-rise" style="--d:{delay:.2f}s">{_esc(p)}</p>'
        )
        delay = min(0.32, delay + 0.07)
    if slide.bullets:
        items_html: list[str] = []
        for b in slide.bullets:
            items_html.append(
                f'<li class="ms-item anim-rise" style="--d:{delay:.2f}s">'
                f'<span class="ms-dot"></span><span>{_esc(b)}</span></li>'
            )
            delay = min(0.34, delay + 0.06)
        parts.append(f'<ul class="ms-list">{"".join(items_html)}</ul>')
    if slide.code:
        parts.append(
            f'<pre class="ms-code anim-pop" style="--d:{delay:.2f}s"><code>{_esc(slide.code)}</code></pre>'
        )
    return f'<div class="ms-body">{"".join(parts)}</div>'


def _render_highlight_quote(slide: StoryboardSlide) -> str:
    sub_html = (
        f'<p class="ms-sub anim-rise" style="--d:0.18s">{_esc(slide.subtitle)}</p>'
        if slide.subtitle
        else ""
    )
    tags_html = ""
    if slide.tags:
        chips = "".join(
            f'<span class="ms-tag anim-pop" style="--d:{min(0.36, 0.24 + i * 0.04):.2f}s">#{_esc(tag)}</span>'
            for i, tag in enumerate(slide.tags[:6])
        )
        tags_html = f'<div class="ms-tags">{chips}</div>'
    return (
        '<div class="ms-body">'
        '<div class="ms-quote-box anim-pop" style="--d:0.00s">'
        '<div class="ms-qmark">“</div>'
        f'<h2 class="ms-h2 anim-rise" style="--d:0.08s">{_esc(slide.title)}</h2>'
        f"{sub_html}{tags_html}"
        "</div></div>"
    )


def render_slide_stage_html(
    slide: StoryboardSlide,
    *,
    size: tuple[int, int] = (1920, 1080),
    palette: dict[str, str] | None = None,
    brand_kit: dict[str, Any] | None = None,
    total_slides: int = 1,
    t_sec: float = DEFAULT_ENTRANCE_S,
) -> str:
    """将单张分镜编译为自包含、零外链的声明式 HTML/CSS 动效舞台文档。"""
    w, h = int(size[0]), int(size[1])
    pal = merge_brand_palette(palette, brand_kit)
    tpl = template_name_for_slide(slide)
    if tpl == "title_impact":
        inner = _render_title_impact(slide)
    elif tpl == "highlight_quote":
        inner = _render_highlight_quote(slide)
    else:
        inner = _render_progressive_points(slide)

    wm_html = f'<div class="ms-wm">{_esc(pal["watermark"])}</div>' if pal["watermark"] else ""
    raw_sec = "封面" if slide.kind == "cover" else (slide.section_title or slide.title)
    if slide.kind != "cover" and raw_sec == slide.title and len(raw_sec) > 22:
        raw_sec = raw_sec[:21].rstrip() + "…"
    sec_label = _esc(raw_sec)
    idx_label = f"{slide.index:02d} / {max(1, int(total_slides)):02d}"
    css = _stage_css(w, h, pal, t_sec)
    js = (
        "window.__msSetStageTime=function(t){"
        "var v=Math.max(0,Number(t)||0).toFixed(4)+'s';"
        "document.documentElement.style.setProperty('--t',v);"
        "var s=document.querySelector('.ms-stage');"
        "if(s){s.setAttribute('data-stage-time',v);void s.offsetWidth;}"
        "};"
    )
    doc = (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{_esc(slide.title)}</title><style>{css}</style></head><body>"
        f'<section class="ms-stage" data-template="{tpl}" data-slide-id="{_esc(slide.slide_id)}" '
        f'data-stage-time="{max(0.0, float(t_sec)):.4f}s">'
        f'<header class="ms-topbar"><span>{sec_label}</span><span>{idx_label}</span></header>'
        f"{inner}{wm_html}"
        f"</section><script>{js}</script></body></html>"
    )
    assert_zero_external_urls(doc)
    return doc


__all__ = [
    "DEFAULT_ENTRANCE_S",
    "DEFAULT_MOTION_FPS",
    "DEFAULT_RENDER_MODE",
    "RENDER_MODES",
    "TEMPLATE_BY_KIND",
    "assert_zero_external_urls",
    "merge_brand_palette",
    "normalize_render_mode",
    "plan_motion_frames",
    "render_slide_stage_html",
    "template_name_for_slide",
]
