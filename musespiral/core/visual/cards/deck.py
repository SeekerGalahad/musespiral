"""B6-1 小红书 3:4 多页图卡 Deck 纯领域模型与确定性切卡/渲染（L1 Domain）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.1

两阶段可编辑 Deck 架构（修复 compose.py 三处硬伤）：
  1. 废弃 _merge_sections —— 绝不合并/丢弃任何 H2 小节标题（16 节长文全保留）；
  2. 按单卡容量上限（正文 ≤180 字或 ≤4 条 bullet）自动分页，续页保留小节标题；
  3. 独立可编辑 deck.json 清单：支持单卡渲染、版本递增与溢出标记（overflow_warn），
     无 Playwright 时提供纯内存 Pillow 确定性兜底渲染（返回 RGB PNG 字节）。

分层约束：本模块归 L1 Domain，严禁 import requests/urllib.request/sqlite3/subprocess。
"""
from __future__ import annotations

import html as _html
import io
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from ...content.parser import ParsedArticle, parse_article
from ..canvas.layout import load_font, wrap_text
from . import deck_style, templates

SCHEMA_VERSION = 1
DEFAULT_RATIO = "3:4"
DEFAULT_THEME = "lapis"

# 单卡容量上限/缩字档位/风格锁上限：单一事实源在 deck_style（B3-S1）
MAX_BODY_CHARS = deck_style.MAX_BODY_CHARS
MAX_BULLETS_PER_SLIDE = deck_style.MAX_BULLETS_PER_SLIDE
BODY_FONT_STEPS = deck_style.BODY_FONT_STEPS
STYLE_LOCK_THEME_MAX = deck_style.STYLE_LOCK_THEME_MAX
STYLE_LOCK_PREFIX_MAX = deck_style.STYLE_LOCK_PREFIX_MAX
MAX_TAGS = 6
SOFT_MAX_SLIDES = 12
XHS_HARD_MAX_SLIDES = 18

VALID_SLIDE_KINDS: tuple[str, ...] = ("cover", "content", "ending")

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*")
_SLIDE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _normalize_tags(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    if isinstance(raw, (list, tuple)):
        return [str(t).strip() for t in raw if str(t).strip()]
    return []


_HEX_BRAND_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _default_brand(palette: dict[str, str], brand: dict[str, Any] | None = None) -> dict[str, Any]:
    src = brand if isinstance(brand, dict) else {}
    out: dict[str, Any] = {
        "accent": str(src.get("accent") or palette.get("primary") or "#2563eb"),
        "footer_text": str(src.get("footer_text") or ""),
        "show_page_number": bool(src.get("show_page_number", True)),
    }
    for key in ("bg", "ink"):
        val = str(src.get(key) or "").strip()
        if val and _HEX_BRAND_RE.fullmatch(val):
            out[key] = val
    for key in ("font_heading", "font_body"):
        val = str(src.get(key) or "").strip()[:120]
        if val:
            out[key] = val
    return out


def _split_long_paragraph(text: str, limit: int = MAX_BODY_CHARS) -> list[str]:
    """超长段落按句末标点切分为 ≤limit 的片段，绝不静默截断丢字。"""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= limit:
        return [cleaned]
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    if len(sentences) <= 1:
        return [cleaned[i : i + limit] for i in range(0, len(cleaned), limit)]
    chunks: list[str] = []
    buf = ""
    for sent in sentences:
        if len(sent) > limit:
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.extend(sent[i : i + limit] for i in range(0, len(sent), limit))
            continue
        candidate = f"{buf}{sent}" if buf else sent
        if len(candidate) <= limit:
            buf = candidate
        else:
            if buf:
                chunks.append(buf)
            buf = sent
    if buf:
        chunks.append(buf)
    return chunks


def _paginate_section(
    title: str,
    paragraphs: list[str],
    bullets: list[str],
    code_blocks: list[str],
) -> list[dict[str, Any]]:
    """把单个 H2 小节按容量上限拆成 1..N 张内容卡，续页保留小节标题。"""
    pages: list[dict[str, Any]] = []
    cur_body: list[str] = []
    cur_bullets: list[str] = []
    cur_chars = 0

    def flush(code: str = "") -> None:
        nonlocal cur_body, cur_bullets, cur_chars
        if cur_body or cur_bullets or code:
            pages.append({
                "title": title,
                "body": list(cur_body),
                "bullets": list(cur_bullets),
                "code": code,
            })
            cur_body, cur_bullets, cur_chars = [], [], 0

    for para in paragraphs:
        for chunk in _split_long_paragraph(para, MAX_BODY_CHARS):
            if cur_body and (cur_chars + len(chunk) > MAX_BODY_CHARS):
                flush()
            cur_body.append(chunk)
            cur_chars += len(chunk)

    for item in bullets:
        item_clean = item.strip()
        if not item_clean:
            continue
        item_len = len(item_clean)
        if cur_bullets and (
            len(cur_bullets) >= MAX_BULLETS_PER_SLIDE
            or cur_chars + item_len > MAX_BODY_CHARS
        ):
            flush()
        elif cur_body and cur_chars + item_len > MAX_BODY_CHARS:
            flush()
        cur_bullets.append(item_clean)
        cur_chars += item_len

    for idx, code in enumerate(code_blocks):
        code_clean = code.rstrip()
        if not code_clean:
            continue
        if cur_chars > MAX_BODY_CHARS // 2 or len(cur_bullets) >= 2:
            flush()
        flush(code=code_clean)

    flush()

    if not pages:
        pages.append({"title": title, "body": [], "bullets": [], "code": ""})

    if len(pages) > 1:
        for i, page in enumerate(pages, start=1):
            page["title"] = f"{title}（{i}/{len(pages)}）"
    return pages


def _clean_text(value: Any) -> str:
    """还原上游 Markdown/HTML 解析残留的实体（如 &quot; / &amp;），保证图卡渲染整洁。"""
    return _html.unescape(str(value or ""))


def _make_slide(
    *,
    index: int,
    kind: str,
    title: str = "",
    subtitle: str = "",
    bullets: list[str] | None = None,
    body: list[str] | None = None,
    code: str = "",
    image_ref: str | None = None,
    style_override: dict[str, Any] | None = None,
    slide_id: str | None = None,
    version: int = 1,
    overflow_warn: bool = False,
) -> dict[str, Any]:
    return {
        "slide_id": slide_id or f"s{index:02d}",
        "index": index,
        "kind": kind if kind in VALID_SLIDE_KINDS else "content",
        "title": _clean_text(title),
        "subtitle": _clean_text(subtitle),
        "bullets": [_clean_text(b) for b in (bullets or []) if str(b).strip()],
        "body": [_clean_text(p) for p in (body or []) if str(p).strip()],
        "code": str(code or ""),
        "image_ref": str(image_ref) if image_ref else None,
        "style_override": dict(style_override) if isinstance(style_override, dict) else {},
        "version": max(1, int(version)),
        "overflow_warn": bool(overflow_warn),
    }


def build_deck_outline(
    article_source: ParsedArticle | str | Path,
    *,
    article_rel: str = "",
    theme: str = DEFAULT_THEME,
    ratio: str = DEFAULT_RATIO,
    brand: dict[str, Any] | None = None,
    style_lock: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """确定性文章 → 可编辑 Deck 大纲（零 LLM，绝不丢弃任何 H2 标题）。

    B3-S1：``style_lock`` 可选透传（归一后随 deck 落盘；None=未锁定）。
    """
    if isinstance(article_source, ParsedArticle):
        article = article_source
        fallback_stem = Path(article_rel).stem if article_rel else "untitled"
    else:
        path = Path(article_source)
        article = parse_article(path)
        fallback_stem = path.stem
        if not article_rel:
            article_rel = path.name

    size = templates.card_size(ratio)
    palette = templates.load_palette(theme)
    brand_cfg = _default_brand(palette, brand)

    title = str(article.metadata.get("title") or fallback_stem)
    tags = _normalize_tags(article.metadata.get("tags"))[:MAX_TAGS]

    lead_paras: list[str] = []
    lead_bullets: list[str] = []
    lead_code: list[str] = []

    sections: list[tuple[str, list[str], list[str], list[str]]] = []
    cur_title: str | None = None
    cur_paras: list[str] = []
    cur_bullets: list[str] = []
    cur_code: list[str] = []

    def close_section() -> None:
        nonlocal cur_title, cur_paras, cur_bullets, cur_code
        if cur_title is not None:
            sections.append((cur_title, cur_paras, cur_bullets, cur_code))
        cur_title, cur_paras, cur_bullets, cur_code = None, [], [], []

    for block in article.blocks:
        btype = block.get("type")
        if btype == "heading":
            text = str(block.get("text", "")).strip()
            if not text:
                continue
            if int(block.get("level", 2)) <= 2:
                close_section()
                cur_title = text
            else:
                (cur_paras if cur_title is not None else lead_paras).append(text)
        elif btype == "paragraph":
            text = str(block.get("text", "")).strip()
            if text:
                (cur_paras if cur_title is not None else lead_paras).append(text)
        elif btype == "list":
            items = [str(it).strip() for it in block.get("items", []) if str(it).strip()]
            if items:
                (cur_bullets if cur_title is not None else lead_bullets).extend(items)
        elif btype == "quote":
            text = str(block.get("text", "")).strip()
            if text:
                (cur_paras if cur_title is not None else lead_paras).append(f"「{text}」")
        elif btype == "code":
            code_text = str(block.get("code", "")).rstrip()
            if code_text:
                (cur_code if cur_title is not None else lead_code).append(code_text)
    close_section()

    # 封面卡：长标题按标点拆分主副标，避免封面字多溢出
    subtitle = lead_paras[0] if lead_paras else str(article.metadata.get("digest") or "")
    lead_rest = lead_paras[1:]
    cover_title = title
    cover_width = sum(2 if ord(ch) > 127 else 1 for ch in cover_title)
    if cover_width > 32:
        for sep in ("：", ":", "——", " — ", " | ", "｜"):
            if sep in cover_title:
                head_t, tail_t = cover_title.split(sep, 1)
                head_s, tail_s = head_t.strip(), tail_t.strip()
                head_w = sum(2 if ord(ch) > 127 else 1 for ch in head_s)
                if 6 <= head_w <= 40:
                    cover_title = head_s
                    if tail_s and tail_s not in subtitle:
                        subtitle = f"{tail_s} · {subtitle}" if subtitle else tail_s
                    break

    slides: list[dict[str, Any]] = []
    slides.append(
        _make_slide(
            index=1,
            kind="cover",
            title=cover_title,
            subtitle=subtitle[:120],
        )
    )

    # 导语余文分页
    if lead_rest or lead_bullets or lead_code:
        for page in _paginate_section("核心导读", lead_rest, lead_bullets, lead_code):
            slides.append(
                _make_slide(
                    index=len(slides) + 1,
                    kind="content",
                    title=page["title"],
                    body=page["body"],
                    bullets=page["bullets"],
                    code=page["code"],
                )
            )

    # 逐 H2 小节分页（严禁 _merge_sections，每个 H2 标题 100% 保留）
    for sec_title, sec_paras, sec_bullets, sec_code in sections:
        for page in _paginate_section(sec_title, sec_paras, sec_bullets, sec_code):
            slides.append(
                _make_slide(
                    index=len(slides) + 1,
                    kind="content",
                    title=page["title"],
                    body=page["body"],
                    bullets=page["bullets"],
                    code=page["code"],
                )
            )

    # 无内容卡时保底 1 张摘要卡
    if len(slides) == 1:
        fallback_body = [subtitle] if subtitle else [title]
        slides.append(
            _make_slide(
                index=2,
                kind="content",
                title="核心要点",
                body=fallback_body,
            )
        )

    # 结尾互动卡
    slides.append(
        _make_slide(
            index=len(slides) + 1,
            kind="ending",
            title="觉得有用就点赞收藏吧",
            subtitle="评论区留下你的问题，下期继续拆解",
            bullets=tags,
        )
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "article": article_rel,
        "ratio": ratio,
        "size": [size[0], size[1]],
        "theme": theme,
        "brand": brand_cfg,
        # B3-S1：跨载体视觉锚点（与 design.json 同构；None=未锁定）
        "style_lock": normalize_style_lock(style_lock),
        "slides": slides,
    }


# ── B3-S1 风格锁与溢出预检：实现拆在 deck_style.py（单文件 ≤400 行红线），
# 此处 re-export 保住设计文档点名的符号面（deck.normalize_style_lock 等恒可用）。
normalize_style_lock = deck_style.normalize_style_lock
estimate_slide_overflow = deck_style.estimate_slide_overflow
check_deck_overflow = deck_style.check_deck_overflow
resolve_style_lock_merge = deck_style.resolve_style_lock_merge


def validate_and_normalize_deck(raw: dict[str, Any]) -> dict[str, Any]:
    """校验并规范化 deck.json（用户编辑或 AI 输出均可复用）。"""
    if not isinstance(raw, dict):
        raise ValueError("deck 必须是 JSON 对象")
    ratio = str(raw.get("ratio") or DEFAULT_RATIO)
    size = templates.card_size(ratio)
    theme = str(raw.get("theme") or DEFAULT_THEME)
    palette = templates.load_palette(theme)
    brand_cfg = _default_brand(palette, raw.get("brand"))

    raw_slides = raw.get("slides")
    if not isinstance(raw_slides, list) or not raw_slides:
        raise ValueError("deck.slides 必须是非空数组")

    seen_ids: set[str] = set()
    slides: list[dict[str, Any]] = []
    for i, item in enumerate(raw_slides, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"slides[{i - 1}] 必须是对象")
        sid = str(item.get("slide_id") or f"s{i:02d}").strip()
        if not _SLIDE_ID_RE.match(sid) or sid in seen_ids:
            sid = f"s{i:02d}"
            while sid in seen_ids:
                sid = f"s{i:02d}_{len(seen_ids)}"
        seen_ids.add(sid)
        slides.append(
            _make_slide(
                index=i,
                kind=str(item.get("kind") or ("cover" if i == 1 else "content")),
                title=str(item.get("title") or ""),
                subtitle=str(item.get("subtitle") or ""),
                bullets=item.get("bullets") if isinstance(item.get("bullets"), list) else [],
                body=item.get("body") if isinstance(item.get("body"), list) else [],
                code=str(item.get("code") or ""),
                image_ref=item.get("image_ref"),
                style_override=item.get("style_override"),
                slide_id=sid,
                version=int(item.get("version") or 1),
                overflow_warn=bool(item.get("overflow_warn", False)),
            )
        )

    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "article": str(raw.get("article") or ""),
        "ratio": ratio,
        "size": [size[0], size[1]],
        "theme": theme,
        "brand": brand_cfg,
        # B3-S1：跨载体视觉锚点（None=未锁定；老 deck.json 缺键零破坏补 None）
        "style_lock": normalize_style_lock(raw.get("style_lock")),
        "slides": slides,
    }
    sha = str(raw.get("source_sha256") or "").strip()
    if sha:
        out["source_sha256"] = sha
    return out


def merge_ai_outline(
    ai_slides: list[dict[str, Any]],
    *,
    article_rel: str,
    theme: str = DEFAULT_THEME,
    ratio: str = DEFAULT_RATIO,
    brand: dict[str, Any] | None = None,
    style_lock: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """将 AI 拆解出的 slides 列表归一为标准 deck.json。"""
    if not isinstance(ai_slides, list) or not ai_slides:
        raise ValueError("AI 拆解结果缺少有效 slides 列表")
    return validate_and_normalize_deck({
        "schema_version": SCHEMA_VERSION,
        "article": article_rel,
        "ratio": ratio,
        "theme": theme,
        "brand": brand or {},
        "style_lock": style_lock,
        "slides": ai_slides[:XHS_HARD_MAX_SLIDES],
    })


# ── HTML 渲染（复用 templates 色板与容器契约）───────────────────────────


def _esc(text: str) -> str:
    return _html.escape(text, quote=False)


_UNSAFE_CSS_FONT_RE = re.compile(r"[;<>\r\n\t]+")


def _safe_css_font(raw: Any, fallback: str) -> str:
    """将字体栈安全归一为可嵌入双引号 HTML style 属性的 CSS font-family 值。"""
    cleaned = _UNSAFE_CSS_FONT_RE.sub("", str(raw or "").replace('"', "'")).strip()
    if not cleaned:
        cleaned = fallback.replace('"', "'")
    return _esc(cleaned)


def render_slide_html(
    slide: dict[str, Any],
    deck: dict[str, Any],
    *,
    font_size: int = 36,
    total_slides: int | None = None,
) -> str:
    """单张卡 → <section class="musespiral-card ..."> 纯内联 CSS HTML 片段。"""
    ratio = str(deck.get("ratio") or DEFAULT_RATIO)
    size = templates.card_size(ratio)
    w, h = size
    palette = templates.load_palette(str(deck.get("theme") or DEFAULT_THEME))
    brand = _default_brand(palette, deck.get("brand"))
    override = slide.get("style_override") or {}

    accent = str(override.get("accent") or brand["accent"])
    bg = str(override.get("background") or brand.get("bg") or palette["background"])
    text_color = str(override.get("text") or brand.get("ink") or palette["text"])
    muted = palette["muted"]
    code_bg = palette["code_bg"]
    font_heading = _safe_css_font(brand.get("font_heading"), templates.FONT_STACK)
    font_body = _safe_css_font(brand.get("font_body"), templates.FONT_STACK)

    kind = str(slide.get("kind") or "content")
    title = str(slide.get("title") or "")
    subtitle = str(slide.get("subtitle") or "")
    body = [str(p) for p in (slide.get("body") or []) if str(p).strip()]
    bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
    code = str(slide.get("code") or "")
    idx = int(slide.get("index") or 1)
    total = total_slides or len(deck.get("slides") or [slide])

    footer_left = _esc(brand["footer_text"]) if brand["footer_text"] else ""
    footer_right = f"{idx} / {total}" if brand["show_page_number"] else ""
    footer_html = (
        '<div class="ms-card-footer" style="margin-top:auto;padding-top:32px;'
        "display:flex;justify-content:space-between;align-items:center;"
        f'font-size:26px;color:{muted};border-top:2px solid {code_bg};">'
        f"<span>{footer_left}</span><span>{footer_right}</span></div>"
        if (footer_left or footer_right)
        else ""
    )

    inner_parts: list[str] = []
    if kind == "cover":
        inner_parts.append(
            f'<div style="width:112px;height:14px;background:{accent};'
            'border-radius:7px;margin-bottom:52px;"></div>'
        )
        inner_parts.append(
            f'<h1 style="margin:0;font-size:60px;line-height:1.35;font-weight:700;'
            f'color:{text_color};font-family:{font_heading};">{_esc(title)}</h1>'
        )
        if subtitle:
            inner_parts.append(
                f'<p style="margin:36px 0 0;font-size:{max(32, font_size + 4)}px;'
                f'line-height:1.55;color:{muted};">{_esc(subtitle)}</p>'
            )
    elif kind == "ending":
        inner_parts.append(
            f'<div style="width:96px;height:12px;background:{accent};'
            'border-radius:6px;margin-bottom:44px;"></div>'
        )
        inner_parts.append(
            f'<h2 style="margin:0;font-size:50px;line-height:1.4;font-weight:700;'
            f'color:{text_color};font-family:{font_heading};">{_esc(title or "觉得有用就点个赞，关注不迷路")}</h2>'
        )
        if subtitle:
            inner_parts.append(
                f'<p style="margin:28px 0 0;font-size:{font_size}px;line-height:1.6;'
                f'color:{muted};">{_esc(subtitle)}</p>'
            )
        if bullets:
            chips = "".join(
                f'<span style="display:inline-block;margin:12px 14px 0 0;padding:12px 28px;'
                f"border:3px solid {accent};border-radius:999px;font-size:30px;"
                f'color:{accent};">#{_esc(t.lstrip("#"))}</span>'
                for t in bullets[:MAX_TAGS]
            )
            inner_parts.append(f'<div style="margin-top:44px;">{chips}</div>')
    else:
        inner_parts.append(
            f'<div style="display:flex;align-items:center;gap:18px;margin-bottom:36px;">'
            f'<span style="display:inline-block;width:12px;height:44px;'
            f'background:{accent};border-radius:6px;flex-shrink:0;"></span>'
            f'<h2 style="margin:0;font-size:44px;line-height:1.35;font-weight:700;'
            f'color:{accent};font-family:{font_heading};">{_esc(title)}</h2></div>'
        )
        for para in body:
            inner_parts.append(
                f'<p style="margin:0 0 24px;font-size:{font_size}px;line-height:1.68;'
                f'color:{text_color};">{_esc(para).replace(chr(10), "<br>")}</p>'
            )
        if bullets:
            items_html = "".join(
                f'<li style="margin:0 0 18px;font-size:{font_size}px;line-height:1.6;'
                f'color:{text_color};">{_esc(b)}</li>'
                for b in bullets
            )
            inner_parts.append(
                f'<ul style="margin:4px 0 24px;padding-left:36px;">{items_html}</ul>'
            )
        if code:
            code_fs = max(22, font_size - 8)
            inner_parts.append(
                f'<pre style="margin:8px 0 16px;padding:24px;border-radius:16px;'
                f"background:{code_bg};font-size:{code_fs}px;line-height:1.55;"
                f'white-space:pre-wrap;word-break:break-word;font-family:Menlo,Consolas,monospace;'
                f'color:{text_color};">{_esc(code)}</pre>'
            )

    content_justify = "center" if kind in ("cover", "ending") else "flex-start"
    body_wrap = (
        f'<div class="ms-card-body" style="flex:1;display:flex;flex-direction:column;'
        f'justify-content:{content_justify};overflow:hidden;">'
        + "".join(inner_parts)
        + "</div>"
    )
    sid = _esc(str(slide.get("slide_id") or f"s{idx:02d}"))
    return (
        f'<section class="musespiral-card musespiral-card--{kind}" '
        f'data-slide-id="{sid}" data-w="{w}" data-h="{h}" '
        f'style="box-sizing:border-box;width:{w}px;height:{h}px;'
        f"padding:{templates.SAFE_MARGIN}px;margin:0 auto 24px;background:{bg};"
        f"overflow:hidden;font-family:{font_body};"
        f'display:flex;flex-direction:column;">'
        + body_wrap
        + footer_html
        + "</section>"
    )


def render_deck_html(deck: dict[str, Any]) -> str:
    """整套 Deck → 单文件 HTML（预览或整套 Playwright 截图）。"""
    slides = deck.get("slides") or []
    total = len(slides)
    sections = [
        render_slide_html(s, deck, total_slides=total)
        for s in slides
    ]
    title = str(slides[0].get("title") or "XHS Deck") if slides else "XHS Deck"
    return templates.document(sections, title=title)


# ── 纯内存 Pillow 确定性兜底渲染（无 Playwright 时自动降级）────────────


def _hex_rgb(value: str, fallback: tuple[int, int, int] = (31, 41, 55)) -> tuple[int, int, int]:
    v = str(value or "").lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) >= 6:
        try:
            return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _draw_slide_pillow_once(
    slide: dict[str, Any],
    deck: dict[str, Any],
    *,
    body_font_size: int,
    total_slides: int,
) -> tuple[Image.Image, bool]:
    """用 Pillow 绘制单卡，返回 (RGB Image, overflow_warn)。"""
    ratio = str(deck.get("ratio") or DEFAULT_RATIO)
    w, h = templates.card_size(ratio)
    palette = templates.load_palette(str(deck.get("theme") or DEFAULT_THEME))
    brand = _default_brand(palette, deck.get("brand"))
    override = slide.get("style_override") or {}

    bg = _hex_rgb(override.get("background") or brand.get("bg") or palette["background"], (255, 255, 255))
    accent = _hex_rgb(override.get("accent") or brand["accent"], (37, 99, 235))
    text_rgb = _hex_rgb(override.get("text") or brand.get("ink") or palette["text"], (31, 41, 55))
    muted_rgb = _hex_rgb(palette["muted"], (107, 114, 128))
    code_bg = _hex_rgb(palette["code_bg"], (243, 244, 246))

    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)

    margin = templates.SAFE_MARGIN
    max_w = w - 2 * margin
    footer_h = 72 if (brand["footer_text"] or brand["show_page_number"]) else 0
    content_bottom = h - margin - footer_h

    kind = str(slide.get("kind") or "content")
    title = str(slide.get("title") or "")
    subtitle = str(slide.get("subtitle") or "")
    body = [str(p) for p in (slide.get("body") or []) if str(p).strip()]
    bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
    code = str(slide.get("code") or "")
    idx = int(slide.get("index") or 1)

    font_title = load_font(56 if kind == "cover" else 44)
    font_body = load_font(body_font_size)
    font_code = load_font(max(22, body_font_size - 8))
    font_footer = load_font(26)

    y = margin + (180 if kind in ("cover", "ending") else 0)
    overflow = False

    if kind == "cover":
        draw.rounded_rectangle([margin, y, margin + 112, y + 14], radius=7, fill=accent)
        y += 56
        for line in wrap_text(title, font_title, max_w):
            draw.text((margin, y), line, font=font_title, fill=text_rgb)
            y += 74
        if subtitle:
            y += 24
            for line in wrap_text(subtitle, font_body, max_w):
                if y + body_font_size > content_bottom:
                    overflow = True
                    break
                draw.text((margin, y), line, font=font_body, fill=muted_rgb)
                y += int(body_font_size * 1.55)
    elif kind == "ending":
        draw.rounded_rectangle([margin, y, margin + 96, y + 12], radius=6, fill=accent)
        y += 52
        heading = title or "觉得有用就点个赞，关注不迷路"
        for line in wrap_text(heading, font_title, max_w):
            draw.text((margin, y), line, font=font_title, fill=text_rgb)
            y += 66
        if subtitle:
            y += 20
            for line in wrap_text(subtitle, font_body, max_w):
                draw.text((margin, y), line, font=font_body, fill=muted_rgb)
                y += int(body_font_size * 1.5)
        if bullets:
            y += 28
            tag_line = "  ".join(f"#{t.lstrip('#')}" for t in bullets[:MAX_TAGS])
            for line in wrap_text(tag_line, font_body, max_w):
                if y + body_font_size > content_bottom:
                    overflow = True
                    break
                draw.text((margin, y), line, font=font_body, fill=accent)
                y += int(body_font_size * 1.5)
    else:
        draw.rounded_rectangle([margin, y + 4, margin + 12, y + 48], radius=6, fill=accent)
        for line in wrap_text(title, font_title, max_w - 28):
            draw.text((margin + 28, y), line, font=font_title, fill=accent)
            y += 60
        y += 24
        line_h = int(body_font_size * 1.65)
        for para in body:
            for line in wrap_text(para, font_body, max_w):
                if y + line_h > content_bottom:
                    overflow = True
                    break
                draw.text((margin, y), line, font=font_body, fill=text_rgb)
                y += line_h
            y += 12
        for b in bullets:
            for j, line in enumerate(wrap_text(b, font_body, max_w - 36)):
                if y + line_h > content_bottom:
                    overflow = True
                    break
                prefix = "• " if j == 0 else "  "
                draw.text((margin + 8, y), f"{prefix}{line}", font=font_body, fill=text_rgb)
                y += line_h
            y += 8
        if code:
            code_lines: list[str] = []
            for raw_ln in code.splitlines():
                code_lines.extend(wrap_text(raw_ln or " ", font_code, max_w - 48))
            code_lh = int(max(22, body_font_size - 8) * 1.5)
            box_h = len(code_lines) * code_lh + 36
            if y + box_h > content_bottom:
                overflow = True
            box_bottom = min(content_bottom, y + box_h)
            if box_bottom > y + 24:
                draw.rounded_rectangle(
                    [margin, y, margin + max_w, box_bottom],
                    radius=16,
                    fill=code_bg,
                )
                cy = y + 18
                for cl in code_lines:
                    if cy + code_lh > box_bottom - 8:
                        overflow = True
                        break
                    draw.text((margin + 24, cy), cl, font=font_code, fill=text_rgb)
                    cy += code_lh

    # 页脚与页码
    if footer_h:
        fy = h - margin - 42
        draw.line([(margin, fy - 16), (w - margin, fy - 16)], fill=code_bg, width=2)
        if brand["footer_text"]:
            draw.text((margin, fy), brand["footer_text"], font=font_footer, fill=muted_rgb)
        if brand["show_page_number"]:
            page_str = f"{idx} / {total_slides}"
            bbox = draw.textbbox((0, 0), page_str, font=font_footer)
            pw = bbox[2] - bbox[0]
            draw.text((w - margin - pw, fy), page_str, font=font_footer, fill=muted_rgb)

    return img, overflow


def render_slide_pillow(
    slide: dict[str, Any],
    deck: dict[str, Any],
    *,
    total_slides: int | None = None,
) -> tuple[bytes, bool]:
    """纯内存 Pillow 渲染单卡：先按 36px，若溢出自动降 1 档 30px，返回 (png_bytes, overflow_warn)。"""
    total = total_slides or len(deck.get("slides") or [slide])
    img: Image.Image | None = None
    overflow = False
    for fs in BODY_FONT_STEPS:
        img, overflow = _draw_slide_pillow_once(
            slide, deck, body_font_size=fs, total_slides=total
        )
        if not overflow:
            break
    assert img is not None
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), overflow


__all__ = [
    "BODY_FONT_STEPS",
    "DEFAULT_RATIO",
    "DEFAULT_THEME",
    "MAX_BODY_CHARS",
    "MAX_BULLETS_PER_SLIDE",
    "SCHEMA_VERSION",
    "SOFT_MAX_SLIDES",
    "STYLE_LOCK_PREFIX_MAX",
    "STYLE_LOCK_THEME_MAX",
    "XHS_HARD_MAX_SLIDES",
    "build_deck_outline",
    "check_deck_overflow",
    "estimate_slide_overflow",
    "merge_ai_outline",
    "normalize_style_lock",
    "render_deck_html",
    "render_slide_html",
    "render_slide_pillow",
    "resolve_style_lock_merge",
    "validate_and_normalize_deck",
]
