"""MCP 18 个 Tool 的 JSON Schema 定义与薄分发器（Tier B-1 B3 + Tier C C4 + D3 + P1-3）。

严格遵守设计正典 `musespiral-AB演进-02-TierB1前端现代化与MCP枢纽设计-2026-12-03.md` §3.3：
  1. `search_materials`     (L0 只读)
  2. `read_material`        (L0 只读)
  3. `get_voice_profile`    (L0 只读，兼容 B4 未合入时的 style_samples.md 降级)
  4. `list_articles`        (L0 只读)
  5. `read_article`         (L0 只读)
  6. `run_editorial_check`  (L0/L1 分析，永不覆写原文；mode=board 触发 3 次 LLM 调用，须 confirm=true 且受 --read-only 拒绝)
  7. `generate_image`       (L2 计费副作用：强 confirm dry-run 闸门 + --read-only 拒绝)
  8. `export_pack`          (L1 本地打包：confirm dry-run + --read-only 拒绝，绝不直发线上)
Tier C C4 书稿域 6 个只读工具（正典=TierC-02 §六：**没有写入类工具**——外部
编辑器直改正文文件，设定与伏笔的写入只走 Studio 的作者动作）：
  9.  `book_list`     (L0 只读：书架)
  10. `book_tree`     (L0 只读：逻辑树 + 字数 + 状态)
  11. `book_read_node` (L0 只读：读节点正文，围栏原样)
  12. `book_context`  (L0 只读：POV 过滤后的 ContextBundle，含 manifest)
  13. `codex_query`   (L0 只读：卡片检索 / 取全文——装配层裁剪的查回通道，不变量 I4)
  14. `hooks_list`    (L0 只读：伏笔注册表与告警)
D3 MCP 写入面 A/B 档 2 个候选工具（裁决=`musespiral-MCP写入面裁决-2026-12-06.md`
§三/§五：**只写候选区 `state/patches/`，绝不写真值**——采纳仍是作者的 Studio
动作，`adopt_patch` 是唯一真值路径；`confirm` 闸 + `--allow-candidates` 开闸 +
`origin:"mcp:<client>"` 审计标记）：
  15. `propose_state` (A 档：写一条候选提案；默认 confirm=false 仅校验预览)
  16. `stage_draft`   (B 档：结构化批量候选，单次上限 20 条；同上候选区)
拆书只读 MCP 树 2 工具（P1-3，2026-12-11，定义/执行体在 ``tools_deconstruct``
独立模块，本文件只做薄壳合并；均 L0 纯只读，``--read-only`` 下完全可用）：
  17. `deconstruct_list`        (L0 只读：run/模板/缓存书一览，零 LLM)
  18. `deconstruct_tree_query`  (L0 只读：arcs/chapters/template 三层下钻，≤30 章，绝不返回原文)
C 档（真值写入 `save_node` / `adopt_patch`）**本次不做**，故清单里没有它们。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ... import config
from ...core.content.parser import parse_article
from ...core.quality import checks as quality_checks
from ...infra import embedding
from ...infra.ai import budget as ai_budget
from ...infra.ai import usage as ai_usage
from ...services import (
    articles_service,
    material_body,
    materials_service,
    media_gen_service,
    media_prompt_service,
    pack_service,
    search_service,
)
from .protocol import INVALID_PARAMS, JsonRpcError
from .tools_deconstruct import DECONSTRUCT_HANDLERS, DECONSTRUCT_TOOL_DEFINITIONS

# MCP 平台名 → pack_service 内部平台码映射
_MCP_TO_PACK_PLATFORM: dict[str, str] = {
    "wechat": "mp",
    "xiaohongshu": "xhs",
    "zhihu": "zhihu",
    "juejin": "juejin",
    "channels": "channels",
    "douyin": "douyin",
    "bilibili": "bilibili",
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_materials",
        "description": "检索本地素材库（支持 hybrid / keyword / semantic 三模式与类型/标签过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "description": "检索关键词或自然语言查询",
                },
                "mode": {
                    "type": "string",
                    "enum": ["hybrid", "keyword", "semantic"],
                    "default": "hybrid",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                },
                "material_type": {
                    "type": "string",
                    "description": "可选素材类型过滤（text/image/video/book_chapter 等）",
                },
                "tag": {
                    "type": "string",
                    "description": "可选标签过滤",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_material",
        "description": "按素材 ID 读取完整元数据与正文（支持 max_chars 截断保护）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "material_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "素材 ID",
                },
                "max_chars": {
                    "type": "integer",
                    "minimum": 500,
                    "maximum": 100000,
                    "default": 12000,
                },
            },
            "required": ["material_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_voice_profile",
        "description": "读取作者文风指纹档案（VOICE.md，若未建档则自动降级读取 style_samples.md）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "description": "可选人格档位名（如 tech_deep_dive / opinion）；留空返回默认主档案",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_articles",
        "description": "列出当前 --root 工作目录下的文章清单（支持状态/关键词过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["all", "draft", "review", "published"],
                    "default": "all",
                },
                "query": {
                    "type": "string",
                    "description": "按标题或路径子串过滤",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "read_article",
        "description": "读取指定文章的 frontmatter、正文、字数统计与可选批注（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "相对于 --root 的文章路径（如 2026-12/demo.md）",
                },
                "include_frontmatter": {
                    "type": "boolean",
                    "default": True,
                },
                "include_annotations": {
                    "type": "boolean",
                    "default": False,
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_editorial_check",
        "description": "对文章运行确定性质量检查或三角色对抗式编审（只读分析，永不覆写原文；mode=board 触发 3 次 LLM 调用，默认 confirm=false 仅返回 Dry-Run 预览）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "文章相对路径",
                },
                "mode": {
                    "type": "string",
                    "enum": ["deterministic", "board"],
                    "default": "deterministic",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "mode=board LLM 编审闸门（触发 3 次 LLM 调用）：false=仅返回 Dry-Run 预算与确定性检查预览；true=真实执行三角色编审",
                },
                "material_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 20,
                    "description": "可选：指定参与事实核查的素材 ID 列表",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "generate_image",
        "description": "AI 文生图或指令修图（L2 计费副作用工具：默认 confirm=false 仅返回 Dry-Run 预算计划）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "minLength": 1,
                    "description": "生图或修图提示词",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "L2 计费闸门：false=仅返回预算与参数计划（不扣费）；true=真实调用生图 API",
                },
                "aspect_ratio": {
                    "type": "string",
                    "enum": ["1:1", "3:4", "4:5", "16:9", "16:10", "9:16", "2.35:1"],
                    "default": "16:9",
                },
                "prompt_id": {
                    "type": "string",
                    "description": "可选：复用提示词中心模板 ID",
                },
                "values": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "可选：模板 {{slot}} 变量值",
                },
                "base_preview_id": {
                    "type": "string",
                    "description": "可选：基于已有预览图执行 FLUX Kontext 指令修图",
                },
                "adopt_to_collection": {
                    "type": "string",
                    "description": "可选：生成后一步采纳至指定素材集合",
                },
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "export_pack",
        "description": "生成本地多平台物料包（严禁直发线上平台；默认 confirm=false 仅预览清单）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "minLength": 1,
                    "description": "文章相对路径",
                },
                "platforms": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [
                            "wechat",
                            "xiaohongshu",
                            "zhihu",
                            "juejin",
                            "channels",
                            "douyin",
                            "bilibili",
                        ],
                    },
                    "description": "目标平台列表；留空按默认配置全量打包",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "false=预览将生成的物料清单；true=执行本地落盘打包",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    # ── Tier C C4 书稿域 6 个只读工具（正典=TierC-02 §六）─────────────────
    {
        "name": "book_list",
        "description": "书架：当前工作区下全部书稿（slug/标题/字数/进度/最近修改章）",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "book_tree",
        "description": "书稿逻辑树（卷/章结构 + 字数 + 写作状态）",
        "inputSchema": {
            "type": "object",
            "properties": {"slug": {"type": "string", "minLength": 1, "description": "书稿 slug"}},
            "required": ["slug"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_read_node",
        "description": "读节点正文（场景围栏与节拍锚原样保留——外部编辑器写同一份 Markdown）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "node_id": {"type": "string", "minLength": 1, "description": "节点 id（n + 6 位十进制）"},
                "include_meta": {
                    "type": "boolean",
                    "default": False,
                    "description": "附带节点元数据（状态/场景与视角声明）",
                },
            },
            "required": ["slug", "node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "book_context",
        "description": "某场景实际会装配的写作上下文（POV 过滤 + 预算收缩后的 ContextBundle，含 manifest）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "node_id": {"type": "string", "minLength": 1, "description": "章节点 id"},
                "scene_id": {"type": "string", "description": "场景 id（s + 2 位；缺省取章内第一场）"},
                "budget": {"type": "integer", "minimum": 200, "maximum": 20000, "description": "预算字数（缺省取书级配置）"},
            },
            "required": ["slug", "node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_query",
        "description": "实体卡检索或取全文（query 模糊匹配 name/aliases/identity/body；entity_id 精确取全文——装配层裁剪的查回通道）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "query": {"type": "string", "description": "检索词（与 entity_id 二选一）"},
                "entity_id": {"type": "string", "description": "实体 id（给出时返回该卡全文）"},
            },
            "required": ["slug"],
            "additionalProperties": False,
        },
    },
    {
        "name": "hooks_list",
        "description": "伏笔注册表（宿主态 + 九态派生态 + 零 LLM 告警；status 过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "status": {
                    "type": "string",
                    "enum": ["open", "resolved", "dropped"],
                    "description": "宿主状态过滤（缺省全部）",
                },
            },
            "required": ["slug"],
            "additionalProperties": False,
        },
    },
    # ── D3 MCP 写入面 A/B 档 2 个候选工具（正典=裁决 §3.1/§五；只写候选区）──
    {
        "name": "propose_state",
        "description": (
            "提交一条状态候选提案到候选区 state/patches/（不是真值：采纳仍是人在 Studio 的动"
            "作）。entry 与章后抽取同形，按 kind 取字段：entity_change={entity,field,mode,value,"
            "at,quote}；new_entity={type,name,aliases,identity}；knowledge_event={kind,fact,subject,"
            "holders,at,quote}；hook_event={new,hook,action,title,summary,priority,at,quote}；"
            "timeline={at,story_time}。quote 必须是本章正文逐字子串、at 必须是本章场景引用"
            "（<节点id>/s..）——不符即拒绝且零落盘。默认 confirm=false 仅返回校验预览。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "node_id": {"type": "string", "minLength": 1, "description": "章节点 id（n + 6 位十进制）"},
                "kind": {
                    "type": "string",
                    "enum": [
                        "entity_change",
                        "new_entity",
                        "knowledge_event",
                        "hook_event",
                        "timeline",
                    ],
                    "description": "提案种类",
                },
                "entry": {
                    "type": "object",
                    "description": "该 kind 的条目（字段形状见工具描述；与章后抽取 YAML 条目一致）",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "false=仅校验预览（不落盘）；true=写入候选区（需服务端开启 --allow-candidates）",
                },
            },
            "required": ["slug", "node_id", "kind", "entry"],
            "additionalProperties": False,
        },
    },
    {
        "name": "stage_draft",
        "description": (
            "批量提交结构化状态候选（与 propose_state 同一候选区 state/patches/ 与同一确定性校"
            "验，单次最多 20 条；可同批声明 new_entity 并让 entity_change 引用它）。entries 每项 "
            "{kind, entry}。默认 confirm=false 仅返回校验预览；确认写入需服务端开启 "
            "--allow-candidates。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "slug": {"type": "string", "minLength": 1, "description": "书稿 slug"},
                "node_id": {"type": "string", "minLength": 1, "description": "章节点 id（n + 6 位十进制）"},
                "entries": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {
                        "type": "object",
                        "properties": {
                            "kind": {"type": "string"},
                            "entry": {"type": "object"},
                        },
                    },
                    "description": "候选条目列表，每项 {kind, entry}（kind 同 propose_state）",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "false=仅校验预览（不落盘）；true=写入候选区（需服务端开启 --allow-candidates）",
                },
            },
            "required": ["slug", "node_id", "entries"],
            "additionalProperties": False,
        },
    },
] + DECONSTRUCT_TOOL_DEFINITIONS  # P1-3 薄壳合并（执行体在 tools_deconstruct.py）

_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    t["name"]: t["inputSchema"] for t in TOOL_DEFINITIONS
}


def validate_tool_args(tool_name: str, arguments: Any) -> dict[str, Any]:
    """按 JSON Schema 严格校验工具入参；不合规抛 JsonRpcError(INVALID_PARAMS)。"""
    schema = _TOOL_SCHEMAS.get(tool_name)
    if schema is None:
        raise JsonRpcError(INVALID_PARAMS, f"未知工具: {tool_name}")
    if arguments is None:
        args: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args = dict(arguments)
    else:
        raise JsonRpcError(INVALID_PARAMS, "arguments 必须是 JSON 对象")

    props: dict[str, dict[str, Any]] = schema.get("properties", {})
    required: list[str] = schema.get("required", [])

    if schema.get("additionalProperties") is False:
        unknown = sorted(k for k in args if k not in props)
        if unknown:
            raise JsonRpcError(INVALID_PARAMS, f"不支持的参数字段: {', '.join(unknown)}")

    for req_key in required:
        if req_key not in args or args[req_key] is None:
            raise JsonRpcError(INVALID_PARAMS, f"缺少必填参数: {req_key}")

    validated: dict[str, Any] = {}
    for key, prop in props.items():
        if key not in args or args[key] is None:
            if "default" in prop:
                validated[key] = prop["default"]
            continue
        val = args[key]
        ptype = prop.get("type")
        if ptype == "string":
            if not isinstance(val, str):
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 必须为字符串")
            if "minLength" in prop and len(val) < prop["minLength"]:
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 不能为空")
            if "enum" in prop and val not in prop["enum"]:
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 取值非法: {val!r}")
        elif ptype == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 必须为整数")
            if "minimum" in prop and val < prop["minimum"]:
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 不能小于 {prop['minimum']}")
            if "maximum" in prop and val > prop["maximum"]:
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 不能大于 {prop['maximum']}")
        elif ptype == "boolean":
            if not isinstance(val, bool):
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 必须为布尔值")
        elif ptype == "array":
            if not isinstance(val, list):
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 必须为数组")
            if "maxItems" in prop and len(val) > prop["maxItems"]:
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 长度不能超过 {prop['maxItems']}")
            item_spec = prop.get("items", {})
            for idx, elem in enumerate(val):
                if item_spec.get("type") == "string" and not isinstance(elem, str):
                    raise JsonRpcError(INVALID_PARAMS, f"参数 {key}[{idx}] 必须为字符串")
                if "enum" in item_spec and elem not in item_spec["enum"]:
                    raise JsonRpcError(INVALID_PARAMS, f"参数 {key}[{idx}] 取值非法: {elem!r}")
        elif ptype == "object":
            if not isinstance(val, dict):
                raise JsonRpcError(INVALID_PARAMS, f"参数 {key} 必须为对象")
            add_prop = prop.get("additionalProperties")
            if isinstance(add_prop, dict) and add_prop.get("type") == "string":
                for sub_k, sub_v in val.items():
                    if not isinstance(sub_v, str):
                        raise JsonRpcError(INVALID_PARAMS, f"参数 {key}.{sub_k} 必须为字符串")
        validated[key] = val
    return validated


def _handle_search_materials(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    query: str = args["query"]
    mode: str = args.get("mode", "hybrid")
    limit: int = args.get("limit", 10)
    material_type: str | None = args.get("material_type")
    tag: str | None = args.get("tag")

    fetch_limit = min(limit * 4, 100) if (material_type or tag) else limit
    mode_used = mode
    degraded = False

    if mode == "keyword":
        raw_items = search_service.keyword_search(query, limit=fetch_limit)
    elif mode == "semantic":
        try:
            raw_items = search_service.semantic_search(query, limit=fetch_limit)
        except embedding.EmbeddingError:
            raw_items = search_service.keyword_search(query, limit=fetch_limit)
            mode_used = "keyword"
            degraded = True
    else:
        if not search_service.semantic_ready():
            mode_used = "keyword"
            degraded = True
        raw_items = search_service.hybrid_search(query, limit=fetch_limit)

    items: list[dict[str, Any]] = []
    for row in raw_items:
        if material_type and str(row.get("type") or "") != material_type:
            continue
        row_tags = row.get("tags") if isinstance(row.get("tags"), list) else []
        if tag and tag not in row_tags:
            continue
        snippet = ""
        mat = materials_service.get_material(str(row.get("id") or ""))
        if isinstance(mat, dict):
            payload = mat.get("payload") or {}
            raw_text = str(payload.get("text") or payload.get("summary") or "").strip()
            snippet = raw_text[:240]
        items.append(
            {
                "id": row.get("id"),
                "title": row.get("title", ""),
                "type": row.get("type", ""),
                "score": row.get("score"),
                "snippet": snippet,
                "tags": row_tags,
                "source_url": row.get("uri", ""),
                "created_at": row.get("fetched_at") or "",
            }
        )
        if len(items) >= limit:
            break

    return {
        "mode_used": mode_used,
        "degraded": degraded,
        "total": len(items),
        "items": items,
    }


def _handle_read_material(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    material_id: str = args["material_id"]
    max_chars: int = args.get("max_chars", 12000)

    mat = materials_service.get_material(material_id)
    if mat is None:
        raise ValueError(f"素材不存在: {material_id}")

    try:
        full_content = material_body.material_text(mat)
    except material_body.MaterialTextError:
        payload = mat.get("payload") or {}
        full_content = str(payload.get("summary") or payload.get("text") or "")

    total_chars = len(full_content)
    truncated = total_chars > max_chars
    content = full_content[:max_chars] if truncated else full_content

    origin = mat.get("origin") or {}
    triage = mat.get("triage") or {}
    tags = triage.get("tags") if isinstance(triage.get("tags"), list) else []

    return {
        "id": mat.get("id", material_id),
        "title": str(origin.get("title") or ""),
        "type": str(mat.get("type") or ""),
        "tags": [str(t) for t in tags],
        "source_url": str(origin.get("uri") or ""),
        "confidence": triage.get("confidence"),
        "verified": bool(triage.get("verified", False)),
        "content": content,
        "truncated": truncated,
        "total_chars": total_chars,
    }


def _handle_get_voice_profile(args: dict[str, Any], _root: Path, _read_only: bool) -> dict[str, Any]:
    profile_name: str | None = args.get("profile")

    # 优先委托 B4 services/voice_service.py::load_voice_profile
    try:
        from ...services import voice_service  # type: ignore[attr-defined]

        loader = getattr(voice_service, "load_voice_profile", None)
        if callable(loader):
            loaded = loader(profile_name) if profile_name else loader()
            if isinstance(loaded, dict) and loaded:
                raw_source = str(loaded.get("source") or "VOICE.md").strip()
                is_legacy = bool(loaded.get("legacy_fallback", False)) or (
                    "style_samples" in raw_source.lower() or raw_source.lower() == "none"
                )
                norm_source = "style_samples.md" if is_legacy else "VOICE.md"
                raw_md = str(loaded.get("raw_markdown") or loaded.get("raw") or "")
                if not raw_md:
                    fallback_file = (
                        config.home_dir() / "style_samples.md"
                        if is_legacy
                        else config.home_dir() / "VOICE.md"
                    )
                    if fallback_file.is_file():
                        raw_md = fallback_file.read_text(encoding="utf-8")
                return {
                    "source": norm_source,
                    "legacy_fallback": is_legacy,
                    "profile": str(loaded.get("profile") or profile_name or "default"),
                    "persona": str(loaded.get("persona") or ""),
                    "target_sentence_len": list(loaded.get("target_sentence_len") or [12, 28]),
                    "banned_words": list(loaded.get("banned_words") or []),
                    "rhetoric_habits": list(loaded.get("rhetoric_habits") or []),
                    "raw_markdown": raw_md,
                }
    except ImportError:
        pass
    except FileNotFoundError:
        pass

    # 若 VOICE.md 存在但 voice_service 尚未合入，直接读取 VOICE.md
    voice_path = config.home_dir() / "VOICE.md"
    if voice_path.is_file():
        return {
            "source": "VOICE.md",
            "legacy_fallback": False,
            "profile": profile_name or "default",
            "persona": "",
            "target_sentence_len": [12, 28],
            "banned_words": [],
            "rhetoric_habits": [],
            "raw_markdown": voice_path.read_text(encoding="utf-8"),
        }

    # 自动降级读取 ~/.musespiral/style_samples.md
    legacy_path = config.home_dir() / "style_samples.md"
    raw_md = legacy_path.read_text(encoding="utf-8") if legacy_path.is_file() else ""
    return {
        "source": "style_samples.md",
        "legacy_fallback": True,
        "profile": profile_name or "default",
        "persona": "",
        "target_sentence_len": [12, 28],
        "banned_words": [],
        "rhetoric_habits": [],
        "raw_markdown": raw_md,
    }


def _handle_list_articles(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    return articles_service.list_articles(
        root,
        status=args.get("status", "all"),
        query=args.get("query", ""),
        limit=args.get("limit", 20),
    )


def _handle_read_article(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    return articles_service.read_article(
        root,
        args["path"],
        include_frontmatter=args.get("include_frontmatter", True),
        include_annotations=args.get("include_annotations", False),
    )


def _compute_slop_score(body: str) -> float | None:
    """若 B4 core/quality/slop.py 已存在则计算确定性 Slop 分，否则返回 None。"""
    try:
        from ...core.quality import slop  # type: ignore[attr-defined]

        scorer = getattr(slop, "score_slop", None)
        if callable(scorer):
            report = scorer(body, None)
            if isinstance(report, dict):
                val = report.get("score")
                return float(val) if val is not None else None
            val = getattr(report, "score", None)
            return float(val) if val is not None else None
    except ImportError:
        return None
    except Exception:
        return None
    return None


def _handle_run_editorial_check(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    rel_path: str = args["path"]
    mode: str = args.get("mode", "deterministic")
    confirm: bool = args.get("confirm", False)
    material_ids: list[str] | None = args.get("material_ids")

    if mode == "board" and confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 run_editorial_check(mode='board', confirm=true)")

    target = articles_service.resolve_article_path(root, rel_path, must_exist=True)
    parsed = parse_article(target)
    raw_checks = quality_checks.run_checks(parsed, target)
    checks_out = [
        {
            "rule": "checklist",
            "level": level,
            "message": message,
            "line": None,
        }
        for level, message in raw_checks
    ]
    slop_score = _compute_slop_score(parsed.raw_body or "")
    rel_normalized = target.relative_to(root.expanduser().resolve()).as_posix()

    if mode == "board":
        if not confirm:
            return {
                "dry_run": True,
                "requires_confirm": True,
                "path": rel_normalized,
                "mode": "board",
                "planned_llm_calls": 3,
                "roles": ["fact_checker", "devils_advocate", "style_editor"],
                "material_ids": material_ids or [],
                "budget_remaining": _budget_remaining_calls(),
                "slop_score": slop_score,
                "checks": checks_out,
            }
        try:
            from ...services import editorial_service  # type: ignore[attr-defined]

            runner = getattr(editorial_service, "run_board", None)
            if not callable(runner):
                raise ImportError("editorial_service.run_board unavailable")
            board_res = runner(target, material_ids=material_ids, article_rel=rel_normalized)
            annotations = board_res.get("annotations", []) if isinstance(board_res, dict) else []
            board_slop = board_res.get("slop_score") if isinstance(board_res, dict) else None
            return {
                "dry_run": False,
                "path": rel_normalized,
                "mode_executed": "board",
                "slop_score": float(board_slop) if board_slop is not None else slop_score,
                "body_sha256": board_res.get("body_sha256") if isinstance(board_res, dict) else None,
                "role_status": board_res.get("role_status", {}) if isinstance(board_res, dict) else {},
                "checks": checks_out,
                "annotations": annotations,
            }
        except ImportError:
            return {
                "dry_run": False,
                "path": rel_normalized,
                "mode_executed": "deterministic",
                "capability_unavailable": True,
                "note": "editorial_service 尚未安装，已自动附带 deterministic 检查结果",
                "slop_score": slop_score,
                "checks": checks_out,
                "annotations": [],
            }

    return {
        "path": rel_normalized,
        "mode_executed": "deterministic",
        "slop_score": slop_score,
        "checks": checks_out,
        "annotations": [],
    }


def _budget_remaining_calls() -> int | None:
    """估算当日剩余 AI 调用额度（无法计算或无上限时返回 None）。"""
    try:
        cfg = ai_budget.load()
        daily_limit = cfg.get("daily_calls")
        if not isinstance(daily_limit, int) or daily_limit <= 0:
            return None
        today_prefix = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        used = sum(
            1
            for row in ai_usage.read_all()
            if str(row.get("ts") or "").startswith(today_prefix) and row.get("cache_hit") is not True
        )
        return max(0, daily_limit - used)
    except Exception:
        return None


def _handle_generate_image(args: dict[str, Any], _root: Path, read_only: bool) -> dict[str, Any]:
    prompt: str = args["prompt"]
    confirm: bool = args.get("confirm", False)
    aspect_ratio: str = args.get("aspect_ratio", "16:9")
    prompt_id: str | None = args.get("prompt_id")
    values: dict[str, str] | None = args.get("values")
    base_preview_id: str | None = args.get("base_preview_id")
    adopt_to_collection: str | None = args.get("adopt_to_collection")

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 generate_image(confirm=true)")

    resolved_prompt = prompt
    if prompt_id:
        plan = media_prompt_service.generation_plan(prompt_id, values=values or {})
        if isinstance(plan, dict) and plan.get("prompt"):
            resolved_prompt = str(plan["prompt"])

    mode = "edit" if base_preview_id else "generate"

    if not confirm:
        return {
            "dry_run": True,
            "resolved_prompt": resolved_prompt,
            "aspect_ratio": aspect_ratio,
            "mode": mode,
            "budget_remaining": _budget_remaining_calls(),
            "requires_confirm": True,
        }

    preview_res = media_gen_service.preview(
        resolved_prompt,
        aspect_ratio=aspect_ratio,
        prompt_id=prompt_id or "",
        values=values,
        op="edit" if base_preview_id else None,
        parent_preview_id=base_preview_id or "",
        edit_instruction=resolved_prompt if base_preview_id else "",
    )
    preview_id = str(preview_res.get("preview_id") or "")
    adopted_material_id: str | None = None
    if adopt_to_collection and preview_id:
        adopted = media_gen_service.adopt(preview_id, collection_name=adopt_to_collection)
        if isinstance(adopted, dict):
            mat_obj = adopted.get("material")
            if isinstance(mat_obj, dict) and mat_obj.get("id"):
                adopted_material_id = str(mat_obj["id"])
            elif adopted.get("id"):
                adopted_material_id = str(adopted["id"])

    return {
        "dry_run": False,
        "preview_id": preview_id,
        "preview_url": str(preview_res.get("preview_url") or f"/api/media/preview?id={preview_id}"),
        "width": int(preview_res.get("width") or 0),
        "height": int(preview_res.get("height") or 0),
        "adopted_material_id": adopted_material_id,
    }


def _handle_export_pack(args: dict[str, Any], root: Path, read_only: bool) -> dict[str, Any]:
    rel_path: str = args["path"]
    requested_platforms: list[str] | None = args.get("platforms")
    confirm: bool = args.get("confirm", False)

    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 export_pack(confirm=true)")

    root_resolved = root.expanduser().resolve()
    target = articles_service.resolve_article_path(root_resolved, rel_path, must_exist=True)
    rel_normalized = target.relative_to(root_resolved).as_posix()

    platforms = requested_platforms if requested_platforms else ["wechat", "xiaohongshu", "zhihu"]
    warnings: list[str] = []

    if not confirm:
        planned_files: list[str] = []
        first_pack_dir = ""
        for plat in platforms:
            code = _MCP_TO_PACK_PLATFORM.get(plat, plat)
            pack_dir = target.parent / f"{target.stem}.{code}.pack"
            pack_rel = pack_dir.relative_to(root_resolved).as_posix()
            if not first_pack_dir:
                first_pack_dir = pack_rel
            planned_files.extend(
                [
                    f"{pack_rel}/README.md",
                    f"{pack_rel}/payload.md",
                    f"{pack_rel}/checks.txt",
                ]
            )
        return {
            "dry_run": True,
            "path": rel_normalized,
            "pack_dir": first_pack_dir,
            "platforms": platforms,
            "files": planned_files,
            "warnings": warnings,
        }

    generated_files: list[str] = []
    first_pack_dir = ""
    for plat in platforms:
        code = _MCP_TO_PACK_PLATFORM.get(plat, plat)
        try:
            pack_dir = pack_service.build_pack_for(target, code, overwrite=True)
        except Exception as exc:
            warnings.append(f"{plat}: {exc}")
            continue
        pack_rel = pack_dir.resolve().relative_to(root_resolved).as_posix()
        if not first_pack_dir:
            first_pack_dir = pack_rel
        for f in sorted(pack_dir.rglob("*")):
            if f.is_file():
                generated_files.append(f.resolve().relative_to(root_resolved).as_posix())

    return {
        "dry_run": False,
        "path": rel_normalized,
        "pack_dir": first_pack_dir,
        "platforms": platforms,
        "files": generated_files,
        "warnings": warnings,
    }


# ── Tier C C4 书稿域 6 个只读工具（正典=TierC-02 §六：全部 L0 只读，
# --read-only 下可用；不存在任何写入 Codex/伏笔/知识账本的 MCP 工具）──────


def _book_style_text(root: Path, slug: str) -> str:
    """书稿 style 层正文（与 Studio fiction_actions._style_text 同一合成：
    全局风格块 + 书级 style.md 覆盖；唯一注入口仍是 style_block）。"""
    from ...core.style.voice import parse_voice_markdown, voice_to_directives
    from ...infra.ai.habits_inject import style_block
    from ...services.voice_service import load_voice_profile

    data = load_voice_profile(scope_path=Path(root) / f"{slug}.book" / "style.md")
    profile, _warnings = parse_voice_markdown(str(data.get("markdown") or ""))
    directives = voice_to_directives(profile, str(data.get("active_persona") or "") or None)
    scope = str(data.get("scope_directives") or "").strip()
    parts = [part for part in (style_block((), voice_directives=directives), scope) if part]
    return "\n".join(parts)


def _handle_book_list(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.book.store import list_books

    return {"books": list_books(root)}


def _handle_book_tree(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...core.tree import ops
    from ...services.book.store import load_book

    slug = args["slug"]
    view = load_book(root, slug)
    chars = view.stats.get("nodes") if isinstance(view.stats, dict) else {}
    nodes: list[dict[str, Any]] = []

    def _walk(meta: Any, depth: int) -> None:
        row = {
            "id": meta.id,
            "kind": meta.kind,
            "title": meta.title,
            "status": meta.status,
            "depth": depth,
        }
        node_chars = (chars or {}).get(meta.id) if isinstance(chars, dict) else None
        if isinstance(node_chars, dict) and node_chars.get("chars") is not None:
            row["chars"] = node_chars.get("chars")
        nodes.append(row)
        for child in meta.children:
            _walk(child, depth + 1)

    for meta in view.doc.nodes:
        _walk(meta, 0)
    return {
        "slug": slug,
        "title": str(view.book.get("title") or slug),
        "total_chars": view.stats.get("total_chars") if isinstance(view.stats, dict) else 0,
        "nodes": nodes,
    }


def _handle_book_read_node(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...core.fiction.scenes import chapter_pov_default, scene_pov, scene_present
    from ...services.book.store import load_node

    slug, node_id = args["slug"], args["node_id"]
    nv = load_node(root, slug, node_id)
    out: dict[str, Any] = {
        "slug": slug,
        "node_id": node_id,
        "title": nv.meta.title,
        "status": nv.meta.status,
        "sha256": nv.sha256,
        "text": nv.text,  # 围栏原样（外部编辑器写同一份 Markdown）
    }
    if args.get("include_meta"):
        out["scenes"] = [
            {
                "sid": span.sid,
                "pov": scene_pov(span, chapter_pov_default(nv.meta)),
                "present": list(scene_present(span)),
            }
            for span in nv.scene_map.values()
        ]
    return out


def _handle_book_context(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.fiction.context_service import SceneRequest, assemble_context

    slug, node_id = args["slug"], args["node_id"]
    bundle = assemble_context(
        root,
        SceneRequest(
            slug=slug,
            node_id=node_id,
            scene_id=args.get("scene_id"),
            budget=args.get("budget"),
        ),
        style_text=_book_style_text(root, slug),
    )
    return {"slug": slug, "node_id": node_id, **bundle}


def _handle_codex_query(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...services.fiction.codex_service import list_cards

    slug = args["slug"]
    entity_id = args.get("entity_id")
    query = args.get("query")
    if not entity_id and not query:
        from .protocol import INVALID_PARAMS, JsonRpcError

        raise JsonRpcError(INVALID_PARAMS, "query 与 entity_id 至少给一个")
    cards = list_cards(root, slug)
    if entity_id:
        hits = [c for c in cards if c["id"] == entity_id]
        if not hits:
            return {"slug": slug, "cards": [], "found": False}
        return {"slug": slug, "found": True, "cards": hits}
    needle = str(query).strip()
    hits = []
    for c in cards:
        haystack = " ".join(
            [
                str(c.get("name") or ""),
                " ".join(c.get("aliases") or []),
                str((c.get("fields") or {}).get("identity", {}).get("value") or "")
                if isinstance(c.get("fields"), dict)
                else "",
                str(c.get("body") or ""),
            ]
        )
        if needle in haystack:
            hits.append(c)
    return {"slug": slug, "cards": hits}


def _handle_hooks_list(args: dict[str, Any], root: Path, _read_only: bool) -> dict[str, Any]:
    from ...core.tree import ops
    from ...services.book.store import load_book
    from ...services.fiction import hooks_service

    slug = args["slug"]
    status = args.get("status")
    chapters = [m for m in ops.flatten(load_book(root, slug).doc) if m.kind == "chapter"]
    cursor = (len(chapters) - 1 if chapters else 0, 0)
    view = hooks_service.hooks_view(root, slug, cursor=cursor)
    if status:
        view["hooks"] = [h for h in view["hooks"] if h.get("status") == status]
    return view


# ── D3 MCP 写入面 A/B 档：候选提案（正典=裁决 §3.1/§五；只写 state/patches/）──
# 三闸（优先级）：--read-only（最高，整工具关闭）> --allow-candidates > confirm。
# 写路径复用 extract_service.propose_patches（同一 StateProposal 状态机 /
# 同一 validate_extraction 确定性校验），本层只做参数整形与闸门。

_PROPOSAL_KIND_TO_ENTRIES: dict[str, str] = {
    "entity_change": "entity_changes",
    "new_entity": "new_entities",
    "knowledge_event": "knowledge_events",
    "hook_event": "hook_events",
    "timeline": "timeline",
}
_CANDIDATE_TOOLS = frozenset({"propose_state", "stage_draft"})
_ORIGIN_UNSAFE_RE = re.compile(r"[^0-9A-Za-z._@-]+")


def _origin_of(client: str | None) -> str:
    """`mcp:<client>` 审计标记（客户端名净化 + 截断，写进提案文件与记录）。"""
    name = _ORIGIN_UNSAFE_RE.sub("-", str(client or "").strip()).strip("-")[:40]
    return f"mcp:{name or 'unknown'}"


def _candidate_raw(items: list[tuple[str, dict[str, Any]]]) -> dict[str, list[Any]]:
    """[(kind, entry)] → 章后抽取同形的 raw（validate_extraction 的输入）。"""
    raw: dict[str, list[Any]] = {key: [] for key in _PROPOSAL_KIND_TO_ENTRIES.values()}
    for kind, entry in items:
        raw[_PROPOSAL_KIND_TO_ENTRIES[kind]].append(entry)
    return raw


def _candidate_guard(tool: str, read_only: bool, confirm: bool, allow_candidates: bool) -> None:
    if read_only:
        raise PermissionError(f"只读模式（--read-only）禁止调用 {tool}（候选写入面在只读实例下关闭）")
    if confirm and not allow_candidates:
        raise PermissionError(
            f"{tool}(confirm=true) 需服务端启动时开启 --allow-candidates（候选写入闸门）"
        )


def _handle_propose_state(
    args: dict[str, Any], root: Path, read_only: bool, *, allow_candidates: bool, client: str | None
) -> dict[str, Any]:
    from ...services.fiction import extract_service

    confirm = bool(args.get("confirm", False))
    _candidate_guard("propose_state", read_only, confirm, allow_candidates)
    entry = args["entry"]
    if not isinstance(entry, dict) or not entry:
        raise JsonRpcError(INVALID_PARAMS, "entry 必须是非空对象")
    try:
        out = extract_service.propose_patches(
            root,
            args["slug"],
            args["node_id"],
            _candidate_raw([(args["kind"], entry)]),
            origin=_origin_of(client),
            dry_run=not confirm,
        )
    except extract_service.ExtractError as exc:
        raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
    return {"channel": "propose_state", "requires_confirm": True, **out}


def _handle_stage_draft(
    args: dict[str, Any], root: Path, read_only: bool, *, allow_candidates: bool, client: str | None
) -> dict[str, Any]:
    from ...services.fiction import extract_service

    confirm = bool(args.get("confirm", False))
    _candidate_guard("stage_draft", read_only, confirm, allow_candidates)
    items: list[tuple[str, dict[str, Any]]] = []
    for idx, item in enumerate(args["entries"]):
        if not isinstance(item, dict):
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}] 必须是对象")
        kind, entry = item.get("kind"), item.get("entry")
        if kind not in _PROPOSAL_KIND_TO_ENTRIES:
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}].kind 取值非法: {kind!r}")
        if not isinstance(entry, dict) or not entry:
            raise JsonRpcError(INVALID_PARAMS, f"entries[{idx}].entry 必须是非空对象")
        items.append((str(kind), entry))
    try:
        out = extract_service.propose_patches(
            root,
            args["slug"],
            args["node_id"],
            _candidate_raw(items),
            origin=_origin_of(client),
            dry_run=not confirm,
        )
    except extract_service.ExtractError as exc:
        raise JsonRpcError(INVALID_PARAMS, str(exc)) from None
    return {"channel": "stage_draft", "requires_confirm": True, **out}


_HANDLERS = {
    "search_materials": _handle_search_materials,
    "read_material": _handle_read_material,
    "get_voice_profile": _handle_get_voice_profile,
    "list_articles": _handle_list_articles,
    "read_article": _handle_read_article,
    "run_editorial_check": _handle_run_editorial_check,
    "generate_image": _handle_generate_image,
    "export_pack": _handle_export_pack,
    "book_list": _handle_book_list,
    "book_tree": _handle_book_tree,
    "book_read_node": _handle_book_read_node,
    "book_context": _handle_book_context,
    "codex_query": _handle_codex_query,
    "hooks_list": _handle_hooks_list,
    "propose_state": _handle_propose_state,
    "stage_draft": _handle_stage_draft,
    **DECONSTRUCT_HANDLERS,  # P1-3：deconstruct_list / deconstruct_tree_query（L0 只读）
}


def call_tool(
    tool_name: str,
    arguments: Any,
    *,
    root: Path,
    read_only: bool = False,
    allow_candidates: bool = False,
    client: str = "unknown",
) -> dict[str, Any]:
    """校验参数并分派执行指定 MCP Tool。

    `allow_candidates`（CLI `--allow-candidates`，默认关）与 `client`（MCP
    `initialize.clientInfo.name`，进 `origin` 审计标记）只对 A/B 档候选工具
    生效（`propose_state` / `stage_draft`）。
    """
    validated = validate_tool_args(tool_name, arguments)
    handler = _HANDLERS[tool_name]
    if tool_name in _CANDIDATE_TOOLS:
        return handler(validated, root, read_only, allow_candidates=allow_candidates, client=client)
    return handler(validated, root, read_only)


__all__ = [
    "TOOL_DEFINITIONS",
    "call_tool",
    "validate_tool_args",
]
