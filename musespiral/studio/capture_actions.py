"""Studio 捕获窄门端点与流式上传（Wave E E-S2，L4，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1
L4 / §3.2 端点表 / §二 D-3/D-8。**零 LLM、零出网、零新数据库**：ping / config
（GET 只读 + POST 写白名单）/ mobile/recent / pair / item / media（≤8 MiB）/
localbook/upload（**64 KiB 分块流式落盘** + 边读边算 SHA-256，内存峰值 <2 MiB，
≤64 MiB）。本模块只做端点校验与分派；实体动作在 L3 localbook_service /
capture_service，令牌与 CORS 白名单在 L1 infra/capture_auth。
"""
from __future__ import annotations

import hashlib
import os
import secrets
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import unquote

from .. import __version__
from ..core.capture import CaptureError
from ..infra import capture_auth
from ..jobs.store import now_iso as _now_iso
from ..services import capture_service, localbook_service
from . import multipart_stream
from .security import _HttpError, _StudioContext, _query_str

# 体量门（设计 §3.2）：未读 body 即拒
JSON_BODY_MAX_BYTES = 512 * 1024          # /api/capture/item
MEDIA_BODY_MAX_BYTES = 8 * 1024 * 1024    # /api/capture/media
UPLOAD_BODY_MAX_BYTES = 64 * 1024 * 1024  # /api/localbook/upload
CHUNK_BYTES = 64 * 1024                   # 流式分块

# CORS 作用域（仅这些前缀开放严格白名单与 OPTIONS 预检；绝不返回 `*`）
CORS_PREFIXES: tuple[str, ...] = (
    "/api/capture/",
    "/api/localbook/upload",
    "/api/mobile/",
    "/api/feedback/import",
)
# 窄门静态面（主站与窄门共用；产物由 E-S3 落 mobile.html / assets/mobile.* / sw.js）
STATIC_FILES: dict[str, tuple[str, str]] = {
    "/m": ("mobile.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("assets/manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("assets/sw.js", "application/javascript"),
    # PWA 安装图标：走根路径（主站 /assets/* 旁路只收 js/css 白名单，png 404；
    # 根路径 GET 落本表，两站同享——E-S3，2026-12-11）
    "/mobile-icon-192.png": ("assets/mobile-icon-192.png", "image/png"),
    "/mobile-icon-512.png": ("assets/mobile-icon-512.png", "image/png"),
}
MOBILE_ASSET_PREFIX = "/assets/mobile."


# ── CORS / 鉴权 / 体量门 ───────────────────────────────────────────


def is_capture_path(path: str) -> bool:
    """该路径是否属 CORS 作用域（严格白名单 + OPTIONS 预检的开放面）。"""
    return any(path.startswith(p) for p in CORS_PREFIXES)


def self_origin(headers: Any) -> str | None:
    """请求自身的来源 `http://<Host>`（窄门同源访问免白名单登记）。"""
    host = headers.get("Host") if hasattr(headers, "get") else None
    return f"http://{host}".lower() if host else None


def cors_origin(headers: Any) -> str | None:
    """Origin 校验：无 Origin（同源/非浏览器）/ 命中白名单 / 自身同源 → 放行；
    其余一律 403（设计 §3.2）。返回可回显的 Origin 或 None。"""
    origin = headers.get("Origin") if hasattr(headers, "get") else None
    if not origin:
        return None
    if origin.rstrip("/").lower() == (self_origin(headers) or ""):
        return origin
    if capture_auth.is_origin_allowed(origin):
        return origin
    raise _HttpError(403, "来源不在捕获白名单（未登记 Origin）")


def preflight_headers(headers: Any) -> tuple[tuple[str, str], ...]:
    """OPTIONS 预检响应头（先过 Origin 门，再给非通配 CORS 许可）。"""
    origin = cors_origin(headers)
    entries: list[tuple[str, str]] = [
        ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
        ("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Filename"),
        ("Access-Control-Max-Age", "600"),
    ]
    if origin:
        entries += [("Access-Control-Allow-Origin", origin), ("Vary", "Origin")]
    return tuple(entries)


def require_bearer(headers: Any) -> None:
    """窄门数据面强制 `Authorization: Bearer ms_cap_…`（缺失/无效 → 401）。"""
    raw = headers.get("Authorization") if hasattr(headers, "get") else None
    if not capture_auth.verify_token(capture_auth.parse_bearer(raw)):
        raise _HttpError(401, "缺少或无效的捕获令牌（Authorization: Bearer ms_cap_…）")


def json_body_limit(path: str) -> int | None:
    """该路径 JSON 请求体上限（capture 面 512 KiB；其余 None=不设本层门）。"""
    return JSON_BODY_MAX_BYTES if path.startswith("/api/capture/") else None


def content_length(headers: Any) -> int:
    """二进制上传 Content-Length 预检（缺失/非法/非正 → 400，未读 body）。"""
    raw = headers.get("Content-Length") if hasattr(headers, "get") else None
    if not raw:
        raise _HttpError(400, "缺少 Content-Length（上传接口需预检长度）")
    try:
        size = int(raw)
    except (TypeError, ValueError):
        raise _HttpError(400, "Content-Length 非法") from None
    if size <= 0:
        raise _HttpError(400, "请求体为空（上传接口需二进制 body）")
    return size


# ── 静态面（/m、/manifest.webmanifest、/sw.js、/assets/mobile.*）──────


def static_face(path: str) -> tuple[int, str, bytes] | None:
    """移动端静态面命中 → (200, ctype, body)；非静态路径 → None；缺文件 → 404。

    `/assets/mobile.<js|css>` 分支（E-S3 交付产物后窄门实际走到）：文件落
    `studio/assets/` 子目录，rel 需带 `assets/` 前缀再对包目录解析（主站同名
    路径由 server 的 `/assets/*` 旁路更早接管，两站同文件同内容）。
    """
    spec = STATIC_FILES.get(path)
    if spec is None:
        if not path.startswith(MOBILE_ASSET_PREFIX):
            return None
        rel = "assets/" + path[len("/assets/"):]
        ctype = (
            "application/javascript" if rel.endswith(".js")
            else "text/css" if rel.endswith(".css")
            else None
        )
        if ctype is None:
            return None
    else:
        rel, ctype = spec
    base = Path(__file__).resolve().parent
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise _HttpError(404, f"移动端静态面缺文件: {path}")
    return 200, ctype, target.read_bytes()


# ── 流式落盘（64 KiB 分块 + 边读边算 SHA-256；修整包读入内存的 OOM 面）──


def save_upload_stream(rfile: BinaryIO, length: int) -> tuple[Path, str, int]:
    """把 `rfile` 的 `length` 字节按 64 KiB 分块写入 uploaded/ 下 `.tmp`，
    同步增量更新 SHA-256（内存峰值 <2 MiB）。任何读/写失败清 `.tmp` 再抛。"""
    if length > UPLOAD_BODY_MAX_BYTES:
        raise _HttpError(413, "文件超过 64 MiB 上限（Content-Length 预检未读 body 即拒）")
    dest = localbook_service.uploaded_dir()
    dest.mkdir(parents=True, exist_ok=True)
    tmp = dest / f".tmp-{os.getpid()}-{secrets.token_hex(8)}"
    digest = hashlib.sha256()
    remaining = length
    try:
        with tmp.open("wb") as fh:
            while remaining > 0:
                chunk = rfile.read(min(CHUNK_BYTES, remaining))
                if not chunk:
                    raise _HttpError(400, "上传中断（请求体少于声明的 Content-Length）")
                fh.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return tmp, digest.hexdigest(), length


# ── GET 载荷（routing.py 精确面分派）───────────────────────────────


def ping_payload() -> dict[str, Any]:
    """GET /api/capture/ping：窄门连通性探针（带 Bearer；纯读）。"""
    return {"ok": True, "version": __version__, "capture": True, "at": _now_iso()}


def config_payload() -> dict[str, Any]:
    """GET /api/capture/config：令牌掩码 + CORS 白名单 + 配对表（不回显明文）。"""
    return capture_service.get_capture_status()


def recent_payload(query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/mobile/recent?limit=：最近本地书 + 捕获碎片（不含正文/绝对路径）。"""
    raw = _query_str(query, "limit")
    if raw is None:
        return capture_service.list_recent_mobile(10)
    try:
        limit = int(raw)
    except ValueError:
        raise _HttpError(400, "limit 必须是整数") from None
    return capture_service.list_recent_mobile(limit)


# ── POST 动作（actions._ACTION_ROUTES 合并面）──────────────────────


def pair_action(_ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/capture/pair：一次性配对码换持久 Token（单次消费即失效）。"""
    if not capture_auth.consume_pair_code(str(data.get("code") or "")):
        raise _HttpError(401, "配对码错误或已过期（5 分钟有效，单次使用）")
    token = capture_auth.ensure_token()
    return {
        "ok": True,
        "token": token,
        "token_hint": capture_auth.token_hint(token),
        "version": __version__,
    }


def config_save_action(_ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/capture/config：写 CORS 白名单（仅本机回环；非法项 400）。"""
    try:
        saved = capture_auth.save_capture_config(data.get("allowed_origins"))
    except capture_auth.CaptureAuthError as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **saved}


def item_action(_ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/capture/item：灵感/剪藏/链接/视频 → 一条素材（先查重再落库）。"""
    try:
        return capture_service.capture_item(data)
    except CaptureError as exc:
        raise _HttpError(400, str(exc)) from None


# ── 二进制动作（server._BINARY_POST_ROUTES 旁路）────────────────────


def media_action(
    _ctx: _StudioContext, query: dict[str, list[str]], headers: Any, rfile: BinaryIO
) -> dict[str, Any]:
    """POST /api/capture/media?confirm=1：手机截图 → 素材（≤8 MiB，复用上传链）。"""
    _require_confirm_query(query)
    length = content_length(headers)
    if length > MEDIA_BODY_MAX_BYTES:
        raise _HttpError(413, "文件超过 8 MiB 上限（Content-Length 预检未读 body 即拒）")
    return capture_service.capture_media(rfile.read(length), name=_query_str(query, "name") or "")


def upload_action(
    ctx: _StudioContext, query: dict[str, list[str]], headers: Any, rfile: BinaryIO
) -> dict[str, Any]:
    """POST /api/localbook/upload?confirm=1&name=…：64 KiB 流式落盘 → 托管入架。

    预检 confirm / 后缀 / Content-Length（≤64 MiB）**未读 body 即拒**；魔数校验
    （EPUB ZIP 魔数 / TXT 二进制伪装）在 `add_uploaded_book` 内，失败转 415；
    随后可选联动零费用 `create_book_bundle` / `deconstruct_service.plan`。

    Content-Type 为 `multipart/form-data` 时走兜底解析（设计 §二 D-3 括号项，
    原生表单直传兼容）：剥掉外壳只落首个文件 part 的字节，文件名
    query 优先、表单 filename 兜底——boundary 绝不混进书目文件。
    """
    _require_confirm_query(query)
    name = _upload_filename(query, headers)
    boundary = multipart_stream.boundary_of(headers)
    part: multipart_stream.FilePart | None = None
    if boundary is not None:
        length = content_length(headers)
        # 外壳含边界行与 part 头，允许正文上限之上再带 1 MiB 余量
        if length > UPLOAD_BODY_MAX_BYTES + multipart_stream.CHUNK_BYTES * 16:
            raise _HttpError(413, "文件超过 64 MiB 上限（含外壳预检未读 body 即拒）")
        part = multipart_stream.FilePart(rfile, boundary, length=length)
        name = name or part.filename
    if Path(name).suffix.lower() not in localbook_service.ALLOWED_SUFFIXES:
        allowed = ", ".join(localbook_service.ALLOWED_SUFFIXES)
        raise _HttpError(400, f"只支持 {allowed}: {name!r}")
    if part is not None:
        tmp, sha, _size = part.save_to(localbook_service.uploaded_dir(), max_bytes=UPLOAD_BODY_MAX_BYTES)
    else:
        tmp, sha, _size = save_upload_stream(rfile, content_length(headers))
    try:
        meta = localbook_service.add_uploaded_book(tmp, name, sha)
    except localbook_service.LocalBookFormatError as exc:
        raise _HttpError(415, str(exc)) from None
    except localbook_service.LocalBookError as exc:
        raise _HttpError(400, str(exc)) from None
    book_id = str(meta.get("id") or "")
    bundle = None
    if book_id and _truthy(_query_str(query, "auto_bundle")):
        bundle = localbook_service.create_book_bundle(book_id)
    plan = _deconstruct_plan(ctx, book_id) if book_id and _truthy(
        _query_str(query, "auto_deconstruct")
    ) else None
    return {
        "ok": True,
        "deduplicated": bool(meta.get("deduplicated")),
        "book": _book_view(meta),
        "bundle": bundle,
        "deconstruct_plan": plan,
    }


def _deconstruct_plan(ctx: _StudioContext, book_id: str) -> dict[str, Any]:
    """零费用拆书预览计划（复用现役 deconstruct_service.plan，绝不触发计费 run）。"""
    from ..services.fiction import deconstruct_service  # 函数体内导入（解耦）

    try:
        return deconstruct_service.plan(ctx.root, {"source": "local", "book_id": book_id})
    except Exception as exc:  # 联动失败不拖垮传书主结果
        return {"ok": False, "error": str(exc)}


def _upload_filename(query: dict[str, list[str]], headers: Any) -> str:
    """上传文件名：优先 query `name=`，其次 `filename=`，再其次 `X-Filename` 请求头。"""
    raw = _query_str(query, "name") or _query_str(query, "filename")
    if not raw and hasattr(headers, "get"):
        hdr = headers.get("X-Filename")
        if isinstance(hdr, str) and hdr.strip():
            raw = unquote(hdr.strip())
    return raw or ""


def _require_confirm_query(query: dict[str, list[str]]) -> None:
    if query.get("confirm") != ["1"]:
        raise _HttpError(400, "动作接口必须带 confirm:true（二进制上传走 ?confirm=1）")


def _truthy(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _book_view(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(meta.get("id") or ""),
        "title": str(meta.get("title") or ""),
        "author": str(meta.get("author") or ""),
        "format": str(meta.get("format") or ""),
        "charset": str(meta.get("charset") or ""),
        "chapters": int(meta.get("chapters") or 0),
        "size": int(meta.get("size") or 0),
        "content_sha256": str(meta.get("content_sha256") or ""),
    }


ROUTES: dict[str, Any] = {
    "/api/capture/pair": pair_action,
    "/api/capture/item": item_action,
    "/api/capture/config": config_save_action,
}
