"""A3 真浏览器用例：Per-Hunk Diff 审校面板（脱离 #viewer，挂入 #wb-pane-diff，破 16k 墙，解除 dirty 死锁）。

真实隔离工作区 + 真实 POST /api/article/apply（scope="hunks" + base_sha256 乐观锁），
覆盖：
1. Per-Hunk 逐块采纳 / 拒绝 / 独立 ⌘Z 撤销 + 应用并保存 + .md.bak 备份 + 常驻横幅与「知道了」；
2. 彻底脱离 #viewer（全程不打开 #viewer，不触碰 #viewer-body）；
3. 切文章时横幅与 Diff 会话自动复位；
4. 解除 dirty 死锁：正文有未保存修改时仍可直接打开 Diff 审校并「写入编辑器」（不丢未保存内容）；
5. 异步拉取回调守卫：切文章后晚到响应不抛 pageerror；
6. 无改动时「应用并保存」禁用且不发请求；
7. 破 16,000 字墙：>16k 文章正常分段计算 hunks 并逐块应用；
8. 批注改写来源同样支持 Per-Hunk 逐块采纳并展示批注条数。
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("playwright")

from playwright.sync_api import expect  # noqa: E402

from test_studio_imagegen_e2e import demo_root, e2e_server, page  # noqa: E402,F401

pytestmark = pytest.mark.e2e

ARTICLE = "01_quick_start.md"
OLD_BULLET = "- 详情视图：检查页逐条 PASS"
NEW_BULLET = "- 详情视图：检查页逐条 PASS（含渲染与格式检查）"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))


@pytest.fixture
def qf_product(demo_root: Path) -> Path:
    raw = (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert raw.count(OLD_BULLET) == 1
    path = demo_root / "01_quick_start.quality_fix.md"
    path.write_text(raw.replace(OLD_BULLET, NEW_BULLET), encoding="utf-8")
    return path


def _base(e2e_server) -> str:
    return f"http://127.0.0.1:{e2e_server.server_address[1]}"


def _open_qf_diff(page) -> None:
    page.click("#detail-tabs [data-tab=actions]")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#wb-pane-diff")).to_be_visible(timeout=10000)
    expect(page.locator("#art-diff-stage .art-apply")).to_be_visible(timeout=10000)


def test_article_apply_per_hunk_accept_undo_and_save(page, e2e_server, qf_product, demo_root: Path) -> None:
    """核心闭环：打开右栏 Diff → 逐块采纳 → 独立撤销决定 → 重新采纳 → 应用并保存（scope=hunks）→ 横幅与备份。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )

    _open_qf_diff(page)
    # 彻底脱离 #viewer
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#art-diff-stage .dh-meta")).to_contain_text("质量环修复")
    expect(page.locator("#art-diff-stage .dh-card")).to_have_count(1)
    # 初始未采纳任何块时，「应用并保存」禁用
    expect(page.locator("#art-apply-go")).to_be_disabled()

    # 采纳第 0 块 → 撤销决定 → 重新采纳
    page.click("#art-diff-stage [data-dh-act=accept]")
    expect(page.locator("#art-diff-stage .dh-card")).to_have_class("dh-card is-acc")
    expect(page.locator("#art-apply-go")).to_be_enabled()
    page.click("#dh-undo")
    expect(page.locator("#art-diff-stage .dh-card")).not_to_have_class("dh-card is-acc")
    expect(page.locator("#art-apply-go")).to_be_disabled()

    page.click("#art-diff-stage [data-dh-act=accept]")
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    body = info.value.request.post_data_json
    assert body["article"] == ARTICLE and body["source"] == "quality_fix", body
    assert body["scope"] == "hunks" and body["confirm"] is True, body
    assert len(body["base_sha256"]) == 64 and len(body["hunks"]) == 1, body
    payload = info.value.json()
    assert payload["ok"] is True and payload["applied"] == 1, payload
    assert payload["backup"].startswith("01_quick_start.md.bak."), payload

    # #viewer 全程未被打开 + Toast + 常驻横幅
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("已应用 1 处改正")
    expect(page.locator("#toast-action")).to_have_text("打开备份")
    banner = page.locator("#art-apply-banner")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("已应用 AI 改正（1 处）· 可回退")

    # 正文已更新且盘上留备份
    page.wait_for_function(
        "() => document.getElementById('edit-area').value.includes('（含渲染与格式检查）')",
        timeout=10000,
    )
    assert NEW_BULLET in (demo_root / ARTICLE).read_text(encoding="utf-8")
    assert list(demo_root.glob("01_quick_start.md.bak.*"))

    page.click("#art-apply-know")
    expect(banner).to_have_count(0)


def test_article_apply_banner_clears_when_switching_article(page, e2e_server, qf_product) -> None:
    """切到另一篇文章时，应用横幅与 Diff 会话自动复位。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )
    _open_qf_diff(page)
    page.click("#dh-acc-all")
    with page.expect_response(lambda r: "/api/article/apply" in r.url):
        page.click("#art-apply-go")
    expect(page.locator("#art-apply-banner")).to_be_visible()
    page.evaluate("() => { location.hash = '#article?path=02_linkfoot_missing.md&tab=actions'; }")
    page.wait_for_function(
        "() => window.__mdpubArtApply && window.__mdpubArtApply.path === '02_linkfoot_missing.md'",
        timeout=10000,
    )
    expect(page.locator("#art-apply-banner")).to_have_count(0)


def test_article_apply_unlocked_when_editor_dirty(page, e2e_server, qf_product) -> None:
    """A3 解除 dirty 死锁：正文有未保存修改时仍可打开 Diff 审校，且可用「写入编辑器」合并而不丢未保存缓冲。"""
    base = _base(e2e_server)
    page.goto(f"{base}/#article?path={ARTICLE}&tab=edit")
    page.wait_for_function(
        "() => {const t=document.getElementById('edit-area');return t && t.value.includes('欢迎来到 Studio');}",
        timeout=10000,
    )
    page.eval_on_selector(
        "#edit-area",
        "t=>{t.value+='\\n\\n未保存的标记 DIRTY';t.dispatchEvent(new Event('input',{bubbles:true}));}",
    )
    _open_qf_diff(page)
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#art-diff-stage .dh-card")).not_to_have_count(0)
    # 脏态下「应用并保存」禁用（提示先写入编辑器再 ⌘S），但「写入编辑器」在采纳后可用
    page.click("#art-diff-stage [data-dh-act=accept]")
    expect(page.locator("#art-apply-go")).to_be_disabled()
    expect(page.locator("#dh-to-editor")).to_be_enabled()
    page.click("#dh-to-editor")
    val = page.eval_on_selector("#edit-area", "t=>t.value")
    assert "未保存的标记 DIRTY" in val


def test_article_apply_no_change_disables_apply(page, e2e_server, demo_root: Path) -> None:
    """产物与正文一致 → 0 改动块，「应用并保存」禁用且不发请求。"""
    base = _base(e2e_server)
    (demo_root / "01_quick_start.quality_fix.md").write_text((demo_root / ARTICLE).read_text("utf-8"), encoding="utf-8")
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#art-diff-stage")).to_contain_text("没有可应用的改动")
    expect(page.locator("#art-apply-go")).to_be_disabled()
    posted: list[str] = []
    page.on("request", lambda r: posted.append(r.url) if "/api/article/apply" in r.url else None)
    page.evaluate("document.getElementById('art-apply-go').click()")
    page.wait_for_timeout(300)
    assert posted == []


def test_article_apply_breaks_16k_wall_with_myers_hunks(page, e2e_server, demo_root: Path) -> None:
    """A3 破 16,000 字墙：>16k 超长文章直接用段落分段 Myers Diff 展示精准改动块并逐块应用。"""
    base = _base(e2e_server)
    big = "big_article.md"
    filler = "\n\n".join(f"填充段落 {i}：这是一段用来把正文撑过 16,000 字上限的测试文本。" for i in range(600))
    head = "---\ntitle: 超长文章\ndate: 2026-12-03\n---\n"
    body = "## 开头\n\n" + filler + "\n\n- 目标条目：待修复的一行\n\n## 结尾\n"
    (demo_root / big).write_text(head + body, encoding="utf-8")
    (demo_root / "big_article.quality_fix.md").write_text(
        head + body.replace("目标条目：待修复的一行", "目标条目：已修复的一行"), encoding="utf-8",
    )
    n = len(page.request.get(f"{base}/api/article/body?path={big}").json()["content"])
    assert n > 16000, n
    page.goto(f"{base}/#article?path={big}&tab=actions")
    page.wait_for_selector("#art-apply-qf-btn")
    page.click("#art-apply-qf-btn")
    expect(page.locator("#art-diff-stage .dh-card")).to_have_count(1, timeout=10000)
    page.click("#dh-acc-all")
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    payload = info.value.json()
    assert payload["ok"] is True and payload["applied"] == 1 and info.value.request.post_data_json["scope"] == "hunks"
    assert "目标条目：已修复的一行" in (demo_root / big).read_text(encoding="utf-8")


def test_article_apply_annotated_supports_per_hunk_and_shows_count(page, e2e_server, demo_root: Path) -> None:
    """A3 批注改写同样支持 Per-Hunk 逐块采纳，并展示批注条数。"""
    base = _base(e2e_server)
    (demo_root / "01_quick_start.annotated.md").write_text(
        (demo_root / ARTICLE).read_text("utf-8").replace(OLD_BULLET, NEW_BULLET), encoding="utf-8",
    )
    for ln in (10, 16):
        r = page.request.post(
            f"{base}/api/annotations/add",
            data={"path": ARTICLE, "line_start": ln, "line_end": ln, "comment": "验收批注", "confirm": True},
            headers={"Content-Type": "application/json"},
        )
        assert r.json().get("ok"), r.json()
    page.goto(f"{base}/#article?path={ARTICLE}&tab=actions")
    page.click("#art-apply-annot-btn")
    expect(page.locator("#wb-pane-diff")).to_be_visible(timeout=10000)
    expect(page.locator("#viewer")).to_be_hidden()
    expect(page.locator("#art-diff-stage .dh-meta")).to_contain_text("2 条批注")
    expect(page.locator("#art-diff-stage .dh-card")).to_have_count(1)
    page.click("#dh-acc-all")
    with page.expect_response(lambda r: "/api/article/apply" in r.url) as info:
        page.click("#art-apply-go")
    assert info.value.json()["applied"] == 1 and info.value.request.post_data_json["source"] == "annotated"
