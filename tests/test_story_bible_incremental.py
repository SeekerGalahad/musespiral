"""StoryBible 增量追更拆书（Phase 2C）离线单元测试与端到端 20→25 章追更仿真。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from musespiral.core.fiction.bible_incremental import (
    chapter_content_sha256,
    diff_chapter_ledger,
    filter_pending_chapters,
)
from musespiral.core.fiction.story_bible import LEDGER_LIST_FIELDS
from musespiral.services.fiction import bible_extract, bible_service, deconstruct_service


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """usage/预算/cache 全部落 tmp（零污染真实 ~/.musespiral）。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return tmp_path


def _fence(obj: Any) -> str:
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


def _valid_ledger(ch: int, text: str, *, prompt_hash: str = "ph1", degraded: bool = False) -> dict[str, Any]:
    return {
        "chapter": ch,
        "source_sha256": chapter_content_sha256(text),
        "prompt_hash": prompt_hash,
        "degraded": degraded,
        **{f: [] for f in LEDGER_LIST_FIELDS},
    }


def test_diff_chapter_ledger_classifies_unchanged_added_modified() -> None:
    existing = [
        _valid_ledger(1, "ch1 text", prompt_hash="ph1"),
        _valid_ledger(2, "ch2 old", prompt_hash="ph1"),
        _valid_ledger(3, "ch3 text", prompt_hash="ph1", degraded=True),
        _valid_ledger(4, "ch4 text", prompt_hash="old_ph"),
    ]
    current = [
        (1, "ch1 text"),
        (2, "ch2 edited"),
        (3, "ch3 text"),
        (4, "ch4 text"),
        (5, "ch5 new"),
    ]
    diff = diff_chapter_ledger(existing, current, prompt_hash="ph1", incremental=True)
    assert diff.unchanged == (1,)
    assert diff.added == (5,)
    assert diff.modified == (2, 3, 4)
    assert diff.skipped_chapters == 1
    assert diff.delta_chapters == 4
    assert diff.estimated_saved_ratio == 0.2
    pending = filter_pending_chapters(current, diff)
    assert [idx for idx, _ in pending] == [2, 3, 4, 5]
    d = diff.to_dict()
    assert d["added_chapters"] == 1
    assert d["modified_chapters"] == 3
    assert d["skipped_chapters"] == 1


def test_diff_chapter_ledger_incremental_false_forces_all() -> None:
    existing = [_valid_ledger(i, f"body-{i}", prompt_hash="ph1") for i in range(1, 6)]
    current = [(i, f"body-{i}") for i in range(1, 6)]
    diff = diff_chapter_ledger(existing, current, prompt_hash="ph1", incremental=False)
    assert diff.unchanged == (1, 2, 3, 4, 5)
    assert diff.skipped_chapters == 0
    assert diff.delta_chapters == 5
    assert diff.estimated_saved_ratio == 0.0
    assert len(filter_pending_chapters(current, diff)) == 5


def _make_fake_chat(recorded: dict[str, Any]):
    """离线确定性 LLM 桩：按 prompt 类型分别产出 Phase 1 / Phase 2 / Phase 3 合法 JSON 字符串。"""

    def fake_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        prompt = str(messages[0].get("content") or "")
        # Phase 1: 账本抽取
        if "全要素拆书账本抽取器" in prompt:
            ch_nums = [int(m) for m in re.findall(r"=== 第 (\d+) 章 ===", prompt)]
            recorded["phase1_chapters"].extend(ch_nums)
            recorded["phase1_prompts"].append(prompt)
            chapters_out = []
            for n in ch_nums:
                hooks = (
                    [{"local_id": "H_NEW", "summary": "天渊古碑苏醒", "action": "plant",
                      "entities": ["林厉"], "target_hook_id": ""}]
                    if n == 23
                    else []
                )
                world = (
                    [{"term": "青云城", "category": "locations", "text": "边陲小城"}]
                    if n == 1
                    else []
                )
                chapters_out.append({
                    "chapter": n,
                    "events": [{"text": f"林厉在第{n}章推进主线", "actors": ["林厉"], "place": "青云城", "thread": "主线"}],
                    "character_signals": [{"name": "林厉", "aliases": [], "text": f"第{n}章心境沉稳", "quote": f"第{n}章正文核心句"}],
                    "world_lore": world,
                    "hooks": hooks,
                    "craft_elements": [{"kind": "爽点", "text": "压抑后反击", "anchor": f"第{n}章正文核心句"}] if n == 1 else [],
                })
            return _fence({"chapters": chapters_out})

        # Phase 2: 分域裁决 A / B / C / D
        if "[裁决A" in prompt:
            recorded["phase2_calls"] += 1
            return _fence({
                "characters": [{"id": "c_linli", "canonical": "林厉", "aliases": [], "importance": "protagonist"}],
            })
        if "[裁决B" in prompt:
            recorded["phase2_calls"] += 1
            return _fence({
                "phases": [{"id": "p1", "name": "起势卷", "chapter_start": 1, "chapter_end": 25}],
                "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 25, "summary": "林厉成长"},
                "subplots": [],
            })
        if "[裁决C" in prompt:
            recorded["phase2_calls"] += 1
            return _fence({
                "power_system": [], "factions": [], "items_and_cheats": [],
                "locations": [{"id": "loc_qy", "canonical": "青云城", "aliases": [], "summary": "边陲小城"}],
                "world_rules": [],
            })
        if "[裁决D" in prompt:
            recorded["phase2_calls"] += 1
            return _fence({"canonical_hooks": []})

        # Phase 3: 专题合成器
        if "专题合成器" in prompt:
            m = re.search(r"\[专题\]\s*(\S+)", prompt)
            axis = m.group(1) if m else "unknown"
            recorded["phase3_axes"].append(axis)
            if axis == "character":
                card = {
                    "id": "c_linli", "canonical": "林厉", "role": "主角",
                    "appearance": "黑衣", "personality": "沉稳", "speech_style": "简练",
                    "narrative_function": "核心驱动",
                    "quotes": [{"text": "第1章正文核心句", "chapter": 1}],
                    "progressions": [{"chapter_start": 1, "chapter_end": 20, "stage": "起步", "change": "初露锋芒"}],
                    "relations": [], "evidence_chapters": [1],
                }
            elif axis == "plotline":
                card = {
                    "id": "main", "name": "主线", "kind": "main", "summary": "林厉历练成长",
                    "progressions": [{"chapter_start": 1, "chapter_end": 20, "stage": "起步", "change": "推进"}],
                    "turning_points": [{"chapter": 1, "text": "起势"}], "evidence_chapters": [1],
                }
            elif axis == "world_lore":
                card = {"id": "locations", "category": "locations", "canonical": "青云城",
                        "summary": "边陲小城", "rules": ["城规"], "evidence_chapters": [1]}
            elif axis == "hook_ledger":
                card = {"id": "hooks_ledger", "summary": "伏笔总账",
                        "chain": [{"chapter": 23, "action": "plant", "note": "天渊古碑苏醒"}],
                        "closed": False, "evidence_chapters": [1]}
            else:
                card = {"id": "craft_elements", "kind": "爽点", "formula": "压抑反击",
                        "examples": [{"chapter": 1, "note": "开篇反击", "quote": "第1章正文核心句"}],
                        "evidence_chapters": [1]}
            return _fence(card)

        return _fence({})

    return fake_chat


def test_incremental_20_plus_5_chapters_e2e(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    book_hash = "inc20plus5book01"
    chapters_20 = [(i, f"第{i}章正文核心句，林厉在青云城中修炼突破。") for i in range(1, 21)]
    chapters_25 = chapters_20 + [
        (i, f"第{i}章正文核心句，林厉追查天渊古碑异动。") for i in range(21, 26)
    ]

    recorded: dict[str, Any] = {"phase1_chapters": [], "phase1_prompts": [], "phase2_calls": 0, "phase3_axes": []}
    fake_chat = _make_fake_chat(recorded)

    # 第一轮：20 章全量拆书
    res1 = bible_service.run_bible(
        root, book_hash,
        payload={"pause_after_resolve": False, "incremental": True},
        chapters=chapters_20, chat_fn=fake_chat,
    )
    assert res1["status"] == "ready"
    assert res1["phase1"]["chapters"] == 20
    assert res1["phase1"]["skipped_chapters"] == 0
    assert sorted(recorded["phase1_chapters"]) == list(range(1, 21))

    # 模拟 plan() 在 20→25 章追更时的零 LLM 差异估算
    monkeypatch.setattr(deconstruct_service, "_source_of", lambda p: {"kind": "local", "label": "追更测试书"})
    monkeypatch.setattr(deconstruct_service, "compute_book_hash", lambda s: book_hash)
    monkeypatch.setattr(bible_service, "_chapters", lambda ds, r, s, p: chapters_25)

    plan_inc = bible_service.plan(root, {"mode": "story_bible", "source": "local", "book_id": "b1", "incremental": True})
    assert plan_inc["incremental"] is True
    assert plan_inc["skipped_chapters"] == 20
    assert plan_inc["added_chapters"] == 5
    assert plan_inc["modified_chapters"] == 0
    assert plan_inc["delta_chapters"] == 5
    assert plan_inc["estimated_saved_ratio"] == 0.8

    # incremental=False 时 plan() 必须全量重算
    plan_full = bible_service.plan(root, {"mode": "story_bible", "source": "local", "book_id": "b1", "incremental": False})
    assert plan_full["incremental"] is False
    assert plan_full["skipped_chapters"] == 0
    assert plan_full["delta_chapters"] == 25
    assert plan_full["estimated_saved_ratio"] == 0.0

    # 第二轮：25 章增量追更运行
    recorded["phase1_chapters"].clear()
    recorded["phase1_prompts"].clear()
    recorded["phase3_axes"].clear()

    res2 = bible_service.run_bible(
        root, book_hash,
        payload={"pause_after_resolve": False, "incremental": True},
        chapters=chapters_25, chat_fn=fake_chat,
    )
    assert res2["status"] == "ready"
    # Phase 1: 跳过 20 章旧章，0 次旧章 LLM 调用，仅抽 21..25 章
    assert res2["phase1"]["cache_hits"] == 20
    assert res2["phase1"]["skipped_chapters"] == 20
    assert res2["phase1"]["delta_chapters"] == 5
    assert sorted(recorded["phase1_chapters"]) == [21, 22, 23, 24, 25]
    # RollingRoster 已用 1..20 章预热：21..25 章的 prompt 活跃名册里包含「林厉」
    assert any("林厉" in p.split("[正文]")[0] for p in recorded["phase1_prompts"])

    # Phase 3: 未受 21..25 章影响的卡（如 world_lore / craft_elements）命中单卡缓存
    assert res2["phase3"]["cache_hits"] >= 5
    # Phase 4: 体检卡覆盖 25 章
    assert res2["scorecard"]["chapter_coverage_ratio"] == 1.0
    assert res2["scorecard"]["pass_coverage"] is True
    assert res2["scorecard"]["degraded_chapters"] == 0

    # 验证 incremental=False 强制重抽（绕过缓存）
    recorded["phase1_chapters"].clear()
    res_force = bible_extract.run_phase1(
        root, book_hash, chapters_25[:3], incremental=False, chat_fn=fake_chat,
    )
    assert res_force["cache_hits"] == 0
    assert res_force["delta_chapters"] == 3
    assert sorted(recorded["phase1_chapters"]) == [1, 2, 3]


def test_incremental_prunes_deleted_chapters_and_reextracts_mid_edit(tmp_path: Path) -> None:
    """对抗审查 P1：连载删章后清理残留旧账本，中段改章精准重抽且旧章仍命中缓存。"""
    root = tmp_path / "workspace"
    root.mkdir()
    book_hash = "incprune00001"
    recorded: dict[str, Any] = {"phase1_chapters": [], "phase1_prompts": [], "phase2_calls": 0, "phase3_axes": []}
    fake_chat = _make_fake_chat(recorded)

    ch5 = [(i, f"第{i}章正文核心句，原始版本。") for i in range(1, 6)]
    bible_extract.run_phase1(root, book_hash, ch5, incremental=True, chat_fn=fake_chat)
    assert [row["chapter"] for row in bible_extract.load_ledgers(root, book_hash)] == [1, 2, 3, 4, 5]

    # 修改第 2 章正文并删除第 4、5 章
    recorded["phase1_chapters"].clear()
    ch3_edited = [
        (1, "第1章正文核心句，原始版本。"),
        (2, "第2章正文核心句，修订版本！"),
        (3, "第3章正文核心句，原始版本。"),
    ]
    res = bible_extract.run_phase1(root, book_hash, ch3_edited, incremental=True, chat_fn=fake_chat)
    assert res["cache_hits"] == 2
    assert res["delta_chapters"] == 1
    assert recorded["phase1_chapters"] == [2]
    assert [row["chapter"] for row in bible_extract.load_ledgers(root, book_hash)] == [1, 2, 3]


def test_deconstruct_run_forwards_incremental_flag_to_story_bible(tmp_path: Path, monkeypatch) -> None:
    """回归：POST /api/deconstruct/run(story_bible) 必须把 incremental=false 透传给 bible_service。"""
    from types import SimpleNamespace

    from musespiral.services.fiction import deconstruct_service
    from musespiral.studio import deconstruct_actions

    captured: dict = {}

    def fake_submit(runner, root, payload):
        captured.update(payload)
        return {"job_id": "job-e2e-1", "book_hash": "0123456789abcdef"}

    monkeypatch.setattr(deconstruct_service, "submit_run", fake_submit)
    ctx = SimpleNamespace(root=tmp_path)
    out = deconstruct_actions._action_deconstruct_run(
        ctx,  # type: ignore[arg-type]
        {"confirm": True, "mode": "story_bible", "source": "local", "book_id": "abc123",
         "incremental": False, "pause_after_resolve": False, "chapter_start": 1, "chapter_end": 2},
    )
    assert out["job_id"] == "job-e2e-1"
    assert captured["incremental"] is False
    assert captured["pause_after_resolve"] is False
    assert captured["chapter_start"] == 1 and captured["chapter_end"] == 2


def test_partial_range_run_bible_does_not_prune_out_of_range_ledgers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """回归（T5-04 实测）：带 chapter_start/end 的局部重跑不得触发 AUD-03 全书删章清理。"""
    root = tmp_path / "root"
    root.mkdir()
    recorded = {"phase1_chapters": [], "phase1_prompts": [], "phase2_calls": 0, "phase3_axes": []}
    fake_chat = _make_fake_chat(recorded)
    book_hash = "0123456789abcdef"
    ch3 = [(1, "第1章正文核心句，原始版本。"), (2, "第2章正文核心句，原始版本。"), (3, "第3章正文核心句，原始版本。")]
    bible_extract.run_phase1(root, book_hash, ch3, incremental=True, chat_fn=fake_chat)
    assert [r["chapter"] for r in bible_extract.load_ledgers(root, book_hash)] == [1, 2, 3]

    from musespiral.services.fiction import bible_synthesize

    monkeypatch.setattr(bible_service, "run_phase2", lambda *a, **k: {"phase": "phase2"})
    monkeypatch.setattr(bible_synthesize, "run_phase3", lambda *a, **k: {"phase": "phase3"})
    monkeypatch.setattr(bible_synthesize, "run_phase4", lambda *a, **k: {"phase": "phase4"})
    recorded["phase1_chapters"].clear()
    res = bible_service.run_bible(
        root, book_hash,
        payload={"chapter_start": 1, "chapter_end": 2, "incremental": False, "pause_after_resolve": False},
        chapters=ch3[:2], chat_fn=fake_chat,
    )
    assert res["status"] == "ready"
    assert recorded["phase1_chapters"] == [1, 2]  # incremental=False 强制重抽 1–2
    # 关键：区间外第 3 章账本必须保留（局部范围绝不触发全书清理）
    assert [r["chapter"] for r in bible_extract.load_ledgers(root, book_hash)] == [1, 2, 3]


def test_retry_failed_cards_skips_phase1_phase2_and_only_reruns_failed_card(tmp_path: Path) -> None:
    """DEF-03：retry_failed_cards=True 跳过 Phase 1/2，仅重跑 synth_status=='failed' 的卡并刷新 scorecard。"""
    root = tmp_path / "workspace"
    root.mkdir()
    book_hash = "retryfailed00001"
    chapters = [(1, "第1章正文核心句，林厉在青云城中修炼突破。")]

    # 无账本/消歧表时拒绝执行
    with pytest.raises(ValueError, match="缺少 Phase 1 账本或 Phase 2 消歧表"):
        bible_service.run_bible(root, book_hash, payload={"retry_failed_cards": True}, chapters=chapters)

    recorded: dict[str, Any] = {"phase1_chapters": [], "phase1_prompts": [], "phase2_calls": 0, "phase3_axes": []}
    base_chat = _make_fake_chat(recorded)

    # 第一轮故意让 character 轴抛错，生成 1 张 synth_status='failed' 占位卡
    def flaky_chat(messages: list[dict[str, str]], **kwargs: Any) -> str:
        prompt = str(messages[0].get("content") or "")
        if "专题合成器" in prompt and "[专题] character" in prompt:
            raise RuntimeError("transient LLM timeout")
        return base_chat(messages, **kwargs)

    res1 = bible_service.run_bible(
        root, book_hash,
        payload={"pause_after_resolve": False, "incremental": True},
        chapters=chapters, chat_fn=flaky_chat,
    )
    assert res1["status"] == "ready"
    assert res1["scorecard"]["failed_cards_count"] == 1

    # 第二轮开启 retry_failed_cards=True，使用正常模型重试
    recorded["phase1_chapters"].clear()
    recorded["phase2_calls"] = 0
    recorded["phase3_axes"].clear()

    res2 = bible_service.run_bible(
        root, book_hash,
        payload={"retry_failed_cards": True},
        chapters=chapters, chat_fn=base_chat,
    )
    assert res2["status"] == "ready"
    assert res2["retried_failed_cards"] == 1
    assert res2["phase1"]["reused"] is True
    assert res2["phase2"]["reused"] is True
    assert recorded["phase1_chapters"] == []
    assert recorded["phase2_calls"] == 0
    assert recorded["phase3_axes"] == ["character"]
    assert res2["scorecard"]["failed_cards_count"] == 0

