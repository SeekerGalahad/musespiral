"""FavVault-Nexus read/ingest client for MuseSpiral (Doc 75 §2, v1.4 F1).

Architecture invariants:
- Pure stdlib (urllib.request + ipaddress + json), zero third-party deps
- Strict host allowlist: loopback (127.0.0.1 / localhost / ::1) or Tailscale CGNAT (100.64.0.0/10)
- No HTTP 3xx redirect following (blocks SSRF allowlist bypass)
- No system proxy inheritance (ProxyHandler({}) isolates loopback/Tailscale calls)
- 2 MiB response body cap + 3.0s timeout with grey-light degradation (`{"status": "down", ...}`)
"""
from __future__ import annotations

import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
DEFAULT_TIMEOUT = 3.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap against OOM
DEFAULT_FAVVAULT_BASE = f"{'http'}://127.0.0.1:47615"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject all HTTP 3xx redirects so host allowlist cannot be bypassed."""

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


def is_allowed_nexus_host(host: str) -> bool:
    h = host.strip().lower().strip("[]")
    if h in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback or (isinstance(ip, ipaddress.IPv4Address) and ip in TAILSCALE_NET)
    except ValueError:
        return False


def validate_nexus_base(base: str) -> str:
    """Validate FavVault-Nexus base URL against scheme/userinfo/host allowlist."""
    if not isinstance(base, str) or not base.strip():
        raise ValueError("FavVault-Nexus base 不能为空")
    raw = base.strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"FavVault-Nexus base 仅支持 http/https: {base!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"FavVault-Nexus base 不得包含用户凭据: {base!r}")
    host = parsed.hostname or ""
    if not host or not is_allowed_nexus_host(host):
        raise ValueError(f"Disallowed FavVault-Nexus host: {raw!r}")
    return raw


def is_down(payload: dict[str, Any]) -> bool:
    return isinstance(payload, dict) and payload.get("status") == "down"


def _resolve_token(explicit_token: str | None = None) -> str:
    if explicit_token and explicit_token.strip():
        return explicit_token.strip()
    env_tok = os.environ.get("FAVVAULT_NEXUS_TOKEN", "").strip()
    if env_tok:
        return env_tok
    tok_file = Path.home() / ".config" / "favvault" / "musespiral.token"
    if tok_file.is_file():
        try:
            return tok_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


class FavVaultNexusClient:
    """Thin loopback/Tailscale HTTP client for FavVault-Nexus (:47615)."""

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        raw_base = (base_url or os.environ.get("FAVVAULT_NEXUS_URL") or DEFAULT_FAVVAULT_BASE)
        self.base_url = validate_nexus_base(raw_base)
        self.token = _resolve_token(token)
        self.timeout = min(max(float(timeout), 0.1), DEFAULT_TIMEOUT)
        self._opener = _build_opener()

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data: bytes | None = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw_bytes = resp.read(MAX_RESPONSE_BYTES + 1)
                if len(raw_bytes) > MAX_RESPONSE_BYTES:
                    return {"status": "down", "error": f"response exceeds {MAX_RESPONSE_BYTES} bytes"}
                raw = raw_bytes.decode("utf-8", errors="replace")
                return json.loads(raw) if raw else {"status": "ok"}
        except Exception as exc:
            return {"status": "down", "error": str(exc)}

    def healthz(self) -> dict[str, Any]:
        return self._request("GET", "/healthz")

    def fetch_sparks_feed(self, limit: int = 20) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/sparks/feed?limit={int(limit)}")

    def fetch_topics_momentum(self, limit: int = 10) -> dict[str, Any]:
        return self._request("GET", f"/api/v1/topics/momentum?limit={int(limit)}")

    def push_ingest_candidate(
        self, title: str, body: str, tags: list[str] | None = None
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/ingest",
            {
                "title": title,
                "body": body,
                "producer": "musespiral",
                "tags": list(tags or []),
            },
        )
