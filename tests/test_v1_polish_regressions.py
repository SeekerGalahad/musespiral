"""v1.0 真模型实测精修回归锁（Batch 1 → Batch 3 持续追加，零 socket 依赖）。"""
from __future__ import annotations

from pathlib import Path

from musespiral.core.content.parser import parse_article
from musespiral.core.quality.checks import run_checks
from musespiral.core.visual.cards.deck import _make_slide
from musespiral.services.editorial_service import _format_numbered_body
from musespiral.studio.book_actions import _action_book_node_create


def test_b1_01_node_create_blank_parent_id_treated_as_root(tmp_path: Path):
    """B1-01: parent_id='' 归一为 None，不再报缺少合法字段 node_id。"""
    from musespiral.services.book.store import create_book
    from musespiral.studio.security import _StudioContext

    create_book(tmp_path, slug="demo", title="测试书")
    res = _action_book_node_create(
        _StudioContext(root=tmp_path),
        {"slug": "demo", "kind": "chapter", "title": "第一章", "parent_id": "", "confirm": True},
    )
    assert res["ok"] is True
    assert res["node_id"].startswith("n")


def test_b1_05_editorial_numbered_body_masks_internal_anchors_preserving_lines():
    """B1-05: 编审行号格式化屏蔽 <!--b:...--> / <!--ai:block-->，同时保持 1-based 行号不偏移。"""
    lines = [
        "<!--b:blk_01-->",
        "第一段正文。",
        "<!--ai:block id=b2-->",
        "<!--/ai:block-->",
        "第二段正文。",
    ]
    formatted = _format_numbered_body(lines).splitlines()
    assert len(formatted) == 5
    assert formatted[0] == "0001 | "
    assert formatted[1] == "0002 | 第一段正文。"
    assert formatted[2] == "0003 | "
    assert formatted[3] == "0004 | "
    assert formatted[4] == "0005 | 第二段正文。"


def test_b1_06_deck_make_slide_unescapes_html_entities():
    """B1-06: 图卡模型自动解码 &quot; / &amp;，不再泄漏 HTML 实体。"""
    slide = _make_slide(
        index=1,
        kind="cover",
        title="为什么&quot;本地优先&quot;是趋势 &amp; 实践",
        subtitle="告别 &quot;云端锁定&quot;",
        bullets=["第一条 &quot;核心&quot;"],
        body=["正文 &quot;引用&quot;"],
    )
    assert "&quot;" not in slide["title"]
    assert '"本地优先"' in slide["title"]
    assert "& 实践" in slide["title"]
    assert '"云端锁定"' in slide["subtitle"]
    assert '"核心"' in slide["bullets"][0]
    assert '"引用"' in slide["body"][0]


def test_b1_10_checks_missing_cover_no_duplicate_fail(tmp_path: Path):
    """B1-10: 缺少封面时仅输出 1 条封面 FAIL，不再叠加缺少必填 frontmatter。"""
    art_path = tmp_path / "demo.md"
    text = "---\ntitle: 测试文章\n---\n\n正文内容。\n"
    art_path.write_text(text, encoding="utf-8")
    parsed = parse_article(art_path)
    results = run_checks(parsed, art_path)
    cover_fails = [msg for lvl, msg in results if lvl == "FAIL" and ("cover" in msg.lower() or "封面" in msg)]
    assert len(cover_fails) == 1
    assert "封面图未设置" in cover_fails[0]


def test_b2_01_empty_volume_header_filtered_out():
    """B2-01: 0 字分卷标头（如「第一卷」）不占正文章节槽位。"""
    from musespiral.services.fiction.deconstruct_source import _is_empty_volume_header

    assert _is_empty_volume_header("第一卷 序幕", 0) is True
    assert _is_empty_volume_header("第一卷 序幕", 120) is False
    assert _is_empty_volume_header("第一章 启程", 0) is False


def test_b2_02_job_runner_cancel_event_and_cancelled_status(tmp_path: Path, monkeypatch):
    """B2-02: runner.cancel_event 与 cancel() 共享同一 Event，且取消后可落 cancelled 终态。"""
    import time
    from musespiral.jobs.runner import JobPaused, JobRunner
    from musespiral.jobs.store import JobStore

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    runner = JobRunner(max_workers=1, store=JobStore())
    started = []

    def _fn(job_id: str):
        ev = runner.cancel_event(job_id)
        started.append(job_id)
        for _ in range(50):
            if ev.is_set():
                raise JobPaused("已取消", status="cancelled")
            time.sleep(0.01)
        return {"ok": True}

    jid = runner.submit("video_render", {}, _fn)
    for _ in range(50):
        if started:
            break
        time.sleep(0.01)
    assert runner.cancel(jid) is True
    for _ in range(100):
        row = runner.get(jid)
        if row and row["status"] == "cancelled":
            break
        time.sleep(0.01)
    row = runner.get(jid)
    assert row is not None and row["status"] == "cancelled"
    assert runner.cancel(jid) is False
    runner.shutdown(wait=True)


def test_b2_03_pov_audit_missing_fence_marks_unprotected(tmp_path: Path):
    """B2-03: 正文缺少闭合场景围栏时，视角审计显式告警 MISSING_SCENE_FENCE 与 unprotected=True。"""
    from musespiral.core.tree.model import NodeMeta
    from musespiral.services.book.store import create_book, create_node, load_node, save_node
    from musespiral.services.fiction.pov_service import audit_node

    create_book(tmp_path, slug="povdemo", title="视角测试")
    nid = create_node(tmp_path, "povdemo", None, NodeMeta(id="", title="第一章", kind="chapter"))["node_id"]
    nv = load_node(tmp_path, "povdemo", nid)
    save_node(tmp_path, "povdemo", nid, "他心里暗暗盘算着另一件事。\n", nv.sha256)
    res = audit_node(tmp_path, "povdemo", nid)
    assert res["unprotected"] is True
    assert any(a["code"] == "MISSING_SCENE_FENCE" for a in res["annotations"])


def test_b2_04_beats_parser_tolerates_prose_missing_id_and_dangling_handoff():
    """B2-04: AI 起节拍容忍前置说明、缺失 id、字符串字数与末拍悬空 handoff。"""
    from musespiral.services.fiction.beats_service import _parse_sheet

    raw = (
        "好的，这是本章节拍表：\n"
        "beats:\n"
        "  - title: 入局\n"
        "    purpose: hook\n"
        "    target_chars: 350字\n"
        "    hook_refs: [nonexistent_hook]\n"
        "    handoff_to_next: 悬空尾巴\n"
    )
    sheet = _parse_sheet(raw, "n000001", known_hooks=set())
    assert sheet.chapter == "n000001"
    assert len(sheet.beats) == 1
    assert sheet.beats[0].id == "b01"
    assert sheet.beats[0].target_chars == 350
    assert sheet.beats[0].handoff_to_next == ""
    assert sheet.beats[0].hook_refs == ()


def test_b3_04_tts_subtitle_punctuation_and_fallback_split():
    """B3-04: WordBoundary 丢弃中文标点时自动按原文补回，无边界事件时按句切分不截断。"""
    from musespiral.services.publish.tts_service import _aggregate_word_cues, _split_text_cues

    src = "本地优先不是口号，而是创作者对数据的主权。今天我们拆解三个关键设计。"
    words = [
        {"text": "本地优先", "start_s": 0.0, "end_s": 0.6},
        {"text": "不是口号", "start_s": 0.6, "end_s": 1.2},
        {"text": "而是创作者对数据的主权", "start_s": 1.2, "end_s": 2.4},
        {"text": "今天我们拆解三个关键设计", "start_s": 2.4, "end_s": 3.8},
    ]
    cues = _aggregate_word_cues(words, max_cue_chars=22, source_text=src)
    joined = "".join(c["text"] for c in cues)
    assert "，" in joined and "。" in joined
    assert all(len(c["text"]) <= 22 for c in cues)

    fallback = _split_text_cues(src, 8.0, max_cue_chars=18)
    assert len(fallback) >= 2
    assert "".join(c["text"] for c in fallback) == src


def test_b3_04_html_stage_cover_topbar_not_duplicate_long_title():
    """B3-04: 封面卡顶栏显示「封面」而非重复渲染超长主标题。"""
    from musespiral.core.video.html_stage import render_slide_stage_html
    from musespiral.core.video.storyboard import StoryboardSlide

    long_title = "为什么2026年所有严肃创作者都在重新审视本地优先工作流与数据主权"
    slide = StoryboardSlide(
        slide_id="s01",
        index=1,
        kind="cover",
        title=long_title,
        subtitle="副标题",
        section_title=long_title,
    )
    html_doc = render_slide_stage_html(slide, total_slides=5)
    assert '<header class="ms-topbar"><span>封面</span>' in html_doc
    assert html_doc.count(long_title) == 2  # 仅 <title> 与 <h1>，顶栏不重复


def test_b3_05_deck_cover_title_split_and_paged_titles_unique(tmp_path: Path):
    """B3-05: 超长封面标题按标点精炼拆分，且多页分页图卡标题互不重复。"""
    from musespiral.core.visual.cards.deck import build_deck_outline

    md = (
        "---\n"
        "title: 本地优先创作工作流完整实战指南：从素材沉淀到多平台分发的全链路方法论\n"
        "---\n\n"
        "导语说明。\n\n"
        "## 核心原则\n\n"
        + ("这是一段用于测试多页自动分页的长正文内容，确保超过单卡一百八十字上限。" * 8)
        + "\n"
    )
    p = tmp_path / "long.md"
    p.write_text(md, encoding="utf-8")
    deck = build_deck_outline(p)
    cover = deck["slides"][0]
    assert cover["title"] == "本地优先创作工作流完整实战指南"
    assert "从素材沉淀到多平台分发的全链路方法论" in cover["subtitle"]
    content_titles = [s["title"] for s in deck["slides"] if s["kind"] == "content"]
    assert len(content_titles) >= 2
    assert len(set(content_titles)) == len(content_titles)


def test_b2_02_video_actions_cancel_import_and_pause(tmp_path: Path, monkeypatch):
    """B2-02 回归：完整穿过 video_actions -> platform._submit -> JobRunner 验证取消终态落为 cancelled。"""
    import time
    from types import SimpleNamespace

    from musespiral.infra.video_encode import VideoCancelledError
    from musespiral.jobs.runner import JobRunner
    from musespiral.studio import actions as studio_actions
    from musespiral.studio import video_actions
    from musespiral.studio.handlers import platform as studio_platform

    article = tmp_path / "demo.md"
    article.write_text("# Demo\n\nhello\n", encoding="utf-8")

    runner = JobRunner()
    monkeypatch.setattr(studio_actions, "_runner", lambda: runner)
    monkeypatch.setattr(studio_platform, "_runner", lambda: runner)

    def _boom(*_args, **_kwargs):
        raise VideoCancelledError("视频渲染已取消")

    monkeypatch.setattr(video_actions.video_service, "render_video", _boom)

    try:
        ctx = SimpleNamespace(root=tmp_path)
        res = video_actions._action_video_render(ctx, {"article": "demo.md", "confirm": True})
        job_id = res["job_id"]
        deadline = time.monotonic() + 5.0
        job = runner.get(job_id)
        while job and job["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.02)
            job = runner.get(job_id)
        assert job is not None
        assert job["status"] == "cancelled", f"期望 cancelled，实际: {job}"
    finally:
        runner.shutdown(wait=True)


def test_b3_05_cjk_26char_cover_title_splits(tmp_path: Path):
    """B3-05 回归：26 码点但视觉超宽的中文含冒号标题仍触发主/副标题拆分。"""
    from musespiral.core.visual.cards.deck import build_deck_outline

    p = tmp_path / "cjk26.md"
    p.write_text(
        '---\ntitle: 别再盲目用"全自动"：AI 创作工作台实测与工程权衡\n---\n\n正文段落。\n',
        encoding="utf-8",
    )
    deck = build_deck_outline(p)
    cover = deck["slides"][0]
    assert cover["title"] == '别再盲目用"全自动"'
    assert "AI 创作工作台实测与工程权衡" in cover["subtitle"]



