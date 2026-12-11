"""后 Wave-D1 四轨收尾走查：T2/T3/T4 新 UI 真浏览器冒烟（2026-12-11）。

为什么必须真浏览器：四轨整链（dwfrun-81fb6f73）的机器门禁只到
pytest/tsc/vitest/build（编排层实跑），三条新轨的 UI 从未在真浏览器点亮过
——Wave B 判例「单测全绿 ≠ 能用」的原样复用点。本文件用隔离 home + 演示工作区
起真 Studio（零出网、零计费），验证三条接线链在浏览器里确实接通：

  A. `/m` 移动端传书页（Wave E / E-S3）：HTTP 200、关键 DOM 就位、零外部 CDN、
     无页面 JS 异常。
  B. `#settings` 设置控制台 2.0（Studio 2.0 Phase 1）六分区渲染，且切到分区 3
     「知识库与外部桥接」时**按需装载** `capture_drawer`（Wave E 桌面配对抽屉
     经 `settings_v2 → d1_panels.loadLanDropDrawer` 的接线证据）。
  C. `#material` 素材视图（P0+P1 / P2 接线）：激活后按需装载
     `material_books_panel → material_enrich_badge`（P1-2 预加工徽层）与
     `material_highlights_shell → material_highlights + evidence_matrix_modal`
     （P2 高亮与证据矩阵全链），并出现「📚 整书」密度 chip 与整书聚合宿主。

运行：`pytest tests/e2e/test_wave_d1_tracks_walkthrough_e2e.py -q -m e2e`
（需临时 `uv pip install playwright==1.65.2`；跑完即卸——判例见 2026-12-11 台账）
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import sync_playwright  # noqa: E402

from test_studio_imagegen_e2e import demo_root, e2e_server  # noqa: E402,F401

pytestmark = pytest.mark.e2e

SHOTS = Path("/tmp/wave-d1-track-shots")
_EXTERNAL = re.compile(r'(?:src|href)="https?://', re.I)


def _wait_for_request(pg, reqs: list[str], needle: str, timeout_s: float = 12.0) -> bool:
    """轮询请求列表。⚠ 必须用 pg.wait_for_timeout 泵事件——判例（2026-12-11 本文件首跑）：
    sync Playwright 下 `time.sleep` 不派发 `pg.on('request')` 回调，会假红。"""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if any(needle in u for u in reqs):
            return True
        pg.wait_for_timeout(200)
    return False


@pytest.fixture
def walk(e2e_server, tmp_path, monkeypatch):
    """真浏览器页面 + 请求/异常录制；home 隔离在 tmp_path（绝不写 ~/.musespiral）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))
    base = f"http://127.0.0.1:{e2e_server.server_address[1]}"
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        pg = context.new_page()
        errors: list[str] = []
        reqs: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("request", lambda r: reqs.append(r.url))
        yield pg, errors, reqs, base
        context.close()
        browser.close()


def test_mobile_pwa_page_loads_without_cdn_or_js_errors(walk) -> None:
    """A. `/m` 移动端传书页（E-S3）：200 + 关键 DOM + 零外部 CDN + 无 JS 异常。"""
    pg, errors, reqs, base = walk
    resp = pg.goto(f"{base}/m")
    assert resp is not None and resp.status == 200, f"/m 状态码={resp and resp.status}"
    pg.wait_for_selector("#m-root", timeout=15_000)
    for sel in ("#m-pair-form", "#m-pair-code", "#m-files", "#m-auto-bundle", "#m-auto-decon"):
        assert pg.locator(sel).count() >= 1, f"缺 DOM：{sel}"
    ext = _EXTERNAL.findall(pg.content())
    assert not ext, f"/m 含外部 CDN 引用 {len(ext)} 处（机器门：零 CDN）"
    pg.screenshot(path=str(SHOTS / "a-mobile.png"), full_page=True)
    assert not errors, f"页面 JS 异常: {errors}"


def test_settings_console_loads_and_lan_drop_lazy_chunk(walk) -> None:
    """B. `#settings` 六分区 + 分区 3 按需拉 capture_drawer 并真查询服务（Wave E 接线证据）。

    判例（2026-12-11 本文件首跑）：点击必须用 DOM 契约选择器
    `[data-ms-set2-nav='knowledge']`——`text=` 定位会命中外层元素致假红。
    """
    pg, errors, reqs, base = walk
    pg.goto(f"{base}/#settings")
    pg.wait_for_selector("#view-settings", timeout=15_000)
    assert _wait_for_request(pg, reqs, "settings_v2"), "settings_v2 懒块未装载"
    pg.wait_for_selector("[data-ms-set2-nav='knowledge']", timeout=15_000)
    navs = pg.eval_on_selector_all(
        "[data-ms-set2-nav]", "els => els.map(e => e.getAttribute('data-ms-set2-nav'))")
    assert navs == ["ai", "style", "knowledge", "publish", "maintain", "appearance"], f"六分区导航异常: {navs}"
    pg.click("[data-ms-set2-nav='knowledge']")
    pg.wait_for_selector("[data-ms-set2-nav='knowledge'][aria-selected='true']", timeout=15_000)
    assert _wait_for_request(pg, reqs, "capture_drawer"), (
        "分区 3 未按需装载 capture_drawer；已见请求尾="
        + str([u.rsplit("/", 1)[-1] for u in reqs][-12:])
    )
    # 抽屉装载后真查询服务（功能级证据：不只是 chunk 被拉，是挂载并打了接口）
    assert _wait_for_request(pg, reqs, "/api/capture/config"), "capture_drawer 未完成挂载（无 /api/capture/config）"
    assert pg.eval_on_selector_all(
        "[data-ms-set2-nav][aria-selected='true']",
        "els => els.map(e => e.getAttribute('data-ms-set2-nav'))") == ["knowledge"], "分区未切到 knowledge"
    pg.screenshot(path=str(SHOTS / "b-settings-knowledge.png"), full_page=True)
    assert not errors, f"页面 JS 异常: {errors}"


def test_material_view_wires_enrich_highlights_and_matrix_chunks(walk) -> None:
    """C. `#material` 激活即按需装载 T2/T3 五块链路 + 整书 chip/宿主就位。"""
    pg, errors, reqs, base = walk
    pg.goto(f"{base}/#material")
    pg.wait_for_selector("#view-material", timeout=15_000)
    need = (
        "material_books_panel",
        "material_enrich_badge",
        "material_highlights_shell",
        "material_highlights",
        "evidence_matrix_modal",
    )
    for name in need:
        assert _wait_for_request(pg, reqs, name, timeout_s=12.0), (
            f"懒块未装载：{name}；已见请求尾="
            + str([u.rsplit("/", 1)[-1] for u in reqs][-14:])
        )
    assert pg.locator("#mat-books-host").count() == 1, "整书聚合宿主 #mat-books-host 未注入"
    assert pg.locator('[data-mdens="books"]').count() == 1, "「📚 整书」密度 chip 未注入"
    pg.screenshot(path=str(SHOTS / "c-material.png"), full_page=True)
    assert not errors, f"页面 JS 异常: {errors}"
