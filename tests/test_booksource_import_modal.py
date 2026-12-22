"""R4 导入弹窗 import-modal 测试（书源实弹修复与导入弹窗设计 §三 2026-11-19）。

Wave 4 旧版 ui.js（books.js/sources.js）退役并迁入 TypeScript 前端后，原
/*__IM_BEGIN__*/…/*__IM_END__*/ 哨兵段已随旧壳移除，本文件保留：
  a) 结构断言（读 ui.views/books.html）：弹窗标记锚（三段式=入口 tabs+过滤/列表+
     底部汇总）、虚拟滚动容器、importKeep 三开关。
  b) API 回环断言（真实回环服务器 + http.client）：POST /api/booksource/import
     请求形状（confirm 闸 400 / 书源包 items+skipped+counts.dupUrls / 非书源
     包 kind=theme+message+空 items）→ POST import_apply（selections 落库 +
     deduped_from/stored 透明计数）→ GET /api/booksource 见新源。
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio

UI = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "ui.html"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


@pytest.fixture
def server(studio_root: Path):
    httpd = studio.make_server(studio_root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _req(server, method: str, path: str, body: dict | None = None):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    payload = None
    headers = {}
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    return resp.status, data


# ══ a) 结构断言（构建产物锚）════════════════════════════════


def test_modal_markup_three_stage_anchors() -> None:
    """三段式弹窗标记：入口 tabs + 过滤/列表（D1 容器）+ 底部汇总。
    ARCH-1：骨架源在 ui.views/books.html（壳内为懒注入占位）。"""
    src = (UI.parent / "ui.views" / "books.html").read_text(encoding="utf-8")
    assert 'id="im"' in src and 'modal im-modal' in src  # modal overlay（非 drawer）
    assert 'id="im-open"' in src and "导入书源" in src  # 订阅态入口
    assert 'data-imtab="paste"' in src and 'data-imtab="url"' in src and 'data-imtab="file"' in src
    assert 'accept=".json,application/json"' in src  # 文件入口 accept 约束
    assert 'id="im-text"' in src and 'id="im-url-in"' in src and 'id="im-file-in"' in src
    assert 'id="im-kw"' in src and 'id="im-stat"' in src and 'id="im-groups"' in src
    assert 'id="im-selall"' in src and 'id="im-selall-t"' in src  # D3 全选(当前筛选)
    assert 'id="im-list"' in src and 'id="im-canvas"' in src  # D1 虚拟滚动容器
    assert 'id="im-keep-name"' in src and 'id="im-keep-group"' in src and 'id="im-keep-enable"' in src
    assert 'id="im-sum"' in src and 'id="im-apply"' in src  # D7 汇总+导入钮
    assert 'id="im-warn"' in src  # D8 黄条
    assert 'id="im-close"' in src and 'id="im-cancel"' in src


# ══ b) API 回环断言（真实服务器：前端发出的请求形状逐一到端）══


def test_import_preview_loopback_booksource_and_theme(server) -> None:
    """POST import：confirm 闸 400 / 书源包三态+skipped+dupUrls / 非书源包 kind+message。"""
    pkg = json.dumps([
        {"bookSourceName": "A", "bookSourceGroup": "玄幻", "bookSourceUrl": "https://a.com"},
        {"bookSourceName": "A-镜像", "bookSourceGroup": "玄幻", "bookSourceUrl": "https://a.com"},  # 重复 URL
        {"bookSourceName": "B", "bookSourceGroup": "都市", "bookSourceUrl": "https://b.com"},
        {"bookSourceName": "脏源"},  # 缺 URL → skipped
    ], ensure_ascii=False)
    st, d = _req(server, "POST", "/api/booksource/import",
                 {"text_or_url": pkg})  # 无 confirm → 闸门
    assert st == 400, "缺 confirm 必须 400（人审闸门）"
    st, d = _req(server, "POST", "/api/booksource/import", {"confirm": True, "text_or_url": pkg})
    assert st == 200 and d["ok"] is True and d["kind"] == "bookSource"
    assert len(d["items"]) == 3
    assert d["counts"]["dupUrls"] == 1, "同 URL 两条应计 1 重复"
    assert len(d["skipped"]) == 1 and "bookSourceUrl" in d["skipped"][0]["reason"]
    assert {i["status"] for i in d["items"]} == {"isNew"}
    # D8 契约：主题包 items 空 + 类型化 message + ok 仍 True
    theme = json.dumps([{"themeName": "墨水", "accentColor": "#111"}], ensure_ascii=False)
    st, d = _req(server, "POST", "/api/booksource/import", {"confirm": True, "text_or_url": theme})
    assert st == 200 and d["ok"] is True and d["kind"] == "theme"
    assert d["items"] == [] and "只支持书源" in d["message"]


def test_import_apply_loopback_selections_and_dedup(server) -> None:
    """POST import_apply：selections 按 URL 落库 + stored/deduped_from 透明 → GET 见新源。"""
    pkg = json.dumps([
        {"bookSourceName": "A", "bookSourceGroup": "玄幻", "bookSourceUrl": "https://a.com"},
        {"bookSourceName": "A-镜像", "bookSourceGroup": "玄幻", "bookSourceUrl": "https://a.com"},
        {"bookSourceName": "B", "bookSourceGroup": "都市", "bookSourceUrl": "https://b.com"},
    ], ensure_ascii=False)
    body = {
        "confirm": True,
        "text_or_url": pkg,
        "selections": [
            {"bookSourceUrl": "https://a.com", "selected": True},
            {"bookSourceUrl": "https://b.com", "selected": False},
        ],
        "keep_name": False, "keep_group": False, "keep_enable": False,
    }
    st, d = _req(server, "POST", "/api/booksource/import_apply", body)
    assert st == 200 and d["ok"] is True and d["kind"] == "bookSource"
    # 后端口径：deduped_from=落库前被选中的条目数（a.com 两条重复都算选择命中），
    # stored=按 URL 去重后实际落库数——「选择 2 条 · 去重后落库 1」透明计数
    assert d["deduped_from"] == 2
    assert d["stored"] == 1 and d["imported"] == ["https://a.com"]
    assert d["skipped"] == ["https://b.com"]
    # apply 后书源视图面刷新的数据源（GET /api/booksource）可见新源
    st, d = _req(server, "GET", "/api/booksource")
    assert st == 200
    urls = [s["bookSourceUrl"] for s in d["sources"]]
    assert "https://a.com" in urls and "https://b.com" not in urls
