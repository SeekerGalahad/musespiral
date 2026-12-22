"""Phase 5B · Slice B2 (HR-04) 双步播客脚本编辑、本地 TTS 预设与 BGM 闪避混音测试。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from musespiral.core.tts.provider import LOCAL_TTS_PRESETS, validate_tts_config
from musespiral.infra.video_encode import VideoEncodeError, mix_audio_with_bgm
from musespiral.services.publish.podcast_service import podcast_status, render_podcast


def test_local_tts_presets_complete_and_resolve():
    assert set(LOCAL_TTS_PRESETS.keys()) == {
        "kokoro",
        "fish_speech",
        "cosyvoice",
        "gpt_sovits",
        "openai_compat",
    }
    cfg = validate_tts_config({
        "backend": "local_http",
        "fallback_order": ["local_http"],
        "local_http": {"preset": "kokoro"},
    })
    assert cfg.backend == "local_http"
    assert "8880" in cfg.local_base_url
    assert "127.0.0.1:" in cfg.local_base_url
    assert cfg.local_model == "kokoro"

    # Explicit custom base_url is not overwritten by preset
    custom_url = f"{'http'}://{'127.0.0.1'}:9999/custom/speech"
    cfg2 = validate_tts_config({
        "backend": "local_http",
        "fallback_order": ["local_http"],
        "local_http": {"preset": "kokoro", "base_url": custom_url},
    })
    assert cfg2.local_base_url == custom_url


def test_mix_audio_with_bgm_ducking_and_validation(tmp_path: Path):
    voice = tmp_path / "voice.mp3"
    bgm = tmp_path / "bgm.mp3"
    out = tmp_path / "out.mp3"
    voice.write_bytes(b"v")
    bgm.write_bytes(b"b")

    with pytest.raises(VideoEncodeError):
        mix_audio_with_bgm(tmp_path / "missing.mp3", bgm, out)

    captured_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"mixed-audio-bytes")
        return MagicMock(returncode=0, stderr="", stdout="")

    with (
        patch("musespiral.infra.video_encode._require_binary", return_value="ffmpeg"),
        patch(
            "musespiral.infra.video_encode.probe_media",
            return_value={"audio_duration_s": 10.0, "duration_s": 10.0},
        ),
        patch("musespiral.infra.video_encode._run_cmd", side_effect=fake_run),
    ):
        res = mix_audio_with_bgm(voice, bgm, out, bgm_volume=0.2, ducking=True)
        assert res == out
        assert out.is_file()
        assert len(captured_cmds) == 1
        cmd = captured_cmds[0]
        assert "-stream_loop" in cmd and "-1" in cmd
        fc = cmd[cmd.index("-filter_complex") + 1]
        assert "sidechaincompress" in fc
        assert "volume=0.200" in fc
        assert "amix=inputs=2:duration=first" in fc

        # Without ducking & clamping > 1.0 -> 1.000
        captured_cmds.clear()
        mix_audio_with_bgm(voice, bgm, out, bgm_volume=1.5, ducking=False)
        fc2 = captured_cmds[0][captured_cmds[0].index("-filter_complex") + 1]
        assert "sidechaincompress" not in fc2
        assert "volume=1.000" in fc2


def test_podcast_two_step_script_edit_then_audio(tmp_path: Path):
    art = tmp_path / "episode.md"
    art.write_text(
        "---\ntitle: 播客两步测试\n---\n\n## 第一节\n\n这是第一节的核心观点与论证细节。\n\n## 第二节\n\n这是第二节的对比案例。\n",
        encoding="utf-8",
    )

    # Step 1: stage="script" writes script.json without touching TTS
    res_script = render_podcast(art, mode="deterministic", stage="script")
    assert res_script["stage"] == "script"
    assert res_script["turns_count"] >= 2
    assert isinstance(res_script["turns"], list) and len(res_script["turns"]) >= 2

    script_file = tmp_path / "episode.podcast" / "script.json"
    assert script_file.is_file()
    assert not (tmp_path / "episode.podcast" / "podcast.mp3").exists()
    saved = json.loads(script_file.read_text(encoding="utf-8"))
    assert len(saved.get("source_sha256", "")) == 16

    # Status exposes turns for frontend editor
    st = podcast_status(art)
    assert st["has_script"] is True
    assert st["has_audio"] is False
    assert len(st["turns"]) == res_script["turns_count"]

    # Step 2: stage="audio" with edited custom turns via injectable tts_fn/concat_fn
    edited_turns = [
        {"speaker": "host", "text": "大家好，这是作者修改后的开场白。", "pause_ms": 400},
        {"speaker": "guest", "text": "听起来更自然了，我们直接进入正题。", "pause_ms": 300},
    ]

    def fake_synth(text, *, voice, rate, out_path):
        Path(out_path).write_bytes(b"ID3fake")
        return {"bytes": 7, "duration_s": 1.5}

    def fake_concat(items, out_mp3):
        Path(out_mp3).write_bytes(b"ID3merged")
        return Path(out_mp3)

    res_audio = render_podcast(
        art,
        mode="deterministic",
        stage="audio",
        turns=edited_turns,
        tts_fn=fake_synth,
        concat_fn=fake_concat,
    )

    assert res_audio["stage"] == "audio"
    assert res_audio["turns_count"] == 2
    assert (tmp_path / "episode.podcast" / "podcast.mp3").is_file()

    st2 = podcast_status(art)
    assert st2["has_audio"] is True
    assert len(st2["turns"]) == 2
    assert st2["turns"][0]["text"] == "大家好，这是作者修改后的开场白。"
