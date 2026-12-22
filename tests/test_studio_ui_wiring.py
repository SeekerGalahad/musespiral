"""M3 多模态 + B4a 采集前端接线测试（第二十一期前端接线批）。

两层断言（任务书口径=「结构断言+API 调用断言」）：
  a) 结构断言（读构建产物 ui.html，沿 test_studio_ui.py 惯例）：七项交付的关键
     结构锚——上传三入口与二进制旁路字面量（F59）/灯箱 DOM 与键盘字面量
     （F60，即 A 正典 T60-4 结构锚）/登记模态调用体（F61）/集合轨五动作调用
     体（F62）/标签 chips+datalist+窄门调用（F63，含 12 上限琥珀提示）/搜索
     防抖 300+mark 高亮+×清空钮（F64，即 A 正典 T64-4 结构锚）/B4a rss 第四型
     与剪藏/爬取入口（preview→adopt 确认闸字面量）。
  b) API 调用断言（真实回环服务器 + http.client，tmp_path 与 MUSESPIRAL_HOME 全
     隔离）：UI 发出的真实请求形状逐一到端——upload 二进制旁路（?confirm=1
     query 特判）、register 表单体与 dedup、collections create/add/remove、
     triage tags 全量替换、?tag=/?q= 过滤与 tags 频次表、file 双 variant、
     clip/crawl 提交期 URL 门（IP 字面量 400 零网络）。
后端全量契约（T59-T69）由 GA/GB 批测试持有；本文件只锁「前端面调用的形状」。
"""
from __future__ import annotations

import http.client
import io
import json
import threading
from pathlib import Path

import pytest
from PIL import Image as _Image

from musespiral import studio

UI = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "ui.html"
# M1 前端多文件化（2026-11-18）：JS/CSS 结构标记在 assets/core.js|core.css
_CORE_JS = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "assets" / "core.js"
_CORE_CSS = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "assets" / "core.css"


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


def _png(size=(60, 30)) -> bytes:
    img = _Image.new("RGB", size, (120, 40, 200))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _req(server, method: str, path: str, body: bytes | dict | None = None,
         ctype: str = "application/json"):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if isinstance(body, dict) else body
        headers["Content-Type"] = ctype
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        data = json.loads(raw) if raw[:1] in (b"{", b"[") else raw
    except json.JSONDecodeError:
        data = raw
    return resp.status, dict(resp.getheaders()), data


def _source() -> str:
    assert UI.exists(), f"构建产物缺失: {UI}"
    return UI.read_text(encoding="utf-8")


def _views_js() -> str:
    """M3（2026-11-19）：九视图产物合并（views/*.js 全部拼接）。

    拆分后视图专属的 render*/bind* 字面量搬出 core.js 进 assets/views/<view>.js，
    断言「某字面量存在于前端某处」应读 core+全部 views 的合并面。
    """
    parts = [_CORE_JS.read_text(encoding="utf-8")]
    vdir = _CORE_JS.parent / "views"
    if vdir.is_dir():
        parts.extend(p.read_text(encoding="utf-8") for p in sorted(vdir.glob("*.js")))
    return "\n".join(parts)


def _shell_js() -> str:
    """壳+core.js+views/*.js 合并视图（HTML 静态标记与 JS 标记混断言）。"""
    return _source() + "\n" + _views_js()


def _shell_js_css() -> str:
    """壳+core.js+全部 CSS（core.css+views/*.css，ARCH-1 ② 合并域）混断言。"""
    css = _CORE_CSS.read_text(encoding="utf-8")
    vdir = _CORE_CSS.parent / "views"
    if vdir.is_dir():
        css += "\n" + "\n".join(
            p.read_text(encoding="utf-8") for p in sorted(vdir.glob("*.css")))
    return _shell_js() + "\n" + css


# ══ a) 结构断言（构建产物锚）════════════════════════════
















# ══ b) API 调用断言（UI 请求形状到端）══════════════════


def test_ui_upload_binary_bypass_roundtrip(server) -> None:
    """F59：UI 的二进制旁路请求形状（query confirm=1 + 原始字节 body + name 参数）。"""
    png = _png()
    status, _, data = _req(
        server, "POST",
        "/api/materials/upload?confirm=1&name=" + __import__("urllib.parse", fromlist=["quote"]).quote("测试图.png"),
        body=png, ctype="application/octet-stream")
    assert status == 200 and data["ok"] is True
    assert data["material"]["type"] == "image"
    assert data["material"]["origin"]["source_id"] == "upload"
    assert data["dedup"] is False and data["thumb_ready"] is True
    # 缺 confirm → 400 同文案（UI 不放宽闸门）
    status, _, data = _req(server, "POST", "/api/materials/upload?name=x.png", body=png,
                           ctype="application/octet-stream")
    assert status == 400 and "confirm" in data["error"]
    mid = None
    status, _, lst = _req(server, "GET", "/api/materials?source=upload")
    assert status == 200 and lst["total"] == 1
    mid = lst["items"][0]["id"]
    # 灯箱两态 src 形状：thumb=WebP 缩略、full=原 PNG
    status, hdrs, body = _req(server, "GET", f"/api/materials/file?id={mid}&variant=thumb")
    assert status == 200 and hdrs["Content-Type"] == "image/webp"
    assert "immutable" in hdrs.get("Cache-Control", "")
    status, _, body = _req(server, "GET", f"/api/materials/file?id={mid}&variant=full")
    assert status == 200 and bytes(body)[:4] == b"\x89PNG"


def test_ui_register_video_shape_and_dedup(server) -> None:
    """F61：UI 表单体 {url,title,note,confirm} → dedup 幂等。"""
    body = {"url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "title": "", "note": "参考素材", "confirm": True}
    status, _, data = _req(server, "POST", "/api/materials/register", body)
    assert status == 200 and data["material"]["type"] == "video"
    assert data["material"]["payload"]["meta"]["platform"] == "bilibili"
    status, _, data2 = _req(server, "POST", "/api/materials/register", body)
    assert status == 200 and data2["dedup"] is True
    # UI 前端预检镜像的服务端门：非 http(s) → 400
    status, _, data3 = _req(server, "POST", "/api/materials/register",
                            {"url": "ftp://x/v", "confirm": True})
    assert status == 400


def test_ui_collections_and_tags_query_shapes(server) -> None:
    """F62/F63：create→add→?collection= 过滤→remove；triage tags 全量替换→?tag= 与频次表。"""
    png = _png()
    _, _, up = _req(server, "POST", "/api/materials/upload?confirm=1&name=a.png",
                    body=png, ctype="application/octet-stream")
    mid = up["material"]["id"]
    status, _, coll = _req(server, "POST", "/api/materials/collections",
                           {"action": "create", "name": "封面备选", "color": "jade", "confirm": True})
    assert status == 200
    cid = coll["collection"]["id"]
    status, _, coll = _req(server, "POST", "/api/materials/collections",
                           {"action": "add", "id": cid, "member_ids": [mid], "confirm": True})
    assert status == 200 and coll["collection"]["member_count"] == 1
    # 集合页过滤参数（UI matQS 拼参形状）
    status, _, lst = _req(server, "GET", f"/api/materials?collection={cid}&limit=500")
    assert status == 200 and lst["total"] == 1 and lst["items"][0]["id"] == mid
    # 标签窄门：全量替换语义（UI tagSet 调用形状）
    # 服务端规范化（A §1.2）：空白转连字符——"b 站" 存为 "b-站"（预览即承诺语义）
    status, _, tri = _req(server, "POST", "/api/materials/triage",
                          {"id": mid, "tags": ["封面-素材", "b 站"], "confirm": True})
    assert status == 200 and tri["triage"]["tags"] == ["封面-素材", "b-站"]
    status, _, lst = _req(server, "GET", "/api/materials?tag=" + __import__(
        "urllib.parse", fromlist=["quote"]).quote("封面-素材"))
    assert status == 200 and lst["total"] == 1
    # 频次表（datalist 建议层数据面）
    status, _, tags = _req(server, "GET", "/api/materials/tags")
    assert status == 200 and {t["name"] for t in tags["tags"]} >= {"封面-素材", "b-站"}
    # remove 差集（UI collTg 反勾选形状）
    status, _, coll = _req(server, "POST", "/api/materials/collections",
                           {"action": "remove", "id": cid, "member_ids": [mid], "confirm": True})
    assert status == 200 and coll["collection"]["member_count"] == 0


def test_ui_search_q_cross_modal_shape(server) -> None:
    """F64：?q= 跨模态（正文/标签/meta 域）+ total 不随 limit 缩水（截断可见性数据面）。"""
    png = _png()
    _, _, up = _req(server, "POST", "/api/materials/upload?confirm=1&name=shot.png",
                    body=png, ctype="application/octet-stream")
    mid = up["material"]["id"]
    _req(server, "POST", "/api/materials/triage",
         {"id": mid, "tags": ["雷达图"], "confirm": True})
    # 标签域命中（跨模态：q 搜 triage.tags）
    status, _, lst = _req(server, "GET", "/api/materials?q=" + __import__(
        "urllib.parse", fromlist=["quote"]).quote("雷达图"))
    assert status == 200 and lst["total"] == 1
    # meta 域拍平可搜（platform=upload 图？非 video——用 sha256 前缀搜 meta 域）
    sha12 = up["material"]["payload"]["meta"]["sha256"][:12]
    status, _, lst = _req(server, "GET", "/api/materials?q=" + sha12)
    assert status == 200 and lst["total"] == 1
    # 与 type 正交 AND（image ∧ 雷达图）
    status, _, lst = _req(server, "GET", "/api/materials?type=image&q=" + __import__(
        "urllib.parse", fromlist=["quote"]).quote("雷达图"))
    assert status == 200 and lst["total"] == 1
    status, _, lst = _req(server, "GET", "/api/materials?type=video&q=" + __import__(
        "urllib.parse", fromlist=["quote"]).quote("雷达图"))
    assert status == 200 and lst["total"] == 0


def test_ui_clip_crawl_submit_gate_zero_network(server) -> None:
    """B4a：UI 入口提交期 URL 门——IP 字面量/回环 400 零网络（E2E-5 语义，UI 预检镜像）。"""
    for path in ("/api/ingest/clip", "/api/ingest/crawl"):
        status, _, data = _req(server, "POST", path,
                               {"action": "preview", "url": "http://127.0.0.1:8766/x", "confirm": True})
        assert status == 400, path
        status, _, data = _req(server, "POST", path, {"url": "http://127.0.0.1:8766/x", "confirm": True})
        assert status == 400, path
        status, _, data = _req(server, "POST", path, {"url": "not-a-url", "confirm": True})
        assert status == 400, path
