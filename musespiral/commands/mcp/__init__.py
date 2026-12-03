"""musespiral MCP 本地工作台枢纽（Tier B-1 B3）。"""
from __future__ import annotations

from .cli_cmd import mcp, serve
from .protocol import PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS
from .resources import RESOURCE_TEMPLATES, STATIC_RESOURCES
from .server import McpStdioServer
from .tools import TOOL_DEFINITIONS

__all__ = [
    "McpStdioServer",
    "PROTOCOL_VERSION",
    "RESOURCE_TEMPLATES",
    "STATIC_RESOURCES",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "TOOL_DEFINITIONS",
    "mcp",
    "serve",
]
