"""Wave B-2 · B2-S3 端到端真数据冒烟：`#compose` 建稿 → `#article` 审改 → `#publish` 就绪。

正典：《musespiral-WaveB2-专栏与深度长文工作台-详细设计-2026-12-07》§四 B2-S3
「端到端真数据冒烟步骤（收官必验）」1–5 条。本文件把五步压成 **一条真实回环链**：

  ① `POST /api/compose/new`（kind=article + voice_persona）→ `POST /api/compose/add`
     两条素材（material_id 形态，落 `frontmatter.sources` 的同一血统）；
  ② `POST /api/compose/novel-summary {action:'persona'}` 切人设 → 详情回填；
  ③ `POST /api/compose/generate`（job，AI 走桩）→ `decide` 逐块裁决 → `adopt`；
  ④ 正稿 `frontmatter.sources` 恰含 2 条 / `voice_persona` 落盘（B2-S1 回写面）；
  ⑤ `#article` 侧：`GET /api/article/citations` 解析出 2 条已绑定引用，
     `POST /api/article/slop-check` 零 LLM 出行级命中，`POST /api/article/apply`
     带 `confirm:true` + `base_sha256` 落 hunk 并留 `.md.bak`；
  ⑥ `GET /api/articles` 的 `checks`（B2-S3 `#publish` 就绪徽标的数据面）能算出
     三态就绪，且 `checks` 恒为 fail/warn/pass 三键。

隔离：tmp_path 工作区 + `MUSESPIRAL_HOME` 指向 tmp；真实回环 Studio（127.0.0.1，
端口 0）；LLM 全替身（`compose_service._chat_stream`）——**零出网零计费**。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from musespiral import studio
from musespiral.services import compose_service, article_apply
from tests.wave_b2_helpers import (  # noqa: F401 —— fixture 需要模块级名字
    add_text_material,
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

# 桩回复：块协议（heading + 2 para），第二段故意带 AI 腔给 slop-check 留命中
AI_REPLY = (
    "<<<block kind:heading>>># 专栏样例：延迟实测\n\n"
    "<<<block kind:para>>>值得注意的是，实测延迟降低了 42%，闭环验证通过。\n\n"
    "<<<block kind:para>>>结论落在可执行判断：先量基线，再谈优化。"
)


def _fake_stream(messages, *, task=None, temperature=0.6, on_delta=None, **kw):  # noqa: ANN001
    """compose 流式入口替身：按块回调 on_delta（与真流式同一发射形状）。"""
    chunks = AI_REPLY.split("\n\n")
    for piece in chunks[:-1]:
        if on_delta is not None:
            on_delta(piece + "\n\n")
    return AI_REPLY


def _wait_job(base_url_port, job_id: str, tries: int = 100) -> dict:
    for _ in range(tries):
        code, _, payload = request(base_url_port, "GET", f"/api/jobs/{job_id}")
        assert code == 200, payload
        if payload.get("status") in ("done", "failed"):
            return payload
    raise AssertionError(f"job 未在预期轮次内结束: {job_id}")


def _read_frontmatter(path: Path) -> dict:
    import frontmatter

    return dict(frontmatter.loads(path.read_text(encoding="utf-8")).metadata)


def test_compose_article_publish_end_to_end(
    server, studio_root: Path, isolate_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (isolate_home / "VOICE.md").write_text(VOICE_MD, encoding="utf-8")
    monkeypatch.setattr(compose_service, "_chat_stream", _fake_stream)

    mat_a = add_text_material("实证笔记", "背景与动机。\n\n实测延迟降低了 42%。")
    mat_b = add_text_material("架构白皮书", "架构取舍：先量基线。")
    ids = [mat_a["id"], mat_b["id"]]

    # ── ① #compose 建稿：kind=article + 人设 + 两条素材入池 ────────────
    code, _, payload = request(server, "POST", "/api/compose/new", {
        "confirm": True, "slug": "col-demo", "title": "专栏样例",
        "kind": "article", "voice_persona": "tech-column",
    })
    assert code == 200 and payload["ok"] is True, payload
    for mid in ids:
        code, _, added = request(server, "POST", "/api/compose/add", {
            "confirm": True, "slug": "col-demo", "material_id": mid,
        })
        assert code == 200 and added["ok"] is True, added

    code, _, detail = request(server, "GET", "/api/compose/session?slug=col-demo")
    assert code == 200
    assert detail["kind"] == "article"
    assert detail["voice_persona"] == "tech-column"
    assert [s.get("material_id") for s in detail["sources"]] == ids

    # ── ② 人设切换（#compose 选单同款端点）→ 详情回填 ─────────────────
    code, _, switched = request(server, "POST", "/api/compose/novel-summary", {
        "confirm": True, "slug": "col-demo", "action": "persona", "voice_persona": "default",
    })
    assert code == 200 and switched["voice_persona"] == "default", switched
    code, _, detail = request(server, "GET", "/api/compose/session?slug=col-demo")
    assert detail["voice_persona"] == "default"
    request(server, "POST", "/api/compose/novel-summary", {
        "confirm": True, "slug": "col-demo", "action": "persona", "voice_persona": "tech-column",
    })

    # ── ③ 生成（job，AI 桩）→ 逐块裁决 → 采纳入稿 ───────────────────
    code, _, gen = request(server, "POST", "/api/compose/generate", {
        "confirm": True, "slug": "col-demo",
    })
    assert code == 200 and gen["ok"] is True and gen["job_id"], gen
    job = _wait_job(server, gen["job_id"])
    assert job["status"] == "done", job
    block_ids = [b["id"] for b in job["result"]["blocks"]]
    assert len(block_ids) == 3, job["result"]
    for bid in block_ids:
        code, _, decided = request(server, "POST", "/api/compose/decide", {
            "confirm": True, "slug": "col-demo", "round": 1, "block": bid, "action": "keep",
        })
        assert code == 200 and decided["ok"] is True, decided

    code, _, adopted = request(server, "POST", "/api/compose/adopt", {
        "confirm": True, "slug": "col-demo",
    })
    assert code == 200 and adopted["ok"] is True, adopted
    final = studio_root / "col-demo.md"
    assert final.is_file(), "采纳入稿未产出正稿"

    # ── ④ 正稿血统：frontmatter.sources 恰 2 条 / voice_persona 落盘 ──
    meta = _read_frontmatter(final)
    sources = meta.get("sources") or []
    assert len(sources) == 2, sources
    assert {s.get("material_id") for s in sources} == set(ids), sources
    assert meta.get("voice_persona") == "tech-column", meta

    # ── ⑤ #article 侧：引文池 / 实时 slop / hunk 落盘留快照 ───────────
    body = final.read_text(encoding="utf-8")
    with_citation = body.replace("先量基线，再谈优化。", f"先量基线，再谈优化 [@{ids[0]}]。")
    assert with_citation != body
    final.write_text(with_citation, encoding="utf-8")

    code, _, cites = request(
        server, "GET", f"/api/article/citations?article=col-demo.md",
    )
    assert code == 200 and cites["ok"] is True, cites
    assert cites["broken_count"] == 0, cites
    assert [c["src_id"] for c in cites["citations"]] == [ids[0]]
    assert cites["citations"][0]["resolved"] is True

    code, _, slop = request(server, "POST", "/api/article/slop-check", {
        "confirm": True, "article": "col-demo.md",
        "content": final.read_text(encoding="utf-8"),
    })
    assert code == 200 and slop["ok"] is True, slop
    assert slop["hits"], "AI 腔正文应产生行级命中（#article 实时 Slop 仪表盘数据面）"
    assert all(h["line"] >= 1 for h in slop["hits"])

    from musespiral.studio.annotations import _read_article_text, _split_head_body

    current = _split_head_body(_read_article_text(final))[1]
    base_sha = article_apply.body_sha256(current)
    lines = current.split("\n")
    target = next(i for i, ln in enumerate(lines) if "42%" in ln)
    code, _, applied = request(server, "POST", "/api/article/apply", {
        "confirm": True, "article": "col-demo.md", "source": "editorial", "scope": "hunks",
        "base_sha256": base_sha,
        "hunks": [{"old_start": target, "old_end": target + 1,
                   "new_lines": ["实测延迟降低了 61%，闭环复核通过。"]}],
    })
    assert code == 200 and applied["ok"] is True, applied
    assert "61%" in applied["body"]
    assert applied["body_sha256"] == article_apply.body_sha256(applied["body"])
    assert (studio_root / applied["backup"]).is_file(), "写前必须留 .md.bak 快照"

    # ── ⑥ #publish 就绪徽标数据面：checks 三键 + 三态可算 ─────────────
    code, _, queue = request(server, "GET", "/api/articles")
    assert code == 200
    row = next(r for r in queue["articles"] if r["path"] == "col-demo.md")
    checks = row["checks"]
    assert set(checks) >= {"fail", "warn", "pass"}, checks
    assert all(isinstance(v, int) for v in checks.values()), checks
    # 就绪三态与 TS `readinessOf` 同口径（fail>0→blocked / warn>0→warn / 否则 ready）
    level = "blocked" if checks["fail"] > 0 else "warn" if checks["warn"] > 0 else "ready"
    assert level in {"ready", "warn", "blocked"}
    # 队列同时给出同屏审改直达所需字段（卡片 href 与徽标都从它构造）
    assert row["title"] == "专栏样例", row
    assert isinstance(row.get("date"), str) and row["date"]
