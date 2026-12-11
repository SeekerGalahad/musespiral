"""多源证据对比矩阵（P2-2）全栈测试。

覆盖设计 §五 P2-M2 行：
  ① 反幻觉三态（原文真实句 / 带省略号原句 / 篡改转述句 / 未提及）精判 + 采纳后
     `triage.confidence == stats.verified_ratio`；
  ② 坏 YAML → drop_cached + temperature=0.1 重试一次；仍坏标 parse_error 不炸整表；
     全行失败禁采纳；
  ③ 采纳前 materials.jsonl 字节零变化；增补素材重跑前 N 篇 100% 缓存命中；父素材
     含高亮时 prompt 置顶高亮；agent_service 96 名符号锁零漂移。

测试档位：L2 纯函数用直测；服务/执行面用**真实 run 目录 + 真实 gateway 缓存**
（隔离 MUSESPIRAL_HOME），chat 经 `chat_fn` 参数注入替代真实网络。

**TASKS 边界**：本切片按设计§五 P2-M3 归属**不注册** `evidence_extract`（收口
单元负责）；`matrix_tasks` fixture 临时把该键折入 build/execute 的 TASKS，模拟
收口后的门禁状态（`gateway` 侧无需该键——未注册即回落 default 档案）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from musespiral.core.agent import plans_builtin
from musespiral.core.agent.plan import validate_plan
from musespiral.core.materials import evidence_matrix as mx
from musespiral.core.materials import model
from musespiral.services import agent_service, materials_service as ms
from musespiral.services.materials import highlights_service, matrix_plan


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "musespiral-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("MUSESPIRAL_HOME", str(home))
    return home


@pytest.fixture
def ai_on(env: Path) -> Path:
    (env / "ai.json").write_text(
        json.dumps({
            "default": "t",
            "profiles": {"t": {"base_url": "http://127.0.0.1:9/v1", "api_key": "", "model": "m"}},
            "routing": {},
        }),
        encoding="utf-8",
    )
    return env


@pytest.fixture
def matrix_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 evidence_extract 折入 build/execute 的 TASKS（模拟 M3B 收口后状态）。"""
    import musespiral.services.agent.build as build_mod
    import musespiral.services.agent.execute as execute_mod
    from musespiral.infra.ai import profiles

    patched = tuple(dict.fromkeys((*profiles.TASKS, "evidence_extract")))
    monkeypatch.setattr(build_mod, "TASKS", patched)
    monkeypatch.setattr(execute_mod, "TASKS", patched)


def _seed(env: Path, n: int = 2, *, body=None) -> list[str]:
    ids: list[str] = []
    for i in range(1, n + 1):
        text = body(i) if body else (
            f"【标记{i}】本地优先不是怀旧，而是底线。数据格式必须保持人类可读，这是底线要求。"
        )
        row = model.make_material(
            mtype="crawled", source_id="manual", uri=f"https://example.test/{i}",
            title=f"素材{i}", license="CC-BY", payload={"text": text},
            fetched_at=f"2026-12-01T09:0{i % 10}:00",
        )
        ids.append(ms.add_material(row)["id"])
    return ids


_MATRIX_PARAMS = {"columns": "技术对比|风险", "topic": "本地优先", "include_summary": "0"}


def _scripted(reply_fn):
    calls: list[dict] = []

    def _fn(messages, *, task=None, temperature=0.6, timeout=120, profile=None):
        calls.append({"task": task, "temperature": temperature, "content": messages[0]["content"]})
        return reply_fn(messages[0]["content"], task=task, temperature=temperature)

    _fn.calls = calls
    return _fn


def _good_verified(_content: str, **_kw) -> str:
    return ("c1_status: found\nc1_claim: 结论\n"
            "c1_quote: 数据格式必须保持人类可读，这是底线要求\nc2_status: not_mentioned")


def _run(ids, params, stub, *, summary: bool = False):
    p = {**params}
    if summary:
        p["include_summary"] = "1"
    created = agent_service.create_run("evidence_matrix_v1", ids, params=p)
    meta = agent_service._execute(
        created["run_id"], created["plan"], created["ctx"], created["material_ids"], chat_fn=stub
    )
    return created["run_id"], agent_service.read_run(created["run_id"]), meta


# ── ① L2 纯函数：确定性核验三态与边界 ──────────────────────────────

_SRC = "这一篇讲本地优先。数据格式必须保持人类可读，这是底线要求。"


def test_verify_cell_quote_three_states() -> None:
    exact = mx.verify_cell_quote(_SRC, "数据格式必须保持人类可读，这是底线要求", status="found")
    assert exact["verification"] == "verified" and exact["match_start"] == _SRC.index("数据格式")
    ellipsis = mx.verify_cell_quote(
        _SRC, "数据格式必须保持人类可读……这是底线要求", status="found")
    assert ellipsis["verification"] == "verified"
    tampered = mx.verify_cell_quote(_SRC, "完全不存在的一句话表述方式", status="found")
    assert tampered == {"verification": "paraphrased", "match_start": None}
    none_ = mx.verify_cell_quote(_SRC, "数据格式必须保持人类可读", status="not_mentioned")
    assert none_ == {"verification": "not_mentioned", "match_start": None}


def test_verify_cell_quote_normalizes_punct_whitespace_fullwidth() -> None:
    src = "他 说：本地优先！数据格式必须保持人类可读。"
    # 全角标点 / 空白差异不影响主匹配
    qt = "他说:本地优先!数据格式必须保持人类可读"
    assert mx.verify_cell_quote(src, qt, status="found")["verification"] == "verified"
    # 归一串 <6 字 → paraphrased
    assert mx.verify_cell_quote(src, "本地", status="found")["verification"] == "paraphrased"


def test_verify_cell_quote_ellipsis_overlong_span_is_paraphrased() -> None:
    # 两段各自出现但首尾跨度远超片段长和 ×3 → 不认（拼接嫌疑）
    src = "开头第一段证据句甲" + "无关内容。" * 20 + "结尾第二段证据句乙"
    assert mx.verify_cell_quote(
        src, "开头第一段证据句甲……结尾第二段证据句乙", status="found"
    )["verification"] == "paraphrased"


def test_parse_matrix_row_yaml_tolerant_and_bad_row() -> None:
    cols = mx.parse_columns("a|b")
    good = "```yaml\nc1_status: found\nc1_claim: 甲\nc1_quote: '乙'\nc2_status: not_mentioned\n```"
    assert mx.parse_matrix_row_yaml(good, cols) == {
        "c1": {"status": "found", "claim": "甲", "quote": "乙"},
        "c2": {"status": "not_mentioned", "claim": "", "quote": ""},
    }
    assert mx.parse_matrix_row_yaml("散文而已，没有字段", cols) is None
    assert mx.parse_matrix_row_yaml("c1_status: maybe\nc2_status: not_mentioned", cols) is None
    assert mx.parse_matrix_row_yaml("", cols) is None


def test_parse_columns_and_topic_boundaries() -> None:
    assert mx.parse_columns("技术对比|风险") == [
        {"key": "c1", "label": "技术对比"}, {"key": "c2", "label": "风险"}]
    for bad in ("只有一列", "", "a|b|c|d|e"):
        with pytest.raises(ValueError, match="列数"):
            mx.parse_columns(bad)
    with pytest.raises(ValueError, match="重复"):
        mx.parse_columns("同名|同名")
    with pytest.raises(ValueError, match="须非空"):
        mx.parse_columns("a|")
    with pytest.raises(ValueError, match="须非空"):
        mx.parse_columns("x" * 25 + "|y")
    assert mx.validate_topic("  本地优先  ") == "本地优先"
    with pytest.raises(ValueError, match="不能为空"):
        mx.validate_topic("   ")
    with pytest.raises(ValueError, match="超过 120"):
        mx.validate_topic("x" * 121)


def test_assemble_stats_ratio_excludes_parse_error_and_not_mentioned() -> None:
    cols = mx.parse_columns("a|b")
    entries = [
        {"material_id": "m1", "material_title": "甲", "source_text": _SRC,
         "cells": mx.parse_matrix_row_yaml(_good_verified(""), cols)},
        {"material_id": "m2", "material_title": "乙", "source_text": _SRC,
         "cells": mx.parse_matrix_row_yaml(
             "c1_status: found\nc1_quote: 完全不存在的一句话表述方式\nc2_status: not_mentioned", cols)},
        {"material_id": "m3", "material_title": "丙", "source_text": _SRC, "cells": None},
    ]
    matrix = mx.assemble_and_verify_matrix(topic="T", columns=cols, entries=entries, include_summary=True)
    assert matrix["stats"] == {"rows_ok": 2, "rows_failed": 1, "found_cells": 2,
                               "verified_cells": 1, "verified_ratio": 0.5}
    md = mx.render_matrix_markdown(matrix)
    assert "| 素材 | a | b |" in md and "🟢" in md and "🟡" in md and "⚠ 解析失败" in md
    assert "核验率 50%" in md and "[^1]:" in md


# ── ② 计划构造器形态与边界 ────────────────────────────────────────

_PLAN_TASKS = ("agent_extract", "agent_synthesize", "tag_suggest", "evidence_extract")


def test_build_evidence_matrix_shape_and_validate() -> None:
    plan = plans_builtin.build_evidence_matrix(
        ["m1", "m2", "m3"], "技术对比|风险", topic="本地优先", include_summary=True)
    assert plan["plan"] == "evidence_matrix_v1"
    assert [s["id"] for s in plan["steps"]] == ["extract_1", "extract_2", "extract_3", "summary"]
    for step in plan["steps"][:3]:
        assert step["task"] == "evidence_extract" and step["cache"] is True
        assert "c1：技术对比" in step["inputs"]["instruction"]
    summary = plan["steps"][-1]
    assert summary["task"] == "agent_synthesize" and summary["cache"] is False
    assert set(summary["carry"]) == {"row_1", "row_2", "row_3"}
    assert plan["budget"]["steps"] == 4
    validate_plan(plan, tasks=_PLAN_TASKS)


def test_build_evidence_matrix_boundaries() -> None:
    with pytest.raises(ValueError, match="2-7 篇素材，实际 1 篇"):
        plans_builtin.build_evidence_matrix(["m1"], "a|b", topic="t")
    with pytest.raises(ValueError, match="2-7 篇素材，实际 8 篇"):
        plans_builtin.build_evidence_matrix([f"m{i}" for i in range(8)], "a|b", topic="t")
    # include_summary=False 放宽至 8 篇（8 步）
    p8 = plans_builtin.build_evidence_matrix([f"m{i}" for i in range(8)], "a|b", topic="t", include_summary=False)
    validate_plan(p8, tasks=_PLAN_TASKS)
    assert len(p8["steps"]) == 8
    assert "evidence_matrix_v1" in plans_builtin.BUILTIN_PLANS
    assert [r["plan"] for r in plans_builtin.list_builtin_plans()][-1] == "evidence_matrix_v1"


# ── ③ 执行/采纳全栈（真 run 目录 + 真 gateway 缓存）────────────────

def test_three_states_and_confidence_equals_ratio(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 4)

    def reply(content, **_kw):
        if "【标记1】" in content:
            return "c1_status: found\nc1_claim: 底线\nc1_quote: 本地优先不是怀旧，而是底线\nc2_status: not_mentioned"
        if "【标记2】" in content:
            return "c1_status: found\nc1_claim: 可读\nc1_quote: 数据格式必须保持人类可读……这是底线要求\nc2_status: not_mentioned"
        if "【标记3】" in content:
            return "c1_status: found\nc1_claim: 改写\nc1_quote: 完全不存在的一句话表述方式\nc2_status: not_mentioned"
        return "c1_status: not_mentioned\nc2_status: not_mentioned"

    run_id, detail, _meta = _run(ids, _MATRIX_PARAMS, _scripted(reply))
    rows = detail["matrix"]["rows"]
    verifications = [r["cells"]["c1"]["verification"] for r in rows]
    assert verifications == ["verified", "verified", "paraphrased", "not_mentioned"]
    assert detail["matrix"]["stats"] == {"rows_ok": 4, "rows_failed": 0, "found_cells": 3,
                                         "verified_cells": 2, "verified_ratio": 0.6667}
    out = agent_service.adopt(run_id, target="material")
    derived = ms.get_material(out["id"])
    assert derived["triage"]["confidence"] == detail["matrix"]["stats"]["verified_ratio"]
    assert derived["type"] == "derived" and derived["origin"]["source_id"] == "evidence_matrix"
    assert derived["payload"]["meta"]["sub_type"] == "evidence_matrix"
    assert derived["payload"]["meta"]["matrix_stats"]["rows_ok"] == 4
    assert [c["op"] for c in derived["provenance"]["chain"]] == ["synthesize"] * 4


def test_bad_yaml_drops_cache_and_retries_at_low_temperature(ai_on, matrix_tasks, monkeypatch) -> None:
    ids = _seed(ai_on, 2)
    dropped: list[float] = []
    original = matrix_plan.drop_cached

    def spy(messages, **kw):
        dropped.append(kw.get("temperature"))
        return original(messages, **kw)

    monkeypatch.setattr(matrix_plan, "drop_cached", spy)
    stub = _scripted(
        lambda content, **kw: "坏输出无字段"
        if ("【标记1】" in content and kw.get("temperature") != 0.1)
        else _good_verified(content)
    )
    run_id, detail, _meta = _run(ids, _MATRIX_PARAMS, stub)
    assert [c["temperature"] for c in stub.calls] == [0.6, 0.1, 0.6]  # 第一篇两次，第二篇一次
    assert dropped == [0.6]  # 清掉第一篇的坏缓存（0.6 条目）
    assert detail["matrix"]["rows"][0]["row_status"] == "ok"


def test_still_bad_rows_are_parse_error_and_table_survives(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 3)
    stub = _scripted(lambda content, **kw: "junk" if "【标记1】" in content else _good_verified(content))
    _run_id, detail, meta = _run(ids, _MATRIX_PARAMS, stub)
    rows = detail["matrix"]["rows"]
    assert rows[0]["row_status"] == "parse_error"
    assert rows[1]["row_status"] == "ok" and rows[2]["row_status"] == "ok"
    assert meta["status"] == "done"  # 不炸整表
    assert detail["matrix"]["stats"]["rows_ok"] == 2 and detail["matrix"]["stats"]["rows_failed"] == 1


def test_all_rows_failed_adopt_forbidden(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    run_id, detail, meta = _run(ids, _MATRIX_PARAMS, _scripted(lambda c, **kw: "junk"))
    assert meta["status"] == "done" and detail["matrix"]["stats"]["rows_ok"] == 0
    assert detail["matrix"]["summary_md"] == ""
    with pytest.raises(agent_service.AgentServiceError, match="rows_ok=0"):
        agent_service.adopt(run_id, target="material")


def test_materials_jsonl_untouched_before_adopt(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    path = ai_on / "materials" / "materials.jsonl"
    before = path.read_bytes()
    run_id, _detail, _meta = _run(ids, _MATRIX_PARAMS, _scripted(_good_verified))
    assert path.read_bytes() == before, "证据矩阵 run 不得改动素材库一个字节"
    agent_service.adopt(run_id, target="material")
    assert path.read_bytes() != before


def test_rerun_with_added_material_hits_cache_for_first_n(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    stub1 = _scripted(_good_verified)
    _run(ids, _MATRIX_PARAMS, stub1)
    assert len(stub1.calls) == 2
    ids3 = ids + _seed(ai_on, 3)[2:]  # 追加第 3 篇
    stub2 = _scripted(_good_verified)
    _rid, _detail, meta = _run(ids3, _MATRIX_PARAMS, stub2)
    assert len(stub2.calls) == 1, "前 2 篇应 100% 命中缓存，仅新素材触发一次调用"
    assert [s["cache_hit"] for s in meta["steps"]] == [True, True, False]


def test_source_highlights_are_prepended_to_prompt(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    highlights_service.add_highlight(ids[0], quote="本地优先是反脆弱的核心主张")
    stub = _scripted(_good_verified)
    _run(ids, _MATRIX_PARAMS, stub)
    material_prompts = [c["content"] for c in stub.calls if c["task"] == "evidence_extract"]
    first = material_prompts[0]
    assert "本地优先是反脆弱的核心主张" in first
    assert first.index("本地优先是反脆弱的核心主张") < first.index("【标记1】")


def test_summary_step_written_when_rows_ok(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)

    def reply(content, *, task=None, **_kw):
        if task == "agent_synthesize":
            return "## 核心共识\n一致。\n## 关键分歧\n无。\n## 信息空白\n少。"
        return _good_verified(content)

    _rid, detail, meta = _run(ids, _MATRIX_PARAMS, _scripted(reply), summary=True)
    assert detail["matrix"]["summary_md"].startswith("## 核心共识")
    assert [s["id"] for s in meta["steps"]] == ["extract_1", "extract_2", "summary"]


def test_run_budget_stop_writes_no_partial_matrix(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    built = agent_service.build_run("evidence_matrix_v1", ids, _MATRIX_PARAMS)
    built["plan"]["budget"]["steps"] = 1  # 只够第一步
    run_id = agent_service._make_run_id("evidence_matrix_v1")
    directory = agent_service.run_dir(run_id)
    directory.mkdir(parents=True)
    (directory / "run.json").write_text(
        json.dumps(agent_service._run_meta(run_id, built["plan"], ids,
                                           status="running", started="2026-12-01T00:00:00")),
        encoding="utf-8")
    meta = agent_service._execute(run_id, built["plan"], built["ctx"], built["material_ids"],
                                  chat_fn=_scripted(_good_verified))
    assert meta["status"] == "budget_stopped" and len(meta["steps"]) == 1
    assert not (directory / matrix_plan.MATRIX_FILE).exists(), "budget_stopped 不落不完整采纳面"


def test_api_contract_build_run_rejects_bad_params(ai_on, matrix_tasks) -> None:
    ids = _seed(ai_on, 2)
    with pytest.raises(agent_service.AgentServiceError, match="列数"):
        agent_service.build_run("evidence_matrix_v1", ids, {"columns": "只有一列", "topic": "t"})
    with pytest.raises(agent_service.AgentServiceError, match="topic"):
        agent_service.build_run("evidence_matrix_v1", ids, {"columns": "a|b", "topic": ""})
    radar = model.make_material(
        mtype="radar_signal", source_id="radarhub", uri="https://github.com/a/b", title="a/b",
        license="UNKNOWN", payload={"url": "https://github.com/a/b"}, fetched_at="2026-12-01T09:00:00")
    ms.add_material(radar)
    with pytest.raises(agent_service.AgentServiceError, match="radar_signal"):
        agent_service.build_run("evidence_matrix_v1", [ids[0], radar["id"]],
                                {"columns": "a|b", "topic": "t"})


def test_agent_service_facade_symbol_lock_zero_drift(ai_on) -> None:
    """96 名门面符号锁零漂移：本切片不新增 agent_service 公开名。"""
    names = {n for n in dir(agent_service) if not n.startswith("__")}
    assert len(names) == 96
    assert "matrix_plan" not in names and "PLAN_EVIDENCE_MATRIX" not in names
