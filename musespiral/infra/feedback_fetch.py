"""受众反馈公开只读拉取器（Wave 2 · Phase 2B，L0 Infra）。

严格遵守单出口网关与架构分层铁律：
  - 一切出网统一经 `infra.fetcher.fetch(..., mode="manual")`（享受五段闸门：URL 形状、
    SSRF 私网/回环拦截、重定向逐跳重验、5s 超时与 5MB/content-type 限额）；
  - 零 `core/` / `services/` / `studio/` 向上依赖；
  - 仅支持显式用户触发的公开只读拉取（不携带登录态 Cookie）。
"""
from __future__ import annotations

import zlib
from typing import Any, Callable
from urllib.parse import quote

from .fetcher import FetchError, FetchResult, RefusedError, fetch

FetchFn = Callable[..., FetchResult]


class FeedbackFetchError(FetchError):
    """公开受众反馈拉取失败（网络错误/风控/网关拦截）。"""


MAX_DECOMPRESSED_BYTES = 10 * 1024 * 1024  # 10 MiB 防 raw-deflate 解压炸弹上限


def decode_response_text(
    raw: bytes,
    *,
    try_raw_deflate: bool = False,
    max_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> str:
    """解码响应字节为 UTF-8 文本；B 站弹幕接口常见 raw-deflate 压缩流自动解压（带体积上限防炸弹）。"""
    data = raw or b""
    limit = max(1, int(max_bytes))
    if try_raw_deflate and data and not data.lstrip().startswith(b"<"):
        for wbits in (-zlib.MAX_WBITS, zlib.MAX_WBITS | 32):
            try:
                decomp = zlib.decompressobj(wbits)
                out = decomp.decompress(data, limit + 1)
                if len(out) > limit or decomp.unconsumed_tail:
                    raise FeedbackFetchError(
                        f"响应解压后超过安全体积上限 ({limit // (1024 * 1024) or 1} MB)"
                    )
                tail = decomp.flush()
                if len(out) + len(tail) > limit:
                    raise FeedbackFetchError(
                        f"响应解压后超过安全体积上限 ({limit // (1024 * 1024) or 1} MB)"
                    )
                data = out + tail
                break
            except zlib.error:
                continue
    return data.decode("utf-8", errors="replace")


def fetch_public_document(
    url: str,
    *,
    fetch_fn: FetchFn | None = None,
    try_raw_deflate: bool = False,
) -> dict[str, Any]:
    """通过统一 fetcher 网关拉取单个公开文档（JSON / XML / RSS / 纯文本）。"""
    runner = fetch_fn or fetch
    try:
        res = runner(url, mode="manual")
    except (RefusedError, FetchError) as exc:
        raise FeedbackFetchError(str(exc)) from None
    text = decode_response_text(res.body, try_raw_deflate=try_raw_deflate)
    return {
        "final_url": res.final_url,
        "status": res.status,
        "content_type": res.content_type,
        "text": text,
    }


def fetch_bilibili_pagelist(
    identifier: str,
    *,
    fetch_fn: FetchFn | None = None,
) -> dict[str, Any]:
    """拉取 B 站视频公开分 P 元数据（用于解析 cid，零登录态）。"""
    ident = (identifier or "").strip()
    if ident.upper().startswith("BV"):
        url = f"https://api.bilibili.com/x/player/pagelist?bvid={quote(ident, safe='')}"
    elif ident.lower().startswith("av") and ident[2:].isdigit():
        url = f"https://api.bilibili.com/x/player/pagelist?aid={ident[2:]}"
    else:
        raise FeedbackFetchError(f"无效的 B 站视频标识: {identifier}")
    return fetch_public_document(url, fetch_fn=fetch_fn)


def fetch_bilibili_danmaku_xml(
    cid: str,
    *,
    fetch_fn: FetchFn | None = None,
) -> dict[str, Any]:
    """拉取 B 站公开弹幕 XML（comment.bilibili.com/<cid>.xml）。"""
    cid_clean = (cid or "").strip()
    if not cid_clean.isdigit():
        raise FeedbackFetchError(f"无效的 B 站弹幕 cid: {cid}")
    url = f"https://comment.bilibili.com/{cid_clean}.xml"
    return fetch_public_document(url, fetch_fn=fetch_fn, try_raw_deflate=True)


def fetch_hn_item(
    item_id: str,
    *,
    fetch_fn: FetchFn | None = None,
) -> dict[str, Any]:
    """拉取 Hacker News Algolia 公开讨论串 JSON。"""
    iid = (item_id or "").strip()
    if not iid.isdigit():
        raise FeedbackFetchError(f"无效的 HN item_id: {item_id}")
    url = f"https://hn.algolia.com/api/v1/items/{iid}"
    return fetch_public_document(url, fetch_fn=fetch_fn)


__all__ = [
    "FeedbackFetchError",
    "FetchFn",
    "decode_response_text",
    "fetch_bilibili_danmaku_xml",
    "fetch_bilibili_pagelist",
    "fetch_hn_item",
    "fetch_public_document",
]
