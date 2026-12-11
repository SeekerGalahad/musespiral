"""Wave B 缺口修复的真浏览器走查（方案 A 第三步，2026-12-08）。

为什么必须真浏览器：Wave B 三线的全部新 UI **零 DOM 自动化覆盖**——vitest 跑在 node
环境、无 jsdom（design/column 三个新测试文件头均自述），本轮此前也无任何 e2e 补充。
本轮选定修复的六项里，B2-S3 的 `#publish` 专栏就绪徽标（缺口 #12/#15）**只在
「先进 `#compose`、再同页切 `#publish`」这条路径暴露**：跨页刷新会重置模块缓存，
缺陷复现不出来。这条路径正是设计 §四 B2-S3 冒烟第 1 步 → 第 5 步。

隔离：工作区 = tmp_path 副本（tests/fixtures/studio_demo），MUSESPIRAL_HOME = tmp_path，
零真实出网、零付费调用（只走 `GET /api/articles` 与视图挂载）。

运行：`pytest tests/e2e/test_wave_b_fix_walkthrough_e2e.py -m e2e`
（需 `uv sync --extra browser` + `playwright install chromium`）
"""
from __future__ import annotations

import http.client
import json
from pathlib import Path

import pytest

pytest.importorskip("playwright")  # 无 playwright 时 skip 而非 error（与既有 e2e 同规约）

from playwright.sync_api import sync_playwright  # noqa: E402

from test_studio_imagegen_e2e import demo_root, e2e_server  # noqa: E402,F401

pytestmark = pytest.mark.e2e

SHOTS = Path("/tmp/waveb-walkthrough")

# Wave B 三线主载体视图（STUDIO_VIEWS 的 sectionId = `view-<id>`）
WAVE_B_VIEWS = ("book", "compose", "publish", "design", "insight")


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> None:
    """状态目录指向 tmp_path，绝不读写 ~/.musespiral（与既有 e2e 同规约）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


@pytest.fixture
def walk(e2e_server):
    """真浏览器页面，**首帧停在 `#compose`**——顺序是复现/验证 #12 的关键。"""
    base = f"http://127.0.0.1:{e2e_server.server_address[1]}"
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        pg = context.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{base}/#compose")
        pg.wait_for_selector("#view-compose", timeout=15_000)
        yield pg, errors
        context.close()
        browser.close()


def _api(server, method: str, path: str, body: dict | None = None):
    """回环真端点调用（建书/建章/存卡用；不经浏览器）。"""
    _host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(raw)
    except json.JSONDecodeError:
        return resp.status, raw


def test_publish_readiness_badge_mounts_after_compose_first(walk) -> None:
    """#12/#15：`#compose` 先挂载之后，同页切 `#publish` 仍必须注入就绪徽标。

    缺陷版（mount 被塞进被记忆化的 promise 内）下第二次调用被缓存 promise 短路，
    `mountColumnFocus('publish')` 永不执行 → `[data-cf-ready]` 恒为 0。
    """
    pg, errors = walk
    assert pg.eval_on_selector_all("#view-compose", "els => els.length") == 1
    pg.screenshot(path=str(SHOTS / "1-view-compose.png"))

    # 同页切换（不刷新）——模拟设计冒烟第 5 步「返回 #publish 确认卡片显示就绪状态」
    pg.evaluate("location.hash = '#publish'")
    pg.wait_for_selector("#view-publish", timeout=15_000)

    pg.wait_for_selector("[data-cf-ready]", timeout=15_000)  # 缺陷复发则此处超时
    badges = pg.eval_on_selector_all(
        "[data-cf-ready]", "els => els.map(e => e.getAttribute('data-cf-ready'))"
    )
    assert len(badges) > 0, "就绪徽标未注入——#12 记忆化缺陷复发"
    assert all(b for b in badges), f"徽标路径为空: {badges}"

    # 「同屏审改 →」深链必须同批挂上（editorialHref 形状）
    links = pg.eval_on_selector_all(
        "[data-cf-goto]", "els => els.map(e => e.getAttribute('data-cf-goto'))"
    )
    assert links and all(
        str(h).startswith("#article?path=") for h in links
    ), f"深链形状不符: {links}"
    pg.screenshot(path=str(SHOTS / "2-view-publish-badges.png"))
    assert not errors, f"页面 JS 异常: {errors}"


def test_wave_b_views_activate_without_js_error(walk) -> None:
    """B1/B2/B3 主载体视图逐个真装载：不得有页面级 JS 异常（DOM 零覆盖的兜底网）。"""
    pg, errors = walk
    for view in WAVE_B_VIEWS:
        pg.evaluate(f"location.hash = '#{view}'")
        pg.wait_for_selector(f"#view-{view}", timeout=15_000)
        pg.wait_for_timeout(250)
        pg.screenshot(path=str(SHOTS / f"3-view-{view}.png"))
    assert not errors, f"页面 JS 异常: {errors}"


# ── #7 B1 关键交互：真书稿上的本场焦点 / 双出口 / 一键设防 ──────────────────


def _make_book(server, slug: str = "wbwalk") -> str:
    """建一本含单场围栏的书 + 一张角色卡，返回首章 node_id（走真实端点）。"""
    assert _api(server, "POST", "/api/book/create", {"confirm": True, "slug": slug, "title": "走查书"})[1]["ok"]
    code, made = _api(server, "POST", "/api/book/node/create",
                      {"confirm": True, "slug": slug, "title": "第一章", "kind": "chapter"})
    assert code == 200 and made["ok"], made
    node_id = made["node_id"]
    _code, nv = _api(server, "GET", f"/api/book/node?slug={slug}&node={node_id}")
    fence = "<!-- ms:scene s01 -->\n<!-- /ms:scene -->\n\n林晚掩口咳了半天。\n"
    code, saved = _api(server, "POST", "/api/book/node/save",
                       {"confirm": True, "slug": slug, "node_id": node_id,
                        "text": fence, "base_sha256": nv["sha256"]})
    assert code == 200 and saved["ok"], saved
    assert _api(server, "POST", "/api/book/codex/save",
                {"confirm": True, "slug": slug, "card": {
                    "id": "lin_wan", "type": "character", "name": "林晚",
                    "fields": {"identity": {"type": "line", "value": "情报商"}}}})[1]["ok"]
    return node_id


def test_book_surfacing_panel_and_tree_exits_render(e2e_server) -> None:
    """#7-②/#7-④：真书稿上 `renderSurfacingPanel` 的 DOM 渲染 + 左树双出口。

    这是 Wave B-1 右栏「🎯 本场焦点」的 **DOM 层**断言（纯模型函数已在 vitest 锁，
    DOM 渲染此前零自动化）——真挂载 `#book`，断言框架节点、POV 状态条文案、
    出场实体区，以及树脚两枚出口按钮（点击副本 → 路由切 tab=derive）。
    """
    base = f"http://127.0.0.1:{e2e_server.server_address[1]}"
    node_id = _make_book(e2e_server)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 960})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{base}/#book?slug=wbwalk&node={node_id}")
        pg.wait_for_selector("#view-book", timeout=15_000)
        pg.wait_for_selector('[aria-label="本场焦点"]', timeout=15_000)  # ② 面板渲染
        pg.wait_for_timeout(1_500)

        assert pg.eval_on_selector_all('[aria-label="本场焦点"]', "els => els.length") == 1
        assert pg.eval_on_selector_all(".bk-pov-bar", "els => els.length") == 1, "POV 状态条未渲染"
        assert pg.eval_on_selector_all(".bk-surf-entities", "els => els.length") >= 1, "出场实体区未渲染"
        pov_text = pg.eval_on_selector_all(".bk-pov-text", "els => els.map(e => e.textContent)")
        assert pov_text == ["本场未设防"], pov_text  # 无 POV → 三态之「未设防」

        # ④ 左树双出口：两枚按钮，文案与源一致
        exits = pg.eval_on_selector_all(".bk-tree-exits .bk-exit", "els => els.map(e => e.textContent)")
        assert len(exits) == 2, exits
        assert "编译成书" in exits[0] and "IP 衍生台" in exits[1], exits
        # 点击「IP 衍生台」→ 右侧切到 derive 页签（回调真接线）
        pg.click(".bk-tree-exits .bk-exit >> nth=1")
        pg.wait_for_timeout(500)
        assert "tab=derive" in pg.evaluate("location.hash"), pg.evaluate("location.hash")
        pg.screenshot(path=str(SHOTS / "4-book-surfacing.png"))
        assert not errors, f"页面 JS 异常: {errors}"


def test_book_quick_set_pov_writes_fence_and_saves(e2e_server) -> None:
    """#7-①：一键设防真回写围栏 `pov=<charId>` 并触发自动保存（真 POST）。

    `quickSetPov` 的纯变换（围栏属性保留 + 置 pov）已由 vitest 锁
    （`book_desk.test.ts::fenceLineWithPov`）；本用例锁**DOM 交互 → 真 POST** 的接线：
    载入 codex 角色 → 右侧「本场焦点」下拉选林晚 → 点「一键设防」→ 断言
    `POST /api/book/node/save` 的正文含 `pov=lin_wan`。
    """
    base = f"http://127.0.0.1:{e2e_server.server_address[1]}"
    node_id = _make_book(e2e_server)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 960})
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        save_bodies: list[str] = []

        def _on_request(req) -> None:
            if "/api/book/node/save" in req.url and req.post_data:
                save_bodies.append(str(req.post_data))

        pg.on("request", _on_request)
        pg.goto(f"{base}/#book?slug=wbwalk&node={node_id}")
        pg.wait_for_selector("#view-book", timeout=15_000)
        pg.wait_for_timeout(1_500)
        # 进 codex 页签装载角色卡，再回 scene（下拉候选才非空）
        pg.click("[data-tab=codex]")
        pg.wait_for_timeout(800)
        pg.click("[data-tab=scene]")
        pg.wait_for_timeout(800)
        opts = pg.eval_on_selector_all(".bk-pov-pick option", "els => els.map(e => e.value)")
        assert "lin_wan" in opts, f"角色候选未进入下拉: {opts}"
        pg.select_option(".bk-pov-pick", "lin_wan")
        pg.click(".bk-pov-bar .btn")  # 「一键设防」
        pg.wait_for_timeout(2_500)  # 等 scheduleSave 防抖落盘
        assert save_bodies, "一键设防未触发自动保存 POST（#7-①）"
        sent = json.loads(save_bodies[-1])["text"]
        assert "pov=lin_wan" in sent, sent
        pg.screenshot(path=str(SHOTS / "5-book-quick-set-pov.png"))
        assert not errors, f"页面 JS 异常: {errors}"


# ── #26 #design 五模式壳：模式条 layout.hidden 切换 + 面板宿主 ──────────────


def test_design_mode_shell_toggles_layout_and_panel_host(walk) -> None:
    """#26：`#design` 多模壳的 DOM 行为——模式条渲染、`layout.hidden` 切换、面板宿主显隐。

    此前 `design_workbench.test.ts` 自述 node 环境无 jsdom，只测纯函数；本用例锁真 DOM：
    五模式按钮齐备且 `single` 默认选中 → 切 `crop` 时既有 `.dv-layout` 隐藏、`#dv-wb-host`
    显形并挂 crop 面板 → 切回 `single` 复原。**只读既有图生抽屉、不发出图请求。**
    """
    pg, errors = walk
    pg.evaluate("location.hash = '#design'")
    pg.wait_for_selector("#view-design", timeout=15_000)
    pg.wait_for_selector("#dv-mode-tabs", timeout=15_000)
    pg.wait_for_timeout(500)

    modes = pg.eval_on_selector_all(
        "#dv-mode-tabs [data-dv-mode]", "els => els.map(e => e.getAttribute('data-dv-mode'))"
    )
    assert modes == ["single", "crop", "deck", "video", "compare"], modes
    # single：原编辑器可见、多模宿主隐藏、single 选中
    assert pg.eval_on_selector("#view-design .dv-layout", "el => el.hidden") is False
    assert pg.eval_on_selector("#dv-wb-host", "el => el.hidden") is True
    assert pg.eval_on_selector("[data-dv-mode=single]", "el => el.getAttribute('aria-selected')") == "true"

    # 切 crop：layout 隐藏、宿主显形、crop 面板段被创建、选中态随切
    pg.click("[data-dv-mode=crop]")
    pg.wait_for_selector("#dv-wb-host [data-dv-panel=crop]", timeout=15_000)
    assert pg.eval_on_selector("#view-design .dv-layout", "el => el.hidden") is True
    assert pg.eval_on_selector("#dv-wb-host", "el => el.hidden") is False
    assert pg.eval_on_selector("[data-dv-mode=crop]", "el => el.getAttribute('aria-selected')") == "true"
    assert pg.eval_on_selector("[data-dv-mode=single]", "el => el.getAttribute('aria-selected')") == "false"

    # 切回 single：既有编辑器复原、宿主回收隐藏
    pg.click("[data-dv-mode=single]")
    pg.wait_for_timeout(300)
    assert pg.eval_on_selector("#view-design .dv-layout", "el => el.hidden") is False
    assert pg.eval_on_selector("#dv-wb-host", "el => el.hidden") is True
    pg.screenshot(path=str(SHOTS / "6-design-mode-crop.png"))
    assert not errors, f"页面 JS 异常: {errors}"
