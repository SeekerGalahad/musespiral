"""MCP 24 个 Tool 的薄分发器与参数校验（自 1,259 行拆分为按域子模块，Phase 5C-4 Slice 1）。

子模块分工：
  - `tools_content_defs.py` / `tools_content.py`：素材/文风/文章/编审 6 工具
  - `tools_export.py`：`generate_image` / `export_pack` 与日预算估算
  - `tools_book_defs.py` / `tools_book.py`：书稿只读 6 工具 + A/B 档候选写入 2 工具
  - `tools_deconstruct.py` / `tools_bible.py` / `tools_media.py`：拆书/Story Bible/多媒体 8 工具
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .protocol import INVALID_PARAMS, JsonRpcError
from .tools_bible import BIBLE_HANDLERS, BIBLE_TOOL_DEFINITIONS
from .tools_book import BOOK_HANDLERS, CANDIDATE_TOOLS
from .tools_book_defs import BOOK_TOOL_DEFINITIONS
from .tools_content import CONTENT_HANDLERS
from .tools_content_defs import CONTENT_TOOL_DEFINITIONS
from .tools_deconstruct import DECONSTRUCT_HANDLERS, DECONSTRUCT_TOOL_DEFINITIONS
from .tools_export import EXPORT_HANDLERS
from .tools_media import MEDIA_HANDLERS, MEDIA_TOOL_DEFINITIONS
from .tools_v12 import V12_HANDLERS, V12_TOOL_DEFINITIONS
from .tools_v13 import V13_HANDLERS, V13_TOOL_DEFINITIONS
from .tools_v14 import V14_HANDLERS, V14_TOOL_DEFINITIONS
from .tools_v15 import V15_HANDLERS, V15_TOOL_DEFINITIONS

TOOL_DEFINITIONS: list[dict[str, Any]] = (
    CONTENT_TOOL_DEFINITIONS
    + BOOK_TOOL_DEFINITIONS
    + DECONSTRUCT_TOOL_DEFINITIONS
    + BIBLE_TOOL_DEFINITIONS
    + MEDIA_TOOL_DEFINITIONS
    + V12_TOOL_DEFINITIONS
    + V13_TOOL_DEFINITIONS
    + V14_TOOL_DEFINITIONS
    + V15_TOOL_DEFINITIONS
)

_TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    t["name"]: t["inputSchema"] for t in TOOL_DEFINITIONS
}

_CANDIDATE_TOOLS = CANDIDATE_TOOLS

_HANDLERS = {
    **CONTENT_HANDLERS,
    **EXPORT_HANDLERS,
    **BOOK_HANDLERS,
    **DECONSTRUCT_HANDLERS,
    **BIBLE_HANDLERS,
    **MEDIA_HANDLERS,
    **V12_HANDLERS,
    **V13_HANDLERS,
    **V14_HANDLERS,
    **V15_HANDLERS,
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
