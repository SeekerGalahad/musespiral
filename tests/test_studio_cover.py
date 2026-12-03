"""POST /api/action/cover 契约测试（P3 封面工坊；契约 §3.2-1 壳层接线）。

覆盖：confirm 全局闸门/必填与 404/枚举校验 400（route·platform·write_back）/
同步生成（Pillow 兜底直绘确定性路径——monkeypatch sys.modules 复现无浏览器
环境，与 test_cover.py 同款约定）/mp 默认写回 frontmatter cover + 平台封面
与 write_back:false 不写回/业务失败 200 {ok:false}（from-image 缺源图）/
闭环收口 C3 §5.1「设为封面」串（route=from-image + image + write_back：仅 platform
为空或 mp 写 frontmatter，其它平台只落 cover.<platform>.png）。
真实回环服务器 + tmp_path 与 MUSESPIRAL_HOME 全隔离。
"""
from __future__ import annotations

import http.client
import json
import sys
import threading
from pathlib import Path

import pytest

from musespiral import studio


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    # 无浏览器环境确定性走 Pillow 兜底直绘（title-card 路线）
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


@pytest.fixture
def article(studio_root: Path) -> Path:
    path = studio_root / "demo.md"
    path.write_text(
        "---\n"
        "title: 缓存优化三步走\n"
        "digest: 摘要。\n"
        "---\n"
        "\n"
        "首句钩子在这里。\n",
        encoding="utf-8",
    )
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


def _request(server, method: str, path: str, body: dict | None = None):
    host, port = server.server_address[:2]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers: dict[str, str] = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(data)
    except json.JSONDecodeError:
        return resp.status, data


def _fm_cover(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("cover:"):
            return line.split(":", 1)[1].strip()
    return ""


def test_cover_requires_confirm(server) -> None:
    """confirm 全局闸门：缺省 → 400（人审闸门先于一切）。"""
    code, payload = _request(server, "POST", "/api/action/cover", {"article": "demo.md"})
    assert code == 400
    assert "confirm" in payload["error"]


def test_cover_accepts_legacy_article_alias(server) -> None:
    """W1 参数规范：`article` 旧名仍可用（别名至少保留一个版本）。

    读面 GET 用 path、写面 POST 用 article 是历史两套命名（实测 6 处）；
    `_require_str(..., alias=...)` 让两键兼容且新代码走规范名 path。
    本测试锁「别名不破」——若将来移除 alias，此测试必须同步改并记 BREAKING。
    """
    code, payload = _request(
        server, "POST", "/api/action/cover", {"confirm": True, "article": "03_photo_essay.md"}
    )
    # 关键断言=别名被识别：绝不落到「缺少必填字段」分支。
    # 200=成功、400=服务层业务拒绝、404=文件不在该 fixture root 里——都可接受，
    # 因为三者的共同前提是「参数校验已通过」。
    assert "缺少必填字段" not in (payload.get("error") or ""), payload


def test_cover_requires_article(server) -> None:
    code, payload = _request(server, "POST", "/api/action/cover", {"confirm": True})
    # 2026-11-24 W1 参数规范批：规范名 path（article 为兼容别名）——断言只锁
    # 「400 + 可读错误提到必填字段」，不锚死具体字段名（避免实现字符串锚腐化）
    assert code == 400 and "缺少必填字段" in payload["error"]


def test_cover_article_not_found(server) -> None:
    code, _ = _request(
        server, "POST", "/api/action/cover", {"confirm": True, "article": "nope.md"}
    )
    assert code == 404


@pytest.mark.parametrize(
    "extra",
    [
        {"route": "bogus"},
        {"platform": "zhihu"},  # zhihu 无封面规格，不在 platform_choices 枚举
        {"platform": "nope"},
        {"write_back": "yes"},
        {"theme": "  "},
    ],
)
def test_cover_enum_and_type_gates(server, article: Path, extra: dict) -> None:
    """提交期校验（400 契约）：route/platform 枚举、write_back/theme 类型。"""
    code, _ = _request(
        server, "POST", "/api/action/cover", {"confirm": True, "article": "demo.md", **extra}
    )
    assert code == 400


def test_cover_generates_png_and_writes_back(server, article: Path, studio_root: Path) -> None:
    """默认（mp）：cover.png 落文章目录 + frontmatter cover 写回。"""
    code, payload = _request(
        server, "POST", "/api/action/cover", {"confirm": True, "article": "demo.md"}
    )
    assert code == 200 and payload["ok"] is True
    assert payload["cover"] == "cover.png"  # root 相对 posix
    png = studio_root / "cover.png"
    assert png.is_file() and png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert _fm_cover(article) == "cover.png"


def test_cover_platform_variant_no_write_back(server, article: Path, studio_root: Path) -> None:
    """platform=xhs：cover.xhs.png 只落图，frontmatter 不写回（F31 纪律）。"""
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "platform": "xhs"},
    )
    assert code == 200 and payload["cover"] == "cover.xhs.png"
    assert (studio_root / "cover.xhs.png").is_file()
    assert _fm_cover(article) == ""


def test_cover_write_back_false(server, article: Path, studio_root: Path) -> None:
    """write_back=false：PNG 落盘、frontmatter 不动。"""
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "write_back": False},
    )
    assert code == 200 and payload["cover"] == "cover.png"
    assert (studio_root / "cover.png").is_file()
    assert _fm_cover(article) == ""


def test_cover_business_failure_readable(server, article: Path) -> None:
    """生成失败 → 200 {ok:false} 可读错误（from-image 缺源图，不 500）。"""
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image"},
    )
    assert code == 200 and payload["ok"] is False
    assert "源图" in payload["error"]


# ── 闭环收口 C3 §5.1：「设为封面」= insert_media + cover{route:from-image, image, write_back} ──
# 不新增端点、不改行为——此处锁住前端串（C5）依赖的三件事：动作接受 route=from-image +
# image（root 内相对路径）+ write_back；write_back 只在 platform 为空或 mp 时写 frontmatter，
# 其它平台只落 cover.<platform>.png。


def _source_image(studio_root: Path, name: str = "media/hero.png") -> Path:
    """一张 3:4 竖图（模拟采纳后 insert_media 复制进文章 media/ 的图）。"""
    from PIL import Image

    path = studio_root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (768, 1024), (200, 30, 40)).save(path)
    return path


def _png_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as img:
        return img.size


def test_cover_from_image_default_platform_writes_frontmatter(server, article: Path, studio_root: Path) -> None:
    """route=from-image + image + write_back=true（platform 缺省=mp）：cover.png（900×383 中心裁）
    落文章目录 + frontmatter cover 写回 + 当前版入版本池。"""
    original = article.read_bytes()
    _source_image(studio_root)
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image",
         "image": "media/hero.png", "write_back": True},
    )
    assert code == 200 and payload["ok"] is True, payload
    assert payload["cover"] == "cover.png"  # root 相对 posix
    assert _png_size(studio_root / "cover.png") == (900, 383)
    assert _fm_cover(article) == "cover.png"
    pool = list(studio_root.glob("demo.md.bak.*"))
    assert len(pool) == 1 and pool[0].read_bytes() == original  # 写回前当前版入池


def test_cover_from_image_mp_platform_writes_frontmatter(server, article: Path, studio_root: Path) -> None:
    """platform=mp 显式给出：同样写回 frontmatter（mp 与缺省同义）。"""
    _source_image(studio_root)
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image",
         "image": "media/hero.png", "platform": "mp", "write_back": True},
    )
    assert code == 200 and payload["cover"] == "cover.png"
    assert _fm_cover(article) == "cover.png"


def test_cover_from_image_other_platform_never_writes_frontmatter(
    server, article: Path, studio_root: Path
) -> None:
    """platform=xhs 且 write_back=true：只落 cover.xhs.png（1242×1656），frontmatter 不写回、
    不入版本池、文章整字节不动——write_back 对非 mp 平台是空操作。"""
    original = article.read_bytes()
    _source_image(studio_root)
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image",
         "image": "media/hero.png", "platform": "xhs", "write_back": True},
    )
    assert code == 200 and payload["cover"] == "cover.xhs.png", payload
    assert _png_size(studio_root / "cover.xhs.png") == (1242, 1656)
    assert not (studio_root / "cover.png").exists()
    assert _fm_cover(article) == "" and article.read_bytes() == original
    assert not list(studio_root.glob("demo.md.bak*"))


def test_cover_from_image_write_back_false_only_drops_image(server, article: Path, studio_root: Path) -> None:
    """route=from-image + write_back=false：PNG 落盘、frontmatter 不动、不入版本池。"""
    original = article.read_bytes()
    _source_image(studio_root)
    code, payload = _request(
        server,
        "POST",
        "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image",
         "image": "media/hero.png", "write_back": False},
    )
    assert code == 200 and payload["cover"] == "cover.png"
    assert _png_size(studio_root / "cover.png") == (900, 383)
    assert article.read_bytes() == original and not list(studio_root.glob("demo.md.bak*"))


@pytest.mark.parametrize(
    "extra, expected, hint",
    [
        ({"image": "media/nope.png"}, 404, "文件不存在"),  # 源图不在 root：提交期 404
        ({"image": 7}, 400, "image"),  # 类型错
        ({"image": "   "}, 400, "image"),  # 空串
    ],
)
def test_cover_from_image_source_gates(server, article: Path, extra: dict, expected: int, hint: str) -> None:
    """image 必须是 root 内实际存在的文件：缺失 404、类型/空值 400——都不生成、不写回。"""
    code, payload = _request(
        server, "POST", "/api/action/cover",
        {"confirm": True, "article": "demo.md", "route": "from-image", **extra},
    )
    assert code == expected and payload["ok"] is False, payload
    assert hint in payload["error"]
    assert not (Path(article.parent) / "cover.png").exists() and _fm_cover(article) == ""
