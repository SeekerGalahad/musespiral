"""浏览器草稿箱半自动填表服务（Phase 5B · Slice B4 / HR-01，L2 Service）。

基于本地持久化 Playwright Profile（`~/.musespiral/browser_profiles/<platform>/`）
复用用户自行扫码登录的浏览器会话，自动填入标题、正文与配图，**绝不点击发布按钮**，
停留在草稿编辑页并截取 PNG 回执供用户终审后手动发布。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...browser.flows.base import load_selectors, read_pack
from ...browser.session import BrowserNotInstalled, _sync_playwright
from ...config import home_dir
from ...core.content.parser import parse_article
from ...core.publish.browser_draft_plan import (
    SELECTOR_KEY_MAP,
    SUPPORTED_DRAFT_PLATFORMS,
    build_draft_plan,
    normalize_draft_platform,
)


class BrowserDraftError(RuntimeError):
    """浏览器草稿填表失败或前置缺失（可读中文）。"""


def browser_profile_dir(platform: str) -> Path:
    """持久化浏览器登录态目录（零密码明文，仅复用本地 Chromium Profile）。"""
    norm = normalize_draft_platform(platform)
    return home_dir() / "browser_profiles" / norm


def _collect_pack_media(pack_dir: Path | None, article_file: Path, fm_cover: Any) -> tuple[str | None, list[str]]:
    cover: str | None = None
    images: list[str] = []
    if pack_dir is not None and pack_dir.is_dir():
        cdir = pack_dir / "cover"
        if cdir.is_dir():
            cfiles = sorted(p for p in cdir.iterdir() if p.is_file())
            if cfiles:
                cover = str(cfiles[0].resolve())
        cards_dir = pack_dir / "images-cards"
        if cards_dir.is_dir():
            images.extend(str(p.resolve()) for p in sorted(cards_dir.glob("*.png")))
    if cover is None and fm_cover:
        cand = Path(str(fm_cover))
        if not cand.is_absolute():
            cand = article_file.parent / cand
        if cand.is_file():
            cover = str(cand.resolve())
    return cover, images


def _try_fill_first(page: Any, selectors: list[str], text: str) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() == 0:
                continue
            loc.click(timeout=3000)
            tag = (loc.evaluate("el => el.tagName.toLowerCase()") or "").strip()
            if tag in ("input", "textarea"):
                loc.fill(text)
            else:
                # contenteditable 富文本区使用 keyboard.insert_text 保留换行与中文输入
                page.keyboard.insert_text(text)
            return True
        except Exception:
            continue
    return False


def fill_browser_draft(
    article_path: str | Path,
    platform: str,
    *,
    pack_dir: str | Path | None = None,
    headless: bool = False,
    timeout_ms: int = 45000,
    dry_run: bool = False,
) -> dict[str, Any]:
    """打开持久化浏览器草稿页并填入标题/正文/配图；绝不点击发布，落盘截图回执。"""
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")
    norm = normalize_draft_platform(platform)

    parsed = parse_article(art)
    title = str(parsed.metadata.get("title") or art.stem)
    body_text = parsed.raw_body

    pdir = Path(pack_dir) if pack_dir is not None else None
    if pdir is not None and (pdir / "payload.md").is_file():
        fields = read_pack(pdir)
        title = fields.title or title
        body_text = fields.body or body_text

    cover_path, images = _collect_pack_media(pdir, art, parsed.metadata.get("cover"))
    selectors = load_selectors(SELECTOR_KEY_MAP[norm])
    entry_url = str(selectors.get("entry_url") or "")
    plan = build_draft_plan(
        norm,
        entry_url=entry_url,
        title=title,
        body_text=body_text,
        cover_path=cover_path,
        images=images,
    )
    prof_dir = browser_profile_dir(norm)

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "platform": norm,
            "profile_dir": str(prof_dir),
            "plan": plan,
            "auto_publish": False,
            "status": "plan_ready",
            "receipt_path": "",
        }

    try:
        sync_playwright = _sync_playwright()
    except BrowserNotInstalled as exc:
        raise BrowserDraftError(
            "未安装 Playwright/Chromium，请先执行 playwright install chromium 后再使用浏览器草稿填表"
        ) from exc

    prof_dir.mkdir(parents=True, exist_ok=True)
    receipt = art.parent / f"{art.stem}.{norm}.draft_receipt.png"

    pw = sync_playwright().start()
    try:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(prof_dir),
            headless=headless,
            viewport={"width": 1366, "height": 900},
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(plan["entry_url"], wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(1500)

            current_url = (page.url or "").lower()
            if any(hint in current_url for hint in plan["login_url_hints"]):
                page.screenshot(path=str(receipt), full_page=False)
                return {
                    "ok": False,
                    "needs_login": True,
                    "platform": norm,
                    "profile_dir": str(prof_dir),
                    "receipt_path": str(receipt),
                    "auto_publish": False,
                    "message": (
                        f"{plan['label']} 需要先扫码登录。请在浏览器中完成登录后重试"
                        "（登录态将保存在本地 Profile，不保存任何密码）。"
                    ),
                }

            title_ok = _try_fill_first(page, plan["title_selectors"], plan["title"])
            body_ok = _try_fill_first(page, plan["body_selectors"], plan["body_text"])

            uploaded_n = 0
            if plan["upload_files"]:
                for sel in plan["image_input_selectors"]:
                    try:
                        inp = page.locator(sel).first
                        if inp.count() > 0:
                            inp.set_input_files(plan["upload_files"])
                            uploaded_n = len(plan["upload_files"])
                            break
                    except Exception:
                        continue

            page.wait_for_timeout(800)
            page.screenshot(path=str(receipt), full_page=False)
            return {
                "ok": True,
                "platform": norm,
                "label": plan["label"],
                "status": "draft_filled",
                "title_filled": title_ok,
                "body_filled": body_ok,
                "uploaded_files": uploaded_n,
                "auto_publish": False,
                "profile_dir": str(prof_dir),
                "receipt_path": str(receipt),
                "message": f"已将内容填入 {plan['label']} 草稿编辑页（未点击发布，请人工终审后发布）",
            }
        finally:
            context.close()
    except BrowserDraftError:
        raise
    except Exception as exc:
        raise BrowserDraftError(f"浏览器草稿填表失败: {exc}") from exc
    finally:
        pw.stop()


__all__ = [
    "BrowserDraftError",
    "SUPPORTED_DRAFT_PLATFORMS",
    "browser_profile_dir",
    "fill_browser_draft",
]
