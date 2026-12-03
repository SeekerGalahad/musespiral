"""B5 多 Agent 对抗式编审委员会 + 可验证引用图谱 行为测试（Wave 4 / W4-A）。

覆盖正典 Doc 03 §3 & §7.1 全部验收标准（纯行为断言，零源码字符串锚）：
  1. 类型化引用解析（[@src_id] / [@src_id#p12] / [@vid_id#04:15]）、跳过代码块与行内代码、
     Renderer 脚注编译并通过 render_checks、checks.py 死引用 WARN；
  2. citation_service 解析 frontmatter.sources（含 alias）与 materials 库回退 + #pN 段落摘录；
  3. reanchor_annotation ±2 行偏移精确修正与失配降级 approx（清空 suggested_replacement）；
  4. build_hunk_patch 1-based 闭区间 → 0-based 半开区间严格升序、body_sha256 冲突拒写、
     重叠区间报 EditorialOverlapError、端到端对接 Tier A3 article_apply(source="editorial", scope="hunks")；
  5. editorial_service.run_board 三角色并行执行、单角色 AIError 部分成功、零 LLM 确定性降级、
     Q4 落盘先行 SSE 事件广播（editorial.reviewer_done + editorial.done）、原文零触碰；
  6. Studio 端点（GET /api/article/citations, GET /api/editorial/latest,
     POST /api/action/editorial_review, POST /api/editorial/resolve）。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.content.citations import (
    compile_citations_html,
    extract_citations,
    parse_timestamp_seconds,
    validate_citations,
)
from musespiral.core.content.parser import parse_article
from musespiral.core.content.renderer import Renderer
from musespiral.core.materials import model as mat_model
from musespiral.core.quality import checks as quality_checks
from musespiral.core.quality.editorial import (
    EditorialAnnotation,
    EditorialConflictError,
    EditorialOverlapError,
    build_hunk_patch,
    compute_body_sha256,
    reanchor_annotation,
)
from musespiral.core.quality.render_checks import render_checks
from musespiral.infra.ai import AIError
from musespiral.infra.events import default_bus
from musespiral.services import article_apply, citation_service, editorial_service, materials_service


def _write_article(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ── 1. Citations L1 + Renderer + Checks ─────────────────────────


def test_extract_citations_skips_frontmatter_and_code() -> None:
    md = (
        "---\n"
        "title: 引用测试\n"
        "note: '[@in_frontmatter]'\n"
        "---\n"
        "第一句引用 [@k8s_paper#p4] 与视频 [@vid_demo#04:15-04:42]。\n"
        "行内代码 `[@inline_code]` 不应命中，但同行的 [@mat_01] 应命中。\n"
        "```python\n"
        "# [@in_fenced_code]\n"
        "```\n"
        "~~~\n"
        "[@in_tilde_code]\n"
        "~~~\n"
        "结尾引用 [@vid_long#01:02:03]。\n"
    )
    tokens = extract_citations(md)
    assert [(t.src_id, t.span, t.timestamp_s) for t in tokens] == [
        ("k8s_paper", "p4", None),
        ("vid_demo", "04:15-04:42", 255),
        ("mat_01", None, None),
        ("vid_long", "01:02:03", 3723),
    ]
    assert tokens[0].line == 5
    assert tokens[2].line == 6
    assert tokens[3].line == 13


def test_parse_timestamp_seconds_edge_cases() -> None:
    assert parse_timestamp_seconds("04:15") == 255
    assert parse_timestamp_seconds("04:15-04:42") == 255
    assert parse_timestamp_seconds("01:02:03") == 3723
    assert parse_timestamp_seconds("p12") is None
    assert parse_timestamp_seconds("04:75") is None
    assert parse_timestamp_seconds(None) is None


def test_renderer_compiles_citations_and_passes_render_checks(tmp_path: Path) -> None:
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    art_path = _write_article(
        tmp_path / "cite.md",
        "---\n"
        "title: 引用渲染测试\n"
        "cover: cover.png\n"
        "digest: 摘要\n"
        "sources:\n"
        "  - id: mat_1\n"
        "    alias: k8s_paper\n"
        "    title: Borg, Omega, and Kubernetes\n"
        "    url: https://example.org/k8s\n"
        "---\n"
        "正文引用 [@k8s_paper#p4] 一次，再次引用 [@k8s_paper#p4]，以及死链 [@missing_ref]。\n\n"
        "代码块中 `[@k8s_paper#p4]` 应原样保留。\n",
    )
    parsed = parse_article(art_path)
    cmap = citation_service.build_citation_map(art_path)
    html = Renderer().render(parsed, citation_map=cmap)

    assert "<sup>[1]</sup>" in html
    assert "Borg, Omega, and Kubernetes" in html
    assert "#p4" in html
    # 未解析的死引用保留原文不静默吞字
    assert "[@missing_ref]" in html
    # render_checks 剥离脚注 <ol> 后无外链残留 FAIL
    render_results = render_checks(html, parsed, art_path)
    assert not any(lvl == "FAIL" for lvl, _ in render_results)

    # checks.py 对未绑定死引用报 WARN（不报 FAIL）
    check_results = quality_checks.run_checks(parsed, art_path)
    warn_msgs = [msg for lvl, msg in check_results if lvl == "WARN"]
    assert any("[@missing_ref]" in m for m in warn_msgs)


def test_citation_service_resolves_frontmatter_and_materials_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    mat = materials_service.add_material(
        mat_model.make_material(
            mtype="text",
            source_id="manual",
            uri="https://example.org/perf",
            title="系统性能白皮书",
            payload={"text": "第一段背景介绍。\n\n第二段记录实测延迟降低了 42%。\n\n第三段结论。"},
            fetched_at="2026-12-03T00:00:00Z",
        )
    )
    mat_id = mat["id"]

    art_path = _write_article(
        tmp_path / "doc.md",
        f"---\n"
        f"title: 素材引用测试\n"
        f"sources:\n"
        f"  - id: {mat_id}\n"
        f"    alias: perf_paper\n"
        f"---\n"
        f"按别名引用 [@perf_paper#p2]，直接按素材 ID 引用 [@{mat_id}]，以及死引用 [@unknown_id]。\n",
    )
    res = citation_service.resolve_article_citations(art_path)
    assert res["ok"] is True
    assert res["broken_count"] == 1
    assert len(res["citations"]) == 3

    c0, c1, c2 = res["citations"]
    assert c0["resolved"] is True
    assert c0["material_id"] == mat_id
    assert c0["title"] == "系统性能白皮书"
    assert "42%" in c0["excerpt"]

    assert c1["resolved"] is True
    assert c1["material_id"] == mat_id

    assert c2["resolved"] is False
    assert c2["material_id"] is None


# ── 2. Reanchor & Hunk Patcher (Tier A3 Integration) ────────────


def test_reanchor_annotation_corrects_drift_and_downgrades_miss() -> None:
    lines = [
        "第 1 行标题背景。",
        "第 2 行铺垫内容。",
        "第 3 行：2025 年实测延迟降低了 80%。",
        "第 4 行后续讨论。",
        "第 5 行总结。",
    ]
    # LLM 偏移 +2 行（报第 5 行），重锚窗口 ±3 应精准修正回第 3 行
    lo, hi, conf, repl = reanchor_annotation(
        lines,
        line_start=5,
        line_end=5,
        original_snippet="2025 年实测延迟降低了 80%。",
        suggested_replacement="第 3 行：2025 年实测延迟降低了 42%。",
    )
    assert (lo, hi, conf) == (3, 3, "exact")
    assert repl == "第 3 行：2025 年实测延迟降低了 42%。"

    # 窗口内完全不存在的片段 → 降级 approx 且剥离 suggested_replacement
    lo2, hi2, conf2, repl2 = reanchor_annotation(
        lines,
        line_start=2,
        line_end=2,
        original_snippet="根本不存在的句子",
        suggested_replacement="危险替换",
    )
    assert conf2 == "approx"
    assert repl2 is None


def test_build_hunk_patch_and_apply_hunks_end_to_end() -> None:
    body = "第一行原文。\n第二行延迟降低 80%。\n第三行不变。\n第四行赋能生态抓手。\n"
    sha = compute_body_sha256(body)
    anns = [
        EditorialAnnotation(
            id="ed_b",
            hunk_id="hunk_0004_0004_bbbb",
            role="style_editor",
            verdict="SLOP",
            severity="medium",
            line_start=4,
            line_end=4,
            anchor_confidence="exact",
            original_snippet="第四行赋能生态抓手。",
            comment="删除空洞黑话",
            suggested_replacement="第四行用具体指标替代空话。",
            resolution="accepted",
        ),
        EditorialAnnotation(
            id="ed_a",
            hunk_id="hunk_0002_0002_aaaa",
            role="fact_checker",
            verdict="CONTRADICTED",
            severity="high",
            line_start=2,
            line_end=2,
            anchor_confidence="exact",
            original_snippet="第二行延迟降低 80%。",
            comment="素材实测为 42%",
            suggested_replacement="第二行延迟降低 42%。",
            resolution="accepted",
        ),
    ]

    hunks = build_hunk_patch(
        anns,
        current_body_sha256=sha,
        editorial_body_sha256=sha,
    )
    # 严格升序 + 0-based 半开区间 [line_start - 1, line_end)
    assert hunks == [
        {"old_start": 1, "old_end": 2, "new_lines": ["第二行延迟降低 42%。"]},
        {"old_start": 3, "old_end": 4, "new_lines": ["第四行用具体指标替代空话。"]},
    ]

    # 直接传入 Tier A3 apply_hunks 验证无缝对接
    merged, applied = article_apply.apply_hunks(body, hunks=hunks, base_sha256=sha)
    assert applied == 2
    assert merged == "第一行原文。\n第二行延迟降低 42%。\n第三行不变。\n第四行用具体指标替代空话。\n"


def test_build_hunk_patch_rejects_sha_mismatch_and_overlap() -> None:
    ann1 = EditorialAnnotation(
        id="ed_1",
        hunk_id="h1",
        role="fact_checker",
        verdict="CONTRADICTED",
        severity="high",
        line_start=2,
        line_end=4,
        anchor_confidence="exact",
        original_snippet="a",
        comment="c1",
        suggested_replacement="x",
        resolution="accepted",
    )
    ann2 = EditorialAnnotation(
        id="ed_2",
        hunk_id="h2",
        role="style_editor",
        verdict="SLOP",
        severity="medium",
        line_start=4,
        line_end=5,
        anchor_confidence="exact",
        original_snippet="b",
        comment="c2",
        suggested_replacement="y",
        resolution="accepted",
    )

    with pytest.raises(EditorialConflictError):
        build_hunk_patch(
            [ann1],
            current_body_sha256="a" * 64,
            editorial_body_sha256="b" * 64,
        )

    with pytest.raises(EditorialOverlapError) as exc_info:
        build_hunk_patch(
            [ann1, ann2],
            current_body_sha256="a" * 64,
            editorial_body_sha256="a" * 64,
        )
    assert "ed_1" in str(exc_info.value) and "ed_2" in str(exc_info.value)


# ── 3. Editorial Service: Parallel Board, Partial Success, Fallback, SSE ──


def test_editorial_board_parallel_three_roles_and_sse_post_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    art_path = _write_article(
        tmp_path / "article.md",
        "---\n"
        "title: 编审委员会测试\n"
        "---\n"
        "第一段：2025 年实测延迟降低了 80%。\n"
        "第二段：所有团队都必须立刻迁移到微服务架构。\n"
        "第三段：总而言之，赋能生态闭环是不可否认的趋势。\n",
    )
    original_content = art_path.read_text(encoding="utf-8")

    def fake_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        task = kwargs.get("task", "")
        if task == "editorial_factcheck":
            return json.dumps(
                [
                    {
                        "verdict": "CONTRADICTED",
                        "severity": "high",
                        "line_start": 3,  # 故意偏移 +2，验证重锚修正回第 1 行
                        "line_end": 3,
                        "original_snippet": "2025 年实测延迟降低了 80%。",
                        "comment": "素材记录为 42%，非 80%",
                        "evidence_refs": ["bench#p1"],
                        "suggested_replacement": "第一段：2025 年实测延迟降低了 42%。",
                    }
                ],
                ensure_ascii=False,
            )
        if task == "editorial_logic":
            return json.dumps(
                [
                    {
                        "verdict": "UNPROVEN_PREMISE",
                        "severity": "medium",
                        "line_start": 2,
                        "line_end": 2,
                        "original_snippet": "所有团队都必须立刻迁移到微服务架构。",
                        "comment": "小团队迁移微服务运维成本过高，缺乏前提限定",
                        "evidence_refs": [],
                        "suggested_replacement": "中大型团队在边界清晰后可考虑渐进拆分微服务。",
                    }
                ],
                ensure_ascii=False,
            )
        if task == "editorial_style":
            return json.dumps(
                [
                    {
                        "verdict": "SLOP",
                        "severity": "high",
                        "line_start": 3,
                        "line_end": 3,
                        "original_snippet": "总而言之，赋能生态闭环是不可否认的趋势。",
                        "comment": "删除总结套话与互联网黑话",
                        "evidence_refs": [],
                        "suggested_replacement": "先跑通最小闭环再谈扩张。",
                    }
                ],
                ensure_ascii=False,
            )
        return "[]"

    bus = default_bus()
    sub = bus.subscribe(topics={"editorial"})
    try:
        res = editorial_service.run_board(
            art_path,
            chat_fn=fake_chat,
            job_id="job_test_1",
            article_rel="article.md",
        )
    finally:
        bus.unsubscribe(sub)

    # 原文零触碰
    assert art_path.read_text(encoding="utf-8") == original_content

    # 三角色均成功
    assert set(res["role_status"].keys()) == {"fact_checker", "devils_advocate", "style_editor"}
    assert res["role_status"]["fact_checker"]["status"] == "done"
    assert res["role_status"]["devils_advocate"]["status"] == "done"
    assert res["role_status"]["style_editor"]["status"] == "done"
    assert res["role_status"]["style_editor"]["source"] == "hybrid"

    # 重锚修正了偏移行号
    fc_anns = [a for a in res["annotations"] if a["role"] == "fact_checker"]
    assert len(fc_anns) == 1
    assert fc_anns[0]["line_start"] == 1
    assert fc_anns[0]["anchor_confidence"] == "exact"

    # 旁车文件已原子落盘
    ed_file = editorial_service.editorial_path(art_path)
    assert ed_file.is_file()
    disk_data = json.loads(ed_file.read_text(encoding="utf-8"))
    assert disk_data["body_sha256"] == res["body_sha256"]

    # SSE 事件：3 次 reviewer_done + 1 次 done（且 done 在最后）
    events = []
    while not sub.queue.empty():
        ev = sub.queue.get_nowait()
        if ev is not None:
            events.append(ev)
    ev_types = [e.type for e in events]
    assert ev_types.count("editorial.reviewer_done") == 3
    assert ev_types[-1] == "editorial.done"
    assert events[-1].data["body_sha256"] == res["body_sha256"]

    # resolve + build_hunk_patch 端到端闭环
    ann_id = fc_anns[0]["id"]
    resolved = editorial_service.resolve_annotation(art_path, ann_id, "accepted")
    assert resolved["ok"] is True
    assert resolved["annotation"]["resolution"] == "accepted"

    patch = editorial_service.build_hunk_patch(art_path, [ann_id])
    assert patch["source"] == "editorial"
    assert patch["scope"] == "hunks"
    new_body_text, count = article_apply.new_body(
        art_path,
        source="editorial",
        scope="hunks",
        hunks=patch["hunks"],
        base_sha256=patch["base_sha256"],
    )
    assert count == 1
    assert "42%" in new_body_text


def test_editorial_board_partial_success_when_one_role_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    art_path = _write_article(
        tmp_path / "partial.md",
        "---\ntitle: 部分成功测试\n---\n第一行正文内容测试。\n第二行论点测试。\n",
    )

    def flaky_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        task = kwargs.get("task", "")
        if task == "editorial_logic":
            raise AIError("upstream timeout api_key=secret123")
        return json.dumps(
            [
                {
                    "verdict": "UNSUPPORTED" if task == "editorial_factcheck" else "WORDY",
                    "severity": "medium",
                    "line_start": 1,
                    "line_end": 1,
                    "original_snippet": "第一行正文内容测试。",
                    "comment": f"来自 {task} 的批注",
                }
            ],
            ensure_ascii=False,
        )

    res = editorial_service.run_board(art_path, chat_fn=flaky_chat)
    assert res["role_status"]["devils_advocate"]["status"] == "failed"
    assert "secret123" not in res["role_status"]["devils_advocate"]["error"]
    assert res["role_status"]["fact_checker"]["status"] == "done"
    assert res["role_status"]["style_editor"]["status"] == "done"
    assert len(res["annotations"]) >= 2


def test_editorial_board_zero_llm_deterministic_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    mat = materials_service.add_material(
        mat_model.make_material(
            mtype="text",
            source_id="manual",
            uri="https://example.org/bench",
            title="基准报告",
            payload={"text": "2024 年基准测试延迟为 12ms。"},
            fetched_at="2026-12-03T00:00:00Z",
        )
    )
    art_path = _write_article(
        tmp_path / "noai.md",
        f"---\n"
        f"title: 零AI降级测试\n"
        f"sources:\n"
        f"  - id: {mat['id']}\n"
        f"---\n"
        f"引用死链 [@dead_ref] 且声称 2025 年延迟降低 99%。\n"
        f"总而言之，赋能抓手闭环赛道底层逻辑是不可否认的。\n",
    )
    res = editorial_service.run_board(art_path)
    assert res["role_status"]["fact_checker"]["status"] == "done"
    assert res["role_status"]["fact_checker"]["source"] == "deterministic"
    assert res["role_status"]["devils_advocate"]["status"] == "skipped_no_ai"
    assert res["role_status"]["style_editor"]["status"] == "done"
    assert res["role_status"]["style_editor"]["source"] == "deterministic"

    fc_anns = [a for a in res["annotations"] if a["role"] == "fact_checker"]
    st_anns = [a for a in res["annotations"] if a["role"] == "style_editor"]
    assert any("[@dead_ref]" in a["comment"] for a in fc_anns)
    assert any("99%" in a["comment"] for a in fc_anns)
    assert len(st_anns) >= 1

    # load_latest 过期校验
    latest1 = editorial_service.load_latest(art_path)
    assert latest1["exists"] is True and latest1["stale"] is False
    art_path.write_text(art_path.read_text(encoding="utf-8") + "\n追加一行。\n", encoding="utf-8")
    latest2 = editorial_service.load_latest(art_path)
    assert latest2["exists"] is True and latest2["stale"] is True


# ── 4. Studio Endpoints ─────────────────────────────────────────


def test_studio_editorial_and_citation_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musespiral.jobs import JobStore
    from musespiral.studio import actions as studio_actions
    from musespiral.studio.routing import _get_response
    from musespiral.studio.security import _HttpError, _StudioContext

    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    studio_actions._reset_runner()

    art_path = _write_article(
        tmp_path / "demo.md",
        "---\n"
        "title: Studio 路由测试\n"
        "sources:\n"
        "  - id: ref1\n"
        "    title: 测试文献\n"
        "    url: https://example.org/ref1\n"
        "---\n"
        "参考 [@ref1#p1] 与死链 [@broken_one]。\n"
        "总而言之，赋能抓手闭环赛道。\n",
    )
    ctx = _StudioContext(root=tmp_path)

    # 1) GET /api/article/citations
    status, _ctype, raw = _get_response(ctx, "/api/article/citations", {"article": ["demo.md"]})
    assert status == 200
    c_payload = json.loads(raw.decode("utf-8"))
    assert c_payload["ok"] is True
    assert c_payload["broken_count"] == 1
    assert len(c_payload["citations"]) == 2

    # 2) GET /api/editorial/latest（编审前 exists=False）
    status, _ctype, raw = _get_response(ctx, "/api/editorial/latest", {"article": ["demo.md"]})
    assert status == 200
    latest_before = json.loads(raw.decode("utf-8"))
    assert latest_before["exists"] is False

    # 3) POST /api/action/editorial_review → job editorial_review
    handler = studio_actions._ACTION_ROUTES["/api/action/editorial_review"]
    job_resp = handler(ctx, {"article": "demo.md"})
    assert job_resp["ok"] is True
    job_id = job_resp["job_id"]

    store = JobStore()
    deadline = time.time() + 10.0
    job = None
    while time.time() < deadline:
        job = store.get(job_id)
        if job and job.get("status") in ("done", "failed"):
            break
        time.sleep(0.05)
    assert job is not None and job["status"] == "done", f"job failed: {job}"
    assert job["result"]["output"] == "demo.editorial.json"
    assert job["result"]["annotation_count"] >= 1

    # 4) GET /api/editorial/latest（编审后 exists=True, stale=False）
    status, _ctype, raw = _get_response(ctx, "/api/editorial/latest", {"article": ["demo.md"]})
    assert status == 200
    latest_after = json.loads(raw.decode("utf-8"))
    assert latest_after["exists"] is True
    assert latest_after["stale"] is False
    first_id = latest_after["editorial"]["annotations"][0]["id"]

    # 5) POST /api/editorial/resolve
    resolve_handler = studio_actions._ACTION_ROUTES["/api/editorial/resolve"]
    r_ok = resolve_handler(ctx, {"article": "demo.md", "id": first_id, "resolution": "dismissed"})
    assert r_ok["ok"] is True
    assert r_ok["annotation"]["resolution"] == "dismissed"

    with pytest.raises(_HttpError) as bad_res:
        resolve_handler(ctx, {"article": "demo.md", "id": first_id, "resolution": "invalid_state"})
    assert bad_res.value.code == 400
