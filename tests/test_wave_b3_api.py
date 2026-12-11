"""Wave B-3 切片 B3-S1 后端底座回归（正典=《musespiral-WaveB3-视觉多页图卡与媒体
工作台-详细设计-2026-12-07》§二 B3-S1 / §三 / §四 任务卡 B3-S1 + 「GET 81→82 三锁同步」）。

覆盖的 Done Criteria（doc §四 B3-S1 逐条）：
  1. ``estimate_slide_overflow`` 对 >180 字或 >4 条 bullet 卡片准确返回告警，
     且**零 I/O 依赖**（不加载字体、不碰 Playwright）；
  2. ``design.json`` v1 老稿加载 ``style_lock`` 为 ``None``；v2 写入非法
     ``color_slot`` / 非法 ``ref_material_id`` 返 400 且零落盘；
  3. ``GET /api/video/export?article=<rel>`` 返回合法 ZIP（含 ``subtitles.srt`` /
     ``storyboard.json`` / ``分镜脚本.md`` / ``README-剪映导入指引.txt``），
     路径穿越 ``../`` 恒 400。
另加：``xhs_deck`` 风格锁三态（保留/清除/覆盖）与 ``overflow_issues`` 读面、
``GET /api/visual/design`` 的 ``style_lock`` 字段、三锁同步（CONTRACT_GET_EXACT
82 / route_manifest / openapi.json）与 KINDS/TASKS 零增量。

零出网零计费：LLM/TTS/书源/图像全不调用；视频产物用本地手造 `<slug>.video/`
物料（不跑 ffmpeg），HTTP 走真实回环服务器（127.0.0.1，端口 0）。
"""
from __future__ import annotations

import http.client
import io
import json
import threading
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from musespiral import studio
from musespiral.core.visual.cards import deck as deck_core
from musespiral.services import video_bundle_service, xhs_deck_service

ROOT = Path(__file__).resolve().parent.parent


# ── 夹具：home 与工作区全隔离（MUSESPIRAL_HOME 指 tmp_path）──────


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "articles"
    root.mkdir()
    return root


ARTICLE_BODY = "---\ntitle: 视觉锚点与轻量包\n---\n\n导语段落。\n\n## 甲节\n正文甲。\n\n## 乙节\n正文乙。\n"


@pytest.fixture
def article(studio_root: Path) -> Path:
    path = studio_root / "demo.md"
    path.write_text(ARTICLE_BODY, encoding="utf-8")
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
    """→ (status, ctype, headers, raw_bytes)。"""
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
    ctype = resp.getheader("Content-Type") or ""
    hdrs = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    return resp.status, ctype, hdrs, raw


def _json_of(raw: bytes) -> dict:
    return json.loads(raw.decode("utf-8"))


# ══ ① estimate_slide_overflow：>180 字 / >4 bullet 告警，零 I/O ══════════


def test_estimate_slide_overflow_flags_over_chars_and_bullets() -> None:
    slide = {
        "slide_id": "s03",
        "index": 3,
        "kind": "content",
        "title": "小节标题",
        "body": ["字" * 236],
        "bullets": ["要点一", "要点二", "要点三", "要点四", "要点五"],
    }
    issue = deck_core.estimate_slide_overflow(slide)
    assert issue is not None, "超字数/超要点的卡片必须被告警"
    assert issue["slide_id"] == "s03" and issue["index"] == 3
    assert issue["budget_chars"] == deck_core.MAX_BODY_CHARS == 180
    assert issue["budget_bullets"] == deck_core.MAX_BULLETS_PER_SLIDE == 4
    assert issue["estimated_chars"] > issue["budget_chars"]
    assert issue["bullet_count"] == 5 and issue["bullet_count"] > issue["budget_bullets"]
    assert issue["severity"] == "warn"
    assert "180" in issue["reason"] and "4" in issue["reason"]
    assert issue["max_lines"] >= 1 and issue["estimated_lines"] > 0


def test_estimate_slide_overflow_clean_card_returns_none() -> None:
    slide = {"slide_id": "s02", "index": 2, "kind": "content", "title": "短标题",
             "body": ["一句话。"], "bullets": ["一条"]}
    assert deck_core.estimate_slide_overflow(slide) is None
    # 封面/结尾卡不参与正文容量判定（定高装饰面，非正文流）
    assert deck_core.estimate_slide_overflow(
        {"kind": "cover", "title": "封面", "body": ["字" * 500]}
    ) is None


def test_estimate_slide_overflow_has_zero_io_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """零 I/O 的**行为**证据：把字体装载打崩后纯估算仍照常返回。"""
    import musespiral.core.visual.cards.deck as deck_mod

    def _explode(*_a, **_kw):
        raise AssertionError("estimate_slide_overflow 不得加载字体（零 I/O 纯计算）")

    monkeypatch.setattr(deck_mod, "load_font", _explode)
    monkeypatch.setattr(deck_mod, "wrap_text", _explode)
    issue = deck_core.estimate_slide_overflow({
        "slide_id": "s09", "index": 9, "kind": "content", "title": "t",
        "body": ["长" * 190],
    })
    assert issue is not None and issue["estimated_chars"] == 190


def test_check_deck_overflow_keeps_slide_order_and_skips_clean() -> None:
    deck = {
        "ratio": "3:4",
        "slides": [
            {"slide_id": "s01", "index": 1, "kind": "cover", "title": "封面"},
            {"slide_id": "s02", "index": 2, "kind": "content", "title": "净",
             "body": ["短句"]},
            {"slide_id": "s03", "index": 3, "kind": "content", "title": "溢",
             "bullets": ["a", "b", "c", "d", "e"]},
            {"slide_id": "s04", "index": 4, "kind": "content", "title": "也溢",
             "body": ["字" * 200]},
        ],
    }
    issues = deck_core.check_deck_overflow(deck)
    assert [i["slide_id"] for i in issues] == ["s03", "s04"]


def test_validate_and_normalize_deck_fills_style_lock_for_legacy_deck() -> None:
    """老 deck.json 缺 `style_lock` 键：读侧统一补 None（零破坏迁移）。"""
    legacy = {
        "schema_version": 1, "article": "a.md", "ratio": "3:4", "theme": "lapis",
        "slides": [{"slide_id": "s01", "kind": "cover", "title": "t"}],
    }
    norm = deck_core.validate_and_normalize_deck(legacy)
    assert norm["style_lock"] is None


def test_build_and_merge_carry_style_lock() -> None:
    lock = deck_core.normalize_style_lock({"theme": "ember", "color_slot": "primary"})
    assert lock is not None and lock["theme"] == "ember" and lock["color_slot"] == "primary"
    merged = deck_core.merge_ai_outline(
        [{"slide_id": "s01", "kind": "cover", "title": "t"}],
        article_rel="a.md", style_lock=lock,
    )
    assert merged["style_lock"]["theme"] == "ember"


def test_resolve_style_lock_merge_is_pure_three_state() -> None:
    """纯函数三态：未传=保留旧锁 / {} 或 clear=清除 / dict=覆盖 + theme 优先。"""
    prev = {"theme": "ember", "color_slot": "primary", "locked_at": "2026-12-07T00:00:00"}
    # 未传 → 保留旧锁（status 不变）
    theme, lock = deck_core.resolve_style_lock_merge(prev, None, "lapis")
    assert lock is not None and lock == deck_core.normalize_style_lock(prev)
    assert theme == "ember", "旧锁 theme 在缺省主题下生效"
    # 调用方显式给了非缺省 theme → 以调用方为准
    theme2, lock2 = deck_core.resolve_style_lock_merge(prev, None, "mint")
    assert theme2 == "mint" and lock2 is not None
    # clear 两种写法
    for clearer in ({}, {"clear": True}):
        theme3, lock3 = deck_core.resolve_style_lock_merge(prev, clearer, "lapis")
        assert lock3 is None and theme3 == "lapis"
    # 覆盖
    theme4, lock4 = deck_core.resolve_style_lock_merge(prev, {"theme": "phycat"}, "lapis")
    assert lock4 is not None and lock4["theme"] == "phycat" and theme4 == "phycat"
    # 无旧锁 + 未传 → None，零副作用
    assert deck_core.resolve_style_lock_merge(None, None, "lapis") == ("lapis", None)


# ══ ② style_lock 存取：v1 补 None / 非法值 400 零落盘 ═══════════════


def _write_design_v1(article_path: Path) -> Path:
    d = article_path.parent / f"{article_path.stem}.design"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "design.json"
    p.write_text(json.dumps({
        "kind": "social", "template": "xhs-card",
        "params": {"title": "老稿"}, "spec": "xhs-3x4", "svg": "social-1.svg",
    }, ensure_ascii=False), encoding="utf-8")
    return p


def test_visual_design_v1_legacy_loads_style_lock_none(
    server, article: Path, studio_root: Path
) -> None:
    _write_design_v1(article)
    code, ctype, _h, raw = _request(server, "GET", "/api/visual/design?article=demo.md")
    assert code == 200 and ctype.startswith("application/json"), raw
    payload = _json_of(raw)
    assert "style_lock" in payload and payload["style_lock"] is None
    assert payload["version"] == 1  # v1 兼容面未破


def test_visual_save_style_lock_roundtrip_via_http(server, article: Path) -> None:
    body = {
        "confirm": True, "article": "demo.md", "kind": "social",
        "template": "xhs-card", "spec": "xhs-3x4",
        "params": {"title": "锁"}, "style_lock": {
            "theme": "ember", "color_slot": "primary",
            "ref_material_id": "a1b2c3d4e5f6", "prompt_prefix": "胶片暖调，极简留白",
        },
    }
    code, _c, _h, raw = _request(server, "POST", "/api/visual/save", body)
    assert code == 200, raw
    raw_design = json.loads(
        (article.parent / "demo.design" / "design.json").read_text(encoding="utf-8")
    )
    assert raw_design["version"] == 2  # 不升版本号（既有断言零破坏）
    assert raw_design["style_lock"]["theme"] == "ember"
    assert raw_design["style_lock"]["ref_material_id"] == "a1b2c3d4e5f6"
    assert raw_design["style_lock"]["locked_at"], "写侧缺省须由 now_iso() 自动填充"

    code, _c, _h, raw = _request(server, "GET", "/api/visual/design?article=demo.md")
    assert code == 200
    assert _json_of(raw)["style_lock"]["prompt_prefix"] == "胶片暖调，极简留白"


@pytest.mark.parametrize(
    ("style_lock", "needle"),
    [
        ({"color_slot": "#ff0000"}, "color_slot"),
        ({"ref_material_id": "../passwd"}, "ref_material_id"),
        ({"prompt_prefix": "长" * 301}, "prompt_prefix"),
        ({"theme": "t" * 33}, "theme"),
    ],
)
def test_visual_save_rejects_bad_style_lock_without_writing(
    server, article: Path, style_lock: dict, needle: str
) -> None:
    body = {
        "confirm": True, "article": "demo.md", "kind": "social",
        "template": "xhs-card", "spec": "xhs-3x4", "params": {"title": "x"},
        "style_lock": style_lock,
    }
    code, _c, _h, raw = _request(server, "POST", "/api/visual/save", body)
    assert code == 400, raw
    assert needle in _json_of(raw)["error"]
    design_json = article.parent / "demo.design" / "design.json"
    assert not design_json.exists(), "校验失败必须零落盘（一次都不许写）"


def test_visual_save_without_style_lock_keeps_previous_lock(
    server, article: Path
) -> None:
    """请求体不带 style_lock → 沿用旧锁（只改图层/背景不该意外清锁）；
    显式 `style_lock: null` → 清除。"""
    base = {
        "confirm": True, "article": "demo.md", "kind": "social",
        "template": "xhs-card", "spec": "xhs-3x4", "params": {"title": "x"},
    }
    code, _c, _h, raw = _request(
        server, "POST", "/api/visual/save", {**base, "style_lock": {"theme": "ember"}}
    )
    assert code == 200, raw
    code, _c, _h, raw = _request(server, "POST", "/api/visual/save", base)
    assert code == 200, raw
    raw_design = json.loads(
        (article.parent / "demo.design" / "design.json").read_text(encoding="utf-8")
    )
    assert raw_design["style_lock"]["theme"] == "ember", "缺键不得清锁"
    code, _c, _h, raw = _request(
        server, "POST", "/api/visual/save", {**base, "style_lock": None}
    )
    assert code == 200, raw
    raw_design = json.loads(
        (article.parent / "demo.design" / "design.json").read_text(encoding="utf-8")
    )
    assert raw_design["style_lock"] is None, "显式 null 必须清除锁定"


# ══ ③ xhs_deck：风格锁三态 + overflow_issues 读面 ═══════════════════


def test_xhs_deck_style_lock_retain_clear_and_theme_priority(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None)
    base = {"confirm": True, "article": "demo.md"}
    # 1) 首次构建：无锁
    code, _c, _h, raw = _request(server, "POST", "/api/xhs_deck/build", base)
    assert code == 200, raw
    assert _json_of(raw)["style_lock"] is None
    # 2) 加锁（theme=ember 且调用方未显式覆盖 theme → 以锁的 theme 为准）
    code, _c, _h, raw = _request(
        server, "POST", "/api/xhs_deck/build",
        {**base, "style_lock": {"theme": "ember", "color_slot": "primary"}},
    )
    built = _json_of(raw)
    assert code == 200, raw
    assert built["style_lock"]["theme"] == "ember"
    assert built["deck"]["theme"] == "ember", "锁的 theme 须在未显式覆盖时生效"
    # 3) 不带 style_lock 重建 → 保留旧锁（不得意外丢失系列锚点）
    code, _c, _h, raw = _request(server, "POST", "/api/xhs_deck/build", base)
    rebuilt = _json_of(raw)
    assert code == 200
    assert rebuilt["style_lock"]["theme"] == "ember", "重建大纲不得清锁"
    # 4) GET 读面回显同一把锁
    code, _c, _h, raw = _request(server, "GET", "/api/xhs_deck?article=demo.md")
    assert code == 200
    assert _json_of(raw)["style_lock"]["theme"] == "ember"
    # 5) 显式清除
    code, _c, _h, raw = _request(
        server, "POST", "/api/xhs_deck/build", {**base, "style_lock": {"clear": True}}
    )
    cleared = _json_of(raw)
    assert code == 200
    assert cleared["style_lock"] is None
    assert cleared["deck"]["theme"] == "lapis", "清除后回缺省主题"


def test_xhs_deck_build_rejects_bad_style_lock(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None)
    code, _c, _h, raw = _request(
        server, "POST", "/api/xhs_deck/build",
        {"confirm": True, "article": "demo.md", "style_lock": {"color_slot": "not-a-slot"}},
    )
    assert code == 400, raw
    assert "color_slot" in _json_of(raw)["error"]
    assert not (article.parent / "demo.xhs_deck" / "deck.json").exists(), "违例零落盘"


def test_xhs_deck_payload_reports_overflow_issues(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None)
    slides = [
        {"slide_id": "s01", "kind": "cover", "title": "封面"},
        {"slide_id": "s02", "kind": "content", "title": "溢出卡",
         "body": ["字" * 200], "bullets": ["一", "二", "三", "四", "五"]},
    ]
    code, _c, _h, raw = _request(
        server, "POST", "/api/xhs_deck/build",
        {"confirm": True, "article": "demo.md", "slides": slides},
    )
    built = _json_of(raw)
    assert code == 200, raw
    assert [i["slide_id"] for i in built["overflow_issues"]] == ["s02"]

    code, _c, _h, raw = _request(server, "GET", "/api/xhs_deck?article=demo.md")
    loaded = _json_of(raw)
    assert code == 200
    assert [i["slide_id"] for i in loaded["overflow_issues"]] == ["s02"]
    assert loaded["overflow_issues"][0]["severity"] == "warn"

    # 未构建的文章：两字段也在（空态形状稳定，前端零分叉）
    (article.parent / "fresh.md").write_text(ARTICLE_BODY, encoding="utf-8")
    code, _c, _h, raw = _request(server, "GET", "/api/xhs_deck?article=fresh.md")
    empty = _json_of(raw)
    assert code == 200 and empty["exists"] is False
    assert empty["style_lock"] is None and empty["overflow_issues"] == []


# ══ ④ GET /api/video/export：ZIP 内容 / 三道门 ═══════════════════════


def _seed_video_dir(article_path: Path, *, with_mp4: bool = False) -> Path:
    """手造确定性物料（不跑 ffmpeg）：图卡 PNG + 配音 MP3 + SRT + 脚本 + 清单。"""
    vdir = article_path.parent / f"{article_path.stem}.video"
    (vdir / "slides").mkdir(parents=True, exist_ok=True)
    (vdir / "audio").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), (255, 255, 255)).save(vdir / "slides" / "s01_base.png")
    (vdir / "audio" / "s01.mp3").write_bytes(b"ID3\x03\x00\x00\x00fake-segment")
    (vdir / "audio" / "merged.mp3").write_bytes(b"ID3\x03\x00\x00\x00fake-merged")
    (vdir / "audio" / "_gap.mp3").write_bytes(b"ID3\x03\x00\x00\x00internal-gap")
    (vdir / "storyboard.json").write_text(
        json.dumps({"title": "T", "slides": [{"slide_id": "s01"}], "chapters": []},
                   ensure_ascii=False), encoding="utf-8")
    (vdir / "subtitles.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\n第一句\n", encoding="utf-8")
    (vdir / "分镜脚本.md").write_text("# 分镜脚本\n\n## s01 0:00\n", encoding="utf-8")
    (vdir / "unmapped.json").write_text("[]", encoding="utf-8")
    if with_mp4:
        (vdir / f"{article_path.stem}.mp4").write_bytes(b"fake-mp4-payload" * 8)
    return vdir


def test_video_export_returns_valid_zip_with_required_members(
    server, article: Path
) -> None:
    _seed_video_dir(article)
    code, ctype, hdrs, raw = _request(
        server, "GET", "/api/video/export?article=demo.md"
    )
    assert code == 200, raw
    assert ctype.startswith("application/zip")
    assert raw.startswith(b"PK\x03\x04"), "必须是 ZIP 字节流"
    assert "demo-video-pack.zip" in hdrs.get("content-disposition", "")
    assert "attachment" in hdrs.get("content-disposition", "")

    zf = zipfile.ZipFile(io.BytesIO(raw))
    assert zf.testzip() is None, "ZIP 必须完整可解压"
    names = set(zf.namelist())
    for required in (
        "subtitles.srt", "storyboard.json", "分镜脚本.md",
        "README-剪映导入指引.txt", "unmapped.json",
        "audio/merged.mp3", "audio/s01.mp3", "slides/s01_base.png",
    ):
        assert required in names, f"轻量包缺条目 {required}: {sorted(names)}"
    assert "audio/_gap.mp3" not in names, "内部临时件（_ 前缀）不得入包"
    for name in names:
        assert not name.startswith("/"), f"归档条目不得是绝对路径: {name}"
        assert ".." not in name.split("/"), f"归档条目不得含 ..: {name}"

    # 默认不打 MP4（百 MB 级视频不进内存 ZIP）
    assert not any(n.endswith(".mp4") for n in names)
    # 图卡是字节级可解码的 PNG（不是占位文本）
    with Image.open(io.BytesIO(zf.read("slides/s01_base.png"))) as img:
        assert img.size == (16, 16)


def test_video_export_include_mp4_flag_embeds_small_video(
    server, article: Path
) -> None:
    _seed_video_dir(article, with_mp4=True)
    code, _c, _h, raw = _request(
        server, "GET", "/api/video/export?article=demo.md&include_mp4=1"
    )
    assert code == 200, raw
    names = set(zipfile.ZipFile(io.BytesIO(raw)).namelist())
    assert "video/demo.mp4" in names


def test_video_export_rejects_oversize_mp4(
    server, article: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_video_dir(article, with_mp4=True)
    monkeypatch.setattr(video_bundle_service, "MAX_INCLUDE_MP4_BYTES", 4)
    code, _c, _h, raw = _request(
        server, "GET", "/api/video/export?article=demo.md&include_mp4=1"
    )
    assert code == 400, raw
    assert "MB" in _json_of(raw)["error"]


@pytest.mark.parametrize(
    ("rel_target", "include_mp4"),
    [
        ("storyboard.json", False),
        ("subtitles.srt", False),
        ("分镜脚本.md", False),
        ("unmapped.json", False),
        ("demo.mp4", True),
        ("slides/escape.png", False),
        ("audio/escape.mp3", False),
    ],
)
def test_video_export_rejects_escaping_symlinks(
    server,
    article: Path,
    tmp_path: Path,
    rel_target: str,
    include_mp4: bool,
) -> None:
    """顶层与子目录任意物料为指向 vdir 外的符号链接时，均须抛 VideoBundleError（HTTP 400）。"""
    vdir = _seed_video_dir(article, with_mp4=include_mp4)
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("TOP_SECRET_DATA", encoding="utf-8")
    link_path = vdir / rel_target
    if link_path.exists() or link_path.is_symlink():
        link_path.unlink()
    link_path.symlink_to(secret)

    with pytest.raises(video_bundle_service.VideoBundleError, match="越界"):
        video_bundle_service.export_video_bundle_bytes(article, include_mp4=include_mp4)

    qs = "article=demo.md&include_mp4=1" if include_mp4 else "article=demo.md"
    code, _c, _h, raw = _request(server, "GET", f"/api/video/export?{qs}")
    assert code == 400, raw
    assert b"TOP_SECRET_DATA" not in raw
    assert "越界" in _json_of(raw)["error"]


def test_video_export_three_gates(server, article: Path, studio_root: Path) -> None:
    # 门 1：缺 article → 400
    code, _c, _h, raw = _request(server, "GET", "/api/video/export")
    assert code == 400, raw
    assert "article" in _json_of(raw)["error"]
    # 门 2a：越界 ../ → 400（不是 404，也不许读到 root 外文件）
    outside = studio_root.parent / "outside.md"
    outside.write_text(ARTICLE_BODY, encoding="utf-8")
    code, _c, _h, raw = _request(server, "GET", "/api/video/export?article=../outside.md")
    assert code == 400, raw
    # 门 2b：绝对路径 → 400
    code, _c, _h, raw = _request(
        server, "GET", f"/api/video/export?article={outside.as_posix()}"
    )
    assert code == 400, raw
    # 门 2c：不存在 → 404
    code, _c, _h, raw = _request(server, "GET", "/api/video/export?article=ghost.md")
    assert code == 404, raw
    # 门 3：文章在、但视频物料未生成 → 400 可读中文
    code, _c, _h, raw = _request(server, "GET", "/api/video/export?article=demo.md")
    assert code == 400, raw
    assert "视频" in _json_of(raw)["error"]


def test_video_export_is_registered_as_readonly_get(server) -> None:
    """GET 面只读：同一路径 POST 不得走动作面（405/400，confirm 闸门不适用）。"""
    code, _c, _h, raw = _request(server, "POST", "/api/video/export", {"confirm": True})
    assert code in (400, 404, 405), raw


# ══ ⑤ 三锁同步：GET 81→82（契约 / route_manifest / openapi.json）════════


def test_contract_get_exact_81_to_82_with_video_export() -> None:
    import ast

    from musespiral.studio.routing import _GET_ROUTES, _SSE_GET_ROUTES

    tree = ast.parse((ROOT / "tests" / "test_architecture.py").read_text(encoding="utf-8"))
    consts: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id.startswith("CONTRACT_"):
                consts[target.id] = ast.literal_eval(node.value)
    get_exact = consts["CONTRACT_GET_EXACT"]
    assert len(get_exact) == 93, f"GET 契约锁应为 93（P1-2 后 89；P2 +1；WaveE +3），实为 {len(get_exact)}"
    assert "/api/video/export" in get_exact
    assert len(consts["CONTRACT_POST_EXACT"]) == 163, "157；P2 +1 highlights；WaveE +5"
    # 运行时真值与锁一致（同 test_architecture 口径）
    assert set(get_exact) == set(_GET_ROUTES) | set(_SSE_GET_ROUTES)
    assert "/api/video/export" in _GET_ROUTES


def test_route_manifest_and_openapi_snapshot_carry_video_export() -> None:
    from scripts.route_manifest import _get_routes

    assert "/api/video/export" in _get_routes()

    spec = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    entry = spec["paths"].get("/api/video/export")
    assert entry is not None and "get" in entry, "openapi.json 快照未同步 /api/video/export"
    assert [p["name"] for p in entry["get"]["parameters"]] == ["article"]
    assert entry["get"]["parameters"][0]["required"] is True
    n_get = sum(1 for v in spec["paths"].values() if "get" in v)
    assert n_get == 93, f"openapi.json GET 面应为 93，实为 {n_get}"


def test_kinds_and_tasks_zero_increment() -> None:
    from musespiral.infra.ai.profiles import TASKS
    from musespiral.jobs.store import KINDS

    assert len(KINDS) == 40, "39；P1-2 +material_enrich"
    assert len(TASKS) == 47, "45；P1-2 +material_enrich；P2 +evidence_extract"
