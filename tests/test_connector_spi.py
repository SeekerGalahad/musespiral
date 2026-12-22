"""Wave 1 单元测试：Source Connector SPI v1、注册表、Schema 读面与全局安全红线。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.connectors.spec import (
    reject_plaintext_secrets,
    validate_env_var_name,
    validate_relative_path,
)
from musespiral.infra.connectors.registry import get_connector_registry
from musespiral.infra.sources import registry as src_registry
from musespiral.studio import routing
from musespiral.studio.security import _StudioContext


def test_connector_registry_resolves_builtins_and_alias() -> None:
    reg = get_connector_registry(reload=True)
    for tid in ("rss", "kb", "dir", "radar_hub", "internal", "http_bus"):
        assert reg.resolve(tid) is not None
    # favvault_nexus 作为 http_bus 的零迁移兼容别名
    assert reg.resolve("favvault_nexus") is reg.resolve("http_bus")


def test_get_sources_schema_endpoint_returns_structured_specs(tmp_path: Path) -> None:
    ctx = _StudioContext(root=tmp_path)
    assert "/api/sources/schema" in routing._GET_ROUTES
    code, ctype, raw = routing._get_response(ctx, "/api/sources/schema", {})
    assert code == 200
    assert "application/json" in ctype
    payload = json.loads(raw.decode("utf-8"))
    assert payload["ok"] is True
    by_id = {item["type_id"]: item for item in payload["types"]}
    assert "http_bus" in by_id
    hb = by_id["http_bus"]
    assert "favvault_nexus" in hb["aliases"]
    assert set(hb["capabilities"]) == {"pull", "push"}
    preset_ids = {p["id"] for p in hb["presets"]}
    assert {"custom", "favvault_nexus"} <= preset_ids
    fv = next(p for p in hb["presets"] if p["id"] == "favvault_nexus")
    assert fv["defaults"]["feed_path"] == "/api/v1/sparks/feed"
    assert fv["defaults"]["ingest_path"] == "/api/v1/ingest"


@pytest.mark.parametrize(
    "bad_key",
    ["token", "api_key", "apikey", "secret", "password", "bearer", "access_token"],
)
def test_global_plaintext_secret_rejected_across_all_types(bad_key: str) -> None:
    with pytest.raises(ValueError, match="明文凭据"):
        reject_plaintext_secrets({bad_key: "sk-live-secret-123"})

    with pytest.raises(ValueError, match="明文凭据"):
        src_registry.validate_source(
            {
                "id": "my-dir",
                "type": "dir",
                "config": {"path": "/tmp", bad_key: "leaked-value"},
            }
        )


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "v1/feed",
        "//evil.example/feed",
        "/v1/../../etc/passwd",
        "/v1@evil.example/feed",
        "/v1/feed with space",
    ],
)
def test_validate_relative_path_blocks_ssrf_bypass(bad_path: str) -> None:
    with pytest.raises(ValueError):
        validate_relative_path(bad_path, field_name="feed_path")


def test_validate_env_var_name_rejects_raw_tokens() -> None:
    assert validate_env_var_name("MY_BUS_TOKEN") == "MY_BUS_TOKEN"
    with pytest.raises(ValueError):
        validate_env_var_name("sk-1234567890abcdef")
    with pytest.raises(ValueError):
        validate_env_var_name("lowercase_token")
