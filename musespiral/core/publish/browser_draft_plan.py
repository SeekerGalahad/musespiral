"""浏览器半自动填表草稿箱计划（Phase 5B · Slice B4 / HR-01，L1 Domain 纯计算零 I/O）。

安全边界红线（永不可违背）：
  1. 严禁存储任何平台账号密码——仅通过本地持久化 Playwright Profile 复用用户扫码登录态；
  2. 严禁自动点击「发布 / 提交 / 发表」按钮——所有平台均停在「草稿箱已填好」并截图留证，
     终审与最终发布动作永远由用户本人点击完成。
"""
from __future__ import annotations

from typing import Any

SUPPORTED_DRAFT_PLATFORMS: tuple[str, ...] = ("zhihu", "xiaohongshu", "juejin")

_PLATFORM_ALIASES: dict[str, str] = {
    "zhihu": "zhihu",
    "xhs": "xiaohongshu",
    "xiaohongshu": "xiaohongshu",
    "juejin": "juejin",
}

# 映射到既有 browser/selectors/<key>.yaml 的平台码（单一事实源）
SELECTOR_KEY_MAP: dict[str, str] = {
    "zhihu": "zhihu",
    "xiaohongshu": "xhs",
    "juejin": "juejin",
}

_PLATFORM_SPECS: dict[str, dict[str, Any]] = {
    "zhihu": {
        "label": "知乎专栏",
        "title_selectors": [
            'textarea[placeholder*="标题"]',
            'input[placeholder*="标题"]',
            ".WriteIndex-titleInput textarea",
        ],
        "body_selectors": [
            '.public-DraftEditor-content[contenteditable="true"]',
            '[contenteditable="true"]',
        ],
        "image_input_selectors": ['input[type="file"][accept*="image"]'],
        "login_url_hints": ("signin", "login", "passport"),
    },
    "xiaohongshu": {
        "label": "小红书创作服务平台",
        "title_selectors": [
            'input[placeholder*="标题"]',
            "input.d-text",
        ],
        "body_selectors": [
            '.ql-editor[contenteditable="true"]',
            "#post-textarea",
            '[contenteditable="true"]',
        ],
        "image_input_selectors": ['input[type="file"][accept*="image"]', 'input[type="file"]'],
        "login_url_hints": ("login", "signin"),
    },
    "juejin": {
        "label": "掘金",
        "title_selectors": [
            "input.title-input",
            'input[placeholder*="标题"]',
        ],
        "body_selectors": [
            ".CodeMirror textarea",
            'textarea[placeholder*="正文"]',
            '[contenteditable="true"]',
        ],
        "image_input_selectors": ['input[type="file"][accept*="image"]'],
        "login_url_hints": ("login", "passport"),
    },
}


def normalize_draft_platform(raw: str) -> str:
    """将平台名归一化为受支持的浏览器草稿平台码（xhs → xiaohongshu）。"""
    key = str(raw or "").strip().lower()
    if key not in _PLATFORM_ALIASES:
        raise ValueError(
            f"浏览器草稿填表不支持该平台: {raw!r}（支持: zhihu / xiaohongshu / xhs / juejin）"
        )
    return _PLATFORM_ALIASES[key]


def build_draft_plan(
    platform: str,
    *,
    entry_url: str,
    title: str,
    body_text: str,
    cover_path: str | None = None,
    images: list[str] | None = None,
) -> dict[str, Any]:
    """构造不可变安全边界的浏览器草稿填表计划（绝不自动发布）。"""
    norm = normalize_draft_platform(platform)
    spec = _PLATFORM_SPECS[norm]
    url = str(entry_url or "").strip()
    if not url:
        raise ValueError(f"平台 {norm} 缺少 entry_url")
    upload_files: list[str] = []
    if cover_path:
        upload_files.append(str(cover_path))
    if images:
        for img in images:
            s = str(img)
            if s and s not in upload_files:
                upload_files.append(s)
    return {
        "platform": norm,
        "label": spec["label"],
        "entry_url": url,
        "title": str(title or "").strip(),
        "body_text": str(body_text or ""),
        "upload_files": upload_files,
        "title_selectors": list(spec["title_selectors"]),
        "body_selectors": list(spec["body_selectors"]),
        "image_input_selectors": list(spec["image_input_selectors"]),
        "login_url_hints": list(spec["login_url_hints"]),
        # 不可覆盖的安全契约
        "auto_publish": False,
        "never_store_passwords": True,
        "stop_at": "draft_box",
    }


__all__ = [
    "SELECTOR_KEY_MAP",
    "SUPPORTED_DRAFT_PLATFORMS",
    "build_draft_plan",
    "normalize_draft_platform",
]
