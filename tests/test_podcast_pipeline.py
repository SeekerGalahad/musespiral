"""Wave 2 · Phase 2A：文章 → 双人对话播客引擎全链路单测。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.tts import podcast as pod_core
from musespiral.infra.ai.profiles import TASKS
from musespiral.jobs.store import KINDS
from musespiral.services.publish import podcast_service
from musespiral.studio import podcast_actions
from musespiral.studio.security import _HttpError, _StudioContext

_FAKE_MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 16


def test_podcast_core_parsing_and_deterministic_fallback() -> None:
    assert "podcast_script" in TASKS
    assert "podcast_render" in KINDS

    # AI JSON 数组与别名归一化
    raw = (
        "```json\n"
        '[{"speaker":"主讲人","text":"今天聊聊本地优先架构。","pause_ms":500},'
        ' {"speaker":"guest","text":"为什么它比纯云端更稳？","pause_ms":300},'
        ' {"speaker":"unknown","text":"应被过滤"}]\n'
        "```"
    )
    turns = pod_core.parse_ai_podcast_script(raw)
    assert turns is not None and len(turns) == 2
    assert turns[0]["speaker"] == "host"
    assert turns[1]["speaker"] == "guest"
    assert pod_core.estimate_duration_s(turns) > 1.0

    # 确定性兜底与逐字稿渲染
    det = pod_core.build_deterministic_turns(
        "本地优先创作流",
        [("为什么需要本地优先", ["数据握在自己手里，离线也能写作。"]), ("如何落地", ["用纯文本与原子落盘。"])],
    )
    assert len(det) >= 5
    md = pod_core.render_transcript_md("本地优先创作流", det)
    assert "# 本地优先创作流" in md
    assert "**主讲人**" in md and "**追问者**" in md


def test_podcast_service_render_ai_and_deterministic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    art = tmp_path / "essay.md"
    art.write_text(
        "---\ntitle: 双人播客实测\n---\n\n## 背景\n\n长文转播客可以复用现有语音合成管线。\n\n## 收益\n\n创作者一次写作，图文音频双收。\n",
        encoding="utf-8",
    )

    # 无 AI 时自动降级确定性脚本
    det_script = podcast_service.build_podcast_script(art, mode="ai")
    assert det_script["mode"] == "deterministic"
    assert det_script["fallback_reason"]
    assert len(det_script["turns"]) >= 4

    # AI 模式 + Mock 双声线合成 + Mock 拼接
    ai_reply = json.dumps(
        [
            {"speaker": "host", "text": "欢迎收听双人播客实测。", "pause_ms": 400},
            {"speaker": "guest", "text": "这期最核心的亮点是什么？", "pause_ms": 300},
            {"speaker": "host", "text": "一次写作即可产出双声线音频与逐字稿。", "pause_ms": 200},
        ],
        ensure_ascii=False,
    )
    seen_voices: list[str] = []

    def fake_tts(text: str, *, voice: str, rate: str, out_path: Path) -> dict[str, Any]:
        seen_voices.append(voice)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_FAKE_MP3)
        return {"output": str(out_path), "voice": voice, "duration_s": 2.5}

    def fake_concat(items: list[tuple[Path, float]], out_path: Path) -> Path:
        assert len(items) == 3
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_FAKE_MP3 * len(items))
        return out_path

    res = podcast_service.render_podcast(
        art,
        mode="ai",
        chat_fn=lambda msgs, **kw: ai_reply,
        tts_fn=fake_tts,
        concat_fn=fake_concat,
    )
    assert res["ok"] is True
    assert res["mode"] == "ai"
    assert res["turns_count"] == 3
    assert seen_voices == [
        pod_core.DEFAULT_HOST_VOICE,
        pod_core.DEFAULT_GUEST_VOICE,
        pod_core.DEFAULT_HOST_VOICE,
    ]
    assert Path(res["audio_path"]).is_file()
    assert Path(res["script_path"]).is_file()
    assert Path(res["transcript_path"]).is_file()

    # 状态只读接口
    status = podcast_service.podcast_status(art, root=tmp_path)
    assert status["has_script"] is True
    assert status["has_audio"] is True
    assert status["turns_count"] == 3
    assert status["audio_rel"] == "essay.podcast/podcast.mp3"


def test_podcast_studio_actions_validation(tmp_path: Path) -> None:
    ctx = _StudioContext(root=tmp_path)
    art = tmp_path / "demo.md"
    art.write_text("---\ntitle: 测试\n---\n\n正文内容。\n", encoding="utf-8")

    st = podcast_actions.podcast_status_payload(ctx, {"article": ["demo.md"]})
    assert st["ok"] is True and st["has_audio"] is False

    with pytest.raises(_HttpError) as exc:
        podcast_actions.action_podcast_render(ctx, {"article": "demo.md", "host_voice": "bad-voice"})
    assert exc.value.code == 400
