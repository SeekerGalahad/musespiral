"""读章端点 Studio 契约测试（2026-11-24 源中枢重设计批 A4）。

GET /api/book/chapter?sourceUrl=&bookUrl=&chapterUrl=：
  - 参数缺失 400
  - 引擎缺席 → 200 status:"absent"（与 info/toc 同语义）
  - mock 引擎（MUSESPIRAL_ENGINE_MOCK=1）→ 200 status:"ok" + title/content/chars
  - 超长正文截断（truncated:true）
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio

@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))

@pytest.fixture
def server(tmp_path: Path):
    root = tmp_path / "articles"
    root.mkdir()
    httpd = studio.make_server(root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)
        from musespiral.studio.actions import _reset_runner

        _reset_runner()

def _get(server, path: str):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(data)
    except json.JSONDecodeError:
        return resp.status, data

def test_chapter_requires_all_params(server) -> None:
    code, body = _get(server, "/api/book/chapter?sourceUrl=https://s")
    assert code == 400 and "chapterUrl" in body["error"]

def test_chapter_absent_when_engine_down(server, monkeypatch) -> None:
    """引擎缺席 → 200 absent。

    **必须同时打桩 `health` 与 `content`**，只钉 `available` 不够：
      - `engine_kind()` 每次现做探活（`BookEngineClient().health()`），真打会去请求本机
        8792 的 `/health`（3s 超时）——不致命，但用例耗时随本机引擎在不在漂移
        （实测 2.2s ~ 5.4s），失败信息也会随环境变；
      - mock 关、JVM 不可用、浏览器不可用时 `get_engine_client()` 仍返回真
        `BookEngineClient`，于是本用例会真去请求 `/book/content`（`CALL_TIMEOUT=60`），
        而本文件的 HTTP 客户端只等 10s——引擎在线但慢一点（本机实测三次探活有两次
        >5s）就报 TimeoutError 而不是断言失败。
    两处打桩把「引擎缺席」变成真前提，也把这条用例从本机引擎彻底封闭出来。
    """
    monkeypatch.delenv("MUSESPIRAL_ENGINE_MOCK", raising=False)
    from musespiral.infra import bookengine, engine_select
    monkeypatch.setattr(bookengine.BookEngineClient, "available", lambda self: False)
    monkeypatch.setattr(engine_select, "_browser_ready", lambda: False)
    monkeypatch.setattr(bookengine.BookEngineClient, "health",
                        lambda self: {"ok": False, "absent": True, "error": "打桩：引擎缺席"})
    monkeypatch.setattr(
        bookengine.BookEngineClient, "content",
        lambda self, s, b, c: (_ for _ in ()).throw(
            bookengine.BookEngineUnavailable("打桩：引擎缺席")),
    )
    code, body = _get(server,
        "/api/book/chapter?sourceUrl=https://s&bookUrl=https://b&chapterUrl=https://c")
    assert code == 200 and body["status"] == "absent"

def test_chapter_mock_engine_returns_content(server, monkeypatch) -> None:
    monkeypatch.setenv("MUSESPIRAL_ENGINE_MOCK", "1")
    code, body = _get(server,
        "/api/book/chapter?sourceUrl=https://s&bookUrl=https://b&chapterUrl=https://mock.example/book/1/c3")
    assert code == 200 and body["status"] == "ok"
    assert body["content"] and body["chars"] == len(body["content"])
    assert "第 3 章" in body["title"]
    assert body["truncated"] is False

def test_chapter_truncates_oversize(server, monkeypatch) -> None:
    monkeypatch.setenv("MUSESPIRAL_ENGINE_MOCK", "1")
    from musespiral.infra import bookengine
    big = "长" * (300_000)
    monkeypatch.setattr(bookengine.BookEngineClient, "content",
                        lambda self, s, b, c: {"ok": True, "title": "超长", "content": big})
    code, body = _get(server,
        "/api/book/chapter?sourceUrl=https://s&bookUrl=https://b&chapterUrl=https://c")
    assert code == 200 and body["truncated"] is True
    assert body["chars"] == 200_000
