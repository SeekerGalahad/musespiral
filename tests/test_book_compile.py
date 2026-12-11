"""成书编译测试（Tier C C1，验收=TierC-01 §5.2 #9–13）。

按 R-WF3 直调 service / handler 函数（路由契约面由 tests/test_architecture.py
的 CONTRACT 锁对拍）。工作区 tmp_path 隔离；零出网零计费；可选依赖缺席路径
用 monkeypatch 打桩 has_docx / has_typst（不安装、不卸载）。
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import time
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from musespiral.core.tree import NodeMeta, TreeDoc
from musespiral.core.tree.compile_plan import plan
from musespiral.jobs.runner import JobFailure, JobRunner
from musespiral.jobs.store import KINDS
from musespiral.services.article_apply import body_sha256
from musespiral.services.book import store
from musespiral.services.book_compile import docx as docx_mod
from musespiral.services.book_compile import pdf as pdf_mod
from musespiral.services.book_compile import service as compile_service
from musespiral.studio import actions as studio_actions
from musespiral.studio.book_actions import _book_overview_payload
from musespiral.studio.book_compile_actions import ROUTES as COMPILE_ROUTES
from musespiral.studio.book_compile_actions import _action_book_compile
from musespiral.studio.security import _HttpError, _StudioContext

_OPF_NS = "{http://www.idpf.org/2007/opf}"


class _StubRunner:
    """submit 同步执行闭包；JobFailure 记为 failed（真实 runner 的 failed 语义）。"""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict[str, Any]]] = []
        self.results: list[dict[str, Any]] = []
        self.failures: list[str] = []

    def submit(self, kind: str, params: dict[str, Any], fn: Any) -> str:
        self.submitted.append((kind, params))
        try:
            self.results.append(fn("job-1"))
        except JobFailure as exc:
            self.failures.append(str(exc))
        return "job-1"


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


@pytest.fixture()
def stub_runner(monkeypatch: pytest.MonkeyPatch) -> _StubRunner:
    """把 Studio 共享 runner 换成同步桩——动作 handler 经 actions._runner 取用。"""
    stub = _StubRunner()
    monkeypatch.setattr(studio_actions, "_runner", lambda: stub)
    return stub


@pytest.fixture()
def book(ctx: _StudioContext) -> str:
    """卷一{夜雨, 玉佩} · 卷二{决战} · 序章（unnumbered，正文为空）。"""
    store.create_book(ctx.root, "demo", "演示书", lang="zh")
    v1 = store.create_node(ctx.root, "demo", None, NodeMeta(id="", kind="volume", title="风起"))
    c1 = store.create_node(
        ctx.root,
        "demo",
        v1["node_id"],
        NodeMeta(id="", title="夜雨", synopsis="旧识夜访", status="drafting"),
    )
    c2 = store.create_node(
        ctx.root, "demo", v1["node_id"], NodeMeta(id="", title="玉佩", status="drafting")
    )
    v2 = store.create_node(ctx.root, "demo", None, NodeMeta(id="", kind="volume", title="云涌"))
    store.create_node(
        ctx.root, "demo", v2["node_id"], NodeMeta(id="", title="决战", status="drafting")
    )
    store.create_node(ctx.root, "demo", None, NodeMeta(id="", title="序章", numbering="unnumbered"))
    _save(
        ctx,
        c1["node_id"],
        "<!-- ms:scene s01 pov=lin_wan -->\n雨夜的江宁城门早已下钥。\n"
        "<!-- ms:beat b01 -->\n她把半块玉佩按进烛泪里。\n"
        "<!-- /ms:scene -->\n<!-- 作者批注：待改 -->\n",
    )
    _save(ctx, c2["node_id"], '第二段正文 & <特殊> "字符"。\n\n另一段。\n')
    return "demo"


def _save(ctx: _StudioContext, node_id: str, text: str) -> None:
    store.save_node(ctx.root, "demo", node_id, text, body_sha256(""))


def _compile(ctx: _StudioContext, slug: str, profile: str) -> dict[str, Any]:
    return compile_service.compile_book(ctx.root, slug, profile)


def _output(ctx: _StudioContext, result: dict[str, Any]) -> bytes:
    rel = Path(f"{result['slug']}.book") / "compile" / result["profile"] / result["output"]
    return (ctx.root / rel).read_bytes()


def _wait(runner: JobRunner, job_id: str, timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = runner.get(job_id)
        if job and job.get("status") in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job 超时未结束")


# ── 编译计划：继承语义（01 §5.2 #3 的 compile_plan 面）───────────────


def test_plan_volume_exclude_drops_children_even_if_child_includes() -> None:
    vol = NodeMeta(
        id="n000001",
        kind="volume",
        title="卷",
        compile="exclude",
        children=(NodeMeta(id="n000002", title="章", compile="include"),),
    )
    doc = TreeDoc(nodes=(vol, NodeMeta(id="n000003", title="外章")))
    assert [u.node_id for u in plan(doc)] == ["n000003"]


def test_plan_hidden_numbering_skips_node_and_subtree() -> None:
    vol = NodeMeta(
        id="n000001",
        kind="volume",
        title="卷",
        numbering="hidden",
        children=(NodeMeta(id="n000002", title="章"),),
    )
    assert plan(TreeDoc(nodes=(vol,))) == ()


def test_plan_numbers_volumes_and_chapters_independently() -> None:
    doc = TreeDoc(
        nodes=(
            NodeMeta(
                id="n000001",
                kind="volume",
                title="卷一",
                children=(NodeMeta(id="n000002", title="甲"),),
            ),
            NodeMeta(
                id="n000003",
                kind="volume",
                title="卷二",
                children=(NodeMeta(id="n000004", title="乙"),),
            ),
        )
    )
    units = plan(doc)
    assert [(u.number, u.ordinal) for u in units] == [
        ("第一卷", 1),
        ("第一章", 1),
        ("第二卷", 2),
        ("第二章", 2),
    ]


# ── 验收 #9：EPUB 结构 ──────────────────────────────────────────────


def test_epub_structure_is_valid_and_ascii(book: str, ctx: _StudioContext) -> None:
    data = _output(ctx, _compile(ctx, book, "epub3"))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        names = [i.filename for i in infos]
        assert all(n.isascii() for n in names), names
        for member in (
            "META-INF/container.xml",
            "OEBPS/package.opf",
            "OEBPS/nav.xhtml",
            "OEBPS/toc.ncx",
        ):
            ET.fromstring(zf.read(member))
        for name in names:
            if name.endswith(".xhtml"):
                ET.fromstring(zf.read(name))
        manifest = {
            item.get("href")
            for item in ET.fromstring(zf.read("OEBPS/package.opf")).iter(_OPF_NS + "item")
        }
        present = {
            n.split("/", 1)[1]
            for n in names
            if n.startswith("OEBPS/") and not n.endswith("package.opf")
        }
        assert manifest <= present, manifest - present


# ── 验收 #10：确定性 ────────────────────────────────────────────────


@pytest.mark.parametrize("profile_name", ["epub3", "qidian_txt"])
def test_compile_is_byte_identical_across_runs(
    book: str, ctx: _StudioContext, profile_name: str
) -> None:
    first = hashlib.sha256(_output(ctx, _compile(ctx, book, profile_name))).hexdigest()
    second = hashlib.sha256(_output(ctx, _compile(ctx, book, profile_name))).hexdigest()
    assert first == second


# ── 验收 #11：qidian_txt 版式 ───────────────────────────────────────


def test_qidian_txt_is_clean_with_chapter_title_lines(book: str, ctx: _StudioContext) -> None:
    data = _output(ctx, _compile(ctx, book, "qidian_txt"))
    assert not data.startswith(b"\xef\xbb\xbf")  # UTF-8 无 BOM
    text = data.decode("utf-8")
    assert "<!--" not in text and "#" not in text and "ms:beat" not in text
    assert "第1章 夜雨" in text and "第3章 决战" in text  # 阿拉伯数字章号
    assert "作者批注" not in text


# ── 验收 #12：预检 error → job failed 且列出环节点；空章只给 warning ──


def test_cycle_tree_fails_job_through_real_runner(book: str, ctx: _StudioContext) -> None:
    """把 tree.yaml 改成含环的形态后跑真实 job：failed 且 error 列出环节点。"""
    view = store.load_book(ctx.root, book)
    vol, chap = view.doc.nodes[0], view.doc.nodes[0].children[0]
    cyc = dataclasses.replace(chap, children=(dataclasses.replace(vol, children=()),))
    tree_path = ctx.root / "demo.book" / "tree.yaml"
    # 绕过 save_tree 的校验直接写文件，模拟外部编辑器写坏 tree.yaml
    tree_path.write_text(
        store.tree_to_yaml(TreeDoc(nodes=(dataclasses.replace(vol, children=(cyc,)),))),
        encoding="utf-8",
    )
    runner = JobRunner(max_workers=1)
    try:
        out = compile_service.submit_compile(runner, ctx.root, {"slug": book, "profile": "epub3"})
        job = _wait(runner, out["job_id"])
    finally:
        runner.shutdown()
    assert job["status"] == "failed", job
    assert "编译预检未通过" in job["error"] and "CYCLE" in job["error"]
    listed = [e["node_id"] for e in job["result"]["errors"]]
    assert vol.id in listed or chap.id in listed


def test_empty_chapter_is_warning_only(book: str, ctx: _StudioContext) -> None:
    result = _compile(ctx, book, "qidian_txt")
    assert result["warnings"] and result["warnings"][0]["code"] == "EMPTY_CHAPTER"
    assert _output(ctx, result)  # 仍然出书


def test_compile_job_completes_through_real_runner(book: str, ctx: _StudioContext) -> None:
    runner = JobRunner(max_workers=1)
    try:
        out = compile_service.submit_compile(runner, ctx.root, {"slug": book, "profile": "epub3"})
        job = _wait(runner, out["job_id"])
    finally:
        runner.shutdown()
    assert job["status"] == "done", job
    assert job["result"]["profile"] == "epub3" and job["kind"] == "book_compile"


# ── 验收 #13：缺依赖 → MISSING_DEP 可读引导、不崩；EPUB/TXT 不受影响 ──


def test_missing_docx_dep_is_readable_and_does_not_crash(
    book: str, ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(docx_mod, "has_docx", lambda: False)
    with pytest.raises(JobFailure) as excinfo:
        _compile(ctx, book, "docx_review")
    message = str(excinfo.value)
    assert "MISSING_DEP" in message and "python-docx" in message and "musespiral[book]" in message
    assert excinfo.value.result["errors"][0]["code"] == "MISSING_DEP"
    assert _compile(ctx, book, "epub3")["format"] == "epub"
    assert _compile(ctx, book, "qidian_txt")["format"] == "txt"


def test_missing_typst_falls_back_to_printable_html(
    book: str, ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pdf_mod, "has_typst", lambda: False)
    result = _compile(ctx, book, "pdf")
    assert result["fallback"] == "html" and result["output"].endswith(".html")
    assert "打印" in result["hint"]
    html = _output(ctx, result)
    assert b"<html" in html and b"<h2>" in html  # 可打印 HTML（非 PDF 魔数）
    assert not html.startswith(b"%PDF")


@pytest.mark.skipif(not docx_mod.has_docx(), reason="python-docx 未安装")
def test_docx_is_writable_when_dep_present(book: str, ctx: _StudioContext) -> None:
    result = _compile(ctx, book, "docx_review")
    assert result["output"].endswith(".docx")
    with zipfile.ZipFile(io.BytesIO(_output(ctx, result))) as zf:
        document = zf.read("word/document.xml").decode("utf-8")
        styles = zf.read("word/styles.xml").decode("utf-8")
    assert "w:eastAsia" in styles and "pageBreakBefore" in styles  # 样式层（§3.5 ②③）
    assert "【提要】旧识夜访" in document  # 审稿版保留章前提要


# ── API 面 ─────────────────────────────────────────────────────────


def test_compile_action_requires_confirm(
    book: str, ctx: _StudioContext, stub_runner: _StubRunner
) -> None:
    with pytest.raises(_HttpError) as excinfo:
        _action_book_compile(ctx, {"slug": book})
    assert excinfo.value.code == 400
    assert stub_runner.submitted == []


def test_compile_action_rejects_unknown_profile_before_submitting(
    book: str, ctx: _StudioContext, stub_runner: _StubRunner
) -> None:
    with pytest.raises(_HttpError) as excinfo:
        _action_book_compile(ctx, {"confirm": True, "slug": book, "profile": "nope"})
    assert excinfo.value.code == 400
    assert stub_runner.submitted == []


def test_compile_action_submits_job(
    book: str, ctx: _StudioContext, stub_runner: _StubRunner
) -> None:
    out = _action_book_compile(ctx, {"confirm": True, "slug": book, "profile": "epub3"})
    assert out == {"ok": True, "job_id": "job-1"}
    assert stub_runner.submitted == [("book_compile", {"slug": "demo", "profile": "epub3"})]
    assert stub_runner.results and stub_runner.results[0]["format"] == "epub"


def test_same_book_second_compile_is_409(book: str, ctx: _StudioContext) -> None:
    """同书已有编译在跑 → 409（直接占住活跃集合，模拟在跑的 job）。"""
    with compile_service._ACTIVE_LOCK:
        compile_service._ACTIVE.add(book)
    try:
        with pytest.raises(_HttpError) as excinfo:
            _action_book_compile(ctx, {"confirm": True, "slug": book})
    finally:
        with compile_service._ACTIVE_LOCK:
            compile_service._ACTIVE.discard(book)
    assert excinfo.value.code == 409


def test_overview_carries_preflight_compile(book: str, ctx: _StudioContext) -> None:
    payload = _book_overview_payload(ctx, {"slug": [book]})
    issues = payload["preflight"]["compile"]
    assert issues and issues[0]["code"] == "EMPTY_CHAPTER"
    assert all(i["severity"] in ("error", "warning") for i in issues)


def test_route_fragment_and_kind_registered() -> None:
    assert set(COMPILE_ROUTES) == {"/api/book/compile"}
    assert COMPILE_ROUTES["/api/book/compile"] in studio_actions._ACTION_ROUTES.values()
    assert "book_compile" in KINDS and len(KINDS) == 40  # C3 +fiction_beats/fiction_expand；C4 +fiction_extract/fiction_pov_audit；F3 +fiction_animatic；拆书 +fiction_deconstruct；跨菜单 +book_export_txt；P1-2 +material_enrich
