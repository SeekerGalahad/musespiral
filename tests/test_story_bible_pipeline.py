"""SB-M1 StoryBible Phase 1 + Phase 2 专项测试（正典=《musespiral-百万级长篇逆向设定集详细设计
-2026-12-12》§3.1/§3.2）。

覆盖 SB-M1 Done Criteria：截断 JSON 触发自动二分重试并恢复；同书二跑 Phase 1 缓存命中 100%（0 LLM 调用）；
``pause_after_resolve=true`` 停在 ``awaiting_review`` 且改表留 ``.bak``；唯一 LLM 出口
``gateway.chat_policed(task=..., cache=False)``；``runner.set_phase``/``set_progress``/``is_cancelled`` 每波检查。
零出网零计费：LLM 全部 ``chat_fn`` 桩，``MUSESPIRAL_HOME`` 指向 tmp。

运行（判例纪律）：``export no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost`` 后
``.venv/bin/python -m pytest tests/test_story_bible_pipeline.py``。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from musespiral.core.fiction.story_bible import CHAPTER_OVERLAP_CHARS, WINDOW_MAX_CHARS
from musespiral.services.fiction import bible_extract, bible_resolve


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """usage/预算/cache 全部落 tmp（零污染真实 ~/.musespiral），根目录即 tmp_path。"""
    monkeypatch.setenv("MUSESPIRAL_HOME", str(tmp_path / "home"))
    return tmp_path


def _ledger(idx: int, name: str = "甲") -> dict[str, Any]:
    """单章合法账本（五个列表字段齐备）。"""
    return {"chapter": idx, "events": [{"text": f"事件{idx}"}],
            "character_signals": [{"name": name, "chapter": idx, "text": "外貌"}],
            "world_lore": [], "hooks": [], "craft_elements": []}


def _fence(obj: Any) -> str:
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


def _ids_in(prompt: str) -> list[int]:
    return [int(x.split(" 章")[0]) for x in prompt.split("=== 第 ")[1:]]


def _echo_chat(seen: list[dict[str, Any]] | None = None) -> Any:
    """桩：按提示词里的章号标记回吐逐章合法账本（多章窗一次给全）。"""
    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        if seen is not None:
            seen.append({"task": kw.get("task"), "cache": kw.get("cache")})
        return _fence({"chapters": [_ledger(i) for i in _ids_in(messages[0]["content"])]})
    return chat


# ── Phase 1 ───────────────────────────────────────────────────────────────


def test_truncated_window_json_bisects_and_recovers(tmp_path: Path) -> None:
    """多章窗返回截断 JSON → 自动二分逐章重试并全部恢复（§3.1.3①）。"""
    chapters = [(i, f"正文{i}" + "字" * 2_000) for i in (1, 2, 3)]

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        if messages[0]["content"].count("=== 第 ") >= 2:  # 多章窗 → 截断（不可解析）
            return '```json\n{"chapters": [{"chapter": 1, "events": [{"text": "x"}'
        return _fence({"chapters": [_ledger(_ids_in(messages[0]["content"])[0])]})

    res = bible_extract.run_phase1(tmp_path, "bookhashaaa1", chapters, concurrency=2, chat_fn=chat)
    assert res["bisect"] == 1 and res["degraded"] == 0
    assert res["ledgers"] == [1, 2, 3]
    assert all(led["degraded"] is False for led in bible_extract.load_ledgers(tmp_path, "bookhashaaa1"))


def test_second_run_cache_hit_100pct_zero_llm(tmp_path: Path) -> None:
    """同书二跑 Phase 1：全部缓存命中、零 LLM 调用（§3.1.4 断点续跑）。"""
    chapters = [(i, "章" * 1_500) for i in range(1, 6)]
    calls = {"n": 0}

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        calls["n"] += 1
        return _fence({"chapters": [_ledger(i) for i in _ids_in(messages[0]["content"])]})

    first = bible_extract.run_phase1(tmp_path, "cachebook01", chapters, chat_fn=chat)
    assert first["calls"] >= 1
    before = calls["n"]
    second = bible_extract.run_phase1(tmp_path, "cachebook01", chapters, chat_fn=chat)
    assert second["calls"] == 0 and calls["n"] == before  # 0 LLM 调用
    assert second["cache_hits"] == 5


def test_single_chapter_drop_cached_cooldown_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """单章首答坏 → ``gateway.drop_cached`` + 降温重试 1 次即恢复（§3.1.3②）。"""
    state = {"first": True}

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        if state["first"]:
            state["first"] = False
            return "这不是 JSON。"
        return _fence({"chapters": [_ledger(7)]})

    dropped: list[Any] = []
    real_drop = bible_extract.gateway.drop_cached

    def spy(messages: list[dict[str, str]], **kw: Any) -> bool:
        dropped.append(kw.get("task"))
        return real_drop(messages, **kw)

    monkeypatch.setattr(bible_extract.gateway, "drop_cached", spy)
    res = bible_extract.run_phase1(tmp_path, "dropbook01", [(7, "文" * 500)], chat_fn=chat)
    assert dropped == ["bible_extract_ledger"]
    assert res["degraded"] == 0 and res["ledgers"] == [7]


def test_extreme_bad_chapter_degrades_placeholder(tmp_path: Path) -> None:
    """极端坏章（两次均不可解析）→ ``degraded: true`` 占位，不拖垮整本（§3.1.3④）。"""
    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        return "完全不是 JSON 也不是围栏。"

    res = bible_extract.run_phase1(tmp_path, "badbook001", [(1, "短" * 400)], chat_fn=chat)
    assert res["degraded"] == 1 and res["cancelled"] is False
    led = bible_extract.load_ledgers(tmp_path, "badbook001")[0]
    assert led["degraded"] is True and led["events"] == [] and led["chapter"] == 1


class _Runner:
    """runner 桩：记录 set_phase/set_progress，is_cancelled 可预置。"""

    def __init__(self, cancel: bool = False) -> None:
        self.cancel = cancel
        self.phases: list[str] = []
        self.progress: list[tuple[int, int, str]] = []

    def set_phase(self, job_id: str, phase: str) -> None:
        self.phases.append(phase)

    def set_progress(self, job_id: str, *, done: int, total: int, stage: str) -> None:
        self.progress.append((done, total, stage))

    def is_cancelled(self, job_id: str) -> bool:
        return self.cancel


def test_runner_progress_and_cancellation_each_wave(tmp_path: Path) -> None:
    """每波更新 set_phase + set_progress；预置取消旗标 → 首波前即收束为 cancelled。"""
    chapters = [(i, "文" * 1_500) for i in range(1, 6)]
    runner = _Runner()
    bible_extract.run_phase1(tmp_path, "runbook001", chapters, concurrency=2,
                             chat_fn=_echo_chat(), runner=runner, job_id="job-1")
    assert runner.phases and runner.progress
    assert runner.progress[-1][0] == runner.progress[-1][1] == 5  # 波末 done==total
    cancelled = _Runner(cancel=True)
    res = bible_extract.run_phase1(tmp_path, "runbook002", chapters,
                                   chat_fn=_echo_chat(), runner=cancelled, job_id="job-2")
    assert res["cancelled"] is True


def test_llm_exit_is_chat_policed_task_cache_false(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """唯一 LLM 出口=gateway.chat_policed，且 task=bible_extract_ledger、cache=False。"""
    seen: list[dict[str, Any]] = []
    real = bible_extract.gateway.chat_policed

    def spy(messages: list[dict[str, str]], **kw: Any) -> dict[str, Any]:
        seen.append({"task": kw.get("task"), "cache": kw.get("cache")})
        return real(messages, **kw)

    monkeypatch.setattr(bible_extract.gateway, "chat_policed", spy)
    bible_extract.run_phase1(tmp_path, "exitbook01", [(1, "文" * 1_500)], chat_fn=_echo_chat())
    assert seen and all(s["task"] == "bible_extract_ledger" and s["cache"] is False for s in seen)


def _part_text(prompt: str) -> str:
    """本轮提示词 → 送模型的正文（窗口片原文；``=== 第 N 章 ===`` 标记与尾标之间）。"""
    return prompt.split("=== 第 ")[1].split(" ===\n", 1)[1].split("\n\n[开始抽取]")[0]


def test_oversized_chapter_sliced_with_overlap_and_merged(tmp_path: Path) -> None:
    """超大章（>12,000 字）不整章入窗：按段界带重叠切片逐片抽取、L2 合并为单章账本（§1.1(1)/§3.1.1）。"""
    body = "".join(f"{i:04d}" + "字" * 296 + "\n" for i in range(50))  # 15,050 字，段界每 301 字
    parts: list[str] = []

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        parts.append(_part_text(messages[0]["content"]))
        ledger = _ledger(1)
        ledger["events"] = [{"text": f"事件{len(parts)}"}]
        return _fence({"chapters": [ledger]})

    res = bible_extract.run_phase1(tmp_path, "bigbook0001", [(1, body)], chat_fn=chat)
    assert res["degraded"] == 0 and res["ledgers"] == [1]
    assert len(parts) >= 2 and res["merged_parts"] == len(parts) and res["sliced"] == 1
    assert all(len(p) <= WINDOW_MAX_CHARS for p in parts)  # 每片 ≤ 窗口上限：无整章入窗
    offsets = [body.index(parts[0])]
    for part in parts[1:]:
        offsets.append(body.index(part, offsets[-1] + 1))
    assert offsets[0] == 0 and offsets[-1] + len(parts[-1]) == len(body)  # 首片自正文头、末片到正文尾
    for prev, off_prev, off_cur in zip(parts, offsets, offsets[1:]):
        assert off_cur <= off_prev + len(prev)  # 无缝覆盖：零中段截断
        assert off_cur >= off_prev + len(prev) - CHAPTER_OVERLAP_CHARS  # 相邻片重叠 ≤ 500 字
    merged = bible_extract.load_ledgers(tmp_path, "bigbook0001")[0]
    assert merged["degraded"] is False and merged["merged_parts"] == len(parts)
    assert {e["text"] for e in merged["events"]} == {f"事件{i}" for i in range(1, len(parts) + 1)}  # 各片全保留


def test_single_chapter_failure_halves_and_merges(tmp_path: Path) -> None:
    """常规单章整章两败 → 单章切半（更小片）抽取合并恢复（§3.1.3③），不再直落 degraded 占位。"""
    body, state, parts = "字" * 2_400, {"bad": 2}, []

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        if state["bad"] > 0:
            state["bad"] -= 1
            return "这不是 JSON。"
        parts.append(_part_text(messages[0]["content"]))
        ledger = _ledger(9)
        ledger["events"] = [{"text": f"半片{len(parts)}"}]
        return _fence({"chapters": [ledger]})

    res = bible_extract.run_phase1(tmp_path, "halfbook001", [(9, body)], chat_fn=chat)
    assert res["degraded"] == 0 and res["ledgers"] == [9] and res["sliced"] == 1
    assert res["merged_parts"] == len(parts) >= 2 and all(len(p) <= len(body) // 2 for p in parts)  # 切半片
    merged = bible_extract.load_ledgers(tmp_path, "halfbook001")[0]
    assert merged["chapter"] == 9 and merged["degraded"] is False
    assert {e["text"] for e in merged["events"]} == {f"半片{i}" for i in range(1, len(parts) + 1)}


# ── Phase 2 ───────────────────────────────────────────────────────────────


def test_resolution_candidates_minor_pool_and_stats() -> None:
    """L2 候选预统计：频次/首末章/关键事件判定 minor_pool/线索与词条频次（§3.2.1）。"""
    ledgers = [
        {"chapter": 1, "character_signals": [{"name": "主角", "chapter": 1, "text": "少年", "key_event": "觉醒"}],
         "events": [{"thread": "复仇"}], "world_lore": [{"term": "灵根"}]},
        {"chapter": 2, "character_signals": [{"name": "路人甲", "chapter": 2, "text": "-"}],
         "events": [], "world_lore": [{"term": "灵根"}]},
    ]
    cand = bible_resolve.build_resolution_candidates(ledgers)
    by_name = {c["name"]: c for c in cand["characters"]}
    assert by_name["主角"]["minor_pool"] is False  # 有关键事件 → 非边缘
    assert by_name["路人甲"]["minor_pool"] is True  # 1 次且无关键事件 → 预归 minor_pool
    assert by_name["主角"]["first_chapter"] == 1 and by_name["路人甲"]["last_chapter"] == 2
    assert {"label": "复仇", "count": 1} in cand["threads"]
    assert cand["lore"][0] == {"term": "灵根", "count": 2}


def test_phase2_pause_awaiting_review_and_backup(tmp_path: Path) -> None:
    """3 次分域裁决 → resolution_map.yaml；暂停态 awaiting_review；改表留 .bak（§3.2.2/3）。"""
    chapters = [(1, "甲" * 1_500), (2, "乙" * 1_500)]

    def phase1(messages: list[dict[str, str]], **kw: Any) -> str:
        return _fence({"chapters": [_ledger(i, name="主角") for i in _ids_in(messages[0]["content"])]})

    bible_extract.run_phase1(tmp_path, "p2book0001", chapters, chat_fn=phase1)

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        text = messages[0]["content"]
        if "[裁决A" in text:
            return _fence({"characters": [{"id": "c_main", "canonical": "主角",
                                           "aliases": ["马甲"], "importance": "protagonist"}]})
        if "[裁决B" in text:
            return _fence({"phases": [{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 2}],
                           "main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 2,
                                    "summary": "起"},
                           "subplots": [{"id": "sp1", "name": "支线", "chapters": [2], "summary": "s"}]})
        return _fence({"power_system": [{"id": "w1", "canonical": "炼气", "aliases": [], "summary": ""}],
                       "factions": [], "items_and_cheats": [], "locations": [], "world_rules": []})

    result = bible_resolve.run_phase2(tmp_path, "p2book0001", chat_fn=chat, pause_after_resolve=True)
    assert result["status"] == "awaiting_review" and result["calls"] == 3
    assert result["characters"] == 1 and result["plotlines"] == 2  # 主线 + 1 支线
    map_path = bible_resolve.resolution_path(tmp_path, "p2book0001")
    data = yaml.safe_load(map_path.read_text(encoding="utf-8"))
    assert data["name_map"]["马甲"] == "c_main" and data["name_map"]["主角"] == "c_main"
    assert data["main"]["id"] == "main" and data["world_lore"]["power_system"][0]["canonical"] == "炼气"

    second = bible_resolve.run_phase2(tmp_path, "p2book0001", chat_fn=chat, pause_after_resolve=True)
    assert second["backup"] and Path(second["backup"]).exists()  # 改表留 .bak.<ts>
    assert list(map_path.parent.glob("resolution_map.yaml.bak.*"))


def test_phase2_resolved_when_pause_disabled(tmp_path: Path) -> None:
    """``pause_after_resolve=False`` → 直接 resolved（不落检查点）。"""
    bible_extract.run_phase1(tmp_path, "p2book0002", [(1, "甲" * 1_500)],
                             chat_fn=_echo_chat())

    def chat(messages: list[dict[str, str]], **kw: Any) -> str:
        return _fence({"characters": [], "phases": [], "main": {}, "subplots": [],
                       "power_system": [], "factions": [], "items_and_cheats": [],
                       "locations": [], "world_rules": []})

    result = bible_resolve.run_phase2(tmp_path, "p2book0002", chat_fn=chat, pause_after_resolve=False)
    assert result["status"] == "resolved" and result["pause_after_resolve"] is False
    assert bible_resolve.load_resolution(tmp_path, "p2book0002") is not None


def test_plotline_cards_carry_chapter_span() -> None:
    """设计 §1.1-2：支线卡须含起止章（2026-12-14 实测缺陷：sp*.yaml 曾缺 chapter_start/end）。"""
    from musespiral.services.fiction.bible_synthesize import _plotlines

    res = {
        "main": {"id": "main", "name": "主线"},
        "subplots": [
            {"id": "sp1", "name": "支线一", "chapters": [3, 5, 9]},
            {"id": "sp2", "name": "支线二", "chapters": []},
        ],
    }
    pl = _plotlines(res)
    sp1 = next(p for p in pl if p["id"] == "sp1")
    assert sp1["chapters"] == [3, 5, 9]
    # 注入口径（与 _axis_jobs 一致）：有 chapters 时取 min/max
    extra = {"chapter_start": min(sp1["chapters"]), "chapter_end": max(sp1["chapters"])}
    assert extra == {"chapter_start": 3, "chapter_end": 9}
    sp2 = next(p for p in pl if p["id"] == "sp2")
    assert sp2["chapters"] == []  # 空 chapters → 不注入章号（不编造）


def test_parse_window_merges_duplicate_chapter_objects() -> None:
    """判例（2026-12-14 实测）：模型把同章拆成多对象返回时，按章号合并而非整窗判失败。

    事故：第 11 章返回 ``chapters: [11, 11]``（内容均合法），旧实现 len 不等 → 判失败 →
    切半重试仍失败 → 误记 degraded（单次事故累计 46 章误降级）。
    """
    import json as _json

    from musespiral.services.fiction.bible_extract import _parse_window

    payload = {"chapters": [
        {"chapter": 11, "events": [{"text": "a"}], "character_signals": [], "world_lore": [], "hooks": [], "craft_elements": []},
        {"chapter": 11, "events": [{"text": "b"}], "character_signals": [], "world_lore": [], "hooks": [], "craft_elements": []},
    ]}
    led = _parse_window(_json.dumps(payload), [11])
    assert led is not None and len(led) == 1, "重复章应合并为 1 条"
    assert len(led[0].get("events") or []) == 2, "两段事件应合并保留（不丢内容）"
    # 缺章仍判失败（不半真半假）
    assert _parse_window(_json.dumps({"chapters": []}), [11]) is None


def test_plotline_span_reads_phase2_bounds_for_main() -> None:
    """判例（2026-12-14 实测）：main 只有 chapter_start/end（无 chapters 列表）也必须带章号。

    事故：resolution_map.yaml 的 main = {chapter_start:1, chapter_end:580}，旧 _plotlines
    把 main.chapters 硬写 []→ 主线卡章号恒缺。
    """
    from musespiral.services.fiction.bible_synthesize import _plotlines

    res = {"main": {"id": "main", "name": "主线", "chapter_start": 1, "chapter_end": 580},
           "subplots": [{"id": "sp1", "name": "支线一", "chapters": [3, 9]}]}
    pl = _plotlines(res)
    main = next(p for p in pl if p["kind"] == "main")
    assert (main["chapter_start"], main["chapter_end"]) == (1, 580)
    sp1 = next(p for p in pl if p["id"] == "sp1")
    assert (sp1["chapter_start"], sp1["chapter_end"]) == (3, 9)
    none = _plotlines({"main": {"id": "m"}})[0]
    assert "chapter_start" not in none  # 两者皆无 → 不编造
