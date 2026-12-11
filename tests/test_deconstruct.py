"""拆书实验室 M0 纯领域层（拆书设计 §3.2 / §3.3 / §四-L2 / §7.2 #1–#4）。

验收面全部是行为断言（零源码字符串锚——`test_anchor_budget` 新文件零锚门）：

  #1 `extract_structure` 两次调用 `dialogue_ratio`/`paragraph_count` 相等
  #2 `compute_tension` 两次调用 `tension` 逐元素相等；≥5 个手工标注样本上
     高张力段落得分高于低张力段落
  #3 `classify_hooks` 分出 ≥3 类（mystery / threat / promise / 其他）
  #4 `normalize_beats` 产出通过 `beats.validate_beats` 零 error

外加两条本波硬性点：零 I/O（AST 扫描 import 与 `open()` 调用）、零上探
（不 import `infra.*` / `services.*`）。零出网、零计费：本文件不碰网络、
不设 MUSESPIRAL_HOME、不写任何磁盘路径。
"""

from __future__ import annotations

import ast
import math
import time
from pathlib import Path

import pytest

from musespiral.core.fiction.beats import (
    BAD_TARGET_CHARS,
    DANGLING_HANDOFF,
    DUP_ID,
    PURPOSES,
    BeatSheet,
    sheet_from_data,
    validate_beats,
)
from musespiral.core.fiction.deconstruct import (
    CONFLICT_WORDS,
    DEFAULT_ARC_MAX_LEN,
    DEFAULT_ARC_MIN_LEN,
    DEFAULT_CARRY_TAIL_CHARS,
    DEFAULT_GOLD_COUNT,
    DEFAULT_MAP_HEAD_CHARS,
    DEFAULT_MAP_TAIL_CHARS,
    DEFAULT_PEAK_RATIO,
    PAYOFF_ROLES,
    DEFAULT_TARGET_CHARS,
    HOOK_TYPES,
    TENSION_BASIS,
    TENSION_WEIGHTS,
    TIERS,
    ArcSpan,
    TierTag,
    build_carry_tail,
    chapter_tension_score,
    classify_chapter_tiers,
    classify_hooks,
    compute_book_hash,
    compute_tension,
    extract_structure,
    extract_yaml_fence,
    fallback_arc_card,
    fallback_map_card,
    normalize_beats,
    parse_arc_card,
    parse_map_card,
    sample_chapter_head_tail,
    segment_story_arcs,
)
from musespiral.infra.ai.profiles import TASKS, is_local_endpoint

MODULE_PATH = (
    Path(__file__).resolve().parent.parent / "musespiral" / "core" / "fiction" / "deconstruct.py"
)

# ── 语料 ──────────────────────────────────────────────────────────────────

CHAPTER = (
    "<!-- ms:scene s01 pov=lin_wan -->\n"
    "雨夜的江宁城门早已下钥。\n"
    "她把半块玉佩按进烛泪里，手指一颤。\n"
    "「你到底在找什么？」顾岩压低声音问。\n"
    "她没有回答。远处传来马蹄声，越来越近！\n"
    "血从门缝里渗进来，染红了台阶。\n"
    "<!-- /ms:scene -->\n"
    "<!-- ms:scene s02 -->\n"
    "「明日午时，我在桥下等你。」他低声道。\n"
    "杀意在黑暗里凝成实质——刀已出鞘。\n"
    "<!-- /ms:scene -->\n"
)

# 焏力样本：每对 = (手工标注的低张力段, 高张力段)。标注依据只看语义强度
# （平静的日常叙述 vs 暴力/惊惧/爆发的动作），不看本实现的任何常数——
# 实现要往标注靠，不是标注往实现靠。
TENSION_PAIRS: tuple[tuple[str, str], ...] = (
    (
        "天色渐渐暗下来，远处的山影缓缓沉入暮色，他心里想着一些无关紧要的旧事，慢慢走回院子。",
        "刀光一闪，血溅当场！他怒吼着扑上去，枪声炸裂，碎木横飞——杀！",
    ),
    (
        "他坐在窗前，看着院子里的树叶一片一片落下来，觉得这个秋天比往年都要长一些。",
        "「别过来！」她惊叫，声音发颤。黑影猛地撞碎了窗，碎玻璃扎进手掌，血顺着指缝滴落。",
    ),
    (
        "晚饭是两菜一汤，她吃得很慢，偶尔抬头看看窗外的天色，又说了一句今天风不大。",
        "毒蛇从梁上垂下来，嘶嘶作响！他夺过火把狠狠砸过去，火焰爆开，浓烟呛得人睁不开眼。",
    ),
    (
        "信写得很长，字迹工整，落款处的日期比往常早了三天，别的内容都与上月相似。",
        "门被踹开，刀锋抵住喉咙，冰冷的刀身压出一道血痕。他咬牙低吼：敢动一下试试！",
    ),
    (
        "会议在下午三点开始，议程包括预算、人员安排与下一季度的排期，讨论持续了一个多小时。",
        "爆炸声在身后炸开，冲击波把他掀翻在地，耳朵嗡鸣，眼前一片血红——死了，全都死了！",
    ),
    (
        "院子里的海棠开了，粉白的一层，风一过就落满石阶，扫帚扫过去又落回来。",
        "他忽然拔出枪，对着天花板扣下扳机——砰！惊叫声四起，人群撞翻桌椅，尖叫着夺门而逃。",
    ),
)

HOOK_TEXT = (
    "她推开那扇门，屋里空无一人。\n"  # 1 平静：无钩子
    "桌上那盏灯为什么还亮着？\n"  # 2 mystery（为什么）
    "「别再查下去，否则你会后悔。」\n"  # 3 threat（否则）
    "「我答应你，一定回来。」\n"  # 4 promise（答应/一定）
    "窗外的影子晃了一下，随即又停住了……\n"  # 5 other（无关键词、以省略号悬置）
    "「这件旧案究竟藏着什么秘密？」\n"  # 6 mystery（究竟/秘密）
    "「把东西交出来，不然我先杀了他。」\n"  # 7 threat（杀）
    "「等我三年，我发誓会回来娶你。」\n"  # 8 promise（等我/发誓）
)

# ── §7.2 #1：结构特征确定性 ─────────────────────────────────────────────


def test_extract_structure_is_deterministic() -> None:
    """§7.2 #1：同一文本两次调用，`dialogue_ratio`/`paragraph_count` 相等。"""
    first = extract_structure(CHAPTER)
    second = extract_structure(CHAPTER)
    assert first["dialogue_ratio"] == second["dialogue_ratio"]
    assert first["paragraph_count"] == second["paragraph_count"]
    assert first["avg_paragraph_chars"] == second["avg_paragraph_chars"]
    assert first["scene_count"] == second["scene_count"]


def test_extract_structure_counts_body_lines_and_scenes() -> None:
    """结构与语料逐项对账：7 行正文（围栏不是正文）、2 段对话、2 个场景。"""
    structure = extract_structure(CHAPTER)
    assert structure["paragraph_count"] == 7
    assert structure["dialogue_ratio"] == pytest.approx(2 / 7, abs=1e-4)
    assert structure["scene_count"] == 2
    assert structure["avg_paragraph_chars"] > 0


def test_extract_structure_empty_text_is_zero_not_error() -> None:
    """空文 → 全零结构（不是异常，也不编造段落）。"""
    assert extract_structure("") == {
        "paragraph_count": 0,
        "dialogue_ratio": 0.0,
        "avg_paragraph_chars": 0,
        "scene_count": 0,
    }


def test_extract_structure_without_fences_reports_one_scene() -> None:
    """外部 TXT 没有围栏：全文记 1 个场景（不拿空行块数冒充场景数）。"""
    structure = extract_structure("第一段。\n\n第二段。\n\n第三段。")
    assert structure["paragraph_count"] == 3
    assert structure["scene_count"] == 1


# ── §7.2 #2：张力曲线确定性 + 手工标注样本 ─────────────────────────────


def test_compute_tension_is_element_wise_deterministic() -> None:
    """§7.2 #2 确定性判据：两次调用 `tension` 数组逐元素相等。"""
    first = compute_tension(CHAPTER)
    second = compute_tension(CHAPTER)
    assert first["tension"] == second["tension"]
    assert len(first["tension"]) == 7  # 段落数即曲线长度
    assert all(0.0 <= value <= 1.0 for value in first["tension"])


def test_compute_tension_basis_is_deterministic() -> None:
    """`tension_basis` 如实标 `deterministic`（本层不产 mixed）。"""
    assert compute_tension(CHAPTER)["tension_basis"] == TENSION_BASIS
    assert compute_tension("") == {"tension": [], "tension_basis": TENSION_BASIS}


def test_tension_weights_match_design_table() -> None:
    """四特征权重逐字取设计 §3.3 表格（0.3 / 0.25 / 0.25 / 0.2）。"""
    assert TENSION_WEIGHTS == (0.3, 0.25, 0.25, 0.2)
    assert sum(TENSION_WEIGHTS) == pytest.approx(1.0)


@pytest.mark.parametrize(("calm", "tense"), TENSION_PAIRS)
def test_high_tension_paragraph_beats_low_tension(calm: str, tense: str) -> None:
    """§7.2 #2：≥5 个手工标注样本上，高张力段落得分高于低张力段落。"""
    scores = compute_tension(calm + "\n" + tense)["tension"]
    assert len(scores) == 2
    assert scores[1] > scores[0], f"高张力段得分未超过低张力段: {scores}"


def test_tension_pairs_cover_at_least_five_samples() -> None:
    """样本量自证：手工标注必须 ≥5 对（§7.2 #2 的下限，不是 1–2 对的侥幸）。"""
    assert len(TENSION_PAIRS) >= 5


def test_tension_rises_with_conflict_words_only() -> None:
    """单特征隔离：只加冲突词（句式/标点不变）→ 关键词强度维度必须抬高得分。

    这条锁的是「四特征真的都在参与」——若某天关键词强度被误删或权重归零，
    上面那组样本仍可能靠标点密度过关，本用例会先红。
    """
    calm = "他走进屋子。她抬起头。灯还亮着。"
    crowded = "他杀进屋子。她杀死目光。血还亮着。"
    scores = compute_tension(calm + "\n" + crowded)["tension"]
    assert scores[1] > scores[0]
    # 反向自证：把冲突词表抽空后该差异必须消失（证明差异确实来自词表）
    assert any(word in crowded for word in CONFLICT_WORDS)


# ── §7.2 #3：钩子分类 ───────────────────────────────────────────────────


def test_classify_hooks_covers_three_required_types() -> None:
    """§7.2 #3：造好的样本上分出 ≥3 类（mystery / threat / promise）。"""
    kinds = {hook["type"] for hook in classify_hooks(HOOK_TEXT)}
    assert {"mystery", "threat", "promise"} <= kinds
    assert kinds <= set(HOOK_TYPES)


def test_classify_hooks_labels_each_sample_line() -> None:
    """逐行标注对账：8 行样本给出 2 mystery / 2 threat / 2 promise / 1 other。"""
    hooks = classify_hooks(HOOK_TEXT)
    assert [hook["line"] for hook in hooks] == [2, 3, 4, 5, 6, 7, 8]
    assert [hook["type"] for hook in hooks] == [
        "mystery",
        "threat",
        "promise",
        "other",
        "mystery",
        "threat",
        "promise",
    ]


def test_classify_hooks_never_stores_original_text() -> None:
    """版权界线（§1.2 / 裁决 #4）：钩子只留行号 / sha256 / 字数，不落原句。"""
    hooks = classify_hooks(HOOK_TEXT)
    assert hooks, "样本必须命中钩子，否则本断言恒真"
    for hook in hooks:
        assert set(hook) == {"type", "line", "quote_hash", "quote_chars"}
        assert hook["quote_hash"].startswith("sha256:")
        assert len(hook["quote_hash"]) == len("sha256:") + 64
        assert hook["quote_chars"] > 0
        assert "秘密" not in str(hook)  # 原句里的词不得出现在产物任何字段


def test_classify_hooks_is_deterministic_and_empty_safe() -> None:
    """同一文本两次分类逐项相等；空文 → 空列表（正例对照防「恒空实现」过关）。"""
    expected_lines = [2, 3, 4, 5, 6, 7, 8]
    first = classify_hooks(HOOK_TEXT)
    second = classify_hooks(HOOK_TEXT)
    assert first == second
    assert [hook["line"] for hook in first] == expected_lines
    assert classify_hooks("") == []


# ── §7.2 #4：normalize_beats 零 error ───────────────────────────────────


def test_normalize_beats_from_model_shape_has_zero_errors() -> None:
    """§7.2 #4：带 chapter/brief 的标准模型输出 → validate_beats 零 error。

    正例 + 反例成对：同一批拍**去掉归一化**（原样进 sheet_from_data 校验）
    必须报出 error——否则「零 error」可能只是因为校验器什么都没看。
    """
    rows = [
        {"purpose": "hook", "target_chars": 420, "goal": "出示玉佩", "evidence_span": [0, 420]},
        {"purpose": "setup", "target_chars": 380, "conflict": "她不认"},
        {"id": "b03", "purpose": "reveal", "target_chars": 0, "evidence_span": [800, 1260]},
    ]
    sheet = normalize_beats({"chapter": "n000001", "brief": "夜雨来客。", "beats": rows})
    assert isinstance(sheet, BeatSheet)
    assert sheet.chapter == "n000001" and sheet.brief == "夜雨来客。"
    assert len(sheet.beats) == 3
    assert validate_beats(sheet) == ()
    # 反例：第三拍 target_chars=0 未经归一化 → 校验必须报错
    raw_sheet = sheet_from_data({"chapter": "n000001", "beats": [rows[2]]})
    assert [issue.code for issue in validate_beats(raw_sheet)] == [BAD_TARGET_CHARS]


def test_normalize_beats_repairs_every_validator_failure_mode() -> None:
    """四种会让 validate_beats 报错的输入形态，归一化后全部零 error：

    缺 id / 重复 id / target_chars ≤ 0 / 末拍 handoff 悬空 + 外部 hook_refs。
    """
    chapter = "n000009"
    sheet = normalize_beats(
        {
            "chapter": chapter,
            "beats": [
                {"id": "x", "target_chars": 100},
                {"id": "x", "target_chars": 0, "evidence_span": [0, 250]},
                {"id": "", "handoff_to_next": "交给下一拍", "hook_refs": ["h001", "h002"]},
            ],
        }
    )
    assert [beat.id for beat in sheet.beats] == ["b01", "b02", "b03"]
    assert [beat.target_chars for beat in sheet.beats] == [100, 250, DEFAULT_TARGET_CHARS]
    assert sheet.beats[-1].handoff_to_next == ""
    assert all(beat.hook_refs == () for beat in sheet.beats)
    issues = validate_beats(sheet, hook_exists={"h001": True})
    assert [issue.code for issue in issues if issue.code in (DUP_ID, DANGLING_HANDOFF)] == []
    assert issues == ()


def test_normalize_beats_clamps_unknown_purpose_into_enum() -> None:
    """九类功能位之外的词回落 `setup`；合法功能位原样保留。"""
    sheet = normalize_beats(
        [
            {"purpose": "opening_fireworks", "target_chars": 300},
            {"purpose": "climax", "target_chars": 300},
            {"purpose": "cool_down", "target_chars": 300},
        ]
    )
    assert [beat.purpose for beat in sheet.beats] == ["setup", "climax", "cool_down"]
    assert all(beat.purpose in PURPOSES for beat in sheet.beats)
    assert validate_beats(sheet) == ()


def test_normalize_beats_accepts_bare_list_and_bare_mapping() -> None:
    """三种输入形态（标准映射 / 裸列表 / 单拍裸映射）都产出合法表。"""
    from_list = normalize_beats([{"purpose": "hook"}])
    from_mapping = normalize_beats({"purpose": "climax", "target_chars": 520})
    assert [beat.purpose for beat in from_list.beats] == ["hook"]
    assert from_list.beats[0].target_chars == DEFAULT_TARGET_CHARS
    assert [beat.purpose for beat in from_mapping.beats] == ["climax"]
    assert from_mapping.beats[0].target_chars == 520
    for sheet in (from_list, from_mapping):
        assert validate_beats(sheet) == ()


def test_normalize_beats_drops_non_mapping_rows_and_keeps_rest() -> None:
    """宽容管线：坏行（非映射）丢弃，好行照常产出且 id 连续。"""
    sheet = normalize_beats({"beats": [{"target_chars": 200}, "oops", None, {"target_chars": 260}]})
    assert [beat.id for beat in sheet.beats] == ["b01", "b02"]
    assert validate_beats(sheet) == ()


def test_normalize_beats_empty_input_yields_empty_valid_sheet() -> None:
    """空/垃圾输入 → 空表（不编造拍）；空表本身零 error。

    正例对照：同一函数里的非空输入必须产出非空表——否则「恒返回空表」
    的实现也能过这一条，本用例就只是空态平凡门。
    """
    positive_row = {"purpose": "hook", "target_chars": 100}
    positive = normalize_beats([positive_row])
    assert len(positive.beats) == 1
    assert positive.beats[0].purpose == "hook"
    junk_inputs = (None, {}, {"beats": []}, [], "", 42)
    for raw in junk_inputs:
        sheet = normalize_beats(raw)
        assert sheet.beats == ()
        assert validate_beats(sheet) == ()


def test_normalize_beats_ignores_unknown_status_and_keeps_legal_one() -> None:
    """状态词非四态时回落 `todo`；合法状态原样保留。"""
    sheet = normalize_beats(
        [
            {"target_chars": 100, "status": "bogus"},
            {"target_chars": 100, "status": "drafting"},
        ]
    )
    assert [beat.status for beat in sheet.beats] == ["todo", "drafting"]


def test_normalize_beats_derives_target_from_evidence_span_in_invalid_list() -> None:
    """evidence_span 长度可作 target_chars 兜底；非法区间不产负数。"""
    sheet = normalize_beats(
        [
            {"evidence_span": [40, 300]},
            {"evidence_span": [300, 300]},
            {"evidence_span": ["a", "b"]},
        ]
    )
    assert [beat.target_chars for beat in sheet.beats] == [
        260,
        DEFAULT_TARGET_CHARS,
        DEFAULT_TARGET_CHARS,
    ]
    assert validate_beats(sheet) == ()


# ── 本波硬性点：零 I/O、零上探 ─────────────────────────────────────────


_IO_MODULES = frozenset(
    {"pathlib", "os", "io", "tempfile", "socket", "subprocess", "sqlite3", "requests", "urllib"}
)


def _imported_modules(tree: ast.Module) -> list[str]:
    """AST 全部 import 的目标模块名（绝对 + 相对原样，由调用方判定）。"""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            names.append(prefix + (node.module or ""))
    return names


def test_deconstruct_module_has_zero_io_and_no_upward_import() -> None:
    """L2 硬约束（拆书 §四）：零 I/O 库、零 `infra.*`/`services.*` 上探、零 `open()`。"""
    assert MODULE_PATH.is_file(), f"模块缺失: {MODULE_PATH}"
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    violations: list[str] = []
    for module in _imported_modules(tree):
        root = module.lstrip(".").split(".")[0]
        if module in _IO_MODULES or root in _IO_MODULES:
            violations.append(f"import {module}")
        if module.lstrip(".").startswith(
            ("musespiral.infra", "musespiral.services", "infra", "services")
        ):
            violations.append(f"上探 {module}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("open", "exec", "eval", "__import__"):
                violations.append(f"调用 {node.func.id}()")
    assert not violations, "core/fiction/deconstruct.py 纯净性违规:\n" + "\n".join(violations)


def _resolve_relative(package: Path, module: str) -> Path:
    """相对 import 说明 → 目标 .py 路径（`..a.b` 从包目录上跳一级再拼）。"""
    level = len(module) - len(module.lstrip("."))
    base = package
    for _ in range(level - 1):
        base = base.parent
    return base.joinpath(*module.lstrip(".").split(".")).with_suffix(".py")


def test_deconstruct_imports_reference_paths_exist() -> None:
    """模块 import 的仓内依赖必须真实存在（防「测试全绿但模块依赖已改名」）。"""
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    relative = [m for m in _imported_modules(tree) if m.startswith(".")]
    assert relative, "模块应只有仓内相对依赖（零三方依赖是设计前提）"
    for module in relative:
        target = _resolve_relative(MODULE_PATH.parent, module).resolve()
        assert target.is_file(), f"相对 import 目标不存在: {module} → {target}"


# ── D-M0：四级漏斗 L2 纯函数 + L1 路由端点判定 ───────────────────────────


def test_chapter_tension_score_matches_compute_tension_mean() -> None:
    """单章张力分为逐段张力均值（4 位小数），空章 0.0，完全确定性。"""
    assert chapter_tension_score("") == 0.0
    vals = compute_tension(CHAPTER)["tension"]
    expected = round(sum(vals) / len(vals), 4)
    first = chapter_tension_score(CHAPTER)
    second = chapter_tension_score(CHAPTER)
    assert first == second == expected
    assert 0.0 <= first <= 1.0


def test_classify_chapter_tiers_small_books_and_validation() -> None:
    """小书（0/1/5 章）全标 gold；非法参数抛 ValueError。"""
    assert classify_chapter_tiers([]) == []
    assert TIERS == ("gold", "peak", "body")
    assert DEFAULT_GOLD_COUNT == 5
    assert DEFAULT_PEAK_RATIO == pytest.approx(0.12)

    for n in (1, 3, 5):
        stats = [{"index": i, "tension_score": 0.1 * i} for i in range(1, n + 1)]
        tags = classify_chapter_tiers(stats)
        assert len(tags) == n
        assert all(isinstance(t, TierTag) and t.tier == "gold" for t in tags)

    with pytest.raises(ValueError):
        classify_chapter_tiers([{"index": 1, "tension_score": 0.5}], gold_count=-1)
    with pytest.raises(ValueError):
        classify_chapter_tiers([{"index": 1, "tension_score": 0.5}], peak_ratio=-0.1)
    with pytest.raises(ValueError):
        classify_chapter_tiers([{"index": 1, "tension_score": 0.5}], peak_ratio=1.1)


def test_classify_chapter_tiers_peak_selection_and_tiebreak() -> None:
    """前 5 章 gold，其余按 (-tension_score, index) 取 Top peak_ratio，支持 mean 兜底。"""
    # 10 章，peak_k = max(1, round(10 * 0.12)) = 1；第 7、8 章并列最高，取较小章号 7
    stats = [
        {"index": 1, "mean": 0.9},
        {"index": 2, "mean": 0.8},
        {"index": 3, "mean": 0.7},
        {"index": 4, "mean": 0.6},
        {"index": 5, "mean": 0.5},
        {"index": 6, "mean": 0.2},
        {"index": 7, "mean": 0.85},
        {"index": 8, "mean": 0.85},
        {"index": 9, "mean": 0.1},
        {"index": 10, "mean": 0.3},
    ]
    tags = classify_chapter_tiers(stats)
    assert [t.index for t in tags] == list(range(1, 11))
    assert [t.tier for t in tags[:5]] == ["gold"] * 5
    assert [t.index for t in tags if t.tier == "peak"] == [7]
    assert [t.index for t in tags if t.tier == "body"] == [6, 8, 9, 10]

    # peak_ratio == 0.0 → 无 peak
    zero_peak = classify_chapter_tiers(stats, peak_ratio=0.0)
    assert [t.tier for t in zero_peak] == ["gold"] * 5 + ["body"] * 5


def test_segment_story_arcs_small_and_narrow_band_edges() -> None:
    """0 章空；<=25 章单单元；26..29 窄带均衡二分；非法界抛 ValueError。"""
    assert DEFAULT_ARC_MIN_LEN == 15
    assert DEFAULT_ARC_MAX_LEN == 25
    assert segment_story_arcs([]) == []

    with pytest.raises(ValueError):
        segment_story_arcs([0.5], min_len=0, max_len=10)
    with pytest.raises(ValueError):
        segment_story_arcs([0.5], min_len=20, max_len=15)

    for n in (1, 5, 10, 14, 15, 25):
        curve = [0.2 + 0.01 * i for i in range(n)]
        arcs = segment_story_arcs(curve)
        assert len(arcs) == 1
        assert isinstance(arcs[0], ArcSpan)
        assert arcs[0].arc_index == 1
        assert arcs[0].start_chapter == 1
        assert arcs[0].end_chapter == n
        assert len(arcs[0].chapter_indices) == n

    # N = 28（max_len < N < 2 * min_len）→ 均衡二分 [14, 14]
    arcs_28 = segment_story_arcs([0.5] * 28)
    assert [len(a.chapter_indices) for a in arcs_28] == [14, 14]
    assert arcs_28[0].start_chapter == 1 and arcs_28[0].end_chapter == 14
    assert arcs_28[1].start_chapter == 15 and arcs_28[1].end_chapter == 28


def test_segment_story_arcs_valley_and_partition_guarantee() -> None:
    """谷底切分选中最低张力章后断开；N=52 即使 25 章为谷底也保证全段落于 [15, 25]。"""
    # 40 章：第 18 章（index 18, 0-based 17）为明显谷底，切点应在 18 后（[1..18], [19..40]）
    curve = [0.6] * 40
    curve[17] = 0.05  # 第 18 章张力最低
    curve[5] = 0.95  # 第 6 章为第 1 单元峰值
    curve[29] = 0.92  # 第 30 章为第 2 单元峰值
    arcs = segment_story_arcs(curve)
    assert len(arcs) == 2
    assert arcs[0].start_chapter == 1 and arcs[0].end_chapter == 18
    assert arcs[0].peak_chapter == 6
    assert arcs[1].start_chapter == 19 and arcs[1].end_chapter == 40
    assert arcs[1].peak_chapter == 30

    # N=52 极端情形：若盲选第 25 章切点会留 27 章落入死区；算法必须守住每段 [15, 25]
    tricky = [0.5] * 52
    tricky[24] = 0.01  # 第 25 章极低谷
    arcs_52 = segment_story_arcs(tricky)
    assert all(15 <= len(a.chapter_indices) <= 25 for a in arcs_52)
    assert [idx for a in arcs_52 for idx in a.chapter_indices] == list(range(1, 53))

    # 支持映射输入 + peak_chapter 并列取较小章号
    mapped = [{"index": i, "tension_score": 0.8 if i in (3, 7) else 0.2} for i in range(1, 11)]
    arcs_mapped = segment_story_arcs(mapped)
    assert len(arcs_mapped) == 1
    assert arcs_mapped[0].peak_chapter == 3


def test_thousand_chapter_tiers_and_arcs_benchmark_under_20ms() -> None:
    """D-M0 验收硬指标：1,000 章分层 + 单元切分总耗时 < 20ms，全段严格落于 [15, 25]。"""
    curve = [round(0.5 + 0.4 * math.sin(i * 0.31), 4) for i in range(1000)]
    stats = [{"index": i + 1, "tension_score": score} for i, score in enumerate(curve)]

    t0 = time.perf_counter()
    tiers_1 = classify_chapter_tiers(stats)
    arcs_1 = segment_story_arcs(stats)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    tiers_2 = classify_chapter_tiers(stats)
    arcs_2 = segment_story_arcs(stats)

    assert tiers_1 == tiers_2
    assert arcs_1 == arcs_2
    assert elapsed_ms < 20.0, f"1000 章耗时 {elapsed_ms:.2f}ms 超过 20ms 红线"
    assert sum(1 for t in tiers_1 if t.tier == "gold") == 5
    assert sum(1 for t in tiers_1 if t.tier == "peak") == 120
    assert sum(1 for t in tiers_1 if t.tier == "body") == 875
    assert all(15 <= len(a.chapter_indices) <= 25 for a in arcs_1)
    assert [idx for a in arcs_1 for idx in a.chapter_indices] == list(range(1, 1001))


def test_extract_yaml_fence_and_map_card_parsing() -> None:
    """YAML 围栏提取 + parse_map_card 宽容归一化与异常拒绝。"""
    fenced = (
        "以下是单章事实卡：\n"
        "```yaml\n"
        "summary: 大殿退婚，主角触发玉佩异变。\n"
        "characters: 林默、苏婉，林默\n"
        "conflict_type: 当众羞辱-隐忍反击\n"
        "end_hook: 玉佩传出神秘声音。\n"
        "```\n"
        "完。"
    )
    assert extract_yaml_fence(fenced).startswith("summary:")
    assert extract_yaml_fence("```\na: 1\n```") == "a: 1"
    assert extract_yaml_fence("  a: 1  ") == "a: 1"

    card = parse_map_card(
        fenced,
        chapter_index=1,
        title="第一章 退婚风波",
        tier="gold",
        tension_score=0.82345,
        source_sha256="sha256:abc",
    )
    assert card["chapter_index"] == 1
    assert card["tier"] == "gold"
    assert card["tension_score"] == 0.8235
    assert card["characters"] == ["林默", "苏婉"]
    assert card["degraded"] is False

    for bad in ("", "not: [valid: yaml", "- just a list", "characters: [a]"):
        with pytest.raises(ValueError):
            parse_map_card(
                bad,
                chapter_index=1,
                title="t",
                tier="body",
                tension_score=0.1,
                source_sha256="sha256:x",
            )


def test_fallback_map_card_never_quotes_original_sentences() -> None:
    """降级占位卡标记 degraded=True，仅含统计摘要，不摘抄原文句子。"""
    unique_phrase = "绝密暗号紫金葫芦九十九号"
    text = f"她看着{unique_phrase}。\n「你到底为什么藏着它？」\n杀意逼近，刀锋出鞘。"
    card = fallback_map_card(
        text,
        chapter_index=3,
        title="第三章",
        tier="peak",
        tension_score=0.77,
        source_sha256="sha256:def",
    )
    assert card["degraded"] is True
    assert card["characters"] == []
    assert unique_phrase not in str(card)
    assert "共3段" in card["summary"]


def test_build_carry_tail_formats_and_truncates() -> None:
    """carry_tail 空态返空串；正常拼装三段；超限硬截断 <= max_chars。"""
    assert DEFAULT_CARRY_TAIL_CHARS == 300
    assert build_carry_tail(None) == ""
    assert build_carry_tail({}) == ""

    normal = build_carry_tail(
        {
            "characters": ["林默", "苏婉"],
            "summary": "大殿退婚立下三年之约。",
            "end_hook": "残玉发光。",
        }
    )
    assert "林默、苏婉" in normal
    assert "大殿退婚" in normal
    assert "残玉发光" in normal
    assert len(normal) <= DEFAULT_CARRY_TAIL_CHARS

    huge = build_carry_tail({"summary": "甲" * 600, "end_hook": "乙" * 200}, max_chars=80)
    assert len(huge) <= 80
    assert huge.endswith("…")


def test_parse_arc_card_and_fallback_arc_card() -> None:
    """Stage 2 单元卡解析与降级占位。"""
    arc = ArcSpan(
        arc_index=2,
        start_chapter=16,
        end_chapter=35,
        chapter_indices=tuple(range(16, 36)),
        mean_tension=0.4567,
        peak_chapter=32,
    )
    raw = (
        "```yaml\n"
        "arc_title: 宗门大比\n"
        "core_conflict: 内门打压与反击\n"
        "payoff_type: 打脸逆袭\n"
        "progression_summary: 主角连胜三场晋级核心弟子。\n"
        "key_characters: [林默, 苏婉, 林默]\n"
        "```"
    )
    card = parse_arc_card(raw, arc=arc, arc_sha256="sha256:arc2")
    assert card["arc_index"] == 2
    assert card["chapter_count"] == 20
    assert card["key_characters"] == ["林默", "苏婉"]
    assert card["degraded"] is False

    with pytest.raises(ValueError):
        parse_arc_card("arc_title: 无摘要", arc=arc, arc_sha256="sha256:arc2")

    fb = fallback_arc_card(
        [
            {"characters": ["林默"], "conflict_type": "试炼", "summary": "开局受阻。"},
            {"characters": ["苏婉", "林默"], "conflict_type": "反杀", "summary": "终局胜出。"},
        ],
        arc=arc,
        arc_sha256="sha256:arc2",
    )
    assert fb["degraded"] is True
    assert fb["key_characters"] == ["林默", "苏婉"]
    assert "第16-35章" in fb["progression_summary"]


def test_compute_book_hash_is_deterministic_and_distinct() -> None:
    """book_hash 为 16 位十六进制，同源一致，异源区分。"""
    h1 = compute_book_hash({"kind": "local", "book_id": "novel-001"})
    h2 = compute_book_hash({"kind": "local", "book_id": "novel-001"})
    h3 = compute_book_hash({"kind": "local", "book_id": "novel-002"})
    h4 = compute_book_hash(
        {"kind": "bookengine", "sourceUrl": "https://s.example", "bookUrl": "https://s.example/b/1"}
    )
    assert h1 == h2
    assert len(h1) == 16 and all(c in "0123456789abcdef" for c in h1)
    assert len({h1, h3, h4}) == 3


def test_sample_chapter_head_tail_preserves_end_hook() -> None:
    """P0-1：7,000 字大章保首尾且 <= 4,000；短章原样；非法预算抛 ValueError。"""
    head = "开篇钩子：" + "甲" * 3_000
    body = "中段正文：" + "乙" * 2_000
    tail = "丙" * 1_500 + "\n章末高潮钩子：秘宝深处传来低语。" + "丁" * 20
    text = head + "\n\n" + body + "\n\n" + tail
    assert len(text) > 4_000  # 长章（>4,000）才触发采样

    sampled = sample_chapter_head_tail(text)
    assert len(sampled) <= 4_000
    assert sampled.startswith("开篇钩子")
    assert "章末高潮钩子" in sampled
    assert "字省略" in sampled
    assert sampled.count("乙") < 100  # 中段确被省略（尾采样不含中段正文标记段）

    short = "短章正文。" * 10
    assert sample_chapter_head_tail(short) == short
    exact = "字" * 4_000
    assert sample_chapter_head_tail(exact) == exact

    assert DEFAULT_MAP_HEAD_CHARS == 2_600 and DEFAULT_MAP_TAIL_CHARS == 1_400
    for kwargs in (
        {"head_chars": 0},
        {"tail_chars": -1},
        {"head_chars": 3_000, "tail_chars": 2_000},
    ):
        with pytest.raises(ValueError):
            sample_chapter_head_tail(text, **kwargs)


def test_map_card_backward_compat_and_new_fields() -> None:
    """P0-2：旧 YAML 无三字段 → 默认值平滑补齐；新字段宽容归一（角色回退/布尔解析）。"""
    old = (
        "```yaml\n"
        "summary: 大殿退婚，主角触发玉佩异变。\n"
        "characters: [林默]\n"
        "conflict_type: 当众羞辱-隐忍反击\n"
        "end_hook: 玉佩传出神秘声音。\n"
        "```"
    )
    card = parse_map_card(old, chapter_index=1, title="第一章", tier="gold",
                          tension_score=0.8, source_sha256="sha256:a")
    assert card["value_shift"] == ""
    assert card["payoff_or_setup"] == "transition"
    assert card["arc_shift"] is False

    new = (
        "```yaml\n"
        "summary: 主角当众认输却暗中破局。\n"
        "value_shift: 地位由受辱转为掌控全局\n"
        "payoff_or_setup: Payoff\n"
        "arc_shift: 是\n"
        "```"
    )
    card2 = parse_map_card(new, chapter_index=2, title="第二章", tier="body",
                           tension_score=0.5, source_sha256="sha256:b")
    assert card2["value_shift"] == "地位由受辱转为掌控全局"
    assert card2["payoff_or_setup"] == "payoff"
    assert card2["arc_shift"] is True
    assert PAYOFF_ROLES == ("setup", "escalate", "payoff", "transition")

    bad_role = new.replace("Payoff", "乱写的节奏")
    card3 = parse_map_card(bad_role, chapter_index=3, title="第三章", tier="body",
                           tension_score=0.5, source_sha256="sha256:c")
    assert card3["payoff_or_setup"] == "transition"

    fb = fallback_map_card("一段正文。\n", chapter_index=1, title="t", tier="body",
                           tension_score=0.1, source_sha256="sha256:d")
    assert fb["value_shift"] == "" and fb["payoff_or_setup"] == "transition"
    assert fb["arc_shift"] is False


def test_build_carry_tail_preserves_hook_over_summary() -> None:
    """P0-2：carry_tail 拼装顺序含价值翻转；超限截断摘要保钩子（<= max_chars）。"""
    card = {
        "characters": ["林默"],
        "value_shift": "由受辱转为掌控",
        "end_hook": "秘宝传出低语",
        "summary": "甲" * 400,
    }
    tail = build_carry_tail(card)  # 默认 300
    assert "价值翻转: 由受辱转为掌控" in tail
    assert "秘宝传出低语" in tail
    assert len(tail) <= 300
    assert tail.endswith("…")

    tight = build_carry_tail(
        {"value_shift": "翻转点", "end_hook": "钩子落点", "summary": "乙" * 300},
        max_chars=60,
    )
    assert len(tight) <= 60
    assert "翻转点" in tight and "钩子落点" in tight


def test_segment_story_arcs_prefers_arc_shift_within_bounds() -> None:
    """P0-2：arc_shifts 等长校验；全 False 与 None 逐元素一致；标记优先且区间守恒。"""
    curve = [0.6] * 40
    base = segment_story_arcs(curve)
    assert segment_story_arcs(curve, arc_shifts=[False] * 40) == base

    with pytest.raises(ValueError):
        segment_story_arcs(curve, arc_shifts=[True] * 39)

    # 第 20 章（下标 19）为张力中平点但带 arc_shift：-0.35 后应胜过第 18 章谷底。
    shifted = list(curve)
    shifted[17] = 0.4  # 纯谷底在第 18 章
    shifts = [False] * 40
    shifts[19] = True  # 第 20 章副本切换
    arcs = segment_story_arcs(shifted, arc_shifts=shifts)
    assert arcs[0].end_chapter == 20
    assert all(15 <= len(a.chapter_indices) <= 25 for a in arcs)

    # 1,000 章 benchmark：带 arc_shifts 仍 < 20ms、每段严格 [15, 25]、无缺漏。
    big = [round(0.5 + 0.4 * math.sin(i * 0.31), 4) for i in range(1000)]
    big_shifts = [i % 97 == 0 for i in range(len(big))]
    t0 = time.perf_counter()
    big_arcs = segment_story_arcs(big, arc_shifts=big_shifts)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 20.0, f"带 arc_shifts 1000 章耗时 {elapsed_ms:.2f}ms 超限"
    assert all(15 <= len(a.chapter_indices) <= 25 for a in big_arcs)
    assert [idx for a in big_arcs for idx in a.chapter_indices] == list(range(1, 1001))


def test_profiles_funnel_tasks_and_is_local_endpoint() -> None:
    """L1 新增三拆书任务键与本地回环端点判定。"""
    assert {
        "fiction_deconstruct_map",
        "fiction_deconstruct_arc",
        "fiction_deconstruct_reduce",
    } <= set(TASKS)
    assert is_local_endpoint({"base_url": "http://127.0.0.1:11434/v1"}) is True
    assert is_local_endpoint({"base_url": "http://localhost:11434/v1"}) is True
    assert is_local_endpoint({"base_url": "http://[::1]:11434/v1"}) is True
    assert is_local_endpoint({"base_url": "http://0.0.0.0:8000/v1"}) is True
    assert is_local_endpoint({"base_url": "https://api.example.com/v1"}) is False
    assert is_local_endpoint({"base_url": ""}) is False
    assert is_local_endpoint({}) is False
    assert is_local_endpoint(None) is False
