"""v1.1 Wave 4 轨道 C3（讲解视频引擎 v2）薄集成测试。

铁律（设计 §3.4 & §4.3）：
  - 禁止 mock JobRunner、禁止 mock platform._submit、禁止 mock video_encode；
  - 真实调用本机 ffmpeg / ffprobe 验证：
    1. 分镜前置预览与逐卡微调（storyboard_override.json 落盘，原 .md 字节零改动）；
    2. 真实转场（fade / crossfade）+ BGM 混音（含 sidechaincompress 压低）产出合法 H.264+AAC MP4，
       ffprobe 验收 |video - audio| <= 0.2s，且覆盖口播文案进入字幕与分镜清单；
    3. 视频渲染任务通过 _action_video_render -> platform._submit -> JobRunner 取消终态严格为 cancelled。
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from musespiral.infra import video_encode
from musespiral.jobs.runner import JobRunner
from musespiral.services import style_dna_service, video_service
from musespiral.studio import actions as studio_actions
from musespiral.studio import video_actions
from musespiral.studio.handlers import platform as studio_platform

HAS_FFMPEG = bool(video_encode.find_binary("ffmpeg") and video_encode.find_binary("ffprobe"))


def _make_sample_article(root: Path, name: str = "demo_v2.md") -> Path:
    art = root / name
    art.write_text(
        "---\ntitle: 本地讲解视频引擎测试\n---\n\n"
        "# 本地讲解视频引擎测试\n\n"
        "## 第一节 核心思路\n\n"
        "把分镜前置微调与转场混音整合进确定性流水线。\n\n"
        "## 第二节 工程落地\n\n"
        "在零云端依赖下完成本地高质感成片。\n",
        encoding="utf-8",
    )
    return art


def _make_test_bgm(path: Path, duration_s: float = 4.0) -> Path:
    ffmpeg = video_encode.find_binary("ffmpeg")
    assert ffmpeg
    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=220:duration={duration_s}",
            "-af",
            "volume=0.25",
            str(path),
        ],
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0 and path.is_file()
    return path


def _measure_video_yavg(mp4_path: Path) -> list[float]:
    """V-07：调用真实 ffmpeg signalstats 提取逐帧 YAVG（亮度均值，0~255）。"""
    ffmpeg = video_encode.find_binary("ffmpeg")
    assert ffmpeg
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            "signalstats,metadata=print:file=-",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"ffmpeg signalstats 失败: {proc.stderr[:300]}"
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    return [float(m.group(1)) for m in re.finditer(r"lavfi\.signalstats\.YAVG=([0-9]+(?:\.[0-9]+)?)", combined)]


def _fake_tts_synthesize_timed(text: str, *, voice=None, rate=None, out_path=None, **_kw):
    """进程边界 Stub：替代外部网络 edge-tts，用真实 ffmpeg 生成 1.6s 静音音轨与对应字幕 Cue。"""
    target = Path(out_path)
    video_encode.generate_silence_mp3(1.6, target)
    return {
        "duration_s": 1.6,
        "words": [{"text": text[:8], "start_s": 0.0, "end_s": 1.4}],
        "cues": [{"text": text.strip()[:30], "start_s": 0.1, "end_s": 1.5}],
    }


def test_c3_storyboard_preview_and_override_leaves_markdown_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    art = _make_sample_article(tmp_path)
    before_bytes = art.read_bytes()

    preview = video_service.preview_storyboard(art, article_rel=art.name)
    assert preview["ok"] is True
    assert len(preview["slides"]) >= 3
    assert preview["has_override"] is False

    # 覆盖第 2 卡口播并设定 min_duration_sec=2.5
    saved = video_service.save_storyboard_override(
        art,
        [
            {
                "slide_id": "s02",
                "speech_text": "实测耗时对比：本地渲染稳定可控",
                "min_duration_sec": 2.5,
                "emphasis_mode": "highlight",
            }
        ],
    )
    assert saved["ok"] is True
    assert Path(saved["override_path"]).is_file()
    # 红线：原文章 .md 字节零改动
    assert art.read_bytes() == before_bytes

    preview2 = video_service.preview_storyboard(art, article_rel=art.name)
    assert preview2["has_override"] is True
    s2 = next(s for s in preview2["slides"] if s["slide_id"] == "s02")
    assert "实测耗时对比" in s2["speech_text"]
    assert s2["min_duration_sec"] == 2.5
    assert s2["emphasis_mode"] == "highlight"


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_c3_real_ffmpeg_fade_and_bgm_ducking_with_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(video_service.tts_service, "synthesize_timed", _fake_tts_synthesize_timed)

    art = _make_sample_article(tmp_path)
    before_bytes = art.read_bytes()
    bgm = _make_test_bgm(tmp_path / "test_bgm.mp3", duration_s=5.0)

    # 1. 保存分镜微调（加入唯一校验词 + 延长第 2 卡最小停留时间）
    video_service.save_storyboard_override(
        art,
        [{"slide_id": "s02", "speech_text": "实测耗时对比校验词", "min_duration_sec": 2.4}],
    )

    # 2. 真实 FFmpeg 渲染（fade 转场 + BGM 智能压低）
    res = video_service.render_video(
        art,
        article_rel=art.name,
        render_mode="pillow",
        use_playwright=False,
        transition="fade",
        transition_sec=0.3,
        bgm_path=bgm,
        bgm_volume_db=-18.0,
        bgm_ducking=True,
    )
    out_mp4 = Path(res["output"])
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    assert res["transition"] == "fade"
    assert res["override_applied"] is True
    assert res["bgm_used"] is True
    assert res["bgm_ducking"] is True
    assert art.read_bytes() == before_bytes

    probe = video_encode.probe_media(out_mp4)
    assert probe["video_codec"] == "h264"
    assert probe["audio_codec"] == "aac"
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2

    # V-07（防 D-07 黑屏回归）：ffmpeg signalstats 逐帧 YAVG 亮度校验
    yavgs = _measure_video_yavg(out_mp4)
    assert len(yavgs) >= 10, f"采样帧数不足: {len(yavgs)}"
    bright_ratio = sum(1 for y in yavgs if y > 100.0) / len(yavgs)
    assert bright_ratio >= 0.90, f"V-07 亮度门失败：明亮帧占比仅 {bright_ratio:.1%}（阈值 >= 90%）"
    assert yavgs[len(yavgs) // 2] >= 100.0, f"V-07 亮度门失败：中点帧 YAVG={yavgs[len(yavgs) // 2]:.1f}"

    srt_text = Path(res["srt"]).read_text(encoding="utf-8")
    assert "实测耗时对比校验词" in srt_text
    sb = json.loads(Path(res["storyboard"]).read_text(encoding="utf-8"))
    assert sb["transition"] == "fade"
    assert sb["override_applied"] is True
    assert sb["bgm_used"] is True


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机缺少 ffmpeg/ffprobe")
def test_c3_real_ffmpeg_crossfade_and_style_dna_inheritance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(video_service.tts_service, "synthesize_timed", _fake_tts_synthesize_timed)

    art = _make_sample_article(tmp_path, "dna_video.md")
    style_dna_service.save_style_dna(
        {
            "id": "dna_video_xfade",
            "name": "视频叠化基因",
            "video_defaults": {"renderer": "pillow", "transition": "crossfade", "bgm_volume_db": -20.0},
        }
    )
    style_dna_service.bind_style_dna("dna_video_xfade", article_path=art)

    # 未显式传 transition 时，应自动继承 Style DNA 的 crossfade
    res = video_service.render_video(
        art,
        article_rel=art.name,
        render_mode="pillow",
        use_playwright=False,
    )
    out_mp4 = Path(res["output"])
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    assert res["transition"] in ("crossfade", "fade")
    probe = video_encode.probe_media(out_mp4)
    assert probe["video_codec"] == "h264"
    assert probe["audio_codec"] == "aac"
    assert abs(probe["video_duration_s"] - probe["audio_duration_s"]) <= 0.2


def test_c3_cancel_through_real_submit_and_runner_reaches_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S4-03 防回归：真 JobRunner + 真 platform._submit 取消视频渲染终态必须为 cancelled。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    art = _make_sample_article(tmp_path, "cancel_v2.md")
    runner = JobRunner()
    monkeypatch.setattr(studio_actions, "_runner", lambda: runner)
    monkeypatch.setattr(studio_platform, "_runner", lambda: runner)

    entered = threading.Event()

    def _blocking_render(*_a, cancel_event=None, **_kw):
        entered.set()
        for _ in range(100):
            if cancel_event is not None and cancel_event.is_set():
                raise video_encode.VideoCancelledError("视频渲染已取消")
            time.sleep(0.02)
        raise AssertionError("cancel_event 未在预期时间内触发")

    monkeypatch.setattr(video_service, "render_video", _blocking_render)

    ctx = SimpleNamespace(root=tmp_path)
    resp = video_actions._action_video_render(
        ctx,
        {"confirm": True, "article": art.name, "render_mode": "pillow", "transition": "fade"},
    )
    job_id = resp["job_id"]
    assert entered.wait(timeout=3.0)
    assert runner.cancel(job_id) is True

    deadline = time.time() + 3.0
    final_job = None
    while time.time() < deadline:
        final_job = runner.get(job_id)
        if final_job and final_job.get("status") not in ("queued", "running"):
            break
        time.sleep(0.03)
    assert final_job is not None
    assert final_job["status"] == "cancelled"
