"""逆向设定集只读 MCP 工具（SB-M3 · 出口 C；设计 §4.2 / §5.2）。

两个 L0 纯只读工具（``--read-only`` 下完全可用，零写入零 LLM；不进候选工具集）：

  bible_overview  设定集总览：manifest 状态/章节与区间、Phase 4 质量体检分数、
                  六栏（人物/主线/支线/世界观/伏笔/技法）目录索引与合计
  bible_query     按域/ID/关键词精准读卡：``section`` 限六栏之一（all=全六栏），
                  ``item_id`` 单卡全文（含落盘 YAML），``keyword`` 在卡正文与索引行上过滤

路径穿越防御：``book_hash``（16 位小写 hex）先过形状门，非法形态抛
``JsonRpcError(INVALID_PARAMS)``——与 ``validate_tool_args`` 的类型/enum 校验叠加成双层防线。
关键词扫描有上限（``KEYWORD_SCAN_MAX`` 卡文件 / ``QUERY_RETURN_MAX`` 命中），超限如实标
``truncated``，绝不悄悄截断而不报。本模块只导出定义与 handler 注册表，由收口单元在
``tools.py`` 薄壳合并进 ``TOOL_DEFINITIONS``/``_HANDLERS``（Lane 边界纪律）。
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .protocol import INVALID_PARAMS, JsonRpcError
from .tools_deconstruct import BOOK_HASH_RE

__all__ = ["BIBLE_HANDLERS", "BIBLE_TOOL_DEFINITIONS"]

KEYWORD_SCAN_MAX = 200  # keyword 过滤时最多扫读的卡文件数（超限标 truncated）
QUERY_RETURN_MAX = 12   # 命中最多返回的卡片数（含 YAML 全文）

BIBLE_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "bible_overview",
        "description": "逆向设定集总览：状态/章节与区间、质量体检分数（覆盖率与引证接地率）、六栏目录索引（只读，零 LLM）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "book_hash": {
                    "type": "string",
                    "description": "16 位 hex 书目指纹（与 compute_book_hash 对齐，即 plan 返回的 book_hash）",
                },
            },
            "required": ["book_hash"],
            "additionalProperties": False,
        },
    },
    {
        "name": "bible_query",
        "description": "按域/ID/关键词读设定卡：section 限六栏之一（all=全六栏），item_id 单卡全文，keyword 过滤卡正文与索引行（只读，零 LLM）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "book_hash": {
                    "type": "string",
                    "description": "16 位 hex 书目指纹（与 compute_book_hash 对齐）",
                },
                "section": {
                    "type": "string",
                    "enum": ["all", "characters", "main", "subplots", "world", "hooks", "craft"],
                    "default": "all",
                    "description": "六栏域：人物/主线/支线/世界观/伏笔/技法（all=全六栏）",
                },
                "item_id": {
                    "type": "string",
                    "description": "卡片规范 id（人物 char_id / 脉络 sp_id / 世界观分类名 / hooks_ledger / craft_elements）",
                },
                "keyword": {
                    "type": "string",
                    "description": "关键词（在卡片 YAML 正文与索引行上做不区分大小写的子串过滤）",
                },
            },
            "required": ["book_hash"],
            "additionalProperties": False,
        },
    },
]


def _check_book_hash(raw: Any) -> str:
    value = raw if isinstance(raw, str) else ""
    if not BOOK_HASH_RE.fullmatch(value):
        raise JsonRpcError(INVALID_PARAMS, f"参数 book_hash 非法（须 16 位小写 hex）: {raw!r}")
    return value


def _read_text(path: Path) -> str:
    """宽容读卡正文（缺失/损坏 → 空串：读面不因单卡坏文件而整体失败）。"""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _row_text(row: Mapping[str, Any]) -> str:
    """索引行可搜文本（id/标题/角色/摘要拼接）。"""
    return " ".join(str(row.get(k) or "") for k in ("id", "item_id", "label", "role", "summary"))


def _handle_bible_overview(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    """设定集总览：manifest 状态 + 质量体检分数 + 六栏目录索引（纯读，不读卡正文）。"""
    from ...services.fiction import bible_library

    book_hash = _check_book_hash(args.get("book_hash"))
    lib = bible_library.library(root, book_hash)
    manifest, scorecard = lib["manifest"] or {}, lib["scorecard"] or {}
    quality = {k: scorecard.get(k) for k in (
        "chapter_coverage_ratio", "quote_grounding_ratio", "alias_merge_count", "plotlines_count",
        "hook_closure_stats", "pass_coverage", "pass_grounding")}
    return {"ok": True, "book_hash": book_hash, "book_title": lib["book_title"], "status": lib["status"],
            "manifest": {k: manifest.get(k) for k in (
                "status", "label", "chapters_total", "planned_calls", "pause_after_resolve",
                "chapter_start", "chapter_end")},
            "quality": quality, "columns": lib["columns"], "totals": lib["totals"]}


def _handle_bible_query(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    """按域/ID/关键词读卡：命中行的索引行 + YAML 全文（keyword 走正文，扫读有上限并如实报 truncated）。"""
    from ...services.fiction import bible_extract, bible_library

    book_hash = _check_book_hash(args.get("book_hash"))
    section = str(args.get("section") or "all")
    lib = bible_library.library(root, book_hash)
    columns = lib["columns"] if section == "all" else [c for c in lib["columns"] if c["id"] == section]
    if not columns:
        raise JsonRpcError(INVALID_PARAMS, f"参数 section 取值非法: {section!r}")
    rows = [row for col in columns for row in col["items"]]
    item_id = str(args.get("item_id") or "").strip()
    if item_id:
        rows = [row for row in rows if item_id in (str(row.get("id")), str(row.get("item_id")))]
        if not rows:
            raise JsonRpcError(INVALID_PARAMS, f"设定卡不存在: {item_id!r}（section={section}）")
    keyword = str(args.get("keyword") or "").strip().casefold()
    base = bible_extract.bible_dir(root, book_hash)
    items: list[dict[str, Any]] = []
    scanned, truncated = 0, False
    for row in rows:
        if not keyword and not item_id:  # 纯索引面：不带正文（正文用 item_id 单读，免整本设定集出网）
            items.append({**row, "yaml": ""})
            continue
        if scanned >= KEYWORD_SCAN_MAX:
            truncated = True
            break
        scanned += 1
        text = _read_text(base / str(row.get("path") or "_"))
        if keyword and keyword not in text.casefold() and keyword not in _row_text(row).casefold():
            continue
        items.append({**row, "yaml": text})
        if len(items) >= QUERY_RETURN_MAX:
            truncated = True  # 命中已达返回上限（尚有未扫的卡）
            break
    return {"ok": True, "book_hash": book_hash, "book_title": lib["book_title"], "status": lib["status"],
            "section": section, "candidates": len(rows), "returned": len(items), "scanned": scanned,
            "truncated": truncated, "items": items}


BIBLE_HANDLERS = {
    "bible_overview": _handle_bible_overview,
    "bible_query": _handle_bible_query,
}
