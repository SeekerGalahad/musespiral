"""Wave B-2 B2-S1 测试共用夹具与请求工具（非 test_ 前缀：不被收集）。

两个测试模块共用：
  - `test_wave_b2_backend.py`：L2/L3 纯逻辑与 annotate/editor/compose 服务面；
  - `test_wave_b2_api.py`：两条新 POST 端点的 HTTP 行为与契约三锁。

隔离纪律：`MUSESPIRAL_HOME` 与 Studio 工作区全在 tmp_path；真实回环服务器
（127.0.0.1，端口 0）；LLM 一律替身——零出网零计费。
"""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from musespiral import studio

HEAD = "---\ntitle: 专栏样例\nstatus: drafted\n---\n"
BODY = "\n第一段：背景与动机。\n\n第二段：实测延迟降低了 42%。\n"


@pytest.fixture(autouse=True)
def isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
def article(studio_root: Path) -> Path:
    path = studio_root / "demo.md"
    path.write_text(HEAD + BODY, encoding="utf-8")
    return path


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


def request(server, method: str, path: str, body: dict | None = None):
    """回环真实请求 → (status, content_type, json|bytes)。"""
    _host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    ctype = resp.getheader("Content-Type", "")
    conn.close()
    try:
        return resp.status, ctype, json.loads(raw)
    except json.JSONDecodeError:
        return resp.status, ctype, raw


def add_text_material(title: str, text: str) -> dict:
    """落一条 text 素材（隔离 home 内），返回素材行。"""
    from musespiral.core.materials import model as mat_model
    from musespiral.services import materials_service

    return materials_service.add_material(
        mat_model.make_material(
            mtype="text",
            source_id="manual",
            uri=f"https://example.org/{title}",
            title=title,
            payload={"text": text},
            fetched_at="2026-12-08T00:00:00Z",
        )
    )
