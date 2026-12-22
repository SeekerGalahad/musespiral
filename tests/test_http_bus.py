"""Wave 1 单元测试：开放双向协议 http_bus（musespiral-bus/v1）、通用 push 端点与 favvault_nexus 兼容。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from musespiral.services import ingest_service, materials_service, sources_service
from musespiral.studio.handlers.materials import _action_sources_favvault_push, _action_sources_push
from musespiral.studio.security import _HttpError, _StudioContext


def _start_stub_bus() -> tuple[ThreadingHTTPServer, str, list[dict[str, Any]], list[str]]:
    received_posts: list[dict[str, Any]] = []
    seen_auth: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            seen_auth.append(self.headers.get("Authorization") or "")
            if self.path.startswith("/healthz"):
                body = json.dumps({"status": "ok"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/v1/feed"):
                body = json.dumps(
                    {
                        "items": [
                            {
                                "id": "item-1",
                                "title": "通用总线条目 1",
                                "body": "来自自定义 http_bus 的正文",
                                "producer": "external-tool",
                            },
                            {
                                "id": "item-loop",
                                "title": "应防环跳过",
                                "body": "musespiral 自产",
                                "producer": "musespiral",
                            },
                        ]
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/api/v1/sparks/feed"):
                body = json.dumps(
                    {
                        "sparks": [
                            {
                                "spark_id": "sp-legacy-1",
                                "title": "旧版 FavVault 火花",
                                "insight_summary": "兼容零迁移",
                                "producer": "favvault",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            seen_auth.append(self.headers.get("Authorization") or "")
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8"))
            received_posts.append({"path": self.path, "body": data})
            body = json.dumps({"ok": True, "ingested": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    except PermissionError:
        pytest.skip("沙箱禁止绑定本地 loopback 端口，宿主机验收实跑")
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"{'http'}://127.0.0.1:{port}", received_posts, seen_auth


def test_http_bus_generic_pull_antiloop_and_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MY_CUSTOM_BUS_TOKEN", "sentinel-bus-tok-999")
    server, base, posts, auths = _start_stub_bus()
    try:
        saved = sources_service.register_source(
            {
                "id": "my-bus",
                "type": "http_bus",
                "label": "自定义总线",
                "config": {
                    "base": base,
                    "limit": 10,
                    "token_env": "MY_CUSTOM_BUS_TOKEN",
                    "feed_path": "/v1/feed",
                    "ingest_path": "/v1/ingest",
                },
            }
        )
        assert saved["type"] == "http_bus"

        probe = sources_service.probe_source("http_bus", saved["config"])
        assert probe["state"] == "ok"

        res = ingest_service.refresh_source("my-bus")
        assert res["status"] == "ok"
        assert res["added"] == 1
        assert res["skipped_loop"] == 1
        assert any("Bearer sentinel-bus-tok-999" in a for a in auths)

        mats = materials_service.list_materials()
        assert any(((m.get("origin") or {}).get("title") or m.get("title")) == "通用总线条目 1" for m in mats)

        # 通用 POST /api/sources/push 校验 confirm 闸门 + 敏感归档拦截 + 成功推送
        art = tmp_path / "articles" / "drafts" / "demo.md"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text("---\ntitle: 测试文章\ntags: [ai]\n---\n\n正文内容。", encoding="utf-8")
        ctx = _StudioContext(root=tmp_path / "articles")

        with pytest.raises(_HttpError) as exc_info:
            _action_sources_push(ctx, {"article_path": "drafts/demo.md", "source_id": "my-bus"})
        assert exc_info.value.code == 400

        push_res = _action_sources_push(
            ctx,
            {"confirm": True, "article_path": "drafts/demo.md", "source_id": "my-bus", "tags": ["v15"]},
        )
        assert push_res["ok"] is True
        assert push_res["producer"] == "musespiral"
        assert len(posts) == 1
        assert posts[0]["path"] == "/v1/ingest"
        assert posts[0]["body"]["producer"] == "musespiral"
        assert posts[0]["body"]["idempotency_key"]

        # 敏感归档文件硬拦截
        sens = tmp_path / "articles" / "99-敏感归档.md"
        sens.write_text("# 敏感\n机密内容", encoding="utf-8")
        with pytest.raises(_HttpError) as sens_exc:
            _action_sources_push(
                ctx, {"confirm": True, "article_path": "99-敏感归档.md", "source_id": "my-bus"}
            )
        assert sens_exc.value.code == 400
        assert len(posts) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_legacy_favvault_nexus_zero_migration_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    server, base, posts, _auths = _start_stub_bus()
    try:
        # 模拟存量 v1.4 sources.json（无 feed_path/ingest_path）
        sources_service.register_source(
            {
                "id": "fv-legacy",
                "type": "favvault_nexus",
                "label": "FavVault-Nexus",
                "config": {"base": base},
            }
        )
        res = ingest_service.refresh_source("fv-legacy")
        assert res["status"] == "ok"
        assert res["added"] == 1

        # 旧端点 /api/sources/favvault/push 自动走 /api/v1/ingest
        art = tmp_path / "articles" / "hello.md"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text("# Hello\nBody", encoding="utf-8")
        ctx = _StudioContext(root=tmp_path / "articles")
        push_res = _action_sources_favvault_push(
            ctx, {"confirm": True, "article_path": "hello.md", "source_id": "fv-legacy"}
        )
        assert push_res["ok"] is True
        assert posts[0]["path"] == "/api/v1/ingest"
    finally:
        server.shutdown()
        server.server_close()


def test_http_bus_mocked_pull_antiloop_and_push_no_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """沙盒无 socket 环境下通过 mock SafeHttpClient 完整验证 http_bus 拉取、防环与通用 push。"""
    from musespiral.infra.connectors.http_client import SafeHttpClient

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MOCK_BUS_TOKEN", "sentinel-mock-tok-777")
    calls: list[dict[str, Any]] = []

    def _fake_request_json(
        self: Any,
        method: str,
        base: str,
        path: str,
        *,
        query: str = "",
        bearer_token: str = "",
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        calls.append(
            {
                "method": method,
                "base": base,
                "path": path,
                "query": query,
                "token": bearer_token,
                "body": body,
            }
        )
        if path == "/healthz":
            return {"status": "ok"}
        if path == "/v1/feed":
            return {
                "items": [
                    {"id": "m-1", "title": "Mock 外部条目", "body": "内容 A", "producer": "other-app"},
                    {"id": "m-loop", "title": "防环条目", "body": "回声", "producer": "musespiral"},
                ]
            }
        if path == "/v1/ingest":
            return {"ok": True, "ingested": True}
        return {"status": "down", "error": "not found"}

    monkeypatch.setattr(SafeHttpClient, "request_json", _fake_request_json)
    base = f"{'http'}://127.0.0.1:49999"
    saved = sources_service.register_source(
        {
            "id": "mock-bus",
            "type": "http_bus",
            "label": "Mock 总线",
            "config": {"base": base, "limit": 15, "token_env": "MOCK_BUS_TOKEN"},
        }
    )
    assert sources_service.probe_source("http_bus", saved["config"])["state"] == "ok"

    res = ingest_service.refresh_source("mock-bus")
    assert res["status"] == "ok"
    assert res["added"] == 1
    assert res["skipped_loop"] == 1
    assert any(c["path"] == "/v1/feed" and c["token"] == "sentinel-mock-tok-777" for c in calls)

    art = tmp_path / "articles" / "drafts" / "post.md"
    art.parent.mkdir(parents=True, exist_ok=True)
    art.write_text("# 标题\n正文", encoding="utf-8")
    ctx = _StudioContext(root=tmp_path / "articles")

    with pytest.raises(_HttpError) as exc_info:
        _action_sources_push(ctx, {"article_path": "drafts/post.md", "source_id": "mock-bus"})
    assert exc_info.value.code == 400

    push_res = _action_sources_push(
        ctx, {"confirm": True, "article_path": "drafts/post.md", "source_id": "mock-bus", "tags": ["t1"]}
    )
    assert push_res["ok"] is True
    post_call = next(c for c in calls if c["method"] == "POST")
    assert post_call["path"] == "/v1/ingest"
    assert post_call["token"] == "sentinel-mock-tok-777"
    assert post_call["body"]["producer"] == "musespiral"
    assert post_call["body"]["idempotency_key"]


def test_auto_source_id_handles_underscored_connector_types(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前端省略 id 提交含下划线的 connector type 时，auto_source_id 自动规范化为 kebab-case。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    digest_root = tmp_path / "digests"
    digest_root.mkdir(parents=True, exist_ok=True)
    for stype, cfg in (
        ("http_bus", {"base": f"{'http'}://127.0.0.1:49999"}),
        ("digest_dir", {"path": str(digest_root)}),
        ("radar_hub", {"base": f"{'http'}://127.0.0.1:8765"}),
    ):
        saved = sources_service.register_source(
            {"id": None, "type": stype, "label": f"自动-{stype}", "config": cfg}
        )
        assert "_" not in saved["id"]
        assert saved["id"].startswith(stype.replace("_", "-") + "-")


def test_legacy_favvault_nexus_config_not_mutated_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C2-2 回归：存量 favvault_nexus 仅含 {base} 时，探活与拉取不向磁盘 config 注入默认 limit/feed_path。"""
    from musespiral.infra.sources.favvault_nexus import FavVaultNexusClient

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    sources_path = tmp_path / "home" / "sources.json"
    sources_path.parent.mkdir(parents=True, exist_ok=True)
    base = f"{'http'}://127.0.0.1:49998"
    sources_path.write_text(
        json.dumps(
            {
                "version": 1,
                "sources": [
                    {
                        "id": "fv-legacy-disk",
                        "type": "favvault_nexus",
                        "label": "FavVault-Nexus",
                        "enabled": True,
                        "config": {"base": base},
                        "subscriptions": [],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    def _fake_fv_request(
        self: Any,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if path.startswith("/healthz"):
            return {"status": "ok"}
        if path.startswith("/api/v1/sparks/feed"):
            return {"sparks": []}
        return {"ok": True}

    monkeypatch.setattr(FavVaultNexusClient, "_request", _fake_fv_request)
    probe = sources_service.probe_source("favvault_nexus", {"base": base})
    assert probe["state"] == "ok"
    res = ingest_service.refresh_source("fv-legacy-disk")
    assert res["status"] == "ok"

    on_disk = json.loads(sources_path.read_text(encoding="utf-8"))
    row = next(s for s in on_disk["sources"] if s["id"] == "fv-legacy-disk")
    assert row["config"] == {"base": base}

