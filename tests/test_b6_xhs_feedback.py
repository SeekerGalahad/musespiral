"""Wave 5 / W5-A behavioral tests: B6-1 XHS 3:4 Carousel Deck + B6-3 Audience Feedback Radar.

Zero source-string anchors (strictly behavioral per tests/test_anchor_budget.py).
"""
from __future__ import annotations

import http.client
import io
import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageFont

from musespiral import studio
from musespiral.core.discovery import feedback as fb_core
from musespiral.core.discovery import topic_radar
from musespiral.core.materials import model as mat_model
from musespiral.core.visual.cards import deck as deck_core
from musespiral.infra.ai import AIError
from musespiral.services import (
    feedback_service,
    materials_service,
    topic_radar_service,
    xhs_deck_service,
)
from musespiral.services.publish import pack_service
from musespiral.studio import feedback_actions, xhs_deck_actions
from musespiral.studio.security import _HttpError, _StudioContext


# ── Helpers ────────────────────────────────────────────────────────────────


def _require_scalable_cjk_font() -> None:
    """Pillow 溢出断言依赖**真实可缩放 CJK 字体**的字号度量。

    无中文字体的 Linux（ubuntu CI 默认镜像）会退 Pillow 点阵字体、字号被忽略 →
    文本度量失真、溢出恒不触发（0.9.0 上游 CI 唯一的红点即此，见 0.9.1 修复）。
    CI 必须装 fonts-noto-cjk（.github/workflows/ci.yml）；本机无字体则跳过，
    不该让「开发机缺字体」伪装成通过。
    """
    from musespiral.core.visual.canvas import layout as layout_mod

    if isinstance(layout_mod.load_font(30), ImageFont.FreeTypeFont):
        return
    if os.environ.get("CI"):
        pytest.fail(
            "CI 环境加载不到可缩放中文字体（Pillow 已回退点阵字体）——"
            "请确认 workflow 装了 fonts-noto-cjk"
        )
    pytest.skip("本机无可缩放中文字体：Pillow 回退点阵字体，溢出度量不成立")


def _write_long_article(root: Path, name: str = "long-guide.md", n_sections: int = 16) -> Path:
    lines = [
        "---",
        'title: "长文拆解测试：16 节工程实践"',
        "tags: [工程实践, 小红书, 架构, 效率, 测试, 自动化, 多余标签]",
        "---",
        "",
        "这是首段导语，用于封面副标题测试。清晰简短有钩子。",
        "",
    ]
    for i in range(1, n_sections + 1):
        lines.append(f"## 第{i:02d}节：核心主题{i:02d}")
        lines.append("")
        if i == 3:
            # 超长段 + 多条 bullet 触发自动分页
            lines.append("这是一段非常长的技术说明。" * 25)
            lines.append("")
            for b in range(1, 7):
                lines.append(f"- 要点 {b}：关键细节说明与实测结论")
            lines.append("")
        else:
            lines.append(f"第 {i} 节的正文内容，简明扼要阐述工程方法论与实证结果。")
            lines.append("")
    path = root / name
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _make_ctx(root: Path) -> _StudioContext:
    return _StudioContext(root=root)


# ── B6-1: XHS 3:4 Carousel Deck ───────────────────────────────────────────


class TestXhsDeckCore:
    def test_16_h2_sections_preserve_all_titles_and_paginate(self, tmp_path: Path) -> None:
        art = _write_long_article(tmp_path, n_sections=16)
        deck_data = deck_core.build_deck_outline(art, article_rel=art.name)

        assert deck_data["schema_version"] == 1
        assert deck_data["ratio"] == "3:4"
        assert deck_data["size"] == [1242, 1656]

        slides = deck_data["slides"]
        assert slides[0]["kind"] == "cover"
        assert slides[-1]["kind"] == "ending"
        assert len(slides[-1]["bullets"]) == 6  # MAX_TAGS=6

        # 全部 16 个 H2 标题必须完整保留（绝不 _merge_sections 丢弃）
        all_titles = " ".join(s["title"] for s in slides)
        for i in range(1, 17):
            assert f"第{i:02d}节：核心主题{i:02d}" in all_titles

        # 第 3 节超长正文 + 6 条 bullet 应拆出多张续页
        sec3_slides = [s for s in slides if "第03节：核心主题03" in s["title"]]
        assert len(sec3_slides) >= 2
        for s in sec3_slides:
            assert len(s["bullets"]) <= deck_core.MAX_BULLETS_PER_SLIDE

    def test_pillow_fallback_produces_valid_3x4_png_and_overflow_flag(self, tmp_path: Path) -> None:
        _require_scalable_cjk_font()
        art = _write_long_article(tmp_path, n_sections=3)
        deck_data = deck_core.build_deck_outline(art, article_rel=art.name)

        png_bytes, overflow = deck_core.render_slide_pillow(deck_data["slides"][0], deck_data)
        assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        assert overflow is False
        with Image.open(io.BytesIO(png_bytes)) as img:
            assert img.size == (1242, 1656)
            assert img.mode == "RGB"

        # 构造极端超量文本卡片（超过 30px 缩字后的整页容量），验证 overflow_warn=True
        huge_slide = dict(deck_data["slides"][1])
        huge_slide["body"] = ["超长测试文本用于验证高度溢出检测机制。" * 120]
        huge_png, huge_overflow = deck_core.render_slide_pillow(huge_slide, deck_data)
        assert huge_png.startswith(b"\x89PNG\r\n\x1a\n")
        assert huge_overflow is True

    def test_render_deck_html_contains_all_slides(self, tmp_path: Path) -> None:
        art = _write_long_article(tmp_path, n_sections=2)
        deck_data = deck_core.build_deck_outline(art, article_rel=art.name)
        html_doc = deck_core.render_deck_html(deck_data)
        for slide in deck_data["slides"]:
            assert slide["slide_id"] in html_doc


class TestXhsDeckServiceAndActions:
    def test_build_batch_render_pillow_fallback_and_single_slide_rerender(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        art = _write_long_article(tmp_path, n_sections=3)

        # 模拟无 Playwright 浏览器 → 自动降级 Pillow
        monkeypatch.setattr(
            xhs_deck_service,
            "_try_render_slides_playwright",
            lambda *a, **kw: None,
        )

        built = xhs_deck_service.build_deck(art, article_rel=art.name)
        assert built["ok"] is True
        assert built["mode"] == "deterministic"
        assert xhs_deck_service.deck_json_path(art).is_file()

        rendered = xhs_deck_service.render_deck(art)
        assert rendered["ok"] is True
        assert rendered["renderer"] == "pillow_fallback"
        assert rendered["rendered_n"] == rendered["slides_total"]

        s01_path = xhs_deck_service.slide_png_path(art, "s01")
        s02_path = xhs_deck_service.slide_png_path(art, "s02")
        assert s01_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        s01_before = s01_path.read_bytes()
        s02_before = s02_path.read_bytes()

        # 仅重绘 s02 并修改标题：s02 version 递增、s01 字节零改动
        deck_before = xhs_deck_service.load_deck(art)
        assert deck_before is not None
        s02_v_before = next(s["version"] for s in deck_before["slides"] if s["slide_id"] == "s02")

        rerender = xhs_deck_service.render_single_slide(
            art,
            "s02",
            updates={"title": "修订后的第二页标题", "body": ["全新修订正文，简洁有力。"]},
        )
        assert rerender["ok"] is True
        assert rerender["slide_id"] == "s02"
        assert rerender["version"] == s02_v_before + 1
        assert rerender["renderer"] == "pillow_fallback"
        assert s01_path.read_bytes() == s01_before
        assert s02_path.read_bytes() != s02_before
        assert s02_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    def test_build_deck_ai_mode_and_fallback_on_error(self, tmp_path: Path) -> None:
        art = _write_long_article(tmp_path, n_sections=2)

        def fake_chat_ok(*_a: Any, **_kw: Any) -> str:
            return json.dumps([
                {"kind": "cover", "title": "AI 封面标题", "subtitle": "AI 钩子"},
                {"kind": "content", "title": "AI 要点", "bullets": ["要点一", "要点二"]},
                {"kind": "ending", "title": "点赞收藏", "bullets": ["效率"]},
            ], ensure_ascii=False)

        res_ok = xhs_deck_service.build_deck(art, mode="ai", chat_fn=fake_chat_ok)
        assert res_ok["mode"] == "ai"
        assert res_ok["deck"]["slides"][0]["title"] == "AI 封面标题"

        def fake_chat_fail(*_a: Any, **_kw: Any) -> str:
            raise AIError("mock network down")

        res_fb = xhs_deck_service.build_deck(art, mode="ai", chat_fn=fake_chat_fail)
        assert res_fb["mode"] == "deterministic"
        assert "fallback_reason" in res_fb

    def test_render_deck_cancel_and_busy_guard(self, tmp_path: Path) -> None:
        art = _write_long_article(tmp_path, n_sections=2)
        xhs_deck_service.build_deck(art)

        cancel = threading.Event()
        cancel.set()
        res = xhs_deck_service.render_deck(art, cancel_event=cancel, prefer_playwright=False)
        assert res["cancelled"] is True
        assert res["rendered_n"] == 0

        # 模拟并发占用 → DeckBusyError
        key = xhs_deck_service._lock_key(art)
        with xhs_deck_service._LOCKS_GUARD:
            xhs_deck_service._ACTIVE_RENDERS.add(key)
        try:
            with pytest.raises(xhs_deck_service.DeckBusyError):
                xhs_deck_service.render_deck(art, prefer_playwright=False)
        finally:
            with xhs_deck_service._LOCKS_GUARD:
                xhs_deck_service._ACTIVE_RENDERS.discard(key)

    def test_pack_service_xhs_attaches_deck_slides(self, tmp_path: Path) -> None:
        art = _write_long_article(tmp_path, n_sections=2)
        xhs_deck_service.build_deck(art)
        xhs_deck_service.render_deck(art, prefer_playwright=False)

        pack_dir = pack_service.build_pack(art, "xhs", outdir=tmp_path / "out")
        cards_out = pack_dir / "images-cards"
        assert cards_out.is_dir()
        pngs = sorted(cards_out.glob("*.png"))
        assert len(pngs) >= 4
        assert pngs[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    def test_studio_xhs_deck_handlers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        art = _write_long_article(tmp_path, n_sections=2)
        ctx = _make_ctx(tmp_path)
        monkeypatch.setattr(
            xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None
        )

        # 未构建时 GET 返回 exists=False
        empty = xhs_deck_actions._xhs_deck_payload(ctx, {"article": [art.name]})
        assert empty["ok"] is True and empty["exists"] is False

        # POST build
        built = xhs_deck_actions._action_xhs_deck_build(ctx, {"article": art.name})
        assert built["ok"] is True
        assert len(built["slides"]) >= 4

        # POST render_slide
        one = xhs_deck_actions._action_xhs_deck_render_slide(
            ctx, {"article": art.name, "slide_id": "s01"}
        )
        assert one["ok"] is True
        assert one["version"] == 2
        assert "v=2" in one["png_url"]

        # GET 返回已渲染图片 URL
        loaded = xhs_deck_actions._xhs_deck_payload(ctx, {"article": [art.name]})
        assert loaded["exists"] is True
        assert loaded["slides"][0]["png_exists"] is True
        assert loaded["slide_count"] == len(loaded["slides"])
        assert loaded["slide_hard_max"] == deck_core.XHS_HARD_MAX_SLIDES
        assert loaded["slide_overflow"] is False  # 2 节短文：不越限

    def test_deterministic_deck_reports_slide_overflow_without_truncating(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """D3 回归：确定性拆卡**不截断**（设计「绝不丢弃任何 H2 标题」），越限只报读面字段。"""
        art = _write_long_article(tmp_path, n_sections=16)
        ctx = _make_ctx(tmp_path)
        monkeypatch.setattr(
            xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None
        )
        built = xhs_deck_actions._action_xhs_deck_build(ctx, {"article": art.name})
        assert built["slide_count"] == len(built["slides"])
        assert built["slide_count"] > built["slide_hard_max"]
        assert built["slide_hard_max"] == deck_core.XHS_HARD_MAX_SLIDES
        assert built["slide_overflow"] is True
        titles = " ".join(str(s.get("title") or "") for s in built["slides"])
        for i in range(1, 17):  # 16 个 H2 一个不少
            assert f"第{i:02d}节：核心主题{i:02d}" in titles

    def test_slide_png_url_is_served_by_media_route(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """D1 回归：载荷里的 `png_url` 必须真能取到字节。

        0.9.0 把它拼成不存在的 `/api/file?path=`（界面缩略图/讲解视频全裂），
        而旧测试只断言「URL 里含 v=2」——字符串形态对不上真实路由。这里按前端
        拿到的 URL 起回环服务器真取一次。
        """
        monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
        art = _write_long_article(tmp_path, n_sections=2)
        ctx = _make_ctx(tmp_path)
        monkeypatch.setattr(
            xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None
        )
        xhs_deck_actions._action_xhs_deck_build(ctx, {"article": art.name})
        one = xhs_deck_actions._action_xhs_deck_render_slide(
            ctx, {"article": art.name, "slide_id": "s01"}
        )
        assert one["png_url"].startswith("/media/")
        assert "v=2" in one["png_url"]
        loaded = xhs_deck_actions._xhs_deck_payload(ctx, {"article": [art.name]})
        urls = [s["png_url"] for s in loaded["slides"] if s["png_exists"]]
        assert urls and all(u.startswith("/media/") for u in urls)

        httpd = studio.make_server(tmp_path, port=0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            for url in (one["png_url"], urls[0]):
                host, port = httpd.server_address[:2]
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                conn.request("GET", url)
                resp = conn.getresponse()
                body = resp.read()
                ctype = resp.getheader("Content-Type") or ""
                conn.close()
                assert resp.status == 200, f"{url} → HTTP {resp.status}"
                assert ctype.startswith("image/png"), f"{url} → Content-Type {ctype}"
                assert body.startswith(b"\x89PNG\r\n\x1a\n"), f"{url} 不是 PNG 字节流"
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)


# ── B6-3: Audience Feedback Importer & Topic Radar Feedback Loop ──────────


class TestFeedbackRadarCore:
    def test_parse_text_with_danmaku_timestamps_and_peak(self) -> None:
        raw = "\n".join([
            "666",
            "支持",
            "已三连",
            "[04:12] 这里 FFmpeg 报错找不到 libass 怎么办？",
            "[04:18] 同问，macOS 上 ffmpeg 8.1 怎么烧录字幕？",
            "[04:25] 字幕烧录报错太坑了，求一个不依赖 libass 的教程！",
            "[04:29] 请问 ffmpeg 字幕用 Pillow 叠加会不会很慢？",
            "请问有没有完整的安装配置教程？",
            "请问有没有完整的安装配置教程！",  # 近重复
        ])
        comments = fb_core.parse_feedback(raw, platform="bilibili")
        assert len(comments) == 9

        deduped, noise_n = fb_core.filter_comments(comments)
        assert noise_n == 3  # 666 / 支持 / 已三连
        assert len(deduped) == 5  # 2 条近重复合并为 1

        insights_1 = fb_core.extract_insights(comments, platform="bilibili")
        insights_2 = fb_core.extract_insights(comments, platform="bilibili")
        assert [i.to_dict() for i in insights_1] == [i.to_dict() for i in insights_2]
        assert any(i.kind == "danmaku_peak" and i.timestamp_s == 240 for i in insights_1)
        assert any(i.kind == "question" for i in insights_1)

    def test_parse_json_bilibili_and_generic_and_csv(self) -> None:
        bili_json = json.dumps({
            "data": {
                "replies": [
                    {"content": {"message": "请问怎么解决 Docker 镜像拉取超时？"}, "like": 25, "member": {"uname": "alice"}},
                    {"content": {"message": "6666"}, "like": 1, "member": {"uname": "bot"}},
                ]
            }
        }, ensure_ascii=False)
        parsed_json = fb_core.parse_feedback(bili_json, fmt="json", platform="bilibili")
        assert len(parsed_json) == 2
        assert parsed_json[0].likes == 25
        assert parsed_json[0].author == "alice"

        csv_text = "评论内容,点赞数,时间点,作者\n请问如何配置本地知识库索引？,18,02:30,bob\n太强了,2,00:10,c\n"
        parsed_csv = fb_core.parse_feedback(csv_text, fmt="csv", platform="xhs")
        assert len(parsed_csv) == 2
        assert parsed_csv[0].timestamp_s == 150
        assert parsed_csv[0].likes == 18

    def test_topic_radar_candidates_backward_compat_and_fourth_leg(self) -> None:
        radar = [{"material_id": "m1", "title": "开源 AI Agent 框架评测", "score": 78, "grade": "A"}]
        kb = [{"path": "docs/a.md", "title": "维表建模方法论", "score": 65}]
        stars = [{"material_id": "m2", "title": "本地向量检索对比"}]

        # 不传 feedback_items：与原三源输出逐字节一致
        baseline = topic_radar.candidates(radar, kb, stars, published_titles=[])
        with_none = topic_radar.candidates(radar, kb, stars, published_titles=[], feedback_items=None)
        assert json.dumps(baseline, ensure_ascii=False) == json.dumps(with_none, ensure_ascii=False)
        assert all(r["kind"] != "feedback" for r in baseline)

        # 传入 feedback_items：进入候选并携带正确 kind / reasons / 确定性顺序
        fb_items = [
            {
                "material_id": "fb_01",
                "title": "macOS FFmpeg 8.1 字幕烧录踩坑指南",
                "count": 6,
                "platform": "bilibili",
                "high_intent": True,
            }
        ]
        out1 = topic_radar.candidates(radar, kb, stars, published_titles=[], feedback_items=fb_items)
        out2 = topic_radar.candidates(radar, kb, stars, published_titles=[], feedback_items=fb_items)
        assert json.dumps(out1, ensure_ascii=False) == json.dumps(out2, ensure_ascii=False)

        fb_rows = [r for r in out1 if r["kind"] == "feedback"]
        assert len(fb_rows) == 1
        assert fb_rows[0]["score"] == 85  # 45 + 6*5 + 10
        assert "受众高频追问 (6 条)" in fb_rows[0]["reasons"]
        assert "来源: bilibili" in fb_rows[0]["reasons"]


class TestFeedbackServiceAndRadarIntegration:
    def test_import_persists_idempotently_and_feeds_topic_radar_snapshot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
        articles_root = tmp_path / "articles"
        articles_root.mkdir()

        raw = "\n".join([
            "[01:10] 请问如何在离线环境下渲染小红书多页图卡？",
            "[01:15] 同求离线渲染小红书图卡教程，没有 Playwright 怎么办？",
            "[01:22] 离线渲染图卡报错怎么解决？",
            "666",
            "收藏了",
        ])

        res1 = feedback_service.import_feedback(raw, platform="bilibili", use_ai=False, persist=True)
        assert res1["ok"] is True
        assert res1["mode"] == "deterministic"
        assert res1["filtered_noise"] == 2
        assert res1["persisted"]["added"] >= 1
        assert res1["persisted"]["skipped"] == 0

        # 保持 MATERIAL_TYPES 7 元不变式：落库为 type="text" + sub_type="audience_feedback"
        assert len(mat_model.MATERIAL_TYPES) == 7
        stored = materials_service.query(sub_type="audience_feedback", enabled=True)
        assert len(stored) == res1["persisted"]["added"]
        assert all(m["type"] == "text" for m in stored)

        # 重复导入完全幂等
        res2 = feedback_service.import_feedback(raw, platform="bilibili", use_ai=False, persist=True)
        assert res2["persisted"]["added"] == 0
        assert res2["persisted"]["skipped"] == res1["persisted"]["added"]

        # topic_radar_service.run_snapshot 自动把受众反馈汇入候选列表
        snap = topic_radar_service.run_snapshot(
            articles_root=articles_root,
            use_ai=False,
            now="2026-12-03T10:00:00",
        )
        fb_cands = [c for c in snap["candidates"] if c["kind"] == "feedback"]
        assert len(fb_cands) >= 1
        assert snap["inputs"]["feedback_n"] == len(stored)

    def test_studio_feedback_import_handler_text_file_and_validation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
        ctx = _make_ctx(tmp_path)

        with pytest.raises(_HttpError) as exc_info:
            feedback_actions._action_feedback_import(ctx, {})
        assert exc_info.value.code == 400

        with pytest.raises(_HttpError) as exc_info2:
            feedback_actions._action_feedback_import(ctx, {"text": "请问怎么用？", "format": "xml"})
        assert exc_info2.value.code == 400

        csv_file = tmp_path / "comments.csv"
        csv_file.write_text(
            "content,likes\n请问怎么批量导出多平台物料包？,15\n不错,1\n",
            encoding="utf-8",
        )
        res = feedback_actions._action_feedback_import(
            ctx, {"file": "comments.csv", "platform": "xhs"}
        )
        assert res["ok"] is True
        assert res["filtered_noise"] == 1
        assert res["persisted"]["added"] >= 1
