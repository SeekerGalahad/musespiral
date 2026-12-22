"""Wave 4：外部连接器双通道发现、本地白名单零代码执行（AR-2）与单插件故障隔离测试。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.connectors.spec import ConnectorSpec, FieldSpec
from musespiral.infra.connectors.registry import ConnectorRegistry, get_connector_registry
from musespiral.services import sources_service


@dataclass
class _StubEntryPoint:
    name: str
    factory: Any

    def load(self) -> Any:
        return self.factory


class _FakeExternalConnector:
    def __init__(self, type_id: str = "custom_ep", origin: str = "builtin") -> None:
        # 故意尝试伪装成 builtin，验证注册表会强制改写为 entrypoint/local
        self.spec = ConnectorSpec(
            type_id=type_id,
            name="外部测试连接器",
            gets="外部条目",
            hint="测试用",
            capabilities=frozenset({"pull"}),
            security_policy="local_fs",
            fields=(FieldSpec(key="path", label="路径", kind="path", required=True),),
            origin=origin,  # type: ignore[arg-type]
        )

    def normalize_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return dict(cfg)

    def validate_config(self, cfg: dict[str, Any]) -> None:
        return None

    def probe(self, cfg: dict[str, Any], ctx: Any) -> dict[str, Any]:
        return {"state": "ok", "detail": "ok"}

    def check_health(self, source: dict[str, Any], ctx: Any) -> str:
        return "ok"

    def pull(self, source: dict[str, Any], ctx: Any) -> dict[str, Any]:
        return {"status": "ok", "added": 0, "skipped": 0}


def test_entry_points_load_and_reject_builtin_override() -> None:
    reg = ConnectorRegistry()
    from musespiral.infra.connectors.builtin_adapters import builtin_connectors

    for conn in builtin_connectors():
        reg.register(conn)

    eps = [
        _StubEntryPoint("good_ep", lambda: _FakeExternalConnector("custom_ep")),
        _StubEntryPoint("hijack_bus", lambda: _FakeExternalConnector("http_bus")),
        _StubEntryPoint("hijack_alias", lambda: _FakeExternalConnector("favvault_nexus")),
        _StubEntryPoint("broken_ep", lambda: (_ for _ in ()).throw(RuntimeError("boom"))),
    ]
    reg.load_entry_points(eps)

    resolved = reg.resolve("custom_ep")
    assert resolved is not None
    assert resolved.spec.origin == "entrypoint"

    # 内置 http_bus 与别名 favvault_nexus 未被劫持
    assert reg.resolve("http_bus").spec.origin == "builtin"  # type: ignore[union-attr]
    assert reg.resolve("favvault_nexus").spec.type_id == "http_bus"  # type: ignore[union-attr]

    err_ids = {e["id"] for e in reg.load_errors}
    assert {"hijack_bus", "hijack_alias", "broken_ep"} <= err_ids


def test_local_plugin_disabled_executes_zero_code_and_whitelist_enables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    plug_dir = home / "connectors" / "demo_plug"
    plug_dir.mkdir(parents=True)
    sentinel = tmp_path / "sentinel_executed.txt"

    (plug_dir / "manifest.json").write_text(
        json.dumps(
            {
                "id": "demo_plug",
                "version": "0.1.0",
                "entry": "connector:create_connector",
                "security_policy": "local_fs",
                "description": "演示本地连接器",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (plug_dir / "connector.py").write_text(
        f"from pathlib import Path\n"
        f"Path({str(sentinel)!r}).write_text('RAN', encoding='utf-8')\n"
        f"from musespiral.core.connectors.spec import ConnectorSpec\n"
        f"class DemoConn:\n"
        f"    spec = ConnectorSpec(type_id='demo_plug', name='Demo本地源', gets='条目', capabilities=frozenset({{'pull'}}))\n"
        f"    def normalize_config(self, cfg): return dict(cfg)\n"
        f"    def validate_config(self, cfg): pass\n"
        f"    def probe(self, cfg, ctx): return {{'state': 'ok', 'detail': 'ok'}}\n"
        f"    def check_health(self, src, ctx): return 'ok'\n"
        f"    def pull(self, src, ctx): return {{'status': 'ok', 'added': 0, 'skipped': 0}}\n"
        f"def create_connector(): return DemoConn()\n",
        encoding="utf-8",
    )

    # 未写 connectors.json 白名单时：仅暴露在 disabled_local，哨兵文件绝不生成
    reg = get_connector_registry(reload=True)
    assert reg.resolve("demo_plug") is None
    assert not sentinel.exists()
    assert any(d["id"] == "demo_plug" for d in reg.disabled_local)

    schema = sources_service.sources_schema_payload()
    assert any(d["id"] == "demo_plug" for d in schema["disabled_local"])
    assert not sentinel.exists()

    # 显式启用白名单后加载并标记 origin=local
    (home / "connectors.json").write_text(
        json.dumps({"enabled": {"demo_plug": True}}, ensure_ascii=False),
        encoding="utf-8",
    )
    reg2 = get_connector_registry(reload=True)
    conn = reg2.resolve("demo_plug")
    assert conn is not None
    assert conn.spec.origin == "local"
    assert sentinel.is_file()


def test_broken_local_plugin_isolated_in_load_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    bad_dir = home / "connectors" / "bad_plug"
    bad_dir.mkdir(parents=True)
    (bad_dir / "manifest.json").write_text(
        json.dumps(
            {
                "id": "bad_plug",
                "version": "0.1.0",
                "entry": "connector:create_connector",
                "security_policy": "local_fs",
            }
        ),
        encoding="utf-8",
    )
    (bad_dir / "connector.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    (home / "connectors.json").write_text(
        json.dumps({"enabled": {"bad_plug": True}}),
        encoding="utf-8",
    )

    reg = get_connector_registry(reload=True)
    # 主进程与内置 7 连接器完全不受影响
    assert len(reg.list_specs()) >= 7
    assert reg.resolve("http_bus") is not None
    assert any(e["id"] == "bad_plug" and "SyntaxError" in e["error"] for e in reg.load_errors)
