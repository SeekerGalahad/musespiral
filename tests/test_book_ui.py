"""Tier C F0/F2 + ENG-03 Slice 4：#book 书稿视图（现代 TS 块 book-* / book_desk-* / book_panels-*）的字节档与退役门。

ENG-03 Slice 4 已将旧壳 assets/views/book.{js,html.js,css} 物理退役并迁至
frontend/src/views/book/（纯函数与模板行为由 frontend/src/views/__tests__/book_view_v2.test.ts 覆盖）；
本文件锁定：
  - build_ui.EXPECTED_VIEWS 含 book 且总数 14；
  - 旧壳 assets/views/book.{js,html.js,css} 不再存在；
  - dist/chunks/book_*.js/.css 与 dist/chunks/book-*.js/.css gzip 在档；
  - dist/app.js 与 assets/core.js 在字节门内；
  - compose.js 已物理退役。
"""
from __future__ import annotations

import gzip
import importlib.util
from pathlib import Path

MS = Path(__file__).resolve().parent.parent
STUDIO = MS / "musespiral" / "studio"
VIEW_JS = STUDIO / "assets" / "views" / "book.js"
VIEW_HTML_JS = STUDIO / "assets" / "views" / "book.html.js"
VIEW_CSS = STUDIO / "assets" / "views" / "book.css"
CORE_JS = STUDIO / "assets" / "core.js"
COMPOSE_JS = STUDIO / "assets" / "views" / "compose.js"
DIST_DIR = STUDIO / "assets" / "dist"
BUILD_UI = MS / "scripts" / "build_ui.py"

BUDGET_CHUNK_JS_GZIP = 24_576
BUDGET_CHUNK_CSS_GZIP = 6_144
BASE_APP_JS_GZIP = 11_478
APP_JS_INCREMENT = 400
BASE_CORE_JS_RAW = 90_663
CORE_JS_INCREMENT = 400


def _gz(path: Path) -> int:
    return len(gzip.compress(path.read_bytes()))


def _expected_views() -> tuple[str, ...]:
    spec = importlib.util.spec_from_file_location("_build_ui_f0", BUILD_UI)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return tuple(mod.EXPECTED_VIEWS)


def test_f0_view_registry_counts_fourteen() -> None:
    """视图锁 14 → 15：build_ui.EXPECTED_VIEWS 含 home + book，总数 15（v1.1 轨道 A1）。"""
    views = _expected_views()
    assert len(views) == 15, views
    assert views.count("book") == 1
    assert views.count("home") == 1


def test_f0_byte_profiles() -> None:
    """04 §6.1 + ENG-03 Slice 4：旧壳退役，验证 dist/chunks/book* 与首屏字节档。"""
    assert not VIEW_JS.exists(), f"旧壳 book.js 应已退役: {VIEW_JS}"
    assert not VIEW_HTML_JS.exists(), f"旧壳 book.html.js 应已退役: {VIEW_HTML_JS}"
    assert not VIEW_CSS.exists(), f"旧壳 book.css 应已退役: {VIEW_CSS}"
    chunk_js = sorted(DIST_DIR.glob("chunks/book_*.js")) + sorted(DIST_DIR.glob("chunks/book-*.js"))
    chunk_css = sorted(DIST_DIR.glob("chunks/book_*.css")) + sorted(DIST_DIR.glob("chunks/book-*.css"))
    assert chunk_js and chunk_css, "写作台/书稿块产物缺失（npm run build 未跑？）"
    for p in chunk_js:
        assert _gz(p) <= BUDGET_CHUNK_JS_GZIP, f"{p.name} gzip 超块档"
    for p in chunk_css:
        assert _gz(p) <= BUDGET_CHUNK_CSS_GZIP, f"{p.name} gzip 超块 css 档"
    app_js = DIST_DIR / "app.js"
    assert app_js.is_file()
    assert _gz(app_js) <= BASE_APP_JS_GZIP + APP_JS_INCREMENT, (
        f"app.js gzip {_gz(app_js)}B > {BASE_APP_JS_GZIP + APP_JS_INCREMENT}B"
        "（首屏增量门 400B）"
    )
    assert CORE_JS.stat().st_size <= BASE_CORE_JS_RAW + CORE_JS_INCREMENT, (
        f"core.js {CORE_JS.stat().st_size}B > {BASE_CORE_JS_RAW + CORE_JS_INCREMENT}B"
        "（注册四处增量门 400B）"
    )
    assert not COMPOSE_JS.exists(), (
        f"compose.js 应已在 Phase 4 物理退役，却仍存在: {COMPOSE_JS}"
    )
