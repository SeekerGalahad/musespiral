"""MCP 内容/编审/生图/打包 8 个工具的 JSON Schema 定义（自 mcp/tools.py 拆分）。"""
from __future__ import annotations

from typing import Any

CONTENT_TOOL_DEFINITIONS: list[dict[str, Any]] = [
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
]
