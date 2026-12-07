"""MCP stdio JSON-RPC 2.0 生命周期调度器（Tier B-1 B3）。

无业务状态（Q1）：所有 `tools/call` 与 `resources/read` 直读 `services/` 权威数据面。
取消守卫（Q2）：记录客户端 `notifications/cancelled` 传入的 `requestId`，跳过已取消请求响应。
落盘优雅退出（Q4）：捕获 EOF / SIGINT / SIGTERM，等待当前在途请求完成后退出。
"""
from __future__ import annotations

import json
import signal
from pathlib import Path
from typing import Any, TextIO

from ... import __version__
from .protocol import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    JSONRPC_VERSION,
    METHOD_NOT_FOUND,
    JsonRpcError,
    StdioTransport,
    make_error,
    make_result,
    negotiate_protocol_version,
    sanitize_error,
)
from .resources import RESOURCE_TEMPLATES, STATIC_RESOURCES, read_resource
from .tools import TOOL_DEFINITIONS, call_tool


class McpStdioServer:
    """纯 Python MCP `stdio` JSON-RPC 2.0 服务端。"""

    def __init__(
        self,
        root: Path | str,
        *,
        read_only: bool = False,
        allow_candidates: bool = False,
        in_stream: TextIO | None = None,
        out_stream: TextIO | None = None,
    ) -> None:
        self.root: Path = Path(root).expanduser().resolve()
        self.read_only: bool = bool(read_only)
        self.allow_candidates: bool = bool(allow_candidates)
        self.client_name: str = "unknown"
        self.transport = StdioTransport(in_stream=in_stream, out_stream=out_stream)
        self._initialized: bool = False
        self._stopping: bool = False
        self._cancelled_ids: set[Any] = set()

    def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        client_ver = params.get("protocolVersion") if isinstance(params, dict) else None
        negotiated = negotiate_protocol_version(
            client_ver if isinstance(client_ver, str) else None
        )
        client_info = params.get("clientInfo") if isinstance(params, dict) else None
        if isinstance(client_info, dict):
            name = client_info.get("name")
            if isinstance(name, str) and name.strip():
                self.client_name = name.strip()  # 进 origin 审计标记（mcp:<client>）
        self._initialized = True
        return {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
            },
            "serverInfo": {
                "name": "musespiral",
                "version": __version__,
            },
        }

    def _handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise JsonRpcError(INVALID_PARAMS, "params 必须是 JSON 对象")
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            raise JsonRpcError(INVALID_PARAMS, "缺少有效的工具名 name")
        arguments = params.get("arguments", {})
        try:
            data = call_tool(
                name,
                arguments,
                root=self.root,
                read_only=self.read_only,
                allow_candidates=self.allow_candidates,
                client=self.client_name,
            )
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(data, ensure_ascii=False, default=str),
                    }
                ],
                "isError": False,
            }
        except JsonRpcError:
            raise
        except Exception as exc:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": sanitize_error(exc, self.root),
                    }
                ],
                "isError": True,
            }

    def _handle_resources_read(self, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise JsonRpcError(INVALID_PARAMS, "params 必须是 JSON 对象")
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            raise JsonRpcError(INVALID_PARAMS, "缺少有效的资源 uri")
        return read_resource(uri, self.root, read_only=self.read_only)

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """分发单条 JSON-RPC 2.0 消息；通知返回 None，请求返回响应字典。"""
        has_id = "id" in msg
        req_id = msg.get("id")

        if msg.get("jsonrpc") != JSONRPC_VERSION:
            if not has_id:
                return None
            return make_error(req_id, INVALID_REQUEST, "Invalid Request: jsonrpc must be '2.0'")

        method = msg.get("method")
        if not isinstance(method, str) or not method:
            if not has_id:
                return None
            return make_error(req_id, INVALID_REQUEST, "Invalid Request: missing method")

        params = msg.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if not has_id:
                return None
            return make_error(req_id, INVALID_PARAMS, "Invalid params: expected JSON object")

        # 通知（无 id）：不回发响应
        if not has_id:
            if method == "notifications/cancelled":
                cancelled_id = params.get("requestId")
                if cancelled_id is not None:
                    self._cancelled_ids.add(cancelled_id)
            return None

        if req_id in self._cancelled_ids:
            self._cancelled_ids.discard(req_id)
            return None

        try:
            if method == "initialize":
                result = self._handle_initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFINITIONS}
            elif method == "tools/call":
                result = self._handle_tools_call(params)
            elif method == "resources/list":
                result = {"resources": STATIC_RESOURCES}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": RESOURCE_TEMPLATES}
            elif method == "resources/read":
                result = self._handle_resources_read(params)
            else:
                raise JsonRpcError(METHOD_NOT_FOUND, f"Method not found: {method}")
        except JsonRpcError as exc:
            return make_error(req_id, exc.code, sanitize_error(exc.message, self.root), exc.data)
        except Exception as exc:
            return make_error(req_id, INTERNAL_ERROR, sanitize_error(exc, self.root))

        if req_id in self._cancelled_ids:
            self._cancelled_ids.discard(req_id)
            return None
        return make_result(req_id, result)

    def _request_stop(self, _signum: int, _frame: Any) -> None:
        self._stopping = True

    def run(self) -> None:
        """启动 stdio NDJSON 事件循环，全程保护 stdout 零污染。"""
        prev_sigint = None
        prev_sigterm = None
        try:
            prev_sigint = signal.signal(signal.SIGINT, self._request_stop)
            prev_sigterm = signal.signal(signal.SIGTERM, self._request_stop)
        except (ValueError, OSError):
            # 非主线程调用时（例如测试线程）无法注册信号处理器，安全跳过
            pass

        try:
            with self.transport.redirect_stdout_to_stderr():
                while not self._stopping:
                    try:
                        msg = self.transport.read_message()
                    except JsonRpcError as exc:
                        self.transport.write_message(
                            make_error(None, exc.code, sanitize_error(exc.message, self.root))
                        )
                        continue
                    if msg is None:
                        break
                    resp = self.handle_message(msg)
                    if resp is not None:
                        self.transport.write_message(resp)
        finally:
            if prev_sigint is not None:
                try:
                    signal.signal(signal.SIGINT, prev_sigint)
                except (ValueError, OSError):
                    pass
            if prev_sigterm is not None:
                try:
                    signal.signal(signal.SIGTERM, prev_sigterm)
                except (ValueError, OSError):
                    pass


__all__ = ["McpStdioServer"]
