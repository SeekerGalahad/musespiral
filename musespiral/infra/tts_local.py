"""本机 HTTP 语音合成（L1）。只收基本类型，不引用领域层。"""
from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

_MAX_AUDIO_BYTES = 20 * 1024 * 1024


class LocalTTSError(RuntimeError):
    """本机语音不可用或返回无法接受。消息不带响应正文。"""


def require_loopback_http_url(url: str) -> str:
    """只放行 http 且主机名恰好为 127.0.0.1 的地址。"""
    if not isinstance(url, str) or not url or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise LocalTTSError("本地语音只允许 http://127.0.0.1")
    parts = urllib.parse.urlparse(url)
    if (
        parts.scheme != "http"
        or parts.hostname != "127.0.0.1"
        or "@" in parts.netloc
        or parts.username is not None
        or parts.password is not None
    ):
        raise LocalTTSError("本地语音只允许 http://127.0.0.1")
    try:
        port = parts.port
    except ValueError as exc:
        raise LocalTTSError("本地语音端口无效") from exc
    if port is not None and not (1 <= port <= 65535):
        raise LocalTTSError("本地语音端口无效")
    return url


class _LoopbackRedirect(urllib.request.HTTPRedirectHandler):
    """跳转目标必须仍是 http://127.0.0.1。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        try:
            require_loopback_http_url(newurl)
        except LocalTTSError as exc:
            raise LocalTTSError("本地语音拒绝跳转到 127.0.0.1 以外") from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def synthesize_local_http(
    text: str,
    base_url: str,
    model: str,
    voice: str,
    timeout_s: int,
) -> bytes:
    """POST `{model, input, voice, response_format}`，返回原始字节。"""
    body = (text or "").strip()
    if not body:
        raise LocalTTSError("本地语音没有可朗读的文本")
    require_loopback_http_url(base_url)
    payload = json.dumps(
        {"model": model, "input": body, "voice": voice, "response_format": "mp3"},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        base_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LoopbackRedirect)
    try:
        with opener.open(request, timeout=timeout_s) as response:
            chunks: list[bytes] = []
            total = 0
            while True:
                part = response.read(65536)
                if not part:
                    break
                total += len(part)
                if total > _MAX_AUDIO_BYTES:
                    raise LocalTTSError("本地语音响应超过 20MiB")
                chunks.append(part)
            return b"".join(chunks)
    except LocalTTSError:
        raise
    except urllib.error.HTTPError as exc:
        raise LocalTTSError(f"本地语音 HTTP {exc.code}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise LocalTTSError(f"本地语音连不上：{exc.reason if hasattr(exc, 'reason') else exc}") from exc
