"""Wave 4：MCP 2.2（37 工具）`list_connectors` 与 `sync_connector` 单元测试。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.commands.mcp.server import McpStdioServer
from musespiral.commands.mcp.tools import TOOL_DEFINITIONS, call_tool
from musespiral.services import sources_service


def test_mcp_tool_count_is_37_and_includes_v15_and_v14_tools(tmp_path: Path) -> None:
    names = [t["name"] for t in TOOL_DEFINITIONS]
    assert len(names) == 37
    assert "list_connectors" in names
    assert "sync_connector" in names
    # 旧 v1.4 工具 100% 保留
    assert "list_radar_dates" in names
    assert "sync_favvault_sparks" in names

    for ro in (False, True):
        srv = McpStdioServer(tmp_path, read_only=ro)
        resp = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert resp is not None
        assert len(resp["result"]["tools"]) == 37


def test_list_connectors_works_in_read_only_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    digest_dir = tmp_path / "daily"
    digest_dir.mkdir()
    sources_service.register_source(
        {
            "id": "obs-daily",
            "type": "digest_dir",
            "label": "Obsidian 日报",
            "config": {"path": str(digest_dir)},
            "enabled": True,
        }
    )

    out = call_tool(
        "list_connectors",
        {"include_disabled": True},
        root=tmp_path,
        read_only=True,
    )
    assert out["ok"] is True
    assert out["count"] >= 7
    by_id = {c["type_id"]: c for c in out["connectors"]}
    assert "http_bus" in by_id
    assert "favvault_nexus" in by_id["http_bus"]["aliases"]
    assert by_id["digest_dir"]["instance_count"] == 1
    assert "brief" in by_id["digest_dir"]["capabilities"]
    assert isinstance(out["disabled_local"], list)
    assert isinstance(out["load_errors"], list)


def test_sync_connector_dry_run_readonly_and_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    daily = tmp_path / "daily"
    daily.mkdir()
    (daily / "2026-12-22.md").write_text(
        "# 2026-12-22\n\n## 测试笔记\n- [一条测试](https://example.invalid/a) — 摘要正文\n",
        encoding="utf-8",
    )
    sources_service.register_source(
        {
            "id": "obs-daily",
            "type": "digest_dir",
            "label": "Obsidian 日报",
            "config": {"path": str(daily), "parser": "generic_md"},
            "enabled": True,
        }
    )

    # 1. confirm=false → dry-run 探活，零写盘，--read-only 下可用
    dry = call_tool(
        "sync_connector",
        {"source_id": "obs-daily", "confirm": False},
        root=tmp_path,
        read_only=True,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert dry["requires_confirm"] is True
    assert dry["status"] == "ok"

    # 2. --read-only 下 confirm=true → PermissionError 硬拒绝
    with pytest.raises(PermissionError, match="--read-only"):
        call_tool(
            "sync_connector",
            {"source_id": "obs-daily", "confirm": True},
            root=tmp_path,
            read_only=True,
        )

    # 3. 普通模式 confirm=true → 真实同步并返回结构化计数，零凭据泄漏
    res = call_tool(
        "sync_connector",
        {"source_id": "obs-daily", "confirm": True},
        root=tmp_path,
        read_only=False,
    )
    assert res["ok"] is True
    assert res["dry_run"] is False
    assert res["source_id"] == "obs-daily"
    assert res["connector"] == "digest_dir"
    assert res["added"] >= 1
    dumped = json.dumps(res, ensure_ascii=False)
    assert "sk-" not in dumped
