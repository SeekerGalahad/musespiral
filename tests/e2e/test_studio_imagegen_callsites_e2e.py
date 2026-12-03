"""闭环收口 C5 真浏览器用例：共享生成面板的五个调用点（前端设计 §5.1–§5.6）。

题面硬要求：每个调用点至少一条真实 chromium 用例，照 tests/e2e/test_studio_imagegen_e2e.py（C4）的写法——
studio.make_server + 隔离 MUSESPIRAL_HOME + **进程内 monkeypatch 传输层**（media_gen_service._generate_image /
_edit_image → 假 PNG；创作台 _chat → 假件）：零真实出网、零付费调用。夹具（e2e_server / page / fake_media /
media_profile / demo_root）直接从 C4 文件导入，不另抄一份。

覆盖（每条都从真实入口点进去，不绕过装载契约）：
  #material  「AI 生成图」打开的是共享块内嵌面板；采纳后抽屉不关、列表顶部出现该行并高亮 2 秒、
             副标题下出现「已存入《标题》· 查看」；默认列表请求带 sort=recent；「AI 生成」芯片=source=ai_gen；
             #material?focus=<id> 定位高亮。
  #prompts   槽位直达：?from=lib&gen=1&prompt_id=<id> 进视图即选中该记录、填值表单在眼前（焦点在第一个空槽）；
             「生成预览」把生成交给共享块（请求带 prompt_id 与 values）；有结果后键位换「再修一版」；采纳 Toast
             +「查看」且预览保留；缺值时不交接。
  #compose   插图折叠区 → 抽屉（创作台、预置 16:9）；采纳并插入到当前选中区块末尾（没点过=最后一块）；
             插入的是草稿：「保留」按 adopt_edited 带文本落库。
  #editor    媒体选择器页签「生成图片」→ 抽屉（编辑器、预置 16:9）；编辑器让出 380px，关闭复原；
             采纳并插入与素材库选图同路（insert_media 的 path=当前文章，![](rel) 进光标处）。
  #article   两按钮由 views/article-apply.js 注入操作面板顶部；「生成封面」→ 抽屉（封面、900×383 裁切框预览）；
             采纳后 insert_media + cover(from-image, write_back) → 头部封面缩略图刷新、Toast「封面已更新 · 900×383」
             +「打开备份」、盘上 frontmatter 与版本池备份为证；「在视觉编辑器打开」深链 #design?article=。
独立评审回归（C5 复审六条）：页签属性名不得撞素材库的来源芯片委托（先进素材库再进编辑器）；抽屉开着换文章后
  editor/article 的采纳都落**当前**文章；提示词复用实例要重读记录且不带 size/profile 覆盖记录；界面上清空的变量
  不得带旧值出网（共享面板自己的生成键也过缺值矩阵）；已采纳的会话禁用插图入口。
"""
from __future__ import annotations

import http.client
import json
import re
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")  # e2e 前置：无 playwright 时 skip 而非 error

from playwright.sync_api import expect  # noqa: E402

from musespiral.services import compose_service  # noqa: E402
from test_studio_imagegen_e2e import (  # noqa: E402  —— C4 夹具原样复用
    _FOCUS_RE,
    demo_root,
    e2e_server,
    fake_media,
    media_profile,
    page,
)

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """状态目录指向 tmp_path（预览/素材仓/jobs 全隔离）——C4 文件的同款 autouse 夹具必须跟着来：
    不隔离时同一张假图会跨用例 dedup 命中上一轮落库的素材（标题/集合都被旧行带跑）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))

REPLY = "<<<block kind:para>>>甲块：林远翻开账本。\n<<<block kind:para>>>乙块：窗外的雨停了。\n"


# ── 小工具 ──────────────────────────────────────────────────────────────


def _base(e2e_server) -> str:
    return f"http://127.0.0.1:{e2e_server.server_address[1]}"


def _post(e2e_server, path: str, body: dict) -> dict:
    conn = http.client.HTTPConnection("127.0.0.1", e2e_server.server_address[1], timeout=15)
    conn.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = json.loads(resp.read())
    conn.close()
    return data


def _get(e2e_server, path: str) -> dict:
    conn = http.client.HTTPConnection("127.0.0.1", e2e_server.server_address[1], timeout=15)
    conn.request("GET", path)
    resp = conn.getresponse()
    data = json.loads(resp.read())
    conn.close()
    return data


def _drawer(page):
    return page.locator("#mg-drawer")


def _gen_in(page, root: str, fake_media, prompt: str = "黄昏神社少女") -> None:
    """在共享面板里发一次生成并等结果（面板已装载、档案已就位）。"""
    page.fill(f"{root} textarea[data-mg='body']", prompt)
    page.click(f"{root} button[data-mg='gen']")
    fake_media["gates"]["gen"].set()
    expect(page.locator(f"{root} .mg-img")).to_be_visible(timeout=15000)


def _adopt(page, root: str):
    """点采纳键并抓 adopt_generated 的应答。"""
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        page.click(f"{root} button[data-mg='key']")
    return info.value.json()


# ── #material（前端设计 §5.1）─────────────────────────────────────────


def test_material_panel_is_shared_block_and_default_sort_is_recent(page, e2e_server) -> None:
    base = _base(e2e_server)
    with page.expect_response(lambda r: r.url.startswith(f"{base}/api/materials?") and "/search" not in r.url) as lst:
        page.goto(f"{base}/#material")
        expect(page.locator("#mat-list")).to_be_visible(timeout=10000)
    q = lst.value.url.split("?", 1)[1]
    assert "sort=recent" in q, q                      # 缺省=最新（C5：显式带 sort）
    assert page.locator("#mat-sort").input_value() == "recent"
    assert page.locator("#mat-sort option[value='score']").count() == 1, "「评分降序」仍在（旧语义可选）"
    # 「AI 生成」芯片在筛选条上（类型下拉旁，与灵感/低置信同款）
    chip = page.locator("#mat-aigen")
    expect(chip).to_be_visible()
    expect(chip).to_have_text("AI 生成")
    assert "is-active" not in (chip.get_attribute("class") or "")
    page.goto(f"{base}/#material")
    page.click("#mat-gen-btn")
    panel = page.locator("#gen-panel")
    expect(panel).to_be_visible(timeout=10000)
    assert "mg--inline" in (panel.get_attribute("class") or "")
    expect(panel.locator("[data-mg='ttl']")).to_have_text("生成图片")      # 内嵌形态不带上下文后缀
    for k in ("body", "size", "profile", "gen", "pick", "openp"):
        assert panel.locator(f"[data-mg='{k}']").count() == 1, k
    for gone in ("gen-prompt", "gen-profile", "gen-run", "gen-result", "gen-from-lib"):
        assert page.locator(f"#{gone}").count() == 0, f"旧面板 #{gone} 应已退役"
    # 就地选库是共享块的内嵌选择器，不再跳页
    with page.expect_response(lambda r: "/api/prompts?" in r.url):
        panel.locator("[data-mg='pick']").click()
    expect(panel.locator("[data-mg='pbox']")).to_be_visible()
    assert page.evaluate("location.hash").startswith("#material"), "「从提示词库选」不得再跳去 #prompts"
    # 「在提示词中心打开」的深链（无记录时隐藏；选一条后出现）
    expect(panel.locator("[data-mg='openp']")).to_be_hidden()


def test_material_adopt_keeps_panel_and_pins_new_row(page, e2e_server, fake_media, media_profile) -> None:
    base = _base(e2e_server)
    page.goto(f"{base}/#material")
    page.click("#mat-gen-btn")
    panel = page.locator("#gen-panel")
    expect(panel).to_be_visible(timeout=10000)
    page.evaluate("loadSettings()")
    expect(panel.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#gen-panel", fake_media)
    page.fill("#gen-panel input[data-mg='title']", "采纳后置顶的图")
    data = _adopt(page, "#gen-panel")
    mid = data["id"]
    # 抽屉不关、不清空
    expect(panel).to_be_visible()
    expect(panel.locator("textarea[data-mg='body']")).to_have_value("黄昏神社少女")
    expect(panel.locator("button[data-mg='key']")).to_have_text("再采纳一次")   # 采纳条是终点的上下文（设计 §四）
    # 列表顶部插入该行并高亮 2 秒（默认最新序下它本来就在顶部）
    row = page.locator(f"#mat-list [data-mid='{mid}']")
    expect(row).to_be_visible(timeout=10000)
    assert page.locator("#mat-list [data-mid]").first.get_attribute("data-mid") == mid
    expect(row).to_have_class("mat-row is-new")
    expect(page.locator("#mat-adopted")).to_contain_text("已存入《采纳后置顶的图》")
    expect(page.locator("#mat-adopted a")).to_have_attribute("href", f"#material?focus={mid}")
    page.wait_for_timeout(2300)
    assert "is-new" not in (row.get_attribute("class") or ""), "高亮 2 秒后撤"
    # 「AI 生成」芯片=**全库**来源筛：走服务端 source=ai_gen（复审三条②：不在已截断的客户端集合上筛）
    with page.expect_response(lambda r: r.url.startswith(f"{base}/api/materials?") and "/search" not in r.url) as req:
        page.click("#mat-aigen")
    qa = req.value.url.split("?", 1)[1]
    assert "source=ai_gen" in qa, qa
    assert "sort=recent" in qa, qa
    expect(page.locator("#mat-aigen")).to_have_class("chip is-active")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_be_visible()
    # 取消来源筛（左轨「全部」）也要回服务端：请求不再带 source（否则只剩客户端残留集）
    with page.expect_response(lambda r: r.url.startswith(f"{base}/api/materials?") and "/search" not in r.url) as req0:
        page.click("#coll-static button[data-msrc='']")
    q0 = req0.value.url.split("?", 1)[1]
    assert "source=" not in q0, q0
    expect(page.locator("#mat-aigen")).not_to_have_class("chip is-active")
    # 「查看」→ 定位高亮（该行在默认筛选下可见，不必清筛选）
    page.click("#mat-adopted a")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_have_class("mat-row is-new", timeout=10000)
    # 换一个把它挡在外面的筛选（收藏）再走 ?focus：清筛选、定位到它
    page.goto(f"{base}/#material?tab=starred")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_have_count(0, timeout=10000)
    page.goto(f"{base}/#material?tab=starred&focus={mid}")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_have_class("mat-row is-new", timeout=10000)


# ── #prompts（前端设计 §5.2）─────────────────────────────────────────


def _seed_prompt(e2e_server, title: str, body: str, slots: dict | None = None) -> str:
    """经真实端点存一条记录（id 由服务端生成，用返回值）。"""
    saved = _post(e2e_server, "/api/action/prompt_save", {
        "confirm": True, "title": title, "body": body, "negative": "", "tags": [], "notes": "",
        "slots": slots or {}, "params": {}, "kind": "image"})
    assert saved.get("id"), saved
    return saved["id"]


def test_prompts_slot_direct_link_opens_fill_form(page, e2e_server) -> None:
    """硬要求：#prompts?from=lib&gen=1&prompt_id=<id> 带参进入即展开填值表单。"""
    base = _base(e2e_server)
    _seed_prompt(e2e_server, "没有变量的那条", "一只白狐")
    pid = _seed_prompt(e2e_server, "带变量的那条", "一位{{主体}}，{{场景}}。日系二维动画插画。",
                       {"主体": {"label": "想画的人物"}, "场景": {"label": "背景与时间"}})
    plain = _seed_prompt(e2e_server, "无变量第二条", "一座雪山")
    page.goto(f"{base}/#prompts?from=lib&gen=1&prompt_id={pid}")
    expect(page.locator("#pm-list .pm-item.is-active")).to_be_visible(timeout=10000)
    # 直接选中该记录（编辑器停在这条），使用面板的填值表单就在眼前
    expect(page.locator("#pm-f-title")).to_have_value("带变量的那条")
    slots = page.locator("#pm-use-body [data-pvslot]")
    expect(slots).to_have_count(2)
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_focused()      # 焦点在第一个空槽
    assert page.evaluate("document.getElementById('pm-use').getBoundingClientRect().top") < 600
    expect(page.locator("#pm-gen")).to_be_visible()
    expect(page.locator("#pm-regen")).to_be_hidden()
    assert page.locator("#pm-pick").count() == 0, "跳页式挑选横幅已退役"
    # 不带 gen=1 的同义深链（共享块「在提示词中心打开 ↗」用的形态）同一落点
    page.goto(f"{base}/#prompts?from=lib&prompt_id={plain}")
    expect(page.locator("#pm-f-title")).to_have_value("无变量第二条", timeout=10000)
    expect(page.locator("#pm-use-body")).to_contain_text("这条没有变量，可以直接生成。")


def test_prompts_generate_goes_through_shared_block(page, e2e_server, fake_media, media_profile) -> None:
    base = _base(e2e_server)
    pid = _seed_prompt(e2e_server, "带变量的那条", "一位{{主体}}，{{场景}}。日系二维动画插画。",
                       {"主体": {"label": "想画的人物"}, "场景": {"label": "背景与时间"}})
    page.goto(f"{base}/#prompts?prompt_id={pid}")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_attached(timeout=10000)
    page.evaluate("loadSettings()")
    # 缺值：先按本面板的状态矩阵点名，不交接（共享面板不出场）
    page.click("#pm-gen")
    expect(page.locator("#pm-use-body .pm-err")).to_contain_text("缺少变量：想画的人物、背景与时间")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_have_attribute("aria-invalid", "true")
    assert page.locator("#mg-host, #pm-mg .mg").count() == 0
    page.fill("#pm-use-body [data-pvslot='主体']", "银发红瞳的巫女")
    page.fill("#pm-use-body [data-pvslot='场景']", "黄昏的神社")
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url) as gen:
        page.click("#pm-gen")
    body = gen.value.request.post_data_json
    assert body["prompt_id"] == pid and body["values"] == {"主体": "银发红瞳的巫女", "场景": "黄昏的神社"}, body
    assert body["confirm"] is True and "size" not in body and "profile" not in body, body
    assert fake_media["seen"]["gen"][0]["prompt"] == "一位银发红瞳的巫女，黄昏的神社。日系二维动画插画。", \
        "服务端按记录路径渲染（统计/溯源挂记录）"
    # 共享面板挂在使用面板下：参数区收起，只留生成键、结果区与采纳条
    host = page.locator("#pm-mg")
    expect(host).to_be_visible()
    expect(host.locator("textarea[data-mg='body']")).to_be_hidden()
    expect(host.locator("[data-mg='fold']")).to_be_hidden()
    fake_media["gates"]["gen"].set()
    expect(host.locator(".mg-img")).to_be_visible(timeout=15000)
    expect(page.locator("#pm-gen")).to_be_hidden()
    expect(page.locator("#pm-regen")).to_be_visible()
    expect(page.locator("#pm-regen")).to_have_text("再修一版")
    expect(page.locator("#pm-regen")).to_be_focused()
    expect(host.locator("input[data-mg='title']")).to_have_value("带变量的那条")     # 标题预填记录标题
    # 「再修一版」= 焦点进共享面板的修图指令框
    page.click("#pm-regen")
    expect(host.locator("input[data-mg='ins']")).to_be_focused()
    # 采纳：Toast「已存入素材库 · 《标题》」+「查看」；预览保留并标「已采纳」
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        host.locator("button[data-mg='key']").click()
    mid = info.value.json()["id"]
    expect(page.locator("#toast")).to_contain_text("已存入素材库 · 《带变量的那条》")
    expect(page.locator("#toast-action")).to_have_text("查看")
    expect(host.locator("[data-mg='done'] a")).to_have_attribute("href", _FOCUS_RE)
    expect(host.locator(".mg-img")).to_have_attribute("src", f"/api/materials/file?id={mid}&variant=full")
    expect(host.locator("button[data-mg='key']")).to_have_text("再采纳一次")
    # 用法页数字跟着动（onAdopt → 重拉记录）
    page.click("#pm-tb-use")
    expect(page.locator("#pm-tp-use")).to_contain_text("预览 1", timeout=10000)
    expect(page.locator("#pm-tp-use")).to_contain_text("采纳 1")
    # 「查看」直达素材库并定位到这条
    page.click("#toast-action")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_have_class("mat-row is-new", timeout=10000)


def test_prompts_reuse_rereads_record_and_never_overrides_size(page, e2e_server, fake_media, media_profile) -> None:
    """评审回归：关掉共享面板、改画幅保存后再点「生成预览」走复用——实例要重读记录；且提示词上下文的请求
    不带 size/profile（共享面板的参数区在提示词视图里收起，用户看不到也改不了，不得覆盖记录）。"""
    base = _base(e2e_server)
    pid = _seed_prompt(e2e_server, "带变量的那条", "一位{{主体}}。日系二维动画插画。",
                       {"主体": {"label": "想画的人物"}})
    page.goto(f"{base}/#prompts?prompt_id={pid}")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_attached(timeout=10000)
    page.evaluate("loadSettings()")
    page.fill("#pm-use-body [data-pvslot='主体']", "银发红瞳的巫女")
    reqs: list[dict] = []
    page.on("request", lambda r: reqs.append(r.post_data_json) if "/api/action/generate_image" in r.url else None)
    page.click("#pm-gen")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#pm-mg .mg-img")).to_be_visible(timeout=15000)
    assert reqs[-1].keys() >= {"prompt_id", "values", "confirm"} and "size" not in reqs[-1] and "profile" not in reqs[-1], reqs[-1]
    # 关掉共享面板 → 编辑器里把画幅改成 16:9 并保存（记录换版）
    page.click("#pm-mg [data-mg='close']")
    expect(page.locator("#pm-gen")).to_be_visible()
    page.click("#pm-ebody [data-pmsize='16:9']")
    page.click("#pm-f-save")
    expect(page.locator("#pm-f-size")).to_have_value("16:9", timeout=10000)
    expect(page.locator("#pm-f-dirty")).to_be_hidden(timeout=10000)
    # 再点「生成预览」= 复用实例：重读记录（隐藏的画幅下拉随记录变 16:9），请求仍不带 size/profile，
    # 传输层实际用的画幅=记录的 16:9（而不是首挂载时面板的 1:1）
    page.click("#pm-gen")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#pm-mg .mg-img")).to_be_visible(timeout=15000)
    expect(page.locator("#pm-mg [data-mg='done']")).to_be_hidden()
    assert "size" not in reqs[-1] and "profile" not in reqs[-1], reqs[-1]
    assert fake_media["seen"]["gen"][-1]["size"] == "1536x864", fake_media["seen"]["gen"][-1]
    assert page.locator("#pm-mg select[data-mg='size']").input_value() == "1536x864"


def test_prompts_cleared_slot_never_sends_stale_value(page, e2e_server, fake_media, media_profile) -> None:
    """评审回归：界面上把变量清空后点共享面板自己的「生成」——不出网，按本面板的缺值矩阵红框点名 + 焦点跳转。"""
    base = _base(e2e_server)
    pid = _seed_prompt(e2e_server, "带变量的那条", "一位{{主体}}，{{场景}}。",
                       {"主体": {"label": "想画的人物"}, "场景": {"label": "背景与时间"}})
    page.goto(f"{base}/#prompts?prompt_id={pid}")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_attached(timeout=10000)
    page.evaluate("loadSettings()")
    page.fill("#pm-use-body [data-pvslot='主体']", "银发红瞳的巫女")
    page.fill("#pm-use-body [data-pvslot='场景']", "黄昏的神社")
    page.click("#pm-gen")
    fake_media["gates"]["gen"].set()
    expect(page.locator("#pm-mg .mg-img")).to_be_visible(timeout=15000)
    n_gen = len(fake_media["seen"]["gen"])
    # 清空「主体」→ 点共享面板里可见的「生成」
    page.fill("#pm-use-body [data-pvslot='主体']", "")
    page.click("#pm-mg button[data-mg='gen']")
    expect(page.locator("#pm-use-body .pm-err")).to_contain_text("缺少变量：想画的人物")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_focused()
    page.wait_for_timeout(400)
    assert len(fake_media["seen"]["gen"]) == n_gen, "清空的变量不得带旧值出网（付费请求）"
    # 补回缺值后，共享面板的「生成」照常出网，且请求里是当前的值
    page.fill("#pm-use-body [data-pvslot='主体']", "白狐")
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url):
        page.click("#pm-mg button[data-mg='gen']")
    assert len(fake_media["seen"]["gen"]) == n_gen + 1
    assert "白狐" in fake_media["seen"]["gen"][-1]["prompt"] and "银发红瞳" not in fake_media["seen"]["gen"][-1]["prompt"]


# ── #compose（前端设计 §5.3）──────────────────────────────────────────


def _make_round(e2e_server, slug: str) -> None:
    assert _post(e2e_server, "/api/compose/new", {"slug": slug, "title": "插图测试", "confirm": True}).get("ok")
    job_id = _post(e2e_server, "/api/compose/generate", {"slug": slug, "confirm": True})["job_id"]
    for _ in range(200):
        job = _get(e2e_server, f"/api/jobs/{job_id}")
        if job.get("status") in ("done", "failed"):
            assert job["status"] == "done", job
            return
        time.sleep(0.05)
    raise AssertionError("job 轮询超时")


def test_compose_illustration_appends_to_selected_block(page, e2e_server, fake_media, media_profile, monkeypatch) -> None:
    base = _base(e2e_server)
    monkeypatch.setattr(compose_service, "_chat", lambda messages, **kwargs: REPLY)
    monkeypatch.setattr(compose_service, "_chat_stream", lambda messages, **kwargs: REPLY)
    _make_round(e2e_server, "illus")
    page.goto(f"{base}/#compose?s=illus")
    expect(page.locator("#cm-blocks [data-cm-block]")).to_have_count(2, timeout=10000)
    fold = page.locator("#cm-illus")
    expect(fold).to_be_visible()
    assert fold.evaluate("e => e.nextElementSibling.id") == "cm-visual", "插图折叠区紧挨在「视觉设计」上方"
    page.click("#cm-illus > summary")            # 与其它折叠区一样默认收起
    expect(page.locator("#cm-gen-btn")).to_be_visible()
    # 「当前选中区块」=最近点过的块（点块正文，别落在右侧操作行上）
    first = page.locator("#cm-blocks [data-cm-block='b1']")
    first.locator(".cm-block-body").click()
    assert "is-sel" in (first.get_attribute("class") or "")
    page.click("#cm-gen-btn")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 创作台")
    assert drawer.locator("select[data-mg='size']").input_value() == "1536x864", "预置 16:9"
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    expect(drawer.locator("button[data-mg='key']")).to_have_text("存入并插入正文")
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        drawer.locator("button[data-mg='key']").click()
    body = ins.value.request.post_data_json
    assert body["path"] == "illus.compose/draft.md", body            # 还没有正稿：落会话草稿所在目录
    rel = ins.value.json()["rel"]
    assert rel.startswith("illus.compose/media/") and rel.endswith(".png")
    # 图追加到选中块（b1）末尾，列表重绘并滚到那块；仍是草稿内容（没有落任何裁决）
    first = page.locator("#cm-blocks [data-cm-block='b1']")
    expect(first.locator("img")).to_have_attribute("src", f"/asset?path={rel.replace('/', '%2F')}")
    assert page.locator("#cm-blocks [data-cm-block='b2']").locator("img").count() == 0, "没选中时才落最后一块"
    expect(drawer).to_be_visible()
    # 「保留」：工作副本被插图改过 → 按改后采纳带文本落库（否则合并回原块、插图被静默丢掉）
    with page.expect_response(lambda r: "/api/compose/decide" in r.url) as dec_info:
        page.locator("#cm-blocks [data-cm-block='b1'] [data-cm-keep]").click()
    d = dec_info.value.request.post_data_json
    assert d["action"] == "adopt_edited" and d["text"].rstrip().endswith(f"![]({rel})"), d
    expect(page.locator("#cm-blocks [data-cm-block='b1']")).to_have_class(re.compile(r"st-adopt_edited"), timeout=10000)
    expect(page.locator("#cm-blocks [data-cm-block='b1']")).to_contain_text("改后采纳")
    # 再插一张但没点过任何块 → 最后一块。真实用户路径：整页重进会话（cmSel 自然为空），不白盒重置
    page.reload()
    expect(page.locator("#cm-blocks [data-cm-block]")).to_have_count(2, timeout=10000)
    assert page.evaluate("cmSel") == "", "整页重进后没有选中任何块"
    page.click("#cm-illus > summary")
    page.click("#cm-gen-btn")
    expect(_drawer(page)).to_be_visible(timeout=10000)
    page.evaluate("loadSettings()")
    _gen_in(page, "#mg-drawer", fake_media, "第二张")
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url):
        _drawer(page).locator("button[data-mg='key']").click()
    last = page.locator("#cm-blocks [data-cm-block]").last
    expect(last.locator("img")).to_have_count(1)
    assert last.get_attribute("data-cm-block") == "b2", "没点过任何块 → 落最后一块"


def test_compose_illustration_disabled_after_adopt(page, e2e_server, fake_media, media_profile, monkeypatch) -> None:
    """评审回归：已采纳入稿的会话插图进不了正稿（adopt 拒绝重跑）——入口随「再生成/采纳入稿」一起禁用；
    抽屉开着时会话被采纳，采纳后也不 insert_media（不留孤儿图），只提示。"""
    base = _base(e2e_server)
    monkeypatch.setattr(compose_service, "_chat", lambda messages, **kwargs: REPLY)
    monkeypatch.setattr(compose_service, "_chat_stream", lambda messages, **kwargs: REPLY)
    _make_round(e2e_server, "adop")
    page.goto(f"{base}/#compose?s=adop")
    expect(page.locator("#cm-blocks [data-cm-block]")).to_have_count(2, timeout=10000)
    assert not page.locator("#cm-gen-btn").is_disabled(), "创作中会话可插图"
    # 先裁决一块（采纳入稿要求本轮有裁决）
    page.locator("#cm-blocks [data-cm-block='b1'] [data-cm-keep]").click()
    expect(page.locator("#cm-blocks [data-cm-block='b1']")).to_have_class(re.compile(r"st-keep"), timeout=10000)
    # 抽屉先开着、出一张图（不采纳）
    page.click("#cm-illus > summary")
    page.click("#cm-gen-btn")
    page.evaluate("loadSettings()")
    drawer = _drawer(page)
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled(timeout=10000)
    _gen_in(page, "#mg-drawer", fake_media)
    # 采纳入稿（抽屉在右栏挡着右列按钮：先关抽屉）→ 入口随状态禁用
    page.click("#mg-drawer [data-mg='close']")
    expect(drawer).to_be_hidden()
    page.click("#cm-adopt-btn")
    page.click("#modal-confirm")
    expect(page.locator("#cm-gen-btn")).to_be_disabled(timeout=10000)
    assert page.locator("#cm-generate-btn").is_disabled()
    assert page.evaluate("state.csd.status") == "adopted"
    # 抽屉开着（复用实例，等同用户没关就走到了终态）：采纳键要按守卫拦下，不 insert_media
    page.evaluate("MG.mountDrawer({context:'compose',onAdopt:cmIllus})")
    expect(drawer).to_be_visible(timeout=10000)
    ins: list[dict] = []
    page.on("request", lambda r: ins.append(r.post_data_json) if "/api/action/insert_media" in r.url else None)
    drawer.locator("button[data-mg='key']").click()
    expect(page.locator("#toast")).to_contain_text("会话已采纳入稿，不能再插图", timeout=10000)
    page.wait_for_timeout(400)
    assert ins == [], "已采纳的会话不得再 insert_media"


# ── #editor（前端设计 §5.4）───────────────────────────────────────────


def _open_editor(page, e2e_server) -> str:
    page.goto(f"{_base(e2e_server)}/#article?path=01_quick_start.md")
    page.wait_for_selector(".ed-stack .CodeMirror", timeout=15000)
    return "01_quick_start.md"


def test_editor_generate_tab_shifts_editor_and_inserts_at_cursor(page, e2e_server, fake_media, media_profile) -> None:
    base = _base(e2e_server)
    # 先进一次素材库：material-core 的来源芯片委托挂在 document 上（此前用例没先进素材库所以没撞到）
    page.goto(f"{base}/#material")
    expect(page.locator("#mat-gen-btn")).to_be_visible(timeout=10000)
    path = _open_editor(page, e2e_server)
    view = page.locator("#view-article")
    pad0 = view.evaluate("e => getComputedStyle(e).paddingRight")
    page.locator("#ed-bar [data-edb='media']").click()
    ov = page.locator(".ed-med-ov")
    expect(ov).to_be_visible()
    tabs = ov.locator(".ed-med-tabs .chip")
    expect(tabs).to_have_text(["素材库", "生成图片"])
    # 属性名必须独有：data-msrc 会撞素材库的来源芯片委托（不校验取值 → 写 state.msrc=gen、地址栏被改成 #material?src=gen）
    assert ov.locator("[data-msrc], [data-mtab]").count() == 0, "编辑器页签不得复用素材库的 data-msrc/data-mtab"
    expect(tabs.first).to_have_attribute("data-edmsrc", "lib")
    expect(tabs.last).to_have_attribute("data-edmsrc", "gen")
    # 切到「生成图片」= 抽屉；媒体弹层收起；编辑器右侧让出 380px（不遮挡）
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    expect(ov).to_have_count(0)
    assert page.evaluate("location.hash") == f"#article?path={path}", "页签不得改地址栏"
    assert page.evaluate("state.msrc") == "" and page.evaluate("state.mtab") == "all", "页签不得碰素材库的筛选状态"
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 编辑器")
    assert drawer.locator("select[data-mg='size']").input_value() == "1536x864", "预置 16:9"
    assert "ed-mg-open" in (view.get_attribute("class") or "")
    assert float(view.evaluate("e => getComputedStyle(e).paddingRight").replace("px", "")) == 396.0, pad0
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    expect(drawer.locator("button[data-mg='key']")).to_have_text("存入并插入正文")
    # 光标落在第 2 行行首
    page.evaluate("window.__mdpubEditor.cm.setCursor({line:2,ch:0})")
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        drawer.locator("button[data-mg='key']").click()
    body = ins.value.request.post_data_json
    assert body["path"] == path, body                                   # insert_media 的 path=当前文章
    rel = ins.value.json()["rel"]
    assert rel.startswith("media/") and rel.endswith(".png")
    md = page.evaluate("window.__mdpubEditor.cm.getValue()")
    assert f"![]({rel})" in md, "与 edImgMd(rel) 同一路径插到光标处"
    expect(drawer).to_be_visible()                                      # 面板不关不清空
    # ✕ 关闭 → 让位复原（onClose）
    drawer.locator("[data-mg='close']").click()
    assert drawer.is_hidden()
    assert "ed-mg-open" not in (view.get_attribute("class") or "")
    assert view.evaluate("e => getComputedStyle(e).paddingRight") == pad0
    # 切视图被收走时同样复原（真实路径：showView → closeOverlays → closeDlg 的 _mgHide 钩子）
    page.locator("#ed-bar [data-edb='media']").click()
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    expect(_drawer(page)).to_be_visible(timeout=10000)
    assert "ed-mg-open" in (view.get_attribute("class") or "")
    page.evaluate("location.hash='#publish'")
    page.wait_for_timeout(300)
    assert "ed-mg-open" not in (view.get_attribute("class") or "")


def test_editor_drawer_open_then_switch_article_inserts_into_current(page, e2e_server, fake_media, media_profile) -> None:
    """评审回归：抽屉开着时换文章（⌘K 面板只改 hash、不触发 closeOverlays）——采纳那一刻必须用**当前**文章路径，
    图落当前文章的 media/、插进当前文章正文（不落旧文章目录形成断链）。"""
    base = _base(e2e_server)
    _open_editor(page, e2e_server)
    page.locator("#ed-bar [data-edb='media']").click()
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    # 抽屉还开着时换到另一篇（⌘K 命令面板只改 hash）
    page.evaluate("location.hash='#article?path=02_linkfoot_missing.md'")
    page.wait_for_function("() => (window.__mdpubEditor && window.__mdpubEditor.article) === '02_linkfoot_missing.md'", timeout=10000)
    expect(drawer).to_be_visible()
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        drawer.locator("button[data-mg='key']").click()
    body = ins.value.request.post_data_json
    assert body["path"] == "02_linkfoot_missing.md", body
    rel = ins.value.json()["rel"]
    assert rel.startswith("02_linkfoot_missing.md/media/") or rel.startswith("media/"), rel
    md = page.evaluate("window.__mdpubEditor.cm.getValue()")
    assert f"![]({rel})" in md, "插到当前文章的正文里"


# ── #article（前端设计 §5.5/§5.6）──────────────────────────────────────


def test_article_cover_buttons_and_cover_flow(page, e2e_server, fake_media, media_profile, demo_root: Path) -> None:
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path=01_quick_start.md&tab=actions")
    panel = page.locator("#panel-actions")
    expect(panel).to_be_visible(timeout=10000)
    # 两按钮由共享产物注入在操作面板顶部（article.html.js 不动）
    assert panel.locator(".action-group").first.locator("#art-cover-btn").count() == 1
    expect(panel.locator("#art-cover-btn")).to_have_text("生成封面")
    design = panel.locator("#art-design-btn")
    expect(design).to_have_text("在视觉编辑器打开")
    expect(design).to_have_attribute("href", "#design?article=01_quick_start.md")
    html_js = (Path(__file__).resolve().parents[2] / "musespiral" / "studio" / "assets" / "views" / "article.html.js").read_text("utf-8")
    assert "art-cover-btn" not in html_js and "art-design-btn" not in html_js, "两按钮不进 article.html.js（共享产物注入）"
    # 头部封面缩略图（frontmatter cover: cover.png）
    thumb = page.locator("#detail-cover")
    expect(thumb).to_be_visible()
    src0 = thumb.get_attribute("src")
    assert "cover.png" in src0
    page.click("#art-cover-btn")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 封面")
    expect(drawer.locator("[data-mg='ctx']")).to_contain_text("公众号封面 900×383（2.35:1）")
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    # 结果图上叠 900×383 中心裁切框预览 + 裁切说明（竖图→主体偏上会被裁掉的提示）
    expect(drawer.locator(".mg-crop")).to_be_attached()
    expect(drawer.locator("[data-mg='cnote']")).to_contain_text("公众号封面 900×383（2.35:1） · 从竖图中心裁切")
    expect(drawer.locator("[data-mg='cnote']")).to_contain_text("主体偏上会被裁掉，可先修一版")
    expect(drawer.locator("button[data-mg='key']")).to_have_text("存入并设为封面")
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        with page.expect_response(lambda r: "/api/action/cover" in r.url) as cov:
            drawer.locator("button[data-mg='key']").click()
    ib = ins.value.request.post_data_json
    assert set(ib) == {"id", "path", "confirm"} and ib["path"] == "01_quick_start.md" and ib["confirm"] is True, ib
    cb = cov.value.request.post_data_json
    assert cb["route"] == "from-image" and cb["write_back"] is True and cb["path"] == "01_quick_start.md", cb
    assert cov.value.json()["cover"] == "cover.png"
    # Toast「封面已更新 · 900×383」+「打开备份」；头部缩略图刷新（换了带时间戳的新 src）
    expect(page.locator("#toast")).to_contain_text("封面已更新 · 900×383")
    expect(page.locator("#toast-action")).to_have_text("打开备份")
    expect(thumb).to_have_attribute("src", f"{src0.split('&t=')[0]}&t={page.evaluate('window.__mdpubArtApply.bust')}")
    # 盘上为证：frontmatter 仍是 cover: cover.png 且被重写（版本池多了一份备份）、封面文件 900×383
    from PIL import Image
    art = demo_root / "01_quick_start.md"
    assert "cover: cover.png" in art.read_text("utf-8").split("---", 2)[1]
    baks = sorted(art.parent.glob("01_quick_start.md.bak.*"))
    assert baks, "write_back 前旧稿入版本池"
    with Image.open(demo_root / "cover.png") as im:
        assert im.size == (900, 383)
    # 「打开备份」→ 版本历史页签
    page.click("#toast-action")
    expect(page.locator("#panel-versions")).to_be_visible()
    # 「在视觉编辑器打开」深链
    page.goto(f"{base}/#article?path=01_quick_start.md&tab=actions")
    page.click("#art-design-btn")
    page.wait_for_function("location.hash==='#design?article=01_quick_start.md'", timeout=10000)


def test_article_cover_drawer_open_then_switch_article_writes_current(page, e2e_server, fake_media, media_profile, demo_root: Path) -> None:
    """评审回归：封面抽屉开着时换文章——采纳那一刻必须用**当前**文章路径（不能写回已离开的那一篇，
    也不能把页面详情切回去）。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path=01_quick_start.md&tab=actions")
    expect(page.locator("#art-cover-btn")).to_be_visible(timeout=10000)
    page.click("#art-cover-btn")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    # 换到另一篇（抽屉还开着）
    page.evaluate("location.hash='#article?path=02_linkfoot_missing.md&tab=actions'")
    page.wait_for_function("() => document.getElementById('detail-title') && document.getElementById('detail-title').textContent.indexOf('演示') >= 0", timeout=10000)
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        with page.expect_response(lambda r: "/api/action/cover" in r.url) as cov:
            drawer.locator("button[data-mg='key']").click()
    assert ins.value.request.post_data_json["path"] == "02_linkfoot_missing.md", ins.value.request.post_data_json
    assert cov.value.request.post_data_json["path"] == "02_linkfoot_missing.md", cov.value.request.post_data_json
    # 盘上：被写回的是当前那篇，旧篇的 frontmatter 未被这次操作改动
    assert "cover: cover.png" in (demo_root / "02_linkfoot_missing.md").read_text("utf-8")
    expect(page.locator("#toast")).to_contain_text("封面已更新 · 900×383")


# ── 闭环收口验收（2026-12-02）：竖条态的真调用点 / 媒体页签激活态 ─────────────────────


def test_editor_drawer_slim_while_dirty_and_tab_active_state(page, e2e_server, fake_media, media_profile) -> None:
    """验收（设计 §2.3 竖条态 + C5 评审 ⑮）：正文有未保存修改（真实键入）时抽屉收成 72px 竖条、点竖条才展开；
    正文干净时正常展开。媒体页签的激活态跟着点击切换（此前恒停在「素材库」）；抽屉开着时弹层重开，激活页签
    是「生成图片」。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#material")
    expect(page.locator("#mat-gen-btn")).to_be_visible(timeout=10000)
    _open_editor(page, e2e_server)
    assert page.evaluate("state.saveSt") == "saved"
    page.evaluate("window.__mdpubEditor.cm.focus()")
    page.keyboard.type("探针")                                   # 真实键入 → 未保存修改
    expect(page.locator("#ed-saved")).to_have_text("有未保存修改")
    page.locator("#ed-bar [data-edb='media']").click()
    tabs = page.locator(".ed-med-tabs .chip")
    assert tabs.evaluate_all("els => els.map(e => [e.classList.contains('is-active'), e.getAttribute('aria-selected')])") \
        == [[True, "true"], [False, "false"]], "弹层初开：「素材库」激活"
    # 弹层在点「生成图片」后即被收走：先留住页签节点，再核对点击后它们身上的激活态
    page.evaluate("window.__edTabs = [...document.querySelectorAll('.ed-med-tabs [data-edmsrc]')]")
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    assert page.evaluate("window.__edTabs.map(b => [b.getAttribute('data-edmsrc'), b.classList.contains('is-active'),"
                         " b.getAttribute('aria-selected')])") == [["lib", False, "false"], ["gen", True, "true"]], \
        "切到「生成图片」= 该页签激活（素材库页签熄灭）"
    # 正文有未保存修改 → 竖条态（72px）；点竖条 → 展开
    expect(drawer).to_have_class(re.compile(r"\bmg--slim\b"))
    slim = drawer.locator(".mg-slimbar")
    expect(slim).to_be_visible()
    assert abs(drawer.evaluate("e => e.getBoundingClientRect().width") - 72) <= 1, "竖条宽 72px"
    expect(drawer.locator("[data-mg='ttl']")).to_be_hidden()
    slim.click()
    expect(drawer).not_to_have_class(re.compile(r"\bmg--slim\b"))
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 编辑器")
    # 抽屉开着时弹层重开：激活页签是「生成图片」；点回「素材库」即切换（抽屉不关）
    page.locator("#ed-bar [data-edb='media']").click()
    expect(page.locator(".ed-med-ov")).to_be_visible()
    tabs = page.locator(".ed-med-tabs .chip")
    assert tabs.evaluate_all("els => els.map(e => [e.getAttribute('data-edmsrc'), e.classList.contains('is-active'),"
                             " e.getAttribute('aria-selected')])") == [["lib", False, "false"], ["gen", True, "true"]], \
        "生成抽屉开着：弹层重开时激活页签跟着是「生成图片」"
    tabs.first.click()
    assert tabs.evaluate_all("els => els.map(e => [e.classList.contains('is-active'), e.getAttribute('aria-selected')])") \
        == [[True, "true"], [False, "false"]]
    expect(drawer).to_be_visible()
    page.locator(".ed-med-ov [data-mx]").click()
    expect(page.locator(".ed-med-ov")).to_have_count(0)
    # 对照：正文干净（整页重进）→ 抽屉正常展开
    page.reload()
    page.wait_for_selector(".ed-stack .CodeMirror", timeout=15000)
    page.locator("#ed-bar [data-edb='media']").click()
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    expect(_drawer(page)).to_be_visible(timeout=10000)
    assert "mg--slim" not in (_drawer(page).get_attribute("class") or ""), "正文干净 → 正常展开"


def test_compose_drawer_slim_while_block_editing(page, e2e_server, fake_media, media_profile, monkeypatch) -> None:
    """验收（设计 §2.3）：创作台有区块在编辑（块内编辑框开着）时「生成图片」抽屉收成竖条，不遮挡编辑框；
    没在编辑时正常展开。"""
    base = _base(e2e_server)
    monkeypatch.setattr(compose_service, "_chat", lambda messages, **kwargs: REPLY)
    monkeypatch.setattr(compose_service, "_chat_stream", lambda messages, **kwargs: REPLY)
    _make_round(e2e_server, "slimc")
    page.goto(f"{base}/#compose?s=slimc")
    expect(page.locator("#cm-blocks [data-cm-block]")).to_have_count(2, timeout=10000)
    page.click("#cm-illus > summary")
    page.click("#cm-gen-btn")
    drawer = _drawer(page)
    expect(drawer).to_be_visible(timeout=10000)
    assert "mg--slim" not in (drawer.get_attribute("class") or ""), "没在编辑区块 → 正常展开"
    page.click("#mg-drawer [data-mg='close']")
    expect(drawer).to_be_hidden()
    page.locator("#cm-blocks [data-cm-block='b1'] [data-cm-edit]").click()
    expect(page.locator("#cm-blocks .cm-edit-area")).to_be_visible()
    page.click("#cm-gen-btn")
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer).to_have_class(re.compile(r"\bmg--slim\b"))
    expect(drawer.locator(".mg-slimbar")).to_be_visible()
    expect(page.locator("#cm-blocks .cm-edit-area")).to_be_editable()
    drawer.locator(".mg-slimbar").click()
    expect(drawer).not_to_have_class(re.compile(r"\bmg--slim\b"))
