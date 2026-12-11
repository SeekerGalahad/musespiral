"""core/capture/model 单测（Wave E E-S0，2026-12-10）。

覆盖：分享文案 URL 抽取、自动/显式分类（spark/link/clip/video）、视频 URL
规范化与 F61 服务层**逐字节一致**（互通去重的锚）、素材组行（MATERIAL_TYPES
冻结：spark/clip 落 text 载体 + meta.sub_type；video 落 video:// 锚）、
`validate_material` 全绿、空载荷/非法 kind 拒绝。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》
§3.1 L2 与 §二 D-5。纯函数测试：零磁盘、零网络。
"""
from __future__ import annotations

import hashlib

import pytest

from musespiral.core.capture.model import (
    CAPTURE_SOURCE_ID,
    CAPTURE_STATUS_INBOX,
    CaptureError,
    build_capture_material,
    classify_kind,
    extract_first_url,
    is_video_url,
    normalize_capture_payload,
    normalize_video_url,
    video_platform,
    video_uri,
)
from musespiral.core.materials import model as material_model

SHARE_TEXT = "复制本条信息，打开【小红书】App查看精彩内容！https://www.xiaohongshu.com/explore/abc"
BODY_TEXT = (
    "主角在坊市反打脸的桥段设计：先抑后扬，用小人物的傲慢铺一层，再让主角"
    "用一句轻描淡写的话把场子接过来。可参考 https://www.zhihu.com/question/123"
)


# ── URL 抽取与视频判定 ─────────────────────────────────────────────


def test_extract_first_url_from_share_text() -> None:
    assert extract_first_url(SHARE_TEXT) == "https://www.xiaohongshu.com/explore/abc"
    assert extract_first_url("没有链接的一句话") == ""
    assert extract_first_url("") == ""


def test_video_platform_and_is_video() -> None:
    assert video_platform("https://www.bilibili.com/video/BV1xx") == "bilibili"
    assert video_platform("https://youtu.be/abc") == "youtube"
    assert video_platform("https://example.com/a") == ""
    assert is_video_url("https://b23.tv/abc") is True
    assert is_video_url("https://example.com") is False


# ── 分类 ───────────────────────────────────────────────────────────


def test_classify_spark_link_clip_video() -> None:
    assert classify_kind(text="一句灵感") == "spark"
    assert classify_kind(text=SHARE_TEXT) == "link"          # 口令+链接
    assert classify_kind(text=BODY_TEXT) == "clip"           # 正文+链接
    assert classify_kind(text="看这个", url="https://www.bilibili.com/video/BV1x") == "video"


def test_classify_explicit_kind_requires_url() -> None:
    assert classify_kind(text="x", url="https://e.com/a", kind="link") == "link"
    with pytest.raises(CaptureError, match="需要提供 url"):
        classify_kind(text="只有文本", kind="link")


def test_classify_rejects_unknown_kind() -> None:
    with pytest.raises(CaptureError, match="kind 必须是"):
        classify_kind(text="x", kind="bookmark")


# ── 视频 URL 规范化：与 F61 服务层逐字节一致 ───────────────────────


def test_normalize_video_url_matches_f61_exactly() -> None:
    from musespiral.services.materials.upload import _normalize_video_url

    for url in (
        "https://www.bilibili.com/video/BV1xx/?t=3#frag",
        "HTTPS://YouTube.com/watch?v=abc",
        "https://b23.tv/abs/",
        "https://example.com/path/",
    ):
        uri, normalized = _normalize_video_url(url)
        assert video_uri(url) == uri, url
        assert normalize_video_url(url) == normalized, url


def test_video_material_id_dedups_with_f61() -> None:
    """手机捕获与桌面登记同 URL → 同素材 id（source_id=manual + video:// 锚）。"""
    url = "https://www.bilibili.com/video/BV1xx"
    capture_id = build_capture_material(
        normalize_capture_payload({"text": "看这个", "url": url}), fetched_at="2026-12-10T00:00:00"
    )["id"]
    desktop_id = material_model.make_material_id(CAPTURE_SOURCE_ID, "video", video_uri(url))
    assert capture_id == desktop_id


def test_normalize_video_url_rejects_loopback_and_userinfo() -> None:
    with pytest.raises(CaptureError):
        normalize_video_url("http://127.0.0.1/video")
    with pytest.raises(CaptureError):
        normalize_video_url("https://user:pass@bilibili.com/video/BV1")
    with pytest.raises(CaptureError):
        normalize_video_url("ftp://bilibili.com/video")


# ── 载荷归一 ───────────────────────────────────────────────────────


def test_normalize_payload_and_empty_reject() -> None:
    payload = normalize_capture_payload(
        {"kind": "auto", "text": " 一句灵感 ", "tags": ["灵感", "灵感", " 桥段 ", 3], "client": "android_pwa"}
    )
    assert payload["kind"] == "spark"
    assert payload["text"] == "一句灵感"
    assert payload["tags"] == ["灵感", "桥段"]
    assert payload["client"] == "android_pwa"
    with pytest.raises(CaptureError, match="空捕获"):
        normalize_capture_payload({"text": "", "url": ""})
    with pytest.raises(CaptureError, match="必须是对象"):
        normalize_capture_payload("nope")  # type: ignore[arg-type]


# ── 素材组行：MATERIAL_TYPES 冻结 + validate_material 全绿 ──────────


def _row(raw: dict) -> dict:
    return build_capture_material(
        normalize_capture_payload(raw), fetched_at="2026-12-10T00:00:00"
    )


def test_spark_material_is_text_with_sub_type() -> None:
    row = _row({"text": "手机随手记一条灵感"})
    assert row["type"] == "text"                      # 绝不写 type=spark
    meta = row["payload"]["meta"]
    assert meta["sub_type"] == "spark"
    assert meta["capture_status"] == CAPTURE_STATUS_INBOX
    assert row["payload"]["text"] == "手机随手记一条灵感"
    assert material_model.validate_material(row) == []
    # 幂等锚与 add_spark 同锚（source_id=manual + spark://sha1:<hash>）
    expect = "spark://sha1:" + hashlib.sha1("手机随手记一条灵感".encode()).hexdigest()
    assert row["id"] == material_model.make_material_id("manual", "text", expect)


def test_clip_material_is_text_with_clip_sub_type() -> None:
    row = _row({"kind": "auto", "text": BODY_TEXT})
    assert row["type"] == "text"
    assert row["payload"]["meta"]["sub_type"] == "clip"
    assert row["payload"]["url"].startswith("https://www.zhihu.com")
    assert material_model.validate_material(row) == []


def test_link_material_is_link_type() -> None:
    row = _row({"text": SHARE_TEXT})
    assert row["type"] == "link"
    assert row["payload"]["url"] == "https://www.xiaohongshu.com/explore/abc"
    assert row["payload"]["meta"]["capture_status"] == CAPTURE_STATUS_INBOX
    assert material_model.validate_material(row) == []


def test_video_material_is_video_type() -> None:
    row = _row({"text": "看这个", "url": "https://www.bilibili.com/video/BV1xx"})
    assert row["type"] == "video"
    assert row["payload"]["url"] == "https://www.bilibili.com/video/BV1xx"
    assert row["origin"]["source_id"] == CAPTURE_SOURCE_ID
    assert material_model.validate_material(row) == []
