"""Studio HTTP 服务器装配（R2 自 studio.py 搬迁；M1 前端多文件化加 /assets/* 静态面）。

  - _make_handler：closure 持有 _StudioContext 的 BaseHTTPRequestHandler
    （方法表仅 GET/POST，其余 405；错误统一 JSON，不吐 HTML traceback）
  - GET / 与 GET /assets/* 为 server 层特判（静态文件非 API 面；后者 ETag
    304 需读 If-None-Match 请求头），GET /media/<rel> 同为 server 层只读
    旁路（B3 多媒体：视频/封面字节流，双域白名单门在 assets 层），其余
    GET 走 _GET_ROUTES 分派
  - 静态文本面（js/css/html）按 Accept-Encoding 协商 gzip（问题 12，见 assets._maybe_gzip）
  - make_server：ThreadingHTTPServer 装配（只绑 127.0.0.1，port=0 系统分配）
公开入口 make_server 由包 __init__ re-export（签名不变）。
"""
from __future__ import annotations

import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from ..infra import capture_auth
from ..infra.events import default_bus
from . import capture_actions
from .actions import _ACTION_ROUTES
from .assets import (
    _maybe_gzip,
    _media_static_response,
    _read_ui_html,
    _studio_asset_response,
)
from .plugin_actions import (  # 三态裁决动态 POST（AI-1 批）+ 节点重生成（AI-3 批）
    resolve_adjudicate_post,
    run_adjudicate,
    run_regenerate,
)
from .routing import _GET_ROUTES, _SSE_GET_ROUTES, _get_response
from .security import (
    _HTML_CTYPE,
    _HttpError,
    _JSON_CTYPE,
    _SECRET_RE,
    _SECRET_TOKEN_MASK,
    _SECRET_TOKEN_RE,
    _StudioContext,
    _error_payload,
    _json_bytes,
    _mask_paths,
    _require_confirm,
    _sanitize_error,
)

# 二进制旁路 POST 路由（第二十一期 F59）：body 为原始字节流非 JSON dict，
# confirm 走 query `?confirm=1` 特判（契约 §1.2 的形式修订——同文案同语义），
# 不经 _ACTION_ROUTES 的 JSON 动作分派；路由面锁（test_architecture
# CONTRACT_POST_EXACT）与 _ACTION_ROUTES 取并集对拍。
# Wave E E-S2（2026-12-10）：纳入 /api/localbook/upload（64 KiB 流式落盘）与
# /api/capture/media（≤8 MiB 走既有上传链）——分派见 _handle_binary_upload。
_BINARY_POST_ROUTES = frozenset(
    {"/api/materials/upload", "/api/localbook/upload", "/api/capture/media"}
)

# B2 SSE 连接治理常量（正典=musespiral-AB演进-02 §2.4）
_SSE_CTYPE = "text/event-stream; charset=utf-8"
MAX_SSE_CLIENTS = 16
SSE_HEARTBEAT_SECONDS = 15.0
_SSE_ACTIVE_LOCK = threading.Lock()
_SSE_ACTIVE_COUNT = 0


def _sanitize_sse_text(text: str, root: Path | None) -> str:
    """SSE 载荷字符串脱敏：打码密钥与 root 外路径（不截断正常 JSON 内容）。"""
    out = _SECRET_RE.sub(r"\1=***", text)
    out = _SECRET_TOKEN_RE.sub(_SECRET_TOKEN_MASK, out)
    return _mask_paths(out, root)


def _sanitize_sse_value(val: Any, root: Path | None) -> Any:
    if isinstance(val, str):
        return _sanitize_sse_text(val, root)
    if isinstance(val, dict):
        return {k: _sanitize_sse_value(v, root) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_sse_value(v, root) for v in val]
    return val


def _parse_last_event_id(raw: str | None) -> int | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        val = int(text)
    except ValueError:
        return None
    return val if val >= 0 else None


def _parse_topics(query: dict[str, list[str]]) -> frozenset[str] | None:
    raw_list = query.get("topics") or []
    parts: list[str] = []
    for item in raw_list:
        for tok in item.split(","):
            tok = tok.strip()
            if tok:
                parts.append(tok)
    return frozenset(parts) if parts else None


_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def _extract_hostname(host_value: str) -> str:
    """从 Host 或 netloc 提取小写主机名（去掉端口与 IPv6 方括号）。"""
    raw = host_value.strip().lower()
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end > 1 else ""
    if ":" in raw:
        return raw.rsplit(":", 1)[0]
    return raw


def _check_local_post_guard(headers: Any) -> None:
    """本地 POST 守卫（ENG-04）：防 DNS Rebinding（Host）与跨站 CSRF（Origin）。

    - Host 若存在，主机名须为 loopback（127.0.0.1 / localhost / ::1），否则 403。
    - Origin 若存在，须与 `http://<Host>` 同源或为 loopback 同协议来源，否则 403。
    - 无 Origin（同源脚本/CLI/urllib 单测）放行。
    """
    if not hasattr(headers, "get"):
        return
    host = (headers.get("Host") or "").strip()
    if host and _extract_hostname(host) not in _LOOPBACK_HOSTS:
        raise _HttpError(403, f"拒绝非本机 Host 的 POST 请求: {host}")
    origin = (headers.get("Origin") or "").strip()
    if not origin:
        return
    parsed = urlparse(origin)
    orig_host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or orig_host not in _LOOPBACK_HOSTS:
        raise _HttpError(403, f"拒绝跨站 Origin 的 POST 请求: {origin}")
    if host and origin.rstrip("/").lower() != f"http://{host}".lower():
        # 允许同为 loopback 主机且端口一致（如 localhost:PORT vs 127.0.0.1:PORT）
        host_port = host.rsplit(":", 1)[1] if ":" in host and not host.endswith("]") else ""
        orig_port = str(parsed.port) if parsed.port else ""
        if host_port != orig_port:
            raise _HttpError(403, f"拒绝跨端口 Origin 的 POST 请求: {origin}")


def _make_handler(ctx: _StudioContext, *, lan_drop: bool = False) -> type[BaseHTTPRequestHandler]:
    """构造 Studio Handler（closure 持有上下文，与 preview._make_handler 同风格）。

    `lan_drop=True`（窄门 `make_lan_drop_server`）走 `_handle_lan_drop` 白名单：
    仅挂载移动端静态面与 6 条捕获数据面，其余路径（含 `/api/settings`、
    `/api/capture/config`）一律 404，并强制 Bearer + CORS 白名单 + 限流。
    """
    # 限流桶随 Handler 类创建（每台服务器独立实例——窄门与主站互不干扰，
    # 各测试起各自的服务器也不会跨用例串桶）。
    general_limit = capture_auth.CaptureRateLimiter(capture_auth.RATE_LIMIT_PER_MINUTE)
    pair_limit = capture_auth.CaptureRateLimiter(capture_auth.PAIR_RATE_LIMIT_PER_MINUTE)

    class Handler(BaseHTTPRequestHandler):
        server_version = "musespiral-studio"
        _lan_drop = lan_drop
        _cors_origin: str | None = None  # 每请求重置（keep-alive 连接复用实例）

        # ---- 方法表：仅 GET/POST，其余一律 405（§15.3）----

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
            self._handle("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._handle("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._method_not_allowed()

        def do_DELETE(self) -> None:  # noqa: N802
            self._method_not_allowed()

        def do_PATCH(self) -> None:  # noqa: N802
            self._method_not_allowed()

        def do_OPTIONS(self) -> None:  # noqa: N802
            # 仅捕获面开放 OPTIONS 预检（严格 CORS 白名单，绝不 `*`，§二 D-8）；
            # 其余路径维持 405 语义不变。
            self._cors_origin = None
            path = urlparse(self.path).path
            if capture_actions.is_capture_path(path):
                try:
                    self._send(
                        204,
                        "text/plain; charset=utf-8",
                        b"",
                        capture_actions.preflight_headers(self.headers),
                    )
                except _HttpError as err:
                    self._send_json(err.code, _error_payload(err, ctx.root))
                return
            self._method_not_allowed()

        def do_HEAD(self) -> None:  # noqa: N802
            self._method_not_allowed()

        def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
            """stdlib 对未声明方法（TRACE/CONNECT 等）走 501 —— 统一转 405 JSON。"""
            if int(code) == 501:
                self._send_json(405, {"ok": False, "error": "方法不允许（仅 GET/POST）"})
                return
            super().send_error(code, message, explain)

        # ---- 分派 ----

        def _handle(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query, keep_blank_values=True)
            self._cors_origin = None
            try:
                if self._lan_drop:
                    self._handle_lan_drop(method, path, query)
                    return
                if capture_actions.is_capture_path(path):
                    # 捕获面 CORS 门（未登记 Origin → 403）；回显头由 _send 统一补。
                    if method == "POST":
                        host = (self.headers.get("Host") or "").strip() if hasattr(self.headers, "get") else ""
                        if host and _extract_hostname(host) not in _LOOPBACK_HOSTS:
                            raise _HttpError(403, f"拒绝非本机 Host 的 POST 请求: {host}")
                    self._cors_origin = capture_actions.cors_origin(self.headers)
                elif method == "POST":
                    _check_local_post_guard(self.headers)
                if path == "/":
                    if method != "GET":
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    ui = _read_ui_html()
                    if ui is None:
                        raise _HttpError(404, "studio/ui.html 缺失（集成阶段 package-data 接线）")
                    body, headers = _maybe_gzip(
                        _HTML_CTYPE, ui, self.headers.get("Accept-Encoding")
                    )
                    self._send(200, _HTML_CTYPE, body, headers)
                    return
                if path.startswith("/assets/") and len(path) > len("/assets/"):
                    # M1 前端多文件化（2026-11-18）：壳的 assets/core.js|css
                    # 静态面——与 `/` 同为 server 层特判（静态文件非 API 面，
                    # 且 ETag 304 需读请求头 If-None-Match，不经 _get_response
                    # 的 (ctx,path,query) 签名）。安全四门见 _studio_asset_response。
                    if method != "GET":
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    status, ctype, body, extra = _studio_asset_response(
                        path[len("/assets/") :], self.headers.get("If-None-Match")
                    )
                    if status == 200:  # 304 空体不压缩
                        body, extra = _maybe_gzip(
                            ctype, body, self.headers.get("Accept-Encoding"), extra
                        )
                    self._send(status, ctype, body, extra)
                    return
                if path.startswith("/media/") and len(path) > len("/media/"):
                    # B3 多媒体（2026-11-26）：/media/<rel> 只读旁路——视频预览
                    # （抽屉 <video>、文章 iframe 的 :::video 块）与素材封面消费
                    # 面。与 /assets/* 同为 server 层特判（非 API 面、不进
                    # _GET_ROUTES 契约锁）；此处 percent-解码（文章目录可含
                    # CJK 文件名），三道门（双域边界/白名单/存在性）在
                    # assets._media_static_response；字节流分块写出（视频 GB 级
                    # 不整读进内存）。
                    if method != "GET":
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    status, ctype, src = _media_static_response(
                        ctx, unquote(path[len("/media/") :])
                    )
                    self._send_stream(status, ctype, src)
                    return
                # Wave E E-S2（2026-12-10）：移动端静态面特判——GET /m、
                # /manifest.webmanifest、/sw.js（主站与窄门共用；产物由 E-S3
                # 落 musespiral/studio/mobile.html 与 assets/mobile.*）。非静态
                # 路径 static_face 回 None；缺文件回 404（同 /assets/* 先例）。
                if method == "GET":
                    face = capture_actions.static_face(path)
                    if face is not None:
                        self._send(face[0], face[1], face[2])
                        return
                # 三态裁决（AI-1 批 2026-11-21，契约 §3.19 修订 3）+ 节点重
                # 生成（AI-3 批 2026-11-21）：动态段 POST（/api/pipelines/
                # runs/<run_id>/adopt|discard|regenerate）先于 GET 面判定
                # ——该路径族在 _RouteSet 前缀覆盖内，不先分流会被下方
                # 「GET 路径非 GET 即 405」语义吃掉（/api/discover/star
                # 双态先例的动态版）；confirm 闸门与 JSON body 走通用层
                # 同款。regenerate 是长动作（ks/aw 是 AI 节点）→ 提交 job
                # 返 {job_id}（前端轮询 jobs 面），与 adopt/discard 的同步
                # 翻态分流。
                if method == "POST":
                    hit = resolve_adjudicate_post(path)
                    if hit is not None:
                        action, rid = hit
                        data = self._read_json()
                        _require_confirm(data)
                        if action == "regenerate":
                            self._send_json(200, run_regenerate(ctx, data, rid))
                        else:
                            self._send_json(200, run_adjudicate(ctx, data, rid, action))
                        return
                if path in _SSE_GET_ROUTES:
                    if method != "GET":
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    self._handle_sse(ctx, query)
                    return
                if path in _GET_ROUTES:
                    # 档A /api/discover/star 为 GET/POST 双态路径：方法不符时
                    # 让落到下方动作分支（其余 GET 路径维持 405 语义不变）
                    if method != "GET" and path not in _ACTION_ROUTES:
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    if method == "GET":
                        result = _get_response(ctx, path, query)
                        extra = result[3] if len(result) > 3 else ()
                        self._send(result[0], result[1], result[2], extra)
                        return
                if path in _BINARY_POST_ROUTES:
                    # F59 二进制旁路：upload 的 body 是原始字节流（唯一动
                    # server 分派的点，正典 §三）——confirm query 特判
                    if method != "POST":
                        raise _HttpError(405, "方法不允许（仅 GET/POST）")
                    self._send_json(200, self._handle_binary_upload(ctx, path, query))
                    return
                if path in _ACTION_ROUTES:
                    if method != "POST":
                        raise _HttpError(405, "方法不允许（动作接口仅 POST）")
                    # 捕获面（/api/capture/*）JSON 体硬限 512 KiB：未读 body 即
                    # 413（§二 D-8）；其余动作面不设本层门。
                    data = self._read_json(capture_actions.json_body_limit(path))
                    _require_confirm(data)
                    self._send_json(200, _ACTION_ROUTES[path](ctx, data))
                    return
                raise _HttpError(404, f"未知路由: {path}")
            except _HttpError as err:
                self._send_json(err.code, _error_payload(err, ctx.root))
            except Exception as err:  # 兜底：JSON 可读错误，不吐 HTML traceback
                self._send_json(500, _error_payload(err, ctx.root))

        # ---- 捕获窄门（Wave E E-S2，--lan-drop 独立端口）----

        def _handle_lan_drop(
            self, method: str, path: str, query: dict[str, list[str]]
        ) -> None:
            """窄门白名单分派：仅移动端静态面 + 6 条捕获数据面，其余一律 404。

            与主站的差别：① 数据面强制 `Authorization: Bearer ms_cap_…`（401）；
            ② 恶意 Origin → 403；③ 限流（通用 60 req/min、配对 5 req/min，附
            `Retry-After`）；④ `/api/settings`、`/api/capture/config` 等非白名单
            路径恒 404（config 仅本机回环可见）。
            """
            self._cors_origin = capture_actions.cors_origin(self.headers)
            if method == "GET":
                face = capture_actions.static_face(path)
                if face is not None:
                    self._send(face[0], face[1], face[2])
                    return
                if path == "/api/capture/ping":
                    if not self._lan_drop_guard(general_limit):
                        return
                    self._send_json(200, capture_actions.ping_payload())
                    return
                if path == "/api/mobile/recent":
                    if not self._lan_drop_guard(general_limit):
                        return
                    self._send_json(200, capture_actions.recent_payload(query))
                    return
                raise _HttpError(404, f"窄门未挂载该路由: {path}")
            if method == "POST":
                if path == "/api/capture/pair":
                    if not self._lan_drop_guard(pair_limit, bearer=False):
                        return
                    data = self._read_json(capture_actions.JSON_BODY_MAX_BYTES)
                    _require_confirm(data)
                    self._send_json(200, capture_actions.pair_action(ctx, data))
                    return
                if path in ("/api/capture/item", "/api/capture/media", "/api/localbook/upload"):
                    if not self._lan_drop_guard(general_limit):
                        return
                    if path == "/api/capture/item":
                        data = self._read_json(capture_actions.JSON_BODY_MAX_BYTES)
                        _require_confirm(data)
                        self._send_json(200, capture_actions.item_action(ctx, data))
                    elif path == "/api/capture/media":
                        self._send_json(
                            200, capture_actions.media_action(ctx, query, self.headers, self.rfile)
                        )
                    else:
                        self._send_json(
                            200, capture_actions.upload_action(ctx, query, self.headers, self.rfile)
                        )
                    return
                raise _HttpError(404, f"窄门未挂载该路由: {path}")
            raise _HttpError(405, "方法不允许（仅 GET/POST/OPTIONS）")

        def _lan_drop_guard(
            self, limiter: capture_auth.CaptureRateLimiter, *, bearer: bool = True
        ) -> bool:
            """窄门数据面令牌 + 限流：已自送 429 时返回 False（调用方直接 return）。

            `bearer=False` 用于配对面（一次性配对码鉴权，不带 Bearer）。
            """
            if bearer:
                capture_actions.require_bearer(self.headers)
            key = self.client_address[0]
            if limiter.allow(key):
                return True
            self._send(
                429,
                _JSON_CTYPE,
                _json_bytes({"ok": False, "error": "请求过于频繁"}),
                (("Retry-After", str(max(1, limiter.retry_after(key)))),),
            )
            return False

        # ---- SSE 实时推送（B2，正典 §2.4）----

        def _handle_sse(self, ctx: _StudioContext, query: dict[str, list[str]]) -> None:
            """GET /api/events：Server-Sent Events 长连接流（严禁 gzip）。"""
            global _SSE_ACTIVE_COUNT
            with _SSE_ACTIVE_LOCK:
                if _SSE_ACTIVE_COUNT >= MAX_SSE_CLIENTS:
                    self._send(
                        503,
                        _JSON_CTYPE,
                        _json_bytes({"ok": False, "error": "实时连接数已达上限，请降级轮询"}),
                        (("Retry-After", "5"),),
                    )
                    return
                _SSE_ACTIVE_COUNT += 1

            raw_last_id = self.headers.get("Last-Event-ID")
            if not raw_last_id:
                raw_last_id = (query.get("last_event_id") or [""])[-1]
            last_event_id = _parse_last_event_id(raw_last_id)
            topics = _parse_topics(query)
            bus = default_bus()
            sub = bus.subscribe(topics=topics, last_event_id=last_event_id)
            try:
                self.send_response(200)
                self.send_header("Content-Type", _SSE_CTYPE)
                self.send_header("Cache-Control", "no-cache, no-transform")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                self.wfile.write(b"retry: 3000\n\n")
                self.wfile.flush()
                while True:
                    try:
                        event = sub.queue.get(timeout=SSE_HEARTBEAT_SECONDS)
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    if event is None:
                        break
                    safe_data = _sanitize_sse_value(event.data, ctx.root)
                    payload = json.dumps(safe_data, ensure_ascii=False, default=str)
                    frame = (
                        f"id: {event.id}\nevent: {event.type}\ndata: {payload}\n\n"
                    ).encode("utf-8")
                    self.wfile.write(frame)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass  # 客户端主动断开不影响服务端
            finally:
                bus.unsubscribe(sub)
                with _SSE_ACTIVE_LOCK:
                    _SSE_ACTIVE_COUNT = max(0, _SSE_ACTIVE_COUNT - 1)

        # ---- 请求体 ----

        def _handle_binary_upload(
            self, ctx: _StudioContext, path: str, query: dict[str, list[str]]
        ) -> dict:
            """二进制旁路 POST 分派（body 为原始字节流，非 JSON dict）。

            `/api/materials/upload`（F59，≤8 MiB 整读进内存）、
            `/api/capture/media`（Wave E，≤8 MiB，复用同上传链）、
            `/api/localbook/upload`（Wave E，≤64 MiB，**64 KiB 流式落盘**——
            修整包读入内存的 OOM 面）三分支；confirm 闸门与体量门在各分支内
            （`?confirm=1` 严格等于；超限未读 body 即拒）。
            """
            if path == "/api/capture/media":
                return capture_actions.media_action(ctx, query, self.headers, self.rfile)
            if path == "/api/localbook/upload":
                return capture_actions.upload_action(ctx, query, self.headers, self.rfile)
            from ..infra import media_store
            from ..services import materials_service

            if query.get("confirm") != ["1"]:
                raise _HttpError(400, "动作接口必须带 confirm:true（人审闸门：缺省拒绝执行）")
            length = self.headers.get("Content-Length")
            if not length:
                raise _HttpError(400, "请求体为空（上传接口需二进制 body）")
            try:
                size = int(length)
            except ValueError:
                raise _HttpError(400, "Content-Length 非法") from None
            if size <= 0:
                raise _HttpError(400, "请求体为空（上传接口需二进制 body）")
            if size > media_store.MAX_UPLOAD_BYTES:
                raise _HttpError(
                    400, "文件超过 8MiB 单文件上限（Content-Length 预检未读 body 即拒）"
                )
            data = self.rfile.read(size)
            name = (query.get("name") or [""])[-1]
            license_ = (query.get("license") or [""])[-1] or "UNKNOWN"
            note = (query.get("note") or [""])[-1]
            try:
                result = materials_service.add_uploaded(
                    data, name=name, license=license_, note=note
                )
            except ValueError as err:
                raise _HttpError(400, _sanitize_error(err, ctx.root)) from None
            return {"ok": True, **result}

        def _read_json(self, max_bytes: int | None = None) -> dict[str, Any]:
            """读 JSON 对象请求体（缺失/非法/非对象一律 400）。

            `max_bytes` 非空时先查 Content-Length：超限 **未读 body 即 413**
            （Wave E 捕获面 512 KiB 门，§二 D-8）。
            """
            length = self.headers.get("Content-Length")
            if not length:
                raise _HttpError(400, "请求体为空（动作接口需 JSON body）")
            try:
                size = int(length)
            except ValueError:
                raise _HttpError(400, "Content-Length 非法") from None
            if size <= 0:
                raise _HttpError(400, "请求体为空（动作接口需 JSON body）")
            if max_bytes is not None and size > max_bytes:
                raise _HttpError(413, "请求体超过上限（未读 body 即拒）")
            raw = self.rfile.read(size)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise _HttpError(400, "请求体不是合法 JSON") from None
            if not isinstance(data, dict):
                raise _HttpError(400, "请求体必须是 JSON 对象")
            return data

        # ---- 响应 ----

        def _send(
            self,
            code: int,
            ctype: str,
            body: bytes,
            extra_headers: tuple[tuple[str, str], ...] = (),
        ) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for key, value in extra_headers:  # F60 素材文件服务：immutable 缓存头等
                self.send_header(key, value)
            if self._cors_origin:  # 捕获面命中白名单的 Origin 回显（绝不 `*`）
                self.send_header("Access-Control-Allow-Origin", self._cors_origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # 客户端提前断开不影响服务端

        # B3 /media/ 专用：分块流式写文件（视频 GB 级不整读进内存；客户端
        # 提前断开/取消 seek 会反复断连——BrokenPipe 静默同 _send 判例）。
        def _send_stream(self, code: int, ctype: str, src: Path) -> None:
            try:
                size = src.stat().st_size
            except OSError:
                raise _HttpError(404, f"媒体读取失败: {src.name}") from None
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with src.open("rb") as fh:
                    while True:
                        chunk = fh.read(1024 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # 客户端提前断开不影响服务端

        def _send_json(self, code: int, obj: Any) -> None:
            self._send(code, _JSON_CTYPE, _json_bytes(obj))

        def _method_not_allowed(self) -> None:
            self._send_json(405, {"ok": False, "error": "方法不允许（仅 GET/POST）"})

        def log_message(self, *args: Any) -> None:
            pass  # 本地工具：不刷访问日志

    return Handler


class StudioHTTPServer(ThreadingHTTPServer):
    """Studio HTTP 服务器：守护线程 + 关闭时唤醒全部 SSE 订阅者防死锁。"""

    daemon_threads = True

    def shutdown(self) -> None:
        default_bus().close_all()
        super().shutdown()

    def server_close(self) -> None:
        default_bus().close_all()
        super().server_close()


def make_server(root: str | Path, port: int = 0, db: str | Path | None = None) -> ThreadingHTTPServer:
    """构造 Studio HTTP 服务器（未启动，调用方 serve_forever/线程自起）。

    绑定 127.0.0.1（§15.3 仅回环）；port=0 由系统分配（CLI 与测试共用）。
    root 为工作目录 —— 文章扫描/动作产物/日志/全部相对路径解析的边界。
    db 供集成阶段预留（§15.2 契约当前无 DB 端点），当前不消费。
    """
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"工作目录不存在: {root_path}")
    ctx = _StudioContext(root=root_path, db=db)
    return StudioHTTPServer(("127.0.0.1", port), _make_handler(ctx))


def make_lan_drop_server(
    ctx: _StudioContext, host: str, port: int
) -> ThreadingHTTPServer:
    """构造捕获窄门服务器（独立 ThreadingHTTPServer；未启动，调用方线程自起）。

    Wave E E-S2（2026-12-10，设计 §二 D-2 / §3.1 L4）：显式 opt-in 的局域网
    监听——绑定 `--lan-drop <HOST:PORT>`（`0.0.0.0` / Tailscale IP），仅挂载
    移动端静态面与 6 条捕获数据面（白名单见 `Handler._handle_lan_drop`），
    其余路径（含 `/api/settings`、`/api/capture/config`）一律 404，并强制
    Bearer + CORS 白名单 + 限流。与主站 `127.0.0.1:8766` 同进程共享模块级
    线程锁（localbook/capture 写入锁），主站绑定/免密体验零改动。
    """
    return StudioHTTPServer((host, port), _make_handler(ctx, lan_drop=True))
