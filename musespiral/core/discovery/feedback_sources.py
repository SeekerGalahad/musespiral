"""受众反馈公开采集源纯解析器（Wave 2 · Phase 2B，L1 Domain，零 I/O）。

职责：
  - URL 平台与资源类型识别（B 站视频/弹幕 XML、YouTube 公开 Feed、HN 讨论串、通用公开 JSON/RSS/XML）；
  - 纯函数解析各平台公开响应为统一 `FeedbackComment` 列表，供 `feedback_service`
    直接复用既有水军过滤、痛点/问句/弹幕高峰聚类与幂等入库管线。
"""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from .feedback import FeedbackComment, parse_feedback

_BV_RE = re.compile(r"\b(BV[0-9A-Za-z]{10})\b")
_AV_RE = re.compile(r"(?i)(?:^|/)av(\d+)\b")
_BILI_XML_RE = re.compile(r"/(\d+)\.xml(?:$|\?)")
_YT_ID_RE = re.compile(r"^[0-9A-Za-z_-]{11}$")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DOCTYPE_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

DEFAULT_MAX_ITEMS = 200
MAX_ITEMS_CEILING = 500


@dataclass(frozen=True)
class ParsedFeedbackSource:
    """识别后的公开反馈采集源描述（纯值对象）。"""

    platform: str
    kind: str  # bilibili_video | bilibili_danmaku_xml | youtube_feed | hn_item | public_feed
    normalized_url: str
    identifier: str = ""
    cid: str = ""


def detect_feedback_source(url: str) -> ParsedFeedbackSource:
    """识别公开反馈 URL 的平台与采集通道；不支持或非法 URL 抛 ValueError。"""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("source_url 不能为空")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"source_url 必须是合法的 http(s) 链接: {raw}")

    host = parsed.hostname.lower()
    path = parsed.path or ""
    qs = parse_qs(parsed.query)

    # 1. B 站弹幕 XML 直链（comment.bilibili.com/<cid>.xml 或 list.so?oid=<cid>）
    if host.endswith("bilibili.com"):
        m_xml = _BILI_XML_RE.search(path)
        if host == "comment.bilibili.com" and m_xml:
            cid = m_xml.group(1)
            return ParsedFeedbackSource(
                platform="bilibili",
                kind="bilibili_danmaku_xml",
                normalized_url=f"https://comment.bilibili.com/{cid}.xml",
                identifier=cid,
                cid=cid,
            )
        if "dm/list.so" in path and qs.get("oid"):
            cid = qs["oid"][0].strip()
            if cid.isdigit():
                return ParsedFeedbackSource(
                    platform="bilibili",
                    kind="bilibili_danmaku_xml",
                    normalized_url=f"https://comment.bilibili.com/{cid}.xml",
                    identifier=cid,
                    cid=cid,
                )
        m_bv = _BV_RE.search(raw)
        if m_bv:
            bvid = m_bv.group(1)
            return ParsedFeedbackSource(
                platform="bilibili",
                kind="bilibili_video",
                normalized_url=f"https://www.bilibili.com/video/{bvid}",
                identifier=bvid,
            )
        m_av = _AV_RE.search(path)
        if m_av:
            aid = m_av.group(1)
            return ParsedFeedbackSource(
                platform="bilibili",
                kind="bilibili_video",
                normalized_url=f"https://www.bilibili.com/video/av{aid}",
                identifier=f"av{aid}",
            )
        raise ValueError("未能从 B 站链接识别 BV/av 号或弹幕 cid，请提供视频页链接或弹幕 XML 链接")

    # 2. YouTube 频道/公开 Atom Feed（零认证只读）
    if host in ("www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"):
        if "feeds/videos.xml" in path:
            return ParsedFeedbackSource(
                platform="youtube",
                kind="youtube_feed",
                normalized_url=raw,
                identifier=(qs.get("channel_id") or qs.get("playlist_id") or [""])[0],
            )
        vid = ""
        if host == "youtu.be":
            cand = path.strip("/").split("/")[0]
            if _YT_ID_RE.match(cand):
                vid = cand
        elif qs.get("v") and _YT_ID_RE.match(qs["v"][0]):
            vid = qs["v"][0]
        if vid:
            return ParsedFeedbackSource(
                platform="youtube",
                kind="youtube_video",
                normalized_url=f"https://www.youtube.com/watch?v={vid}",
                identifier=vid,
            )
        raise ValueError("未能识别 YouTube 视频 ID 或公开 Feed 链接")

    # 3. Hacker News 公开讨论串（经 Algolia 公开只读 JSON API）
    if host in ("news.ycombinator.com", "hn.algolia.com"):
        item_id = ""
        if host == "news.ycombinator.com" and qs.get("id") and qs["id"][0].isdigit():
            item_id = qs["id"][0]
        elif host == "hn.algolia.com":
            m_hn = re.search(r"/items/(\d+)", path)
            if m_hn:
                item_id = m_hn.group(1)
        if item_id:
            return ParsedFeedbackSource(
                platform="hackernews",
                kind="hn_item",
                normalized_url=f"https://hn.algolia.com/api/v1/items/{item_id}",
                identifier=item_id,
            )
        raise ValueError("未能从 Hacker News 链接识别 item id")

    # 4. 通用公开 JSON / XML / RSS / Atom 评论流
    return ParsedFeedbackSource(
        platform="generic",
        kind="public_feed",
        normalized_url=raw,
    )


def _strip_html(raw: str) -> str:
    text = html.unescape(raw or "")
    text = _HTML_TAG_RE.sub(" ", text)
    return _WS_RE.sub(" ", text).strip()


def _safe_xml_root(xml_text: str) -> ET.Element:
    cleaned = (xml_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("XML 内容为空")
    if _DOCTYPE_RE.search(cleaned):
        raise ValueError("拒绝包含 DOCTYPE/ENTITY 声明的 XML（安全策略）")
    try:
        return ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError(f"XML 解析失败: {exc}") from None


def extract_bilibili_cid_from_pagelist(json_text: str) -> str:
    """从 B 站 pagelist / view JSON 中提取首个分 P 的 cid。"""
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"B 站视频元数据 JSON 解析失败: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("B 站视频元数据格式无效")
    payload = data.get("data")
    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, dict) and first.get("cid"):
            return str(first["cid"])
    if isinstance(payload, dict) and payload.get("cid"):
        return str(payload["cid"])
    raise ValueError("未能从 B 站视频元数据中提取 cid（视频可能不可见或触发风控）")


def parse_bilibili_danmaku_xml(
    xml_text: str,
    *,
    max_items: int = DEFAULT_MAX_ITEMS,
) -> list[FeedbackComment]:
    """解析 B 站弹幕 XML `<d p="time_s,...">文本</d>` 为带时间戳的 FeedbackComment。"""
    limit = max(1, min(int(max_items or DEFAULT_MAX_ITEMS), MAX_ITEMS_CEILING))
    root = _safe_xml_root(xml_text)
    out: list[FeedbackComment] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag != "d":
            continue
        text = (elem.text or "").strip()
        if not text:
            continue
        p_attr = elem.attrib.get("p", "")
        ts_s: int | None = None
        if p_attr:
            first = p_attr.split(",", 1)[0].strip()
            try:
                val = float(first)
                if val >= 0:
                    ts_s = int(val)
            except ValueError:
                ts_s = None
        out.append(
            FeedbackComment(
                text=text,
                platform="bilibili",
                timestamp_s=ts_s,
            )
        )
        if len(out) >= limit:
            break
    return out


def parse_hn_item_json(
    json_text: str,
    *,
    max_items: int = DEFAULT_MAX_ITEMS,
) -> list[FeedbackComment]:
    """解析 Hacker News Algolia item JSON 的嵌套评论树。"""
    limit = max(1, min(int(max_items or DEFAULT_MAX_ITEMS), MAX_ITEMS_CEILING))
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"HN JSON 解析失败: {exc}") from None
    if not isinstance(data, dict):
        return []
    out: list[FeedbackComment] = []

    def _walk(nodes: Any) -> None:
        if not isinstance(nodes, list) or len(out) >= limit:
            return
        for node in nodes:
            if len(out) >= limit:
                break
            if not isinstance(node, dict):
                continue
            raw_text = node.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                cleaned = _strip_html(raw_text)
                if cleaned:
                    pts = node.get("points")
                    likes = int(pts) if isinstance(pts, int) and pts > 0 else 0
                    out.append(
                        FeedbackComment(
                            text=cleaned,
                            platform="hackernews",
                            likes=likes,
                            author=str(node.get("author") or "").strip(),
                        )
                    )
            _walk(node.get("children"))

    _walk(data.get("children"))
    return out


def parse_public_feed_xml(
    xml_text: str,
    *,
    platform: str = "generic",
    max_items: int = DEFAULT_MAX_ITEMS,
) -> list[FeedbackComment]:
    """解析 RSS/Atom 公开评论或内容流（<item> / <entry>）。"""
    limit = max(1, min(int(max_items or DEFAULT_MAX_ITEMS), MAX_ITEMS_CEILING))
    root = _safe_xml_root(xml_text)
    out: list[FeedbackComment] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag not in ("item", "entry"):
            continue
        title = ""
        body = ""
        author = ""
        for child in elem:
            ctag = child.tag.split("}")[-1].lower()
            ctext = (child.text or "").strip()
            if ctag == "title" and ctext and not title:
                title = _strip_html(ctext)
            elif ctag in ("description", "summary", "content") and ctext and not body:
                body = _strip_html(ctext)
            elif ctag in ("author", "creator") and not author:
                if ctext:
                    author = ctext
                else:
                    for sub in child:
                        if sub.tag.split("}")[-1].lower() == "name" and (sub.text or "").strip():
                            author = (sub.text or "").strip()
                            break
        combined = body or title
        if title and body and title not in body:
            combined = f"{title}：{body}"
        if combined:
            out.append(
                FeedbackComment(
                    text=combined[:400],
                    platform=platform,
                    author=author,
                )
            )
            if len(out) >= limit:
                break
    return out


def parse_public_document(
    text: str,
    *,
    content_type: str = "",
    platform: str = "generic",
    max_items: int = DEFAULT_MAX_ITEMS,
) -> list[FeedbackComment]:
    """根据响应内容类型自动路由解析公开 JSON / XML(RSS/Atom/弹幕) / 纯文本。"""
    limit = max(1, min(int(max_items or DEFAULT_MAX_ITEMS), MAX_ITEMS_CEILING))
    raw = (text or "").lstrip("\ufeff").strip()
    if not raw:
        return []
    ct = (content_type or "").lower()
    if "xml" in ct or "rss" in ct or "atom" in ct or raw.startswith("<"):
        if "<d " in raw and "p=" in raw:
            return parse_bilibili_danmaku_xml(raw, max_items=limit)
        return parse_public_feed_xml(raw, platform=platform, max_items=limit)
    if "json" in ct or raw[0] in "[{":
        return parse_feedback(raw, fmt="json", platform=platform)[:limit]
    return parse_feedback(raw, fmt="auto", platform=platform)[:limit]


def comments_to_json_payload(comments: list[FeedbackComment]) -> str:
    """将 FeedbackComment 列表序列化为标准 JSON 数组，无缝喂给 import_feedback。"""
    rows = [
        {
            "text": c.text,
            "platform": c.platform,
            "timestamp_s": c.timestamp_s,
            "likes": c.likes,
            "author": c.author,
        }
        for c in comments
    ]
    return json.dumps(rows, ensure_ascii=False)


__all__ = [
    "DEFAULT_MAX_ITEMS",
    "MAX_ITEMS_CEILING",
    "ParsedFeedbackSource",
    "comments_to_json_payload",
    "detect_feedback_source",
    "extract_bilibili_cid_from_pagelist",
    "parse_bilibili_danmaku_xml",
    "parse_hn_item_json",
    "parse_public_document",
    "parse_public_feed_xml",
]
