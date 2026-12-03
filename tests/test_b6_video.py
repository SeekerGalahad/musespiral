"""Wave 5 / W5-B (B6-2 Track B V1 确定性文章→讲解视频) 行为测试。

覆盖设计正典 §4.2 / §7.1 全部验收面（零源码字符串锚，纯行为断言）：
  - L1 storyboard：多 H2 切节不丢标题、16:9/9:16 分页、纯代码块估时停留不崩、unmapped 显式登记、SRT 往返；
  - L1 frame_burn：Pillow 底图渲染 + 底部 18% 安全区字幕条与进度条烙帧；
  - L2 tts_service.synthesize_timed：WordBoundary 时间戳聚合成 ≤22 字 Cue、原子落盘 MP3；
  - L0 infra/video_encode：真机 ffmpeg 8.1（无 libass/drawtext）封装 H.264+AAC MP4 + ffprobe 音画时长差 ≤0.2s；
  - L2 video_service：端到端合成（含纯代码文章与 external_audio+external_srt 退路）、渲染不改原文、
    显式 attach_video 写回 frontmatter.media + 5 槽备份、零改动对接 pack_service._build_video_pack；
  - L3 Studio 路由与扫描排除：GET /api/video/status、POST /api/action/video_render、POST /api/video/attach、
    scan.py 排除 *.video/ 与 *.xhs_deck/。
"""
from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path

import frontmatter
import pytest
from PIL import Image

from musespiral import studio
from musespiral.core.content.parser import parse_article
from musespiral.core.video.frame_burn import burn_subtitle_frame, render_slide_base_pillow
from musespiral.core.video.storyboard import (
    build_storyboard,
    estimate_silent_duration,
    parse_srt,
    render_srt,
    render_storyboard_markdown,
)
from musespiral.core.visual.cards.templates import RATIOS, card_size
from musespiral.infra import video_encode
from musespiral.services import video_service
from musespiral.services.publish import pack_service, tts_service
from musespiral.studio.scan import _iter_article_files

HAS_FFMPEG = bool(video_encode.find_binary("ffmpeg") and video_encode.find_binary("ffprobe"))


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


def _write_article(root: Path, name: str, content: str) -> Path:
    p = root / name
    p.write_text(content, encoding="utf-8")
    return p


def _fake_timed_tts_factory(monkeypatch: pytest.MonkeyPatch):
    """用真实短静音 MP3 + 确定性 WordBoundary 替换 tts_service.synthesize_timed（零外部网络）。"""

    def _fake_synthesize_timed(
        text: str,
        voice: str | None = None,
        rate: str | None = None,
        *,
        out_path: str | Path,
        max_cue_chars: int = 22,
    ) -> dict:
        target = Path(out_path)
        dur = 1.2
        video_encode.generate_silence_mp3(dur, target)
        clean = " ".join(text.strip().splitlines()).strip()
        cue_text = clean[:max_cue_chars] if clean else "测试字幕"
        return {
            "output": str(target),
            "voice": voice or "zh-CN-YunxiNeural",
            "rate": rate or "+0%",
            "bytes": target.stat().st_size,
            "chars": len(text),
            "duration_s": dur,
            "words": [{"text": cue_text, "start_s": 0.05, "end_s": 1.1}],
            "cues": [{"index": 1, "start_s": 0.05, "end_s": 1.1, "text": cue_text}],
        }

    monkeypatch.setattr(tts_service, "synthesize_timed", _fake_synthesize_timed)


# ── 1. L1 Storyboard & Templates ─────────────────────────────────────────


def test_templates_ratios_include_video_specs() -> None:
    assert RATIOS["3:4"] == (1242, 1656)
    assert RATIOS["4:5"] == (1242, 1553)
    assert card_size("16:9") == (1920, 1080)
    assert card_size("9:16") == (1080, 1920)


def test_storyboard_preserves_all_h2_sections_and_records_unmapped(tmp_path: Path) -> None:
    sections = "\n\n".join(
        f"## 第 {i} 节核心概念\n\n这是第 {i} 节的正文讲解内容，用来验证分镜不会静默合并或丢失标题。"
        for i in range(1, 9)
    )
    md = (
        "---\n"
        "title: 深度解析确定性视频流水线\n"
        "digest: 零 LLM 也能把技术长文变成带字幕讲解视频\n"
        "tags: [工程, 视频]\n"
        "---\n\n"
        f"{sections}\n\n"
        "| 指标 | 数值 |\n|---|---|\n| 延迟 | 15ms |\n\n"
        "![架构图](arch.png)\n"
    )
    art_path = _write_article(tmp_path, "demo.md", md)
    sb = build_storyboard(parse_article(art_path), article_rel="demo.md", ratio="16:9")

    assert sb.size == (1920, 1080)
    assert sb.slides[0].kind == "cover"
    assert sb.slides[-1].kind == "ending"
    slide_titles = {s.title for s in sb.slides}
    for i in range(1, 9):
        assert f"第 {i} 节核心概念" in slide_titles

    unmapped_types = {u["type"] for u in sb.unmapped}
    assert "table" in unmapped_types
    assert "image" in unmapped_types

    md_script = render_storyboard_markdown(sb)
    assert "深度解析确定性视频流水线" in md_script
    assert "未进片元素" in md_script


def test_storyboard_pure_code_article_does_not_crash(tmp_path: Path) -> None:
    md = (
        "---\n"
        "title: 纯代码片段\n"
        "---\n\n"
        "```python\n"
        "def add(a: int, b: int) -> int:\n"
        "    return a + b\n"
        "```\n"
    )
    art_path = _write_article(tmp_path, "code_only.md", md)
    sb = build_storyboard(parse_article(art_path), article_rel="code_only.md", ratio="9:16")

    assert sb.size == (1080, 1920)
    code_slides = [s for s in sb.slides if s.kind == "code"]
    assert len(code_slides) == 1
    assert code_slides[0].speech_text == ""
    assert 3.0 <= code_slides[0].silent_duration_s <= 30.0
    assert estimate_silent_duration(4) == 3.0
    assert estimate_silent_duration(200) == 30.0


def test_srt_render_and_parse_roundtrip() -> None:
    cues = [
        {"index": 1, "start_s": 0.1, "end_s": 2.35, "text": "第一句字幕讲解"},
        {"index": 2, "start_s": 2.5, "end_s": 5.0, "text": "第二句补充说明"},
    ]
    srt_text = render_srt(cues)
    parsed = parse_srt(srt_text)
    assert len(parsed) == 2
    assert parsed[0]["text"] == "第一句字幕讲解"
    assert abs(parsed[0]["start_s"] - 0.1) < 0.01
    assert abs(parsed[1]["end_s"] - 5.0) < 0.01


# ── 2. L1 Pillow Frame Burn ──────────────────────────────────────────────


def test_pillow_base_and_subtitle_burn_modify_safe_zone(tmp_path: Path) -> None:
    art_path = _write_article(
        tmp_path,
        "sub.md",
        "---\ntitle: 字幕测试\n---\n\n## 要点\n\n一段用于测试底图与字幕烙帧的文字。\n",
    )
    sb = build_storyboard(parse_article(art_path), ratio="16:9")
    base = render_slide_base_pillow(sb.slides[1], size=(1920, 1080), total_slides=len(sb.slides))
    assert base.size == (1920, 1080)
    assert base.mode == "RGB"

    burned = burn_subtitle_frame(
        base,
        "这是一条测试字幕，用来验证底部安全区圆角半透明字幕框与进度条正常绘制。",
        progress=0.5,
        accent_color="#2563eb",
    )
    assert burned.size == (1920, 1080)
    assert burned.mode == "RGB"
    # 底部 18% 安全区像素应因字幕条与进度条而发生变化
    crop_box = (0, int(1080 * 0.82), 1920, 1080)
    assert base.crop(crop_box).tobytes() != burned.crop(crop_box).tobytes()


# ── 3. L2 synthesize_timed (Mocked edge_tts) ─────────────────────────────


def test_synthesize_timed_aggregates_word_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import edge_tts

    mp3_bytes = b"\xff\xfb\x90\x00" + b"\x22" * 200

    class _TimedCommunicate:
        def __init__(self, text: str, voice: str, *, rate: str = "+0%", boundary: str = "WordBoundary") -> None:
            self.boundary = boundary

        def stream_sync(self):
            yield {"type": "audio", "data": mp3_bytes[:100]}
            yield {"type": "WordBoundary", "offset": 0, "duration": 5_000_000, "text": "确定性流水线"}
            yield {"type": "WordBoundary", "offset": 5_000_000, "duration": 5_000_000, "text": "非常稳定。"}
            yield {"type": "audio", "data": mp3_bytes[100:]}
            yield {"type": "WordBoundary", "offset": 12_000_000, "duration": 8_000_000, "text": "第二句继续讲解。"}

    monkeypatch.setattr(edge_tts, "Communicate", _TimedCommunicate)

    out_mp3 = tmp_path / "s01.mp3"
    res = tts_service.synthesize_timed(
        "确定性流水线非常稳定。第二句继续讲解。",
        voice="zh-CN-YunxiNeural",
        rate="+0%",
        out_path=out_mp3,
        max_cue_chars=22,
    )
    assert out_mp3.is_file()
    assert res["bytes"] == len(mp3_bytes)
    assert res["duration_s"] == pytest.approx(2.0, abs=0.05)
    assert len(res["words"]) == 3
    assert len(res["cues"]) == 2
    assert res["cues"][0]["text"] == "确定性流水线非常稳定。"
    assert res["cues"][1]["text"] == "第二句继续讲解。"


# ── 4. L0 FFmpeg Video Encode (Real ffmpeg 8.1 + ffprobe) ────────────────


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_real_ffmpeg_encode_and_ffprobe_sync(tmp_path: Path) -> None:
    f1 = tmp_path / "f1.png"
    f2 = tmp_path / "f2.png"
    Image.new("RGB", (640, 360), (240, 244, 248)).save(f1, format="PNG")
    Image.new("RGB", (640, 360), (220, 232, 245)).save(f2, format="PNG")

    audio = video_encode.generate_silence_mp3(2.0, tmp_path / "audio.mp3")
    out_mp4 = tmp_path / "out.mp4"
    probe = video_encode.encode_video(
        [(f1, 1.0), (f2, 1.0)],
        audio,
        out_mp4,
        fps=15,
        tolerance_s=0.2,
    )
    assert out_mp4.is_file()
    assert probe["video_codec"] == "h264"
    assert probe["audio_codec"] == "aac"
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2

    # 故意制造音画时长差 > 0.2s，校验显式报 VideoEncodeError
    with pytest.raises(video_encode.VideoEncodeError):
        video_encode.encode_video(
            [(f1, 0.4)],
            audio,
            tmp_path / "bad.mp4",
            fps=15,
            tolerance_s=0.2,
        )


# ── 5. L2 End-to-End Pipeline + Attach + Pack + Studio ───────────────────


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_end_to_end_render_attach_and_video_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_timed_tts_factory(monkeypatch)
    art = _write_article(
        tmp_path,
        "explainer.md",
        (
            "---\n"
            "title: 确定性讲解视频实战\n"
            "digest: 不依赖 libass 也能输出清晰中文字幕 MP4\n"
            "tags: [技术, 视频]\n"
            "---\n\n"
            "## 为什么不用 drawtext\n\n"
            "本机 Homebrew 编译的 ffmpeg 缺少 libass 与 drawtext，改用 Pillow 烙字幕帧更稳。\n\n"
            "```python\n"
            "print('hello video')\n"
            "```\n\n"
            "| 列A | 列B |\n|---|---|\n| 1 | 2 |\n"
        ),
    )
    original_bytes = art.read_bytes()

    res = video_service.render_video(art, ratio="16:9", use_playwright=False)
    mp4 = Path(res["output"])
    vdir = video_service.video_dir_for(art)

    assert mp4.is_file()
    assert (vdir / "storyboard.json").is_file()
    assert (vdir / "分镜脚本.md").is_file()
    assert (vdir / "subtitles.srt").is_file()
    assert (vdir / "unmapped.json").is_file()
    assert res["renderer"] == "pillow_fallback"
    assert res["video_codec"] == "h264"
    assert res["audio_codec"] == "aac"
    # 渲染完成绝不自动修改原文
    assert art.read_bytes() == original_bytes

    probe = video_encode.probe_media(mp4)
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2

    # 扫描排除：*.video/ 与 *.xhs_deck/ 内的 .md 不进文章队列
    xhs_dir = tmp_path / "explainer.xhs_deck"
    xhs_dir.mkdir()
    (xhs_dir / "outline.md").write_text("# 不应入队列\n", encoding="utf-8")
    scanned = _iter_article_files(tmp_path)
    assert scanned == [art.resolve()]

    # 显式 attach_video → 5 槽备份 + frontmatter.media + 章节锚 + 素材库登记
    att = video_service.attach_video(art, add_chapters=True)
    assert att["ok"] is True
    assert att["media"]["kind"] == "video"
    assert att["media"]["src"] == "explainer.video/explainer.mp4"
    assert att["media"]["poster"] == "explainer.video/poster.jpg"
    assert att["material_id"]
    assert any(p.name.startswith("explainer.md.bak.") for p in tmp_path.iterdir())

    post = frontmatter.load(art)
    assert post.metadata["media"]["kind"] == "video"
    assert "(#t=" in post.content

    # 零改动对接 pack_service._build_video_pack
    pack_dir = pack_service.build_pack_for(art, "channels")
    assert (pack_dir / "video.mp4").is_file()
    assert (pack_dir / "poster.jpg").is_file()
    meta_json = json.loads((pack_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta_json["video"] == "video.mp4"
    assert meta_json["poster"] == "poster.jpg"
    assert len(meta_json["chapters"]) >= 2


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_external_audio_and_srt_fallback(tmp_path: Path) -> None:
    art = _write_article(
        tmp_path,
        "ext.md",
        "---\ntitle: 外部音轨测试\n---\n\n## 第一段\n\n使用外部配音与 SRT 字幕生成视频。\n",
    )
    ext_audio = video_encode.generate_silence_mp3(2.4, tmp_path / "voiceover.mp3")
    ext_srt = tmp_path / "voiceover.srt"
    ext_srt.write_text(
        "1\n00:00:00,100 --> 00:00:01,100\n外部配音第一句\n\n"
        "2\n00:00:01,200 --> 00:00:02,200\n外部配音第二句\n",
        encoding="utf-8",
    )

    res = video_service.render_video(
        art,
        ratio="9:16",
        external_audio=ext_audio,
        external_srt=ext_srt,
        use_playwright=False,
    )
    assert Path(res["output"]).is_file()
    assert res["cues_count"] == 2
    probe = video_encode.probe_media(res["output"])
    assert probe["width"] == 1080
    assert probe["height"] == 1920
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_studio_video_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_timed_tts_factory(monkeypatch)
    # 强制 Pillow 路径加速 Studio 回环单测
    monkeypatch.setattr(video_service, "_render_slides_playwright", lambda *a, **kw: False)

    root = tmp_path / "articles"
    root.mkdir()
    _write_article(
        root,
        "post.md",
        "---\ntitle: Studio视频接口\n---\n\n## 小节\n\n测试 Studio 异步渲染与绑定接口。\n",
    )

    from musespiral.studio.actions import _reset_runner

    _reset_runner()
    httpd = studio.make_server(root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _, port = httpd.server_address[:2]

        def _req(method: str, path: str, body: dict | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            headers = {"Content-Type": "application/json"} if body is not None else {}
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            conn.close()
            return resp.status, json.loads(raw)

        # 初始状态：未生成
        code, st0 = _req("GET", "/api/video/status?article=post.md")
        assert code == 200
        assert st0["exists"] is False

        # 非法画幅 400
        code, _ = _req("POST", "/api/action/video_render", {"confirm": True, "article": "post.md", "ratio": "4:3"})
        assert code == 400

        # 提交异步视频渲染 job
        code, sub = _req("POST", "/api/action/video_render", {"confirm": True, "article": "post.md", "ratio": "16:9"})
        assert code == 200
        job_id = sub["job_id"]

        deadline = time.time() + 30.0
        job = {}
        while time.time() < deadline:
            _, job = _req("GET", f"/api/jobs/{job_id}")
            if job.get("status") in ("done", "failed"):
                break
            time.sleep(0.1)
        assert job.get("status") == "done", f"video_render job failed: {job}"

        # 状态接口反映已产出且未绑定
        code, st1 = _req("GET", "/api/video/status?article=post.md")
        assert code == 200
        assert st1["mp4_exists"] is True
        assert st1["attached"] is False
        # D5 回归：`mp4_path` 必须给出（前端讲解视频面板渲染 <video> 的条件是 mp4_exists && mp4_path；
        # 0.9.0 服务层从不回该字段 → 视频合成成功也不显示），且该路径真能被 /media 取到。
        assert st1["mp4_path"] == "post.video/post.mp4"
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        conn.request("GET", f"/media/{st1['mp4_path']}")
        resp = conn.getresponse()
        raw = resp.read()
        ctype = resp.getheader("Content-Type") or ""
        conn.close()
        assert resp.status == 200 and ctype.startswith("video/mp4"), (resp.status, ctype)
        assert len(raw) > 1000

        # 显式绑定
        code, att = _req("POST", "/api/video/attach", {"confirm": True, "article": "post.md"})
        assert code == 200
        assert att["ok"] is True

        code, st2 = _req("GET", "/api/video/status?article=post.md")
        assert code == 200
        assert st2["attached"] is True
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
        _reset_runner()
