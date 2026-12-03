"""闭环收口 C6 真浏览器用例：应用改写模态（前端设计 §六/§九/§十/§十一；后端设计 §6.1/§6.2）。

题面硬要求：一条真实 chromium 用例走完「进文章详情 → 打开应用模态 → 切范围 → 确认应用 →
正文更新 → 横幅出现 → 点「知道了」横幅消失」。**后端用真实的隔离工作区**：只往 demo_root
（tmp 副本）写一份 <stem>.quality_fix.md 产物，POST /api/article/apply 与 article_apply
服务层全部真跑——**不 monkeypatch article_apply 本身**。夹具（demo_root / e2e_server / page）
从 C4 文件原样复用，不另抄一份。

覆盖：仅本条在未选正文时禁用并点名 / 选中后可用且写明「只替换命中选段的修复块」/ 切范围提交
scope=selection + selected / 双栏与全部改动的真内容 / 应用后盘上正文更新且留 .md.bak 备份 /
Toast 带「打开备份」/ 常驻横幅（N 处）与「知道了」收口 / 模态关闭。

另三条独立评审回归（2026-12-02）：① 模态经 ✕ / Esc 直关后 #viewer-body 仍为 pre-wrap（不残留
inline white-space 把共享 viewer 的多行内容压成一行）；② 应用后的横幅随文章切换清除；③ 正文有
未保存修改时应用被拦下（不静默丢弃编辑缓冲、不发请求）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("playwright")  # e2e 前置：无 playwright 时 skip 而非 error

from playwright.sync_api import expect  # noqa: E402

from test_studio_imagegen_e2e import demo_root, e2e_server, page  # noqa: E402,F401

pytestmark = pytest.mark.e2e

ARTICLE = "01_quick_start.md"
# 质量环产物相对原文改一处（按条修复：只动这条 bullet）——选段应用据此有唯一命中
OLD_BULLET = "- 详情视图：检查页逐条 PASS"
NEW_BULLET = "- 详情视图：检查页逐条 PASS（含渲染与格式检查）"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


@pytest.fixture
def qf_product(demo_root: Path) -> Path:
    """真落一份 <stem>.quality_fix.md（frontmatter 沿袭原文，只改一条 bullet）——真隔离工作区。"""
    raw = (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert raw.count(OLD_BULLET) == 1
    path = demo_root / "01_quick_start.quality_fix.md"
    path.write_text(raw.replace(OLD_BULLET, NEW_BULLET), encoding="utf-8")
    return path


def _base(e2e_server) -> str:
    return f"http://127.0.0.1:{e2e_server.server_address[1]}"


def _select_bullet(page) -> None:
    """在正文编辑器里选中那条 bullet（模拟用户在编辑 tab 划选）——仅本条的准入条件。"""
    page.evaluate(
        """([needle]) => {const t=document.getElementById('edit-area');
        const i=t.value.indexOf(needle); t.focus(); t.setSelectionRange(i, i+needle.length);}""",
        [OLD_BULLET.strip()],
    )


def test_article_apply_modal_scope_selection_then_banner(page, e2e_server, qf_product, demo_root: Path) -> None:
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )

    # ① 未选正文时开模态：仅本条禁用并点名
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    expect(page.locator("#viewer-title")).to_have_text("AI 建议的应用")
    expect(page.locator("#art-apply-src")).to_have_text("质量环修复")
    # 对开双栏真内容：左=原正文、右=产物正文；下方全部改动有红删绿增
    expect(page.locator("#art-apply-old")).to_contain_text("欢迎来到 Studio")
    expect(page.locator("#art-apply-new")).to_contain_text("（含渲染与格式检查）")
    assert "dl-add" in page.locator("#art-apply-diff").inner_html()
    assert "dl-del" in page.locator("#art-apply-diff").inner_html()
    only = page.locator("#viewer-body input[value=selection]")
    assert only.is_disabled(), "未选正文时仅本条应禁用"
    expect(page.locator("#art-apply-sh")).to_contain_text("先在正文里选中")
    # 底部三钮 + 备份说明齐备（设计 §九 原文，验收修正 ㉑）
    assert page.locator("#art-apply-bk").inner_text() == "应用前会自动备份，可在版本池回退（保留 5 份）"
    expect(page.locator("#art-apply-backup")).to_have_text("打开备份对比")
    expect(page.locator("#art-apply-close")).to_have_text("关闭")
    expect(page.locator("#art-apply-go")).to_have_text("应用到正文")
    page.click("#art-apply-close")
    expect(page.locator("#viewer")).to_be_hidden()

    # ② 选中正文后重开：仅本条可用，且写明「只替换命中选段的修复块」
    page.click("#detail-tabs [data-tab=edit]")
    page.wait_for_function("() => document.getElementById('edit-area').value.length>0")
    _select_bullet(page)
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    only = page.locator("#viewer-body input[value=selection]")
    expect(only).to_be_enabled()
    expect(page.locator("#art-apply-sh")).to_contain_text("只替换选中段落命中的修复块")

    # ③ 切范围 → 确认应用（真实后端；不 mock article_apply）
    only.check()
    assert only.is_checked()
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    body = info.value.request.post_data_json
    assert body["article"] == ARTICLE and body["source"] == "quality_fix", body
    assert body["scope"] == "selection" and body["confirm"] is True, body
    assert body["selected"] == OLD_BULLET.strip(), body
    payload = info.value.json()
    assert payload["ok"] is True and payload["applied"] == 1, payload
    assert payload["backup"].startswith("01_quick_start.md.bak."), payload

    # ④ 模态关闭 + Toast（带「打开备份」）+ 常驻横幅
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("已应用改正，原稿已备份（保留 5 份）")
    expect(page.locator("#toast-action")).to_have_text("打开备份")
    banner = page.locator("#art-apply-banner")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("已应用 AI 改正（1 处）· 可回退")

    # ⑤ 正文已更新（切回编辑 tab 重拉）且盘上留了应用前备份
    page.click("#detail-tabs [data-tab=edit]")
    page.wait_for_function(
        "() => document.getElementById('edit-area').value.includes('（含渲染与格式检查）')",
        timeout=10000,
    )
    assert NEW_BULLET in (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert list(demo_root.glob("01_quick_start.md.bak.*")), "应用前原稿入版本池"

    # ⑥ 「知道了」→ 横幅消失
    page.click("#art-apply-know")
    expect(banner).to_have_count(0)


def _open_qf_modal(page) -> None:
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)


def test_article_apply_modal_never_leaves_viewer_whitespace(page, e2e_server, qf_product) -> None:
    """评审①（medium）：模态不得把 #viewer-body 的 white-space 留在 normal——✕ 与 Esc 走 closeDlg 直关
    （不经 A.close），若用 inline 覆盖就会漏，此后共享 viewer 的多行内容（viewJob 的缩进 JSON 等）被压成一行。
    本用例走两条直关路径并断言 #viewer-body 无 inline 覆盖、计算样式仍是 pre-wrap、多行内容真多行。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.wait_for_selector("#art-apply-qf-btn")
    assert page.eval_on_selector("#viewer-body", "e=>e.style.whiteSpace || ''") == ""
    _open_qf_modal(page)
    # 模态自带 normal 容器，#viewer-body 本身不动（无 inline）
    assert page.eval_on_selector("#viewer-body", "e=>e.style.whiteSpace || ''") == ""
    assert page.locator("#viewer-body > div[style*='white-space:normal']").count() == 1
    # ✕ 直关（ui.js 的 #viewer-close → closeDlg，不经 A.close）
    page.click("#viewer-close")
    expect(page.locator("#viewer")).to_be_hidden()
    assert page.eval_on_selector("#viewer-body", "e=>getComputedStyle(e).whiteSpace") == "pre-wrap"
    # Esc 直关（ui.js 的全局 keydown → closeDlg('viewer')）
    _open_qf_modal(page)
    page.keyboard.press("Escape")
    expect(page.locator("#viewer")).to_be_hidden()
    assert page.eval_on_selector("#viewer-body", "e=>getComputedStyle(e).whiteSpace") == "pre-wrap"
    # 受害者对拍：共享 viewer 写多行缩进内容仍按 pre-wrap 渲染（≥2 行）
    probe = page.evaluate(
        """() => {const b=document.getElementById('viewer-body');
        b.textContent=JSON.stringify({a:1,b:2,c:3},null,2);
        return getComputedStyle(b).whiteSpace+'|'+b.textContent.split('\\n').length;}"""
    )
    assert probe.startswith("pre-wrap|") and int(probe.split("|")[1]) > 1, probe


def test_article_apply_banner_clears_when_switching_article(page, e2e_server, qf_product) -> None:
    """评审②（medium）：应用后的横幅不随文章切换复位——切到另一篇仍在顶部、且「打开版本池」指向新文章。
    本用例应用后原地 hash 切到第二篇，断言横幅已随路径变更清除。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )
    _open_qf_modal(page)
    with page.expect_response(lambda r: "/api/article/apply" in r.url):
        page.click("#art-apply-go")
    expect(page.locator("#art-apply-banner")).to_be_visible()
    # 原地切到另一篇（hash 路由，不刷新页面——否则整个会话状态重置，测不出这条）
    page.evaluate("() => { location.hash = '#article?path=02_linkfoot_missing.md&tab=actions'; }")
    page.wait_for_function(
        "() => window.__mdpubArtApply && window.__mdpubArtApply.path === '02_linkfoot_missing.md'",
        timeout=10000,
    )
    expect(page.locator("#art-apply-banner")).to_have_count(0)


def test_article_apply_blocked_when_editor_dirty(page, e2e_server, qf_product) -> None:
    """评审③（medium）：正文有未保存修改时，应用必须拦下——否则静默丢弃编辑缓冲、备份只含磁盘版，
    而 Toast 仍说「原稿已备份」，给出错误的安心感。本用例制造 dirty 后点应用，断言模态内报错、
    不发出应用请求、模态不关、缓冲仍在。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )
    # 制造未保存修改（用户输入 → state.saveSt='dirty'）
    page.eval_on_selector(
        "#edit-area",
        "t=>{t.value+='\\n\\n未保存的标记 DIRTY';t.dispatchEvent(new Event('input',{bubbles:true}));}",
    )
    _open_qf_modal(page)
    posted: list[str] = []

    def _rec(req) -> None:
        if "/api/article/apply" in req.url:
            posted.append(req.url)

    page.on("request", _rec)
    page.click("#art-apply-go")
    expect(page.locator("#art-apply-err")).to_be_visible()
    expect(page.locator("#art-apply-err")).to_contain_text("未保存")
    expect(page.locator("#viewer")).to_be_visible()  # 模态不关
    expect(page.locator("#art-apply-go")).to_be_enabled()  # 可改后重试
    assert posted == [], f"脏编辑时不得发出应用请求：{posted}"
    assert "未保存的标记 DIRTY" in page.eval_on_selector("#edit-area", "t=>t.value")


def test_article_apply_modal_survives_viewer_reuse(page, e2e_server, qf_product) -> None:
    """评审④（新，low）：开模态后在产物正文落地前关窗、并把共享 #viewer-body 交给别的用途
    （替换其 innerHTML），随后 fetch 回调落地不得抛未捕获 TypeError——该 pageerror 会让未来
    走到它的一切 e2e 直接红（page 夹具对 pageerror 零容忍）。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.wait_for_selector("#art-apply-qf-btn")
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    held = []

    def _route(route) -> None:
        if "article/body" in route.request.url and "quality_fix" in route.request.url:
            held.append(route)  # 挂住产物那支不放行，让回调停在「待落地」
        else:
            route.continue_()

    page.route("**/api/article/body*", _route)
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    page.wait_for_timeout(300)
    assert len(held) >= 1, "产物请求未被挂住（路由未命中）"
    # 关窗（✕）后用共享 viewer 看别的：替换 #viewer-body（模态子节点随之消失）
    page.click("#viewer-close")
    page.evaluate("() => { document.getElementById('viewer-body').innerHTML = '<p>别的用途</p>'; }")
    for r in held:  # 放行 → 回调此刻落地，容器已非模态
        r.continue_()
    page.wait_for_timeout(400)
    assert errors == [], f"回调在容器被替换后抛了未捕获异常：{errors}"
    assert page.locator("#viewer-body").inner_text().strip() == "别的用途"


def test_article_apply_clears_aria_describedby_on_close(page, e2e_server, qf_product) -> None:
    """评审⑤（新，low）：模态关闭后 #viewer 不得留悬空 aria-describedby 指向已消失的备份说明
    （✕/Esc 走 closeDlg，须与 A.close 一样清）。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.wait_for_selector("#art-apply-qf-btn")
    # ✕ 关
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    assert page.get_attribute("#viewer", "aria-describedby") == "art-apply-bk"
    page.click("#viewer-close")
    expect(page.locator("#viewer")).to_be_hidden()
    assert page.get_attribute("#viewer", "aria-describedby") is None
    # Esc 关
    page.click("#art-apply-qf-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    assert page.get_attribute("#viewer", "aria-describedby") == "art-apply-bk"
    page.keyboard.press("Escape")
    expect(page.locator("#viewer")).to_be_hidden()
    assert page.get_attribute("#viewer", "aria-describedby") is None


# ── 闭环收口验收（2026-12-02）：状态矩阵补全（无改动 / 超大引导 / 失败态）与来源行计数 ─────────────


def _open_edit(page, base: str, article: str = ARTICLE, needle: str = "欢迎来到 Studio") -> None:
    page.goto(f"{base}/#article?path={article}&tab=edit")
    page.wait_for_function(
        "([n, nd]) => {const t=document.getElementById('edit-area');return t && t.value.indexOf(nd)>=0;}",
        arg=[article, needle], timeout=10000,
    )


def _select_text(page, needle: str, last: bool = False) -> None:
    """在正文编辑器里选中 needle（缺省第一处；last=True 选最后一处）。"""
    page.evaluate(
        "([nd, last]) => {const t=document.getElementById('edit-area');const i=last?t.value.lastIndexOf(nd):t.value.indexOf(nd);"
        "t.focus();t.setSelectionRange(i,i+nd.length);}",
        [needle, last],
    )


def test_article_apply_no_change_disables_apply(page, e2e_server, demo_root: Path) -> None:
    """验收 ⑫/㉔（设计 §八 状态矩阵）：产物与正文一致 → 「应用到正文」禁用、范围区写「没有可应用的改动」，
    程序触发点击也不发请求、模态不关。"""
    base = _base(e2e_server)
    (demo_root / "01_quick_start.quality_fix.md").write_text((demo_root / ARTICLE).read_text("utf-8"), encoding="utf-8")
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#art-apply-sh")).to_contain_text("没有可应用的改动")
    expect(page.locator("#art-apply-go")).to_be_disabled()
    posted: list[str] = []
    page.on("request", lambda r: posted.append(r.url) if "/api/article/apply" in r.url else None)
    page.evaluate("document.getElementById('art-apply-go').click()")
    page.wait_for_timeout(300)
    assert posted == [], f"无改动时不得发出应用请求：{posted}"
    expect(page.locator("#viewer")).to_be_visible()


def test_article_apply_oversize_guides_selection_only(page, e2e_server, demo_root: Path) -> None:
    """验收 ⑫/㉔（设计 §八：正文 > 16,000 字 → 先给「仅本条」引导）：不跑整篇逐行对照并写明原因；
    用户已选中段落时打开即自动选上「仅本条」；按选段应用照常成功。"""
    base = _base(e2e_server)
    big = "big_article.md"
    filler = "\n".join(f"填充段落 {i}：这是一段用来把正文撑过 16,000 字渲染上限的文字。" for i in range(600))
    head, body = "---\ntitle: 超长文章\ndate: 2026-12-02\n---\n", "## 开头\n\n" + filler + "\n\n- 目标条目：待修复的一行\n\n## 结尾\n"
    (demo_root / big).write_text(head + body, encoding="utf-8")
    (demo_root / "big_article.quality_fix.md").write_text(
        head + body.replace("目标条目：待修复的一行", "目标条目：已修复的一行"), encoding="utf-8")
    n = len(page.request.get(f"{base}/api/article/body?path={big}").json()["content"])
    assert n > 16000, n
    _open_edit(page, base, big, "目标条目")
    _select_text(page, "目标条目：待修复的一行")
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#art-apply-diff")).to_contain_text(f"文章较长（{n} 字），不展示整篇逐行对照。")
    expect(page.locator("#viewer-body input[value=selection]")).to_be_checked()
    expect(page.locator("#art-apply-sh")).to_contain_text("文章较长，不展示整篇对照")
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    payload = info.value.json()
    assert payload["ok"] is True and payload["applied"] == 1 and info.value.request.post_data_json["scope"] == "selection", payload
    expect(page.locator("#art-apply-banner")).to_contain_text("已应用 AI 改正（1 处）")


def test_article_apply_ambiguous_selection_red_text_and_cursor(page, e2e_server, qf_product) -> None:
    """验收 11/㉔（设计 §八 失败态）：选段不唯一 → 模态不关，红字落在范围区正下方，编辑器里的选区移到
    冲突处（正文第一处）。用户选的是最后一处「演示」——修复前选区原地不动，分不出「移过」。"""
    base = _base(e2e_server)
    _open_edit(page, base)
    _select_text(page, "演示", last=True)
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    page.locator("#viewer-body input[value=selection]").check()
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    assert info.value.status == 400, info.value.status
    err = page.locator("#art-apply-err")
    expect(err).to_be_visible()
    expect(err).to_contain_text("选段在正文中不唯一")
    expect(err).to_have_attribute("role", "alert")
    expect(page.locator("#viewer")).to_be_visible()
    # 红字：DOM 上紧随范围行，几何上在范围行下方
    assert page.evaluate("() => document.getElementById('art-apply-err').previousElementSibling.contains(document.getElementById('art-apply-sh'))")
    assert err.evaluate("e => e.getBoundingClientRect().top") >= page.locator("#art-apply-sh").evaluate("e => e.parentNode.getBoundingClientRect().bottom") - 1
    # 光标移到冲突处：编辑器选区从最后一处挪到第一处
    sel = page.evaluate("() => {const t=document.getElementById('edit-area');return [t.selectionStart, t.selectionEnd,"
                        " t.value.indexOf('演示'), t.value.lastIndexOf('演示')];}")
    assert sel[3] > sel[2] and sel[0] == sel[2] and sel[1] == sel[2] + len("演示"), sel
    expect(page.locator("#art-apply-go")).to_be_enabled()   # 可扩大选段后重试


def test_article_apply_all_reports_block_count_and_diff_lines(page, e2e_server, demo_root: Path) -> None:
    """验收 ㉒/㉓：整篇应用返回实际改动块数（applied=N，不再是 "all"），横幅「已应用 AI 改正（N 处）」；
    来源行写对开对照里的改动行数「· N 行改动」（质量环的轮次 / 修复数产物不带，见实施回写）。"""
    base = _base(e2e_server)
    raw = (demo_root / ARTICLE).read_text("utf-8")
    assert raw.count("这是一篇用于本地工作台演示的文章") == 1
    (demo_root / "01_quick_start.quality_fix.md").write_text(
        raw.replace(OLD_BULLET, NEW_BULLET).replace("这是一篇用于本地工作台演示的文章", "这是一篇用于本地工作台演示的文章（已校订）"),
        encoding="utf-8")
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#art-apply-n")).to_have_text("· 4 行改动")       # 2 行删 + 2 行增
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    payload = info.value.json()
    assert info.value.request.post_data_json["scope"] == "all" and payload["applied"] == 2, payload
    expect(page.locator("#art-apply-banner")).to_contain_text("已应用 AI 改正（2 处）· 可回退")
    assert "（已校订）" in (demo_root / ARTICLE).read_text("utf-8")


def test_article_apply_annotated_shows_annotation_count(page, e2e_server, demo_root: Path) -> None:
    """验收 ㉑/㉓：批注改写来源行写「· N 条批注」（不叠改动行数）；该来源下「仅本条」禁用并说明；
    「应用前」说明按设计 §九 原文。"""
    base = _base(e2e_server)
    (demo_root / "01_quick_start.annotated.md").write_text(
        (demo_root / ARTICLE).read_text("utf-8").replace(OLD_BULLET, NEW_BULLET), encoding="utf-8")
    for ln in (10, 16):
        r = page.request.post(f"{base}/api/annotations/add", data={"path": ARTICLE, "line_start": ln, "line_end": ln, "comment": "验收批注", "confirm": True},
                              headers={"Content-Type": "application/json"})
        assert r.json().get("ok"), r.json()
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.click("#art-apply-annot-btn")
    expect(page.locator("#viewer")).to_be_visible(timeout=10000)
    expect(page.locator("#art-apply-n")).to_have_text("· 2 条批注")
    assert page.locator("#viewer-body input[value=selection]").is_disabled()
    expect(page.locator("#art-apply-sh")).to_contain_text("整篇改写，不支持仅本条")
    assert page.locator("#art-apply-bk").inner_text() == "应用前会自动备份，可在版本池回退（保留 5 份）"
