"""B2 SSE 实时事件总线全套测试（EventBus 单元 + JobRunner 接线 + /api/events HTTP 端到端）。

对应正典：docs/项目方案/musespiral/musespiral-AB演进-02-TierB1前端现代化与MCP枢纽设计-2026-12-03.md §2 / §6
"""
from __future__ import annotations

import http.client
import json
import queue
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from musespiral.infra.events import Event, EventBus, default_bus, reset_default_bus
from musespiral.jobs.runner import JobFailure, JobRunner
from musespiral.jobs.store import JobStore
from musespiral.studio import server as studio_server
from musespiral.studio.server import make_server


@pytest.fixture(autouse=True)
def _isolate_bus():
    """每个测试隔离进程级默认 EventBus，避免跨用例残留事件或活跃计数。"""
    reset_default_bus()
    yield
    reset_default_bus()


# ── 1. EventBus 单元测试 ────────────────────────────────────────────────────


def test_event_bus_publish_monotonic_and_fanout() -> None:
    bus = EventBus()
    s1 = bus.subscribe()
    s2 = bus.subscribe()
    assert bus.subscriber_count == 2

    e1 = bus.publish("job.created", {"job_id": "j1", "kind": "pack", "status": "queued"})
    e2 = bus.publish("media.progress", {"request_id": "r1", "stage": "generating"})

    assert e1.id == 1 and e1.topic == "job" and e1.type == "job.created"
    assert e2.id == 2 and e2.topic == "media" and e2.type == "media.progress"
    assert bus.last_id == 2

    assert s1.queue.get_nowait() == e1
    assert s1.queue.get_nowait() == e2
    assert s2.queue.get_nowait() == e1
    assert s2.queue.get_nowait() == e2

    bus.unsubscribe(s1)
    bus.unsubscribe(s1)  # 幂等
    assert bus.subscriber_count == 1
    bus.unsubscribe(s2)
    assert bus.subscriber_count == 0


def test_event_bus_topic_filter_allows_system_events() -> None:
    bus = EventBus()
    sub = bus.subscribe(topics={"job"})

    bus.publish("media.progress", {"request_id": "r1"})
    e_job = bus.publish("job.phase", {"job_id": "j1", "phase": "1/3"})
    e_sys = bus.publish("system.resync_required", {"reason": "test", "oldest_id": 1})

    got = [sub.queue.get_nowait(), sub.queue.get_nowait()]
    assert got == [e_job, e_sys]
    assert sub.queue.empty()


def test_event_bus_ring_buffer_and_last_event_id_replay() -> None:
    bus = EventBus(ring_size=5)
    for i in range(1, 8):  # 发布 7 条，环形缓冲保留 [3, 4, 5, 6, 7]
        bus.publish("job.phase", {"n": i})

    # 窗口内重放：last_event_id=4 → 补发 5, 6, 7
    sub_ok = bus.subscribe(last_event_id=4)
    replayed = []
    while not sub_ok.queue.empty():
        replayed.append(sub_ok.queue.get_nowait())
    assert [e.id for e in replayed] == [5, 6, 7]

    # 边界：last_event_id == oldest_id - 1 (2) → 无漏事件，补发 3..7
    sub_edge = bus.subscribe(last_event_id=2)
    edge_ids = []
    while not sub_edge.queue.empty():
        edge_ids.append(sub_edge.queue.get_nowait().id)
    assert edge_ids == [3, 4, 5, 6, 7]

    # 已被淘汰：last_event_id=1 (< oldest_id - 1) → 下发 system.resync_required
    sub_evicted = bus.subscribe(last_event_id=1)
    ev = sub_evicted.queue.get_nowait()
    assert ev is not None
    assert ev.type == "system.resync_required"
    assert ev.data["reason"] == "buffer_evicted"
    assert ev.data["oldest_id"] == 3
    assert sub_evicted.queue.empty()

    # 服务端重启后客户端持有更大 id：last_event_id=99 > newest_id(7) → system.resync_required
    sub_future = bus.subscribe(last_event_id=99)
    ev_f = sub_future.queue.get_nowait()
    assert ev_f is not None
    assert ev_f.type == "system.resync_required"
    assert ev_f.data["reason"] == "buffer_evicted"


def test_event_bus_queue_overflow_non_blocking_and_emits_resync() -> None:
    bus = EventBus(ring_size=32, subscriber_queue_max=3)
    sub = bus.subscribe()

    # 连续发 10 条但不消费，发布者绝不阻塞
    for i in range(10):
        bus.publish("job.phase", {"i": i})

    assert sub.overflow is True
    drained: list[Event] = []
    while not sub.queue.empty():
        item = sub.queue.get_nowait()
        assert item is not None
        drained.append(item)

    assert len(drained) == 3
    assert any(
        ev.type == "system.resync_required" and ev.data.get("reason") == "queue_overflow"
        for ev in drained
    )


def test_event_bus_close_all_wakes_full_queue() -> None:
    bus = EventBus(subscriber_queue_max=2)
    sub = bus.subscribe()
    bus.publish("job.created", {"n": 1})
    bus.publish("job.started", {"n": 2})
    assert sub.queue.full()

    bus.close()  # 别名同 close_all()
    assert bus.subscriber_count == 0
    assert sub.closed is True

    items = []
    while not sub.queue.empty():
        items.append(sub.queue.get_nowait())
    assert None in items


def test_event_bus_thread_safety_concurrent_publishers() -> None:
    bus = EventBus(ring_size=256, subscriber_queue_max=256)
    sub = bus.subscribe()
    errors: list[Exception] = []

    def _pub(worker_idx: int) -> None:
        try:
            for i in range(40):
                bus.publish("job.phase", {"w": worker_idx, "i": i})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_pub, args=(w,)) for w in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)

    assert not errors
    assert bus.last_id == 160
    ids = []
    while not sub.queue.empty():
        ev = sub.queue.get_nowait()
        assert ev is not None
        ids.append(ev.id)
    assert ids == list(range(1, 161))


def test_default_bus_singleton_and_reset() -> None:
    b1 = default_bus()
    b2 = default_bus()
    assert b1 is b2
    sub = b1.subscribe()
    b3 = reset_default_bus()
    assert b3 is not b1
    assert sub.queue.get_nowait() is None  # 旧订阅者收到关闭哨兵


# ── 2. JobRunner 生命周期事件集成测试 ─────────────────────────────────────


def test_job_runner_publishes_lifecycle_events_and_disk_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    bus = reset_default_bus()
    sub = bus.subscribe(topics={"job"})
    runner = JobRunner(max_workers=1, store=JobStore())

    seen_disk_status_on_done: list[str] = []

    def _work(job_id: str) -> dict[str, Any]:
        runner.set_phase(job_id, "step-1/2")
        runner.update_result(job_id, {"partial": 1})
        return {"ok": True, "count": 2}

    try:
        jid = runner.submit("pack", {"article": "a.md"}, _work)
        events: list[Event] = []
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                ev = sub.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev is None:
                break
            events.append(ev)
            if ev.type == "job.done":
                # Q4 落盘先行验证：收到 job.done 时磁盘必须已是 done
                disk_row = runner.get(jid)
                assert disk_row is not None
                seen_disk_status_on_done.append(str(disk_row["status"]))
                break

        types = [e.type for e in events]
        assert types == ["job.created", "job.started", "job.phase", "job.partial", "job.done"]
        assert all(e.data["job_id"] == jid and e.data["kind"] == "pack" for e in events)
        assert events[2].data["phase"] == "step-1/2"
        assert events[3].data["result_summary"] == {"partial": 1}
        assert events[4].data["result_summary"] == {"ok": True, "count": 2}
        assert seen_disk_status_on_done == ["done"]
    finally:
        bus.unsubscribe(sub)
        runner.shutdown(wait=True)


def test_job_runner_publishes_failed_and_cancelled_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    bus = reset_default_bus()
    sub = bus.subscribe(topics={"job"})
    runner = JobRunner(max_workers=1, store=JobStore())
    gate = threading.Event()
    started = threading.Event()

    def _fail(_jid: str) -> None:
        raise JobFailure("上游报错 api_key=secret123")

    def _cancellable(jid: str) -> dict[str, Any]:
        started.set()
        gate.wait(timeout=3.0)
        return {"cancelled": runner.is_cancelled(jid)}

    try:
        jid_fail = runner.submit("adapt", {}, _fail)
        # 等待 job.failed
        failed_ev = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            ev = sub.queue.get(timeout=1.0)
            if ev and ev.data.get("job_id") == jid_fail and ev.type == "job.failed":
                failed_ev = ev
                break
        assert failed_ev is not None
        assert "secret123" not in failed_ev.data.get("error", "")
        assert "api_key=***" in failed_ev.data.get("error", "")

        jid_cancel = runner.submit("book_fetch", {}, _cancellable)
        assert started.wait(timeout=3.0)
        assert runner.cancel(jid_cancel) is True
        gate.set()

        seen_types: list[str] = []
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            ev = sub.queue.get(timeout=1.0)
            if ev and ev.data.get("job_id") == jid_cancel:
                seen_types.append(ev.type)
                if ev.type == "job.done":
                    break
        assert "job.cancelled" in seen_types
        assert "job.done" in seen_types
    finally:
        gate.set()
        bus.unsubscribe(sub)
        runner.shutdown(wait=True)


# ── 3. HTTP /api/events 端到端测试 ──────────────────────────────────────────


def _start_test_server(tmp_path: Path) -> tuple[Any, threading.Thread, int]:
    srv = make_server(tmp_path, port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, t, port


def _read_sse_frame(resp: http.client.HTTPResponse) -> list[str]:
    """读取一条以空行结束的 SSE 帧（返回去掉行尾换行的行列表）。"""
    lines: list[str] = []
    while True:
        raw = resp.readline()
        if not raw:
            break
        line = raw.decode("utf-8").rstrip("\r\n")
        if line == "":
            if lines:
                return lines
            continue
        lines.append(line)
    return lines


def _parse_sse_frame(lines: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for line in lines:
        if line.startswith(":"):
            out["comment"] = line[1:].strip()
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.lstrip(" ")
    if "data" in out:
        out["json"] = json.loads(out["data"])
    return out


def test_http_sse_headers_stream_sanitization_and_method_guard(tmp_path: Path) -> None:
    srv, thread, port = _start_test_server(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        # POST /api/events → 405 JSON
        conn.request("POST", "/api/events", body=b"{}", headers={"Content-Type": "application/json"})
        r405 = conn.getresponse()
        body405 = json.loads(r405.read().decode("utf-8"))
        assert r405.status == 405
        assert body405["ok"] is False

        # GET /api/events 即使带 Accept-Encoding: gzip 也严禁 gzip
        conn.request("GET", "/api/events", headers={"Accept-Encoding": "gzip, deflate"})
        resp = conn.getresponse()
        assert resp.status == 200
        assert resp.getheader("Content-Type") == "text/event-stream; charset=utf-8"
        assert resp.getheader("Cache-Control") == "no-cache, no-transform"
        assert resp.getheader("X-Accel-Buffering") == "no"
        assert resp.getheader("Content-Encoding") is None

        # 首帧 retry: 3000
        first = _parse_sse_frame(_read_sse_frame(resp))
        assert first == {"retry": "3000"}

        # 发布含敏感密钥和 root 外路径的事件 → 必须脱敏
        default_bus().publish(
            "media.failed",
            {
                "request_id": "req1",
                "error": "auth failed sk-secret1234567890 at /etc/passwd",
            },
        )
        frame = _parse_sse_frame(_read_sse_frame(resp))
        assert frame["id"] == "1"
        assert frame["event"] == "media.failed"
        assert "sk-secret1234567890" not in frame["json"]["error"]
        assert "/etc/passwd" not in frame["json"]["error"]
        assert "<path>" in frame["json"]["error"]
    finally:
        conn.close()
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)


def test_http_sse_last_event_id_replay_and_topics(tmp_path: Path) -> None:
    bus = default_bus()
    bus.publish("job.created", {"job_id": "j1"})
    bus.publish("media.progress", {"request_id": "r1"})
    bus.publish("job.done", {"job_id": "j1"})

    srv, thread, port = _start_test_server(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("GET", "/api/events?topics=job", headers={"Last-Event-ID": "1"})
        resp = conn.getresponse()
        assert resp.status == 200
        assert _parse_sse_frame(_read_sse_frame(resp)) == {"retry": "3000"}

        # id=2 是 media.progress 被过滤，应直接收到 id=3 job.done
        frame = _parse_sse_frame(_read_sse_frame(resp))
        assert frame["id"] == "3"
        assert frame["event"] == "job.done"
        assert frame["json"] == {"job_id": "j1"}
    finally:
        conn.close()
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)


def test_http_sse_heartbeat_ping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(studio_server, "SSE_HEARTBEAT_SECONDS", 0.05)
    srv, thread, port = _start_test_server(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("GET", "/api/events")
        resp = conn.getresponse()
        assert resp.status == 200
        assert _parse_sse_frame(_read_sse_frame(resp)) == {"retry": "3000"}

        hb = _parse_sse_frame(_read_sse_frame(resp))
        assert hb == {"comment": "ping"}
    finally:
        conn.close()
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)


def test_http_sse_max_clients_cap_503_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(studio_server, "MAX_SSE_CLIENTS", 2)
    srv, thread, port = _start_test_server(tmp_path)
    c1 = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    c2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    c3 = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        # 占满 2 个连接（读完 retry 帧确认服务端已进入循环）
        c1.request("GET", "/api/events")
        r1 = c1.getresponse()
        assert r1.status == 200
        assert _parse_sse_frame(_read_sse_frame(r1)) == {"retry": "3000"}

        c2.request("GET", "/api/events")
        r2 = c2.getresponse()
        assert r2.status == 200
        assert _parse_sse_frame(_read_sse_frame(r2)) == {"retry": "3000"}

        # 第 3 个连接应立即 503 + Retry-After: 5
        c3.request("GET", "/api/events")
        r3 = c3.getresponse()
        body3 = json.loads(r3.read().decode("utf-8"))
        assert r3.status == 503
        assert r3.getheader("Retry-After") == "5"
        assert body3["ok"] is False
    finally:
        c1.close()
        c2.close()
        c3.close()
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)

    # 关闭后活跃连接数与订阅者均归零，无泄漏
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and studio_server._SSE_ACTIVE_COUNT > 0:
        time.sleep(0.02)
    assert studio_server._SSE_ACTIVE_COUNT == 0
    assert default_bus().subscriber_count == 0


def test_http_sse_server_close_wakes_blocked_clients_fast(tmp_path: Path) -> None:
    srv, thread, port = _start_test_server(tmp_path)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("GET", "/api/events")
        resp = conn.getresponse()
        assert resp.status == 200
        assert _parse_sse_frame(_read_sse_frame(resp)) == {"retry": "3000"}

        t0 = time.monotonic()
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=1.0)
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0, f"server_close 耗时过长 ({elapsed:.2f}s)，可能存在 SSE 线程阻塞死锁"
        assert not thread.is_alive()
    finally:
        conn.close()
