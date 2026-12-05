"""多声线有声书（Tier C C5，TierC-03 §4.3；job fiction_audiobook）。

覆盖 03 §5.2 验收 #14（行级缓存：同键只合成一次/改字只重合成该行）、#16
（FFMETADATA 转义 / TIMEBASE / 时间单调）、#17（缺 ffmpeg → MISSING_TOOL，
行合成与缓存仍可用）、#18（限流 → rate_limited，出网调用数恰为 3）。零真实
TTS 调用（synth 桩）+ 零出网；依赖 ffmpeg 的用例无 ffmpeg 时 skipif。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.fiction.audiobook_plan import (
    ChapterMark,
    line_cache_key,
    render_ffmetadata,
)
from musespiral.core.tree import NodeMeta
from musespiral.infra import video_encode
from musespiral.jobs.runner import JobFailure, JobPaused
from musespiral.services.book import lifecycle, store
from musespiral.services.fiction import audiobook_service
from musespiral.services.publish import tts_service
from musespiral.studio.security import _StudioContext

HAS_FFMPEG = video_encode.find_binary("ffmpeg") is not None


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _StudioContext:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return _StudioContext(root=tmp_path)


def _locked_book(ctx: _StudioContext, text: str, slug: str = "demo") -> str:
    store.create_book(ctx.root, slug, "演示书")
    node = store.create_node(ctx.root, slug, None, NodeMeta(id="", title="第一章"))
    node_id = node["node_id"]
    base = store.load_node(ctx.root, slug, node_id).sha256
    store.save_node(ctx.root, slug, node_id, text, base)
    lifecycle.finalize(ctx.root, slug, node_id)
    return node_id


def _params() -> dict[str, str]:
    return {"voice": "zh-CN-YunxiNeural", "rate": "+0%", "pitch": "+0Hz", "volume": "+0%"}


# ── #14 行级缓存 ─────────────────────────────────────────────────────────


def test_line_cache_synthesizes_once_and_only_changed_line(ctx: _StudioContext) -> None:
    """#14：同 (voice,rate,pitch,text) 只合成 1 次；改一个字 → 只重合成该行。"""
    cache_dir = ctx.root / "demo.book" / "derive" / "audiobook" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    calls: list[str] = []

    def _stub(text, *, voice, rate, pitch, volume, out_path):
        calls.append(text)
        Path(out_path).write_bytes(b"\xff\xfb\x90\x00" + b"\x11" * 64)
        return {"duration_s": 1.0}

    throttle = audiobook_service._Throttle(0.0, lambda _s: None)
    p = _params()
    audiobook_service._synth_one_line("你好世界。", params=p, cache_dir=cache_dir, synth=_stub,
                                      throttle=throttle, sleep_fn=lambda _s: None)
    audiobook_service._synth_one_line("你好世界。", params=p, cache_dir=cache_dir, synth=_stub,
                                      throttle=throttle, sleep_fn=lambda _s: None)
    assert calls == ["你好世界。"]  # 第二次命中缓存，零出网
    audiobook_service._synth_one_line("你好世界！", params=p, cache_dir=cache_dir, synth=_stub,
                                      throttle=throttle, sleep_fn=lambda _s: None)
    assert calls == ["你好世界。", "你好世界！"]  # 改一字 → 只重合成该行
    # 缓存键对参数敏感
    assert line_cache_key(**p, text="x") != line_cache_key(voice="zh-CN-XiaoyiNeural", rate="+0%",
                                                           pitch="+0Hz", volume="+0%", text="x")


# ── #16 FFMETADATA ───────────────────────────────────────────────────────


def test_ffmetadata_escaping_timebase_monotonic() -> None:
    """#16：标题含 `=`/`;`/`#` 被转义；每章都有 TIMEBASE=1/1000；时间单调递增。"""
    meta = render_ffmetadata(
        [ChapterMark("第一章 =测; #注", 0, 3000), ChapterMark("第二章", 3000, 6500)],
        title="书名#1", author="作者;甲",
    )
    assert meta.startswith(";FFMETADATA1")
    assert "title=书名\\#1" in meta
    assert "artist=作者\\;甲" in meta
    assert "title=第一章 \\=测\\; \\#注" in meta
    assert meta.count("TIMEBASE=1/1000") == 2
    starts = [int(l.split("=")[1]) for l in meta.splitlines() if l.startswith("START=")]
    ends = [int(l.split("=")[1]) for l in meta.splitlines() if l.startswith("END=")]
    assert starts == [0, 3000] and ends == [3000, 6500]
    assert starts == sorted(starts) and ends == sorted(ends)


# ── #17 缺 ffmpeg ────────────────────────────────────────────────────────


def test_missing_ffmpeg_reports_missing_tool_but_lines_cached(ctx: _StudioContext, monkeypatch) -> None:
    """#17：桩 find_binary 返回 None → MISSING_TOOL 可读错误、不抛栈；行合成与缓存仍可用。"""
    node_id = _locked_book(ctx, "只有一句话。\n")
    monkeypatch.setattr(video_encode, "find_binary", lambda _name: None)
    calls: list[str] = []

    def _stub(text, *, voice, rate, pitch, volume, out_path):
        calls.append(text)
        Path(out_path).write_bytes(b"\xff\xfb\x90\x00" + b"\x11" * 64)
        return {"duration_s": 1.0}

    with pytest.raises(JobFailure) as exc:
        audiobook_service.render_audiobook_now(ctx.root, "demo", synth_fn=_stub, sleep_fn=lambda _s: None)
    assert exc.value.result and exc.value.result.get("error_code") == "MISSING_TOOL"
    assert calls  # 行合成完成（缓存可复用）
    cache_dir = ctx.root / "demo.book" / "derive" / "audiobook" / "cache"
    assert any(cache_dir.glob("*.mp3"))


# ── #18 限流 ─────────────────────────────────────────────────────────────


def test_rate_limit_pauses_as_rate_limited_exactly_three_calls(ctx: _StudioContext) -> None:
    """#18：限流桩连续抛 NoAudioReceived 3 次 → job rate_limited，出网调用数恰为 3。"""
    _locked_book(ctx, "只有一句话。\n")
    calls: list[str] = []

    def _limited(text, **_k):
        calls.append(text)
        raise tts_service.TTSRateLimitError("模拟 NoAudioReceived")

    with pytest.raises(JobPaused) as exc:
        audiobook_service.render_audiobook_now(ctx.root, "demo", synth_fn=_limited, sleep_fn=lambda _s: None)
    assert exc.value.status == "rate_limited"
    assert len(calls) == 3  # 恰好退避 3 次，绝不狂重试
    assert exc.value.result and exc.value.result.get("rate_limited") is True


# ── 端到端（依赖 ffmpeg）────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FFMPEG, reason="无 ffmpeg：跳过分章与 M4B 封装")
def test_render_produces_m4b(ctx: _StudioContext) -> None:
    """端到端冒烟：单章 → M4B 成品（真实 ffmpeg，静音桩）。"""
    _locked_book(ctx, "只有一句话。\n")

    def _stub(text, *, voice, rate, pitch, volume, out_path):
        video_encode.generate_silence_mp3(0.3, out_path)
        return {"duration_s": 0.3}

    out = audiobook_service.render_audiobook_now(ctx.root, "demo", synth_fn=_stub, sleep_fn=lambda _s: None)
    m4b = ctx.root / "demo.book" / "derive" / "audiobook" / "demo.m4b"
    assert m4b.is_file() and out["chapters"] == 1
    assert out["disclosure"] == audiobook_service.M4B_DISCLOSURE


# ── #18 的 runner 侧：JobPaused → 非 failed 的终态 ───────────────────────


def test_runner_settles_jobpaused_as_rate_limited(ctx: _StudioContext) -> None:
    """#18：job body 抛 JobPaused → job 状态 rate_limited（而非 failed）。"""
    import time

    from musespiral.jobs.runner import JobRunner
    from musespiral.jobs.store import JobStore

    runner = JobRunner(max_workers=1, store=JobStore())

    def _body(_job_id: str) -> dict:
        raise JobPaused("模拟限流暂停", result={"rate_limited": True})

    try:
        job_id = runner.submit("publish", {}, _body)
        deadline = time.time() + 5
        job = None
        while time.time() < deadline:
            job = runner.get(job_id)
            if job and job.get("status") in ("done", "failed", "rate_limited"):
                break
            time.sleep(0.02)
        assert job is not None and job["status"] == "rate_limited"
        assert job.get("result", {}).get("rate_limited") is True
    finally:
        runner.shutdown(wait=True)
