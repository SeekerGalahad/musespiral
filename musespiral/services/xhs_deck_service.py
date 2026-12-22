"""B6-1 小红书 3:4 多页图卡 Deck 服务层（L2 Service，零 studio 依赖）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.1

职责：
  - build_deck：生成或保存可编辑 `<stem>.xhs_deck/deck.json`（确定性默认，可选 AI 拆解 task="xhs_deck_outline"）
  - render_deck：批量渲染全套 3:4 PNG（Playwright 优先 + 溢出自动缩字 + 无浏览器降级 Pillow）
  - render_single_slide：单卡重绘（仅重渲染目标 slide_id，原子替换 PNG，递增 version）
  - 并发护栏（Q5）：同文章路径共享进程内 threading.Lock，整套渲染与单卡重绘严格串行；
    整套渲染进行中再次发起整套渲染抛 DeckBusyError（表现层转 409 Conflict）。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from ..browser.session import BrowserNotInstalled, _sync_playwright
from ..core.content.parser import article_body_sha256, parse_article
from ..core.visual.cards import deck as deck_core
from ..core.visual.cards import templates as card_templates
from ..core.visual.poster import _offline_route
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.storage.filesystem import atomic_write_bytes as _atomic_write

ChatFn = Callable[..., str]
ProgressCb = Callable[[int, int, str], None]

DECK_DIR_SUFFIX = ".xhs_deck"
DECK_JSON_NAME = "deck.json"
SLIDES_SUBDIR = "slides"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# F45 方言守门纳管模板（零供应商/模型名）
OUTLINE_PROMPT_TEMPLATE = (
    "将以下文章拆解为小红书 3:4 多页图文卡片大纲（1 张封面卡 + 若干内容要点卡 + 1 张结尾互动卡）。\n"
    "要求：\n"
    "1. 保留文章全部核心章节观点，不要丢失重要小节；\n"
    "2. 每张内容卡正文不超过 180 字或 4 条要点；\n"
    "3. 仅输出 JSON 数组，每项包含 kind (cover|content|ending)、title、subtitle、bullets、body。\n\n"
    "标题：{title}\n"
    "正文：\n{body}\n"
)

_JSON_BLOCK_RE = re.compile(r"\[[\s\S]*\]")

# Q5 并发边界：按规范化文章路径索引的进程内锁与活跃渲染集
_LOCKS_GUARD = threading.Lock()
_ARTICLE_LOCKS: dict[str, threading.Lock] = {}
_ACTIVE_RENDERS: set[str] = set()


class DeckBusyError(RuntimeError):
    """同一篇文章已有渲染任务在执行（表现层映射为 409 Conflict）。"""


def _lock_key(article_path: str | Path) -> str:
    return str(Path(article_path).expanduser().resolve())


def _article_lock(article_path: str | Path) -> threading.Lock:
    key = _lock_key(article_path)
    with _LOCKS_GUARD:
        lock = _ARTICLE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _ARTICLE_LOCKS[key] = lock
        return lock


def is_rendering(article_path: str | Path) -> bool:
    key = _lock_key(article_path)
    with _LOCKS_GUARD:
        return key in _ACTIVE_RENDERS


def deck_dir(article_path: str | Path) -> Path:
    p = Path(article_path)
    return p.parent / f"{p.stem}{DECK_DIR_SUFFIX}"


def deck_json_path(article_path: str | Path) -> Path:
    return deck_dir(article_path) / DECK_JSON_NAME


def slides_dir(article_path: str | Path) -> Path:
    return deck_dir(article_path) / SLIDES_SUBDIR


def slide_png_path(article_path: str | Path, slide_id: str) -> Path:
    return slides_dir(article_path) / f"{slide_id}.png"


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write(path, raw)


def _write_png_atomic(path: Path, data: bytes) -> None:
    if not data or not data.startswith(PNG_MAGIC):
        raise RuntimeError(f"生成的 PNG 字节无效（缺少 PNG 魔数）: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".xhs_slide_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_deck(article_path: str | Path) -> dict[str, Any] | None:
    """读取 `<stem>.xhs_deck/deck.json`；不存在或损坏返回 None。"""
    p = deck_json_path(article_path)
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return deck_core.validate_and_normalize_deck(raw)
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _parse_ai_slides(text: str) -> list[dict[str, Any]] | None:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    m = _JSON_BLOCK_RE.search(cleaned)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list) and all(isinstance(x, dict) for x in parsed) and parsed:
        return parsed
    return None


def _resolve_style_lock(
    article_path: Path,
    *,
    theme: str,
    style_lock: dict[str, Any] | None,
) -> tuple[str, dict[str, Any] | None]:
    """B3-S1 风格锁合并：读旧 deck.json → 交纯函数三态判定 → 补 locked_at。

    三态语义见 ``deck_core.resolve_style_lock_merge``（§3.3-2 单一事实源）：
    未传（None）=保留旧锁；``{}`` / ``{"clear": True}`` =清除；其余 dict =覆盖。
    """
    from ..jobs.store import now_iso as _now_iso

    previous = load_deck(article_path)
    prev_lock = (previous or {}).get("style_lock") if previous else None
    effective_theme, lock = deck_core.resolve_style_lock_merge(prev_lock, style_lock, theme)
    if lock is not None and not lock.get("locked_at"):
        lock["locked_at"] = _now_iso()
    return effective_theme, lock


def build_deck(
    article_path: str | Path,
    *,
    mode: str = "deterministic",
    theme: str = deck_core.DEFAULT_THEME,
    ratio: str = deck_core.DEFAULT_RATIO,
    brand: dict[str, Any] | None = None,
    slides: list[dict[str, Any]] | None = None,
    article_rel: str = "",
    chat_fn: ChatFn | None = None,
    style_lock: dict[str, Any] | None = None,
    brand_kit_id: str | None = None,
) -> dict[str, Any]:
    """生成或保存可编辑 Deck 大纲至 `<stem>.xhs_deck/deck.json`。

    B3-S1 风格锁语义（§3.3-2）：
      - ``style_lock=None``（调用方未传）且旧 deck.json 已有锁 → **默认保留旧锁**
        （避免重建大纲意外丢失系列视觉锚点）；
      - ``style_lock={}`` 或 ``{"clear": True}`` → 显式清除；
      - 其他 dict → 归一后落盘；若其 ``theme`` 有值且调用方未显式覆盖 ``theme``
        （仍是缺省 ``"lapis"``），以 ``style_lock["theme"]`` 为准。
    """
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")
    rel = article_rel or art.name

    from ..core.visual import brand_kit as bk_core
    from . import brand_kit_service, style_dna_service

    # 轨道 C1：未显式指定 brand_kit_id 时，优先从文章 frontmatter 的 style_dna_id 解析
    resolved_dna = style_dna_service.resolve_style_dna_for_article(art)
    if not brand_kit_id and resolved_dna:
        dna_bk = str(resolved_dna.get("brand_kit_id") or "").strip()
        if dna_bk and brand_kit_service.get_brand_kit(dna_bk) is not None:
            brand_kit_id = dna_bk

    if brand_kit_id:
        kit = brand_kit_service.get_brand_kit(brand_kit_id)
        if kit is None:
            raise ValueError(f"Brand Kit 不存在: {brand_kit_id}")
        if brand is None:
            brand = bk_core.brand_kit_to_deck_brand(kit)
        if style_lock is None:
            style_lock = bk_core.brand_kit_to_style_lock(kit)
    elif brand is None and brand_kit_service.brand_kits_path().is_file():
        # Wave 1B 联动：调用方未显式指定品牌包/自定义 brand 时，自动套用当前默认 Brand Kit
        # （仅在用户已持久化 brand_kits.json 时生效——零文件保持历史默认观感不变）。
        default_kit = brand_kit_service.get_brand_kit()
        if default_kit is not None:
            brand = bk_core.brand_kit_to_deck_brand(default_kit)

    with _article_lock(art):
        effective_theme, lock_norm = _resolve_style_lock(art, theme=theme, style_lock=style_lock)
        try:
            source_sha = article_body_sha256(parse_article(art).raw_body)
        except Exception:
            source_sha = ""
        if slides is not None:
            deck_data = deck_core.validate_and_normalize_deck({
                "schema_version": deck_core.SCHEMA_VERSION,
                "article": rel,
                "ratio": ratio,
                "theme": effective_theme,
                "brand": brand or {},
                "style_lock": lock_norm,
                "source_sha256": source_sha,
                "slides": slides,
            })
            _write_json_atomic(deck_json_path(art), deck_data)
            return {"ok": True, "mode": "custom", "deck": deck_data, "deck_path": str(deck_json_path(art))}

        used_mode = "deterministic"
        fallback_reason = ""
        deck_data: dict[str, Any] | None = None

        if mode == "ai":
            if chat_fn is not None or ai_configured("xhs_deck_outline"):
                parsed_art = parse_article(art)
                art_title = str(parsed_art.metadata.get("title") or art.stem)
                raw_body = art.read_text(encoding="utf-8")[:12000]
                prompt = OUTLINE_PROMPT_TEMPLATE.format(title=art_title, body=raw_body)
                try:
                    res = chat_policed(
                        [{"role": "user", "content": prompt}],
                        task="xhs_deck_outline",
                        cache=False,
                        template=OUTLINE_PROMPT_TEMPLATE,
                        chat_fn=chat_fn,
                    )
                    ai_slides = _parse_ai_slides(str(res.get("text") or ""))
                    if ai_slides:
                        deck_data = deck_core.merge_ai_outline(
                            ai_slides,
                            article_rel=rel,
                            theme=effective_theme,
                            ratio=ratio,
                            brand=brand,
                            style_lock=lock_norm,
                        )
                        used_mode = "ai"
                    else:
                        fallback_reason = "AI 返回格式不可解析，已自动降级为确定性切卡"
                except AIError as exc:
                    fallback_reason = f"AI 不可用，已自动降级为确定性切卡: {exc}"
            else:
                fallback_reason = "AI 未配置，已自动降级为确定性切卡"

        if deck_data is None:
            deck_data = deck_core.build_deck_outline(
                art,
                article_rel=rel,
                theme=effective_theme,
                ratio=ratio,
                brand=brand,
                style_lock=lock_norm,
            )

        if source_sha:
            deck_data["source_sha256"] = source_sha
        _write_json_atomic(deck_json_path(art), deck_data)
        out: dict[str, Any] = {
            "ok": True,
            "mode": used_mode,
            "deck": deck_data,
            "deck_path": str(deck_json_path(art)),
        }
        if fallback_reason:
            out["fallback_reason"] = fallback_reason
        return out


# ── 光栅渲染（Playwright 优先 + 溢出检测缩字 + Pillow 自动降级）────────


def _render_slide_with_playwright_page(
    page: Any,
    slide: dict[str, Any],
    deck_data: dict[str, Any],
    *,
    total_slides: int,
    tmp_dir: Path,
) -> tuple[bytes, bool]:
    """在已开启的 Playwright page 上渲染单卡，含 scrollHeight 溢出检测与 1 档缩字重试。"""
    overflow = False
    png_bytes = b""
    html_file = tmp_dir / f"{slide['slide_id']}.html"
    for fs in deck_core.BODY_FONT_STEPS:
        section_html = deck_core.render_slide_html(
            slide, deck_data, font_size=fs, total_slides=total_slides
        )
        doc_html = card_templates.document([section_html], title=str(slide.get("title") or ""))
        html_file.write_text(doc_html, encoding="utf-8")
        page.goto(f"file://{html_file.resolve()}")
        card_loc = page.locator(".musespiral-card").first
        overflow = bool(
            page.evaluate(
                """() => {
                    const el = document.querySelector('.ms-card-body') || document.querySelector('.musespiral-card');
                    return el ? (el.scrollHeight > el.clientHeight + 2) : false;
                }"""
            )
        )
        png_bytes = card_loc.screenshot(type="png")
        if not overflow:
            break
    return png_bytes, overflow


def _try_render_slides_playwright(
    slides_to_render: list[dict[str, Any]],
    deck_data: dict[str, Any],
    *,
    cancel_event: threading.Event | None = None,
    progress_cb: ProgressCb | None = None,
) -> dict[str, tuple[bytes, bool]] | None:
    """尝试用 Playwright 批量渲染指定卡；缺浏览器或启动失败返回 None 触发 Pillow 降级。"""
    try:
        sync_playwright = _sync_playwright()
    except BrowserNotInstalled:
        return None

    w, h = card_templates.card_size(str(deck_data.get("ratio") or deck_core.DEFAULT_RATIO))
    total_deck = len(deck_data.get("slides") or [])
    results: dict[str, tuple[bytes, bool]] = {}

    try:
        pw = sync_playwright().start()
    except Exception:
        return None
    try:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context(viewport={"width": w, "height": h})
            page = context.new_page()
            page.route("**/*", _offline_route)
            with tempfile.TemporaryDirectory(prefix="ms_xhs_deck_") as td:
                tmp_dir = Path(td)
                for idx, slide in enumerate(slides_to_render, start=1):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    png_bytes, overflow = _render_slide_with_playwright_page(
                        page, slide, deck_data, total_slides=total_deck, tmp_dir=tmp_dir
                    )
                    results[slide["slide_id"]] = (png_bytes, overflow)
                    if progress_cb is not None:
                        progress_cb(idx, len(slides_to_render), slide["slide_id"])
        finally:
            browser.close()
    except Exception:
        return None
    finally:
        pw.stop()
    return results


def render_deck(
    article_path: str | Path,
    *,
    cancel_event: threading.Event | None = None,
    prefer_playwright: bool = True,
    progress_cb: ProgressCb | None = None,
) -> dict[str, Any]:
    """批量渲染全套 3:4 PNG，落盘至 `<stem>.xhs_deck/slides/<slide_id>.png`。"""
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")

    key = _lock_key(art)
    with _LOCKS_GUARD:
        if key in _ACTIVE_RENDERS:
            raise DeckBusyError("该文章正在渲染小红书图卡，请稍候")
        _ACTIVE_RENDERS.add(key)

    try:
        with _article_lock(art):
            deck_data = load_deck(art)
            if deck_data is None:
                deck_data = deck_core.build_deck_outline(art, article_rel=art.name)
                _write_json_atomic(deck_json_path(art), deck_data)

            slides = deck_data["slides"]
            total = len(slides)
            renderer = "playwright"
            rendered_map: dict[str, tuple[bytes, bool]] | None = None

            if prefer_playwright:
                rendered_map = _try_render_slides_playwright(
                    slides, deck_data, cancel_event=cancel_event, progress_cb=progress_cb
                )

            if rendered_map is None:
                renderer = "pillow_fallback"
                rendered_map = {}
                for idx, slide in enumerate(slides, start=1):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    png_bytes, overflow = deck_core.render_slide_pillow(
                        slide, deck_data, total_slides=total
                    )
                    rendered_map[slide["slide_id"]] = (png_bytes, overflow)
                    if progress_cb is not None:
                        progress_cb(idx, total, slide["slide_id"])

            out_dir = slides_dir(art)
            out_dir.mkdir(parents=True, exist_ok=True)
            rendered_ids: list[str] = []
            overflow_ids: list[str] = []

            for slide in slides:
                sid = slide["slide_id"]
                if sid not in rendered_map:
                    continue
                png_bytes, overflow = rendered_map[sid]
                _write_png_atomic(slide_png_path(art, sid), png_bytes)
                slide["version"] = int(slide.get("version") or 0) + 1
                slide["overflow_warn"] = bool(overflow)
                rendered_ids.append(sid)
                if overflow:
                    overflow_ids.append(sid)

            _write_json_atomic(deck_json_path(art), deck_data)
            cancelled = bool(cancel_event is not None and cancel_event.is_set())
            return {
                "ok": not cancelled,
                "cancelled": cancelled,
                "renderer": renderer,
                "slides_total": total,
                "rendered_n": len(rendered_ids),
                "overflow_warnings": overflow_ids,
                "deck_path": str(deck_json_path(art)),
                "slides_dir": str(out_dir),
            }
    finally:
        with _LOCKS_GUARD:
            _ACTIVE_RENDERS.discard(key)


def render_single_slide(
    article_path: str | Path,
    slide_id: str,
    *,
    updates: dict[str, Any] | None = None,
    prefer_playwright: bool = True,
) -> dict[str, Any]:
    """单卡重绘：仅重渲染指定 slide_id，原子替换 PNG 并递增 slide.version。"""
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")

    with _article_lock(art):
        deck_data = load_deck(art)
        if deck_data is None:
            raise FileNotFoundError(f"Deck 尚未构建: {deck_json_path(art)}")

        target: dict[str, Any] | None = None
        for slide in deck_data["slides"]:
            if slide["slide_id"] == slide_id:
                target = slide
                break
        if target is None:
            raise ValueError(f"未找到指定卡片 slide_id: {slide_id!r}")

        if isinstance(updates, dict):
            for field in ("title", "subtitle", "code", "image_ref"):
                if field in updates:
                    target[field] = updates[field] if updates[field] is not None else ("" if field != "image_ref" else None)
            if "bullets" in updates and isinstance(updates["bullets"], list):
                target["bullets"] = [str(b) for b in updates["bullets"] if str(b).strip()]
            if "body" in updates and isinstance(updates["body"], list):
                target["body"] = [str(p) for p in updates["body"] if str(p).strip()]
            if "style_override" in updates and isinstance(updates["style_override"], dict):
                target["style_override"] = dict(updates["style_override"])

        renderer = "playwright"
        rendered_map: dict[str, tuple[bytes, bool]] | None = None
        if prefer_playwright:
            rendered_map = _try_render_slides_playwright([target], deck_data)

        if rendered_map is None or slide_id not in rendered_map:
            renderer = "pillow_fallback"
            png_bytes, overflow = deck_core.render_slide_pillow(
                target, deck_data, total_slides=len(deck_data["slides"])
            )
        else:
            png_bytes, overflow = rendered_map[slide_id]

        out_png = slide_png_path(art, slide_id)
        _write_png_atomic(out_png, png_bytes)
        target["version"] = int(target.get("version") or 1) + 1
        target["overflow_warn"] = bool(overflow)
        _write_json_atomic(deck_json_path(art), deck_data)

        return {
            "ok": True,
            "slide_id": slide_id,
            "version": target["version"],
            "overflow_warn": target["overflow_warn"],
            "renderer": renderer,
            "png_path": str(out_png),
        }


__all__ = [
    "DECK_DIR_SUFFIX",
    "DECK_JSON_NAME",
    "DeckBusyError",
    "OUTLINE_PROMPT_TEMPLATE",
    "SLIDES_SUBDIR",
    "build_deck",
    "deck_dir",
    "deck_json_path",
    "is_rendering",
    "load_deck",
    "render_deck",
    "render_single_slide",
    "slide_png_path",
    "slides_dir",
]
