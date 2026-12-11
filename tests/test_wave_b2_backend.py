"""Wave B-2 · B2-S1 服务层：语境装配 / 实时 Slop / 素材绑定 / 批注子集 / AI 语境注入。

正典：《musespiral-WaveB2-专栏与深度长文工作台-详细设计-2026-12-07》§3.1.1 /
§3.3.1 / §3.3.2 / §3.3.3 / §3.3.4 与 §四 B2-S1 Done Criteria。
端点界的 HTTP 行为与契约三锁在 `test_wave_b2_api.py`。

隔离：`MUSESPIRAL_HOME` 与工作区全在 tmp_path；LLM 全替身——零出网零计费。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.core.article_sources import (
    MAX_BUNDLE_CONTEXT_CHARS,
    SourceBinding,
    format_bundle_context,
    merge_frontmatter_sources,
    normalize_source_binding,
    project_compose_sources,
)
from musespiral.services import editor_context_service as ctx_svc
from tests.wave_b2_helpers import (  # noqa: F401 —— fixture 需要模块级名字
    add_text_material,
    article,
    isolate_home,
    studio_root,
)

# ── L2：article_sources 四纯函数 ────────────────────────────────


def test_normalize_source_binding_fallbacks() -> None:
    b = normalize_source_binding({"title": "甲"}, fallback_id="src_01")
    assert (b.id, b.material_id, b.title, b.kind) == ("src_01", "", "甲", "material")
    with pytest.raises(ValueError):
        normalize_source_binding({"title": "无 id"})
    with pytest.raises(ValueError):
        normalize_source_binding("不是对象")  # type: ignore[arg-type]
    assert len(normalize_source_binding({"id": "x", "excerpt": "字" * 400}).excerpt) == 180


def test_merge_keeps_existing_order_and_dedups_by_material_id_then_id() -> None:
    existing = [
        {"id": "old_ref", "title": "旧引用"},
        {"id": "m1", "material_id": "m1", "title": "既有素材"},
        "bare_string_key",
    ]
    incoming = [
        SourceBinding(id="m1", material_id="m1", title="重复素材"),
        SourceBinding(id="m2", material_id="m2", title="新素材"),
        SourceBinding(id="old_ref", material_id="", title="重复短键"),
    ]
    merged = merge_frontmatter_sources(existing, incoming)
    assert [e.get("id") for e in merged] == ["old_ref", "m1", "bare_string_key", "m2"]
    assert merged[1]["title"] == "既有素材"  # 既有值优先，不被新条目覆盖
    assert merged[3]["title"] == "新素材"
    with pytest.raises(ValueError, match="超上限"):
        merge_frontmatter_sources(
            [{"id": f"s{i}"} for i in range(3)],
            [SourceBinding(id="extra", material_id="", title="")],
            max_items=3,
        )


def test_project_compose_sources_maps_materials_and_files() -> None:
    projected = project_compose_sources(
        [
            {"path": "material://mat_abc", "sections": [], "material_id": "mat_abc"},
            {"path": "/kb/中文素材名.md", "sections": ["一"]},
            {"path": "material://mat_abc", "sections": []},  # 虚拟定位符重复 id 去重
            {"path": "/kb/another.md", "sections": []},
            {"sections": []},  # 无 path 无 id：跳过
        ]
    )
    assert [(b.id, b.material_id, b.kind) for b in projected] == [
        ("mat_abc", "mat_abc", "material"),
        ("src_01", "", "article"),
        ("src_02", "", "article"),
    ]
    assert [b.title for b in projected[1:]] == ["中文素材名", "another"]


def test_format_bundle_context_is_bounded_and_silent_when_empty() -> None:
    assert format_bundle_context([]) == ""
    bindings = [
        SourceBinding(id=f"src_{i:02d}", material_id="", title="素材" + "长" * 40, excerpt="摘" * 120)
        for i in range(30)
    ]
    text = format_bundle_context(bindings)
    assert len(text) <= MAX_BUNDLE_CONTEXT_CHARS and "[@src_00]" in text
    short = format_bundle_context(bindings, max_chars=200)
    assert len(short) <= 200 and short.startswith("【绑定素材参考】")


# ── L3：slop_check_buffer / load_article_ai_context ───────────


def test_slop_check_buffer_five_dimensions_and_line_hits(article: Path) -> None:
    body = (
        "# 标题\n\n值得注意的是，这是一个测试。首先看背景，其次看架构，最后看取舍。\n\n"
        "第一，赋能；第二，抓手；第三，闭环。绝对是最好的方案。\n\n"
        "总而言之，未来已来！\n"
    )
    out = ctx_svc.slop_check_buffer(body, article_path=article)
    assert out["ok"] is True
    assert 0 <= out["score"] <= 100 and out["grade"] in ("CLEAN", "MILD", "SLOP")
    assert out["threshold"] >= 1 and out["persona"] == "default"
    assert [d["id"] for d in out["dimensions"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert [d["max"] for d in out["dimensions"]] == [35.0, 25.0, 15.0, 15.0, 10.0]
    terms = {h["term"] for h in out["hits"]}
    assert "值得注意的是" in terms and "赋能" in terms
    assert all(set(h) == {"line", "term", "category", "snippet"} for h in out["hits"])
    assert all(h["line"] >= 1 for h in out["hits"])
    banned = {h["word"] for h in out["banned_hits"]}  # 违禁词独立通道（banned_words 表）
    assert "绝对" in banned and "最好" in banned
    clean = ctx_svc.slop_check_buffer("短句。另一句更短。又一句略长一点的句子。")
    assert clean["score"] <= 20 and clean["banned_hits"] == []


def test_load_article_ai_context_persona_override_and_missing_material(article: Path) -> None:
    material = add_text_material("实证笔记", "背景。\n\n实测延迟降低了 42%。")
    article.write_text(
        "---\ntitle: 语境\nvoice_persona: tech-column\n"
        f"sources:\n  - id: {material['id']}\n  - id: mat_gone\n---\n"
        "\n第一段：背景与动机。\n\n第二段：实测延迟降低了 42%。\n",
        encoding="utf-8",
    )
    loaded = ctx_svc.load_article_ai_context(article)
    assert loaded["voice_persona"] == "tech-column"
    assert loaded["source_count"] == 2  # 单条素材缺失也计入绑定（静默跳过补全）
    assert material["id"] in loaded["bundle_context"]
    assert "实测延迟降低了 42%" in loaded["bundle_context"]
    assert len(loaded["bundle_context"]) <= MAX_BUNDLE_CONTEXT_CHARS
    assert ctx_svc.load_article_ai_context(article, persona_override="news")["voice_persona"] == "news"
    bare = article.parent / "bare.md"
    bare.write_text("正文。", encoding="utf-8")
    assert ctx_svc.load_article_ai_context(bare) == {
        "voice_persona": "", "bundle_context": "", "source_count": 0,
    }


def test_bind_article_sources_service_round_trip(article: Path, studio_root: Path) -> None:
    """正文零改动 + 版本池留档 + 幂等（无新增不落盘不产空备份）。"""
    from musespiral.studio.annotations import _read_article_text, _split_head_body

    material = add_text_material("实证笔记", "实测延迟降低了 42%。")
    before_body = _split_head_body(_read_article_text(article))[1]
    out = ctx_svc.bind_article_sources(article, [material["id"], "mat_missing", material["id"]])
    assert out["added"] == 1 and out["skipped"] == ["mat_missing"]
    assert out["backup"].startswith("demo.md.bak.") and (studio_root / out["backup"]).is_file()
    assert out["sources"][0]["title"] == "实证笔记"
    assert _split_head_body(_read_article_text(article))[1] == before_body  # 正文逐字节不变
    again = ctx_svc.bind_article_sources(article, [material["id"]])
    assert again["added"] == 0 and again["backup"] == ""
    with pytest.raises(ValueError, match="全部无效"):
        ctx_svc.bind_article_sources(article, ["mat_ghost"])
    with pytest.raises(ValueError, match="为空"):
        ctx_svc.bind_article_sources(article, [])


def test_bind_article_sources_supports_manual_extra_bindings(article: Path) -> None:
    material = add_text_material("实证笔记", "正文。")
    out = ctx_svc.bind_article_sources(
        article,
        [material["id"]],
        extra_bindings=[{"id": "ext_paper", "title": "外部论文", "url": "https://example.org/p"}],
    )
    assert out["added"] == 2
    assert [s["id"] for s in out["sources"]] == [material["id"], "ext_paper"]
    assert out["sources"][1]["url"] == "https://example.org/p"


# ── annotate_service：annotation_ids 子集 + overwrite ─────────


def test_annotate_rewrite_single_annotation_subset(article: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.services import annotate_service

    sent: list[str] = []
    monkeypatch.setattr(
        annotate_service, "chat",
        lambda messages, **kw: sent.append(messages[-1]["content"]) or "改写后的正文。",
    )
    annotations = [
        {"id": "a1", "line_start": 2, "line_end": 2, "comment": "改口语化"},
        {"id": "a2", "line_start": 4, "line_end": 4, "comment": "补一句结尾"},
    ]
    out = annotate_service.annotate_rewrite(article, annotations, annotation_ids=["a2"])
    assert out.name == "demo.annotated.md" and out.is_file()
    assert "补一句结尾" in sent[0] and "改口语化" not in sent[0]
    with pytest.raises(ValueError, match="指定的批注不存在或已删除"):
        annotate_service.annotate_rewrite(article, annotations, annotation_ids=["ghost"], overwrite=True)


def test_annotate_rewrite_overwrite_default_false(article: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.services import annotate_service

    monkeypatch.setattr(annotate_service, "chat", lambda messages, **kw: "改写后的正文。")
    annotations = [{"id": "a1", "line_start": 2, "line_end": 2, "comment": "改口语化"}]
    orig = article.read_bytes()
    first = annotate_service.annotate_rewrite(article, annotations)
    assert first.is_file()
    with pytest.raises(FileExistsError, match="已存在"):  # 缺省 False：存量守卫不变
        annotate_service.annotate_rewrite(article, annotations)
    assert annotate_service.annotate_rewrite(article, annotations, overwrite=True) == first
    assert article.read_bytes() == orig  # 原文始终一字节未动


# ── editor_ai_service：bundle_context + persona ────────────────


def test_editor_ai_bundle_context_prepended_and_budgeted(monkeypatch: pytest.MonkeyPatch) -> None:
    from musespiral.infra import ai
    from musespiral.infra.ai import gateway as gateway_mod
    from musespiral.services import editor_ai_service as svc

    ai.save_ai_config("http://127.0.0.1:9/v1", "sk-b2s1-test", "b2s1-model")
    assert ai.ai_configured("editor_expand") is True
    seen: list[str] = []

    def fake(messages, *, task, temperature=0.6, timeout=120, profile=None):
        seen.append(messages[-1]["content"])
        return "产出"

    monkeypatch.setattr(gateway_mod, "_real_chat", fake)
    out = svc.run_action(
        "expand", "选中一句。", "紧邻上下文。", bundle_context="【绑定素材参考】\n- [@m1] 实证"
    )
    assert out["gen"] == "产出"
    prompt = seen[0]
    assert "【绑定素材参考】" in prompt and "紧邻上下文。" in prompt
    assert prompt.index("【绑定素材参考】") < prompt.index("紧邻上下文。")
    # 超预算：参考块被裁，紧邻上下文完整保留
    near = "近上下文" * 10
    svc.run_action("qa", "选中。", near, bundle_context="参" * (svc.CONTEXT_MAX_CHARS + 500))
    assert near in seen[-1] and len(seen[-1]) <= svc.CONTEXT_MAX_CHARS + 200
    svc.run_action("rewrite", "选中。", bundle_context="【绑定素材参考】\n- [@m9] 其它")
    assert "[@m9]" in seen[-1]


def test_editor_ai_bundle_context_type_error() -> None:
    from musespiral.services import editor_ai_service as svc

    with pytest.raises(svc.EditorAIError, match="bundle_context"):  # 类型错先于配置闸门
        svc.run_action("expand", "选中。", bundle_context=42)  # type: ignore[arg-type]
    with pytest.raises(svc.EditorAIError, match="bundle_context"):
        svc.run_ghost("上下文", bundle_context=["x"])  # type: ignore[arg-type]


# ── compose：adopt 回写 sources/voice_persona + persona 动作 ──


REPLY = (
    "<<<block kind:heading>>># 专栏稿\n\n"
    "<<<block kind:para>>>正文第一段。\n\n"
    "<<<block kind:para>>>正文第二段。"
)


def test_compose_adopt_writes_sources_and_voice_persona(
    studio_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import frontmatter

    from musespiral.services import compose_service

    monkeypatch.setattr(compose_service, "_chat", lambda messages, **kw: REPLY)
    material = add_text_material("实证笔记", "实测延迟降低了 42%。")
    compose_service.new_session("col", "专栏", root=studio_root, voice_persona="tech-column")
    compose_service.add_source("col", None, None, root=studio_root, material_id=material["id"])
    compose_service.generate("col", root=studio_root)
    import json

    meta = json.loads((studio_root / "col.compose" / "session.json").read_text(encoding="utf-8"))
    assert meta["voice_persona"] == "tech-column"
    for block in meta["rounds"][0]["blocks"]:
        compose_service.decide("col", 1, block["id"], "keep", root=studio_root)
    compose_service.adopt("col", root=studio_root)

    post = frontmatter.load(studio_root / "col.md")
    assert post.metadata["voice_persona"] == "tech-column"
    sources = post.metadata["sources"]
    # L2 投影是纯函数（不读素材库）：kind 取缺省 material，标题留空由
    # citation_service 回退素材库真值（§3.1.2 解析口径）
    assert [(s["id"], s["material_id"], s["kind"]) for s in sources] == [
        (material["id"], material["id"], "material")
    ]
    assert post.metadata["source"] == f"material://{material['id']}"  # 既有归因不受影响


def test_compose_persona_action_and_detail_readback(studio_root: Path) -> None:
    from musespiral.services import compose_service
    from musespiral.studio import compose_actions
    from musespiral.studio.security import _HttpError, _StudioContext

    compose_service.new_session("p1", "T", root=studio_root)
    ctx = _StudioContext(root=studio_root)
    out = compose_actions._action_compose_novel_summary(
        ctx, {"confirm": True, "slug": "p1", "action": "persona", "voice_persona": " news "}
    )
    assert out == {"ok": True, "action": "persona", "slug": "p1", "voice_persona": "news"}
    assert compose_service.session_detail("p1", root=studio_root)["voice_persona"] == "news"
    out = compose_actions._action_compose_novel_summary(
        ctx, {"confirm": True, "slug": "p1", "action": "persona", "voice_persona": ""}
    )
    assert out["voice_persona"] == ""  # 空串 = 回档案 active_persona
    with pytest.raises(_HttpError) as exc:
        compose_actions._action_compose_novel_summary(
            ctx, {"confirm": True, "slug": "p1", "action": "persona", "voice_persona": 1}
        )
    assert exc.value.code == 400
