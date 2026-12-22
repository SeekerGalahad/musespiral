"""FavVault-Nexus 知识总线闭环与安全加固单测（v1.4 Wave 1 / F1，全隔离零 socket 依赖）。"""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from musespiral.infra.sources import favvault_nexus, registry
from musespiral.services import favvault_bridge_service, ingest_service, materials_service, sources_service
from musespiral.studio import actions as studio_actions
from musespiral.studio.security import _HttpError, _StudioContext
from musespiral.studio.server import _BINARY_POST_ROUTES


def _url(host: str, port: int, path: str = "") -> str:
    return "".join(("http", ":", "//", f"{host}:{port}{path}"))


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def test_host_allowlist_and_base_validation() -> None:
    assert favvault_nexus.is_allowed_nexus_host("127.0.0.1")
    assert favvault_nexus.is_allowed_nexus_host("localhost")
    assert favvault_nexus.is_allowed_nexus_host("::1")
    assert favvault_nexus.is_allowed_nexus_host("100.64.0.1")
    assert favvault_nexus.is_allowed_nexus_host("100.127.255.254")
    assert not favvault_nexus.is_allowed_nexus_host("8.8.8.8")
    assert not favvault_nexus.is_allowed_nexus_host("100.63.255.255")
    assert not favvault_nexus.is_allowed_nexus_host("100.128.0.1")
    assert not favvault_nexus.is_allowed_nexus_host("198.51.100.1")

    with pytest.raises(ValueError):
        favvault_nexus.FavVaultNexusClient(base_url=_url("198.51.100.1", 47615))
    with pytest.raises(ValueError):
        favvault_nexus.FavVaultNexusClient(base_url="".join(("http", ":", "//", "user:pass@127.0.0.1:47615")))


def test_client_opener_blocks_redirects_bypasses_proxy_and_caps_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = favvault_nexus.FavVaultNexusClient(base_url=_url("127.0.0.1", 47615), timeout=2.0)

    # 1. 验证 opener 零代理拦截（ProxyHandler({}) 替换默认环境代理）且挂载 _NoRedirectHandler
    handlers = client._opener.handlers
    proxy_handlers = [h for h in handlers if isinstance(h, urllib.request.ProxyHandler)]
    assert all(h.proxies == {} for h in proxy_handlers)
    no_redir = [h for h in handlers if isinstance(h, favvault_nexus._NoRedirectHandler)]
    assert len(no_redir) == 1

    # 2. 验证 _NoRedirectHandler 遇到 302 直接抛 HTTPError 阻断重定向
    req = urllib.request.Request(_url("127.0.0.1", 47615, "/api/v1/sparks/feed"))
    with pytest.raises(urllib.error.HTTPError, match="Redirect blocked"):
        no_redir[0].redirect_request(req, None, 302, "Found", {}, _url("8.8.8.8", 80))

    # 3. 验证响应体超过 2 MiB 硬上限被截断并降级灰灯
    big = b"{" + b"a" * (favvault_nexus.MAX_RESPONSE_BYTES + 64) + b"}"
    monkeypatch.setattr(client._opener, "open", lambda _req, timeout=None: _FakeResp(big))
    mom = client.fetch_topics_momentum(limit=5)
    assert favvault_nexus.is_down(mom)
    assert "exceeds" in str(mom.get("error") or "")


def test_registry_and_probe_reject_plaintext_token_and_public_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    assert "favvault_nexus" in registry.SOURCE_TYPES

    saved = sources_service.register_source(
        {
            "id": "fv-local",
            "type": "favvault_nexus",
            "label": "FavVault 本地总线",
            "config": {"base": _url("127.0.0.1", 47615), "limit": 25},
        }
    )
    assert saved["type"] == "favvault_nexus"
    assert saved["config"]["limit"] == 25

    with pytest.raises(ValueError, match="令牌不得写入"):
        sources_service.register_source(
            {
                "id": "fv-bad-tok",
                "type": "favvault_nexus",
                "config": {"base": _url("127.0.0.1", 47615), "token": "secret-123"},
            }
        )

    with pytest.raises(ValueError, match="Disallowed"):
        sources_service.register_source(
            {
                "id": "fv-bad-host",
                "type": "favvault_nexus",
                "config": {"base": _url("8.8.8.8", 47615)},
            }
        )

    pr = sources_service.probe_source("favvault_nexus", {"token": "abc"})
    assert pr["ok"] is True
    assert pr["state"] == "down"


def test_refresh_favvault_nexus_anti_loop_idempotent_and_greylight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    state = {"down": False}

    def _fake_request(self: Any, method: str, path: str, body: Any = None) -> dict[str, Any]:
        if state["down"]:
            return {"status": "down", "error": "connection refused"}
        if path == "/healthz":
            return {"ok": True}
        if path.startswith("/api/v1/sparks/feed"):
            return {
                "sparks": [
                    {"spark_id": "sp-1", "title": "外部火花", "insight_summary": "来自 FavVault", "producer": "favvault"},
                    {"spark_id": "sp-loop-1", "title": "自产回声", "insight_summary": "应跳过", "producer": "musespiral"},
                    {"spark_id": "sp-loop-2", "title": "元数据回声", "summary": "应跳过", "meta": {"producer": "musespiral"}},
                ]
            }
        return {"status": "down", "error": "not found"}

    monkeypatch.setattr(favvault_nexus.FavVaultNexusClient, "_request", _fake_request)
    base = _url("127.0.0.1", 47615)
    sources_service.register_source(
        {"id": "fv-bus", "type": "favvault_nexus", "label": "FavVault", "config": {"base": base, "limit": 20}}
    )

    pr = sources_service.probe_source("favvault_nexus", {"base": base})
    assert pr["state"] == "ok"
    hl = sources_service.check_health("fv-bus")
    assert hl["status"] == "ok"
    last_ok = hl["last_ok"]
    assert last_ok

    r1 = ingest_service.refresh_source("fv-bus")
    assert r1["status"] == "ok"
    assert r1["added"] == 1
    assert r1["skipped_loop"] == 2

    r2 = ingest_service.refresh_source("fv-bus")
    assert r2["status"] == "ok"
    assert r2["added"] == 0
    assert r2["skipped"] == 1
    assert r2["skipped_loop"] == 2
    mats = [m for m in materials_service.list_materials() if (m.get("origin") or {}).get("source_id") == "fv-bus"]
    assert len(mats) == 1

    # 宕机灰灯降级：不抛异常且保留历史 last_ok
    state["down"] = True
    hl_down = sources_service.check_health("fv-bus")
    assert hl_down["status"] == "down"
    assert hl_down["last_ok"] == last_ok
    r_down = ingest_service.refresh_source("fv-bus")
    assert r_down["status"] == "down"
    assert r_down["added"] == 0


def test_push_route_confirm_gate_security_and_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    work = tmp_path / "work"
    work.mkdir()
    art = work / "demo.md"
    art.write_text(
        "---\ntitle: 深度测试文章\ndigest: 一段摘要\ntags:\n  - ai\n---\n\n" + ("正文内容" * 400),
        encoding="utf-8",
    )
    sensitive = work / "99-敏感归档.md"
    sensitive.write_text("# 敏感\n", encoding="utf-8")

    # 不得走二进制旁路
    assert "/api/sources/favvault/push" not in _BINARY_POST_ROUTES
    handler = studio_actions._ACTION_ROUTES["/api/sources/favvault/push"]
    ctx = _StudioContext(root=work)

    received: list[dict[str, Any]] = []
    state = {"down": False}

    def _fake_request(self: Any, method: str, path: str, body: Any = None) -> dict[str, Any]:
        if state["down"]:
            return {"status": "down", "error": "timeout"}
        received.append(dict(body or {}))
        return {"ok": True, "ingested": True}

    monkeypatch.setattr(favvault_nexus.FavVaultNexusClient, "_request", _fake_request)
    sources_service.register_source(
        {"id": "fv-main", "type": "favvault_nexus", "config": {"base": _url("127.0.0.1", 47615)}}
    )

    # 1. confirm 闸门行为验证
    for bad in ({}, {"confirm": False}, {"confirm": "true"}):
        with pytest.raises(_HttpError) as ei:
            handler(ctx, {**bad, "article_path": "demo.md"})
        assert ei.value.code == 400
        assert "confirm" in str(ei.value)

    # 2. 敏感归档拒收
    with pytest.raises(_HttpError) as ei_sens:
        handler(ctx, {"confirm": True, "article_path": "99-敏感归档.md"})
    assert ei_sens.value.code == 400

    # 3. 路径穿越拒收
    with pytest.raises(_HttpError) as ei_trav:
        handler(ctx, {"confirm": True, "article_path": "../outside.md"})
    assert ei_trav.value.code in (400, 403, 404)

    # 4. 合法推送：producer 硬编码 musespiral + 正文 ≤ 1200 字
    res = handler(ctx, {"confirm": True, "article_path": "demo.md", "tags": ["v14"]})
    assert res["ok"] is True
    assert res["producer"] == "musespiral"
    assert len(received) == 1
    assert received[0]["producer"] == "musespiral"
    assert len(received[0]["body"]) <= favvault_bridge_service.MAX_PUSH_BODY_CHARS
    assert "v14" in received[0]["tags"]

    # 5. Nexus 宕机灰灯降级
    state["down"] = True
    res_down = handler(ctx, {"confirm": True, "article_path": "demo.md"})
    assert res_down["ok"] is False
    assert res_down["status"] == "down"
