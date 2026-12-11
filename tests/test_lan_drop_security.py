"""捕获窄门安全对抗测试（Wave E E-S2，2026-12-10）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§3.1 L4
/ §3.2 作用域矩阵 / §二 D-2/D-3/D-8。验收口径（窄门独立端口）：

  - 窄门 `/api/settings`、`/api/capture/config` → **404**（白名单外恒 404，先于
    401 判定——不泄漏「这个路径存在」）；
  - 无 Token / 无效 Token → **401**；
  - 超限（JSON >512 KiB / 媒体 >8 MiB / 传书 >64 MiB）→ **413，未读 body**——
    用裸 socket 发「声明超大 Content-Length 但零 body」，若服务端读了 body 会
    卡死超时，拿到 413 即证明「未读即拒」；
  - 恶意 Origin（未登记）→ **403**；白名单 Origin → 放行且**绝不回 `*`**；
  - 一次性配对码单次消费；/m 静态面缺产物 → 404（产物归 E-S3）。

主站 `127.0.0.1:8766` 覆盖：回环免密（capture GET 无 Token 可读）、OPTIONS 仅对
捕获面开放预检（其余 405）。零出网：只连 127.0.0.1。
"""
from __future__ import annotations

import hashlib
import http.client
import json
import socket
import threading
from pathlib import Path
from urllib.parse import quote

import pytest

from musespiral import studio
from musespiral.infra import capture_auth
from musespiral.studio.security import _StudioContext

TOKEN = "ms_cap_" + "A" * 43
SMALL_TXT = "作者：窄门\n\n第一章 甲\n正文一\n\n第二章 乙\n正文二\n\n第三章 丙\n正文三\n"


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setenv("MUSESPIRAL_CAPTURE_TOKEN", TOKEN)  # 确定性令牌（不回显明文）
    capture_auth.reset_pair_state()
    return home


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "articles"
    r.mkdir()
    return r


def _serve(httpd: studio.ThreadingHTTPServer):
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def main_server(root: Path, _isolate_home) -> studio.ThreadingHTTPServer:
    httpd = studio.make_server(root, port=0)
    t = _serve(httpd)
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


@pytest.fixture
def lan_server(root: Path, _isolate_home) -> studio.ThreadingHTTPServer:
    httpd = studio.make_lan_drop_server(_StudioContext(root=root), "127.0.0.1", 0)
    t = _serve(httpd)
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


def _call(
    server: studio.ThreadingHTTPServer,
    method: str,
    path: str,
    *,
    token: str | None = None,
    origin: str | None = None,
    json_body: dict | None = None,
    body: bytes | None = None,
    ctype: str | None = None,
) -> tuple[int, dict, bytes]:
    """一次常规 HTTP 请求 → (状态码, 响应头小写字典, body)。4xx/5xx 不抛。"""
    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if origin:
        headers["Origin"] = origin
    payload = body
    if json_body is not None:
        payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if ctype:
        headers["Content-Type"] = ctype
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    hdrs = {k.lower(): v for k, v in resp.getheaders()}
    code = resp.status
    conn.close()
    return code, hdrs, data


def _raw_status(server: studio.ThreadingHTTPServer, request: bytes) -> int:
    """裸 socket 发原始请求 → 状态码（声明超大 Content-Length 但零 body，验证未读即拒）。"""
    _, port = server.server_address[:2]
    sock = socket.create_connection(("127.0.0.1", port), timeout=8)
    sock.settimeout(8)
    try:
        sock.sendall(request)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
    finally:
        sock.close()
    return int(buf.split(b" ", 2)[1])


# ── 窄门：404 / 401 / 413 / 403 ─────────────────────────────────────


def test_lan_drop_whitelist_outside_paths_404(lan_server) -> None:
    """白名单外路径恒 404——且**先于** 401（无 Token 也 404，不泄漏路径存在性）。"""
    assert _call(lan_server, "GET", "/api/settings")[0] == 404
    assert _call(lan_server, "GET", "/api/settings", token=TOKEN)[0] == 404
    assert _call(lan_server, "GET", "/api/meta")[0] == 404
    assert _call(lan_server, "GET", "/api/capture/config", token=TOKEN)[0] == 404
    assert _call(lan_server, "POST", "/api/capture/config", token=TOKEN, json_body={"confirm": True})[0] == 404


def test_lan_drop_requires_bearer_401(lan_server) -> None:
    """无/错 Token → 401（ping/recent/item/media/upload 数据面全线）。"""
    assert _call(lan_server, "GET", "/api/capture/ping")[0] == 401
    assert _call(lan_server, "GET", "/api/capture/ping", token="ms_cap_" + "B" * 43)[0] == 401
    assert _call(lan_server, "GET", "/api/mobile/recent")[0] == 401
    assert _call(lan_server, "POST", "/api/capture/item", json_body={"confirm": True, "text": "x"})[0] == 401
    assert _call(lan_server, "POST", "/api/capture/media?confirm=1", body=b"\x89PNG")[0] == 401
    assert _call(lan_server, "POST", "/api/localbook/upload?confirm=1&name=a.txt", body=b"x")[0] == 401


def test_lan_drop_item_oversize_413_unread_body(lan_server) -> None:
    """JSON 体 >512 KiB → 413，且未读 body（零 body 也即时返 413，不阻塞）。"""
    raw = (
        "POST /api/capture/item HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {512 * 1024 + 1}\r\n\r\n"
    ).encode()
    assert _raw_status(lan_server, raw) == 413


def test_lan_drop_upload_and_media_oversize_413_unread_body(lan_server) -> None:
    """>64 MiB 传书 / >8 MiB 媒体 → 413，同样未读 body。"""
    up = (
        "POST /api/localbook/upload?confirm=1&name=big.txt HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/octet-stream\r\n"
        f"Content-Length: {64 * 1024 * 1024 + 1}\r\n\r\n"
    ).encode()
    assert _raw_status(lan_server, up) == 413
    media = (
        "POST /api/capture/media?confirm=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/octet-stream\r\n"
        f"Content-Length: {8 * 1024 * 1024 + 1}\r\n\r\n"
    ).encode()
    assert _raw_status(lan_server, media) == 413


def test_lan_drop_malicious_origin_403(lan_server) -> None:
    """未登记 Origin → 403（即便 Token 正确）。"""
    code, _, data = _call(
        lan_server, "GET", "/api/capture/ping", token=TOKEN, origin="http://evil.example"
    )
    assert code == 403 and json.loads(data)["ok"] is False


def test_lan_drop_whitelisted_origin_allowed_no_wildcard(lan_server) -> None:
    """白名单 Origin 放行且回显自身而非 `*`；未登记仍 403。"""
    capture_auth.save_capture_config(["http://ext.example"])
    code, hdrs, _ = _call(
        lan_server, "GET", "/api/capture/ping", token=TOKEN, origin="http://ext.example"
    )
    assert code == 200
    assert hdrs.get("access-control-allow-origin") == "http://ext.example"
    assert hdrs.get("access-control-allow-origin") != "*"
    assert _call(lan_server, "GET", "/api/capture/ping", token=TOKEN, origin="http://evil.example")[0] == 403


def test_lan_drop_pair_flow_and_single_consume(lan_server) -> None:
    """一次性配对码换 Token；二次消费同码 → 401；错误码 → 401。"""
    code = capture_auth.new_pair_code()
    status, _, data = _call(lan_server, "POST", "/api/capture/pair", json_body={"confirm": True, "code": code})
    assert status == 200
    payload = json.loads(data)
    assert payload["ok"] is True and payload["token"] == TOKEN
    assert payload["token_hint"].startswith("ms_cap_***") and TOKEN not in payload["token_hint"]
    assert _call(lan_server, "POST", "/api/capture/pair", json_body={"confirm": True, "code": code})[0] == 401
    assert _call(lan_server, "POST", "/api/capture/pair", json_body={"confirm": True, "code": "ZZZZZZ"})[0] == 401
    # confirm 闸门：缺 confirm → 400
    assert _call(lan_server, "POST", "/api/capture/pair", json_body={"code": code})[0] == 400


def test_lan_drop_pair_rate_limited(lan_server) -> None:
    """配对面 5 req/min：第 6 发命中 429（附 Retry-After）。"""
    codes = [
        _call(lan_server, "POST", "/api/capture/pair", json_body={"confirm": True, "code": "ZZZZZZ"})[0]
        for _ in range(6)
    ]
    assert 429 in codes, codes


def test_lan_drop_upload_streams_registers_and_dedups(lan_server, tmp_path: Path) -> None:
    """真实流式传书（小 .txt）→ 200 入架；同内容重传 deduplicated=True。"""
    data = SMALL_TXT.encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    status, _, body = _call(
        lan_server, "POST", f"/api/localbook/upload?confirm=1&name={quote('窄门书.txt')}",
        token=TOKEN, body=data, ctype="application/octet-stream",
    )
    assert status == 200
    out = json.loads(body)
    assert out["ok"] is True and out["deduplicated"] is False
    assert out["book"]["id"] == sha[:12] and out["book"]["chapters"] == 3
    # 临时 .tmp 已原子转正，uploaded/ 下无残留
    from musespiral.services import localbook_service as svc

    assert list(svc.uploaded_dir().glob(".tmp-*")) == []
    again = _call(
        lan_server, "POST", f"/api/localbook/upload?confirm=1&name={quote('副本.txt')}",
        token=TOKEN, body=data, ctype="application/octet-stream",
    )
    assert json.loads(again[2])["deduplicated"] is True


def test_lan_drop_upload_bad_suffix_and_fake_epub(lan_server) -> None:
    """后缀非法 → 400；假 EPUB（非 ZIP 魔数）→ 415。"""
    assert _call(
        lan_server, "POST", "/api/localbook/upload?confirm=1&name=bad.mp4",
        token=TOKEN, body=b"\x00\x01", ctype="application/octet-stream",
    )[0] == 400
    assert _call(
        lan_server, "POST", "/api/localbook/upload?confirm=1&name=fake.epub",
        token=TOKEN, body=b"not a zip at all", ctype="application/octet-stream",
    )[0] == 415


def test_lan_drop_mobile_static_face_missing_404(lan_server) -> None:
    """/m 等静态面产物归 E-S3：缺文件 404；一旦落地则 text/html 200。"""
    code, hdrs, _ = _call(lan_server, "GET", "/m")
    if (Path(studio.__file__).parent / "mobile.html").is_file():
        assert code == 200 and hdrs["content-type"].startswith("text/html")
    else:
        assert code == 404


# ── 主站：回环免密 + OPTIONS 仅捕获面 ───────────────────────────────


def test_main_station_capture_get_is_loopback_open(main_server) -> None:
    """主站回环免密：capture GET 无 Token 可读；config 回令牌掩码不回明文。"""
    code, _, body = _call(main_server, "GET", "/api/capture/ping")
    assert code == 200 and json.loads(body)["ok"] is True
    code, _, body = _call(main_server, "GET", "/api/capture/config")
    assert code == 200
    dumped = body.decode("utf-8")
    assert TOKEN not in dumped and "ms_cap_***" in dumped
    assert _call(main_server, "GET", "/api/mobile/recent")[0] == 200


def test_main_station_options_only_capture_face(main_server) -> None:
    """OPTIONS：捕获面回 204 预检（非通配）；其余路径维持 405。"""
    capture_auth.save_capture_config(["http://ext.example"])
    code, hdrs, _ = _call(main_server, "OPTIONS", "/api/capture/ping", origin="http://ext.example")
    assert code == 204
    assert hdrs.get("access-control-allow-origin") == "http://ext.example"
    assert _call(main_server, "OPTIONS", "/api/settings")[0] == 405
    assert _call(main_server, "OPTIONS", "/api/capture/ping", origin="http://evil.example")[0] == 403


def test_main_station_capture_item_creates_material(main_server) -> None:
    """主站 POST /api/capture/item（confirm + 回环）→ 落一条 text/spark 素材。"""
    code, _, body = _call(
        main_server, "POST", "/api/capture/item",
        json_body={"confirm": True, "kind": "auto", "text": "手机随手记一条灵感"},
    )
    assert code == 200
    out = json.loads(body)
    assert out["ok"] is True and out["material"]["type"] == "text"
    assert out["material"]["payload"]["meta"]["sub_type"] == "spark"
