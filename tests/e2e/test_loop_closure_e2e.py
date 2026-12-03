"""闭环收口 C1–C6 真浏览器全流程走查（正典：`docs/项目方案/musespiral/musespiral-闭环收口-{功能与后端,前端}设计-2026-12-01.md`）。

这是**验收走查件**，不是某一批的自证件：八个场景各一条用例，逐条按设计文档的
状态矩阵与调用点走真实交互链（studio.make_server 起真服务器 + 隔离 MUSESPIRAL_HOME +
真 chromium 驱动 studio/ui.html），把「设计写的」与「真跑出来的」对一遍。发现的缺陷
不在本文件里修（留给实现员），只如实让用例红。

写法照 tests/e2e/test_studio_e2e.py：夹具（demo_root / e2e_server / page / fake_media /
media_profile）从 C4 文件原样复用，不另抄一份。**传输层一律进程内 monkeypatch**
（media_gen_service._generate_image / _edit_image → 假 PNG），零真实出网、零付费调用
（C2 批的事故：临时脚本漏传 opener 真出网被 401 拒——这里连请求都不发）。

八场景（每场景一条用例）：
  ① #material          生成面板两态 → 版本条出现并切换 → 采纳条（标题/集合/标签/启用）提交 →
                        列表顶部出现该行并高亮；「AI 生成」芯片与排序切换。
  ② #prompts           带 #prompts?from=lib&gen=1&prompt_id=<id> 进入即选中并展开填值表单 →
                        生成 → 采纳 Toast「查看」+ 预览保留标「已采纳」。
  ③ #compose           「插图」折叠区 → 抽屉 → 生成 → 采纳并插入到当前选中区块末尾（列表刷新）。
  ④ #editor            媒体选择器页签切「生成图片」→ 抽屉打开且编辑器让出 380px、关闭复原 →
                        采纳并插入到光标处。
  ⑤ #article           两个新按钮 → 「生成封面」抽屉 + 900×383 裁切框预览 → 设为封面后缩略图刷新。
  ⑥ 应用改写           打开模态 → 切范围（仅本条只对 quality_fix 可用）→ 确认应用 → 正文更新、
                        横幅出现且不自动消失 → 「知道了」消失 → 「打开备份」进版本池。
  ⑦ 失败态             传输层抛错时面板给可读错误且不丢输入；空态文案。
  ⑧ 暗色主题           面板与模态不破版（无文字重叠、按钮可见）。
"""
from __future__ import annotations

import http.client
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright")  # e2e 前置：无 playwright 时 skip 而非 error

from playwright.sync_api import expect  # noqa: E402

from test_studio_imagegen_e2e import (  # noqa: E402,F401  —— C4 夹具原样复用
    _FOCUS_RE,
    demo_root,
    e2e_server,
    fake_media,
    media_profile,
    page,
)

pytestmark = pytest.mark.e2e

ARTICLE = "01_quick_start.md"
# 质量环产物相对原文改一处（按条修复：只动这条 bullet）——选段应用据此有唯一命中
OLD_BULLET = "- 详情视图：检查页逐条 PASS"
NEW_BULLET = "- 详情视图：检查页逐条 PASS（含渲染与格式检查）"
REPLY = "<<<block kind:para>>>甲块：林远翻开账本。\n<<<block kind:para>>>乙块：窗外的雨停了。\n"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """状态目录指向 tmp_path（预览/素材仓/jobs 全隔离）——C4 文件的同款 autouse 夹具必须跟着来。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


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


def _in(sel: str, tail: str) -> str:
    return f"{sel} {tail}"


# 破版判据（场景⑧）：可见元素两两不相交（祖先/后代不算）。绝对定位（如封面裁切框，
# aria-hidden 且纯视觉）与不可见元素都排除——它们与内容重叠是设计意图。
_OVERLAP_JS = """(sel) => {
  const root = document.querySelector(sel);
  if (!root) return {error: 'no-root', count: 0, bad: []};
  const all = Array.from(root.querySelectorAll(
    'button,a[href],input,select,textarea,label,p,b,small,.field,.action-hint,.badge'));
  const vis = all.filter(e => {
    if (e.getAttribute('aria-hidden') === 'true') return false;
    const cs = getComputedStyle(e);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    if (cs.position === 'absolute' || cs.position === 'fixed') return false;
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  });
  const desc = e => {
    const c = (e.className && String(e.className).trim().split(/\\s+/)[0]) || '';
    return e.tagName.toLowerCase() + (c ? '.' + c : '') + (e.id ? '#' + e.id : '');
  };
  const bad = [];
  for (let i = 0; i < vis.length; i++) {
    for (let j = i + 1; j < vis.length; j++) {
      const a = vis[i], b = vis[j];
      if (a.contains(b) || b.contains(a)) continue;
      const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
      const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
      const h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (w > 2 && h > 2) bad.push(desc(a) + ' ∩ ' + desc(b));
    }
  }
  return {error: null, count: vis.length, bad: bad.slice(0, 12)};
}"""


def _gen_in(page, root: str, fake_media, prompt: str = "黄昏神社少女") -> None:
    """在共享面板里发一次生成并等结果。"""
    page.fill(_in(root, "textarea[data-mg='body']"), prompt)
    page.click(_in(root, "button[data-mg='gen']"))
    fake_media["gates"]["gen"].set()
    expect(page.locator(_in(root, ".mg-img"))).to_be_visible(timeout=15000)


def _seed_prompt(e2e_server, title: str, body: str, slots: dict | None = None) -> str:
    saved = _post(e2e_server, "/api/action/prompt_save", {
        "confirm": True, "title": title, "body": body, "negative": "", "tags": [], "notes": "",
        "slots": slots or {}, "params": {}, "kind": "image"})
    assert saved.get("id"), saved
    return saved["id"]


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


# ── 场景①：#material 生成面板全链（前端设计 §3/§4/§5.1；后端设计 §3）────────


def test_material_generate_strip_adopt_list_and_source_sort(page, e2e_server, fake_media, media_profile) -> None:
    """素材库：两态 → 版本条出现并切换 → 采纳条（标题/集合/标签/启用）提交 → 列表顶部
    出现该行并高亮 →「AI 生成」芯片与排序切换都走服务端。"""
    base = _base(e2e_server)
    created = page.request.post(
        f"{base}/api/materials/collections",
        data={"action": "create", "name": "走查集合", "color": "jade", "confirm": True},
        headers={"Content-Type": "application/json"},
    )
    assert created.status == 200, created.text()
    coll_id = created.json()["collection"]["id"]

    page.goto(f"{base}/#material")
    expect(page.locator("#mat-list")).to_be_visible(timeout=10000)
    page.click("#mat-gen-btn")
    panel = page.locator("#gen-panel")
    expect(panel).to_be_visible(timeout=10000)
    assert "mg--inline" in (panel.get_attribute("class") or ""), "素材库的生成面板是内嵌形态"
    page.evaluate("loadSettings()")   # 档案已就位（media_profile 夹具）
    expect(panel.locator("button[data-mg='gen']")).to_be_enabled()

    # 生成两态：生成中骨架 → 有结果主图
    page.fill(_in("#gen-panel", "textarea[data-mg='body']"), "黄昏神社少女")
    page.click(_in("#gen-panel", "button[data-mg='gen']"))
    expect(panel.locator("[data-mg='stage'] .mg-skel")).to_be_visible()
    expect(panel.locator("[data-mg='stage']")).to_contain_text("正在生成")
    fake_media["gates"]["gen"].set()
    expect(panel.locator(".mg-img")).to_be_visible(timeout=15000)
    expect(panel.locator(".mg-img")).to_have_attribute("alt", "黄昏神社少女")

    # 版本条：单节点不显示 → 修一版 → 两个节点，可切换
    expect(panel.locator("[data-mg='strip']")).to_contain_text("还没有修过")
    page.fill(_in("#gen-panel", "input[data-mg='ins']"), "把背景换成暖色调极简桌面")
    page.click(_in("#gen-panel", "button[data-mg='edit']"))
    expect(panel.locator(".mg-busy")).to_contain_text("正在修图")
    fake_media["gates"]["edit"].set()
    nodes = panel.locator(".mg-node")
    expect(nodes).to_have_count(2, timeout=15000)
    expect(panel.locator(".mg-nodes")).to_have_attribute("role", "radiogroup")
    expect(nodes.nth(1)).to_have_attribute("aria-checked", "true")
    src_v2 = panel.locator(".mg-img").get_attribute("src")
    nodes.nth(0).click()
    expect(nodes.nth(0)).to_have_attribute("aria-checked", "true")
    assert panel.locator(".mg-img").get_attribute("src") != src_v2, "点节点要切到该版（主图随之更新）"

    # 采纳条：集合（既有）+ 标签 + 启用 + 标题 → 提交
    panel.locator("select[data-mg='coll']").select_option(coll_id)
    page.fill(_in("#gen-panel", "input[data-mg='tagin']"), "动漫")
    page.press(_in("#gen-panel", "input[data-mg='tagin']"), "Enter")
    expect(panel.locator(".mg-tag")).to_have_count(1)
    assert panel.locator("input[data-mg='on']").is_checked(), "启用默认勾上"
    page.fill(_in("#gen-panel", "input[data-mg='title']"), "走查素材甲")
    expect(panel.locator("button[data-mg='key']")).to_have_text("存入素材库")
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        page.click(_in("#gen-panel", "button[data-mg='key']"))
    body = info.value.request.post_data_json
    data = info.value.json()
    assert body["collection_id"] == coll_id and body["tags"] == ["动漫"] and body["enabled"] is True, body
    assert data["ok"] is True and data["id"], data
    mid = data["id"]

    # 抽屉不关不清空 + 列表顶部出现该行并高亮 2 秒 + 副标题下「已存入《标题》· 查看」
    expect(panel).to_be_visible()
    expect(panel.locator("button[data-mg='key']")).to_have_text("再采纳一次")   # 验收修正：采纳条是终点的上下文里主按钮变「再采纳一次」（设计 §四）
    expect(panel.locator("textarea[data-mg='body']")).to_have_value("黄昏神社少女")
    row = page.locator(f"#mat-list [data-mid='{mid}']")
    expect(row).to_be_visible(timeout=10000)
    assert page.locator("#mat-list [data-mid]").first.get_attribute("data-mid") == mid, "默认最新序下新行在顶部"
    expect(row).to_have_class("mat-row is-new")
    expect(page.locator("#mat-adopted")).to_contain_text("已存入《走查素材甲》")
    expect(page.locator("#mat-adopted a")).to_have_attribute("href", f"#material?focus={mid}")

    # 「AI 生成」芯片=服务端来源筛；排序切换走服务端 sort
    with page.expect_response(lambda r: r.url.startswith(f"{base}/api/materials?") and "/search" not in r.url) as req:
        page.click("#mat-aigen")
    assert "source=ai_gen" in req.value.url.split("?", 1)[1]
    expect(page.locator("#mat-aigen")).to_have_class("chip is-active")
    with page.expect_response(lambda r: r.url.startswith(f"{base}/api/materials?") and "/search" not in r.url) as req2:
        page.select_option("#mat-sort", "score")
    assert "sort=score" in req2.value.url.split("?", 1)[1]


# ── 场景②：#prompts 槽位直达与采纳反馈（前端设计 §5.2；后端设计 §4）────────────


def test_prompts_slot_direct_link_generate_and_adopt_marks_adopted(page, e2e_server, fake_media, media_profile) -> None:
    """带 #prompts?from=lib&gen=1&prompt_id=<id> 进入即选中该记录并展开填值表单；生成 → 采纳
    成功 Toast 带「查看」且预览保留、节点标「已采纳」。"""
    base = _base(e2e_server)
    pid = _seed_prompt(e2e_server, "带变量的那条", "一位{{主体}}，{{场景}}。日系二维动画插画。",
                       {"主体": {"label": "想画的人物"}, "场景": {"label": "背景与时间"}})
    page.goto(f"{base}/#prompts?from=lib&gen=1&prompt_id={pid}")
    expect(page.locator("#pm-list .pm-item.is-active")).to_be_visible(timeout=10000)
    expect(page.locator("#pm-f-title")).to_have_value("带变量的那条")
    expect(page.locator("#pm-use-body [data-pvslot]")).to_have_count(2)
    expect(page.locator("#pm-use-body [data-pvslot='主体']")).to_be_focused()
    page.evaluate("loadSettings()")

    # 缺值先点名，不交接（共享面板不出场）
    page.click("#pm-gen")
    expect(page.locator("#pm-use-body .pm-err")).to_contain_text("缺少变量：想画的人物、背景与时间")
    page.fill("#pm-use-body [data-pvslot='主体']", "银发红瞳的巫女")
    page.fill("#pm-use-body [data-pvslot='场景']", "黄昏的神社")
    with page.expect_response(lambda r: "/api/action/generate_image" in r.url) as gen:
        page.click("#pm-gen")
    req = gen.value.request.post_data_json
    assert req["prompt_id"] == pid and req["values"] == {"主体": "银发红瞳的巫女", "场景": "黄昏的神社"}, req
    fake_media["gates"]["gen"].set()
    host = page.locator("#pm-mg")
    expect(host.locator(".mg-img")).to_be_visible(timeout=15000)
    expect(page.locator("#pm-gen")).to_be_hidden()
    expect(page.locator("#pm-regen")).to_be_visible()

    # 修一版（两节点），再从 v2 采纳 → 采纳节点在版本条里标「已采纳」
    page.fill(_in("#pm-mg", "input[data-mg='ins']"), "把背景换成暖色调极简桌面")
    page.click(_in("#pm-mg", "button[data-mg='edit']"))
    fake_media["gates"]["edit"].set()
    expect(host.locator(".mg-node")).to_have_count(2, timeout=15000)
    with page.expect_response(lambda r: "/api/action/adopt_generated" in r.url) as info:
        host.locator("button[data-mg='key']").click()
    mid = info.value.json()["id"]
    expect(page.locator("#toast")).to_contain_text("已存入素材库 · 《带变量的那条》")
    expect(page.locator("#toast-action")).to_have_text("查看")
    expect(host.locator("button[data-mg='key']")).to_have_text("再采纳一次")   # 验收修正：同上（设计 §四）
    expect(host.locator("[data-mg='done'] a")).to_have_attribute("href", _FOCUS_RE)
    expect(host.locator(".mg-badge", has_text="已采纳")).to_have_count(1)   # 预览保留并标「已采纳」
    expect(host).to_be_visible()                                            # 面板实例仍在（未清空）
    expect(host.locator(".mg-img")).to_be_visible()
    # 「查看」直达素材库并定位到这条
    page.click("#toast-action")
    expect(page.locator(f"#mat-list [data-mid='{mid}']")).to_have_class("mat-row is-new", timeout=10000)


# ── 场景③：#compose 插图（前端设计 §5.3；后端设计 §5.1）────────────────────


def test_compose_illustration_drawer_inserts_into_selected_block(page, e2e_server, fake_media, media_profile, monkeypatch) -> None:
    """「插图」折叠区 → 抽屉（预置 16:9）→ 生成 → 采纳并插入到当前选中区块末尾（列表刷新）。"""
    base = _base(e2e_server)
    from musespiral.services import compose_service
    monkeypatch.setattr(compose_service, "_chat", lambda messages, **kwargs: REPLY)
    monkeypatch.setattr(compose_service, "_chat_stream", lambda messages, **kwargs: REPLY)
    _make_round(e2e_server, "illus")
    page.goto(f"{base}/#compose?s=illus")
    expect(page.locator("#cm-blocks [data-cm-block]")).to_have_count(2, timeout=10000)

    fold = page.locator("#cm-illus")
    expect(fold).to_be_visible()
    assert fold.evaluate("e => e.nextElementSibling.id") == "cm-visual", "「插图」折叠区紧挨「视觉设计」上方"
    page.click("#cm-illus > summary")
    expect(page.locator("#cm-gen-btn")).to_be_visible()
    # 选中 b1（点块正文，不落在右侧操作行）
    first = page.locator("#cm-blocks [data-cm-block='b1']")
    first.locator(".cm-block-body").click()
    assert "is-sel" in (first.get_attribute("class") or "")

    page.click("#cm-gen-btn")
    drawer = page.locator("#mg-drawer")
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 创作台")
    assert drawer.locator("select[data-mg='size']").input_value() == "1536x864", "预置 16:9"
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    expect(drawer.locator("button[data-mg='key']")).to_have_text("存入并插入正文")

    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        drawer.locator("button[data-mg='key']").click()
    rel = ins.value.json()["rel"]
    expect(drawer).to_be_visible()   # 采纳后面板不关
    # 图追加到选中块（b1）末尾，区块列表重绘（b2 不受影响）
    first = page.locator("#cm-blocks [data-cm-block='b1']")
    expect(first.locator("img")).to_have_attribute("src", f"/asset?path={rel.replace('/', '%2F')}")
    assert page.locator("#cm-blocks [data-cm-block='b2']").locator("img").count() == 0


# ── 场景④：#editor 生成图片抽屉（前端设计 §5.4）──────────────────────────


def test_editor_generate_tab_drawer_yields_width_and_inserts_at_cursor(page, e2e_server, fake_media, media_profile) -> None:
    """媒体选择器切「生成图片」→ 抽屉打开且编辑器让出 380px、关闭复原 → 采纳并插入光标处。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#material")   # 先进素材库：material-core 的来源芯片委托挂在 document 上
    expect(page.locator("#mat-gen-btn")).to_be_visible(timeout=10000)
    path = ARTICLE
    page.goto(f"{base}/#article?path={path}")
    page.wait_for_selector(".ed-stack .CodeMirror", timeout=15000)
    view = page.locator("#view-article")
    pad0 = float(view.evaluate("e => getComputedStyle(e).paddingRight").replace("px", ""))

    page.locator("#ed-bar [data-edb='media']").click()
    ov = page.locator(".ed-med-ov")
    expect(ov).to_be_visible()
    tabs = ov.locator(".ed-med-tabs .chip")
    expect(tabs).to_have_text(["素材库", "生成图片"])
    page.click(".ed-med-tabs [data-edmsrc='gen']")
    expect(ov).to_have_count(0)                       # 媒体弹层收起
    assert page.evaluate("location.hash") == f"#article?path={path}", "页签不得改地址栏"
    drawer = page.locator("#mg-drawer")
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 编辑器")
    # 编辑器让出宽度（380px 抽屉 + 16px 边距，editor.css #view-article.ed-mg-open）
    assert "ed-mg-open" in (view.get_attribute("class") or "")
    open_pad = float(view.evaluate("e => getComputedStyle(e).paddingRight").replace("px", ""))
    assert open_pad == 396.0 and open_pad > pad0, (pad0, open_pad)
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)

    page.evaluate("window.__mdpubEditor.cm.setCursor({line:2,ch:0})")
    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        drawer.locator("button[data-mg='key']").click()
    assert ins.value.request.post_data_json["path"] == path, ins.value.request.post_data_json
    rel = ins.value.json()["rel"]
    assert f"![]({rel})" in page.evaluate("window.__mdpubEditor.cm.getValue()"), "插到光标处"
    expect(drawer).to_be_visible()

    # ✕ 关闭 → 让位复原
    drawer.locator("[data-mg='close']").click()
    assert drawer.is_hidden()
    assert "ed-mg-open" not in (view.get_attribute("class") or ""), "关闭后让位复原"
    assert float(view.evaluate("e => getComputedStyle(e).paddingRight").replace("px", "")) == pad0


# ── 场景⑤：#article 两个新按钮与封面（前端设计 §5.5/§5.6；后端设计 §5.3）────


def test_article_cover_buttons_drawer_crop_and_thumbnail_refresh(page, e2e_server, fake_media, media_profile, demo_root: Path) -> None:
    """两按钮存在 →「生成封面」打开抽屉并显示 900×383 裁切框预览 → 设为封面后缩略图刷新。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    panel = page.locator("#panel-actions")
    expect(panel).to_be_visible(timeout=10000)
    expect(panel.locator("#art-cover-btn")).to_have_text("生成封面")
    design = panel.locator("#art-design-btn")
    expect(design).to_have_text("在视觉编辑器打开")
    expect(design).to_have_attribute("href", f"#design?article={ARTICLE}")

    thumb = page.locator("#detail-cover")
    expect(thumb).to_be_visible()
    src0 = thumb.get_attribute("src")
    assert "cover.png" in src0

    page.click("#art-cover-btn")
    drawer = page.locator("#mg-drawer")
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.locator("[data-mg='ttl']")).to_have_text("生成图片 · 封面")
    expect(drawer.locator("[data-mg='ctx']")).to_contain_text("公众号封面 900×383（2.35:1）")
    page.evaluate("loadSettings()")
    expect(drawer.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#mg-drawer", fake_media)
    expect(drawer.locator(".mg-crop")).to_be_attached()              # 裁切框预览
    expect(drawer.locator("[data-mg='cnote']")).to_contain_text("公众号封面 900×383（2.35:1）")
    expect(drawer.locator("button[data-mg='key']")).to_have_text("存入并设为封面")

    with page.expect_response(lambda r: "/api/action/insert_media" in r.url) as ins:
        with page.expect_response(lambda r: "/api/action/cover" in r.url) as cov:
            drawer.locator("button[data-mg='key']").click()
    assert ins.value.request.post_data_json["path"] == ARTICLE
    cb = cov.value.request.post_data_json
    assert cb["route"] == "from-image" and cb["write_back"] is True and cb["path"] == ARTICLE, cb
    expect(page.locator("#toast")).to_contain_text("封面已更新 · 900×383")
    expect(page.locator("#toast-action")).to_have_text("打开备份")
    # 缩略图刷新（换了带时间戳的新 src）
    bust = page.evaluate("window.__mdpubArtApply.bust")
    expect(thumb).to_have_attribute("src", f"{src0.split('&t=')[0]}&t={bust}")
    from PIL import Image
    with Image.open(demo_root / "cover.png") as im:
        assert im.size == (900, 383)


# ── 场景⑥：应用改写（前端设计 §六；后端设计 §6）────────────────────────────


@pytest.fixture
def apply_products(demo_root: Path) -> dict:
    """真落 .quality_fix.md 与 .annotated.md 两份产物（真隔离工作区，不 mock 服务层）。"""
    raw = (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert raw.count(OLD_BULLET) == 1
    qf = demo_root / "01_quick_start.quality_fix.md"
    qf.write_text(raw.replace(OLD_BULLET, NEW_BULLET), encoding="utf-8")
    an = demo_root / "01_quick_start.annotated.md"
    an.write_text(raw.replace("## 要点", "## 要点（AI 重写）"), encoding="utf-8")
    return {"quality_fix": qf, "annotated": an}


def test_article_apply_modal_scope_banner_version_pool(page, e2e_server, apply_products, demo_root: Path) -> None:
    """打开模态 → 切范围（仅本条只对 quality_fix 可用）→ 确认应用 → 正文更新、横幅出现且不
    自动消失 →「知道了」消失 →「打开备份」进版本池。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )
    _sel_bullet(page)
    page.click("#detail-tabs [data-tab=actions]")

    # annotated 来源：仅本条禁用（整篇改写，不支持仅本条）
    page.click("#art-apply-annot-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    expect(page.locator("#art-apply-src")).to_have_text("批注改写")
    only = page.locator("#viewer-body input[value=selection]")
    assert only.is_disabled(), "annotated 来源下仅本条必须禁用"
    expect(page.locator("#art-apply-sh")).to_contain_text("整篇改写，不支持仅本条")
    page.click("#art-apply-close")
    expect(page.locator("#viewer")).to_be_hidden()

    # quality_fix 来源：选中正文后仅本条可用
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    expect(page.locator("#art-apply-src")).to_have_text("质量环修复")
    expect(page.locator("#art-apply-old")).to_contain_text("欢迎来到 Studio")
    assert "dl-add" in page.locator("#art-apply-diff").inner_html()
    only = page.locator("#viewer-body input[value=selection]")
    expect(only).to_be_enabled()
    expect(page.locator("#art-apply-sh")).to_contain_text("只替换选中段落命中的修复块")
    assert page.locator("#art-apply-bk").inner_text() == "应用前会自动备份，可在版本池回退（保留 5 份）"   # 验收修正 ㉑：设计 §九 原文
    only.check()
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    body = info.value.request.post_data_json
    assert body["article"] == ARTICLE and body["source"] == "quality_fix", body
    assert body["scope"] == "selection" and body["selected"] == OLD_BULLET.strip() and body["confirm"] is True, body
    payload = info.value.json()
    assert payload["ok"] is True and payload["applied"] == 1, payload
    assert payload["backup"].startswith("01_quick_start.md.bak."), payload

    # 模态关闭 + Toast「打开备份」+ 常驻横幅
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("已应用改正，原稿已备份（保留 5 份）")
    expect(page.locator("#toast-action")).to_have_text("打开备份")
    banner = page.locator("#art-apply-banner")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("已应用 AI 改正（1 处）· 可回退")
    page.wait_for_timeout(1500)
    expect(banner).to_be_visible()   # 不自动消失

    # 正文更新：切回编辑 tab 重拉；盘上留了应用前备份
    page.click("#detail-tabs [data-tab=edit]")
    page.wait_for_function(
        "() => document.getElementById('edit-area').value.includes('（含渲染与格式检查）')",
        timeout=10000,
    )
    assert NEW_BULLET in (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert list(demo_root.glob("01_quick_start.md.bak.*")), "应用前原稿入版本池"

    # 「打开备份」进版本池（Toast 动作）
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#toast-action")
    expect(page.locator("#panel-versions")).to_be_visible()
    # 横幅仍在（切页签不清）→「知道了」消失
    expect(page.locator("#art-apply-banner")).to_be_visible()
    page.click("#art-apply-know")
    expect(page.locator("#art-apply-banner")).to_have_count(0)


def _sel_bullet(page) -> None:
    """在正文编辑器里选中那条 bullet（仅本条的准入条件）。"""
    page.evaluate(
        """([needle]) => {const t=document.getElementById('edit-area');
        const i=t.value.indexOf(needle); t.focus(); t.setSelectionRange(i, i+needle.length);}""",
        [OLD_BULLET.strip()],
    )


# ── 场景⑦：失败态与空态（前端设计 §3.5/§八）────────────────────────────────


def test_generate_panel_failure_keeps_input_and_empty_state_copy(page, e2e_server, fake_media, media_profile, monkeypatch) -> None:
    """空态文案；传输层抛错时面板给可读错误且不丢输入（主图区退回空态说明，不静默成功）。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#material")
    page.click("#mat-gen-btn")
    panel = page.locator("#gen-panel")
    expect(panel).to_be_visible(timeout=10000)
    # 空态文案
    expect(panel.locator("[data-mg='stage']")).to_contain_text("填好提示词后点生成")
    page.evaluate("loadSettings()")
    expect(panel.locator("button[data-mg='gen']")).to_be_enabled()

    # 传输层抛错（MediaGenError → 服务端 200 {ok:false} → postJSON 抛 → 面板 fail 态）
    from musespiral.infra import media_gen

    def _boom(**kwargs):
        raise media_gen.MediaGenError("上游生成失败：连接超时")

    monkeypatch.setattr("musespiral.services.media_gen_service._generate_image", _boom)
    page.fill(_in("#gen-panel", "textarea[data-mg='body']"), "失败也要留住这段提示词")
    page.click(_in("#gen-panel", "button[data-mg='gen']"))
    fail = panel.locator("[data-mg='fail']")
    expect(fail).to_be_visible(timeout=10000)
    expect(fail).to_contain_text("上游生成失败：连接超时")
    expect(fail.locator("button[data-mg='retry']")).to_be_visible()
    expect(fail.locator("button[data-mg='swap']")).to_be_visible()
    # 不丢输入、不误报成功
    expect(panel.locator("textarea[data-mg='body']")).to_have_value("失败也要留住这段提示词")
    assert panel.locator(".mg-img").count() == 0
    expect(panel.locator("[data-mg='adopt']")).to_be_hidden()


# ── 场景⑧：暗色主题不破版（前端设计 §八/§十）────────────────────────────────


def test_dark_theme_panel_and_apply_modal_no_overlap(page, e2e_server, fake_media, media_profile, apply_products) -> None:
    """暗色主题下：生成面板与（有结果的）采纳条、应用模态均不破版——无文字重叠、按钮可见。"""
    base = _base(e2e_server)
    page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
    token = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--paper-1').trim()")
    assert token == "#2a2827", f"暗色令牌未生效：{token}"

    page.goto(f"{base}/#material")
    page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
    page.click("#mat-gen-btn")
    panel = page.locator("#gen-panel")
    expect(panel).to_be_visible(timeout=10000)
    page.evaluate("loadSettings()")
    expect(panel.locator("button[data-mg='gen']")).to_be_enabled()
    _gen_in(page, "#gen-panel", fake_media)     # 有结果 → 采纳条出现，纳入检查范围
    assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
    expect(panel.locator("button[data-mg='key']")).to_be_visible()
    assert panel.locator("button[data-mg='key']").bounding_box()["width"] > 0
    res = page.evaluate(_OVERLAP_JS, "#gen-panel")
    assert res["error"] is None, res
    assert res["count"] > 8, res
    assert res["bad"] == [], f"暗色下生成面板文字重叠：{res['bad']}"

    # 应用模态（暗色）同判据
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.evaluate("document.documentElement.setAttribute('data-theme','dark')")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    expect(page.locator(".art-apply")).to_be_visible(timeout=10000)
    go = page.locator("#art-apply-go")
    expect(go).to_be_visible()
    assert go.bounding_box()["width"] > 0
    res2 = page.evaluate(_OVERLAP_JS, ".art-apply")
    assert res2["count"] > 5, res2
    assert res2["bad"] == [], f"暗色下应用模态文字重叠：{res2['bad']}"
