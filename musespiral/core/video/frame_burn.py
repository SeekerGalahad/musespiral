"""B6-2 底图 Pillow 兜底渲染与字幕 Cue 内存烙帧（L1 Domain 纯层，零 subprocess/网络）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.2.1

为什么用 Pillow 烙字幕帧而非 ffmpeg `subtitles`/`drawtext`：
  - 本机 Homebrew `ffmpeg 8.1` 编译选项不含 `libass` 与 `libfreetype`（`drawtext`），
    直接调滤镜必败；
  - 每张幻灯片只渲染 1 张无字幕底图（底部预留 18% 高度字幕安全区），每条字幕 Cue
    用 Pillow 在内存中叠加半透明圆角字幕框（自动双行换行）+ 底部进度条，耗时 ~15ms/帧，
    中文 PingFang/Noto 字体 100% 锐利可见。
"""
from __future__ import annotations

from typing import Any

from PIL import Image, ImageDraw

from ..visual.canvas.layout import load_font, wrap_text

# 底部字幕安全区高度占比（设计 §4.2.1：18%）
SUBTITLE_SAFE_RATIO = 0.18
# 字幕最多展示行数（双行自动换行）
_MAX_SUBTITLE_LINES = 2


def _hex_rgb(value: str, fallback: tuple[int, int, int] = (37, 99, 235)) -> tuple[int, int, int]:
    """hex 色值 → (R, G, B)，非法色值回退 fallback。"""
    v = (value or "").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) >= 6:
        try:
            return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def render_slide_base_pillow(
    slide: Any,
    *,
    size: tuple[int, int] = (1920, 1080),
    palette: dict[str, str] | None = None,
    total_slides: int = 1,
) -> Image.Image:
    """无 Playwright 时的确定性 Pillow 底图渲染（支持 16:9 与 9:16，底部预留 18% 字幕安全区）。"""
    w, h = size
    pal = palette or {}
    bg_rgb = _hex_rgb(pal.get("background", "#ffffff"), (255, 255, 255))
    primary_rgb = _hex_rgb(pal.get("primary", "#2563eb"), (37, 99, 235))
    text_rgb = _hex_rgb(pal.get("text", "#1f2937"), (31, 41, 55))
    muted_rgb = _hex_rgb(pal.get("muted", "#6b7280"), (107, 114, 128))
    code_bg_rgb = _hex_rgb(pal.get("code_bg", "#f3f4f6"), (243, 244, 246))

    img = Image.new("RGB", (w, h), bg_rgb)
    draw = ImageDraw.Draw(img)

    is_landscape = w >= h
    pad_x = 112 if is_landscape else 84
    pad_top = 84 if is_landscape else 104
    safe_bottom = max(120, int(h * SUBTITLE_SAFE_RATIO))
    content_w = w - 2 * pad_x
    max_y = h - safe_bottom - 20

    # 顶部细装饰条 + 页码角标
    draw.rectangle([(0, 0), (w, 8)], fill=primary_rgb)
    idx_num = int(getattr(slide, "index", 1) or 1)
    badge_font = load_font(24)
    badge_text = f"{idx_num} / {max(1, total_slides)}"
    badge_w = int(badge_font.getlength(badge_text))
    draw.text((w - pad_x - badge_w, 34), badge_text, fill=muted_rgb, font=badge_font)

    kind = str(getattr(slide, "kind", "content") or "content")
    title = str(getattr(slide, "title", "") or "")
    subtitle = str(getattr(slide, "subtitle", "") or "")
    paragraphs = list(getattr(slide, "paragraphs", []) or [])
    bullets = list(getattr(slide, "bullets", []) or [])
    code = str(getattr(slide, "code", "") or "")
    tags = list(getattr(slide, "tags", []) or [])

    y = pad_top
    if kind == "cover":
        y = max(pad_top, int((h - safe_bottom) * 0.28))
        draw.rounded_rectangle([(pad_x, y), (pad_x + 110, y + 12)], radius=6, fill=primary_rgb)
        y += 44
        t_font = load_font(62 if is_landscape else 56)
        for ln in wrap_text(title, t_font, content_w)[:4]:
            if y > max_y:
                break
            draw.text((pad_x, y), ln, fill=text_rgb, font=t_font)
            y += int((62 if is_landscape else 56) * 1.32)
        if subtitle and y < max_y:
            y += 18
            s_font = load_font(36)
            for ln in wrap_text(subtitle, s_font, content_w)[:3]:
                if y > max_y:
                    break
                draw.text((pad_x, y), ln, fill=muted_rgb, font=s_font)
                y += 54
    elif kind == "ending":
        y = max(pad_top, int((h - safe_bottom) * 0.28))
        t_font = load_font(48)
        draw.text((pad_x, y), title or "小结与互动", fill=primary_rgb, font=t_font)
        y += 72
        if subtitle:
            s_font = load_font(40)
            for ln in wrap_text(subtitle, s_font, content_w)[:3]:
                if y > max_y:
                    break
                draw.text((pad_x, y), ln, fill=text_rgb, font=s_font)
                y += 60
        if tags and y + 56 < max_y:
            y += 24
            tag_font = load_font(28)
            tx = pad_x
            for tag in tags[:6]:
                label = f"#{tag}"
                tw = int(tag_font.getlength(label)) + 40
                if tx + tw > w - pad_x:
                    tx = pad_x
                    y += 60
                if y + 48 > max_y:
                    break
                draw.rounded_rectangle(
                    [(tx, y), (tx + tw, y + 48)],
                    radius=24,
                    outline=primary_rgb,
                    width=3,
                )
                draw.text((tx + 20, y + 8), label, fill=primary_rgb, font=tag_font)
                tx += tw + 16
    else:
        t_font = load_font(46 if is_landscape else 44)
        for ln in wrap_text(title, t_font, content_w)[:2]:
            draw.text((pad_x, y), ln, fill=primary_rgb, font=t_font)
            y += 62
        y += 18

        body_px = 34 if is_landscape else 36
        b_font = load_font(body_px)
        line_h = int(body_px * 1.55)

        for p in paragraphs:
            for ln in wrap_text(p, b_font, content_w):
                if y + line_h > max_y:
                    break
                draw.text((pad_x, y), ln, fill=text_rgb, font=b_font)
                y += line_h
            y += 12

        for b in bullets:
            bullet_lines = wrap_text(b, b_font, content_w - 36)
            for bi, ln in enumerate(bullet_lines):
                if y + line_h > max_y:
                    break
                if bi == 0:
                    draw.ellipse(
                        [(pad_x + 6, y + body_px // 2 - 4), (pad_x + 16, y + body_px // 2 + 6)],
                        fill=primary_rgb,
                    )
                draw.text((pad_x + 32, y), ln, fill=text_rgb, font=b_font)
                y += line_h
            y += 10

        if code and y + 80 < max_y:
            c_font = load_font(24)
            code_lines = code.splitlines()
            rendered_lines: list[str] = []
            for raw_ln in code_lines:
                wrapped = wrap_text(raw_ln, c_font, content_w - 48) or [""]
                rendered_lines.extend(wrapped)
            box_h = min(max_y - y, max(72, len(rendered_lines) * 34 + 36))
            draw.rounded_rectangle(
                [(pad_x, y), (w - pad_x, y + box_h)],
                radius=14,
                fill=code_bg_rgb,
            )
            cy = y + 18
            for cln in rendered_lines:
                if cy + 32 > y + box_h - 10:
                    break
                draw.text((pad_x + 24, cy), cln, fill=text_rgb, font=c_font)
                cy += 34

    return img


def burn_subtitle_frame(
    base_img: Image.Image,
    subtitle_text: str = "",
    *,
    progress: float = 0.0,
    accent_color: str = "#2563eb",
) -> Image.Image:
    """将单条字幕 Cue（双行自动换行 + 半透明圆角底框）与底部进度条烙入底图。

    输入输出均为内存 PIL Image，零磁盘/子进程依赖，单帧耗时 ~15ms。
    """
    rgba = base_img.convert("RGBA")
    w, h = rgba.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 1. 底部进度条（高 8px）
    bar_h = 8
    clamped_progress = max(0.0, min(1.0, float(progress)))
    accent_rgb = _hex_rgb(accent_color, (37, 99, 235))
    draw.rectangle([(0, h - bar_h), (w, h)], fill=(15, 23, 42, 60))
    if clamped_progress > 0.0:
        bar_w = max(1, int(round(w * clamped_progress)))
        draw.rectangle([(0, h - bar_h), (bar_w, h)], fill=(*accent_rgb, 235))

    # 2. 字幕条（位于底部 18% 安全区，支持双行自动换行 + 半透明圆角底框）
    clean_sub = " ".join((subtitle_text or "").strip().splitlines()).strip()
    if clean_sub:
        is_landscape = w >= h
        font_px = 42 if is_landscape else 38
        font = load_font(font_px)
        margin_x = 120 if is_landscape else 64
        pad_x = 32
        pad_y = 18
        max_text_w = max(200, w - 2 * margin_x - 2 * pad_x)

        lines = wrap_text(clean_sub, font, max_text_w)
        if len(lines) > _MAX_SUBTITLE_LINES:
            # 超出两行时第二行末尾加省略号，不溢出安全区
            second = lines[1]
            if len(second) > 2:
                second = second[:-1] + "…"
            lines = [lines[0], second]

        line_h = int(font_px * 1.36)
        max_line_w = max((int(font.getlength(ln)) for ln in lines), default=0)
        box_w = min(w - 2 * margin_x, max_line_w + 2 * pad_x)
        box_h = len(lines) * line_h + 2 * pad_y

        safe_top = int(h * (1.0 - SUBTITLE_SAFE_RATIO))
        safe_bottom = h - bar_h - 14
        safe_center_y = (safe_top + safe_bottom) // 2
        box_top = max(safe_top, safe_center_y - box_h // 2)
        box_bottom = min(safe_bottom, box_top + box_h)
        box_left = (w - box_w) // 2
        box_right = box_left + box_w

        draw.rounded_rectangle(
            [(box_left, box_top), (box_right, box_bottom)],
            radius=16,
            fill=(15, 23, 42, 205),
        )

        ty = box_top + pad_y
        for ln in lines:
            lw = int(font.getlength(ln))
            tx = (w - lw) // 2
            # 轻阴影提升高对比度可读性
            draw.text((tx + 2, ty + 2), ln, fill=(0, 0, 0, 180), font=font)
            draw.text((tx, ty), ln, fill=(255, 255, 255, 255), font=font)
            ty += line_h

    composited = Image.alpha_composite(rgba, overlay)
    return composited.convert("RGB")
