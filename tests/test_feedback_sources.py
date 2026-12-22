"""Wave 2 · Phase 2B 受众反馈只读自动采集源纯离线单测。"""
from __future__ import annotations

import json
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from musespiral.core.discovery import feedback_sources as fb_src
from musespiral.infra import feedback_fetch as fb_fetch
from musespiral.infra.fetcher import FetchResult, RefusedError
from musespiral.services import feedback_service
from musespiral.studio import feedback_actions
from musespiral.studio.security import _HttpError


def _u(scheme: str, host: str, path: str) -> str:
    return f"{scheme}://{host}{path}"


_BILI_VIDEO_URL = _u("https", "www.bilibili.com", "/video/BV1demo00001/?p=1")
_BILI_XML_URL = _u("https", "comment.bilibili.com", "/123456.xml")
_HN_URL = _u("https", "news.ycombinator.com", "/item?id=420001")
_YT_FEED_URL = _u("https", "www.youtube.com", "/feeds/videos.xml?channel_id=UCdemo01")

_BILI_PAGELIST = json.dumps({"code": 0, "data": [{"cid": 987654321, "part": "P1"}]})
_BILI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<i>
  <d p="120.5,1,25,16777215,1700000000,0,abc,1">这段配置总是报错怎么解决？</d>
  <d p="124.2,1,25,16777215,1700000001,0,abd,2">同问配置报错怎么解决？</d>
  <d p="128.0,1,25,16777215,1700000002,0,abe,3">卡在配置报错这里了求教程</d>
  <d p="132.0,1,25,16777215,1700000003,0,abf,4">66666</d>
  <d p="245.9,1,25,16777215,1700000004,0,abg,5">请问导出 PDF 为什么会乱码？</d>
</i>
"""

_HN_ITEM = json.dumps(
    {
        "id": 420001,
        "title": "Show HN: Local-first writing tool",
        "children": [
            {
                "author": "alice",
                "points": 15,
                "text": "<p>How do you handle offline sync conflict errors?</p>",
                "children": [
                    {
                        "author": "bob",
                        "points": 8,
                        "text": "Same question: why does SQLite lock fail under concurrent jobs?",
                        "children": [],
                    }
                ],
            }
        ],
    }
)

_ATOM_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed>
  <title>Demo Channel</title>
  <entry>
    <title>如何避免长文写作结构松散？</title>
    <author><name>reader1</name></author>
    <summary>很多读者反馈大纲到正文的过渡总卡住，求拆解方法</summary>
  </entry>
</feed>
"""


def test_detect_feedback_source_platforms() -> None:
    s_bv = fb_src.detect_feedback_source(_BILI_VIDEO_URL)
    assert s_bv.platform == "bilibili"
    assert s_bv.kind == "bilibili_video"
    assert s_bv.identifier == "BV1demo00001"

    s_xml = fb_src.detect_feedback_source(_BILI_XML_URL)
    assert s_xml.kind == "bilibili_danmaku_xml"
    assert s_xml.cid == "123456"

    s_hn = fb_src.detect_feedback_source(_HN_URL)
    assert s_hn.platform == "hackernews"
    assert s_hn.kind == "hn_item"
    assert s_hn.identifier == "420001"

    s_yt = fb_src.detect_feedback_source(_YT_FEED_URL)
    assert s_yt.platform == "youtube"
    assert s_yt.kind == "youtube_feed"

    with pytest.raises(ValueError):
        fb_src.detect_feedback_source(_u("ftp", "invalid.local", "/bad"))


def test_parse_bilibili_danmaku_xml_and_xxe_guard() -> None:
    comments = fb_src.parse_bilibili_danmaku_xml(_BILI_XML)
    assert len(comments) == 5
    assert comments[0].timestamp_s == 120
    assert comments[0].platform == "bilibili"
    assert "报错" in comments[0].text

    xxe = '<!DOCTYPE foo [<!ENTITY xxe "blocked">]><i><d p="1">&xxe;</d></i>'
    with pytest.raises(ValueError, match="DOCTYPE"):
        fb_src.parse_bilibili_danmaku_xml(xxe)


def test_decode_raw_deflate_danmaku_stream() -> None:
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    compressed = compressor.compress(_BILI_XML.encode("utf-8")) + compressor.flush()
    decoded = fb_fetch.decode_response_text(compressed, try_raw_deflate=True)
    assert "<d p=" in decoded
    assert len(fb_src.parse_bilibili_danmaku_xml(decoded)) == 5


def test_decode_raw_deflate_rejects_zip_bomb() -> None:
    """对抗审查 P0：极小压缩包解压超上限时必须拒绝（防解压炸弹 DoS）。"""
    compressor = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    bomb = compressor.compress(b"A" * 128 * 1024) + compressor.flush()
    assert len(bomb) < 1024
    with pytest.raises(fb_fetch.FeedbackFetchError, match="安全体积上限"):
        fb_fetch.decode_response_text(bomb, try_raw_deflate=True, max_bytes=4096)


def test_parse_hn_and_atom_feeds() -> None:
    hn = fb_src.parse_hn_item_json(_HN_ITEM)
    assert len(hn) == 2
    assert "<p>" not in hn[0].text
    assert hn[0].author == "alice"
    assert hn[1].author == "bob"

    atom = fb_src.parse_public_feed_xml(_ATOM_FEED, platform="youtube")
    assert len(atom) == 1
    assert atom[0].author == "reader1"
    assert "大纲" in atom[0].text


def test_fetch_and_import_bilibili_e2e_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))
    calls: list[str] = []

    def fake_fetch(url: str, *, mode: str = "auto") -> FetchResult:
        assert mode == "manual"
        calls.append(url)
        if "pagelist" in url:
            return FetchResult(url, 200, "application/json", _BILI_PAGELIST.encode("utf-8"))
        if "987654321.xml" in url:
            return FetchResult(url, 200, "application/xml", _BILI_XML.encode("utf-8"))
        raise AssertionError(f"unexpected url: {url}")

    res = feedback_service.fetch_and_import_feedback(
        _BILI_VIDEO_URL,
        persist=True,
        fetch_fn=fake_fetch,
    )
    assert res["ok"] is True
    assert res["platform"] == "bilibili"
    assert res["source_kind"] == "bilibili_video"
    assert res["fetched_count"] == 5
    assert res["filtered_noise"] >= 1
    assert any(i["kind"] == "danmaku_peak" for i in res["insights"])
    assert res["persisted"]["added"] >= 1
    assert len(calls) == 2

    res2 = feedback_service.fetch_and_import_feedback(
        _BILI_VIDEO_URL,
        persist=True,
        fetch_fn=fake_fetch,
    )
    assert res2["persisted"]["added"] == 0
    assert res2["persisted"]["skipped"] >= 1


def test_fetch_and_import_hn_and_error_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))

    def fake_hn(url: str, *, mode: str = "auto") -> FetchResult:
        assert "items/420001" in url
        return FetchResult(url, 200, "application/json", _HN_ITEM.encode("utf-8"))

    res = feedback_service.fetch_and_import_feedback(
        _HN_URL,
        persist=False,
        fetch_fn=fake_hn,
    )
    assert res["platform"] == "hackernews"
    assert res["fetched_count"] == 2
    assert len(res["insights"]) >= 1

    def failing_fetch(url: str, *, mode: str = "auto") -> FetchResult:
        raise RefusedError("egress 门拒绝：解析到内网地址")

    with pytest.raises(ValueError, match="人工粘贴"):
        feedback_service.fetch_and_import_feedback(
            _HN_URL,
            fetch_fn=failing_fetch,
        )


def test_studio_action_routes_source_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = SimpleNamespace(root=tmp_path)
    called: dict[str, object] = {}

    def fake_fetch_import(source_url: str, **kwargs: object) -> dict[str, object]:
        called["source_url"] = source_url
        called.update(kwargs)
        return {"ok": True, "insights": [], "fetched_count": 0}

    monkeypatch.setattr(feedback_service, "fetch_and_import_feedback", fake_fetch_import)
    out = feedback_actions._action_feedback_import(
        ctx,  # type: ignore[arg-type]
        {"source_url": _BILI_XML_URL, "max_items": 50},
    )
    assert out["ok"] is True
    assert called["source_url"] == _BILI_XML_URL
    assert called["max_items"] == 50

    with pytest.raises(_HttpError) as ei:
        feedback_actions._action_feedback_import(ctx, {})  # type: ignore[arg-type]
    assert ei.value.code == 400


def test_restricted_or_unparseable_public_page_returns_fallback_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """受限/异常页面（如带 DOCTYPE 的 HTML 被当 XML 解析）须转可读中文失败并引导人工粘贴。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path))

    def html_with_doctype(url: str, *, mode: str = "auto") -> FetchResult:
        return FetchResult(url, 200, "text/html", b"<!DOCTYPE html><html><body>login</body></html>")

    with pytest.raises(ValueError, match="人工粘贴"):
        feedback_service.fetch_and_import_feedback(
            "https://www.xiaohongshu.com/explore/1234567890",
            persist=False,
            fetch_fn=html_with_doctype,
        )
