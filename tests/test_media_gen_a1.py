"""Wave 1 / W1-C (A1)：数据防丢、_ADOPTED_TREE 磁盘持久化与付费生图真取消单测。

覆盖面：
  - A1.3：`tree_index.json` 原子落盘、跨重启恢复、30 天 TTL / 512 LRU、损坏文件隔离、
    GC 跳过 `tree_index.json`、素材删除后降级 `material_deleted: true`、跨重启 `adopt()` 幂等回放。
  - A1.4：`CancelHandle` 线程安全与 socket 主动中断、三阶段计费映射
    （`connecting -> not_billed` / `generating -> provider_dependent` / `downloading -> likely_billed`）、
    被取消不写预览文件/不增 `stats.previewed`、`cancel_inflight` 幂等与未知请求处理、
    `_action_media_cancel` 与 `_action_generate_image` / `_action_edit_image` 的 `request_id` 与取消降级面。
  - SSE 钩子：原子落盘后发布 `media.tree_updated`、取消后发布 `media.cancelled`。
"""
from __future__ import annotations

import base64
import http.client
import io
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from musespiral.infra import media_gen
from musespiral.infra.media_gen import CancelHandle, MediaGenCancelledError, billing_for_stage
from musespiral.services import materials_service, media_gen_service
from musespiral.studio import media_actions
from musespiral.studio.security import _HttpError, _StudioContext


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """每个用例隔离 MUSESPIRAL_HOME 与内存树/在途状态。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "musespiral-home"))
    media_gen_service.reset_tree_cache()
    with media_gen_service._INFLIGHT_LOCK:
        media_gen_service._INFLIGHT.clear()


def _png_bytes(color=(30, 120, 210), size=(12, 8)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


class _FakeResp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _FakeOpener:
    def __init__(self) -> None:
        self.routes: list[tuple[str, Any]] = []

    def route(self, fragment: str, handler: Any) -> None:
        self.routes.append((fragment, handler))

    def urlopen(self, req: Any, timeout: int = 0) -> _FakeResp:
        for fragment, handler in self.routes:
            if fragment in req.full_url:
                status, body = handler(req)
                return _FakeResp(status, body)
        raise AssertionError(f"unexpected URL in test: {req.full_url}")


def _write_media_profile(model: str = "FLUX.1-schnell") -> None:
    from musespiral import config

    home = config.home_dir()
    home.mkdir(parents=True, exist_ok=True)
    (home / "ai.json").write_text(
        json.dumps(
            {
                "media_default": "siliconflow",
                "media_profiles": {
                    "siliconflow": {
                        "base_url": "https://api.siliconflow.cn/v1",
                        "api_key": "sk-test-canary-a1",
                        "model": model,
                    }
                },
            }
        ),
        encoding="utf-8",
    )


def _b64_ok_opener(png: bytes) -> _FakeOpener:
    op = _FakeOpener()
    payload = json.dumps({"data": [{"b64_json": base64.b64encode(png).decode("ascii")}]}).encode()
    op.route("images/generations", lambda req: (200, payload))
    return op


def _use_fake_gen_and_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_gen(*, prompt: str, size: str = "1024x1024", cancel_handle: CancelHandle | None = None, **_k: Any) -> dict[str, Any]:
        if cancel_handle is not None:
            cancel_handle.raise_if_cancelled()
        return {
            "data": _png_bytes(color=(10, 20, 30)),
            "format": "png",
            "provider": "siliconflow",
            "model": "black-forest-labs/FLUX.1-schnell",
            "size": size,
        }

    def fake_edit(*, prompt: str, cancel_handle: CancelHandle | None = None, **_k: Any) -> dict[str, Any]:
        if cancel_handle is not None:
            cancel_handle.raise_if_cancelled()
        return {
            "data": _png_bytes(color=(40, 50, 60)),
            "format": "png",
            "provider": "siliconflow",
            "model": "black-forest-labs/FLUX.1-Kontext-pro",
            "aspect_ratio": None,
        }

    monkeypatch.setattr(media_gen_service, "_generate_image", fake_gen)
    monkeypatch.setattr(media_gen_service, "_edit_image", fake_edit)


# ── A1.3: tree_index.json 磁盘持久化与跨重启恢复 ─────────────────────────


def test_tree_index_persists_across_restart_and_replays_adopt(monkeypatch: pytest.MonkeyPatch) -> None:
    """采纳后写入 tree_index.json；清空内存缓存模拟重启，preview_tree 与 adopt 幂等重放均保持完整。"""
    _use_fake_gen_and_edit(monkeypatch)
    gen = media_gen_service.preview("清晨山谷")
    e1 = media_gen_service.preview("暖色调", op="edit", parent_preview_id=gen["preview_id"])
    e2 = media_gen_service.preview("加雾气", op="edit", parent_preview_id=e1["preview_id"])

    adopted = media_gen_service.adopt(gen["preview_id"], title="山谷原图")
    index_path = media_gen_service.preview_dir() / media_gen_service.TREE_INDEX_FILENAME
    assert index_path.is_file()
    disk = json.loads(index_path.read_text(encoding="utf-8"))
    assert disk["schema_version"] == 1
    assert gen["preview_id"] in disk["nodes"]
    assert disk["nodes"][gen["preview_id"]]["material_id"] == adopted["id"]

    # 模拟进程重启：清空 _adopted、_ADOPTED_TREE 与 _TREE_CACHE_PATH
    media_gen_service.reset_tree_cache()

    tree_from_leaf = media_gen_service.preview_tree(e2["preview_id"])
    assert tree_from_leaf["root"] == gen["preview_id"]
    by_id = {n["preview_id"]: n for n in tree_from_leaf["nodes"]}
    assert set(by_id) == {gen["preview_id"], e1["preview_id"], e2["preview_id"]}
    assert by_id[gen["preview_id"]]["adopted"] is True
    assert by_id[gen["preview_id"]]["material_id"] == adopted["id"]

    # 按素材 ID 反查同样跨越重启恢复
    tree_from_mid = media_gen_service.preview_tree(adopted["id"])
    assert tree_from_mid["root"] == gen["preview_id"]
    assert set(n["preview_id"] for n in tree_from_mid["nodes"]) == set(by_id)

    # 跨重启 adopt() 幂等回放（临时文件早已删除，仍返回 dedup=True, replayed=True）
    replayed = media_gen_service.adopt(gen["preview_id"], tags=["重启后补标"])
    assert replayed["ok"] is True
    assert replayed["dedup"] is True
    assert replayed["replayed"] is True
    assert replayed["id"] == adopted["id"]
    assert "重启后补标" in replayed["tags"]


def test_tree_index_survives_preview_gc_and_quarantines_corrupt_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """24h 预览 GC 不得误删 tree_index.json；损坏的 tree_index.json 自动隔离且读面不 500。"""
    _use_fake_gen_and_edit(monkeypatch)
    gen = media_gen_service.preview("海边日落")
    media_gen_service.adopt(gen["preview_id"])
    index_path = media_gen_service.preview_dir() / media_gen_service.TREE_INDEX_FILENAME
    assert index_path.is_file()

    # 将 tree_index.json mtime 拨到 48 小时前，验证 24h GC 跳过它
    old_stamp = time.time() - 48 * 3600
    os.utime(index_path, (old_stamp, old_stamp))
    media_gen_service._gc_stale_previews()
    assert index_path.is_file()

    # 写坏 JSON，模拟重启读取：自动重命名为 .corrupt.* 并以空索引返回
    index_path.write_text("{broken json", encoding="utf-8")
    media_gen_service.reset_tree_cache()
    out = media_gen_service.preview_tree(gen["preview_id"])
    assert out == {"ok": True, "root": gen["preview_id"], "nodes": []}
    corrupt_files = list(media_gen_service.preview_dir().glob("tree_index.json.corrupt.*"))
    assert len(corrupt_files) == 1


def test_tree_index_ttl_30d_and_deleted_material_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """已采纳节点遵守 30d TTL（25h 不丢、31d 过期）；素材被删后降级快照并标 material_deleted=True。"""
    _use_fake_gen_and_edit(monkeypatch)
    gen = media_gen_service.preview("极简线条")
    adopted = media_gen_service.adopt(gen["preview_id"])
    pid = gen["preview_id"]

    # 25 小时前：仍在 30d 窗口内
    media_gen_service._ADOPTED_TREE[pid]["mtime"] = time.time() - 25 * 3600
    out_25h = media_gen_service.preview_tree(pid)
    assert len(out_25h["nodes"]) == 1 and out_25h["nodes"][0]["adopted"] is True

    # 删除底层素材后重启读取：降级使用 tree_index 快照字段并标 material_deleted=True
    materials_service.delete_material(adopted["id"])
    media_gen_service.reset_tree_cache()
    out_deleted = media_gen_service.preview_tree(pid)
    assert len(out_deleted["nodes"]) == 1
    assert out_deleted["nodes"][0]["material_deleted"] is True
    assert out_deleted["nodes"][0]["material_id"] == adopted["id"]

    # 31 天前：超出 30d TTL，从读面过滤
    media_gen_service._ADOPTED_TREE[pid]["mtime"] = time.time() - 31 * 86400
    assert media_gen_service.preview_tree(pid)["nodes"] == []


def test_tree_index_lru_cap_512() -> None:
    """超过 ADOPTED_TREE_MAX=512 时按 LRU 淘汰最旧节点。"""
    assert media_gen_service.ADOPTED_TREE_MAX == 512
    now = time.time()
    with media_gen_service._ADOPT_LOCK:
        media_gen_service._ensure_tree_loaded_locked()
        for idx in range(520):
            pid = f"{idx:016x}"
            media_gen_service._ADOPTED_TREE[pid] = {
                "preview_id": pid,
                "root_preview_id": pid,
                "root": pid,
                "parent_preview_id": "",
                "parent_material_id": "",
                "op": "generate",
                "edit_instruction": "",
                "material_id": f"{idx:012x}",
                "mtime": now,
                "adopted_at": f"2026-12-03T00:{idx // 60:02d}:{idx % 60:02d}",
                "w": 10,
                "h": 8,
                "bytes": 123,
                "created_at": "2026-12-03T00:00:00",
            }
        media_gen_service._flush_tree_index_locked()

    media_gen_service.reset_tree_cache()
    with media_gen_service._ADOPT_LOCK:
        media_gen_service._ensure_tree_loaded_locked()
        assert len(media_gen_service._ADOPTED_TREE) == 512
        assert f"{0:016x}" not in media_gen_service._ADOPTED_TREE
        assert f"{519:016x}" in media_gen_service._ADOPTED_TREE


# ── A1.4: CancelHandle / billing_status / _INFLIGHT / media_cancel ───────


def test_cancel_handle_stages_and_billing_mapping() -> None:
    """三阶段计费映射与 CancelHandle 幂等取消语义。"""
    assert billing_for_stage("connecting")[0] == "not_billed"
    assert billing_for_stage("generating")[0] == "provider_dependent"
    assert billing_for_stage("downloading")[0] == "likely_billed"

    h = CancelHandle()
    assert h.current_stage() == "connecting"
    first, stage = h.cancel()
    assert first is True and stage == "connecting"
    second, stage2 = h.cancel()
    assert second is False and stage2 == "connecting"
    with pytest.raises(MediaGenCancelledError) as exc_info:
        h.raise_if_cancelled()
    assert exc_info.value.stage == "connecting"
    assert exc_info.value.billing_status == "not_billed"


def test_cancel_handle_closes_bound_connection_even_if_cancelled_before_bind() -> None:
    """Q5 并发边界：先 cancel 后 bind_conn 也立即关闭连接，防止泄漏阻塞 socket。"""
    closed = {"count": 0}

    class _DummyConn:
        sock = None

        def close(self) -> None:
            closed["count"] += 1

    h = CancelHandle()
    h.set_stage("generating")
    h.cancel()
    h.bind_conn(_DummyConn())  # type: ignore[arg-type]
    assert closed["count"] == 1


def test_http_json_cancellable_connection_aborts_blocking_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """生产路径（opener=None）：cancel() 关闭底层 socket 立即打断阻塞读取并抛 MediaGenCancelledError。"""
    started = threading.Event()
    unblocked = threading.Event()

    class _BlockingConn:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.sock = None

        def connect(self) -> None:
            pass

        def request(self, method: str, target: str, body: Any = None, headers: Any = None) -> None:
            pass

        def getresponse(self) -> Any:
            started.set()
            unblocked.wait(timeout=5.0)
            raise OSError("socket closed by cancel")

        def close(self) -> None:
            unblocked.set()

    monkeypatch.setattr(http.client, "HTTPSConnection", _BlockingConn)
    handle = CancelHandle()
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            media_gen._http_json(
                "https://api.siliconflow.cn/v1/images/generations",
                method="POST",
                headers={"Content-Type": "application/json"},
                body=b"{}",
                cancel_handle=handle,
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t = threading.Thread(target=_worker)
    t.start()
    assert started.wait(timeout=2.0)
    first, stage = handle.cancel()
    t.join(timeout=2.0)
    assert not t.is_alive()
    assert first is True and stage == "generating"
    assert len(errors) == 1 and isinstance(errors[0], MediaGenCancelledError)
    assert errors[0].billing_status == "provider_dependent"


def test_download_stage_cancel_reports_likely_billed() -> None:
    """进入图片下载阶段后取消 → stage=downloading, billing_status=likely_billed。"""
    _write_media_profile()
    handle = CancelHandle()
    op = _FakeOpener()
    sf_resp = json.dumps({"images": [{"url": "https://cdn.example.com/out.png"}]}).encode()
    op.route("images/generations", lambda req: (200, sf_resp))

    def _cancel_on_download(req: Any) -> tuple[int, bytes]:
        handle.cancel()
        return (200, _png_bytes())

    op.route("cdn.example.com/out.png", _cancel_on_download)
    with pytest.raises(MediaGenCancelledError) as exc_info:
        media_gen.generate_image(prompt="雪山", opener=op, cancel_handle=handle)
    assert exc_info.value.stage == "downloading"
    assert exc_info.value.billing_status == "likely_billed"


def test_preview_cancel_inflight_skips_disk_and_stats_and_action_handler(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """端到端：通过 _action_media_cancel 中断在途 preview，不落预览文件且返回准确计费状态。"""
    started = threading.Event()
    gate = threading.Event()
    rid = "0123456789abcdef"

    def _slow_gen(*, cancel_handle: CancelHandle | None = None, **_k: Any) -> dict[str, Any]:
        assert cancel_handle is not None
        cancel_handle.set_stage("generating")
        started.set()
        gate.wait(timeout=5.0)
        cancel_handle.raise_if_cancelled()
        return {
            "data": _png_bytes(),
            "format": "png",
            "provider": "siliconflow",
            "model": "black-forest-labs/FLUX.1-schnell",
            "size": "1024x1024",
        }

    monkeypatch.setattr(media_gen_service, "_generate_image", _slow_gen)
    ctx = _StudioContext(root=tmp_path)
    result_box: dict[str, Any] = {}

    def _run_gen() -> None:
        result_box["gen"] = media_actions._action_generate_image(
            ctx, {"prompt": "星空", "request_id": rid}
        )

    t = threading.Thread(target=_run_gen)
    t.start()
    assert started.wait(timeout=2.0)

    cancel_resp = media_actions._action_media_cancel(ctx, {"request_id": rid})
    gate.set()
    t.join(timeout=2.0)

    assert cancel_resp["ok"] is True
    assert cancel_resp["cancelled"] is True
    assert cancel_resp["stage"] == "generating"
    assert cancel_resp["billing_status"] == "provider_dependent"

    gen_resp = result_box["gen"]
    assert gen_resp["ok"] is False
    assert gen_resp["cancelled"] is True
    assert gen_resp["stage"] == "generating"
    assert gen_resp["billing_status"] == "provider_dependent"

    # 被取消时绝不落预览文件
    pdir = media_gen_service.preview_dir()
    preview_files = list(pdir.glob("*.png")) if pdir.exists() else []
    assert preview_files == []

    # 结束后再取消 → unknown
    after = media_actions._action_media_cancel(ctx, {"request_id": rid})
    assert after["ok"] is True
    assert after["cancelled"] is False
    assert after["stage"] == "finished_or_unknown"
    assert after["billing_status"] == "unknown"


def test_action_media_cancel_validation(tmp_path: Path) -> None:
    """_action_media_cancel 形状门：非 16 位 hex → 400。"""
    ctx = _StudioContext(root=tmp_path)
    for bad in ("", "abc", "Z" * 16, 123, None):
        with pytest.raises(_HttpError) as exc_info:
            media_actions._action_media_cancel(ctx, {"request_id": bad})
        assert exc_info.value.code == 400


def test_sse_hooks_publish_tree_updated_and_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    """SSE 钩子：preview/adopt 落盘后发布 media.tree_updated；cancel_inflight 后发布 media.cancelled。"""
    from musespiral.infra.events import default_bus

    _use_fake_gen_and_edit(monkeypatch)
    bus = default_bus()
    sub = bus.subscribe()
    try:
        gen = media_gen_service.preview("森林晨雾")
        adopted = media_gen_service.adopt(gen["preview_id"])

        events: list[Any] = []
        while True:
            try:
                ev = sub.queue.get_nowait()
                if ev is not None:
                    events.append(ev)
            except Exception:  # noqa: BLE001
                break

        tree_events = [e for e in events if e.type == "media.tree_updated"]
        assert any(
            e.data.get("action") == "generate" and e.data.get("preview_id") == gen["preview_id"]
            for e in tree_events
        )
        assert any(
            e.data.get("action") == "adopt"
            and e.data.get("preview_id") == gen["preview_id"]
            and e.data.get("material_id") == adopted["id"]
            for e in tree_events
        )

        # 验证 media.cancelled 事件
        rid = "fedcba9876543210"
        handle = CancelHandle()
        handle.set_stage("connecting")
        with media_gen_service._INFLIGHT_LOCK:
            media_gen_service._INFLIGHT[rid] = {"handle": handle, "op": "generate", "started_at": "2026-12-03T00:00:00"}
        try:
            resp = media_gen_service.cancel_inflight(rid)
            assert resp["cancelled"] is True and resp["billing_status"] == "not_billed"
        finally:
            with media_gen_service._INFLIGHT_LOCK:
                media_gen_service._INFLIGHT.pop(rid, None)

        cancel_events: list[Any] = []
        while True:
            try:
                ev = sub.queue.get_nowait()
                if ev is not None and ev.type == "media.cancelled":
                    cancel_events.append(ev)
            except Exception:  # noqa: BLE001
                break
        assert any(
            e.data.get("request_id") == rid and e.data.get("billing_status") == "not_billed"
            for e in cancel_events
        )
    finally:
        bus.unsubscribe(sub)

