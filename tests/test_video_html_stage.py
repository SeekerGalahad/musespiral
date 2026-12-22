"""Wave 3 · Phase 3B：讲解视频 V2 声明式 HTML 动效舞台离线测试。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from musespiral.core.video.html_stage import (
    DEFAULT_ENTRANCE_S,
    DEFAULT_MOTION_FPS,
    assert_zero_external_urls,
    merge_brand_palette,
    normalize_render_mode,
    plan_motion_frames,
    render_slide_stage_html,
    template_name_for_slide,
)
from musespiral.core.video.storyboard import StoryboardSlide
from musespiral.infra import video_encode, video_stage_render
from musespiral.services import video_service
from musespiral.services.publish import tts_service


def _u(scheme: str, host: str, path: str) -> str:
    return f"{scheme}://{host}{path}"


def test_normalize_render_mode() -> None:
    assert normalize_render_mode(None) == "pillow"
    assert normalize_render_mode("") == "pillow"
    assert normalize_render_mode("pillow") == "pillow"
    assert normalize_render_mode("HTML_MOTION") == "html_motion"
    with pytest.raises(ValueError, match="不支持的视频渲染模式"):
        normalize_render_mode("after_effects")


def test_plan_motion_frames_deterministic_schedule() -> None:
    plan = plan_motion_frames(4.0, entrance_s=DEFAULT_ENTRANCE_S, fps=DEFAULT_MOTION_FPS)
    # 0.6s * 15fps = 9 entrance frames + 1 steady frame = 10
    assert len(plan) == 10
    times = [t for t, _ in plan]
    assert times[0] == 0.0
    assert times[-1] == pytest.approx(0.6)
    assert times == sorted(times)
    total_hold = sum(h for _, h in plan)
    assert abs(total_hold - 4.0) <= 0.005

    # 超短卡退化为单帧稳态
    short_plan = plan_motion_frames(0.08)
    assert len(short_plan) == 1
    assert short_plan[0][1] == pytest.approx(0.08)


@pytest.mark.parametrize(
    ("kind", "expected_tpl"),
    [
        ("cover", "title_impact"),
        ("content", "progressive_points"),
        ("code", "progressive_points"),
        ("ending", "highlight_quote"),
    ],
)
@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])
def test_render_three_templates_and_ratios(
    kind: str, expected_tpl: str, size: tuple[int, int]
) -> None:
    slide = StoryboardSlide(
        slide_id="s01",
        index=1,
        kind=kind,
        title="测试标题 <script>alert(1)</script>",
        subtitle="副标题",
        paragraphs=["第一段说明文字"],
        bullets=["要点一", "要点二"],
        code="print('hi')" if kind == "code" else "",
        tags=["AI", "效率"] if kind == "ending" else [],
        section_title="核心章节",
    )
    assert template_name_for_slide(slide) == expected_tpl
    doc = render_slide_stage_html(slide, size=size, total_slides=4, t_sec=0.2)
    assert f'data-template="{expected_tpl}"' in doc
    assert f"width: {size[0]}px; height: {size[1]}px;" in doc
    assert "animation-play-state: paused;" in doc
    assert "animation-delay: calc(var(--d, 0s) - var(--t, 0s));" in doc
    assert "window.__msSetStageTime" in doc
    assert "--t: 0.2000s;" in doc
    # XSS 严格转义
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in doc
    # 零外链门禁
    assert_zero_external_urls(doc)


def test_brand_kit_palette_override_and_css_safety() -> None:
    pal = merge_brand_palette(
        {"primary": "#2563eb"},
        {
            "primary_color": "#D97706",
            "accent_color": "javascript:alert(1)",
            "bg_color": "#FFFDF8",
            "watermark_text": "MuseSpiral Studio",
        },
    )
    assert pal["primary"] == "#D97706"
    assert pal["bg"] == "#FFFDF8"
    assert pal["accent"] == "#2563eb"  # 非法色值被忽略，回落安全值
    assert pal["watermark"] == "MuseSpiral Studio"

    bad_html = f'<script src="{_u("https", "cdn.example.org", "/app.js")}"></script>'
    with pytest.raises(ValueError, match="外部资源引用"):
        assert_zero_external_urls(bad_html)


def test_brand_kit_canonical_schema_applied_in_html_stage() -> None:
    """对抗审查 P0：标准 brand_kit.py schema (palette/fonts/watermark) 必须真实生效。"""
    canonical_kit = {
        "id": "editorial-ink",
        "name": "墨纸专栏",
        "palette": {
            "bg": "#181614",
            "surface": "#25221E",
            "ink": "#F5F1EB",
            "accent": "#E05A47",
        },
        "fonts": {
            "heading": "Songti SC, serif",
            "body": "Noto Sans SC, sans-serif",
        },
        "watermark": "墨纸观察",
    }
    pal = merge_brand_palette({"primary": "#2563eb"}, canonical_kit)
    assert pal["bg"] == "#181614"
    assert pal["surface"] == "#25221E"
    assert pal["text"] == "#F5F1EB"
    assert pal["primary"] == "#E05A47"
    assert pal["accent"] == "#E05A47"
    assert pal["font_family"] == "Noto Sans SC, sans-serif"
    assert pal["watermark"] == "墨纸观察"

    slide = StoryboardSlide(slide_id="s01", index=1, kind="cover", title="封面")
    html_doc = render_slide_stage_html(slide, brand_kit=canonical_kit)
    assert "--bg: #181614;" in html_doc
    assert "--primary: #E05A47;" in html_doc
    assert "Noto Sans SC, sans-serif" in html_doc
    assert "墨纸观察" in html_doc


def _patch_offline_av(monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]) -> None:
    def _fake_tts(text: str, *, voice: Any = None, rate: Any = None, out_path: Path) -> dict[str, Any]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"ID3-FAKE-MP3")
        return {
            "duration_s": 2.4,
            "words": [{"text": text[:4], "start_s": 0.0, "end_s": 1.0}],
            "cues": [{"start_s": 0.0, "end_s": 2.2, "text": text[:16]}],
        }

    def _fake_silence(dur_s: float, out_path: Path, **_kw: Any) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"ID3-SILENCE")
        return out_path

    def _fake_concat(paths: list[Path], out_path: Path, **_kw: Any) -> Path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"ID3-MERGED")
        return out_path

    def _fake_probe(path: str | Path) -> dict[str, Any]:
        name = Path(path).name
        if name == "merged.mp3":
            return {"duration_s": 7.6, "audio_duration_s": 7.6}
        return {"duration_s": 2.4, "audio_duration_s": 2.4}

    def _fake_encode(
        frame_entries: list[tuple[Path, float]],
        audio_path: str | Path,
        out_path: str | Path,
        **_kw: Any,
    ) -> dict[str, Any]:
        captured["frame_entries"] = list(frame_entries)
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        total_v = round(sum(d for _, d in frame_entries), 3)
        return {
            "output": str(target),
            "duration_s": total_v,
            "video_duration_s": total_v,
            "audio_duration_s": 7.6,
            "video_codec": "h264",
            "audio_codec": "aac",
            "bytes": target.stat().st_size,
        }

    monkeypatch.setattr(tts_service, "synthesize_timed", _fake_tts)
    monkeypatch.setattr(video_encode, "generate_silence_mp3", _fake_silence)
    monkeypatch.setattr(video_encode, "concat_audio_mp3", _fake_concat)
    monkeypatch.setattr(video_encode, "probe_media", _fake_probe)
    monkeypatch.setattr(video_encode, "encode_video", _fake_encode)


def test_html_motion_graceful_fallback_when_playwright_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    article = tmp_path / "demo.md"
    article.write_text(
        "---\ntitle: 动效回退测试\n---\n\n## 第一节\n\n这是测试正文。\n",
        encoding="utf-8",
    )
    captured: dict[str, Any] = {}
    _patch_offline_av(monkeypatch, captured)

    def _raise_unavailable(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise video_stage_render.PlaywrightUnavailableError("Chromium 未安装")

    monkeypatch.setattr(video_stage_render, "render_stage_batch", _raise_unavailable)

    res = video_service.render_video(article, render_mode="html_motion")
    assert res["render_mode"] == "html_motion"
    assert res["renderer"] == "pillow_fallback"
    assert "Chromium 未安装" in str(res["fallback_reason"])
    assert Path(res["output"]).is_file()
    assert abs(sum(d for _, d in captured["frame_entries"]) - 7.6) <= 0.2


def test_html_motion_success_pipeline_and_av_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    article = tmp_path / "motion.md"
    article.write_text(
        "---\ntitle: 动效舞台成功测试\n---\n\n## 要点\n\n- 第一条要点\n- 第二条要点\n",
        encoding="utf-8",
    )
    captured: dict[str, Any] = {}
    _patch_offline_av(monkeypatch, captured)

    def _fake_stage_batch(
        tasks: list[dict[str, Any]], *, size: tuple[int, int], **_kw: Any
    ) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for item in tasks:
            written: list[Path] = []
            for p in item["out_paths"]:
                img = Image.new("RGB", (320, 180), (251, 249, 245))
                p.parent.mkdir(parents=True, exist_ok=True)
                img.save(p, format="PNG")
                written.append(p)
            out[item["slide_id"]] = {"overflow": False, "frames": written}
        return out

    monkeypatch.setattr(video_stage_render, "render_stage_batch", _fake_stage_batch)

    res = video_service.render_video(article, render_mode="html_motion")
    assert res["render_mode"] == "html_motion"
    assert res["renderer"] == "html_motion"
    assert res["fallback_reason"] is None
    # 入场动效关键帧已被编排进 concat 帧序列（显著多于静态每卡 1-2 帧）
    entries = captured["frame_entries"]
    assert len(entries) >= res["slides_count"] * 5
    # 音画同步误差 <= 0.2s
    assert abs(sum(d for _, d in entries) - 7.6) <= 0.2


def test_render_video_rejects_invalid_render_mode(tmp_path: Path) -> None:
    article = tmp_path / "bad.md"
    article.write_text("# Hi\n\nBody\n", encoding="utf-8")
    with pytest.raises(video_service.VideoServiceError, match="不支持的视频渲染模式"):
        video_service.render_video(article, render_mode="invalid_mode")


def test_video_render_submit_conflict_when_same_article_job_queued(tmp_path: Path, monkeypatch) -> None:
    """回归（T7-B4 竞态）：同文章首个 video_render 仍 queued/running 时，第二次提交必须 409。"""
    from types import SimpleNamespace

    from musespiral.jobs.runner import JobRunner
    from musespiral.studio import video_actions
    from musespiral.studio.security import _HttpError

    art = tmp_path / "post.md"
    art.write_text("---\ntitle: 并发测试\n---\n\n## 第一节\n\n正文。\n", encoding="utf-8")
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    runner = JobRunner(max_workers=1)
    runner.startup()
    # 预置一条同文章 queued/未完成的 video_render 行（模拟 worker 尚未进入 render_video 的窗口）
    runner.store.create("video_render", {"article": "post.md", "ratio": "16:9", "theme": "lapis", "render_mode": "html_motion"})
    monkeypatch.setattr("musespiral.studio.handlers.platform._RUNNER", runner)
    ctx = SimpleNamespace(root=tmp_path)
    try:
        with pytest.raises(_HttpError) as ei:
            video_actions._action_video_render(
                ctx,  # type: ignore[arg-type]
                {"confirm": True, "article": "post.md", "ratio": "16:9", "render_mode": "html_motion"},
            )
        assert ei.value.code == 409
        assert "正在渲染视频中" in ei.value.message
    finally:
        runner.shutdown(wait=False)


def test_orphan_running_video_job_recovered_on_restart_clears_409_lock(tmp_path: Path, monkeypatch) -> None:
    """Phase 5A S2（DEF-01）：进程崩溃残留 running/queued 的 video_render 行，重启后 startup 恢复并解除 409。"""
    from types import SimpleNamespace

    from musespiral.jobs.store import JobStore
    from musespiral.studio import video_actions
    from musespiral.studio.handlers import platform as platform_mod

    art = tmp_path / "post.md"
    art.write_text("---\ntitle: 重启恢复测试\n---\n\n## 第一节\n\n正文。\n", encoding="utf-8")
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))

    # 模拟崩溃残留：直接往 jobs.jsonl 写入一条 running 态的 video_render 孤儿记录
    store = JobStore()
    orphan = store.create("video_render", {"article": "post.md", "ratio": "16:9", "theme": "lapis"})
    store.update(orphan["id"], status="running")
    assert store.get(orphan["id"])["status"] == "running"

    # 模拟 Studio 重启：重置全局 _RUNNER，下一次 _action_video_render 经 _runner() 自动触发 startup()
    platform_mod._reset_runner()
    monkeypatch.setattr(
        video_service,
        "render_video",
        lambda *_a, **_kw: {
            "output": str(tmp_path / "post.video" / "out.mp4"),
            "storyboard": str(tmp_path / "post.video" / "storyboard.json"),
            "srt": str(tmp_path / "post.video" / "subtitles.srt"),
            "ratio": "16:9",
            "render_mode": "pillow",
            "renderer": "pillow",
            "fallback_reason": None,
            "slides_count": 1,
            "cues_count": 1,
            "unmapped_count": 0,
            "duration_s": 1.0,
            "bytes": 16,
        },
    )
    ctx = SimpleNamespace(root=tmp_path)
    try:
        res = video_actions._action_video_render(
            ctx,  # type: ignore[arg-type]
            {"confirm": True, "article": "post.md", "ratio": "16:9", "render_mode": "pillow"},
        )
        assert res["ok"] is True and res["job_id"] != orphan["id"]
        # 孤儿任务已被 startup() 置为 failed
        recovered = JobStore().get(orphan["id"])
        assert recovered is not None and recovered["status"] == "failed"
    finally:
        platform_mod._reset_runner()


def test_visual_design_optional_param_returns_200_without_breaking_default_404(tmp_path: Path) -> None:
    """Phase 5A S2（DEF-05）：GET /api/visual/design?optional=1 无稿回 200 exists:False，默认仍 404。"""
    from types import SimpleNamespace

    from musespiral.studio.security import _HttpError
    from musespiral.studio.visual_payload import _visual_design_payload

    art = tmp_path / "demo.md"
    art.write_text("---\ntitle: 测试\n---\n\n正文。\n", encoding="utf-8")
    ctx = SimpleNamespace(root=tmp_path)

    with pytest.raises(_HttpError) as ei:
        _visual_design_payload(ctx, {"article": ["demo.md"]})  # type: ignore[arg-type]
    assert ei.value.code == 404

    opt = _visual_design_payload(ctx, {"article": ["demo.md"], "optional": ["1"]})  # type: ignore[arg-type]
    assert opt["ok"] is True and opt["exists"] is False and opt["design"] is None

