"""Wave 1 · Phase 1A：MCP 高阶媒体与研究工具单测（tools_media.py）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from musespiral.commands.mcp.protocol import JsonRpcError
from musespiral.commands.mcp.tools import TOOL_DEFINITIONS, call_tool
from musespiral.services import agent_service, materials_service
from musespiral.services.materials import highlights_service


def _seed_material(mid: str, title: str, text: str) -> None:
    materials_service.add_material(
        {
            "id": mid,
            "type": "text",
            "fetched_at": "2026-12-17T00:00:00Z",
            "origin": {
                "source_id": "manual",
                "title": title,
                "uri": f"manual://{mid}",
            },
            "payload": {"text": text, "summary": text[:60]},
            "triage": {"tags": ["mcp-test"], "confidence": 0.9, "verified": True},
        }
    )


def _seed_article(root: Path, rel: str = "demo.md") -> Path:
    art = root / rel
    art.parent.mkdir(parents=True, exist_ok=True)
    art.write_text(
        "---\ntitle: 测试文章\ndate: 2026-12-17\n---\n\n"
        "## 第一节 核心观点\n\n本地优先工作台让数据主权回到创作者手里。\n\n"
        "## 第二节 工程实践\n\n小步迭代与自动化门禁显著降低回归风险。\n",
        encoding="utf-8",
    )
    return art


def test_media_tools_registered_with_24_total() -> None:
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert {
        "material_highlights",
        "evidence_matrix_run",
        "xhs_deck_build",
        "video_status",
    } <= names
    assert len(names) == 35


def test_material_highlights_single_and_all_in_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    _seed_material("mat-hl-1", "高亮测试素材", "这是一段用于验证高光锚定的完整原始正文内容。")
    highlights_service.add_highlight(
        "mat-hl-1", quote="高光锚定", note="核心定义", color="amber"
    )

    single = call_tool(
        "material_highlights", {"material_id": "mat-hl-1"}, root=tmp_path, read_only=True
    )
    assert single["ok"] is True
    assert single["total"] == 1
    assert single["highlights"][0]["quote"] == "高光锚定"
    assert single["highlights"][0]["anchored"] is True

    listing = call_tool(
        "material_highlights", {"query": "核心定义", "color": "amber"}, root=tmp_path, read_only=True
    )
    assert listing["ok"] is True
    assert listing["total"] == 1
    assert listing["items"][0]["material_id"] == "mat-hl-1"


def test_video_status_read_only_and_path_traversal_blocked(tmp_path: Path) -> None:
    _seed_article(tmp_path, "post.md")
    res = call_tool("video_status", {"path": "post.md"}, root=tmp_path, read_only=True)
    assert res["ok"] is True
    assert res["path"] == "post.md"
    assert res["exists"] is False
    assert res["mp4_exists"] is False

    # 写入 storyboard.json 后能读到 exists=True
    sb_dir = tmp_path / "post.video"
    sb_dir.mkdir(parents=True, exist_ok=True)
    (sb_dir / "storyboard.json").write_text(
        json.dumps({"slides": [{"id": "s1", "title": "开场"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    res2 = call_tool("video_status", {"path": "post.md"}, root=tmp_path, read_only=True)
    assert res2["exists"] is True
    assert res2["storyboard"]["slides"][0]["id"] == "s1"

    with pytest.raises(Exception):
        call_tool("video_status", {"path": "../etc/passwd"}, root=tmp_path, read_only=True)


def test_xhs_deck_build_dry_run_read_only_and_confirm(tmp_path: Path) -> None:
    _seed_article(tmp_path, "notes/a.md")

    dry = call_tool("xhs_deck_build", {"path": "notes/a.md"}, root=tmp_path, read_only=True)
    assert dry["dry_run"] is True
    assert dry["requires_confirm"] is True
    assert dry["planned_llm_calls"] == 0
    assert not (tmp_path / "notes" / "a.xhs_deck" / "deck.json").exists()

    with pytest.raises(PermissionError):
        call_tool(
            "xhs_deck_build",
            {"path": "notes/a.md", "confirm": True},
            root=tmp_path,
            read_only=True,
        )

    built = call_tool(
        "xhs_deck_build",
        {"path": "notes/a.md", "mode": "deterministic", "ratio": "3:4", "confirm": True},
        root=tmp_path,
        read_only=False,
    )
    assert built["dry_run"] is False
    assert built["slide_count"] >= 2
    assert (tmp_path / "notes" / "a.xhs_deck" / "deck.json").is_file()


def test_evidence_matrix_run_guards_and_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    _seed_material("m1", "来源一", "方案 A 采用本地索引，延迟低于 10ms。")
    _seed_material("m2", "来源二", "方案 B 采用云端向量库，支持跨设备同步。")

    # 参数校验：少于 2 篇素材 / 列数越界
    with pytest.raises(JsonRpcError):
        call_tool(
            "evidence_matrix_run",
            {"material_ids": ["m1"], "topic": "检索方案对比"},
            root=tmp_path,
        )
    with pytest.raises(JsonRpcError):
        call_tool(
            "evidence_matrix_run",
            {"material_ids": ["m1", "m2"], "topic": "检索方案对比", "columns": ["仅一列"]},
            root=tmp_path,
        )

    # confirm=false Dry-Run：零调用、零落盘
    dry = call_tool(
        "evidence_matrix_run",
        {"material_ids": ["m1", "m2"], "topic": "检索方案对比", "include_summary": True},
        root=tmp_path,
        read_only=True,
    )
    assert dry["dry_run"] is True
    assert dry["planned_llm_calls"] == 3
    assert dry["columns"] == ["核心方法", "关键差异", "适用场景"]

    # --read-only 拒绝 confirm=true
    with pytest.raises(PermissionError):
        call_tool(
            "evidence_matrix_run",
            {"material_ids": ["m1", "m2"], "topic": "检索方案对比", "confirm": True},
            root=tmp_path,
            read_only=True,
        )

    # confirm=true 正常委托 agent_service
    called: dict[str, Any] = {}

    def fake_create_run(plan_name: str, mids: list[str], *, params: dict[str, str] | None = None) -> dict[str, Any]:
        called["plan_name"] = plan_name
        called["mids"] = list(mids)
        called["params"] = dict(params or {})
        return {
            "run_id": "run-mx-001",
            "plan": {"plan": plan_name},
            "ctx": {},
            "material_ids": list(mids),
            "ai_cfg": {},
        }

    def fake_execute(*_a: Any, **_kw: Any) -> dict[str, Any]:
        return {"id": "run-mx-001", "status": "done"}

    def fake_read_run(run_id: str) -> dict[str, Any]:
        return {"id": run_id, "matrix": {"stats": {"rows_ok": 2}, "rows": []}}

    monkeypatch.setattr(agent_service, "create_run", fake_create_run)
    monkeypatch.setattr(agent_service, "_execute", fake_execute)
    monkeypatch.setattr(agent_service, "read_run", fake_read_run)

    res = call_tool(
        "evidence_matrix_run",
        {
            "material_ids": ["m1", "m2"],
            "topic": "检索方案对比",
            "columns": ["方法", "延迟"],
            "confirm": True,
        },
        root=tmp_path,
        read_only=False,
    )
    assert res["dry_run"] is False
    assert res["run_id"] == "run-mx-001"
    assert res["status"] == "done"
    assert res["matrix"]["stats"]["rows_ok"] == 2
    assert called["params"]["columns"] == "方法|延迟"
