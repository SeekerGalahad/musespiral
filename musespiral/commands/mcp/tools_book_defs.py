"""MCP 书稿域只读 6 工具与候选写入 2 工具的 JSON Schema 定义（自 mcp/tools.py 拆分）。"""
from __future__ import annotations

from typing import Any

BOOK_TOOL_DEFINITIONS: list[dict[str, Any]] = [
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
                "budget": {
                    "type": "integer",
                    "minimum": 200,
                    "maximum": 20000,
                    "description": "预算字数（缺省取书级配置）",
                },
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
]
