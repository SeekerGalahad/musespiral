"""薄集成测试（Wave 2 轨道 B2）：真实 JobRunner + 真实 platform._submit + 真实 video_actions 取消生命周期。

铁律：
  - 禁止 mock JobRunner
  - 禁止 mock studio/handlers/platform.py:_submit
  - 禁止 mock routing / actions 分派
  - 仅在进程边界 Stub 底层视频合成函数，验证 queued -> running -> cancelled 完整闭环。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from musespiral.infra.video_encode import VideoCancelledError
from musespiral.jobs.runner import JobRunner
from musespiral.jobs.store import JobStore
from musespiral.studio import actions as studio_actions
from musespiral.studio import video_actions
from musespiral.studio.handlers import platform as studio_platform
from musespiral.studio.security import _StudioContext


def test_thin_video_render_cancel_reaches_cancelled_terminal_state(
    tmp_path: Path, monkeypatch
) -> None:
    """真 JobRunner + 真 platform._submit + 真 _action_video_render + 真 _action_jobs_cancel。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    article = tmp_path / "demo.md"
    article.write_text("---\ntitle: Demo\n---\n\nHello thin integration.\n", encoding="utf-8")

    store = JobStore()
    runner = JobRunner(store=store)
    monkeypatch.setattr(studio_actions, "_runner", lambda: runner)
    monkeypatch.setattr(studio_platform, "_runner", lambda: runner)

    entered_running = threading.Event()

    def _fake_render_video(
        article_path,
        *,
        on_progress=None,
        cancel_event=None,
        **kwargs,
    ):
        entered_running.set()
        if on_progress:
            on_progress(1, 5, "render_start")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise VideoCancelledError("视频渲染已取消")
            time.sleep(0.02)
        raise AssertionError("cancel_event 未在 5s 内触发")

    monkeypatch.setattr(
        "musespiral.services.video_service.render_video", _fake_render_video
    )

    try:
        ctx = _StudioContext(root=tmp_path)
        submit_res = video_actions._action_video_render(
            ctx, {"article": "demo.md", "render_mode": "pillow", "confirm": True}
        )
        assert submit_res["ok"] is True
        job_id = submit_res["job_id"]
        assert entered_running.wait(timeout=3.0), "任务未进入 running 阶段"

        cancel_res = studio_actions._ACTION_ROUTES["/api/jobs/cancel"](
            ctx, {"job_id": job_id, "confirm": True}
        )
        assert cancel_res["ok"] is True
        assert cancel_res["cancelled"] is True

        deadline = time.monotonic() + 5.0
        final_job = None
        while time.monotonic() < deadline:
            rec = store.get(job_id)
            if rec and rec.get("status") in ("done", "failed", "cancelled", "paused"):
                final_job = rec
                break
            time.sleep(0.03)

        assert final_job is not None, "任务未到达终态"
        assert final_job.get("status") == "cancelled", (
            f"期望 cancelled，实测 {final_job.get('status')} ({final_job.get('error')})"
        )
        assert "取消" in str(final_job.get("error") or "")
    finally:
        runner.shutdown(wait=True)


def test_thin_runner_cancel_rate_limited_does_not_leak_cancel_dict(
    tmp_path: Path, monkeypatch
) -> None:
    """G-01 防回归：对已暂停的 rate_limited 任务调用 cancel() 必返回 False 且不泄漏 _cancels。"""
    from musespiral.jobs.runner import JobPaused

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    store = JobStore()
    runner = JobRunner(store=store)
    try:
        job_id = runner.submit(
            "tts_generate",
            {"article": "demo.md"},
            lambda _jid: (_ for _ in ()).throw(JobPaused("上游限流", status="rate_limited")),
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            rec = store.get(job_id)
            if rec and rec.get("status") == "rate_limited":
                break
            time.sleep(0.02)
        assert store.get(job_id)["status"] == "rate_limited"
        assert runner.cancel(job_id) is False
        assert job_id not in runner._cancels
    finally:
        runner.shutdown(wait=True)


def test_thin_compose_generate_cancel_closes_stream_and_reaches_cancelled(
    tmp_path: Path, monkeypatch
) -> None:
    """G-02（N-01）防回归：真 JobRunner + 真 compose_generate + 真 chat_stream 协作式取消。"""
    from musespiral.infra.ai import client as ai_client
    from musespiral.services import compose_service
    from musespiral.studio import compose_actions

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    compose_service.new_session("cancel-demo", "取消测试", root=tmp_path)

    store = JobStore()
    runner = JobRunner(store=store)
    monkeypatch.setattr(studio_actions, "_runner", lambda: runner)
    monkeypatch.setattr(studio_platform, "_runner", lambda: runner)

    entered_stream = threading.Event()
    closed_flag = threading.Event()

    class _SlowReasoningSSE:
        def __iter__(self):
            entered_stream.set()
            for idx in range(200):
                yield f'data: {{"choices":[{{"delta":{{"reasoning_content":"step {idx}"}}}}]}}\n'.encode()
                time.sleep(0.02)

        def close(self):
            closed_flag.set()

    monkeypatch.setattr(ai_client, "_post_with_usage_fallback", lambda *a, **kw: _SlowReasoningSSE())

    try:
        ctx = _StudioContext(root=tmp_path)
        submit_res = compose_actions._action_compose_generate(
            ctx, {"slug": "cancel-demo", "confirm": True}
        )
        assert submit_res["ok"] is True
        job_id = submit_res["job_id"]
        assert entered_stream.wait(timeout=3.0), "未进入 chat_stream SSE 迭代"

        cancel_res = studio_actions._ACTION_ROUTES["/api/jobs/cancel"](
            ctx, {"job_id": job_id, "confirm": True}
        )
        assert cancel_res["ok"] is True
        assert cancel_res["cancelled"] is True

        deadline = time.monotonic() + 3.0
        final_job = None
        while time.monotonic() < deadline:
            rec = store.get(job_id)
            if rec and rec.get("status") in ("done", "failed", "cancelled", "rate_limited"):
                final_job = rec
                break
            time.sleep(0.02)

        assert final_job is not None, "compose_generate 任务未到达终态"
        assert final_job.get("status") == "cancelled", (
            f"期望 cancelled，实测 {final_job.get('status')} ({final_job.get('error')})"
        )
        assert closed_flag.is_set(), "取消后未主动关闭底层响应流"
        assert job_id not in runner._cancels
    finally:
        runner.shutdown(wait=True)


def test_chat_stream_empty_content_with_reasoning_raises_actionable_error(monkeypatch) -> None:
    """G-03（O-01）防回归：仅返回 reasoning_content 但正文为空时给出可操作中文报错。"""
    import io
    import pytest
    from musespiral.infra.ai import AIError, client as ai_client

    sse_payload = (
        b'data: {"choices":[{"delta":{"reasoning_content":"thinking..."}}]}\n'
        b'data: {"choices":[{"delta":{"content":""},"finish_reason":"stop"}]}\n'
        b"data: [DONE]\n"
    )
    monkeypatch.setattr(ai_client, "_post_with_usage_fallback", lambda *a, **kw: io.BytesIO(sse_payload))

    with pytest.raises(AIError) as exc_info:
        ai_client.chat_stream([{"role": "user", "content": "hi"}])
    msg = str(exc_info.value)
    assert "reasoning" in msg
    assert "finish=stop" in msg

