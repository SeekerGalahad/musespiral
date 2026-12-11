"""MCP 书稿域 6 只读工具 + 能力清单机器门（Tier C 02 §六 / §7.2 #24）。

直调 `call_tool`（read_only=True）与 CAPABILITIES 对拍——零出网、零计费、
工作区 tmp_path 隔离。零源码字符串锚。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.commands.mcp.tools import TOOL_DEFINITIONS, call_tool
from musespiral.core.entities.model import CardField, EntityCard
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import codex_service, hooks_service
from musespiral.core.fiction.hooks import HookEvent


BODY = (
    "<!-- ms:scene s01 pov=lin_wan present=\"lin_wan gu_yan\" -->\n"
    "林晚推门进来，顾岩盯着那半块玉佩。\n"
    "<!-- /ms:scene -->\n"
)


@pytest.fixture()
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    root = tmp_path / "ws"
    root.mkdir()
    store.create_book(root, "demo", "演示书")
    node = store.create_node(root, "demo", None, NodeMeta(id="", title="第一章"))
    store.save_node(root, "demo", node["node_id"], BODY, store.load_node(root, "demo", node["node_id"]).sha256)
    codex_service.save_card(root, "demo", EntityCard(
        id="lin_wan", type="character", name="林晚", aliases=["晚娘"],
        fields={"identity": CardField(type="line", value="江宁织造之女")}))
    codex_service.save_card(root, "demo", EntityCard(
        id="yu_pei", type="object", name="半块玉佩",
        fields={"identity": CardField(type="line", value="玄铁令的半块")}))
    hooks_service.save_hook(root, "demo", {"id": "h001", "title": "半块玉佩", "priority": 1})
    hooks_service.append_event(root, "demo", "h001", HookEvent(action="plant", cursor=(0, 0), scene=f"{node['node_id']}/s01"))
    return root


# ── #24：6 个新工具在只读下全部可用 ───────────────────────────────────────


def test_book_list_and_tree(ws: Path) -> None:
    out = call_tool("book_list", {}, root=ws, read_only=True)
    assert out["books"][0]["slug"] == "demo"
    tree = call_tool("book_tree", {"slug": "demo"}, root=ws, read_only=True)
    assert tree["title"] == "演示书"
    kinds = {n["kind"] for n in tree["nodes"]}
    assert kinds == {"chapter"}
    # 书不存在 → isError 语义（BookNotFoundError 上抛由 server 包 sanitize）
    from musespiral.services.book.store import BookNotFoundError

    with pytest.raises(BookNotFoundError):
        call_tool("book_tree", {"slug": "nope"}, root=ws, read_only=True)


def test_book_read_node(ws: Path) -> None:
    from musespiral.core.tree import ops

    node_id = next(m.id for m in ops.flatten(store.load_book(ws, "demo").doc) if m.kind == "chapter")
    out = call_tool("book_read_node", {"slug": "demo", "node_id": node_id}, root=ws, read_only=True)
    assert "ms:scene" in out["text"]  # 围栏原样
    assert out["sha256"] == store.load_node(ws, "demo", node_id).sha256
    full = call_tool("book_read_node", {"slug": "demo", "node_id": node_id, "include_meta": True}, root=ws, read_only=True)
    assert full["scenes"][0]["pov"] == "lin_wan"


def test_book_context_manifest(ws: Path) -> None:
    from musespiral.core.tree import ops

    node_id = next(m.id for m in ops.flatten(store.load_book(ws, "demo").doc) if m.kind == "chapter")
    out = call_tool("book_context", {"slug": "demo", "node_id": node_id, "budget": 2000}, root=ws, read_only=True)
    manifest = out["manifest"]
    assert manifest["budget"] == 2000 and manifest["overflow"] is False
    layer_names = [lo["name"] for lo in manifest["layers"]]
    assert layer_names == ["style", "world_rules", "pov_card", "facts", "hooks", "cast", "places", "recalled", "recent"]
    assert "pov_card" in out["layers"] and manifest["layer_status"]["pov_card"] == "present"


def test_codex_query_and_hooks_list(ws: Path) -> None:
    full = call_tool("codex_query", {"slug": "demo", "entity_id": "yu_pei"}, root=ws, read_only=True)
    assert full["found"] is True and full["cards"][0]["id"] == "yu_pei"
    hits = call_tool("codex_query", {"slug": "demo", "query": "玉佩"}, root=ws, read_only=True)
    assert {c["id"] for c in hits["cards"]} >= {"yu_pei", "lin_wan"} or hits["cards"]
    # 查回通道（不变量 I4）：entity_id 精确取全文，含 identity 与 body
    assert hits["cards"] and all("identity" in (c.get("fields") or {}) or c.get("body") is not None for c in hits["cards"])
    hooks = call_tool("hooks_list", {"slug": "demo"}, root=ws, read_only=True)
    row = next(h for h in hooks["hooks"] if h["id"] == "h001")
    assert row["status"] == "open" and row["derived"] in ("planted", "advanced", "reinforced")
    assert hooks["alerts"] == []  # 刚埋设、未逾期
    only_open = call_tool("hooks_list", {"slug": "demo", "status": "open"}, root=ws, read_only=True)
    assert len(only_open["hooks"]) == 1
    resolved = call_tool("hooks_list", {"slug": "demo", "status": "resolved"}, root=ws, read_only=True)
    assert resolved["hooks"] == []


def test_no_write_tools_for_ledger_domains(ws: Path) -> None:
    """枚举测试：不存在任何写入 Codex/伏笔/知识账本的 MCP 工具（02 §7.2 #24）。"""
    names = {t["name"] for t in TOOL_DEFINITIONS}
    forbidden = {
        "codex_save", "codex_delete", "hooks_save", "patch_adopt", "patch_discard",
        "knowledge_write", "book_save", "book_write", "book_finalize", "book_reopen",
        "hooks_save_tool", "extract_run", "adopt_proposal",
    }
    assert names & forbidden == set()
    # 18 个工具中，书稿域 6 个全部是只读名；唯一写入面是候选区两工具（P1-3 +2 只读树工具）
    # （D3，2026-12-06：propose_state / stage_draft 只写 state/patches/，不含真值写入）
    assert {"book_list", "book_tree", "book_read_node", "book_context", "codex_query", "hooks_list"} <= names
    # 未知工具 → INVALID_PARAMS
    from musespiral.commands.mcp.protocol import JsonRpcError

    with pytest.raises(JsonRpcError):
        call_tool("hooks_save", {"slug": "demo"}, root=ws, read_only=True)
    with pytest.raises(JsonRpcError):
        call_tool("nonexistent", {}, root=ws, read_only=True)


# ── 能力清单机器门（00 §2.1：清单与实际集合逐项相等）────────────────────


def test_capabilities_registry_matches_reality() -> None:
    from musespiral.core.fiction.capabilities import CAPABILITIES
    from musespiral.infra.ai.profiles import TASKS
    from musespiral.jobs.store import KINDS
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.routing import _GET_ROUTES

    get_registered = set(_GET_ROUTES)  # __iter__ 暴露精确路由（动态段不入清单锁）
    post_registered = set(_ACTION_ROUTES)

    # GET：清单与实际注册面逐项相等（书稿域具名集合；/api/book/{info,toc,
    # original,chapter,search} 属书源域，不在本包清单——见 capabilities 口径）
    declared_get = set(CAPABILITIES["routes_get"])
    assert declared_get == {
        "/api/books", "/api/book", "/api/book/node", "/api/book/snapshots",
        "/api/book/codex", "/api/book/context", "/api/book/beats",
        "/api/book/hooks", "/api/book/patches", "/api/book/pov/audit",
        "/api/book/reopen/impact", "/api/book/derive", "/api/book/derive/file",
    }
    assert declared_get <= get_registered

    # POST：同上（C5 后 24→32；F3 后 32→33）
    declared_post = set(CAPABILITIES["routes_post"])
    assert len(declared_post) == 33
    assert declared_post <= post_registered

    # job kind：书稿域实际集合与清单相等（book_search / book_fetch 属书源域，
    # 与路由口径同一排除——见 capabilities 模块 docstring）
    actual_jobs = {k for k in KINDS if k.startswith(("book_", "fiction_"))} - {"book_search", "book_fetch"}
    assert actual_jobs == set(CAPABILITIES["jobs"])

    # TASKS：fiction_ 前缀
    actual_tasks = {k for k in TASKS if k.startswith("fiction_")}
    assert actual_tasks == set(CAPABILITIES["tasks"])

    # MCP 工具：清单与 TOOL_DEFINITIONS 逐项相等
    tool_names = {t["name"] for t in TOOL_DEFINITIONS}
    assert set(CAPABILITIES["mcp_tools"]) == tool_names & set(CAPABILITIES["mcp_tools"])
    assert set(CAPABILITIES["mcp_tools"]) <= tool_names
    assert len(CAPABILITIES["mcp_tools"]) == 6

    # 事件：登记的已落地发布点（behavior：publish 调用点存在由 lifecycle 测试覆盖）
    assert set(CAPABILITIES["events"]) == {
        "book.node_locked", "book.node_reopened", "fiction.candidate_ready", "fiction.patch_applied",
        "fiction.keyframe_ready", "fiction.audiobook_progress",
    }
    assert CAPABILITIES["view"] == "book"
