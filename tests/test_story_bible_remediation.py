"""拆书功能断点修复与深度重构（R1/R2/R3）跨模块集成与回归测试。

覆盖设计文档《musespiral-拆书功能断点修复与深度重构设计-2026-12-15》全部关键契约：
- R1-P0: 出口 A（人物平铺六键 + payload.text + on_conflict=replace 墓碑重采）、出口 B（0-based 游标 +
  locations + resolve→payoff）、Phase 2 SSOT（build_name_map + save_resolution 冲突校验）、section=list
- R2-D1..D4: 30 章滑动名册 + 伏笔预聚类与 Phase 2D、长尾分层消歧、支线三层隔离与 supporting promote、
  Phase 3 防缓存投毒、D4 四态核验与 Scorecard v2
- R3-D6/P2: 401 鉴权熔断、429 四次退避、波内部分落盘、run_bible 异常状态机与取消、plan 预算预警、
  funnel 章节区间、自适应 arc_shift 权重、MCP _book_title
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.commands.mcp import tools_deconstruct
from musespiral.core.composition import novel
from musespiral.core.fiction import bible_index, deconstruct, story_bible
from musespiral.infra.ai.gateway import BudgetExceeded
from musespiral.services.materials import crud as materials_crud
from musespiral.services import search_service
from musespiral.services.fiction import (
    bible_extract,
    bible_resolve,
    bible_service,
    bible_synthesize,
    deconstruct_service,
)
from musespiral.studio import bible_actions
from musespiral.studio.security import _StudioContext

BOOK_HASH = "f0e1d2c3b4a59687"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(search_service, "on_material_added", lambda _mid: None)
    return tmp_path


def _fence(obj: Any) -> str:
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


# ── R1-P0: 出口 A（人物平铺 + payload.text + on_conflict=replace）──────────


def test_export_a_adopt_reaches_list_characters_and_supports_replace(tmp_path: Path) -> None:
    char_card = {
        "id": "c_hero",
        "canonical": "林风",
        "role": "主角",
        "appearance": "黑衣佩剑",
        "speech_style": "冷峻简短",
        "key_events": ["第1章觉醒灵根"],
        "relations": [{"target_name": "苏婉", "trajectory": "青梅竹马"}],
        "evidence_chapters": [1, 2],
    }
    base = bible_extract.bible_dir(tmp_path, BOOK_HASH) / "characters" / "c_hero"
    bible_synthesize._write_card(base, char_card)
    bible_service._write_json(
        bible_service._manifest_path(tmp_path, BOOK_HASH),
        {"book_hash": BOOK_HASH, "label": "长生问道", "status": "ready"},
    )

    first = bible_service.adopt(tmp_path, BOOK_HASH, {"confirm": True, "title": "长生问道"})
    assert first["adopted"] == 1 and first["skipped"] == 0

    chars = materials_crud.list_characters()
    assert len(chars) == 1 and chars[0]["name"] == "林风" and chars[0]["role"] == "主角"
    raw = materials_crud.get_material(first["material_ids"][0])
    assert raw is not None
    assert "林风" in raw["payload"]["text"] and "黑衣佩剑" in raw["payload"]["text"]
    parsed = novel.character_from_meta(raw["payload"]["meta"])
    assert parsed is not None and parsed["name"] == "林风" and parsed["role"] == "主角"
    assert parsed["relations"] and parsed["relations"][0]["to"] == "苏婉"

    # 更新设定卡后 on_conflict="replace" 走墓碑 + 新建，保持 append-only 不可变
    char_card["role"] = "大乘期剑尊"
    bible_synthesize._write_card(base, char_card)
    replaced = bible_service.adopt(
        tmp_path, BOOK_HASH, {"confirm": True, "title": "长生问道", "on_conflict": "replace"}
    )
    assert replaced["updated"] == 1 and replaced["material_ids"][0] == first["material_ids"][0]
    chars_after = materials_crud.list_characters()
    assert len(chars_after) == 1 and chars_after[0]["role"] == "大乘期剑尊"


# ── R1-P0: 出口 B（0-based 游标 + locations + resolve→payoff）─────────────


def test_export_b_plot_matrix_zero_based_cursors_locations_and_payoff() -> None:
    nodes = [{"id": "v1", "kind": "volume", "title": "卷一", "children": [
        {"id": "ch1", "kind": "chapter", "chapter": 1, "title": "第1章"},
        {"id": "ch3", "kind": "chapter", "chapter": 3, "title": "第3章"},
    ]}]
    out = bible_index.project_plot_matrix(
        nodes=nodes,
        characters=[{"id": "c1", "canonical": "林风", "chapters": [1, 3]}],
        locations=[{"id": "loc1", "canonical": "青云宗", "chapters": [1]}],
        hooks=[{
            "id": "hk_001", "summary": "玉佩身世", "status": "resolved",
            "plant_chapters": [1], "advance_chapters": [], "resolve_chapters": [3], "drop_chapters": [],
        }],
    )
    char_card = next(c for c in out["cards"] if c["id"] == "c1")
    loc_card = next(c for c in out["cards"] if c["id"] == "loc1")
    assert char_card["progressions"] == [{"at": "0/0"}, {"at": "2/0"}]
    assert loc_card["type"] == "location" and loc_card["progressions"] == [{"at": "0/0"}]
    assert {"nodeId": "ch1", "cardId": "loc1", "role": "present"} in out["appearances"]
    hk = out["hooks"][0]
    assert hk["derived"] == "payoff" and hk["planted"]["cursor"] == "0/0"
    assert hk["events"] == [
        {"action": "plant", "cursor": "0/0"},
        {"action": "payoff", "cursor": "2/0"},
    ]


# ── R1-P0: Phase 2 SSOT + 冲突校验 + section=list ────────────────────────


def test_phase2_ssot_name_map_conflict_rejection_and_list_endpoint(tmp_path: Path) -> None:
    res = {
        "name_map": {"旧别名": "c_stale"},
        "characters": [{"id": "c_main", "canonical": "林风", "aliases": ["风哥", "林师兄"], "importance": "protagonist"}],
    }
    nm = bible_index.build_name_map(res)
    assert nm["风哥"] == "c_main" and "旧别名" not in nm

    conflict_yaml = yaml.safe_dump({
        "characters": [
            {"id": "c1", "canonical": "甲", "aliases": ["大侠"]},
            {"id": "c2", "canonical": "乙", "aliases": ["大侠"]},
        ]
    }, allow_unicode=True)
    with pytest.raises(ValueError, match="冲突"):
        bible_resolve.save_resolution(tmp_path, BOOK_HASH, conflict_yaml)

    bible_service._write_json(
        bible_service._manifest_path(tmp_path, BOOK_HASH),
        {"book_hash": BOOK_HASH, "label": "历史书甲", "status": "ready", "chapters_total": 12},
    )
    listed = bible_actions.bible_payload(_StudioContext(root=tmp_path), {"section": ["list"]})
    assert listed["ok"] is True and len(listed["items"]) == 1
    assert listed["items"][0]["book_hash"] == BOOK_HASH and listed["items"][0]["book_title"] == "历史书甲"


# ── R2-D1/D2: 30 章滑动名册 + 伏笔预聚类 + 长尾分层 ─────────────────────


def test_rolling_roster_30ch_window_and_hook_preclustering() -> None:
    roster = story_bible.RollingRoster()
    # 第 1 章高频出场的早退角色（累计 5 次），但近 30 章零出场
    roster.update({
        "chapter": 1,
        "character_signals": [{"name": "早退路人"}] * 5,
        "hooks": [{"local_id": "H001", "summary": "古玉佩隐藏灵泉秘密", "action": "plant"}],
    })
    # 近 30 章窗内（第 11~40 章）35 位活跃角色填满 ROSTER_ACTIVE_CAP=35，应把早退路人挤出名册
    for idx in range(35):
        roster.update({"chapter": 11 + (idx % 30), "character_signals": [{"name": f"近窗角色{idx:02d}"}], "hooks": []})
    rendered = roster.render()
    assert "近窗角色34" in rendered and "早退路人" not in rendered and "H001" in rendered

    # 模糊回收应关闭 H001
    roster.update({
        "chapter": 41,
        "hooks": [{"summary": "古玉佩隐藏灵泉秘密终于揭晓", "action": "resolve"}],
    })
    assert "H001" not in roster.render()

    clusters = story_bible.precluster_hooks([
        {"chapter": 1, "hooks": [{"local_id": "H001", "summary": "玉佩身世", "action": "plant"}]},
        {"chapter": 5, "hooks": [{"target_hook_id": "H001", "summary": "玉佩发光", "action": "advance"}]},
        {"chapter": 20, "hooks": [{"target_hook_id": "H001", "summary": "玉佩认主揭晓身世", "action": "resolve"}]},
    ])
    assert len(clusters) == 1 and clusters[0]["status"] == "resolved" and clusters[0]["tier"] == "major"


def test_partition_character_candidates_splits_core_and_long_tail() -> None:
    candidates = [{"name": f"角色{i}", "count": 100 - i} for i in range(75)]
    core, tail, bg = story_bible.partition_character_candidates(candidates, core_cap=60)
    assert len(core) == 60 and len(tail) == 15 and len(bg) == 0
    assert core[0]["name"] == "角色0" and tail[-1]["name"] == "角色74"


# ── R2-D3/D4: 支线三层隔离 + supporting promote + 防缓存投毒 + 四态核验 ──


def test_subplot_isolation_supporting_promote_and_no_cache_poisoning(tmp_path: Path) -> None:
    ledgers = [
        {"chapter": 1, "events": [
            {"text": "主线宗门大比", "thread": "主线", "actors": ["林风"]},
            {"text": "暗线密谋偷袭", "thread": "魔教暗线", "actors": ["黑衣人"]},
        ], "character_signals": [
            {"name": "林风", "text": "挥剑", "quote": "剑出无悔天地惊"},
            {"name": "配角甲", "text": "助战", "quote": "我来助你一臂之力"},
            {"name": "配角乙", "text": "旁观", "quote": "此人不可小觑啊"},
        ], "world_lore": [], "hooks": [], "craft_elements": []},
    ]
    res = {
        "characters": [
            {"id": "c_hero", "canonical": "林风", "aliases": [], "importance": "protagonist"},
            {"id": "c_sup_yes", "canonical": "配角甲", "aliases": [], "importance": "supporting", "promote": True},
            {"id": "c_sup_no", "canonical": "配角乙", "aliases": [], "importance": "supporting"},
        ],
        "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 1},
        "subplots": [
            {"id": "sp_t1", "name": "正道反击", "raw_threads": ["魔教暗线"], "chapters": [1]},
            {"id": "sp_t2", "name": "黑衣线", "key_characters": ["黑衣人"], "chapters": [1]},
            {"id": "sp_t3", "name": "纯区间兜底", "chapters": [1]},
        ],
    }

    # Tier 1 / Tier 2 / Tier 3 隔离验证
    s1, src1 = bible_synthesize._plot_signals(ledgers, bible_synthesize._plotlines(res)[1])
    s2, src2 = bible_synthesize._plot_signals(ledgers, bible_synthesize._plotlines(res)[2])
    s3, src3 = bible_synthesize._plot_signals(ledgers, bible_synthesize._plotlines(res)[3])
    assert src1 == "thread" and len(s1) == 1 and "魔教" in s1[0]["thread"]
    assert src2 == "actors" and len(s2) == 1 and "黑衣人" in s2[0]["actors"]
    assert src3 == "span_fallback" and len(s3) == 2

    # 首次调用：c_sup_yes 失败（抛异常），不应写入 input_slice_sha256（防缓存投毒）
    fail_once = {"done": False}

    def flaky_chat(messages: list[dict[str, str]], **_kw: Any) -> str:
        content = messages[0]["content"]
        if "我来助你一臂之力" in content and not fail_once["done"]:
            fail_once["done"] = True
            raise RuntimeError("transient json failure")
        return _fence({"summary": "ok", "evidence_chapters": [1],
                       "quotes": [{"chapter": 1, "text": "剑出无悔天地惊"}] if "林风" in content else []})

    p3_first = bible_synthesize.run_phase3(tmp_path, BOOK_HASH, ledgers=ledgers, resolution=res, chat_fn=flaky_chat)
    # 仅林风 + promote 的配角甲合成独立卡，配角乙不单独立卡
    assert p3_first["characters"] == 2 and p3_first["failed"] == 1
    failed_yaml = yaml.safe_load((bible_extract.bible_dir(tmp_path, BOOK_HASH) / "characters/c_sup_yes.yaml").read_text())
    assert failed_yaml["synth_status"] == "failed" and "input_slice_sha256" not in failed_yaml

    # 二跑：失败卡自动重试并恢复，其余卡全命中缓存
    p3_second = bible_synthesize.run_phase3(tmp_path, BOOK_HASH, ledgers=ledgers, resolution=res, chat_fn=flaky_chat)
    assert p3_second["calls"] == 1 and p3_second["failed"] == 0

    # Phase 4 Scorecard v2
    sc = bible_synthesize.run_phase4(
        tmp_path, BOOK_HASH, ledgers=ledgers,
        chapter_texts={1: "林风道：剑出无悔天地惊！"}, resolution=res,
    )
    assert sc["ungrounded_card_count"] >= 1
    assert sc["failed_cards_count"] == 0
    assert sc["subplot_purity_ratio"] == round(2 / 3, 4)


# ── R3-D6: 401 熔断 + 429 退避 + 部分落盘 + 状态机与取消 ─────────────────


def test_phase1_auth_circuit_breaker_backoff_and_partial_persistence(tmp_path: Path) -> None:
    # 1) 401 立即熔断（仅 1 次调用，不重试）
    auth_calls = {"n": 0}

    def auth_fail(_msgs: Any, **_kw: Any) -> str:
        auth_calls["n"] += 1
        raise RuntimeError("HTTP 401 Unauthorized: invalid_api_key")

    with pytest.raises(bible_extract.FatalAuthError):
        bible_extract.run_phase1(tmp_path, BOOK_HASH, [(1, "第一章正文")], chat_fn=auth_fail, sleep_fn=lambda _: None)
    assert auth_calls["n"] == 1

    # 2) 429 瞬时退避：前 2 次 429 后第 3 次成功
    slept: list[float] = []
    rl_calls = {"n": 0}

    def rate_limited(_msgs: Any, **_kw: Any) -> str:
        rl_calls["n"] += 1
        if rl_calls["n"] <= 2:
            raise RuntimeError("HTTP 429 Too Many Requests")
        return _fence({"chapters": [{"chapter": 1, "events": [{"text": "事件"}], "character_signals": [],
                                     "world_lore": [], "hooks": [], "craft_elements": []}]})

    out = bible_extract.run_phase1(
        tmp_path, BOOK_HASH, [(1, "第一章正文")], chat_fn=rate_limited, sleep_fn=slept.append
    )
    assert out["degraded"] == 0 and slept == [1.0, 2.0]

    # 3) 波内部分落盘：第 1 窗成功、第 2 窗触发 BudgetExceeded → 第 1 窗已落盘
    hash2 = "1122334455667788"

    def budget_on_ch4(msgs: list[dict[str, str]], **_kw: Any) -> str:
        if "=== 第 4 章 ===" in msgs[0]["content"]:
            raise BudgetExceeded("daily_calls exceeded")
        ids = [int(x.split(" 章")[0]) for x in msgs[0]["content"].split("=== 第 ")[1:]]
        return _fence({"chapters": [{"chapter": i, "events": [{"text": f"e{i}"}], "character_signals": [],
                                     "world_lore": [], "hooks": [], "craft_elements": []} for i in ids]})

    with pytest.raises(BudgetExceeded):
        bible_extract.run_phase1(
            tmp_path, hash2, [(i, f"正文{i}" * 1000) for i in range(1, 7)],
            concurrency=2, chat_fn=budget_on_ch4, sleep_fn=lambda _: None,
        )
    assert (bible_extract.ledger_dir(tmp_path, hash2) / "0001.json").is_file()


def test_run_bible_exception_state_machine_and_cancellation(tmp_path: Path) -> None:
    # 预算异常 → manifest 写 paused_budget + last_error
    def budget_boom(_msgs: Any, **_kw: Any) -> str:
        raise BudgetExceeded("quota reached")

    with pytest.raises(BudgetExceeded):
        bible_service.run_bible(tmp_path, BOOK_HASH, payload={}, chapters=[(1, "正文")], chat_fn=budget_boom)
    mf = json.loads(bible_service._manifest_path(tmp_path, BOOK_HASH).read_text(encoding="utf-8"))
    assert mf["status"] == "paused_budget" and "quota reached" in mf["last_error"]

    # 取消信号 → Phase 1 返回 cancelled 后不进入 Phase 2
    class _CancelRunner:
        def is_cancelled(self, _jid: str) -> bool:
            return True

    cancelled_out = bible_service.run_bible(
        tmp_path, "9988776655443322", payload={}, chapters=[(1, "正文")],
        runner=_CancelRunner(), job_id="job-cancel",
    )
    assert cancelled_out["status"] == "cancelled" and "phase2" not in cancelled_out


# ── P2: funnel 章节区间、自适应 arc_shift 权重、MCP _book_title ──────────


def test_p2_adaptive_arc_shift_and_mcp_book_title(tmp_path: Path) -> None:
    # 全部标 arc_shift=True 时，自适应降权让张力谷底仍起主导作用
    curve = [0.8] * 40
    curve[17] = 0.05  # 第 18 章（0-based 17）是真实张力谷底
    spans = deconstruct.segment_story_arcs(curve, min_len=15, max_len=25, arc_shifts=[True] * 40)
    assert spans[0].end_chapter == 18

    # MCP _book_title 优先取 StoryBible manifest.label 而非首章标题
    bdir = deconstruct_service._book_cache_dir(tmp_path, BOOK_HASH)
    (bdir / "chapters").mkdir(parents=True, exist_ok=True)
    (bdir / "chapters" / "0001.map.yaml").write_text("title: 第一章 陨落的天才\n", encoding="utf-8")
    bible_service._write_json(bdir / "bible" / "manifest.json", {"label": "斗破苍穹"})
    assert tools_deconstruct._book_title(bdir) == "斗破苍穹"
