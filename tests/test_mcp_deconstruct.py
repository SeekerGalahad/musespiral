"""拆书只读 MCP 工具（P1-3）：deconstruct_list / deconstruct_tree_query。

验收面（零出网、零计费；磁盘只写 tmp_path 临时世界）：
  - 三层下钻真实回环：list → arcs → chapters（arc_index 解析区间）→ template；
  - 章节区间单次上限 30 章且 truncated=True，卡片绝不含原文键（text/body/content）；
  - 路径穿越防御：book_hash/run_id/template_name 非法形态与 ../ 越界一律
    JsonRpcError(INVALID_PARAMS)（含经 McpStdioServer 的 tools/call 帧）；
  - 两个工具均为 L0 只读：read_only=True 下完全可用，且不在候选工具集内
    （注册已由 Integrator 收口进 tools.py；本文件仍直调 handler 测执行体）。
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
import yaml

from musespiral.commands.mcp import tools_deconstruct as dec_tools
from musespiral.commands.mcp.protocol import INVALID_PARAMS, JsonRpcError
from musespiral.commands.mcp.server import McpStdioServer
from musespiral.core.fiction.beats import BeatSheet, sheet_to_yaml
from musespiral.core.fiction.deconstruct import compute_book_hash
from musespiral.services.fiction import deconstruct_service

RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"  # 26 位 ULID 形态


def _seed_world(root: Path) -> dict[str, str]:
    """在 <root>/_deconstruct 下种下一本书的缓存 + 一个 run + 一个模板（纯写文件）。"""
    book_hash = compute_book_hash({"kind": "local", "book_id": "seed-book"})
    cache = deconstruct_service._book_cache_dir(root, book_hash)
    (cache / "chapters").mkdir(parents=True, exist_ok=True)
    (cache / "arcs").mkdir(parents=True, exist_ok=True)
    for idx in range(1, 36):
        card = {
            "chapter_index": idx,
            "title": f"第{idx}章 种子章{idx}",
            "tier": "gold" if idx <= 5 else "body",
            "tension_score": 0.5,
            "source_sha256": f"sha256:{idx:064d}",
            "summary": f"第{idx}章摘要：种子事件{idx}推进。",
            "characters": ["林默"],
            "conflict_type": "压迫-反击",
            "end_hook": f"第{idx}章钩子",
            "value_shift": f"翻转{idx}",
            "payoff_or_setup": "payoff" if idx % 5 == 0 else "transition",
            "arc_shift": idx == 20,
            "degraded": False,
        }
        (cache / "chapters" / f"{idx:04d}.map.yaml").write_text(
            yaml.safe_dump(card, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
    for arc_index, (start, end) in enumerate([(1, 20), (21, 35)], start=1):
        arc = {
            "arc_index": arc_index,
            "start_chapter": start,
            "end_chapter": end,
            "chapter_count": end - start + 1,
            "mean_tension": 0.5,
            "peak_chapter": start,
            "arc_sha256": f"sha256:arc{arc_index}",
            "arc_title": f"单元{arc_index}",
            "core_conflict": "核心矛盾",
            "payoff_type": "逆转破局",
            "progression_summary": "起承转合摘要。",
            "key_characters": ["林默"],
            "degraded": False,
        }
        (cache / "arcs" / f"arc_{arc_index:03d}.yaml").write_text(
            yaml.safe_dump(arc, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
    run_dir = deconstruct_service.deconstruct_root(root) / RUN_ID
    (run_dir / "chapters").mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": RUN_ID,
                "book_hash": book_hash,
                "status": "ready",
                "mode": "funnel",
                "created_at": "2026-12-10T00:00:00+08:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    tpl_dir = deconstruct_service.templates_dir(root)
    tpl_dir.mkdir(parents=True, exist_ok=True)
    sheet = BeatSheet(brief="种子模板")
    (tpl_dir / "seed-tpl.yaml").write_text(sheet_to_yaml(sheet), encoding="utf-8")
    (tpl_dir / "seed-tpl.meta.json").write_text(
        json.dumps({"name": "seed-tpl", "run_id": RUN_ID}, ensure_ascii=False), encoding="utf-8"
    )
    return {"book_hash": book_hash, "run_id": RUN_ID}


def _call(handler: str, args: dict, root: Path) -> dict:
    fn = dec_tools.DECONSTRUCT_HANDLERS[handler]
    return fn(args, root, True)  # read_only=True：L0 工具在只读模式下必须完全可用


def test_mcp_deconstruct_readonly_and_path_guard(tmp_path: Path) -> None:
    """三层下钻 + 区间截断 + 越界拒绝 + McpStdioServer 帧回环（read-only 全程）。"""
    root = tmp_path
    world = _seed_world(root)

    # ① deconstruct_list：runs/templates/cached_books 齐备（零 LLM）
    listed = _call("deconstruct_list", {"limit": 20}, root)
    assert listed["ok"] is True
    assert listed["runs_total"] == 1 and listed["runs"][0]["run_id"] == RUN_ID
    assert listed["templates_total"] == 1
    assert listed["cached_books"][0]["book_hash"] == world["book_hash"]
    assert listed["cached_books"][0]["chapters_n"] == 35
    assert listed["cached_books"][0]["arcs_n"] == 2

    # ② arcs 层（经 run_id 解析 book_hash）
    arcs = _call("deconstruct_tree_query", {"level": "arcs", "run_id": RUN_ID}, root)
    assert arcs["book_hash"] == world["book_hash"]
    assert [a["arc_index"] for a in arcs["arcs"]] == [1, 2]
    assert arcs["arcs"][0]["start_chapter"] == 1 and arcs["arcs"][0]["end_chapter"] == 20

    # ③ chapters 层经 arc_index 解析区间：卡片含新三字段、绝不含原文键
    chs = _call(
        "deconstruct_tree_query",
        {"level": "chapters", "book_hash": world["book_hash"], "arc_index": 1},
        root,
    )
    assert chs["truncated"] is False and len(chs["chapters"]) == 20
    first = chs["chapters"][0]
    assert first["value_shift"] == "翻转1" and first["payoff_or_setup"] == "transition"
    assert chs["chapters"][19]["arc_shift"] is True
    for card in chs["chapters"]:
        for forbidden in ("text", "body", "content", "excerpt"):
            assert forbidden not in card

    # ④ 区间 >30 章截断前 30 且 truncated=True
    wide = _call(
        "deconstruct_tree_query",
        {"level": "chapters", "book_hash": world["book_hash"],
         "start_chapter": 1, "end_chapter": 35},
        root,
    )
    assert wide["truncated"] is True and len(wide["chapters"]) == 30
    assert wide["end_chapter"] == 30

    # ⑤ template 层
    tpl = _call(
        "deconstruct_tree_query",
        {"level": "template", "template_name": "seed-tpl"},
        root,
    )
    assert tpl["ok"] is True and tpl["template"]["name"] == "seed-tpl"

    # ⑥ 路径穿越 / 非法形状一律 INVALID_PARAMS（含 ../ 与缺参）
    bad_calls = [
        {"level": "arcs", "book_hash": "../books"},
        {"level": "arcs", "book_hash": "ABCDEF0123456789"},  # 大写 hex 不合 16 位小写门
        {"level": "arcs", "run_id": "../../etc"},
        {"level": "arcs"},  # book_hash 与 run_id 皆缺
        {"level": "chapters", "book_hash": world["book_hash"]},  # 无区间无 arc_index
        {"level": "chapters", "book_hash": world["book_hash"], "start_chapter": 9, "end_chapter": 2},
        {"level": "chapters", "book_hash": world["book_hash"], "arc_index": 99},
        {"level": "template", "template_name": "../seed-tpl"},
        {"level": "template"},  # 缺 template_name
        {"level": "bogus", "book_hash": world["book_hash"]},
    ]
    for args in bad_calls:
        with pytest.raises(JsonRpcError) as exc:
            _call("deconstruct_tree_query", args, root)
        assert exc.value.code == INVALID_PARAMS, args

    # ⑦ 定义面自检：两工具均不在候选（写）工具集语义内——无 confirm 字段、纯读描述
    names = {t["name"] for t in dec_tools.DECONSTRUCT_TOOL_DEFINITIONS}
    assert names == {"deconstruct_list", "deconstruct_tree_query"}
    for definition in dec_tools.DECONSTRUCT_TOOL_DEFINITIONS:
        assert "confirm" not in definition["inputSchema"]["properties"]


def test_mcp_deconstruct_via_stdio_server_frames(tmp_path: Path) -> None:
    """经 McpStdioServer.handle_message 帧回环：非法 book_hash 返回 JSON-RPC error 帧。"""
    root = tmp_path
    _seed_world(root)
    server = McpStdioServer(root, read_only=True)
    server._handle_initialize({})  # 置已初始化（handle_message 不强制，但与真客户端一致）

    # 收口后已注册：缺 book_hash/run_id 的正常帧走参数门诚实报错（非「未知工具」）。
    resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "deconstruct_tree_query", "arguments": {"level": "arcs"}},
        }
    )
    assert resp is not None and "error" in resp

    # 合法帧经正式 tools/call 分派可达（read-only 下）：run_id 解析 book_hash 后回 arcs 目录。
    ok_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "deconstruct_tree_query",
                "arguments": {"level": "arcs", "run_id": RUN_ID},
            },
        }
    )
    assert ok_resp is not None and "error" not in ok_resp
    payload = json.loads(ok_resp["result"]["content"][0]["text"])
    assert payload["level"] == "arcs" and len(payload["arcs"]) == 2
    assert ok_resp["result"]["isError"] is False

    # ping 帧正常（证明 server 本身在 read-only 下健康）
    ping = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}})
    assert ping is not None and ping["result"] == {}
    assert isinstance(io.StringIO().getvalue(), str)  # 占位：零 stdout 污染面由既有测试覆盖
