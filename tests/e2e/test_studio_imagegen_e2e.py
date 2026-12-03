"""闭环收口 C4 真浏览器用例：共享生成面板（assets/imagegen.js + imagegen.css）。

为什么必须真浏览器（题面硬要求）：单测垫片测不出**跨段引用与层叠**两类问题——
① 共享块在运行时引用 core 的 esc/toast/getJSON/I/state、在视图未装载时不得引用任何
   @view 块函数（抽块要堵的分叉）；② 面板样式与 core.css 的层叠（--crimson/--paper-1 等
   令牌、.drawer 的既有覆盖、.badge/.field/.chips 复用）在真实渲染里才见分晓。

本文件照 tests/e2e/test_studio_e2e.py 的写法：studio.make_server + 隔离 MUSESPIRAL_HOME
（tmp_path）+ **进程内 monkeypatch 传输层**（media_gen_service._generate_image /
_edit_image → 假 PNG）——**零真实出网、零付费调用**（C2 批的事故：临时脚本漏传 opener
真出网被 401 拒；这里在服务层接缝替换，连请求都不发）。

采纳（adopt_generated）是**本地零网络动作**（media_actions.py「同步瞬时本地搬正」），
所以采纳用例**不 mock、走真实服务端**：请求真到服务端、素材真落盘、集合成员真写入，
再从服务端读回取证——请求体字段与返回值处理不再是自我印证的回路（独立评审⑥）。

用例：
  题面五项：① 共享块能被装载（mgLoad → MG.mount）+ 面板渲染；② 点「生成」走两态
  （生成中骨架 → 有结果主图）；③ 版本条出现（生成 + 一次修图 → 两个节点）；④ 采纳条
  提交后**真调用到** adopt_generated 且携带集合/标签/启用；⑤ 成功后面板不关闭不清空。
  独立评审回归（①–⑤ 对应评审单的前五条）：⑥ 设置已预载时的首帧；⑦ 画幅预置与下拉
  同步；⑧ 抽屉收成 72px 竖条；⑨ 同容器重挂载作废旧在途请求；⑩ 手写 {{变量}} 也有填值表单。
  闭环收口 C5 抽屉生命周期（评审交接 a–d，另 6 例）：⑪ 切视图只隐藏——回调 onClose、在途请求不作废、
  切回再开复用同一实例；⑫ 显式关闭后同上下文仍是同一张图、换上下文才是新实例；⑬ result() 对已采纳
  节点回素材地址；⑭ dedup 复用既有素材时面板提示；⑮ onAdopt/onGen 失败单独提示、采纳失败 Toast 带重试。
  五个调用点的真浏览器用例在 test_studio_imagegen_callsites_e2e.py。
"""
from __future__ import annotations

import io
import re
import shutil
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright")  # e2e 前置：无 playwright 时 skip 而非 error

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from musespiral import studio  # noqa: E402
from musespiral.studio import actions as studio_actions  # noqa: E402
from musespiral.services import media_gen_service  # noqa: E402

pytestmark = pytest.mark.e2e

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
_FOCUS_RE = re.compile(r"^#material\?focus=[0-9a-f]+$")   # 采纳成功的「查看」直达素材库定位


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> None:
    """状态目录指向 tmp_path，绝不读写 ~/.musespiral（预览目录/素材仓/jobs 全隔离）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


@pytest.fixture
def demo_root(tmp_path: Path) -> Path:
    """演示工作区（用副本——动作产物可写入，不污染仓库内 fixture）。"""
    root = tmp_path / "studio-demo"
    shutil.copytree(FIXTURES / "studio_demo", root)
    return root


@pytest.fixture
def e2e_server(demo_root: Path):
    """起真实 Studio 服务器（127.0.0.1 + 系统分配端口）；服务线程与测试同进程——
    monkeypatch 对动作依赖即时生效。"""
    studio_actions._reset_runner()
    httpd = studio.make_server(demo_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
        studio_actions._reset_runner()


def _png_bytes(color=(40, 90, 160), size=(768, 1024)) -> bytes:
    """真 PNG（服务层的魔数/尺寸校验要看真图字节）——Pillow 在依赖内，零出网。"""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def media_profile(tmp_path: Path):
    """真写一份 media 域档案到隔离的 MUSESPIRAL_HOME（ai.json 的 media_profiles）。

    为什么必须写真档案而不是只 mock /api/settings：面板的「档案」下拉是**前端读面**，
    但 generate_image 的 profile 校验在**服务端**（media_actions._optional_profile：
    档案不存在/未配齐 → 400）。两份都得有，面板才发得出真请求。
    """
    import json

    from musespiral import config

    home = config.home_dir()
    home.mkdir(parents=True, exist_ok=True)
    (home / "ai.json").write_text(
        json.dumps({
            "media_default": "fake",
            "media_profiles": {"fake": {
                "base_url": "https://api.siliconflow.cn/v1",
                "api_key": "sk-CANARY-local-e2e", "model": "fake/Model-X"}},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    return "fake"


@pytest.fixture
def fake_media(monkeypatch):
    """服务层传输接缝替身：生成/修图都返回假 PNG（**不碰网络**）。

    记下每次调用的入参——断言「面板确实发了什么」用（禁真实调用：本替身拦在
    media_gen_service._generate_image / _edit_image，HTTP 出网一层都不经过）。

    **闸门（gate）**：替身返回前等 gate 放行——用例据此确定性地观察中间态
    （生成中骨架 / 修图中右上角转圈）。不加闸门时中间态只存在数毫秒，断言会随机
    失败（假绿与假红都来自时序，不可接受）。闸门在服务线程上等（与浏览器同一进程，
    threading.Event 跨线程安全）。
    """
    seen: dict[str, list[dict]] = {"gen": [], "edit": []}
    gates = {"gen": threading.Event(), "edit": threading.Event()}

    def _fake_generate(**kwargs):
        seen["gen"].append(kwargs)
        gates["gen"].wait(timeout=15)
        return {"data": _png_bytes(), "format": "png", "provider": "siliconflow",
                "model": "fake/Model-X", "size": kwargs.get("size", "1024x1024")}

    def _fake_edit(**kwargs):
        seen["edit"].append(kwargs)
        gates["edit"].wait(timeout=15)
        return {"data": _png_bytes(color=(160, 90, 40)), "format": "png",
                "provider": "siliconflow", "model": "fake/Model-X",
                "aspect_ratio": kwargs.get("aspect_ratio")}

    monkeypatch.setattr(media_gen_service, "_generate_image", _fake_generate)
    monkeypatch.setattr(media_gen_service, "_edit_image", _fake_edit)
    return {"seen": seen, "gates": gates}


@pytest.fixture
def page(e2e_server):
    """chromium 页面（停在发布中心）；页面 JS 异常即用例失败。"""
    base = f"http://127.0.0.1:{e2e_server.server_address[1]}"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context()
        pg = context.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{base}/#publish")
        yield pg
        assert not errors, f"页面 JS 异常: {errors}"
        context.close()
        browser.close()


def _base(e2e_server) -> str:
    return f"http://127.0.0.1:{e2e_server.server_address[1]}"


# 钩子标记 → 真函数（C5 生命周期用例要让调用点钩子同步抛错 / 异步失败 / 计数）
_HOOKS = """((opts) => {
  if (!opts) return opts;
  if (opts.onAdopt === 'throw') opts.onAdopt = function () { throw new Error('boom'); };
  if (opts.onAdopt === 'reject') opts.onAdopt = function () { return Promise.reject(new Error('插入失败')); };
  if (opts.onGen === 'throw') opts.onGen = function () { throw new Error('boom'); };
  if (opts.onClose === 'spy') { window.__closed = 0; opts.onClose = function () { window.__closed++; }; }
  return opts;
})"""
_MOUNT_INLINE = """async (opts) => {
  await mgLoad();
  let host = document.getElementById('mg-host');
  if (!host) { host = document.createElement('aside'); host.id = 'mg-host'; document.body.appendChild(host); }
  window.__mg = MG.mount(host, (__HOOKS__)(opts));   // 同容器再 mount：同上下文=复用实例，换上下文=卸旧挂新
}""".replace("(__HOOKS__)", _HOOKS)
_MOUNT_DRAWER = """async (opts) => {
  await mgLoad();
  window.__mg = MG.mountDrawer((__HOOKS__)(opts));
}""".replace("(__HOOKS__)", _HOOKS)


def _mount(page, opts: dict | None = None) -> None:
    """装载共享块并挂内嵌面板（模拟调用点：C5 批的接线形态）。走 core 的 mgLoad()
    （样式先于脚本）→ MG.mount(el,opts)——与真实调用点同一条路径，不绕过装载契约。"""
    page.evaluate(_MOUNT_INLINE, opts if opts is not None else {"context": "material"})


def _mount_drawer(page, opts: dict) -> None:
    page.evaluate(_MOUNT_DRAWER, opts)


def _enable_gen(page) -> None:
    """档案已就位（media_profile 夹具）：重载设置面 → 面板的生成按钮由禁用态变可用。"""
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-host button[data-mg='gen']")).to_be_enabled()


def _gen_once(page, fake_media, prompt: str = "黄昏神社少女") -> None:
    page.fill("#mg-host textarea[data-mg='body']", prompt)
    page.click("#mg-host button[data-mg='gen']")
    fake_media["gates"]["gen"].set()          # 放行传输层 → 落结果
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)


# ── 题面五项 ────────────────────────────────────────────────────────────


def test_shared_block_loads_and_renders(page, e2e_server, fake_media) -> None:
    """① 共享块能被装载 + 面板渲染。

    断言：MG 命名空间与两个入口都在（mount/mountDrawer 同返 Instance）；面板骨架
    真实渲染（提示词输入、参数折叠、画幅/档案下拉、生成按钮、采纳条）；未配置媒体
    档案时给黄条并禁用生成（状态矩阵：未配置档案 → 顶部黄条 + 生成禁用）。
    """
    _mount(page)
    assert page.evaluate("typeof window.MG === 'object'")
    assert page.evaluate("typeof MG.mount === 'function' && typeof MG.mountDrawer === 'function'")
    for name in ("setPrompt", "setValues", "setSize", "setProfile", "setContext",
                 "focus", "result", "close"):
        assert page.evaluate(f"typeof window.__mg.{name} === 'function'"), name
    assert page.evaluate("document.getElementById('mg-host').classList.contains('mg--inline')")
    expect(page.locator("#mg-host textarea[data-mg='body']")).to_be_visible()
    expect(page.locator("#mg-host button[data-mg='gen']")).to_be_visible()
    expect(page.locator("#mg-host select[data-mg='size']")).to_be_visible()
    expect(page.locator("#mg-host select[data-mg='profile']")).to_be_visible()
    expect(page.locator("#mg-host [data-mg='stage']")).to_contain_text("填好提示词后点生成")
    # 未配置媒体档案 → 黄条 + 生成禁用（demo 环境无 media 档案）
    expect(page.locator("#mg-host [data-mg='warn']")).to_be_visible()
    assert page.locator("#mg-host button[data-mg='gen']").is_disabled()


def test_generate_two_states_and_version_strip(page, e2e_server, fake_media, media_profile) -> None:
    """②③ 点「生成」走两态并出图；版本条在修一版后出现。

    断言：点生成 → 生成中骨架（role=status + 「正在生成」）→ 有结果（主图 <img>，
    alt=提示词摘要前 60 字）；再发一次指令修图 → 版本条出现两个节点（radiogroup +
    role=radio + aria-checked），选中态切换。
    """
    _mount(page, {"context": "material"})
    _enable_gen(page)
    page.fill("#mg-host textarea[data-mg='body']", "黄昏神社少女")
    page.click("#mg-host button[data-mg='gen']")
    # 两态：生成中（骨架 + 转圈 + 文案）→ 有结果（主图）
    expect(page.locator("#mg-host [data-mg='stage'] .mg-skel")).to_be_visible()
    expect(page.locator("#mg-host [data-mg='stage']")).to_contain_text("正在生成")
    fake_media["gates"]["gen"].set()          # 放行传输层 → 落结果
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    expect(page.locator("#mg-host .mg-img")).to_have_attribute("alt", "黄昏神社少女")
    # 传输层被替身接住（真出网零发生）
    assert len(fake_media["seen"]["gen"]) == 1, fake_media["seen"]
    assert fake_media["seen"]["gen"][0]["prompt"] == "黄昏神社少女"
    # 修图：单节点时不显示版本条（设计 §3.2「只有 1 节点不显示」）
    expect(page.locator("#mg-host [data-mg='strip']")).to_contain_text("还没有修过")
    page.fill("#mg-host input[data-mg='ins']", "把背景换成暖色调极简桌面")
    page.click("#mg-host button[data-mg='edit']")
    # 修图中：主图保持上一版不动 + 右上角小转圈（设计 §3.5 第四态）
    expect(page.locator("#mg-host .mg-busy")).to_contain_text("正在修图")
    fake_media["gates"]["edit"].set()         # 放行 → 新版落地
    # 版本条出现：两个节点 + radiogroup 语义
    nodes = page.locator("#mg-host .mg-node")
    expect(nodes).to_have_count(2, timeout=15000)
    expect(page.locator("#mg-host .mg-nodes")).to_have_attribute("role", "radiogroup")
    expect(nodes.nth(0)).to_have_attribute("role", "radio")
    expect(nodes.nth(1)).to_have_attribute("aria-checked", "true")
    assert len(fake_media["seen"]["edit"]) == 1, fake_media["seen"]
    assert fake_media["seen"]["edit"][0]["prompt"] == "把背景换成暖色调极简桌面"


def test_adopt_bar_submits_collection_and_tags(page, e2e_server, fake_media, media_profile) -> None:
    """④⑤ 采纳条提交后**真调用到** adopt_generated 且携带集合/标签/启用；面板不关闭不清空。

    不 mock 采纳与集合（独立评审⑥）：集合经真实端点创建，采纳请求真到服务端、素材真
    落盘。断言三面：① 浏览器发出的请求体（collection_id / tags / enabled / 无
    collection_color）；② 服务端应答（ok + id）；③ 盘上现状（集合成员含该素材、素材
    triage.tags/enabled）。字段名与返回值处理由此不再是自我印证。
    """
    base = _base(e2e_server)
    created = page.request.post(
        f"{base}/api/materials/collections",
        data={"action": "create", "name": "日常素材", "color": "jade", "confirm": True},
        headers={"Content-Type": "application/json"},
    )
    assert created.status == 200, created.text()
    coll_id = created.json()["collection"]["id"]   # 真实端点：{ok, collection:{id,…}}
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media)
    # 采纳条可见（出结果才出现）；集合下拉：首项「不加入集合」+ 既有集合 + 末项「新建集合…」
    expect(page.locator("#mg-host [data-mg='adopt']")).to_be_visible()
    coll = page.locator("#mg-host select[data-mg='coll']")
    expect(coll.locator("option")).to_have_count(3)
    expect(coll.locator("option").first).to_have_text("不加入集合")
    expect(coll.locator("option").last).to_have_text("新建集合…")
    expect(coll.locator("option").nth(1)).to_contain_text("日常素材")
    coll.select_option(coll_id)
    # 标签：回车加一条 → chip；启用默认勾上
    page.fill("#mg-host input[data-mg='tagin']", "动漫")
    page.press("#mg-host input[data-mg='tagin']", "Enter")
    expect(page.locator("#mg-host .mg-tag")).to_have_count(1)
    assert page.locator("#mg-host input[data-mg='on']").is_checked()
    page.fill("#mg-host input[data-mg='title']", "自定义标题甲")
    # 提交：按钮文案是「存入素材库」（material 上下文）；抓真实请求与应答
    expect(page.locator("#mg-host button[data-mg='key']")).to_have_text("存入素材库")
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        page.click("#mg-host button[data-mg='key']")
    resp = info.value
    assert resp.status == 200, resp.text()
    body = resp.request.post_data_json or {}
    data = resp.json()
    # ① 请求体
    assert body["collection_id"] == coll_id, body
    assert body["tags"] == ["动漫"], body
    assert body["enabled"] is True, body
    assert body["title"] == "自定义标题甲", body
    assert "collection_color" not in body, body   # 未选色不发这个键（空串会 400）
    assert body["preview_id"], body
    # ② 服务端应答（C1 契约形态）
    assert data["ok"] is True and data["id"], data
    assert data["collection"] == {"id": coll_id, "name": "日常素材"}, data
    assert data["tags"] == ["动漫"] and data["warnings"] == [], data
    mid = data["id"]
    # ③ 盘上现状：集合成员含该素材；素材 triage 写入标签与启用
    colls = page.request.get(f"{base}/api/materials/collections").json()["collections"]
    row = next(c for c in colls if c["id"] == coll_id)
    assert mid in row["member_ids"] and row["active_member_count"] == 1, row
    detail = page.request.get(f"{base}/api/materials/detail?id={mid}").json()["material"]
    assert detail["origin"]["title"] == "自定义标题甲", detail   # 素材行标题在 origin.title（model.make_material）
    assert detail["triage"]["tags"] == ["动漫"], detail
    assert detail["triage"]["enabled"] is True, detail
    # ⑤ 面板不关闭不清空：采纳条是终点的上下文里主按钮变「再采纳一次」（设计 §四，幂等——可换集合/标签再提），
    #    「已存入」状态由旁边徽章承担（这张已存入素材库（时间）+ 查看素材 ↗）
    key = page.locator("#mg-host button[data-mg='key']")
    expect(key).to_have_text("再采纳一次")
    expect(key).to_be_enabled()
    expect(page.locator("#mg-host [data-mg='done']")).to_contain_text("这张已存入素材库（")
    expect(page.locator("#mg-host [data-mg='done']")).to_contain_text("）")
    expect(page.locator("#mg-host [data-mg='done']")).to_contain_text("查看素材")
    expect(page.locator("#mg-host [data-mg='done'] a")).to_have_attribute("href", f"#material?focus={mid}")
    expect(page.locator("#mg-host textarea[data-mg='body']")).to_have_value("黄昏神社少女")
    expect(page.locator("#mg-host .mg-img")).to_have_attribute(
        "src", f"/api/materials/file?id={mid}&variant=full")   # 已采纳 → 图改走素材文件


# ── 独立评审回归（①–⑤）────────────────────────────────────────────────


def test_review1_first_paint_when_settings_preloaded(page, e2e_server, fake_media, media_profile) -> None:
    """评审①：设置已就绪（真实调用点视图 enter 已 loadSettings 的常态）时挂载，首帧也要
    画出档案下拉 / 上下文 chips / 折叠摘要；未配置档案时黄条与「生成禁用」同样生效。"""
    page.evaluate("loadSettings()")            # 先于挂载：state.settings 已就绪
    _mount(page, {"context": "compose"})
    expect(page.locator("#mg-host select[data-mg='profile'] option")).to_have_count(1)
    expect(page.locator("#mg-host select[data-mg='profile'] option")).to_have_text("fake · fake/Model-X")
    expect(page.locator("#mg-host [data-mg='ctx'] .badge")).to_have_count(2)
    expect(page.locator("#mg-host [data-mg='ctx']")).to_contain_text("创作台")
    expect(page.locator("#mg-host [data-mg='fsum']")).to_contain_text("16:9 · 1536x864")
    expect(page.locator("#mg-host [data-mg='warn']")).to_be_hidden()
    assert page.locator("#mg-host button[data-mg='gen']").is_enabled()
    # 无档案分支同样成立：另一页面、设置已预载且无档案 → 黄条可见 + 生成禁用
    page.evaluate("delete state.settings.ai.media.profiles.fake; state.settings.ai.media.default=''")
    _mount(page, {"context": "material"})
    expect(page.locator("#mg-host [data-mg='warn']")).to_be_visible()
    expect(page.locator("#mg-host [data-mg='warn']")).to_contain_text("先去设置里配置媒体档案")
    assert page.locator("#mg-host button[data-mg='gen']").is_disabled()


def test_review2_size_preset_syncs_dropdown_and_request(page, e2e_server, fake_media, media_profile) -> None:
    """评审②：opts.size 与按 context 推出的默认画幅要写进下拉——界面显示、chips、折叠摘要
    与实际请求画幅一致（设计 §5.3：compose 预置 16:9）。"""
    _mount_drawer(page, {"context": "compose"})
    sel = page.locator("#mg-drawer select[data-mg='size']")
    assert sel.evaluate("e => e.value") == "1536x864"
    expect(sel.locator("option:checked")).to_have_text("16:9 · 1536x864")
    expect(page.locator("#mg-drawer [data-mg='ctx']")).to_contain_text("画幅 16:9 · 1536x864")
    page.evaluate("window.__mg.close()")
    # 显式 size 覆盖：下拉显示 3:4，请求也发 768x1024
    _mount(page, {"context": "material", "size": "768x1024"})
    assert page.locator("#mg-host select[data-mg='size']").evaluate("e => e.value") == "768x1024"
    expect(page.locator("#mg-host [data-mg='fsum']")).to_contain_text("3:4 · 768x1024")
    _enable_gen(page)
    _gen_once(page, fake_media)
    assert fake_media["seen"]["gen"][0]["size"] == "768x1024", fake_media["seen"]["gen"][0]


def test_review3_slim_drawer_collapses_to_72px_strip(page, e2e_server, fake_media) -> None:
    """评审③：opts.slim 把抽屉收成 72px 竖条（图标 + 竖排标题），点击展开回 380px。"""
    _mount_drawer(page, {"context": "compose", "slim": True})
    drawer = page.locator("#mg-drawer")
    assert "mg--slim" in (drawer.get_attribute("class") or "")
    assert drawer.evaluate("e => getComputedStyle(e).width") == "72px"
    expect(page.locator("#mg-drawer .mg-slimbar")).to_be_visible()
    expect(page.locator("#mg-drawer .mg-slimbar")).to_contain_text("生成图片")
    expect(page.locator("#mg-drawer .drawer-head")).to_be_hidden()
    expect(page.locator("#mg-drawer .mg-body")).to_be_hidden()
    page.click("#mg-drawer .mg-slimbar")       # 展开
    assert "mg--slim" not in (drawer.get_attribute("class") or "")
    assert drawer.evaluate("e => getComputedStyle(e).width") == "380px"
    expect(page.locator("#mg-drawer .mg-body")).to_be_visible()
    expect(page.locator("#mg-drawer textarea[data-mg='body']")).to_be_focused()
    # 不传 slim 的抽屉不收条
    page.evaluate("window.__mg.close()")
    _mount_drawer(page, {"context": "compose"})
    assert "mg--slim" not in (page.locator("#mg-drawer").get_attribute("class") or "")
    assert page.locator("#mg-drawer").evaluate("e => getComputedStyle(e).width") == "380px"


def test_review4_remount_invalidates_inflight_response(page, e2e_server, fake_media, media_profile) -> None:
    """评审④（C5 生命周期修订）：同容器**换上下文**重挂载时，旧实例在途的 generate 响应不得画进新面板；
    新实例 result() 为空、采纳条不出现。**同上下文**重挂载不再是「卸旧挂新」而是复用实例——在途请求与
    已生成的图都保留（见 test_c5_same_context_reuse_keeps_inflight_and_result）。"""
    _mount(page, {"context": "material"})
    _enable_gen(page)
    page.fill("#mg-host textarea[data-mg='body']", "旧请求")
    page.click("#mg-host button[data-mg='gen']")
    expect(page.locator("#mg-host [data-mg='stage'] .mg-skel")).to_be_visible()
    _mount(page, {"context": "compose"})       # 同容器换上下文再挂载（闸门未放行，旧请求在途）
    expect(page.locator("#mg-host [data-mg='ttl']")).to_have_text("生成图片")
    expect(page.locator("#mg-host textarea[data-mg='body']")).to_have_value("")
    expect(page.locator("#mg-host [data-mg='stage'] .mg-skel")).to_have_count(0)
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url):
        fake_media["gates"]["gen"].set()       # 放行旧请求 → 服务端应答 → 旧回调须被丢弃
    page.wait_for_timeout(300)                 # 让浏览器跑完该应答的 promise 回调
    expect(page.locator("#mg-host .mg-img")).to_have_count(0)
    expect(page.locator("#mg-host [data-mg='stage']")).to_contain_text("填好提示词后点生成")
    expect(page.locator("#mg-host [data-mg='adopt']")).to_be_hidden()
    assert page.evaluate("window.__mg.result()") is None
    assert len(fake_media["seen"]["gen"]) == 1


# ── 闭环收口 C5：抽屉生命周期（C4 评审交接 a–d）────────────────────────────


def test_c5_view_switch_hides_notifies_onClose_and_keeps_inflight(page, e2e_server, fake_media, media_profile) -> None:
    """a：切视图时 core 只把 #mg-drawer 置 hidden——修复后实例要收到通知（回调 onClose），
    **在途请求不作废**：放行后结果落回实例；切回再开抽屉复用同一实例、已计费的图还在、不重复发请求。"""
    _mount_drawer(page, {"context": "compose", "onClose": "spy"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-drawer button[data-mg='gen']")).to_be_enabled()
    page.fill("#mg-drawer textarea[data-mg='body']", "在途的图")
    page.click("#mg-drawer button[data-mg='gen']")
    expect(page.locator("#mg-drawer [data-mg='stage'] .mg-skel")).to_be_visible()
    # 切视图的真实路径：showView → closeOverlays → closeDlg('mg-drawer')
    page.evaluate("closeOverlays()")
    assert page.locator("#mg-drawer").is_hidden()
    assert page.evaluate("window.__closed") == 1, "外部隐藏必须回调 onClose（编辑器据此复原让位）"
    # 在途请求照常落地（实例没被作废）
    fake_media["gates"]["gen"].set()
    page.wait_for_function("window.__mg.result()!==null", timeout=15000)
    # 切回再开：同一上下文 → 复用实例
    page.evaluate("window.__mg2=MG.mountDrawer({context:'compose'})")   # 共享块此时已装载
    assert page.evaluate("window.__mg2===window.__mg"), "同上下文再开抽屉应复用实例"
    expect(page.locator("#mg-drawer")).to_be_visible()
    expect(page.locator("#mg-drawer .mg-img")).to_be_visible()
    assert page.evaluate("window.__mg2.result().preview_id") == page.evaluate("window.__mg.result().preview_id")
    assert len(fake_media["seen"]["gen"]) == 1, "复用不得再发一次生成请求"


def test_c5_explicit_close_keeps_result_and_other_context_remounts(page, e2e_server, fake_media, media_profile) -> None:
    """a 的另一半：✕ 关闭后（有过结果）再开同上下文仍是同一张图；换上下文则是新实例（result 为空）。"""
    _mount_drawer(page, {"context": "editor"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-drawer button[data-mg='gen']")).to_be_enabled()
    page.fill("#mg-drawer textarea[data-mg='body']", "已计费的图")
    page.click("#mg-drawer button[data-mg='gen']")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-drawer .mg-img")).to_be_visible(timeout=15000)
    pid = page.evaluate("window.__mg.result().preview_id")
    page.click("#mg-drawer button[data-mg='close']")
    assert page.locator("#mg-drawer").is_hidden()
    page.evaluate("window.__mg=MG.mountDrawer({context:'editor'})")
    assert page.evaluate("window.__mg.result().preview_id") == pid
    expect(page.locator("#mg-drawer .mg-img")).to_be_visible()
    page.evaluate("window.__mg=MG.mountDrawer({context:'cover'})")
    assert page.evaluate("window.__mg.result()") is None
    expect(page.locator("#mg-drawer [data-mg='ttl']")).to_contain_text("封面")


def test_c5_cross_context_drawer_parks_and_recovers(page, e2e_server, fake_media, media_profile) -> None:
    """复审三条②：A 上下文的抽屉里有**在途**（尚未采纳=已计费）的图，此时在 B 上下文开抽屉——
    A 的实例收池（元素移出 DOM，但实例、版本树与在途请求都不作废），切回 A 时取回同一实例、
    已计费的图还在、不重复发请求；且同一时刻 DOM 里只有一个 #mg-drawer（id 不撞）。"""
    _mount_drawer(page, {"context": "editor"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-drawer button[data-mg='gen']")).to_be_enabled()
    page.fill("#mg-drawer textarea[data-mg='body']", "A 上下文在途的图")
    page.click("#mg-drawer button[data-mg='gen']")
    expect(page.locator("#mg-drawer [data-mg='stage'] .mg-skel")).to_be_visible()
    # B 上下文开抽屉：A 收池（这正是 finding 2 说的「会被丢掉的已计费图」场景）
    page.evaluate("window.__mgB=MG.mountDrawer({context:'cover'})")
    expect(page.locator("#mg-drawer [data-mg='ttl']")).to_contain_text("封面")
    assert page.evaluate("window.__mgB!==window.__mg")
    assert page.locator("#mg-drawer").count() == 1, "同一时刻只能有一个 #mg-drawer（旧实例已移出 DOM）"
    assert page.evaluate("window.__mg.result()") is None, "A 在途、尚无结果"
    # A 的在途响应照常落回 A 实例（池里的实例没被作废）
    fake_media["gates"]["gen"].set()
    page.wait_for_function("window.__mg.result()!==null", timeout=15000)
    # 切回 A：取回池里的同一实例，图还在、不重复发请求
    page.evaluate("window.__mgA=MG.mountDrawer({context:'editor'})")
    assert page.evaluate("window.__mgA===window.__mg"), "同上下文回来应取回池里的实例"
    expect(page.locator("#mg-drawer .mg-img")).to_be_visible()
    assert page.evaluate("window.__mgA.result().preview_id") == page.evaluate("window.__mg.result().preview_id")
    assert len(fake_media["seen"]["gen"]) == 1, "取回池中实例不得再发一次生成请求"


def test_c5_adopt_result_url_is_material_file(page, e2e_server, fake_media, media_profile) -> None:
    """b：已采纳节点的预览地址随采纳删除——result().url 必须给素材地址，调用点拿去插入正文/设为封面才安全。"""
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media)
    preview_url = page.evaluate("window.__mg.result().url")
    assert "/api/media/preview" in preview_url, preview_url
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        page.click("#mg-host button[data-mg='key']")
    mid = info.value.json()["id"]
    r = page.evaluate("window.__mg.result()")
    assert r["adopted"] is True and r["material_id"] == mid, r
    assert r["url"] == f"/api/materials/file?id={mid}&variant=full", r["url"]
    assert r["url"] != preview_url


def test_c5_dedup_reuses_existing_material_with_hint(page, e2e_server, fake_media, media_profile) -> None:
    """c：同一张图（替身恒返回同字节 → 同指纹）再采纳一次，服务端 dedup=true 复用既有素材——面板要提示。"""
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media)
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as first:
        page.click("#mg-host button[data-mg='key']")
    mid = first.value.json()["id"]
    assert first.value.json()["dedup"] is not True
    # 再生成一次（字节相同 → 指纹相同）并采纳 → dedup
    fake_media["gates"]["gen"].set()
    page.click("#mg-host button[data-mg='gen']")
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as second:
        page.click("#mg-host button[data-mg='key']")
    data = second.value.json()
    assert data["dedup"] is True and data["id"] == mid, data
    expect(page.locator("#mg-host [data-mg='done']")).to_contain_text("复用既有素材")
    expect(page.locator("#mg-host [data-mg='done'] a")).to_have_attribute("href", f"#material?focus={mid}")


def test_c5_onAdopt_failure_is_reported_separately(page, e2e_server, fake_media, media_profile) -> None:
    """d：onAdopt 同步抛错 / 异步失败都只提示「后续动作失败」，不能被外层 catch 说成「采纳失败」；
    素材已入库的状态（已存入 + 查看素材）不被覆盖。采纳请求本身失败时 Toast 带「重试」。"""
    _mount(page, {"context": "material", "onAdopt": "throw"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-host button[data-mg='gen']")).to_be_enabled()
    _gen_once(page, fake_media)
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url):
        page.click("#mg-host button[data-mg='key']")
    expect(page.locator("#toast")).to_contain_text("已存入素材库，但后续动作失败：boom")
    expect(page.locator("#toast")).not_to_contain_text("采纳失败")
    expect(page.locator("#mg-host [data-mg='done']")).to_contain_text("查看素材")
    expect(page.locator("#mg-host button[data-mg='key']")).to_have_text("再采纳一次")   # 已入库状态不被钩子失败改写
    # 异步失败同样单独提示（插图/封面链路都是异步的 insert_media）
    _mount(page, {"context": "material", "onAdopt": "reject"})
    page.evaluate("loadSettings()")
    _gen_once(page, fake_media, "另一张")
    page.fill("#mg-host input[data-mg='title']", "异步后续失败")
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url):
        page.click("#mg-host button[data-mg='key']")
    expect(page.locator("#toast")).to_contain_text("已存入素材库，但后续动作失败：插入失败")
    expect(page.locator("#mg-host [data-mg='done'] a")).to_have_attribute("href", _FOCUS_RE)
    # 采纳请求本身失败：Toast「采纳失败」+「重试」；重试后成功
    # 让采纳请求失败一次（其余照旧）：注意包成函数——裸表达式的值是函数时 playwright 会直接调用它
    page.evaluate("() => { window.__realPost = window.postJSON; window.postJSON = function (p, b) { return p === '/api/action/adopt_generated' ? Promise.reject(new Error('服务抖动')) : window.__realPost(p, b); }; }")
    _mount(page, {"context": "material"})
    page.evaluate("loadSettings()")
    _gen_once(page, fake_media, "第三张")
    page.click("#mg-host button[data-mg='key']")
    expect(page.locator("#toast")).to_contain_text("采纳失败：服务抖动")
    expect(page.locator("#toast-action")).to_have_text("重试")
    page.evaluate("() => { window.postJSON = window.__realPost; }")
    page.click("#toast-action")
    expect(page.locator("#mg-host button[data-mg='key']")).to_have_text("再采纳一次", timeout=15000)
    expect(page.locator("#mg-host [data-mg='done'] a")).to_have_attribute("href", _FOCUS_RE)


def test_c5_onGen_hook_failure_does_not_turn_into_generation_failure(page, e2e_server, fake_media, media_profile) -> None:
    """onGen 钩子（提示词视图据此刷新用法统计）失败时只提示，状态机仍停在 ok（不能被 run 的拒绝分支改成 fail）。"""
    _mount(page, {"context": "prompts", "onGen": "throw"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-host button[data-mg='gen']")).to_be_enabled()
    _gen_once(page, fake_media)
    expect(page.locator("#toast")).to_contain_text("图已生成，但后续动作失败：boom")
    expect(page.locator("#mg-host .mg-img")).to_be_visible()
    expect(page.locator("#mg-host [data-mg='fail']")).to_be_hidden()
    assert page.evaluate("window.__mg.result()") is not None


def test_review5_handwritten_variables_get_slot_form(page, e2e_server, fake_media, media_profile) -> None:
    """评审⑤：手写（或改过库正文后新增）的 {{变量}} 也要有填值表单——缺值时红框点名、
    焦点跳到缺项、已填不清空；补齐后按本地渲染发手写提示词（设计 §3.1）。

    复核追加（红框生命周期）：填上即消（不必等下一次点生成）；全部补齐后直接点生成并
    成功，最终态不得残留任何 aria-invalid（评审探针五：修复前最后一次补值的输入框在生成
    成功后仍带红框）。序列照评审探针：甲乙都缺 → 填甲 → 点生成 → 填乙 → 点生成（成功）。
    """
    _mount(page, {"context": "material"})
    _enable_gen(page)
    red = page.locator("#mg-host [data-slot][aria-invalid]")
    page.fill("#mg-host textarea[data-mg='body']", "一只 {{动物}} 在黄昏的神社跑，{{风格}} 画风")
    expect(page.locator("#mg-host [data-slot]")).to_have_count(2)
    # 第 1 次点生成：两项都缺 → 都红 + 点名 + 焦点到首个缺项
    page.click("#mg-host button[data-mg='gen']")
    expect(page.locator("#toast")).to_contain_text("缺少变量：动物、风格")
    expect(red).to_have_count(2)
    expect(page.locator("#mg-host [data-slot='动物']")).to_be_focused()
    # 填甲：红框**立即**消（不等到下一次点击）；乙仍红
    page.fill("#mg-host [data-slot='动物']", "白狐")
    expect(page.locator("#mg-host [data-slot='动物']")).not_to_have_attribute("aria-invalid", "true")
    expect(red).to_have_count(1)
    expect(page.locator("#mg-host [data-slot='风格']")).to_have_attribute("aria-invalid", "true")
    # 第 2 次点生成：只点名乙；已填的甲不清空
    page.click("#mg-host button[data-mg='gen']")
    expect(page.locator("#toast")).to_contain_text("缺少变量：风格")
    expect(page.locator("#mg-host [data-slot='动物']")).to_have_value("白狐")
    expect(red).to_have_count(1)
    # 填乙：红框立即消 → 点生成前已零红框
    page.fill("#mg-host [data-slot='风格']", "水彩")
    expect(red).to_have_count(0)
    # 第 3 次点生成：成功 → **最终态**零红框（评审点名的残留点），且填值在重绘后仍在
    page.click("#mg-host button[data-mg='gen']")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    expect(red).to_have_count(0)
    expect(page.locator("#mg-host [data-slot='动物']")).to_have_value("白狐")
    expect(page.locator("#mg-host [data-slot='风格']")).to_have_value("水彩")
    assert fake_media["seen"]["gen"][0]["prompt"] == "一只 白狐 在黄昏的神社跑，水彩 画风"
    # 删掉变量 → 表单随之收起
    page.fill("#mg-host textarea[data-mg='body']", "没有变量的提示词")
    expect(page.locator("#mg-host [data-slot]")).to_have_count(0)


# ── 闭环收口验收（2026-12-02）：存为提示词 / 再采纳一次 / 版本条骨架 / 计费文案 / 防双提交 ──


def test_accept_save_as_prompt_before_and_after_adopt(page, e2e_server, fake_media, media_profile) -> None:
    """验收（设计 §四「存为新提示词」/ C5 评审 ⑬）：采纳条有「存为提示词」——采纳前读旁车建 history 记录
    （旧面板 gToLib 随 C5 退役后一度是能力回退）；采纳后旁车已删，带 material_id 由服务端按素材 meta 回填，
    同一张图重复点回已有那条（existing）；Toast 带「去提示词库」并跳到那条记录。"""
    base = _base(e2e_server)
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media, "存为提示词探针")
    btn = page.locator("#mg-host button[data-mg='tolib']")
    expect(btn).to_be_visible()
    with page.expect_response(lambda r: "/api/action/prompt_from_preview" in r.url) as info:
        btn.click()
    req = info.value.request.post_data_json
    created = info.value.json()
    assert "material_id" not in req and req["confirm"] is True, req
    assert created["ok"] is True and "existing" not in created, created
    expect(page.locator("#toast")).to_contain_text("已存为提示词")
    expect(page.locator("#toast-action")).to_have_text("去提示词库")
    record = page.request.get(f"{base}/api/prompt?id={created['id']}").json()["record"]
    assert record["source"]["origin"] == "history" and record["versions"][0]["body"] == "存为提示词探针", record
    # 采纳（旁车随采纳删除）→ 再点：请求带 material_id，服务端按素材 meta 回填并认同一条
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as adopted:
        page.click("#mg-host button[data-mg='key']")
    mid = adopted.value.json()["id"]
    expect(btn).to_be_enabled()
    with page.expect_response(lambda r: "/api/action/prompt_from_preview" in r.url) as again_info:
        btn.click()
    assert again_info.value.request.post_data_json["material_id"] == mid
    again = again_info.value.json()
    assert again["existing"] is True and again["id"] == created["id"], again
    expect(page.locator("#toast")).to_contain_text("已在提示词库里")
    page.click("#toast-action")
    page.wait_for_function("() => location.hash.startsWith('#prompts?prompt_id=')", timeout=10000)
    expect(page.locator("#pm-f-title")).to_have_value("存为提示词探针", timeout=10000)   # 标题缺省=正文前 40 字


def test_accept_readopt_is_idempotent_and_applies_new_collection(page, e2e_server, fake_media, media_profile) -> None:
    """验收（设计 §四「再采纳一次」幂等）：采纳条是终点的上下文里主按钮变「再采纳一次」且可点——换一个集合
    再提，服务端回放首结果（replayed/dedup，不另落素材）并按本次入参并入集合。抽屉形态（主按钮带
    插入/封面后续动作）不提供：采纳后仍是「已存入」禁用、「存为提示词」不出现。"""
    base = _base(e2e_server)
    created = page.request.post(
        f"{base}/api/materials/collections",
        data={"action": "create", "name": "第二集合", "color": "jade", "confirm": True},
        headers={"Content-Type": "application/json"},
    )
    cid = created.json()["collection"]["id"]
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media, "再采纳探针")
    key = page.locator("#mg-host button[data-mg='key']")
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as first:
        key.click()
    mid = first.value.json()["id"]
    assert first.value.json()["collection"] is None
    expect(key).to_have_text("再采纳一次")
    expect(key).to_be_enabled()
    page.locator("#mg-host select[data-mg='coll']").select_option(cid)
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as second:
        key.click()
    data = second.value.json()
    assert data["id"] == mid and data["replayed"] is True and data["dedup"] is True, data
    assert data["collection"] == {"id": cid, "name": "第二集合"} and data["warnings"] == [], data
    colls = page.request.get(f"{base}/api/materials/collections").json()["collections"]
    assert mid in next(c for c in colls if c["id"] == cid)["member_ids"], colls
    assert len({m["id"] for m in page.request.get(f"{base}/api/materials?type=image").json()["items"]}) >= 1
    # 抽屉形态：主按钮=存入并插入正文，采纳后「已存入」禁用；没有「存为提示词」
    _mount_drawer(page, {"context": "compose"})
    page.evaluate("loadSettings()")
    expect(page.locator("#mg-drawer button[data-mg='gen']")).to_be_enabled()
    _gen_in = page.locator("#mg-drawer")
    page.fill("#mg-drawer textarea[data-mg='body']", "抽屉形态探针")
    page.click("#mg-drawer button[data-mg='gen']")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-drawer .mg-img")).to_be_visible(timeout=15000)
    expect(page.locator("#mg-drawer button[data-mg='tolib']")).to_be_hidden()
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url):
        page.click("#mg-drawer button[data-mg='key']")
    expect(page.locator("#mg-drawer button[data-mg='key']")).to_have_text("已存入")
    assert page.locator("#mg-drawer button[data-mg='key']").is_disabled()


def test_accept_version_strip_shows_skeleton_while_tree_loads(page, e2e_server, fake_media, media_profile) -> None:
    """验收（设计 §八 版本条「加载时骨架 3 个方块」）：树查询在途时版本条位置是 3 个骨架方块（装饰、
    aria-hidden），落地后换成真节点或「还没有修过」。"""
    held: list = []

    def _route(route) -> None:
        if "/api/media/preview/tree" in route.request.url:
            held.append(route)  # 挂住树查询，确定性观察加载态
        else:
            route.continue_()

    page.route("**/api/media/preview/tree*", _route)
    _mount(page, {"context": "material"})
    _enable_gen(page)
    page.fill("#mg-host textarea[data-mg='body']", "骨架探针")
    page.click("#mg-host button[data-mg='gen']")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    page.wait_for_function("() => document.querySelectorAll('#mg-host [data-mg=strip] .mg-skel').length === 3")
    expect(page.locator("#mg-host [data-mg='strip'] [role=progressbar]")).to_have_attribute("aria-label", "正在读取版本列表")
    assert held, "树查询未被挂住"
    for r in held:
        r.continue_()
    expect(page.locator("#mg-host [data-mg='strip']")).to_contain_text("还没有修过", timeout=10000)
    expect(page.locator("#mg-host [data-mg='strip'] .mg-skel")).to_have_count(0)


def test_accept_close_and_cancel_billing_copy(page, e2e_server, fake_media, media_profile) -> None:
    """验收（C5 评审 ⑭）：✕ 关闭与「取消」同样会作废在途（已计费）的生成/修图——两处说明同口径写明。"""
    _mount(page, {"context": "material"})
    _enable_gen(page)
    expect(page.locator("#mg-host [data-mg='enote']")).to_contain_text("取消或关闭同样计费")
    page.fill("#mg-host textarea[data-mg='body']", "计费文案探针")
    page.click("#mg-host button[data-mg='gen']")
    expect(page.locator("#mg-host [data-mg='stage']")).to_contain_text("取消或关闭面板只停本页显示，已发起的生成仍会计费")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)


def test_accept_collection_failure_uses_design_wording(page, e2e_server, fake_media, media_profile) -> None:
    """验收（设计 §九 文案）：副作用失败在集合那一步时写「已入库，但未加入集合：{{原因}}」；采纳时间戳随
    「这张已存入素材库（HH:MM）」徽章显示（素材仍成功）。集合在采纳前被删 → 并入集合失败。"""
    base = _base(e2e_server)
    created = page.request.post(
        f"{base}/api/materials/collections",
        data={"action": "create", "name": "将被删掉", "color": "jade", "confirm": True},
        headers={"Content-Type": "application/json"},
    )
    cid = created.json()["collection"]["id"]
    _mount(page, {"context": "material"})
    _enable_gen(page)
    _gen_once(page, fake_media, "部分失败探针")
    page.locator("#mg-host select[data-mg='coll']").select_option(cid)
    page.request.post(
        f"{base}/api/materials/collections",
        data={"action": "delete", "id": cid, "confirm": True},
        headers={"Content-Type": "application/json"},
    )
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as adopted:
        page.click("#mg-host button[data-mg='key']")
    data = adopted.value.json()
    assert data["ok"] is True and data["collection"] is None and len(data["warnings"]) == 1, data
    warn = page.locator("#mg-host [data-mg='awarn']")
    expect(warn).to_be_visible()
    expect(warn).to_have_text(re.compile(r"^已入库，但未加入集合：并入集合失败：.+"))
    expect(page.locator("#mg-host [data-mg='done']")).to_have_text(re.compile(r"^这张已存入素材库（\d\d:\d\d） 查看素材 ↗$"))
    expect(page.locator("#mg-host button[data-mg='key']")).to_have_text("再采纳一次")


def test_accept_double_click_sends_one_request(page, e2e_server, fake_media, media_profile) -> None:
    """C5 评审 ⑰（旧用例「在途守卫防双提交」的等价断言）：采纳在途时连点只发一次请求——首次点击即禁用按钮
    + 实例级在途标记；生成在途时同样只有一次出网。"""
    held: list = []

    def _route(route) -> None:
        if "/api/action/adopt_generated" in route.request.url:
            held.append(route)  # 挂住采纳应答，确定性观察在途态
        else:
            route.continue_()

    page.route("**/api/action/adopt_generated", _route)
    _mount(page, {"context": "material"})
    _enable_gen(page)
    page.fill("#mg-host textarea[data-mg='body']", "连点探针")
    page.locator("#mg-host button[data-mg='gen']").dblclick()
    expect(page.locator("#mg-host .mg-skel")).to_be_visible()
    assert page.locator("#mg-host button[data-mg='gen']").is_disabled(), "生成在途：生成键禁用"
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    assert len(fake_media["seen"]["gen"]) == 1, fake_media["seen"]   # 连点两下只出网一次
    posts: list[str] = []
    page.on("request", lambda r: posts.append(r.url) if "/api/action/adopt_generated" in r.url else None)
    key = page.locator("#mg-host button[data-mg='key']")
    key.dblclick()
    page.wait_for_timeout(300)
    assert key.is_disabled(), "采纳在途：按钮禁用"
    assert len(posts) == 1 and len(held) == 1, f"连点只发一次采纳请求：{posts}"
    for r in held:
        r.continue_()
    expect(key).to_have_text("再采纳一次", timeout=15000)
    assert len(posts) == 1



def test_accept_pick_then_edit_body_sends_handwritten(page, e2e_server, fake_media, media_profile) -> None:
    """C5 评审 ⑰（三条旧用例的等价断言之三）：挑自库且正文未改 → 按记录发（prompt_id+values，服务端渲染）；
    改过正文 → 本地渲染后手写发（prompt，无 prompt_id）。"""
    base = _base(e2e_server)
    page.request.post(
        f"{base}/api/action/prompt_save",
        data={"confirm": True, "title": "挑自库探针", "body": "一位{{主体}}，黄昏的神社。", "negative": "", "tags": [],
              "notes": "", "slots": {"主体": {"label": "想画的人物"}}, "params": {}, "kind": "image"},
        headers={"Content-Type": "application/json"},
    )
    _mount(page, {"context": "material"})
    _enable_gen(page)
    page.click("#mg-host [data-mg='pick']")
    page.fill("#mg-host [data-mg='pq']", "挑自库探针")
    page.locator("#mg-host [data-mg='pit']").first.click()
    expect(page.locator("#mg-host textarea[data-mg='body']")).to_have_value("一位{{主体}}，黄昏的神社。")
    expect(page.locator("#mg-host a[data-mg='openp']")).to_have_attribute("href", re.compile(r"prompt_id="))
    page.fill("#mg-host [data-slot='主体']", "银发巫女")
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url) as gen:
        page.click("#mg-host button[data-mg='gen']")
    body = gen.value.request.post_data_json
    assert body.get("prompt_id") and body["values"] == {"主体": "银发巫女"} and "prompt" not in body, body
    fake_media["gates"]["gen"].set()
    expect(page.locator("#mg-host .mg-img")).to_be_visible(timeout=15000)
    assert fake_media["seen"]["gen"][0]["prompt"] == "一位银发巫女，黄昏的神社。", "服务端按记录渲染"
    expect(page.locator("#mg-host input[data-mg='title']")).to_have_value("挑自库探针")   # 标题预填记录标题
    # 改过正文 → 手写发：本地渲染后的 prompt，不再挂记录
    page.fill("#mg-host textarea[data-mg='body']", "一位{{主体}}，雨后的石阶。")
    page.fill("#mg-host [data-slot='主体']", "白狐")
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url) as gen2:
        page.click("#mg-host button[data-mg='gen']")
    body = gen2.value.request.post_data_json
    assert "prompt_id" not in body and body["prompt"] == "一位白狐，雨后的石阶。", body
