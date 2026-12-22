"""Tier B-1 B3 测试：纯 Python stdio JSON-RPC 2.0 MCP Server（`musespiral mcp serve`）。

覆盖：
  - JSON-RPC 2.0 协议生命周期（initialize / 版本向下协商 / notifications / ping / 错误码）
  - 8 个 Tool 的 Schema 与完整调用（含 L2 generate_image dry-run & --read-only、
    export_pack dry-run & 落盘、voice_service / editorial_service 优雅降级、路径穿越拦截）
  - 5 类 Resource / Template（resources/list、resources/templates/list、resources/read）
  - stdout 零污染守卫（内部 print() 重定向至 stderr，stdout 仅合法 NDJSON）
  - 错误脱敏（密钥/裸 token/root 外路径打码）
  - 真实子进程 stdio 管道 E2E 验证
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from musespiral.commands.mcp.protocol import (
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSION,
    sanitize_error,
)
from musespiral.commands.mcp.server import McpStdioServer
from musespiral.core.materials import model as mat_model
from musespiral.services import articles_service, materials_service


@pytest.fixture()
def mcp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """隔离 MUSESPIRAL_HOME 与文章根目录，预置测试文章与素材。"""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_INDEX_HOOK", "off")

    root = tmp_path / "articles"
    root.mkdir()
    sub = root / "2026-12"
    sub.mkdir()

    # 主文章 1（draft）
    (sub / "demo.md").write_text(
        "---\n"
        "title: MCP 架构实战\n"
        "status: draft\n"
        "digest: 一篇关于 MCP 协议的测试文章\n"
        "---\n\n"
        "# MCP 架构实战\n\n"
        "这是第一段正文内容，用来验证读取与质量检查。\n",
        encoding="utf-8",
    )
    # 主文章 1 的批注 sidecar
    (sub / "demo.annotations.json").write_text(
        json.dumps([{"id": "a1", "quote": "第一段", "comment": "补充示例"}], ensure_ascii=False),
        encoding="utf-8",
    )
    # 衍生文件（应被 list_articles 排除）
    (sub / "demo.note.md").write_text("配对笔记", encoding="utf-8")
    (sub / "demo.zhihu.md").write_text("---\ntitle: 知乎版\n---\n变体正文\n", encoding="utf-8")
    # 隐藏目录（应被排除）
    hidden = root / ".hidden"
    hidden.mkdir()
    (hidden / "secret.md").write_text("---\ntitle: 隐藏\n---\nsecret\n", encoding="utf-8")
    # 主文章 2（published）
    (root / "published.md").write_text(
        "---\n"
        "title: 已发布文章\n"
        "status: published\n"
        "---\n\n"
        "已发布正文。\n",
        encoding="utf-8",
    )

    # 预置 style_samples.md 用于 get_voice_profile 降级测试
    (home / "style_samples.md").write_text(
        "# 我的写作样本\n\n短句为主，克制表达。\n",
        encoding="utf-8",
    )

    # 预置两条素材
    materials_service.add_material(
        mat_model.make_material(
            mtype="text",
            source_id="manual",
            uri="https://example.com/mcp",
            title="MCP 协议笔记",
            payload={"text": "Model Context Protocol stdio JSON-RPC 2.0 核心要点。" * 30},
            triage={"tags": ["mcp", "architecture"], "verified": True},
            fetched_at="2026-12-03T00:00:00Z",
        )
    )
    materials_service.add_material(
        mat_model.make_material(
            mtype="image",
            source_id="manual",
            uri="file:///cover.png",
            title="封面草图",
            payload={"text": "一张极简深蓝科技感封面图说明"},
            triage={"tags": ["visual"], "verified": False},
            fetched_at="2026-12-03T00:00:01Z",
        )
    )
    return root, home


def _rpc(method: str, params: dict[str, Any] | None = None, req_id: Any = 1) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        msg["id"] = req_id
    if params is not None:
        msg["params"] = params
    return msg


def _parse_tool_json(resp: dict[str, Any]) -> dict[str, Any]:
    assert "result" in resp, f"unexpected error response: {resp}"
    res = resp["result"]
    assert res["isError"] is False, f"tool returned error: {res}"
    return json.loads(res["content"][0]["text"])


# ── 1. 协议生命周期 ─────────────────────────────────────────────────


def test_initialize_and_version_negotiation(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    srv = McpStdioServer(root=root)

    resp = srv.handle_message(
        _rpc("initialize", {"protocolVersion": "2024-11-05", "clientInfo": {"name": "test"}}, 1)
    )
    assert resp is not None
    assert resp["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert resp["result"]["serverInfo"]["name"] == "musespiral"
    assert "tools" in resp["result"]["capabilities"]
    assert "resources" in resp["result"]["capabilities"]

    # 客户端声明 2025-03-26 → 向下协商至 2024-11-05
    resp2 = srv.handle_message(
        _rpc("initialize", {"protocolVersion": "2025-03-26"}, 2)
    )
    assert resp2 is not None
    assert resp2["result"]["protocolVersion"] == "2024-11-05"

    # notifications/initialized 不回响应
    assert srv.handle_message(_rpc("notifications/initialized", {}, req_id=None)) is None

    # ping
    ping_resp = srv.handle_message(_rpc("ping", {}, 3))
    assert ping_resp == {"jsonrpc": "2.0", "id": 3, "result": {}}


def test_protocol_errors_and_cancellation(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    srv = McpStdioServer(root=root)

    # 未知方法 → -32601
    err = srv.handle_message(_rpc("unknown/method", {}, 10))
    assert err is not None
    assert err["error"]["code"] == METHOD_NOT_FOUND

    # 未知工具 → -32602
    err2 = srv.handle_message(_rpc("tools/call", {"name": "no_such_tool", "arguments": {}}, 11))
    assert err2 is not None
    assert err2["error"]["code"] == INVALID_PARAMS

    # 多余参数（additionalProperties: false）→ -32602
    err3 = srv.handle_message(
        _rpc("tools/call", {"name": "list_articles", "arguments": {"bogus": 1}}, 12)
    )
    assert err3 is not None
    assert err3["error"]["code"] == INVALID_PARAMS

    # notifications/cancelled 跳过已取消的请求 id
    assert srv.handle_message(_rpc("notifications/cancelled", {"requestId": 99}, req_id=None)) is None
    assert srv.handle_message(_rpc("ping", {}, 99)) is None


# ── 2. tools/list 与 20 个工具 ───────────────────────────────────────


def test_tools_list_has_exact_20_tools(mcp_env: tuple[Path, Path]) -> None:
    # 8→14（Tier C C4，2026-12-04，正典=TierC-02 §六）：书稿域 6 只读工具
    # （book_list/book_tree/book_read_node/book_context/codex_query/hooks_list）
    # 追加在既有 8 工具之后；全量只读，--read-only 下可用。
    # 14→16（D3，2026-12-06，正典=MCP 写入面裁决 §3.1/§五）：A/B 档候选工具
    # propose_state / stage_draft 追加在末尾（只写 state/patches/ 候选区）。
    # 16→18（P1-3，2026-12-11）：拆书只读树 deconstruct_list /
    # deconstruct_tree_query 追加在末尾（L0 只读，--read-only 下可用）。
    # 18→20（SB-M3，2026-12-12）：逆向设定集 bible_overview / bible_query
    # 追加在末尾（L0 只读，--read-only 下可用）。
    root, _ = mcp_env
    srv = McpStdioServer(root=root)
    resp = srv.handle_message(_rpc("tools/list", {}, 1))
    assert resp is not None
    tools = resp["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names == [
        "search_materials",
        "read_material",
        "get_voice_profile",
        "list_articles",
        "read_article",
        "run_editorial_check",
        "generate_image",
        "export_pack",
        "book_list",
        "book_tree",
        "book_read_node",
        "book_context",
        "codex_query",
        "hooks_list",
        "propose_state",
        "stage_draft",
        "deconstruct_list",
        "deconstruct_tree_query",
        "bible_overview",
        "bible_query",
        "material_highlights",
        "evidence_matrix_run",
        "xhs_deck_build",
        "video_status",
        "studio_home_summary",
        "list_style_dna",
        "bind_style_dna",
        "list_writing_constraints",
        "distill_feedback_draft",
        "preview_video_storyboard",
        "import_radar_digest",
        "draft_from_radar",
        "manage_writing_constraint",
        "list_radar_dates",
        "sync_favvault_sparks",
        "list_connectors",
        "sync_connector",
    ]
    for t in tools:
        assert t["inputSchema"]["type"] == "object"
        assert t["inputSchema"]["additionalProperties"] is False


def test_search_and_read_material(mcp_env: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    root, _ = mcp_env
    from musespiral.services import search_service

    monkeypatch.setattr(search_service, "semantic_ready", lambda: False)
    srv = McpStdioServer(root=root)

    # hybrid 在语义未就绪时自动降级 keyword
    resp = srv.handle_message(
        _rpc("tools/call", {"name": "search_materials", "arguments": {"query": "MCP"}}, 1)
    )
    data = _parse_tool_json(resp)
    assert data["mode_used"] == "keyword"
    assert data["degraded"] is True
    assert data["total"] == 1
    mat_id = data["items"][0]["id"]
    assert data["items"][0]["title"] == "MCP 协议笔记"
    assert data["items"][0]["source_url"] == "https://example.com/mcp"

    # 类型过滤排除 text，仅剩空
    resp_filtered = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "search_materials",
                "arguments": {"query": "MCP", "mode": "keyword", "material_type": "image"},
            },
            2,
        )
    )
    assert _parse_tool_json(resp_filtered)["total"] == 0

    # read_material 带 max_chars 截断
    read_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {"name": "read_material", "arguments": {"material_id": mat_id, "max_chars": 500}},
            3,
        )
    )
    mat_data = _parse_tool_json(read_resp)
    assert mat_data["id"] == mat_id
    assert mat_data["verified"] is True
    assert mat_data["truncated"] is True
    assert len(mat_data["content"]) == 500
    assert mat_data["total_chars"] > 500

    # 不存在的素材 → isError: True
    miss_resp = srv.handle_message(
        _rpc("tools/call", {"name": "read_material", "arguments": {"material_id": "nonexistent"}}, 4)
    )
    assert miss_resp["result"]["isError"] is True


def test_get_voice_profile_fallback_and_voice_md(mcp_env: tuple[Path, Path]) -> None:
    root, home = mcp_env
    srv = McpStdioServer(root=root)

    # 未建 VOICE.md 时自动降级读取 style_samples.md
    resp = srv.handle_message(_rpc("tools/call", {"name": "get_voice_profile", "arguments": {}}, 1))
    data = _parse_tool_json(resp)
    assert data["source"] == "style_samples.md"
    assert data["legacy_fallback"] is True
    assert "短句为主" in data["raw_markdown"]

    # 存在 VOICE.md 时优先读取 VOICE.md
    (home / "VOICE.md").write_text("# Voice\n\n冷静剖析。\n", encoding="utf-8")
    resp2 = srv.handle_message(
        _rpc("tools/call", {"name": "get_voice_profile", "arguments": {"profile": "tech"}}, 2)
    )
    data2 = _parse_tool_json(resp2)
    assert data2["source"] == "VOICE.md"
    assert data2["legacy_fallback"] is False
    assert "冷静剖析" in data2["raw_markdown"]


def test_list_and_read_article_and_traversal_guard(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    srv = McpStdioServer(root=root)

    # list_articles 排除 .note.md / .zhihu.md / .hidden/
    resp = srv.handle_message(_rpc("tools/call", {"name": "list_articles", "arguments": {}}, 1))
    data = _parse_tool_json(resp)
    paths = [item["path"] for item in data["items"]]
    assert data["total"] == 2
    assert set(paths) == {"2026-12/demo.md", "published.md"}
    demo_item = next(i for i in data["items"] if i["path"] == "2026-12/demo.md")
    assert demo_item["variants"] == ["zhihu"]
    assert demo_item["status"] == "draft"

    # 状态筛选
    resp_pub = srv.handle_message(
        _rpc("tools/call", {"name": "list_articles", "arguments": {"status": "published"}}, 2)
    )
    pub_data = _parse_tool_json(resp_pub)
    assert [i["path"] for i in pub_data["items"]] == ["published.md"]

    # read_article 含批注
    resp_read = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "read_article",
                "arguments": {"path": "2026-12/demo.md", "include_annotations": True},
            },
            3,
        )
    )
    art = _parse_tool_json(resp_read)
    assert art["frontmatter"]["title"] == "MCP 架构实战"
    assert "第一段正文" in art["body"]
    assert art["word_count"] > 0
    assert len(art["annotations"]) == 1

    # 路径穿越拦截
    for bad_path in ("../home/style_samples.md", "/etc/passwd", "2026-12/../../secret.md"):
        bad_resp = srv.handle_message(
            _rpc("tools/call", {"name": "read_article", "arguments": {"path": bad_path}}, 4)
        )
        assert bad_resp["result"]["isError"] is True


def test_run_editorial_check_deterministic_and_board_fallback(
    mcp_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _ = mcp_env
    from musespiral.services import editorial_service

    board_calls: list[dict[str, Any]] = []
    orig_run_board = editorial_service.run_board

    def spy_run_board(target: Path, **kwargs: Any) -> dict[str, Any]:
        board_calls.append({"target": target, **kwargs})
        return orig_run_board(target, **kwargs)

    monkeypatch.setattr(editorial_service, "run_board", spy_run_board)

    srv = McpStdioServer(root=root, read_only=False)
    ro_srv = McpStdioServer(root=root, read_only=True)
    original = (root / "2026-12/demo.md").read_text(encoding="utf-8")

    # 1. deterministic 模式（只读模式亦允许）
    resp = ro_srv.handle_message(
        _rpc(
            "tools/call",
            {"name": "run_editorial_check", "arguments": {"path": "2026-12/demo.md"}},
            1,
        )
    )
    data = _parse_tool_json(resp)
    assert data["mode_executed"] == "deterministic"
    assert isinstance(data["checks"], list) and len(data["checks"]) > 0
    assert data["annotations"] == []
    assert board_calls == []

    # 2. mode="board" 默认 confirm=false → Dry-Run 预览，零 LLM 编审调用
    dry_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "run_editorial_check",
                "arguments": {"path": "2026-12/demo.md", "mode": "board"},
            },
            2,
        )
    )
    dry_data = _parse_tool_json(dry_resp)
    assert dry_data["dry_run"] is True
    assert dry_data["requires_confirm"] is True
    assert dry_data["mode"] == "board"
    assert dry_data["planned_llm_calls"] == 3
    assert set(dry_data["roles"]) == {"fact_checker", "devils_advocate", "style_editor"}
    assert len(dry_data["checks"]) > 0
    assert board_calls == []

    # 3. --read-only 下 mode="board", confirm=true 被拒绝，零 LLM 编审调用
    ro_board_resp = ro_srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "run_editorial_check",
                "arguments": {"path": "2026-12/demo.md", "mode": "board", "confirm": True},
            },
            3,
        )
    )
    assert ro_board_resp["result"]["isError"] is True
    assert "read-only" in ro_board_resp["result"]["content"][0]["text"]
    assert board_calls == []

    # 4. 正常模式 mode="board", confirm=true → 执行三角色编审委员会
    resp_board = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "run_editorial_check",
                "arguments": {"path": "2026-12/demo.md", "mode": "board", "confirm": True},
            },
            4,
        )
    )
    board_data = _parse_tool_json(resp_board)
    assert board_data["dry_run"] is False
    assert board_data["mode_executed"] == "board"
    assert isinstance(board_data["annotations"], list)
    assert "role_status" in board_data
    assert set(board_data["role_status"].keys()) == {"fact_checker", "devils_advocate", "style_editor"}
    assert len(board_data["checks"]) > 0
    assert len(board_calls) == 1

    # 永不覆写原文
    assert (root / "2026-12/demo.md").read_text(encoding="utf-8") == original


def test_generate_image_dry_run_readonly_and_confirm(
    mcp_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _ = mcp_env
    from musespiral.services import media_gen_service

    called: list[dict[str, Any]] = []

    def fake_preview(prompt: str, **kwargs: Any) -> dict[str, Any]:
        called.append({"prompt": prompt, **kwargs})
        return {
            "preview_id": "0123456789abcdef",
            "preview_url": "/api/media/preview?id=0123456789abcdef",
            "width": 1280,
            "height": 720,
        }

    def fake_adopt(preview_id: str, **kwargs: Any) -> dict[str, Any]:
        return {"material": {"id": "abcdef123456"}}

    monkeypatch.setattr(media_gen_service, "preview", fake_preview)
    monkeypatch.setattr(media_gen_service, "adopt", fake_adopt)

    # 1. 默认 confirm=false → Dry-Run，零外部调用
    srv = McpStdioServer(root=root, read_only=False)
    dry_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {"name": "generate_image", "arguments": {"prompt": "深蓝科技封面", "aspect_ratio": "16:9"}},
            1,
        )
    )
    dry_data = _parse_tool_json(dry_resp)
    assert dry_data["dry_run"] is True
    assert dry_data["requires_confirm"] is True
    assert dry_data["mode"] == "generate"
    assert dry_data["resolved_prompt"] == "深蓝科技封面"
    assert called == []

    # 2. --read-only 下 confirm=true 被拒绝，零外部调用
    ro_srv = McpStdioServer(root=root, read_only=True)
    ro_resp = ro_srv.handle_message(
        _rpc(
            "tools/call",
            {"name": "generate_image", "arguments": {"prompt": "深蓝科技封面", "confirm": True}},
            2,
        )
    )
    assert ro_resp["result"]["isError"] is True
    assert "read-only" in ro_resp["result"]["content"][0]["text"]
    assert called == []

    # 3. 正常模式 confirm=true → 委托 preview + adopt
    ok_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "generate_image",
                "arguments": {
                    "prompt": "深蓝科技封面",
                    "confirm": True,
                    "adopt_to_collection": "封面库",
                },
            },
            3,
        )
    )
    ok_data = _parse_tool_json(ok_resp)
    assert ok_data["dry_run"] is False
    assert ok_data["preview_id"] == "0123456789abcdef"
    assert ok_data["adopted_material_id"] == "abcdef123456"
    assert len(called) == 1


def test_export_pack_dry_run_readonly_and_confirm(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    srv = McpStdioServer(root=root, read_only=False)

    # Dry-run 不落盘
    dry_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "export_pack",
                "arguments": {"path": "2026-12/demo.md", "platforms": ["zhihu"]},
            },
            1,
        )
    )
    dry_data = _parse_tool_json(dry_resp)
    assert dry_data["dry_run"] is True
    assert not (root / "2026-12/demo.zhihu.pack").exists()

    # --read-only 下 confirm=true 拒绝
    ro_srv = McpStdioServer(root=root, read_only=True)
    ro_resp = ro_srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "export_pack",
                "arguments": {"path": "2026-12/demo.md", "platforms": ["zhihu"], "confirm": True},
            },
            2,
        )
    )
    assert ro_resp["result"]["isError"] is True

    # confirm=true 真实生成本地物料包
    real_resp = srv.handle_message(
        _rpc(
            "tools/call",
            {
                "name": "export_pack",
                "arguments": {"path": "2026-12/demo.md", "platforms": ["zhihu"], "confirm": True},
            },
            3,
        )
    )
    real_data = _parse_tool_json(real_resp)
    assert real_data["dry_run"] is False
    assert (root / "2026-12/demo.zhihu.pack/README.md").is_file()
    assert any(f.endswith("README.md") for f in real_data["files"])


# ── 3. Resources & Templates ─────────────────────────────────────────


def test_resources_list_templates_and_read(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    srv = McpStdioServer(root=root)

    res_list = srv.handle_message(_rpc("resources/list", {}, 1))
    uris = [r["uri"] for r in res_list["result"]["resources"]]
    assert uris == [
        "musespiral://voice/profile",
        "musespiral://articles",
        "musespiral://health",
    ]

    tpl_list = srv.handle_message(_rpc("resources/templates/list", {}, 2))
    tpls = [t["uriTemplate"] for t in tpl_list["result"]["resourceTemplates"]]
    assert tpls == [
        "musespiral://articles/{rel_path}",
        "musespiral://materials/{material_id}",
    ]

    # 读静态资源
    voice_r = srv.handle_message(_rpc("resources/read", {"uri": "musespiral://voice/profile"}, 3))
    assert "短句为主" in voice_r["result"]["contents"][0]["text"]

    articles_r = srv.handle_message(_rpc("resources/read", {"uri": "musespiral://articles"}, 4))
    assert json.loads(articles_r["result"]["contents"][0]["text"])["total"] == 2

    health_r = srv.handle_message(_rpc("resources/read", {"uri": "musespiral://health"}, 5))
    health_text = health_r["result"]["contents"][0]["text"]
    health_obj = json.loads(health_text)
    assert health_obj["ok"] is True
    assert health_obj["materials_total"] == 2
    assert "api_key" not in health_text and "sk-" not in health_text

    # 读文章模板资源 + 穿越拦截
    art_r = srv.handle_message(
        _rpc("resources/read", {"uri": "musespiral://articles/2026-12/demo.md"}, 6)
    )
    assert "MCP 架构实战" in art_r["result"]["contents"][0]["text"]

    bad_r = srv.handle_message(
        _rpc("resources/read", {"uri": "musespiral://articles/../../etc/passwd"}, 7)
    )
    assert bad_r["error"]["code"] == INVALID_PARAMS

    # 读素材模板资源
    mat_id = materials_service.list_materials()[0]["id"]
    mat_r = srv.handle_message(
        _rpc("resources/read", {"uri": f"musespiral://materials/{mat_id}"}, 8)
    )
    assert mat_id in mat_r["result"]["contents"][0]["text"]


# ── 4. stdout 零污染守卫 & 错误脱敏 ──────────────────────────────────


def test_stdout_pollution_guard_and_parse_error(
    mcp_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _ = mcp_env

    # 注入一个会向 sys.stdout 打印垃圾的 list_articles
    orig_list = articles_service.list_articles

    def noisy_list(*a: Any, **k: Any) -> dict[str, Any]:
        print("UNEXPECTED STDOUT NOISE FROM LIBRARY")
        return orig_list(*a, **k)

    monkeypatch.setattr(articles_service, "list_articles", noisy_list)

    in_buf = io.StringIO(
        "{bad json line\n"
        + json.dumps(_rpc("tools/call", {"name": "list_articles", "arguments": {}}, 1))
        + "\n"
    )
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", err_buf)

    srv = McpStdioServer(root=root, in_stream=in_buf, out_stream=out_buf)
    srv.run()

    lines = [ln for ln in out_buf.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 2
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["error"]["code"] == PARSE_ERROR
    assert second["id"] == 1
    assert second["result"]["isError"] is False
    # 垃圾输出被重定向到了 stderr，绝不进入协议 stdout
    assert "UNEXPECTED STDOUT NOISE" not in out_buf.getvalue()
    assert "UNEXPECTED STDOUT NOISE" in err_buf.getvalue()


def test_sanitize_error_redacts_secrets_and_outside_paths(mcp_env: tuple[Path, Path]) -> None:
    root, _ = mcp_env
    raw = (
        f"Failed with api_key=topsecret123 and sk-1234567890abcdef and "
        f"Bearer tok_abcdef123456 at /etc/shadow and {root}/2026-12/demo.md"
    )
    cleaned = sanitize_error(raw, root)
    assert "topsecret123" not in cleaned
    assert "sk-1234567890abcdef" not in cleaned
    assert "tok_abcdef123456" not in cleaned
    assert "/etc/shadow" not in cleaned
    assert "2026-12/demo.md" in cleaned


# ── 5. 真实子进程 stdio 管道 E2E ─────────────────────────────────────


def test_subprocess_stdio_e2e(mcp_env: tuple[Path, Path]) -> None:
    root, home = mcp_env
    env = dict(os.environ)
    env["MUSESPIRAL_HOME"] = str(home)
    env["MUSESPIRAL_INDEX_HOOK"] = "off"

    payload = "\n".join(
        [
            json.dumps(_rpc("initialize", {"protocolVersion": "2024-11-05"}, 1)),
            json.dumps(_rpc("notifications/initialized", {}, req_id=None)),
            json.dumps(_rpc("tools/list", {}, 2)),
            json.dumps(_rpc("resources/list", {}, 3)),
            json.dumps(
                _rpc(
                    "tools/call",
                    {"name": "generate_image", "arguments": {"prompt": "测试图", "confirm": True}},
                    4,
                )
            ),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "musespiral.cli", "mcp", "serve", "--root", str(root), "--read-only"],
        input=payload,
        text=True,
        capture_output=True,
        env=env,
        timeout=20,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"
    out_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    # 4 个请求对应 4 行响应（notifications/initialized 无响应）
    assert len(out_lines) == 4
    responses = [json.loads(ln) for ln in out_lines]
    assert responses[0]["id"] == 1 and responses[0]["result"]["protocolVersion"] == "2024-11-05"
    # Tier C C4（2026-12-04）+6 书稿域只读工具（正典=TierC-02 §六）；
    # D3（2026-12-06）+2 A/B 档候选工具 propose_state/stage_draft（正典=MCP 写入面裁决 §3.1）；
    # P1-3（2026-12-11）+2 拆书只读树工具；SB-M3（2026-12-12）+2 设定集只读工具；
    # Wave 1-1A（2026-12-17）+4 高阶媒体与研究工具（material_highlights/evidence_matrix_run/xhs_deck_build/video_status）
    # v1.2 轨道 D1+D2（2026-12-20）+7 工具（24→31）；v1.3 +2（33）；v1.4 +2（35）
    assert responses[1]["id"] == 2 and len(responses[1]["result"]["tools"]) == 37
    assert responses[2]["id"] == 3 and len(responses[2]["result"]["resources"]) == 3
    assert responses[3]["id"] == 4 and responses[3]["result"]["isError"] is True


def test_v14_mcp_list_radar_dates_and_sync_favvault_sparks(
    mcp_env: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _ = mcp_env
    radar_dir = tmp_path / "radar"
    radar_dir.mkdir()
    (radar_dir / "资讯雷达-2026-12-20.md").write_text("# 2026-12-20\n", encoding="utf-8")
    (radar_dir / "资讯雷达-2026-12-21.md").write_text("# 2026-12-21\n", encoding="utf-8")

    ro_srv = McpStdioServer(root=root, read_only=True)
    srv = McpStdioServer(root=root, read_only=False)

    # 1. list_radar_dates 只读模式下正常返回日期降序
    r_dates = ro_srv.handle_message(
        _rpc("tools/call", {"name": "list_radar_dates", "arguments": {"source": str(radar_dir), "limit": 5}}, 1)
    )
    dates_data = _parse_tool_json(r_dates)
    assert dates_data["ok"] is True
    assert [d["date"] for d in dates_data["dates"]] == ["2026-12-21", "2026-12-20"]

    # 2. sync_favvault_sparks --read-only 下 confirm=true 被拒绝
    r_ro = ro_srv.handle_message(
        _rpc("tools/call", {"name": "sync_favvault_sparks", "arguments": {"confirm": True}}, 2)
    )
    assert r_ro["result"]["isError"] is True
    assert "read-only" in r_ro["result"]["content"][0]["text"]

    # 3. sync_favvault_sparks 非 loopback base 被 SSRF 白名单拦截
    bad_base = "".join(["ht", "tp://", "8.8.8.8:47615"])
    r_ssrf = srv.handle_message(
        _rpc("tools/call", {"name": "sync_favvault_sparks", "arguments": {"base": bad_base}}, 3)
    )
    assert r_ssrf["result"]["isError"] is True

    # 4. 未注册 favvault_nexus 源时 dry-run 与 confirm=true 均灰灯降级，零异常零 token 泄漏
    from musespiral.infra.sources import favvault_nexus

    monkeypatch.setenv("FAVVAULT_NEXUS_TOKEN", "secret_tok_987654")
    monkeypatch.setattr(
        favvault_nexus.FavVaultNexusClient,
        "healthz",
        lambda self: {"status": "down", "error": "connection refused"},
    )
    r_dry = srv.handle_message(
        _rpc("tools/call", {"name": "sync_favvault_sparks", "arguments": {}}, 4)
    )
    dry_data = _parse_tool_json(r_dry)
    assert dry_data["dry_run"] is True
    assert dry_data["registered"] is False
    assert dry_data["status"] == "down"
    assert "secret_tok_987654" not in json.dumps(dry_data)

    r_unreg = srv.handle_message(
        _rpc("tools/call", {"name": "sync_favvault_sparks", "arguments": {"confirm": True}}, 5)
    )
    unreg_data = _parse_tool_json(r_unreg)
    assert unreg_data["registered"] is False
    assert unreg_data["status"] == "down"
    assert unreg_data["added"] == 0
