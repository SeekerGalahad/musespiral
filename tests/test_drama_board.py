"""叙事分镜模型与首帧提示词确定性编译（Tier C C5，TierC-03 §一/§二）。

覆盖 03 §5.2 验收 #1/#2/#3（分镜模型与提示词编译）与 #7 的纯函数部分
（`pick_reference` 规则表）。零出网、零计费（纯 core 函数）；零源码字符串锚。
"""
from __future__ import annotations

import pytest

from musespiral.core.fiction.drama_board import (
    Board,
    BoardCharacter,
    BoardLocation,
    CastMember,
    CodexSnapshot,
    DialogueLine,
    DramaBoardError,
    Project,
    Shot,
    ShotRef,
    board_from_data,
    board_to_data,
    compile_keyframe_prompt,
    pick_reference,
    validate_board,
)

WS = "at least two lines of body text for span range.\n"


def _board(**overrides: object) -> Board:
    proj = Project(aspect_ratio="9:16", style_lock="cinematic still, muted colors", era_anchor="1980s Jiangnan")
    chars = (
        BoardCharacter(id="lin_wan", names=("林晚",), lock_words=("pale blue chunky knit wool sweater",),
                       sheet_refs=({"kind": "face", "material_id": "m_face"},)),
        BoardCharacter(id="chen_mo", names=("陈默",), lock_words=("grey wool coat",)),
    )
    locs = (
        BoardLocation(id="loc_room", name="小院", anchors=("red wooden table", "kerosene lamp"),
                      views=({"kind": "master", "material_id": "m_master"}, {"kind": "angle", "material_id": "m_angle"})),
    )
    shots = (
        Shot(id="SHOT-n1-001", scene="loc_room", source_span={"start": 0, "end": 10},
             shot_size="MS", angle="eye_level", start="林晚推门进来", action="她抬头", end="她看向门外",
             cast=(CastMember(id="lin_wan", expression="平静", position="左", body_facing="面向门", head_facing="向左"),),
             duration_s=3.0),
        Shot(id="SHOT-n1-002", scene="loc_room", source_span={"start": 10, "end": 20},
             shot_size="CU", angle="eye_level", start="林晚的脸", action="", end="",
             cast=(CastMember(id="lin_wan", expression="微笑", position="中"),), duration_s=2.0),
    )
    defaults: dict[str, object] = {"project": proj, "characters": chars, "locations": locs, "shots": shots}
    defaults.update(overrides)
    return Board(**defaults)  # type: ignore[arg-type]


def test_compile_is_byte_deterministic_and_pins_style_and_lock_words() -> None:
    """#1：同一输入编译两次逐字节一致；含 style_lock 与在场角色 lock_words 原字。"""
    board = _board()
    shot = board.shots[0]
    first = compile_keyframe_prompt(board, shot)
    second = compile_keyframe_prompt(board, shot)
    assert first == second
    assert "cinematic still, muted colors" in first
    assert "pale blue chunky knit wool sweater" in first  # 锁定词原字
    assert "9:16" in first and "medium shot" in first


def test_close_up_prompt_has_no_location_setup() -> None:
    """#1：CU 镜的提示词不含地点陈设描述。"""
    board = _board()
    prompt = compile_keyframe_prompt(board, board.shots[1])
    assert "kerosene lamp" not in prompt and "red wooden table" not in prompt


def test_prompt_has_no_dispatch_terms_and_orientation_phrase() -> None:
    """#2：不含调度术语；换朝向镜含左右顺序指示。"""
    board = _board()
    prompt = compile_keyframe_prompt(board, board.shots[0])
    for term in ("反打", "轴线", "越轴"):
        assert term not in prompt


def test_orientation_phrase_language() -> None:
    """#2：换朝向镜含「从左到右」（中文项目档案）。"""
    board = _board()
    from dataclasses import replace

    zh = replace(board, project=replace(board.project, prompt_language="zh"))
    prompt = compile_keyframe_prompt(zh, zh.shots[0])
    assert "从左到右" in prompt
    en = compile_keyframe_prompt(board, board.shots[0])
    assert "left to right" in en


def test_compile_rejects_dispatch_terms_in_free_text() -> None:
    """自由文本含调度术语 → 拒绝编译（确定性翻译不可枚举，拒绝优于杜撰）。"""
    board = _board()
    from dataclasses import replace

    bad = replace(board, shots=(replace(board.shots[0], start="这是一个反打镜头"), board.shots[1]))
    with pytest.raises(DramaBoardError):
        compile_keyframe_prompt(bad, bad.shots[0])


def test_validate_board_issue_codes() -> None:
    """#3：重复镜号 / 越界 span / 未锚定台词 / 缺失时长 / 未知 cast。"""
    board = _board()
    from dataclasses import replace

    codex = CodexSnapshot(entity_ids=frozenset({"lin_wan", "chen_mo"}), present=frozenset({"lin_wan", "chen_mo"}))
    # 重复镜号
    dup = replace(board, shots=(board.shots[0], replace(board.shots[1], id="SHOT-n1-001")))
    codes = {i.code for i in validate_board(dup, WS, codex)}
    assert "SHOT_DUP_ID" in codes
    # span 越界
    oob = replace(board, shots=(replace(board.shots[0], source_span={"start": 0, "end": 9999}),))
    assert "SHOT_SOURCE_SPAN_OUT_OF_RANGE" in {i.code for i in validate_board(oob, WS, codex)}
    # 未知 cast
    unknown = replace(board, shots=(replace(board.shots[0], cast=(CastMember(id="ghost"),)),))
    assert "SHOT_UNKNOWN_CAST" in {i.code for i in validate_board(unknown, WS, codex)}
    # 缺失时长
    nodur = replace(board, shots=(replace(board.shots[0], duration_s=0.0),))
    assert "SHOT_NO_DURATION" in {i.code for i in validate_board(nodur, WS, codex)}
    # 台词未锚定（非正文子串且未标 adaptation_added）→ warning
    offd = replace(board, shots=(replace(board.shots[0], dialogue=(DialogueLine(speaker="lin_wan", text="不存在的台词"),)),))
    issues = validate_board(offd, WS, codex)
    assert any(i.code == "SHOT_DIALOGUE_UNANCHORED" and i.severity == "warning" for i in issues)


def test_validate_board_location_anchor_warning() -> None:
    """LOCATION_ANCHOR_UNSEEN：anchors 未在任何已确认场景图中出现 → warning。"""
    board = _board()
    codex = CodexSnapshot(entity_ids=frozenset({"lin_wan"}), present=frozenset({"lin_wan"}))
    issues = validate_board(board, WS, codex, approved_scene_assets={"loc_room": frozenset()})
    assert any(i.code == "LOCATION_ANCHOR_UNSEEN" for i in issues)


def test_pick_reference_rules() -> None:
    """#7：CU→面面板；同机位 MS→上一镜首帧；反打→场景视角图；兜底→母图；只有全身板→降级 + MISSING_SHEET。"""
    board = _board()
    cu = board.shots[1]  # CU，主角有 face 板
    assert pick_reference(board, cu).ref.kind == "face"
    # 同机位同场景 + 上一镜已确认 → prev_frame
    ms = board.shots[0]
    dec = pick_reference(board, ms, prev_shot=ms, prev_approved=True)
    assert dec.ref.kind == "prev_frame"
    # 反打：同场景换机位 → location_view
    other_angle = replace_shot(ms, angle="high_angle")
    dec2 = pick_reference(board, other_angle, prev_shot=ms, prev_approved=False)
    assert dec2.ref.kind in ("location_view", "master_plate")
    # 只有全身板（无 face）→ 降级 + MISSING_SHEET
    sheet_only = _board(characters=(
        BoardCharacter(id="lin_wan", names=("林晚",), lock_words=(), sheet_refs=({"kind": "sheet", "material_id": "m_sheet"},)),
    ))
    dec3 = pick_reference(sheet_only, sheet_only.shots[1])
    assert dec3.ref.kind == "sheet" and any("MISSING_SHEET" in w for w in dec3.warnings)


def replace_shot(shot: Shot, **kw: object) -> Shot:
    from dataclasses import replace

    return replace(shot, **kw)  # type: ignore[arg-type]


def test_board_roundtrip() -> None:
    """board_to_data / board_from_data 往返保形（含 ref/media 缺省）。"""
    board = _board()
    back = board_from_data(board_to_data(board))
    assert len(back.shots) == 2 and back.shots[0].id == board.shots[0].id
    assert back.project.style_lock == board.project.style_lock
