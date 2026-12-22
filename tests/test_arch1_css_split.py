"""ARCH-1 ② CSS 按视图拆分的装载契约与暗色令牌回归锚（2026-11-21；B1-1 平滑升级）。

B1-1 门禁平滑升级（2026-12-03，正典 02 §1.4）：
  - 退役依赖 2026-11-21 基线 SHA 5a5ad5433e 的 `test_css_split_rule_multiset_equivalent_to_head`
    （200+ 行手工 `known_extra` 白名单与 38 个域前缀豁免）；
  - 保留并强化三条核心架构门禁：
    ① 懒视图 CSS 源与产物齐备、publish 首屏样式留在 core.css、单视图 CSS gzip 守门；
    ② 首屏 core.css 的 `:root` token + `html[data-theme="dark"]` + `@media (prefers-color-scheme:dark)`
       暗色双路径完整，且不含视图专属大族规则泄漏；
    ③ `ui_src/core.js`、`ui.js` 源与 `assets/core.js` 产物均保持 `ensureView` 三步装载链
       `css -> html.js -> js`。
"""
from __future__ import annotations

import gzip
import re
from pathlib import Path

STUDIO = Path(__file__).resolve().parent.parent / "musespiral" / "studio"
# Phase 4 + ENG-03 Slice 1-4：14 个纯 TS 视图的旧壳 CSS 产物已全部物理退役
LAZY: list[str] = []
FIRST = "publish"
VIEW_CSS_GZIP_MAX = 8 * 1024  # 8KiB gzip 硬门（远宽于当前单视图 CSS gzip ~1.5-2.5KiB）


def test_view_css_sources_and_products_complete() -> None:
    """全部懒视图 CSS 源+产物齐备；publish 无产物；每视图 CSS gzip ≤ 8KiB。"""
    for name in LAZY:
        src = STUDIO / "ui.views" / f"{name}.css"
        out = STUDIO / "assets" / "views" / f"{name}.css"
        assert src.is_file(), f"缺源: {src}"
        assert out.is_file(), f"缺产物: {out}"
        gz = len(gzip.compress(out.read_bytes(), 6))
        assert gz <= VIEW_CSS_GZIP_MAX, (
            f"assets/views/{name}.css gzip 超 8KiB 硬门: {gz}B"
        )
    assert not (STUDIO / "ui.views" / f"{FIRST}.css").exists()
    assert not (STUDIO / "assets" / "views" / f"{FIRST}.css").exists()


def test_first_screen_css_tokens_intact() -> None:
    """首屏样式齐备：:root token/暗色双路径仍在 core.css（暗色不丢）；
    core.css 不再含视图专属选择器（.pg-/mat-/cm-/qs- 等已外移）。"""
    core = (STUDIO / "assets" / "core.css").read_text(encoding="utf-8")
    assert ":root{color-scheme:light dark;--vermilion:" in core
    assert 'html[data-theme="dark"]{color-scheme:dark;' in core
    assert "@media (prefers-color-scheme:dark)" in core
    # 视图专属 **大族** 不得漏留 core（P1-1 触控热区机制块 .cm-block-ops 按机制
    # 留 core 属已知例外；mat-acts/pg-compat 等通用类被多视图共用，留 core 正确）
    leaks = re.findall(
        r"\.(?:pg-grid|pg-card|pr-flow|mat-layout|mat-list|cm-grid|cm-dual|qs-modal|im-modal|sbs-grid|vgrid|ver-bar|radar-row|lightbox)[a-z0-9-]*",
        core,
    )
    assert not leaks, f"视图专属样式漏留 core.css: {sorted(set(leaks))[:8]}"


def test_ensure_view_loads_css_before_html_and_js() -> None:
    """ui_src/core.js、ui.js 与 core.js 产物：ensureView 三步装载链 css→html.js→js。"""
    targets = [
        ("ui.js", (STUDIO / "ui.js").read_text(encoding="utf-8")),
        ("core.js 产物", (STUDIO / "assets" / "core.js").read_text(encoding="utf-8")),
    ]
    ui_src_core_dir = STUDIO / "ui_src" / "core"
    ui_src_core = STUDIO / "ui_src" / "core.js"
    if ui_src_core_dir.is_dir():
        joined = "".join(p.read_text(encoding="utf-8") for p in sorted(ui_src_core_dir.glob("*.js")))
        targets.insert(0, ("ui_src/core/*.js", joined))
    elif ui_src_core.is_file():
        targets.insert(0, ("ui_src/core.js", ui_src_core.read_text(encoding="utf-8")))
    for label, text in targets:
        assert "function __loadCss(" in text, f"{label} 缺 __loadCss"
        assert 'l.rel="stylesheet"' in text, f"{label} 的 __loadCss 未建 <link rel=stylesheet>"
        chain = text.index("function ensureView(")
        seg = text[chain:chain + 700]
        assert seg.index(".css") < seg.index(".html.js") < seg.index('.js"'), \
            f"{label} 装载顺序错（须 css→html.js→js）"
