"""Wave B-2 · B2-S1 端点层：两条新 POST 的 HTTP 行为 + 契约三锁。

正典：《musespiral-WaveB2-专栏与深度长文工作台-详细设计-2026-12-07》§3.4.2 /
§3.4.3 / §四 B2-S1 Done Criteria 2-3。服务层纯逻辑在 `test_wave_b2_backend.py`。

隔离：真实回环 Studio（127.0.0.1，端口 0）+ tmp_path 工作区；零出网零计费。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral.services import editor_context_service as ctx_svc
from tests.wave_b2_helpers import (  # noqa: F401 —— fixture 需要模块级名字
    add_text_material,
    article,
    isolate_home,
    request,
    server,
    studio_root,
)

VOICE_MD = """---
version: 1
active_persona: default
slop_threshold: 35
---

## 人设档位 (Personas)

### persona:default
- label: 默认
- tone: 克制
- sentence_len_target: [14, 28]
- burstiness_min: 0.36
- para_len_max: 160

### persona:tech-column
- label: 技术专栏
- tone: 实证导向
- sentence_len_target: [14, 28]
- burstiness_min: 0.36
- para_len_max: 160
"""


# ── POST /api/article/slop-check ──────────────────────────────


def test_slop_check_endpoint_golden_path_and_confirm_gate(
    server, article: Path, isolate_home: Path
) -> None:
    (isolate_home / "VOICE.md").write_text(VOICE_MD, encoding="utf-8")
    body = "值得注意的是，首先看背景，其次看架构，最后看取舍。\n"
    code, ctype, payload = request(
        server,
        "POST",
        "/api/article/slop-check",
        {"confirm": True, "content": body, "article": "demo.md", "persona": "tech-column"},
    )
    assert code == 200 and ctype.startswith("application/json"), payload
    assert set(payload) == {
        "ok", "score", "grade", "threshold", "persona", "dimensions", "hits", "banned_hits",
    }, sorted(payload)
    assert payload["ok"] is True and payload["persona"] == "tech-column"
    assert payload["threshold"] == 35
    assert [d["id"] for d in payload["dimensions"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert payload["hits"] and payload["hits"][0]["line"] >= 1

    code, _, err = request(server, "POST", "/api/article/slop-check", {"content": body})
    assert code == 400 and "confirm" in err["error"]  # 人审闸门

    for bad in ({}, {"content": 42}, {"content": "字" * (ctx_svc.SLOP_CONTENT_MAX_CHARS + 1)}):
        code, _, err = request(server, "POST", "/api/article/slop-check", {"confirm": True, **bad})
        assert code == 400 and "content" in err["error"], bad

    code, _, err = request(
        server, "POST", "/api/article/slop-check", {"confirm": True, "content": "x", "persona": 1}
    )
    assert code == 400 and "persona" in err["error"]
    code, _, _ = request(  # 路径越界（_resolve_file）
        server,
        "POST",
        "/api/article/slop-check",
        {"confirm": True, "content": "x", "article": "../escape.md"},
    )
    assert code == 400


def test_slop_check_endpoint_persona_falls_back_to_article_frontmatter(
    server, article: Path, isolate_home: Path
) -> None:
    (isolate_home / "VOICE.md").write_text(VOICE_MD, encoding="utf-8")
    article.write_text(
        f"---\ntitle: 带人设\nvoice_persona: tech-column\n---\n{BODY_TAIL}", encoding="utf-8"
    )
    code, _, payload = request(
        server,
        "POST",
        "/api/article/slop-check",
        {"confirm": True, "content": "短句。另一句。", "article": "demo.md"},
    )
    assert code == 200 and payload["ok"] is True
    assert payload["persona"] == "tech-column"  # 请求未给 persona → 读 frontmatter
    # 显式 persona 优先于 frontmatter（default 是 VOICE.md 的 active_persona）
    code, _, payload = request(
        server,
        "POST",
        "/api/article/slop-check",
        {"confirm": True, "content": "短句。", "article": "demo.md", "persona": "default"},
    )
    assert code == 200 and payload["persona"] == "default"


def test_slop_check_unknown_persona_falls_back_to_active(server, article: Path) -> None:
    """未知 persona 不报错：resolve_persona 回档案 active_persona（voice 模块同口径）。"""
    code, _, payload = request(
        server,
        "POST",
        "/api/article/slop-check",
        {"confirm": True, "content": "短句。", "persona": "no_such_persona"},
    )
    assert code == 200 and payload["persona"] == "default"


BODY_TAIL = "\n第一段：背景与动机。\n"


def test_slop_check_endpoint_never_needs_ai_config(server, article: Path) -> None:
    """零 LLM 面：AI 完全未配置（本用例从不写 ai.json）也照常 200。"""
    from musespiral.infra import ai

    assert ai.ai_configured("editor_expand") is False
    code, _, payload = request(
        server, "POST", "/api/article/slop-check", {"confirm": True, "content": "短句。另一句。"}
    )
    assert code == 200 and payload["ok"] is True


# ── POST /api/article/bind-sources ────────────────────────────


def test_bind_sources_endpoint_merges_dedups_and_keeps_body(
    server, article: Path, studio_root: Path
) -> None:
    m1 = add_text_material("实证笔记", "实测延迟降低了 42%。")
    m2 = add_text_material("访谈记录", "性能是第一优先级。")
    text_before = article.read_text(encoding="utf-8")
    body_before = text_before.split("---\n", 2)[2]
    code, ctype, payload = request(
        server,
        "POST",
        "/api/article/bind-sources",
        {
            "confirm": True,
            "article": "demo.md",
            "material_ids": [m1["id"], m2["id"], "mat_missing", m1["id"]],
        },
    )
    assert code == 200 and ctype.startswith("application/json"), payload
    assert payload["ok"] is True and payload["added"] == 2
    assert payload["skipped"] == ["mat_missing"]
    assert payload["backup"].startswith("demo.md.bak.")
    assert (studio_root / payload["backup"]).is_file()  # 写前留档真落盘
    assert [s["id"] for s in payload["sources"]] == [m1["id"], m2["id"]]
    assert payload["sources"][0]["title"] == "实证笔记"

    import frontmatter

    text_after = article.read_text(encoding="utf-8")
    assert text_after.split("---\n", 2)[2] == body_before  # 正文零改动
    post = frontmatter.load(article)
    assert [s["id"] for s in post.metadata["sources"]] == [m1["id"], m2["id"]]

    code, _, again = request(  # 幂等：无新增不落备份
        server,
        "POST",
        "/api/article/bind-sources",
        {"confirm": True, "article": "demo.md", "material_ids": [m1["id"]]},
    )
    assert code == 200 and again["ok"] is True and again["added"] == 0
    assert again["backup"] == ""


def test_bind_sources_endpoint_gates_and_errors(server, article: Path) -> None:
    m1 = add_text_material("实证笔记", "正文。")
    code, _, err = request(
        server, "POST", "/api/article/bind-sources",
        {"article": "demo.md", "material_ids": [m1["id"]]},
    )
    assert code == 400 and "confirm" in err["error"]
    for bad in (
        {"material_ids": "mat_x"},
        {"material_ids": [1, 2]},
        {"material_ids": None},
        {"material_ids": []},  # 空数组 = 形状错 → 400（B2 §3.4.2），非 200 {ok:false}
    ):
        code, _, err = request(
            server, "POST", "/api/article/bind-sources", {"confirm": True, "article": "demo.md", **bad}
        )
        assert code == 400 and "material_ids" in err["error"], bad
    code, _, _ = request(
        server, "POST", "/api/article/bind-sources",
        {"confirm": True, "article": "nope.md", "material_ids": [m1["id"]]},
    )
    assert code == 404
    code, _, _ = request(
        server, "POST", "/api/article/bind-sources",
        {"confirm": True, "article": "../x.md", "material_ids": [m1["id"]]},
    )
    assert code == 400
    code, _, payload = request(  # 全部无效：形状对、业务失败 → 200 {ok:false}
        server, "POST", "/api/article/bind-sources",
        {"confirm": True, "article": "demo.md", "material_ids": ["mat_ghost"]},
    )
    assert code == 200 and payload["ok"] is False and "mat_ghost" in payload["error"]


# ── compose 端点：new 收 voice_persona ────────────────────────


def test_compose_new_accepts_voice_persona(server, studio_root: Path) -> None:
    import json

    code, _, payload = request(
        server,
        "POST",
        "/api/compose/new",
        {"confirm": True, "slug": "np", "title": "T", "voice_persona": " tech-column "},
    )
    assert code == 200 and payload["ok"] is True, payload
    meta = json.loads((studio_root / "np.compose" / "session.json").read_text(encoding="utf-8"))
    assert meta["voice_persona"] == "tech-column"
    code, _, err = request(
        server, "POST", "/api/compose/new", {"confirm": True, "slug": "np2", "voice_persona": 1}
    )
    assert code == 400 and "voice_persona" in err["error"]


# ── POST /api/action/annotate_rewrite：annotation_ids / overwrite HTTP 面（#17）──
#
# 服务函数 annotate_service.annotate_rewrite 的 annotation_ids 子集已在
# test_wave_b2_backend.py::test_annotate_rewrite_single_annotation_subset 覆盖；但
# **action 层的形状校验**（annotation_ids 类型错 → 400、指定批注不存在 → 200{ok:false}）
# 此前只有服务层断言、零 HTTP 面断言（缺口 #17）。本段打真实回环端点锁这两支 +
# overwrite 类型支 + confirm 闸门。


def _add_annotation(server, article_rel: str, comment: str, line_start: int = 2) -> str:
    code, _, payload = request(
        server, "POST", "/api/annotations/add",
        {"confirm": True, "path": article_rel, "line_start": line_start, "comment": comment},
    )
    assert code == 200 and payload["ok"] is True, payload
    return payload["annotation"]["id"]


def test_annotate_rewrite_confirm_gate_and_annotation_id_shapes(server, article: Path) -> None:
    # 缺 confirm → 全局写闸门 400（动作接口仅 POST + 人审闸门）
    code, _, err = request(server, "POST", "/api/action/annotate_rewrite", {"article": "demo.md"})
    assert code == 400 and "confirm" in err["error"]
    # annotation_ids 形状错 → 400：值非数组 / 元素含非字符串 / 元素为空白串 / 空数组
    for bad in ("mat_x", [1, 2], ["  "], []):
        code, _, err = request(
            server, "POST", "/api/action/annotate_rewrite",
            {"confirm": True, "article": "demo.md", "annotation_ids": bad},
        )
        assert code == 400 and "annotation_ids" in err["error"], bad
    # overwrite 类型错 → 400（bool 子类外的任何值都拒）
    code, _, err = request(
        server, "POST", "/api/action/annotate_rewrite",
        {"confirm": True, "article": "demo.md", "overwrite": "yes"},
    )
    assert code == 400 and "overwrite" in err["error"]


def test_annotate_rewrite_no_annotations_and_unknown_id_are_200_ok_false(
    server, article: Path
) -> None:
    # 无批注（形状对、业务失败）→ 200 {ok:false}，不是 400
    code, ctype, payload = request(
        server, "POST", "/api/action/annotate_rewrite", {"confirm": True, "article": "demo.md"}
    )
    assert code == 200 and ctype.startswith("application/json"), payload
    assert payload["ok"] is False and "没有批注" in payload["error"]
    # 指定批注不存在 / 已删除 → 200 {ok:false}（有批注但 id 不命中）
    _add_annotation(server, "demo.md", "改口语化")
    code, _, payload = request(
        server, "POST", "/api/action/annotate_rewrite",
        {"confirm": True, "article": "demo.md", "annotation_ids": ["ghost"]},
    )
    assert code == 200 and payload["ok"] is False
    assert "指定的批注不存在或已删除" in payload["error"]


def test_annotate_rewrite_valid_ids_and_overwrite_reach_ai_gate(server, article: Path) -> None:
    """形状与批注命中均通过后落到「AI 未配置」闸门（200 {ok:false}）；overwrite=true
    通过 bool 校验不返 400（此面此前零断言）。"""
    aid = _add_annotation(server, "demo.md", "补一句结尾")
    for extra in ({"annotation_ids": [aid]}, {"overwrite": True},
                  {"annotation_ids": [aid], "overwrite": True}):
        code, _, payload = request(
            server, "POST", "/api/action/annotate_rewrite",
            {"confirm": True, "article": "demo.md", **extra},
        )
        assert code == 200 and payload["ok"] is False and "AI 未配置" in payload["error"], extra


# ── 契约三锁：81 GET / 151 POST / 37 KINDS / 43 TASKS ──────────


def test_b2_s1_contract_delta_and_no_job_or_task_growth() -> None:
    import ast
    from pathlib import Path as _Path

    from musespiral.infra.ai.profiles import TASKS
    from musespiral.jobs.store import KINDS
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.plugin_actions import POST_DYNAMIC_SURFACE
    from musespiral.studio.routing import _GET_ROUTES, _SSE_GET_ROUTES
    from musespiral.studio.server import _BINARY_POST_ROUTES

    root = _Path(__file__).resolve().parent.parent
    tree = ast.parse((root / "tests" / "test_architecture.py").read_text(encoding="utf-8"))
    consts: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id.startswith("CONTRACT_"):
                consts[target.id] = ast.literal_eval(node.value)

    get_exact = consts["CONTRACT_GET_EXACT"]
    post_exact = consts["CONTRACT_POST_EXACT"]
    assert len(get_exact) == 93  # 89；P2 +1（materials/highlights）；WaveE +3
    assert len(post_exact) == 163  # 157；P2 +1（materials/highlights）；WaveE +5
    assert len(KINDS) == 40 and len(TASKS) == 47  # P1-2：KINDS +material_enrich；P2：TASKS +evidence_extract
    assert {"/api/article/slop-check", "/api/article/bind-sources"} <= set(post_exact)
    assert set(post_exact) == (
        set(_ACTION_ROUTES) | set(_BINARY_POST_ROUTES) | set(POST_DYNAMIC_SURFACE)
    )
    assert set(get_exact) == set(_GET_ROUTES) | set(_SSE_GET_ROUTES)
