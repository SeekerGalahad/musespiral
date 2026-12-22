"""Wave 3 薄集成测试：轨道 C1 Style DNA 资产锁 + 轨道 C2 读者反馈回流闭环。

铁律（设计 §3.4）：
  - 禁止 mock Studio 路由分发（直接穿透 `_get_response` / `_ACTION_ROUTES`）；
  - 禁止 mock Style DNA / Feedback Loop / Compose 服务存储层（真实原子落盘 tmp_path）；
  - 仅在外部网络模型/生图边界使用最小确定性 Stub。
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from musespiral.services import (
    brand_kit_service,
    compose_service,
    feedback_loop_service,
    materials_service,
    media_gen_service,
    style_dna_service,
    xhs_deck_service,
)
from musespiral.studio.actions import _ACTION_ROUTES
from musespiral.studio.routing import _get_response
from musespiral.studio.security import _HttpError, _StudioContext


@pytest.fixture(autouse=True)
def _isolate_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def studio_ctx(tmp_path: Path) -> _StudioContext:
    root = tmp_path / "workspace"
    root.mkdir()
    return _StudioContext(root=root)


def _fake_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (245, 240, 230)).save(buf, format="PNG")
    return buf.getvalue()


def test_c1_style_dna_lifecycle_bind_and_downstream_consumption(
    studio_ctx: _StudioContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1 全链：Style DNA 读写/保护内置默认/绑定文章与书稿/下游 XHS 图卡与生图消费。"""
    # 1. GET /api/style-dna（只读零落盘，含内置默认）
    code, _ct, raw = _get_response(studio_ctx, "/api/style-dna", {})
    assert code == 200
    initial = json.loads(raw.decode("utf-8"))
    assert initial["ok"] is True
    assert initial["default_id"] == style_dna_service.DEFAULT_DNA_ID
    assert not style_dna_service.style_dna_path().exists()

    # 2. 内置默认基因受保护，拒绝删除
    with pytest.raises(_HttpError) as exc_info:
        _ACTION_ROUTES["/api/style-dna/delete"](
            studio_ctx, {"id": style_dna_service.DEFAULT_DNA_ID}
        )
    assert exc_info.value.code == 400

    # 3. 建一个 Brand Kit + 保存自定义 Style DNA
    brand_kit_service.save_brand_kit({
        "id": "warm_tech_kit",
        "name": "暖纸极客包",
        "theme": "ember",
        "palette": {"bg": "#FAF7F2", "ink": "#1F1D1A", "accent": "#C85A32"},
    })
    saved = _ACTION_ROUTES["/api/style-dna/save"](
        studio_ctx,
        {
            "id": "dna_warm_tech_v1",
            "name": "暖纸极客测试风",
            "scope": "global",
            "brand_kit_id": "warm_tech_kit",
            "voice_persona": "tech_columnist",
            "visual_lock": {
                "style_prompt_prefix": "editorial warm paper illustration",
                "negative_prompt": "neon, watermark",
                "aspect_ratio_default": "3:4",
                "seed": 421908,
                "reference_asset_ids": ["mat_ref_001"],
            },
            "video_defaults": {
                "renderer": "html_motion",
                "transition": "fade",
                "bgm_volume_db": -18.0,
            },
        },
    )
    assert saved["ok"] is True
    assert style_dna_service.style_dna_path().is_file()

    # 4. 绑定到文章（frontmatter 写入 + F43 备份）与书稿（book.json 写入）
    art = studio_ctx.root / "demo.md"
    art.write_text("---\ntitle: 测试文章\n---\n\n## 第一节\n正文内容。\n", encoding="utf-8")
    bdir = studio_ctx.root / "my_novel.book"
    bdir.mkdir()
    (bdir / "book.json").write_text(json.dumps({"title": "测试小说"}), encoding="utf-8")

    bound = _ACTION_ROUTES["/api/style-dna/bind"](
        studio_ctx,
        {"style_dna_id": "dna_warm_tech_v1", "article": "demo.md", "book_slug": "my_novel"},
    )
    assert bound["ok"] is True and bound["style_dna_id"] == "dna_warm_tech_v1"
    assert "style_dna_id: dna_warm_tech_v1" in art.read_text(encoding="utf-8")
    assert any(p.name.startswith("demo.md.bak.") for p in studio_ctx.root.iterdir())
    assert style_dna_service.resolve_style_dna_for_article(art)["id"] == "dna_warm_tech_v1"
    assert style_dna_service.resolve_style_dna_for_book(bdir)["id"] == "dna_warm_tech_v1"

    # 5. 下游消费 ①：XHS Deck 自动解析文章绑定的 Style DNA → 继承 Brand Kit 主题 ember
    monkeypatch.setattr(xhs_deck_service, "_try_render_slides_playwright", lambda *a, **kw: None)
    deck_res = xhs_deck_service.build_deck(art, article_rel="demo.md")
    assert deck_res["ok"] is True
    assert deck_res["deck"]["theme"] == "ember"

    # 6. 下游消费 ②：media_gen_service.preview 注入 visual_lock（前缀/负向词/seed/lock_mode）
    captured: dict = {}

    def _stub_generate_image(*, prompt: str, size: str, seed=None, **kw):
        captured["prompt"] = prompt
        captured["seed"] = seed
        return {
            "data": _fake_png_bytes(),
            "provider": "stub",
            "model": "stub-img",
            "size": size,
        }

    monkeypatch.setattr(media_gen_service, "_generate_image", _stub_generate_image)
    prev = media_gen_service.preview("一位在书房写作的工程师", style_dna_id="dna_warm_tech_v1")
    assert prev["style_dna_id"] == "dna_warm_tech_v1"
    assert prev["lock_mode"] == "prompt_fallback"
    assert captured["seed"] == 421908
    assert "editorial warm paper illustration" in captured["prompt"]
    assert "Avoid: neon, watermark" in captured["prompt"]
    sidecar = media_gen_service.read_preview_sidecar(prev["preview_id"])
    assert sidecar["style_dna_id"] == "dna_warm_tech_v1"

    # 7. 删除自定义 DNA 成功
    deleted = _ACTION_ROUTES["/api/style-dna/delete"](studio_ctx, {"id": "dna_warm_tech_v1"})
    assert deleted["ok"] is True and deleted["deleted"] == "dna_warm_tech_v1"


def test_c2_feedback_distill_promote_and_compose_prompt_injection(
    studio_ctx: _StudioContext,
) -> None:
    """C2 全链：水军过滤 → 提炼预览零落盘 → 显式晋升约束与选题 → 起稿自动注入 Top 8 约束。"""
    csv_text = (
        "platform,author,comment\n"
        "zhihu,读者A,观点很扎实，但缺少具体的实测耗时数据对比，希望下次加上实测表格。\n"
        "zhihu,读者B,同感，每次看评测最关心具体跑了多少秒、花了多少 Token，光讲原理不够解渴。\n"
        "wechat,读者C,能不能专门写一期《如何用本地工作流做 3 分钟知识讲解视频》？\n"
        "wechat,水军D,加V领取暴富秘籍123456\n"
    )

    # 1. 提炼预览：水军被过滤、产出约束与选题、且绝不写盘
    distilled = _ACTION_ROUTES["/api/feedback/distill_actions"](
        studio_ctx, {"text": csv_text, "use_ai": False}
    )
    assert distilled["ok"] is True
    assert distilled["spam_filtered"] == 1
    assert distilled["comments_used"] == 3
    assert len(distilled["writing_constraints"]) >= 1
    assert any("耗时" in c["rule_text"] for c in distilled["writing_constraints"])
    assert any("3 分钟知识讲解视频" in t["title"] for t in distilled["next_topics"])
    # 预览先行红线：未确认前不落盘
    assert not feedback_loop_service.constraints_path().exists()

    # 2. 显式确认晋升写作约束
    promoted_c = _ACTION_ROUTES["/api/feedback/promote_constraints"](
        studio_ctx, {"constraints": distilled["writing_constraints"][:1]}
    )
    assert promoted_c["ok"] is True and len(promoted_c["added_ids"]) == 1
    assert feedback_loop_service.constraints_path().is_file()

    # GET /api/feedback/constraints 可读
    code, _ct, raw = _get_response(studio_ctx, "/api/feedback/constraints", {"enabled_only": ["1"]})
    assert code == 200
    listed = json.loads(raw.decode("utf-8"))
    assert listed["total"] == 1

    # 3. 显式确认晋升选题至素材库
    promoted_t = _ACTION_ROUTES["/api/feedback/promote_topics"](
        studio_ctx, {"topics": distilled["next_topics"][:1]}
    )
    assert promoted_t["ok"] is True and promoted_t["total"] == 1
    topic_mat = materials_service.get_material(promoted_t["promoted"][0]["id"])
    assert topic_mat is not None
    assert topic_mat["payload"]["meta"]["sub_type"] == "topic_idea"

    # 4. 起稿自动注入写作约束，并返回 applied_constraint_ids
    compose_service.new_session("fb_loop_demo", "如何用本地工作流做 3 分钟知识讲解视频", root=studio_ctx.root)
    seen_prompts: list[str] = []

    def _stub_chat(messages, *, task=None, **kw):
        seen_prompts.append(messages[0]["content"])
        return "<<<block kind:heading>>># 实测对比\n\n<<<block kind:para>>>本文附带实测耗时与 Token 表格。\n"

    gen = compose_service.generate("fb_loop_demo", root=studio_ctx.root, chat_fn=_stub_chat)
    assert len(seen_prompts) == 1
    assert "读者反馈写作约束" in seen_prompts[0]
    assert "耗时" in seen_prompts[0]
    assert gen["applied_constraint_ids"] == promoted_c["added_ids"]
