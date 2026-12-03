"""Wave 2 / W2-A（A2 视觉闭环补齐）单元与契约测试。

覆盖：
- A2.2 `core/visual/cover.py::crop_box_normalized` 与 `crop_resize` 纯函数 + 边界校验；
- A2.2 `POST /api/action/cover` 接受归一化 `crop: {x, y, w, h}` 与 400 校验；
- A2.1 `core/visual/canvas/` 新增 `bili16x10`（1600×1000）/ `vertical9x16`（1080×1920）规格与渲染；
- A2.1/A2.2/A2.3 前端产物 `node --check` 语法检查 + `CoverCropper` 数学行为 + 接线断言。
"""
from __future__ import annotations

import http.client
import json
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from musespiral import studio
from musespiral.core.visual import cover as cover_mod
from musespiral.core.visual.canvas.model import SPECS
from musespiral.core.visual.canvas.templates import REGISTRY
from musespiral.services import cover_service

STUDIO_ASSETS = Path(__file__).resolve().parent.parent / "musespiral" / "studio" / "assets"


def _banded_image(path: Path, size: tuple[int, int] = (900, 900)) -> Path:
    """三色水平条纹图：上 1/3 红、中 1/3 绿、下 1/3 蓝，便于像素级验证裁切位置。"""
    w, h = size
    im = Image.new("RGB", (w, h), (0, 255, 0))
    draw = ImageDraw.Draw(im)
    draw.rectangle([0, 0, w, h // 3], fill=(220, 20, 20))
    draw.rectangle([0, h // 3, w, (2 * h) // 3], fill=(20, 180, 40))
    draw.rectangle([0, (2 * h) // 3, w, h], fill=(20, 60, 220))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def _write_article(root: Path, name: str = "demo.md") -> Path:
    p = root / name
    p.write_text(
        "---\ntitle: 视觉闭环测试\ndigest: 摘要。\n---\n\n首段钩子。\n",
        encoding="utf-8",
    )
    return p


# ── A2.2: crop_box_normalized & crop_resize 纯函数 ──────────────


def test_crop_box_normalized_valid_and_tolerance() -> None:
    assert cover_mod.crop_box_normalized(1000, 1000, (0.0, 0.0, 1.0, 1.0)) == (0, 0, 1000, 1000)
    assert cover_mod.crop_box_normalized(900, 900, (0.0, 0.0, 1.0, 0.3)) == (0, 0, 900, 270)
    # 容忍前端浮点舍入 5e-4 并 clamp 到源图边界
    assert cover_mod.crop_box_normalized(1000, 800, (0.5, 0.5, 0.5004, 0.5004)) == (
        500, 400, 1000, 800
    )


@pytest.mark.parametrize(
    "bad_crop",
    [
        (-0.01, 0.0, 0.5, 0.5),
        (1.0, 0.0, 0.5, 0.5),
        (0.0, 0.0, 0.04, 0.5),
        (0.0, 0.0, 0.5, 0.01),
        (0.6, 0.0, 0.5, 0.5),
        (0.0, 0.6, 0.5, 0.5),
        (float("nan"), 0.0, 0.5, 0.5),
        (0.0, 0.0, float("inf"), 0.5),
        (True, 0.0, 0.5, 0.5),
    ],
)
def test_crop_box_normalized_rejects_invalid(bad_crop) -> None:
    with pytest.raises(ValueError):
        cover_mod.crop_box_normalized(1000, 1000, bad_crop)


def test_crop_resize_selects_top_vs_bottom_vs_center(tmp_path: Path) -> None:
    src = _banded_image(tmp_path / "banded.png", (900, 900))
    article = _write_article(tmp_path)

    # 顶区裁切 → 红色主导
    top_img = cover_mod.generate_cover_image(
        article, route="from-image", platform="mp", image=src, crop=(0.0, 0.0, 1.0, 0.3)
    )
    assert top_img.size == (900, 383)
    r, g, b = top_img.getpixel((450, 190))
    assert r > 180 and g < 60 and b < 60

    # 底区裁切 → 蓝色主导
    bot_img = cover_mod.generate_cover_image(
        article, route="from-image", platform="mp", image=src, crop=(0.0, 0.7, 1.0, 0.3)
    )
    assert bot_img.size == (900, 383)
    r, g, b = bot_img.getpixel((450, 190))
    assert b > 180 and r < 60

    # 缺省 crop=None → 中心裁（绿色主导）
    mid_img = cover_mod.generate_cover_image(
        article, route="from-image", platform="mp", image=src, crop=None
    )
    assert mid_img.size == (900, 383)
    r, g, b = mid_img.getpixel((450, 190))
    assert g > 140 and r < 60

    # 非 from-image 传 crop → ValueError
    with pytest.raises(ValueError, match="from-image"):
        cover_service.generate_cover(
            article, route="title-card", crop=(0.0, 0.0, 0.5, 0.5), write_back=False
        )


# ── A2.2: POST /api/action/cover HTTP 路由测试 ─────────────────


@pytest.fixture
def studio_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "articles"
    root.mkdir()
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    _write_article(root)
    _banded_image(root / "media" / "src.png", (900, 900))
    httpd = studio.make_server(root, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd, root
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _post(server, path: str, body: dict):
    _, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    conn.request("POST", path, body=payload, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, json.loads(raw)


def test_api_action_cover_with_normalized_crop(studio_env) -> None:
    server, root = studio_env
    code, payload = _post(
        server,
        "/api/action/cover",
        {
            "confirm": True,
            "path": "demo.md",
            "route": "from-image",
            "image": "media/src.png",
            "crop": {"x": 0.0, "y": 0.0, "w": 1.0, "h": 0.3},
            "write_back": True,
        },
    )
    assert code == 200, payload
    assert payload == {"ok": True, "cover": "cover.png"}
    out = root / "cover.png"
    assert out.is_file()
    with Image.open(out) as im:
        assert im.size == (900, 383)
        r, g, b = im.getpixel((450, 190))
        assert r > 180 and g < 60 and b < 60
    assert "cover: cover.png" in (root / "demo.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("body_extra", "err_substr"),
    [
        ({"route": "title-card", "crop": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}}, "from-image"),
        ({"route": "from-image", "image": "media/src.png", "crop": [0, 0, 1, 1]}, "对象"),
        ({"route": "from-image", "image": "media/src.png", "crop": {"x": 0, "y": 0, "w": 0.01, "h": 0.5}}, "0.05"),
        ({"route": "from-image", "image": "media/src.png", "crop": {"x": 0.7, "y": 0, "w": 0.5, "h": 0.5}}, "超出"),
        ({"route": "from-image", "image": "media/src.png", "crop": {"x": -0.1, "y": 0, "w": 0.5, "h": 0.5}}, "[0, 1)"),
        ({"route": "from-image", "image": "media/src.png", "crop": {"x": True, "y": 0, "w": 0.5, "h": 0.5}}, "数值"),
    ],
)
def test_api_action_cover_rejects_bad_crop(studio_env, body_extra, err_substr) -> None:
    server, _ = studio_env
    code, payload = _post(
        server,
        "/api/action/cover",
        {"confirm": True, "path": "demo.md", **body_extra},
    )
    assert code == 400, payload
    assert err_substr in payload["error"]


# ── A2.1: 画幅规格补齐（bili16x10 / vertical9x16）─────────────


def test_canvas_specs_bili16x10_and_vertical9x16(studio_env) -> None:
    assert SPECS["bili16x10"] == (1600, 1000)
    assert SPECS["vertical9x16"] == (1080, 1920)
    assert "bili16x10" in REGISTRY["vermilion-slab"].specs
    assert "vertical9x16" in REGISTRY["vermilion-slab"].specs
    assert "vertical9x16" in REGISTRY["xhs-cover-pro"].specs

    server, _ = studio_env
    for spec, expected_vb in (
        ("bili16x10", 'viewBox="0 0 1600 1000"'),
        ("vertical9x16", 'viewBox="0 0 1080 1920"'),
    ):
        code, payload = _post(
            server,
            "/api/visual/render",
            {"confirm": True, "template": "vermilion-slab", "spec": spec, "article": "demo.md"},
        )
        assert code == 200 and payload["ok"] is True, payload
        assert expected_vb in payload["svg"]


# ── 前端 JS 语法检查（node --check）与接线断言 ────────────────


@pytest.mark.parametrize(
    "rel_js",
    [
        "cover-cropper.js",
        "views/design.js",
        "views/material-core.js",
        "views/material-drawer.js",
    ],
)
def test_js_syntax_node_check(rel_js: str) -> None:
    path = STUDIO_ASSETS / rel_js
    assert path.is_file(), f"缺少前端产物: {path}"
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    res = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_cover_cropper_math_via_node() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    js_path = STUDIO_ASSETS / "cover-cropper.js"
    script = (
        "global.window={};"
        f"require({json.dumps(str(js_path))});"
        "const CC=window.CoverCropper;"
        "const d=CC.defaultCrop(1000,1000,900/383);"
        "const c=CC.clampCrop({x:-0.2,y:0.95,w:0.5,h:0.5},1000,1000,900/383);"
        "console.log(JSON.stringify({d,c}));"
    )
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    d, c = out["d"], out["c"]
    assert d["w"] == pytest.approx(1.0, abs=1e-3)
    assert d["h"] == pytest.approx(383 / 900, abs=1e-3)
    assert math.isclose(d["y"], (1 - d["h"]) / 2, abs_tol=1e-3)
    assert 0.0 <= c["x"] < 1.0 and 0.0 <= c["y"] < 1.0
    assert c["x"] + c["w"] <= 1.0005 and c["y"] + c["h"] <= 1.0005


def test_frontend_a2_wiring_present() -> None:
    design_js = (STUDIO_ASSETS / "views" / "design.js").read_text(encoding="utf-8")
    for token in ("MG.mountDrawer", "DV.loadGen", "dvSpecToMgSize", "bili16x10", "vertical9x16", "data-dvgen"):
        assert token in design_js, f"design.js 缺少 {token}"

    mat_drawer = (STUDIO_ASSETS / "views" / "material-drawer.js").read_text(encoding="utf-8")
    mat_media = (STUDIO_ASSETS / "views" / "material-media.js").read_text(encoding="utf-8")
    for token in ("data-minsert-art", "data-mcover-art"):
        assert token in mat_drawer, f"material-drawer.js 缺少 {token}"
    for token in ("CoverCropper.open", "/api/action/insert_media", "/api/action/cover"):
        assert token in mat_media, f"material-media.js 缺少 {token}"
