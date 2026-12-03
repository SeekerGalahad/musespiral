"""MCP stdio JSON-RPC 2.0 协议层、错误脱敏与 stdout 污染防护（Tier B-1 B3）。

严格零重外部依赖（仅 Python stdlib）：
  - 兼容 MCP `2024-11-05` 规范（客户端声明 `2025-03-26` 时向下协商至 `2024-11-05`）。
  - `StdioTransport.redirect_stdout_to_stderr()` 将进程全局 `sys.stdout` 重定向至
    `sys.stderr`，而协议帧独占启动时捕获的原始 `_proto_out` 句柄，彻底杜绝第三方库
    或底层 `print()` 污染 JSON-RPC NDJSON 流。
  - `sanitize_error()` 屏蔽凭证（`api_key=` / `sk-` / `ak-` / `Bearer`）并将 `root` 外
    绝对路径打码为 `<path>`。
"""
from __future__ import annotations

import json
import re
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, TextIO

PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2024-11-05", "2025-03-26")

JSONRPC_VERSION = "2.0"

# 标准 JSON-RPC 2.0 错误码
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_MAX_ERROR_CHARS = 300

_SECRET_KV_RE = re.compile(
    r"(?i)\b(access_token|appid|secret|api_key|token)=([^&\s'\"),]+)"
)
_SECRET_TOKEN_RE = re.compile(
    r"(?i)\b(?:sk|ak|rk)-[A-Za-z0-9_\-]{8,}"
    r"|(?i:\bBearer\s+)[A-Za-z0-9_\-.]{8,}"
)
_PATH_TOKEN_RE = re.compile(
    r"~/[\w.@+\-]+(?:[ \\][\w.@+\-]+)*(?:/[\w.@+\-]+(?:[ \\][\w.@+\-]+)*)*"
    r"|(?<![\w:/.~])/(?:[\w.@+\-]+(?:[ \\][\w.@+\-]+)*/)+[\w.@+\-]+(?:[ \\][\w.@+\-]+)*"
)


class JsonRpcError(Exception):
    """JSON-RPC 2.0 协议层错误（转为标准 error 响应对象）。"""

    def __init__(
        self,
        code: int,
        message: str,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def negotiate_protocol_version(client_version: str | None) -> str:
    """协商 MCP 协议版本：服务端实现 2024-11-05，兼容客户端声明 2025-03-26 向下协商。"""
    if client_version == PROTOCOL_VERSION:
        return PROTOCOL_VERSION
    return PROTOCOL_VERSION


def mask_paths(text: str, root: Path | None) -> str:
    """将错误文本中 `root` 外的绝对路径或 `~/` 路径打码为 `<path>`，root 内转为相对路径。"""
    if root is None:
        return _PATH_TOKEN_RE.sub("<path>", text)
    root_resolved = root.expanduser().resolve()

    def _sub(match: re.Match[str]) -> str:
        try:
            candidate = Path(match.group(0)).expanduser().resolve()
        except (OSError, ValueError):
            return "<path>"
        if candidate.is_relative_to(root_resolved):
            return candidate.relative_to(root_resolved).as_posix() or "."
        return "<path>"

    return _PATH_TOKEN_RE.sub(_sub, text)


def sanitize_error(err: BaseException | str, root: Path | None = None) -> str:
    """统一脱敏：屏蔽密钥与裸 token + 屏蔽 root 外绝对路径 + 长度截断。"""
    if isinstance(err, BaseException):
        text = str(err).strip() or err.__class__.__name__
    else:
        text = str(err).strip() or "unknown error"
    text = _SECRET_KV_RE.sub(r"\1=***", text)
    text = _SECRET_TOKEN_RE.sub("***", text)
    text = mask_paths(text, root)
    if len(text) > _MAX_ERROR_CHARS:
        text = text[:_MAX_ERROR_CHARS] + "…"
    return text


def make_result(req_id: Any, result: Any) -> dict[str, Any]:
    """构造 JSON-RPC 2.0 成功响应。"""
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": req_id,
        "result": result,
    }


def make_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    """构造 JSON-RPC 2.0 错误响应。"""
    err_obj: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err_obj["data"] = data
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": req_id,
        "error": err_obj,
    }


class StdioTransport:
    """基于 NDJSON 的 MCP stdio 传输层，内置 stdout 零污染守卫。"""

    def __init__(
        self,
        in_stream: TextIO | None = None,
        out_stream: TextIO | None = None,
    ) -> None:
        self._in: TextIO = in_stream if in_stream is not None else sys.stdin
        self._proto_out: TextIO = out_stream if out_stream is not None else sys.stdout
        self._write_lock = threading.Lock()

    @contextmanager
    def redirect_stdout_to_stderr(self) -> Iterator[None]:
        """将进程全局 `sys.stdout` 重定向至 `sys.stderr`，保护 `_proto_out` 零污染。"""
        saved = sys.stdout
        sys.stdout = sys.stderr
        try:
            yield
        finally:
            sys.stdout = saved

    def read_message(self) -> dict[str, Any] | None:
        """读取下一条 JSON-RPC NDJSON 消息；EOF 返回 None，非法 JSON 抛 JsonRpcError。"""
        while True:
            line = self._in.readline()
            if line == "":
                return None
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except ValueError as exc:
                raise JsonRpcError(PARSE_ERROR, f"Parse error: {exc}") from None
            if not isinstance(obj, dict):
                raise JsonRpcError(INVALID_REQUEST, "Invalid Request: message must be a JSON object")
            return obj

    def write_message(self, payload: dict[str, Any]) -> None:
        """线程安全写入单行 JSON-RPC 帧并立即 flush。"""
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        with self._write_lock:
            self._proto_out.write(line)
            self._proto_out.flush()


__all__ = [
    "INTERNAL_ERROR",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "JSONRPC_VERSION",
    "METHOD_NOT_FOUND",
    "PARSE_ERROR",
    "PROTOCOL_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "JsonRpcError",
    "StdioTransport",
    "make_error",
    "make_result",
    "mask_paths",
    "negotiate_protocol_version",
    "sanitize_error",
]
