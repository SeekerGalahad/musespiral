"""移动端 /m 静态面专项测试（Wave E E-S3，2026-12-11）。

设计正典=《musespiral-WaveE-移动端传书与碎片捕获-详细设计-2026-12-10》§5.1
E-S3 行 + §3.2 端点表静态面。验收口径：

  - 主站与窄门两站同享：`/m`、`/manifest.webmanifest`、`/sw.js`、
    `/assets/mobile.{js,css}`、`/mobile-icon-{192,512}.png` 全部 200 且
    Content-Type 正确（窄门 `/assets/mobile.*` 走 capture_actions.static_face
    的 MOBILE_ASSET_PREFIX 分支——E-S3 交付产物后的首测）；
  - **零外部 CDN**：mobile.html / mobile.js / mobile.css / sw.js /
    manifest.webmanifest 内不出现 `http(s)://` 外域引用与协议相对 `//`；
    sw.js 不 importScripts 远端脚本；
  - manifest 合法：JSON 对象、start_url=/m、share_target 动作 POST /m
    multipart、文件接收面覆盖 txt/epub/md、图标文件真实存在；
  - 窄门外路径（/api/settings）仍 404（静态面不放松白名单纪律）。

零出网：只连 127.0.0.1；令牌走环境变量确定性注入（不回显明文）。
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import pytest

from musespiral import studio
from musespiral.infra import capture_auth
from musespiral.studio import capture_actions
from musespiral.studio.security import _StudioContext

STUDIO_DIR = Path(capture_actions.__file__).resolve().parent
MOBILE_FILES = [
    STUDIO_DIR / "mobile.html",
    STUDIO_DIR / "assets" / "mobile.js",
    STUDIO_DIR / "assets" / "mobile.io.js",
    STUDIO_DIR / "assets" / "mobile.css",
    STUDIO_DIR / "assets" / "sw.js",
    STUDIO_DIR / "assets" / "manifest.webmanifest",
]
# 零外联红线（与 scripts/build_ui.verify_dist 的 dist 门同口径；mobile 面自守）
_EXT_URL_RE = re.compile(r"https?://[a-zA-Z0-9]")
_PROTO_REL_SRC_RE = re.compile(r"""(?:src|href|action)\s*=\s*["']//""")


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    capture_auth.reset_pair_state()
    return home


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "articles"
    r.mkdir()
    return r


@pytest.fixture
def main_server(root: Path) -> studio.ThreadingHTTPServer:
    httpd = studio.make_server(root, port=0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


@pytest.fixture
def lan_server(root: Path) -> studio.ThreadingHTTPServer:
    httpd = studio.make_lan_drop_server(_StudioContext(root=root), "127.0.0.1", 0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=2)


def _get(server: studio.ThreadingHTTPServer, path: str) -> tuple[int, str, bytes]:
    import http.client

    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read()
    out = (resp.status, resp.getheader("Content-Type") or "", body)
    conn.close()
    return out


# ── 两站静态面契约 ───────────────────────────────────────────────────

FACES: list[tuple[str, str]] = [
    ("/m", "text/html"),
    ("/manifest.webmanifest", "application/manifest+json"),
    ("/sw.js", "application/javascript"),
    ("/assets/mobile.js", "application/javascript"),
    ("/assets/mobile.io.js", "application/javascript"),
    ("/assets/mobile.css", "text/css"),
    ("/mobile-icon-192.png", "image/png"),
    ("/mobile-icon-512.png", "image/png"),
]


@pytest.mark.parametrize("path,ctype_prefix", FACES)
def test_mobile_static_face_served_on_both_stations(
    main_server, lan_server, path: str, ctype_prefix: str
) -> None:
    """主站 + 窄门同享移动静态面（含窄门 /assets/mobile.* 的 E-S3 修复分支）。"""
    for server in (main_server, lan_server):
        code, ctype, body = _get(server, path)
        assert code == 200, f"{path} @窄门/主站 → {code}"
        assert ctype.startswith(ctype_prefix), ctype
        assert body, "静态面不允许空体"


def test_lan_drop_outside_path_still_404(lan_server) -> None:
    """静态面落地不放松窄门白名单：/api/settings 仍 404（先于 401，不泄漏存在性）。"""
    assert _get(lan_server, "/api/settings")[0] == 404


# ── 零外部 CDN（文件面红线，机器门）──────────────────────────────────

@pytest.mark.parametrize(
    "path", [str(p.relative_to(STUDIO_DIR)) for p in MOBILE_FILES]
)
def test_mobile_files_zero_external_cdn(path: str) -> None:
    """mobile 五产物无外域 http(s)://、无协议相对 src/href、sw 无 importScripts。"""
    text = (STUDIO_DIR / path).read_text(encoding="utf-8")
    assert not _EXT_URL_RE.search(text), f"{path} 含外链 URL（零外部 CDN 红线）"
    assert not _PROTO_REL_SRC_RE.search(text), f"{path} 含协议相对引用（零外部 CDN 红线）"
    if path.endswith("sw.js"):
        assert "importScripts" not in text, "sw.js 禁止 importScripts 远端脚本"


def test_mobile_html_references_only_local_assets() -> None:
    """壳只引用同源 assets/mobile.{css,js} 与 /manifest.webmanifest。"""
    html = (STUDIO_DIR / "mobile.html").read_text(encoding="utf-8")
    refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", html)
    assert set(refs) == {"/assets/mobile.css", "/assets/mobile.js", "/manifest.webmanifest"}, refs


# ── manifest 与 share_target 形状（Web Share Target 接收文件与文本）──

def test_manifest_shape_and_share_target() -> None:
    raw = (STUDIO_DIR / "assets" / "manifest.webmanifest").read_text(encoding="utf-8")
    man = json.loads(raw)
    assert isinstance(man, dict)
    assert man["start_url"] == "/m"
    assert man["scope"] == "/"
    st = man["share_target"]
    assert st["action"] == "/m" and st["method"] == "POST"
    assert st["enctype"] == "multipart/form-data"
    accept = st["params"]["files"][0]["accept"]
    assert set(accept) >= {"text/plain", "text/markdown", "application/epub+zip"}
    for key in ("title", "text", "url"):
        assert st["params"][key] == key
    for icon in man["icons"]:
        route = "/" + icon["src"].lstrip("/")
        spec = capture_actions.STATIC_FILES.get(route)
        assert spec is not None, f"manifest 图标路由未在静态面注册: {route}"
        target = (STUDIO_DIR / spec[0]).resolve()
        assert target.is_relative_to(STUDIO_DIR) and target.is_file(), icon["src"]
        assert spec[1] == icon["type"]


def test_sw_share_target_flow_uses_pair_url_and_local_api() -> None:
    """sw.js：拦截 POST /m（share_target action）→ 转发本地上传/捕获端点。"""
    sw = (STUDIO_DIR / "assets" / "sw.js").read_text(encoding="utf-8")
    assert "request.method === 'POST'" in sw and "pathname === '/m'" in sw
    assert "/api/localbook/upload" in sw and "/api/capture/item" in sw
    assert "formData()" in sw  # multipart 提取（设计 §二 D-3 裁决）
