"""MCP 写入面 A/B 档候选工具（D3，正典=`musespiral-MCP写入面裁决-2026-12-06.md` §3.1/§五）。

断言四件事（本波验收）：
  1. A 档合规证据：propose_state / stage_draft **真值目录零变化**——只落
     `state/patches/` 候选区（`_truth_snapshot` 对拍 codex/nodes/tree.yaml/
     book.yaml/knowledge/hooks/timeline）；
  2. 候选能被 Studio 的 GET /api/book/patches 读到（同一 StateProposal 状态机）；
  3. 未采纳候选不进装配上下文（assemble_context 只读真值）；
  4. `--read-only` 拒绝这两个工具，且 `confirm=true` 需 `--allow-candidates`。
另断言 C 档（真值写入）工具**不存在于清单**。

零出网、零计费（本地纯文件 + 确定性校验，无 LLM）；工作区 tmp_path 隔离。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from musespiral.commands.mcp.protocol import JsonRpcError
from musespiral.commands.mcp.server import McpStdioServer
from musespiral.commands.mcp.tools import TOOL_DEFINITIONS, call_tool
from musespiral.core.entities import CardField, EntityCard
from musespiral.core.fiction.hooks import HookEvent
from musespiral.core.tree import NodeMeta
from musespiral.services.book import store
from musespiral.services.fiction import codex_service, extract_service, hooks_service

CHAPTER_TEXT = (
    '<!-- ms:scene s01 pov=lin_wan present="lin_wan gu_yan" -->\n'
    "林晚推门进来，顾岩盯着那半块玉佩，手一抖。\n"
    "<!-- /ms:scene -->\n"
)

# 真值面（候选写入不得触碰的文件）：相对 `<slug>.book` 的前缀与具名文件
_TRUTH_PREFIXES = ("codex/", "nodes/")
_TRUTH_FILES = (
    "tree.yaml",
    "book.yaml",
    "state/knowledge.jsonl",
    "state/hooks.json",
    "state/timeline.jsonl",
)


def _truth_snapshot(root: Path, slug: str = "demo") -> dict[str, str]:
    base = root / f"{slug}.book"
    out: dict[str, str] = {}
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(base).as_posix()
        if rel.startswith(_TRUTH_PREFIXES) or rel in _TRUTH_FILES:
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _patch_files(root: Path, slug: str = "demo") -> list[Path]:
    d = root / f"{slug}.book" / "state" / "patches"
    return sorted(p for p in d.iterdir() if p.is_file()) if d.is_dir() else []


@pytest.fixture()
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    import urllib.request

    def _no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("测试不得出网")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    root = tmp_path / "ws"
    root.mkdir()
    store.create_book(root, "demo", "演示书")
    node = store.create_node(root, "demo", None, NodeMeta(id="", title="第一章"))
    store.save_node(
        root, "demo", node["node_id"], CHAPTER_TEXT,
        store.load_node(root, "demo", node["node_id"]).sha256,
    )
    for eid, ctype, name in (
        ("lin_wan", "character", "林晚"),
        ("gu_yan", "character", "顾岩"),
        ("yu_pei", "object", "半块玉佩"),
    ):
        codex_service.save_card(
            root, "demo",
            EntityCard(id=eid, type=ctype, name=name,
                       fields={"state": CardField(type="text", ai="always", value="初值")}),
        )
    hooks_service.save_hook(root, "demo", {"id": "h001", "title": "半块玉佩", "priority": 1})
    hooks_service.append_event(
        root, "demo", "h001",
        HookEvent(action="plant", cursor=(0, 0), scene=f"{node['node_id']}/s01"),
    )
    return root, node["node_id"]


def _rpc(method: str, params: dict[str, Any] | None = None, req_id: Any = 1) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        msg["id"] = req_id
    if params is not None:
        msg["params"] = params
    return msg


def _entity_change(nid: str, value: str = "警觉", quote: str = "林晚推门进来") -> dict[str, Any]:
    return {
        "entity": "lin_wan", "field": "mood", "mode": "addition",
        "value": value, "at": f"{nid}/s01", "quote": quote,
    }


# ── 1. A 档合规：真值目录零变化，只落候选区 ─────────────────────────────


def test_propose_state_writes_candidate_and_zero_truth_change(ws: tuple[Path, str]) -> None:
    root, nid = ws
    before = _truth_snapshot(root)
    out = call_tool(
        "propose_state",
        {"slug": "demo", "node_id": nid, "kind": "entity_change",
         "entry": _entity_change(nid), "confirm": True},
        root=root, allow_candidates=True, client="cursor",
    )
    # 真值目录零变化（A 档合规证据）
    assert _truth_snapshot(root) == before
    # 候选落 state/patches/，一条文件一条提案
    assert out["ok"] is True and out["written"] is True
    assert out["origin"] == "mcp:cursor" and out["channel"] == "propose_state"
    files = _patch_files(root)
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["origin"] == "mcp:cursor" and data["channel"] == "mcp"
    row = data["proposals"][0]
    assert row["origin"] == "mcp:cursor"
    assert row["created_by"] == "mcp:cursor"  # 审计标记进提案记录
    assert row["status"] == "pending" and row["kind"] == "entity_change"
    # 读回仍带审计标记（StateProposal.from_dict 保留 created_by）
    read = extract_service.list_patches(root, "demo")
    assert [(p.kind, p.created_by, p.status) for p in read] == [
        ("entity_change", "mcp:cursor", "pending")
    ]


def test_propose_state_dry_run_writes_nothing(ws: tuple[Path, str]) -> None:
    root, nid = ws
    out = call_tool(
        "propose_state",
        {"slug": "demo", "node_id": nid, "kind": "entity_change", "entry": _entity_change(nid)},
        root=root, allow_candidates=False, client="cursor",
    )
    assert out["ok"] is True and out["dry_run"] is True and out["written"] is False
    assert out["requires_confirm"] is True
    assert _patch_files(root) == []  # 零落盘（无需 --allow-candidates 也能预览）
    assert extract_service.list_patches(root, "demo") == []


def test_confirm_requires_allow_candidates(ws: tuple[Path, str]) -> None:
    root, nid = ws
    args = {"slug": "demo", "node_id": nid, "kind": "entity_change",
            "entry": _entity_change(nid), "confirm": True}
    with pytest.raises(PermissionError, match="allow-candidates"):
        call_tool("propose_state", args, root=root, allow_candidates=False, client="cursor")
    with pytest.raises(PermissionError, match="allow-candidates"):
        call_tool("stage_draft", {"slug": "demo", "node_id": nid, "entries": [
            {"kind": "entity_change", "entry": _entity_change(nid)}], "confirm": True},
            root=root, allow_candidates=False, client="cursor")
    assert _patch_files(root) == []


# ── 2. --read-only 拒绝（只读就是只读）──────────────────────────────────


def test_read_only_rejects_candidate_tools(ws: tuple[Path, str]) -> None:
    root, nid = ws
    for confirm in (False, True):  # 预览与写入在只读实例下都拒绝
        with pytest.raises(PermissionError, match="read-only"):
            call_tool("propose_state", {"slug": "demo", "node_id": nid, "kind": "entity_change",
                                        "entry": _entity_change(nid), "confirm": confirm},
                      root=root, read_only=True, allow_candidates=True, client="cursor")
        with pytest.raises(PermissionError, match="read-only"):
            call_tool(
                "stage_draft",
                {"slug": "demo", "node_id": nid, "confirm": confirm,
                 "entries": [{"kind": "entity_change", "entry": _entity_change(nid)}]},
                root=root, read_only=True, allow_candidates=True, client="cursor",
            )
    assert _patch_files(root) == []

    # 经 server 路径：isError，文案含 read-only
    srv = McpStdioServer(root=root, read_only=True, allow_candidates=True)
    resp = srv.handle_message(_rpc("tools/call", {"name": "propose_state", "arguments": {
        "slug": "demo", "node_id": nid, "kind": "entity_change",
        "entry": _entity_change(nid), "confirm": True}}, 1))
    assert resp["result"]["isError"] is True
    assert "read-only" in resp["result"]["content"][0]["text"]
    assert _patch_files(root) == []


# ── 3. 确定性校验与批量（与章后抽取同一 validate_extraction）────────────


def test_validation_rejects_unanchored_quote(ws: tuple[Path, str]) -> None:
    root, nid = ws
    out = call_tool(
        "propose_state",
        {"slug": "demo", "node_id": nid, "kind": "entity_change", "confirm": True,
         "entry": _entity_change(nid, quote="这句根本不在正文里")},
        root=root, allow_candidates=True, client="cursor",
    )
    assert out["ok"] is False and out["written"] is False
    assert any(i["code"] == "UNANCHORED_QUOTE" for i in out["issues"])
    assert _patch_files(root) == []  # 校验不过 → 零落盘


def test_stage_draft_batch_and_cap(ws: tuple[Path, str]) -> None:
    root, nid = ws
    before = _truth_snapshot(root)
    entries = [
        {"kind": "new_entity",
         "entry": {"type": "character", "name": "阿箬", "aliases": [], "identity": "新角色"}},
        {"kind": "knowledge_event",
         "entry": {"kind": "learn", "fact": "阿箬知晓玉佩来历", "subject": "阿箬",
                   "holders": ["gu_yan"], "at": f"{nid}/s01", "quote": "顾岩盯着那半块玉佩"}},
    ]
    out = call_tool(
        "stage_draft",
        {"slug": "demo", "node_id": nid, "entries": entries, "confirm": True},
        root=root, allow_candidates=True, client="claude-code",
    )
    assert out["ok"] is True and out["written"] is True
    assert out["counts"] == {"entity_change": 0, "new_entity": 1, "knowledge_event": 1,
                             "hook_event": 0, "timeline": 0}
    assert _truth_snapshot(root) == before  # 批量同样只写候选区
    assert {p.created_by for p in extract_service.list_patches(root, "demo")} == {"mcp:claude-code"}

    # 写入量上限：schema maxItems=20
    over = [
        {"kind": "new_entity", "entry": {"type": "character", "name": f"甲{i}"}}
        for i in range(21)
    ]
    with pytest.raises(JsonRpcError):
        call_tool("stage_draft", {"slug": "demo", "node_id": nid, "entries": over, "confirm": True},
                  root=root, allow_candidates=True, client="cursor")
    # 条目形状非法同样拒绝
    with pytest.raises(JsonRpcError):
        call_tool("stage_draft", {"slug": "demo", "node_id": nid, "confirm": True,
                                  "entries": [{"kind": "no_such_kind", "entry": {"x": "y"}}]},
                  root=root, allow_candidates=True, client="cursor")


# ── 4. 候选被 Studio 读到；未采纳不进装配上下文 ─────────────────────────


def test_candidate_readable_by_studio_get_patches(ws: tuple[Path, str]) -> None:
    root, nid = ws
    out = call_tool("propose_state", {"slug": "demo", "node_id": nid, "kind": "entity_change",
                                      "entry": _entity_change(nid), "confirm": True},
                    root=root, allow_candidates=True, client="cursor")
    pid = out["proposals"][0]["id"]

    from musespiral.studio import fiction_actions
    from musespiral.studio.security import _StudioContext

    payload = fiction_actions.patches_payload(
        _StudioContext(root=root), {"slug": ["demo"], "node": [nid], "status": ["pending"]}
    )
    assert payload["ok"] is True
    row = next(p for p in payload["proposals"] if p["id"] == pid)
    assert row["kind"] == "entity_change" and row["status"] == "pending"
    assert row["created_by"] == "mcp:cursor"  # origin 审计标记随 Studio 读面回显


def test_unadopted_candidate_not_in_assembly_context(ws: tuple[Path, str]) -> None:
    root, nid = ws
    before = call_tool("book_context", {"slug": "demo", "node_id": nid, "budget": 3000},
                       root=root, read_only=True)
    call_tool(
        "propose_state",
        {"slug": "demo", "node_id": nid, "kind": "knowledge_event", "confirm": True,
         "entry": {"kind": "reveal", "fact": "秘密FACTXYZ", "subject": "yu_pei",
                   "holders": ["gu_yan"], "at": f"{nid}/s01",
                   "quote": "顾岩盯着那半块玉佩"}},
        root=root, allow_candidates=True, client="cursor",
    )
    after = call_tool("book_context", {"slug": "demo", "node_id": nid, "budget": 3000},
                      root=root, read_only=True)
    assert "FACTXYZ" not in json.dumps(after, ensure_ascii=False)  # 未采纳 → 不进装配上下文
    assert after == before  # 装配输入（真值）逐字段未变
    ledger = root / "demo.book" / "state" / "knowledge.jsonl"
    assert not ledger.is_file() or "FACTXYZ" not in ledger.read_text(encoding="utf-8")


def test_adopt_promotes_candidate_to_truth(ws: tuple[Path, str]) -> None:
    """同一状态机：候选仍须作者 adopt 才成为真值（Studio 的 adopt_patch 路径）。"""
    root, nid = ws
    out = call_tool("propose_state", {"slug": "demo", "node_id": nid, "kind": "entity_change",
                                      "entry": _entity_change(nid), "confirm": True},
                    root=root, allow_candidates=True, client="cursor")
    pid = out["proposals"][0]["id"]
    res = extract_service.adopt_patch(root, "demo", [pid])
    assert res["adopted"] == [pid]
    card = next(c for c in codex_service.load_cards(root, "demo") if c.id == "lin_wan")
    assert any(pr.value == "警觉" for pr in card.progressions)
    applied = [p for p in extract_service.list_patches(root, "demo") if p.id == pid]
    assert {p.status for p in applied} == {"applied"}


# ── 5. origin 来自 initialize.clientInfo；C 档工具不存在 ────────────────


def test_origin_from_client_info_and_c_tier_absent(ws: tuple[Path, str]) -> None:
    root, nid = ws
    srv = McpStdioServer(root=root, allow_candidates=True)
    srv.handle_message(_rpc("initialize", {"protocolVersion": "2024-11-05",
                                           "clientInfo": {"name": "Cursor (dev)"}}, 1))
    resp = srv.handle_message(_rpc("tools/call", {"name": "propose_state", "arguments": {
        "slug": "demo", "node_id": nid, "kind": "entity_change",
        "entry": _entity_change(nid), "confirm": True}}, 2))
    data = json.loads(resp["result"]["content"][0]["text"])
    assert resp["result"]["isError"] is False
    assert data["origin"] == "mcp:Cursor-dev"  # clientInfo.name 净化后的审计标记
    on_disk = json.loads(_patch_files(root)[0].read_text(encoding="utf-8"))
    assert on_disk["origin"] == "mcp:Cursor-dev"

    # C 档（真值写入）工具不存在于清单：唯一写入面是候选区的两个工具
    names = {t["name"] for t in TOOL_DEFINITIONS}
    assert len(names) == 37  # 16；P1-3 +2；SB-M3 +2；Wave 1-1A +4；v1.2 D1+D2 +7；v1.3 E1+E2 +2；v1.4 +2；v1.5 +2
    assert {"propose_state", "stage_draft"} <= names
    forbidden = {
        "save_node", "write_node", "save_book_node", "adopt_patch", "patch_adopt",
        "discard_patch", "save_codex", "codex_save", "hooks_save", "knowledge_write",
        "book_save", "book_write", "save_proposal", "write_truth",
    }
    assert names & forbidden == set()
    assert not [n for n in names if n.startswith(("save_", "write_", "adopt_", "delete_"))]
    with pytest.raises(JsonRpcError):
        call_tool("adopt_patch", {"slug": "demo", "ids": ["p_x"]}, root=root, allow_candidates=True)
