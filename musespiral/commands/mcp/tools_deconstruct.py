"""拆书只读 MCP 工具（P1-3 · PageIndex 三层树：runs → arcs → chapters）。

两个 L0 纯只读工具（``--read-only`` 下完全可用，零写入，不进候选工具集）：

  deconstruct_list        run/模板/缓存书一览（复用 ``service.overview`` + 扫
                          ``books/<book_hash>/`` 计数，不触发任何 LLM）
  deconstruct_tree_query  按层下钻：arcs 目录 / chapters 事实卡（单次上限
                          30 章，绝不返回原文）/ template 节拍列表

路径穿越防御：``book_hash``（16 位 hex）/``run_id``（26 位 ULID）/
``template_name``（slug 白名单）全部先过形状门，非法形态抛
``JsonRpcError(INVALID_PARAMS)``——与 ``validate_tool_args`` 的 enum/类型
校验叠加，双层防线。本模块只导出定义与 handler 注册表，由收口单元在
``tools.py`` 薄壳合并进 ``TOOL_DEFINITIONS``/``_HANDLERS``（Lane 边界纪律）。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .protocol import INVALID_PARAMS, JsonRpcError

BOOK_HASH_RE = re.compile(r"^[0-9a-f]{16}$")
CHAPTER_QUERY_LIMIT = 30

DECONSTRUCT_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "deconstruct_list",
        "description": "列出拆书 run、已存模板与缓存书目（只读，零 LLM 调用）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                    "description": "run 与 cached_books 各自返回上限（钳制 [1, 50]）",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "deconstruct_tree_query",
        "description": "拆书副本树三层下钻：arcs 目录 / chapters 事实卡（上限 30 章，不含原文）/ template 节拍",
        "inputSchema": {
            "type": "object",
            "properties": {
                "level": {
                    "type": "string",
                    "enum": ["arcs", "chapters", "template"],
                    "description": "下钻层级",
                },
                "book_hash": {
                    "type": "string",
                    "description": "16 位 hex 书目指纹（与 compute_book_hash 对齐）",
                },
                "run_id": {
                    "type": "string",
                    "description": "26 位 ULID run id；未传 book_hash 时从其 manifest 解析",
                },
                "arc_index": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "单元序号（1 基）",
                },
                "start_chapter": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "区间查询起点章号（1 基）",
                },
                "end_chapter": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "区间查询终点章号（1 基，含端点）",
                },
                "template_name": {
                    "type": "string",
                    "description": "模板名（slug 白名单）；level=template 时必填",
                },
            },
            "required": ["level"],
            "additionalProperties": False,
        },
    },
]


def _clamp_limit(raw: Any) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise JsonRpcError(INVALID_PARAMS, f"参数 limit 必须为整数: {raw!r}") from None
    return max(1, min(50, value))


def _check_book_hash(raw: Any) -> str:
    value = raw if isinstance(raw, str) else ""
    if not BOOK_HASH_RE.fullmatch(value):
        raise JsonRpcError(INVALID_PARAMS, f"参数 book_hash 非法（须 16 位小写 hex）: {raw!r}")
    return value


def _check_run_id(raw: Any) -> str:
    from ...services.fiction import deconstruct_service as svc

    value = raw if isinstance(raw, str) else ""
    if not svc.RUN_ID_RE.fullmatch(value):
        raise JsonRpcError(INVALID_PARAMS, f"参数 run_id 非法（须 26 位 ULID）: {raw!r}")
    return value


def _check_template_name(raw: Any) -> str:
    from ...infra.storage.tree_fs import SLUG_RE

    value = raw if isinstance(raw, str) else ""
    if not SLUG_RE.fullmatch(value):
        raise JsonRpcError(INVALID_PARAMS, f"参数 template_name 非法（slug 白名单）: {raw!r}")
    return value


def _book_dir(root: Path, book_hash: str) -> Path:
    from ...services.fiction import deconstruct_service as svc

    return svc._book_cache_dir(root, _check_book_hash(book_hash))


def _resolve_book_hash(root: Path, args: dict[str, Any]) -> str:
    """book_hash 直传优先；否则经 run_id → manifest.json 解析（缺失/非法同抛 INVALID_PARAMS）。"""
    from ...services.fiction import deconstruct_service as svc

    raw_hash = args.get("book_hash")
    if raw_hash is not None:
        return _check_book_hash(raw_hash)
    run_id = args.get("run_id")
    if run_id is None:
        raise JsonRpcError(INVALID_PARAMS, "level=arcs/chapters 须传 book_hash 或 run_id")
    run_id = _check_run_id(run_id)
    manifest = svc._read_json(svc._run_dir(root, run_id) / svc.MANIFEST_FILE)
    if not isinstance(manifest, dict):
        raise JsonRpcError(INVALID_PARAMS, f"run 不存在或 manifest 损坏: {run_id}")
    return _check_book_hash(manifest.get("book_hash"))


def _read_yaml_file(path: Path) -> dict[str, Any] | None:
    from ...services.fiction import deconstruct_service as svc

    data = svc._read_yaml(path)
    return data if isinstance(data, dict) else None


def _arc_rows(book_dir: Path) -> list[dict[str, Any]]:
    from ...services.fiction import deconstruct_service as svc

    arc_dir = book_dir / svc.ARCS_SUBDIR
    rows: list[dict[str, Any]] = []
    if not arc_dir.is_dir():
        return rows
    for path in sorted(arc_dir.glob("arc_*.yaml")):
        card = _read_yaml_file(path)
        if card is None:
            continue
        rows.append(
            {
                "arc_index": int(card.get("arc_index") or 0),
                "start_chapter": int(card.get("start_chapter") or 0),
                "end_chapter": int(card.get("end_chapter") or 0),
                "chapter_count": int(card.get("chapter_count") or 0),
                "arc_title": str(card.get("arc_title") or ""),
                "core_conflict": str(card.get("core_conflict") or ""),
                "payoff_type": str(card.get("payoff_type") or ""),
                "progression_summary": str(card.get("progression_summary") or ""),
                "key_characters": list(card.get("key_characters") or []),
                "mean_tension": card.get("mean_tension"),
                "peak_chapter": card.get("peak_chapter"),
                "degraded": bool(card.get("degraded", False)),
            }
        )
    rows.sort(key=lambda row: row["arc_index"])
    return rows


def _chapter_card(path: Path) -> dict[str, Any] | None:
    card = _read_yaml_file(path)
    if card is None:
        return None
    return {
        "chapter_index": int(card.get("chapter_index") or 0),
        "title": str(card.get("title") or ""),
        "tier": str(card.get("tier") or ""),
        "tension_score": card.get("tension_score"),
        "summary": str(card.get("summary") or ""),
        "characters": list(card.get("characters") or []),
        "conflict_type": str(card.get("conflict_type") or ""),
        "end_hook": str(card.get("end_hook") or ""),
        "value_shift": str(card.get("value_shift") or ""),
        "payoff_or_setup": str(card.get("payoff_or_setup") or "transition"),
        "arc_shift": bool(card.get("arc_shift", False)),
        "degraded": bool(card.get("degraded", False)),
    }


def _handle_deconstruct_list(
    args: dict[str, Any], root: Path, _read_only: bool
) -> dict[str, Any]:
    """run/模板一览 + 缓存书计数（纯读 ``_deconstruct/``，零 LLM）。"""
    from ...services.fiction import deconstruct_service as svc

    limit = _clamp_limit(args.get("limit", 20))
    view = svc.overview(root, limit=limit)
    books_dir = svc.deconstruct_root(root) / svc.BOOKS_CACHE_SUBDIR
    cached: list[dict[str, Any]] = []
    if books_dir.is_dir():
        for entry in sorted(p for p in books_dir.iterdir() if p.is_dir()):
            if not BOOK_HASH_RE.fullmatch(entry.name):
                continue
            ch_dir = entry / svc.CHAPTERS_SUBDIR
            arc_dir = entry / svc.ARCS_SUBDIR
            cached.append(
                {
                    "book_hash": entry.name,
                    "book_title": _book_title(entry),
                    "chapters_n": len(list(ch_dir.glob("*.map.yaml"))) if ch_dir.is_dir() else 0,
                    "arcs_n": len(list(arc_dir.glob("arc_*.yaml"))) if arc_dir.is_dir() else 0,
                }
            )
    cached.sort(key=lambda row: (-row["chapters_n"], row["book_hash"]))
    return {
        "ok": True,
        "runs": view.get("runs", [])[:limit],
        "runs_total": view.get("runs_total", 0),
        "templates": view.get("templates", []),
        "templates_total": view.get("templates_total", 0),
        "cached_books": cached[:limit],
    }


def _book_title(book_dir: Path) -> str:
    """缓存书标题：优先读 StoryBible manifest 的书名，其次退首章 map_card 的 book_title/title。"""
    from ...services.fiction import deconstruct_service as svc

    bible_manifest = svc._read_json(book_dir / "bible" / "manifest.json")
    if isinstance(bible_manifest, dict):
        title = str(
            bible_manifest.get("label")
            or (bible_manifest.get("source") or {}).get("label")
            or bible_manifest.get("title")
            or ""
        ).strip()
        if title:
            return title
    ch_dir = book_dir / svc.CHAPTERS_SUBDIR
    if ch_dir.is_dir():
        for path in sorted(ch_dir.glob("*.map.yaml")):
            card = _read_yaml_file(path)
            if not isinstance(card, dict):
                continue
            title = str(card.get("book_title") or card.get("title") or "").strip()
            if title:
                return title
    return ""


def _handle_deconstruct_tree_query(
    args: dict[str, Any], root: Path, _read_only: bool
) -> dict[str, Any]:
    """三层下钻：arcs 目录 / chapters 事实卡（≤30 章）/ template 节拍。"""
    from ...services.fiction import deconstruct_service as svc

    level = args.get("level")
    if level not in ("arcs", "chapters", "template"):
        raise JsonRpcError(INVALID_PARAMS, f"参数 level 取值非法: {level!r}")
    if level == "template":
        name = _check_template_name(args.get("template_name"))
        try:
            data = svc.load_template(root, name)
        except svc.RunNotFoundError as exc:
            raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
        except svc.DeconstructError as exc:
            raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
        return {"ok": True, "level": level, "template": data}

    book_hash = _resolve_book_hash(root, args)
    book_dir = _book_dir(root, book_hash)
    if level == "arcs":
        return {"ok": True, "level": level, "book_hash": book_hash, "arcs": _arc_rows(book_dir)}

    # chapters：arc_index 优先解析区间，否则 start/end 区间（默认全书头部）。
    arc_index = args.get("arc_index")
    start = args.get("start_chapter")
    end = args.get("end_chapter")
    if arc_index is not None:
        if not isinstance(arc_index, int) or isinstance(arc_index, bool) or arc_index < 1:
            raise JsonRpcError(INVALID_PARAMS, f"参数 arc_index 必须为正整数: {arc_index!r}")
        arc_path = book_dir / svc.ARCS_SUBDIR / f"arc_{arc_index:03d}.yaml"
        arc_card = _read_yaml_file(arc_path)
        if arc_card is None:
            raise JsonRpcError(INVALID_PARAMS, f"单元不存在: arc_{arc_index:03d}")
        start = int(arc_card.get("start_chapter") or 0)
        end = int(arc_card.get("end_chapter") or 0)
    if start is None or end is None:
        raise JsonRpcError(
            INVALID_PARAMS, "level=chapters 须传 arc_index 或 start_chapter+end_chapter"
        )
    if (
        not isinstance(start, int) or isinstance(start, bool)
        or not isinstance(end, int) or isinstance(end, bool)
        or start < 1 or end < start
    ):
        raise JsonRpcError(INVALID_PARAMS, f"章节区间非法: [{start}, {end}]")
    span = end - start + 1
    truncated = span > CHAPTER_QUERY_LIMIT
    if truncated:
        end = start + CHAPTER_QUERY_LIMIT - 1
    chapters: list[dict[str, Any]] = []
    for idx in range(start, end + 1):
        card = _chapter_card(book_dir / svc.CHAPTERS_SUBDIR / f"{idx:04d}.map.yaml")
        if card is not None:
            chapters.append(card)
    return {
        "ok": True,
        "level": level,
        "book_hash": book_hash,
        "start_chapter": start,
        "end_chapter": end,
        "arc_index": arc_index,
        "truncated": truncated,
        "chapters": chapters,
    }


DECONSTRUCT_HANDLERS = {
    "deconstruct_list": _handle_deconstruct_list,
    "deconstruct_tree_query": _handle_deconstruct_tree_query,
}

__all__ = [
    "BOOK_HASH_RE",
    "CHAPTER_QUERY_LIMIT",
    "DECONSTRUCT_HANDLERS",
    "DECONSTRUCT_TOOL_DEFINITIONS",
]
