"""SB-M0 StoryBible L2 内核专项测试（设计=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.1/§3.3/§3.4/§4.2）。

覆盖 Done Criteria：15,000 字超大章重叠切分并无损合并（含单段超长/无段落边界）；1,000 章模拟账本
倒排+阶段分桶+原文核验 <150ms（纯 L2、无 I/O）；人物投影 100% 过 ``validate_character``；
TASKS/KINDS/ROUTING_GROUPS/预算注册锁。零出网零计费（纯 L2，不触任何 LLM/网络出口）。
"""
from __future__ import annotations

import time

from musespiral.core.ai.routing_groups import ROUTING_GROUPS
from musespiral.core.composition.novel import validate_character
from musespiral.core.fiction.bible_index import (
    PHASE_BUCKET_MAX_CHARS,
    build_inverted_index,
    build_quality_scorecard,
    bucket_phases,
    normalize_quote,
    quote_grounded,
    project_bible_item_to_material,
    project_character_for_material,
    project_plot_matrix,
    verify_cards,
)
from musespiral.core.fiction.story_bible import (
    CHAPTER_OVERLAP_CHARS,
    LEDGER_LIST_FIELDS,
    ROSTER_MAX_CHARS,
    RollingRoster,
    WINDOW_MAX_CHARS,
    merge_chapter_ledger_parts,
    pack_chapter_windows,
    parse_ledger_json,
    split_oversized_chapter,
)
from musespiral.infra.ai.budget import DEFAULT_PER_TASK, limits_for
from musespiral.infra.ai.profiles import TASKS
from musespiral.jobs.store import KINDS


def _big_chapter(total: int, para: int = 100) -> str:
    """构造 total 字的正文，每段 para 字（末字符为换行 → 段落边界）。"""
    seg = "甲" * (para - 1) + "\n"
    return seg * (total // para) + "乙" * (total % para)


def _reconstruct(original: str, parts: list[str]) -> str:
    """按「相邻片重叠 CHAPTER_OVERLAP_CHARS 字」无损重建原文（覆盖无损判据）。"""
    return parts[0] + "".join(p[CHAPTER_OVERLAP_CHARS:] for p in parts[1:])


# ── 窗口组批与超大章重叠切片（设计 §3.1.1）────────────────────────────────


def test_pack_chapter_windows_groups_and_range_filter() -> None:
    chapters = [(i, "文" * 3_000) for i in range(1, 8)]
    windows = pack_chapter_windows(chapters)
    assert all(len(w["chapters"]) <= 3 for w in windows)
    assert all(w["chars"] <= WINDOW_MAX_CHARS for w in windows)
    assert [c for w in windows for c in w["chapters"]] == list(range(1, 8))  # 不丢章
    sliced = pack_chapter_windows(chapters, chapter_start=3, chapter_end=5)
    assert [c for w in sliced for c in w["chapters"]] == [3, 4, 5]  # 区间过滤


def test_pack_oversized_chapter_gets_own_window() -> None:
    windows = pack_chapter_windows([(1, "文" * 100), (2, "超" * 13_000)])
    assert windows[0]["chapters"] == [1]
    assert windows[1]["oversized"] is True and windows[1]["chapters"] == [2]


def test_split_15000_paragraph_overlap_and_lossless() -> None:
    text = _big_chapter(15_000)
    parts = split_oversized_chapter(text)
    assert len(parts) >= 2
    assert all(0 < len(p) <= WINDOW_MAX_CHARS for p in parts)
    for a, b in zip(parts, parts[1:]):  # 相邻片恰好重叠 overlap 字
        assert a[-CHAPTER_OVERLAP_CHARS:] == b[:CHAPTER_OVERLAP_CHARS]
    assert _reconstruct(text, parts) == text  # 覆盖无损


def test_split_single_long_paragraph_hard_cut() -> None:
    text = "乙" * 15_000  # 无任何换行 → 退化为整章一段，硬切
    parts = split_oversized_chapter(text)
    assert len(parts) >= 2 and all(0 < len(p) <= WINDOW_MAX_CHARS for p in parts)
    assert _reconstruct(text, parts) == text


def test_split_no_paragraph_and_short_text() -> None:
    assert split_oversized_chapter("") == [""]  # 空正文 → 单片无损
    assert split_oversized_chapter("乙" * WINDOW_MAX_CHARS) == ["乙" * WINDOW_MAX_CHARS]  # 恰等于上限不切


def test_split_single_oversized_paragraph_amid_ok_paragraphs() -> None:
    text = "段一\n" + "巨" * 13_000 + "\n段尾"
    parts = split_oversized_chapter(text)
    assert _reconstruct(text, parts) == text and len(parts) >= 2


def test_merge_chapter_ledger_parts_dedup_lossless() -> None:
    dup = {"name": "乙", "chapter": 1, "text": "重叠区信号"}
    p0 = {"chapter": 1, "character_signals": [{"name": "甲", "chapter": 1, "text": "a"}, dup]}
    p1 = {"chapter": 1, "character_signals": [dup, {"name": "丙", "chapter": 1, "text": "c"}]}
    merged = merge_chapter_ledger_parts(1, [p0, p1], source_sha256="sha")
    assert merged["merged_parts"] == 2 and merged["source_sha256"] == "sha"
    assert [s["name"] for s in merged["character_signals"]] == ["甲", "乙", "丙"]  # 去重且不丢相异
    for field in LEDGER_LIST_FIELDS:
        assert field in merged


def test_parse_ledger_json_fence_and_root_validation() -> None:
    good = '```json\n{"chapter": 1, "events": [], "character_signals": [], "world_lore": [], "hooks": [], "craft_elements": []}\n```'
    payload, errors = parse_ledger_json(good)
    assert payload is not None and errors == []
    bad, errs = parse_ledger_json('{"events": []}')  # 缺必填根字段
    assert bad is None and errs
    broken, errs2 = parse_ledger_json("{截断")
    assert broken is None and errs2
    filled, errs3 = parse_ledger_json('{"events": []}', chapter=7)  # 章号回填后仍缺其余字段
    assert filled is None and errs3


# ── 滚动名册（设计 §3.1.2）───────────────────────────────────────────────


def test_rolling_roster_caps_and_char_budget() -> None:
    roster = RollingRoster()
    for i in range(1, 60):
        roster.update({"chapter": i, "events": [{"thread": f"线索{i}"}],
                       "character_signals": [{"name": f"角色{i}", "chapter": i, "aliases": [f"马甲{i}", f"化名{i}"]}],
                       "hooks": [{"summary": f"伏笔{i}" * 10, "action": "plant"}],
                       "world_lore": [{"term": f"词条{i}号"}]})
    assert len(roster.render()) <= ROSTER_MAX_CHARS  # 恒守 2,200 字
    snap = roster.state()
    assert len(snap["characters"]) <= 35 and len(snap["threads"]) <= 12
    assert len(snap["hooks"]) <= 15 and len(snap["lore"]) <= 25
    assert "马甲59" in roster.render()  # 别名累积且新近角色在册


def test_rolling_roster_resolve_closes_hook() -> None:
    roster = RollingRoster()
    roster.update({"chapter": 1, "hooks": [{"summary": "传国玉玺", "action": "plant"}]})
    roster.update({"chapter": 2, "hooks": [{"summary": "传国玉玺", "action": "resolve"}]})
    assert all(h["summary"] != "传国玉玺" for h in roster.state()["hooks"])  # 回收即出册


# ── 倒排 / 阶段分桶 / 核验 / 体检卡（设计 §3.2/§3.3/§3.4）──────────────────


def test_inverted_index_merges_aliases_via_resolution() -> None:
    ledgers = [{"chapter": 1, "character_signals": [{"name": "李四", "chapter": 1}]},
               {"chapter": 2, "character_signals": [{"name": "四哥", "chapter": 2}]}]
    res = {"characters": [{"id": "c_main", "canonical": "李四", "aliases": ["四哥"]}]}
    idx = build_inverted_index(ledgers, res)
    row = idx["c_main"]
    assert row["names"] == ["李四", "四哥"] and row["chapters"] == [1, 2]
    assert row["first_chapter"] == 1 and row["last_chapter"] == 2


def test_bucket_phases_splits_oversized_axis() -> None:
    sigs = [{"chapter": i, "text": "信" * 80} for i in range(1, 1001)]  # 80,000 字 > 32,000
    buckets = bucket_phases(sigs, phases=[{"id": "p1", "name": "崛起", "chapter_start": 1, "chapter_end": 500},
                                          {"id": "p2", "name": "终局", "chapter_start": 501, "chapter_end": 1000}])
    assert len(buckets) >= 2 and all(b["chars"] <= PHASE_BUCKET_MAX_CHARS for b in buckets)
    assert buckets[0]["chapter_start"] == 1 and buckets[-1]["chapter_end"] == 1000
    small = bucket_phases([{"chapter": i, "text": "短"} for i in range(1, 10)])
    assert len(small) == 1 and small[0]["id"] == "all"  # ≤32,000 字单桶


def test_quote_grounding_and_scorecard() -> None:
    text = "他说：「今日便要去长安。」\n"
    assert quote_grounded("今日便要去长安。", text) is True
    assert quote_grounded("今日须去洛阳", text) is False  # 未命中 → 不冒充原话
    assert normalize_quote("今日 便,要去 长安。") == "今日便要去长安"
    cards = [{"id": "k1", "evidence_chapters": [1, 999], "quotes": ["今日便要去长安。"]}]
    grounding = verify_cards(cards, {1: text}, total_chapters=10)
    assert grounding["verified"] == 1 and grounding["invalid_anchor"] == 1  # 999 越界
    assert grounding["items"][0]["status"] == "verified"


def test_quality_scorecard_pass_lines() -> None:
    grounding = {"verified": 8, "paraphrased": 2, "invalid_anchor": 1}
    card = build_quality_scorecard(total_chapters=100, ledger_chapters=list(range(1, 100)),
                                   grounding=grounding, characters=[{"names": ["甲", "乙"]}],
                                   hooks=[{"action": "plant"}, {"action": "resolve"}], plotlines=["main"])
    assert card["chapter_coverage_ratio"] == 0.99 and card["pass_coverage"] is True
    assert card["quote_grounding_ratio"] == 0.8 and card["pass_grounding"] is True
    assert card["alias_merge_count"] == 1 and card["plotlines_count"] == 1
    assert card["hook_closure_stats"] == {"planted": 1, "resolved": 1, "dropped": 0, "open": 0, "closure_ratio": 1.0}


def test_thousand_chapter_index_buckets_verify_under_150ms() -> None:
    n = 1_000
    ledgers = []
    texts: dict[int, str] = {}
    for i in range(1, n + 1):
        ledgers.append({"chapter": i,
                        "events": [{"thread": f"线索{i % 50}"}],
                        "character_signals": [{"name": "主角" if i % 2 else "配角", "chapter": i,
                                               "text": "信" * 80, "aliases": ["别号"] if i % 2 else []}],
                        "world_lore": [{"term": f"词条{i % 9}"}],
                        "hooks": [{"summary": f"伏笔{i}", "action": "plant"}],
                        "craft_elements": []})
        texts[i] = f"正文{i}……台词{i}号……终"
    phases = [{"id": "p1", "chapter_start": 1, "chapter_end": 500},
              {"id": "p2", "chapter_start": 501, "chapter_end": n}]
    cards = [{"id": f"c{i}", "evidence_chapters": [i, i + n], "quotes": [f"台词{i}号"]} for i in range(1, n + 1)]
    start = time.perf_counter()
    idx = build_inverted_index(ledgers)
    buckets = bucket_phases(idx["主角"]["signals"], phases)
    grounding = verify_cards(cards, texts, n)
    elapsed_ms = (time.perf_counter() - start) * 1_000
    assert len(idx["主角"]["signals"]) == 500 and len(buckets) >= 2
    assert grounding["verified"] == n  # 全部引证命中原文
    assert elapsed_ms < 150, f"L2 千章倒排+分桶+核验耗时 {elapsed_ms:.1f}ms ≥ 150ms"


# ── 纯投影：Material / validate_character / 2D 矩阵（设计 §4.2）───────────


def test_character_projection_passes_validate_character() -> None:
    card = {"id": "c1", "canonical": "李" * 60, "role": "r" * 500,
            "appearance": "a" * 500, "speech_style": "s" * 500,
            "key_events": ["事件" * 300] * 40,
            "relations": [{"target_name": "王" * 60, "trajectory": "t" * 500},
                          {"target_name": "王" * 60, "trajectory": "重复应删"},
                          {"target_name": "李" * 60, "trajectory": "自指应删"},
                          {"target_name": "", "trajectory": "空应删"}]}
    projected = project_character_for_material(card)
    assert validate_character(projected) == []  # 100% 通过
    assert set(projected) == {"name", "role", "appearance", "speech_style", "key_events", "relations"}
    assert len(projected["name"]) <= 40 and len(projected["role"]) <= 400
    assert len(projected["key_events"]) <= 30
    assert [r["to"] for r in projected["relations"]] == ["王" * 40]  # 去重/自指/空/超长裁剪
    assert all(set(r) == {"to", "relation"} for r in projected["relations"])


def test_character_projection_100_percent_over_sample() -> None:
    cards = [
        {"id": f"c{i}", "name": f"角色{i}", "role": "配角", "relations": [{"target_id": f"c{j}", "target_name": f"角色{j}", "trajectory": "师兄弟"}]}
        for i in range(20) for j in range(i + 1, 20)
    ]
    assert all(validate_character(project_character_for_material(c)) == [] for c in cards)


def test_material_projection_shape() -> None:
    from musespiral.core.composition.novel import character_from_meta, render_character
    item = {"id": "b1", "canonical": "主角", "evidence_chapters": [3, 10], "role": "男一"}
    row = project_bible_item_to_material(item, sub_type="character", book_hash="abcd", book_title="某书", grounding_ratio=0.9)
    assert row["type"] == "text" and row["origin"]["uri"] == "bible://abcd/character/b1"
    assert "# 主角" in row["payload"]["text"]
    meta = row["payload"]["meta"]
    assert meta["sub_type"] == "character" and meta["source_kind"] == "story_bible"
    card = character_from_meta(meta)
    assert validate_character(card) == [] and card["name"] == "主角" and "主角" in render_character(card)
    lore = project_bible_item_to_material(item, sub_type="world_lore", book_hash="abcd")
    assert "character" not in lore["payload"]["meta"] and lore["payload"]["text"]


def test_plot_matrix_projection_is_input_compatible() -> None:
    nodes = [{"id": "v1", "kind": "volume", "title": "卷一",
              "children": [{"id": "ch1", "kind": "chapter", "title": "第1章"}, {"id": "ch2", "kind": "chapter", "title": "第2章"}]}]
    matrix = project_plot_matrix(nodes=nodes,
                                 characters=[{"id": "c1", "canonical": "主角", "chapters": [1, 2]}],
                                 hooks=[{"id": "h1", "summary": "神秘玉玺", "chapter": 2, "action": "plant"}],
                                 axis="characters")
    assert set(matrix) >= {"nodes", "codexCards", "hooks", "axis", "appearances"}
    assert matrix["cards"] is matrix["codexCards"]  # 别名指向同一列表
    assert matrix["codexCards"][0]["progressions"] == [{"at": "0/0"}, {"at": "1/0"}]
    assert [a["nodeId"] for a in matrix["appearances"]] == ["ch1", "ch2"]
    assert matrix["hooks"][0]["planted_chapter_display"] == 2
    assert matrix["currentChapter"] == 2


# ── 注册与计数锁（SB-M0 收口）───────────────────────────────────────────


def test_registry_locks_tasks_kinds_groups_budget() -> None:
    new_keys = {"bible_extract_ledger", "bible_resolve_global", "bible_synthesize_axis"}
    assert new_keys <= set(TASKS) and len(TASKS) == 52  # 47 → 50
    assert "fiction_story_bible" in KINDS and len(KINDS) == 42  # 40 → 41
    by_id = {g["id"]: g["tasks"] for g in ROUTING_GROUPS}
    flat = [t for g in ROUTING_GROUPS for t in g["tasks"]]
    assert set(flat) == set(TASKS) and len(flat) == len(set(flat))  # 四组不重不漏
    assert "bible_extract_ledger" in by_id["bulk_extract"]
    assert {"bible_resolve_global", "bible_synthesize_axis"} <= set(by_id["analysis_reduce"])
    for key in new_keys:
        assert key in DEFAULT_PER_TASK
    # 判例（2026-12-14）：DEFAULT_PER_TASK 是**下限**而非等值锁——运行期 `ai budget --set` 可上调
    # （实测：580 章全书续跑需把 bible_extract_ledger 提到 5000 次 / 2 亿字符，否则 300 万字符即打满）。
    # 故断言「不低于设计 C5 基线」，同族两键一并核（防回归成等值锁）。
    limits = limits_for("bible_extract_ledger")
    assert limits["daily_calls"] >= 1500 and limits["daily_out_chars"] >= 3_000_000  # 设计 C5 下限
    assert limits_for("bible_resolve_global")["daily_calls"] >= 50
    assert limits_for("bible_synthesize_axis")["daily_calls"] >= 300


def test_coverage_excludes_degraded_empty_ledgers() -> None:
    """判例（2026-12-14 实测）：degraded 占位账本（五字段全空）不得计入覆盖率。

    事故背景：580 章中 51 章因内存不足产出空账本，但 coverage 仍报 1.0（虚报通过质量门）。
    """
    from musespiral.core.fiction.bible_index import build_quality_scorecard

    # 10 章：8 章有效 + 2 章 degraded（空）
    valid = [1, 2, 3, 4, 5, 6, 7, 8]
    sc = build_quality_scorecard(total_chapters=10, ledger_chapters=valid)
    assert sc["chapter_coverage_ratio"] == 0.8, "空账本必须被排除（8/10 而非 10/10）"
    assert sc["pass_coverage"] is False, "0.8 < 0.98 → 不得虚报通过"
    # 全部有效时才允许 1.0
    full = build_quality_scorecard(total_chapters=8, ledger_chapters=valid)
    assert full["chapter_coverage_ratio"] == 1.0 and full["pass_coverage"] is True
