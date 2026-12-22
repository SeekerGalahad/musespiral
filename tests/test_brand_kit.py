"""Wave 1 · Phase 1B：持久化 Brand Kit 视觉资产包单测。"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.visual import brand_kit as bk_core
from musespiral.core.visual.cards import deck as deck_core
from musespiral.services import brand_kit_service, xhs_deck_service
from musespiral.studio import brand_kit_actions
from musespiral.studio.security import _StudioContext


def test_brand_kit_validation_and_normalization() -> None:
    assert bk_core.validate_brand_kit("bad")
    assert bk_core.validate_brand_kit({"id": "../bad", "name": "x"})
    assert bk_core.validate_brand_kit({"id": "my-kit", "name": "测试", "palette": {"accent": "red"}})

    valid = {
        "id": "tech-col",
        "name": "技术专栏",
        "theme": "ink",
        "palette": {"bg": "#faf7f2", "surface": "#ffffff", "ink": "#1d1b18", "accent": "#c84b31"},
        "watermark": "@musespiral",
        "style_ref_material_ids": ["a1b2c3d4e5f6", "a1b2c3d4e5f6", "112233445566"],
        "is_default": True,
    }
    assert bk_core.validate_brand_kit(valid) == []
    norm = bk_core.normalize_brand_kit(valid)
    assert norm["palette"]["accent"] == "#C84B31"
    assert norm["style_ref_material_ids"] == ["a1b2c3d4e5f6", "112233445566"]
    lock = bk_core.brand_kit_to_style_lock(norm)
    assert lock["brand_kit_id"] == "tech-col"
    assert lock["ref_material_id"] == "a1b2c3d4e5f6"


def test_brand_kit_service_crud_and_persistence(tmp_path: Path) -> None:
    home = tmp_path / "home"
    # 无文件时只读回退内置默认 Kit（不落盘）
    init = brand_kit_service.list_brand_kits(home_dir=home)
    assert init["ok"] is True
    assert init["default_id"] == bk_core.DEFAULT_KIT_ID
    assert not (home / brand_kit_service.BRAND_KITS_FILENAME).exists()

    # 保存新 Kit 并设为默认
    saved = brand_kit_service.save_brand_kit(
        {
            "id": "column-pro",
            "name": "深度专栏",
            "theme": "vermilion",
            "watermark": "深度观察",
            "style_ref_material_ids": ["ref-a1"],
            "is_default": True,
        },
        home_dir=home,
    )
    assert saved["default_id"] == "column-pro"
    assert (home / brand_kit_service.BRAND_KITS_FILENAME).is_file()

    # 重读持久化生效
    got = brand_kit_service.get_brand_kit(home_dir=home)
    assert got is not None and got["id"] == "column-pro"

    # 切换默认 + 删除
    brand_kit_service.set_default_brand_kit(bk_core.DEFAULT_KIT_ID, home_dir=home)
    assert brand_kit_service.list_brand_kits(home_dir=home)["default_id"] == bk_core.DEFAULT_KIT_ID

    deleted = brand_kit_service.delete_brand_kit("column-pro", home_dir=home)
    assert deleted["deleted_id"] == "column-pro"
    assert len(deleted["kits"]) == 1

    # 至少保留 1 个 Kit
    with pytest.raises(brand_kit_service.BrandKitError):
        brand_kit_service.delete_brand_kit(bk_core.DEFAULT_KIT_ID, home_dir=home)


def test_brand_kit_studio_actions_and_xhs_deck_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    ctx = _StudioContext(root=tmp_path)

    resp = brand_kit_actions.ROUTES["/api/brand_kits"](
        ctx,
        {
            "action": "save",
            "kit": {
                "id": "xhs-warm",
                "name": "小红书暖纸",
                "theme": "lapis",
                "watermark": "灵感螺旋",
                "style_ref_material_ids": ["a1b2c3d4e5f6"],
            },
        },
    )
    assert isinstance(resp, dict) and resp["ok"] is True
    # 非法输入走可读中文 400（经 _HttpError，而非把 (status, payload) 数组当 200 落盘）
    from musespiral.studio.security import _HttpError

    with pytest.raises(_HttpError) as ei:
        brand_kit_actions.ROUTES["/api/brand_kits"](
            ctx, {"action": "save", "kit": {"id": "xhs-warm", "name": "", "palette": {"accent": "red"}}}
        )
    assert ei.value.code == 400
    brand_kit_actions.ROUTES["/api/brand_kits"](ctx, {"action": "delete", "id": "xhs-warm"})
    # 删到仅剩内置默认一套后再删 → 可读中文 400 保护
    for extra in [k["id"] for k in brand_kit_actions.brand_kits_payload(ctx, {})["kits"] if k["id"] != "warm-paper"]:
        brand_kit_actions.ROUTES["/api/brand_kits"](ctx, {"action": "delete", "id": extra})
    with pytest.raises(_HttpError) as ei2:
        brand_kit_actions.ROUTES["/api/brand_kits"](ctx, {"action": "delete", "id": "warm-paper"})
    assert ei2.value.code == 400
    # 还原 xhs-warm 供后续图卡联动断言
    brand_kit_actions.ROUTES["/api/brand_kits"](
        ctx,
        {"action": "save", "kit": {"id": "xhs-warm", "name": "小红书暖纸", "theme": "lapis",
                                    "watermark": "灵感螺旋", "style_ref_material_ids": ["a1b2c3d4e5f6"]}},
    )

    listing = brand_kit_actions.brand_kits_payload(ctx, {})
    assert any(k["id"] == "xhs-warm" for k in listing["kits"])

    art = tmp_path / "demo.md"
    art.write_text(
        "---\ntitle: 品牌套件联动测试\n---\n\n## 要点一\n\n保持全平台视觉风格统一。\n\n## 要点二\n\n一套 Brand Kit 驱动多页图卡。\n",
        encoding="utf-8",
    )
    res = xhs_deck_service.build_deck(art, mode="deterministic", brand_kit_id="xhs-warm")
    deck = res["deck"]
    assert deck["brand"]["footer_text"] == "灵感螺旋"
    assert deck["brand"]["accent"] == "#C84B31"
    assert deck["style_lock"]["theme"] == "lapis"
    assert deck["style_lock"]["ref_material_id"] == "a1b2c3d4e5f6"


def test_default_brand_kit_auto_applies_palette_and_watermark_to_xhs_deck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认 Brand Kit 持久化后，未显式传 brand_kit_id 的图卡构建也套用色板/水印。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    brand_kit_service.save_brand_kit(
        {
            "id": "deep-sea-orange",
            "name": "E2E 深海暖橙",
            "theme": "lapis",
            "palette": {"bg": "#1B263B", "surface": "#24344D", "ink": "#F4F1DE", "accent": "#E07A5F"},
            "fonts": {"heading": "Songti SC, serif", "body": "PingFang SC, sans-serif"},
            "watermark": "E2E-WATERMARK",
            "is_default": True,
        }
    )
    art = tmp_path / "demo.md"
    art.write_text("---\ntitle: 默认品牌包联动\n---\n\n## 要点一\n\n图卡应自动套用默认品牌包。\n", encoding="utf-8")
    res = xhs_deck_service.build_deck(art, mode="deterministic")
    deck = res["deck"]
    assert deck["brand"]["accent"] == "#E07A5F"
    assert deck["brand"]["footer_text"] == "E2E-WATERMARK"
    assert deck["brand"]["bg"] == "#1B263B"
    assert deck["brand"]["ink"] == "#F4F1DE"
    html = deck_core.render_deck_html(deck)
    assert "#1B263B" in html and "#E07A5F" in html and "E2E-WATERMARK" in html
    png, _overflow = deck_core.render_slide_pillow(deck["slides"][0], deck)
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(png)).convert("RGB")
    assert im.getpixel((2, 2)) == (27, 38, 59)


def test_xhs_deck_html_escapes_quoted_and_injected_font_names() -> None:
    """Brand Kit 字体栈含双引号或恶意分号/标签字符时，不破坏 HTML style 属性。"""
    deck = deck_core.validate_and_normalize_deck(
        {
            "article": "demo.md",
            "theme": "lapis",
            "brand": {
                "accent": "#E07A5F",
                "bg": "#1B263B",
                "ink": "#F4F1DE",
                "font_heading": '"PingFang SC", "Noto Sans SC", sans-serif',
                "font_body": 'Foo"; onclick="alert(1)<script>',
            },
            "slides": [
                {"slide_id": "s01", "kind": "cover", "title": "字体安全回归"},
                {"slide_id": "s02", "kind": "content", "title": "小节", "body": ["正文"]},
            ],
        }
    )
    html = deck_core.render_deck_html(deck)
    assert "font-family:'PingFang SC', 'Noto Sans SC', sans-serif;" in html
    assert 'onclick="alert(1)' not in html
    assert "<script>" not in html


def test_media_gen_preview_resolves_brand_kit_defaults_and_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DEF-02：仅在 brand_kits.json 落盘后透传默认参考锚点；未配置或 use_brand_kit=False 时零影响。"""
    import io
    from PIL import Image
    from musespiral.services import media_gen_service

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (27, 38, 59)).save(buf, "PNG")
    png_bytes = buf.getvalue()

    seen_prompts: list[str] = []

    def fake_gen(**kwargs):
        seen_prompts.append(kwargs["prompt"])
        return {"data": png_bytes, "provider": "mock", "model": "mock-img", "size": "1024x1024"}

    monkeypatch.setattr(media_gen_service, "_generate_image", fake_gen)

    # 未落盘 brand_kits.json 时零副作用
    assert brand_kit_service.resolve_media_gen_defaults() is None
    r0 = media_gen_service.preview("warm paper poster")
    assert "brand_kit_id" not in r0 and "style_ref_material_id" not in r0
    assert seen_prompts[-1] == "warm paper poster"

    # 持久化默认品牌包后自动记录 brand_kit_id 与参考锚点，且不篡改原始 prompt
    brand_kit_service.save_brand_kit(
        {
            "id": "studio-ink",
            "name": "墨印品牌",
            "theme": "ink",
            "style_ref_material_ids": ["a1b2c3d4e5f6"],
            "is_default": True,
        }
    )
    r1 = media_gen_service.preview("minimalist book cover")
    assert r1["brand_kit_id"] == "studio-ink"
    assert r1["style_ref_material_id"] == "a1b2c3d4e5f6"
    assert seen_prompts[-1] == "minimalist book cover"
    sidecar = media_gen_service.read_preview_sidecar(r1["preview_id"])
    assert sidecar["brand_kit_id"] == "studio-ink"
    assert sidecar["style_ref_material_id"] == "a1b2c3d4e5f6"

    # use_brand_kit=False 显式关闭
    r2 = media_gen_service.preview("raw prompt", use_brand_kit=False)
    assert "brand_kit_id" not in r2 and "style_ref_material_id" not in r2


