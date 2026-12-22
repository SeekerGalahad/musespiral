"""框架强管安全 HTTP 客户端（SafeHttpClient，L2，纯 stdlib）。

安全不变量：
- 严格主机白名单：loopback_only（仅 127.0.0.1）或 loopback_or_tailscale（loopback + 100.64.0.0/10）
- 禁止 3xx 重定向跟随（防 SSRF 绕过）
- 禁止继承系统代理（ProxyHandler({}) 隔离回环/内网请求）
- 2 MiB 响应体硬上限 + 3.0s 超时 + 拼接后完整 URL 二次校验（AR-3）
- 网络/超时/超限一律灰灯降级返回 {"status": "down", "error": ...}
"""
from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .spec import SecurityPolicy, validate_relative_path
from .secrets import SecretResolver

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
DEFAULT_TIMEOUT = 3.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """拒绝一切 HTTP 3xx 重定向，防止绕过主机白名单。"""

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        raise urllib.error.HTTPError(
            req.full_url, code, f"Redirect blocked ({code}): {msg}", headers, fp
        )


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
    )


def is_allowed_bus_host(host: str, *, policy: SecurityPolicy = "loopback_or_tailscale") -> bool:
    h = host.strip().lower().strip("[]")
    if policy == "loopback_only":
        return h == "127.0.0.1"
    if h in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback or (isinstance(ip, ipaddress.IPv4Address) and ip in TAILSCALE_NET)
    except ValueError:
        return False


def validate_bus_base(base: str, *, policy: SecurityPolicy = "loopback_or_tailscale") -> str:
    """校验 HTTP Bus 基地址：scheme、无 userinfo、主机白名单。"""
    if not isinstance(base, str) or not base.strip():
        raise ValueError("HTTP Bus base 不能为空")
    raw = base.strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"HTTP Bus base 仅支持 http/https: {base!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"HTTP Bus base 不得包含用户凭据: {base!r}")
    host = parsed.hostname or ""
    if not host or not is_allowed_bus_host(host, policy=policy):
        raise ValueError(f"Disallowed HTTP Bus host: {raw!r}")
    return raw


class SafeHttpClient:
    """受控 HTTP JSON 客户端（由框架注入 ConnectorContext）。"""

    def __init__(
        self,
        *,
        policy: SecurityPolicy = "loopback_or_tailscale",
        timeout: float = DEFAULT_TIMEOUT,
        max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self.policy = policy
        self.timeout = min(max(float(timeout), 0.1), DEFAULT_TIMEOUT)
        self.max_bytes = max(1024, int(max_bytes))
        self._opener = _build_opener()

    def build_safe_url(self, base: str, path: str, query: str = "") -> str:
        """校验基地址与相对路径，并在拼接后二次复验完整 URL 主机（AR-3）。"""
        clean_base = validate_bus_base(base, policy=self.policy)
        clean_path = validate_relative_path(path, field_name="endpoint_path")
        full = f"{clean_base}{clean_path}"
        if query:
            full = f"{full}?{query.lstrip('?')}"
        # 二次复验完整 URL 主机与无 userinfo
        parsed = urllib.parse.urlparse(full)
        host = parsed.hostname or ""
        if parsed.username is not None or parsed.password is not None or not is_allowed_bus_host(
            host, policy=self.policy
        ):
            raise ValueError(f"Disallowed combined URL: {full!r}")
        return full

    def request_json(
        self,
        method: str,
        base: str,
        path: str,
        *,
        query: str = "",
        bearer_token: str = "",
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = self.build_safe_url(base, path, query=query)
        headers: dict[str, str] = {"Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        data: bytes | None = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw_bytes = resp.read(self.max_bytes + 1)
                if len(raw_bytes) > self.max_bytes:
                    return {"status": "down", "error": f"response exceeds {self.max_bytes} bytes"}
                raw = raw_bytes.decode("utf-8", errors="replace")
                return json.loads(raw) if raw else {"status": "ok"}
        except Exception as exc:
            err_msg = SecretResolver.redact(str(exc), bearer_token)
            return {"status": "down", "error": err_msg}
