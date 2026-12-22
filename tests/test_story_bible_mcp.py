"""SB-M3 逆向设定集表现面专项测试（HTTP 真服务 + MCP ``--read-only``；设计 §4.2 出口 C / §6 SB-M3）。

两段：
  * HTTP：`GET /api/deconstruct/bible` 与两条 POST（confirm 闸 / 形状门）真起 Studio 服务（只绑回环）；
  * MCP：`bible_overview` / `bible_query` 两 L0 只读工具——tools/list 恰 20 项且含两新工具、按域/ID/
    关键词读卡、形状门双层（JSON Schema 必填 + book_hash/section 白名单）、调用零写入（不建素材行、
    不改设定集目录）。

夹具（`bible`）与桩共享 `tests/test_story_bible_api.py`（含 MUSESPIRAL_HOME 隔离 autouse）。
运行：``export no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost`` 后
``.venv/bin/python -m pytest tests/test_story_bible_mcp.py``。
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from musespiral import studio
from musespiral.commands.mcp import tools as mcp_tools
from musespiral.commands.mcp.protocol import INVALID_PARAMS, JsonRpcError
from musespiral.commands.mcp.server import McpStdioServer
from musespiral.services import search_service
from tests.test_story_bible_api import BOOK_HASH, _bible_path, bible  # noqa: F401 - bible 为共享夹具


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """与 test_story_bible_api 同隔离（fixture 跨模块导入时 autouse 不继承，须各自声明）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(search_service, "on_material_added", lambda _mid: None)
    return tmp_path


# ── ① HTTP 面（真起服务，仅绑回环）───────────────────────────────────────


def test_http_get_serves_bible_and_post_enforces_confirm(bible: dict[str, Any]) -> None:  # noqa: F811
    httpd = studio.make_server(bible["root"], port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _host, port = httpd.server_address[:2]

        def call(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            conn.request(method, path, body=payload, headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read()
            conn.close()
            return resp.status, json.loads(raw.decode("utf-8"))

        status, data = call("GET", f"/api/deconstruct/bible?book_hash={BOOK_HASH}")
        assert status == 200 and data["ok"] and len(data["columns"]) == 6
        status, data = call("POST", "/api/deconstruct/bible/adopt", {"book_hash": BOOK_HASH})
        assert status == 400 and "confirm" in data["error"]
        assert not (bible["root"] / "home" / "materials" / "materials.jsonl").exists()
        status, data = call("POST", "/api/deconstruct/bible/resolve", {"confirm": True, "book_hash": BOOK_HASH})
        assert status == 400  # yaml / resume 二选一缺失
        status, data = call("POST", "/api/deconstruct/bible/adopt",
                            {"confirm": True, "book_hash": BOOK_HASH, "items": "x"})
        assert status == 400  # items 形状非法 → 拒（不静默降级成全采）
        status, data = call("POST", "/api/deconstruct/bible/resolve",
                            {"confirm": True, "book_hash": BOOK_HASH, "yaml": 5})
        assert status == 400  # yaml 非字符串 → 拒
        status, data = call("GET", "/api/deconstruct/bible?book_hash=%2E%2E%2Fetc")
        assert status == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


# ── ② MCP --read-only：两 L0 只读工具 ────────────────────────────────────


def _rpc(method: str, params: dict[str, Any] | None = None, req_id: Any = 1) -> dict[str, Any]:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        msg["id"] = req_id
    if params is not None:
        msg["params"] = params
    return msg


def _call(srv: McpStdioServer, name: str, arguments: dict[str, Any], req_id: int = 9) -> dict[str, Any]:
    resp = srv.handle_message(_rpc("tools/call", {"name": name, "arguments": arguments}, req_id))
    assert "result" in resp, resp  # 形状门失败会走 JSON-RPC error（见 reject 用例）
    return resp["result"]


def test_mcp_tools_registered_and_read_only_overview(bible: dict[str, Any]) -> None:  # noqa: F811
    srv = McpStdioServer(root=bible["root"], read_only=True)
    srv.handle_message(_rpc("initialize", {"protocolVersion": "2024-11-05"}, 1))
    listing = srv.handle_message(_rpc("tools/list", {}, 2))["result"]["tools"]
    names = {t["name"] for t in listing}
    assert {"bible_overview", "bible_query"} <= names and len(names) == 35

    result = _call(srv, "bible_overview", {"book_hash": BOOK_HASH})
    data = json.loads(result["content"][0]["text"])
    assert result["isError"] is False and data["ok"] is True
    assert data["book_title"] == "测试长篇" and len(data["columns"]) == 6
    assert data["quality"]["pass_coverage"] is True and data["quality"]["quote_grounding_ratio"] == 1.0
    assert data["totals"]["cards"] == 10
    # 只读面零写入：素材库未被创建（设定集目录也不动）
    assert not (bible["root"] / "home" / "materials" / "materials.jsonl").exists()
    assert _bible_path(bible["root"]).is_dir()


def test_mcp_query_by_section_id_and_keyword(bible: dict[str, Any]) -> None:  # noqa: F811
    srv = McpStdioServer(root=bible["root"], read_only=True)
    by_section = json.loads(_call(srv, "bible_query", {"book_hash": BOOK_HASH, "section": "characters"},
                                 1)["content"][0]["text"])
    assert by_section["returned"] == 1 and by_section["items"][0]["id"] == "c_main"
    assert by_section["items"][0]["yaml"] == ""  # 无关键词的索引面不带正文
    single = json.loads(_call(srv, "bible_query", {"book_hash": BOOK_HASH, "section": "characters",
                                                   "item_id": "c_main"}, 2)["content"][0]["text"])
    assert "canonical: 主角" in single["items"][0]["yaml"] and single["scanned"] == 1 and single["truncated"] is False
    hits = json.loads(_call(srv, "bible_query", {"book_hash": BOOK_HASH, "keyword": "玉玺"}, 3)["content"][0]["text"])
    assert hits["returned"] == 1 and hits["items"][0]["sub_type"] == "hook_ledger"
    assert hits["items"][0]["yaml"] and hits["scanned"] >= 1
    miss = json.loads(_call(srv, "bible_query", {"book_hash": BOOK_HASH, "keyword": "不存在的词"}, 4)["content"][0]["text"])
    assert miss["returned"] == 0 and miss["candidates"] == 10


def test_mcp_query_rejects_bad_args_and_unknown_card(bible: dict[str, Any]) -> None:  # noqa: F811
    """双层防线：形状门（book_hash/section/未知卡）抛 INVALID_PARAMS，未知工具/缺必填同拒。"""
    srv = McpStdioServer(root=bible["root"], read_only=True)
    for arguments in ({"book_hash": "nope"}, {"book_hash": BOOK_HASH, "section": "nope"},
                      {"book_hash": BOOK_HASH, "item_id": "nobody"}):
        resp = srv.handle_message(_rpc("tools/call", {"name": "bible_query", "arguments": arguments}))
        assert "error" in resp and resp["error"]["code"] == INVALID_PARAMS
    with pytest.raises(JsonRpcError) as exc:
        mcp_tools.validate_tool_args("bible_overview", {})  # book_hash 必填
    assert exc.value.code == INVALID_PARAMS
    with pytest.raises(JsonRpcError):
        mcp_tools.validate_tool_args("bible_overview", {"book_hash": BOOK_HASH, "extra": "x"})
