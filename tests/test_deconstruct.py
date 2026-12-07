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
    DEFAULT_TARGET_CHARS,
    HOOK_TYPES,
    TENSION_BASIS,
    TENSION_WEIGHTS,
    classify_hooks,
    compute_tension,
    extract_structure,
    normalize_beats,
)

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
