"""叙事分镜数据模型与首帧提示词确定性编译（Tier C C5，TierC-03 §一/§二）。

**与讲解视频分镜的边界（03 §1.1）**：`core/video/storyboard.py` 吃文章按
H2 切节、产物是讲解视频卡片；本模块吃一章**已定稿**小说、产物是叙事镜头表
+ 首帧提示词 + 关键帧。两者命名空间分开（`core.fiction` vs `core.video`），
`render_srt` / `parse_srt` 由本模块的导出侧直接调用既有实现（不复制）。

**确定性编译（03 §1.3）**：LLM 只写镜头的自由文本（起点 / 动作 / 终点 /
神态）；画风、锁定词、光线、排除项由 `compile_keyframe_prompt` 按五段固定
顺序拼入——同一份 `storyboard.json` 编译两次逐字节一致。生图模型看不懂的
调度术语一律不出现（进提示词的字段是结构化枚举或已校验的画面事实）。

零 I/O、零网络、零三方依赖（架构门规则 3 的域层纪律；不 import core.fiction
以外的任何东西，唯一跨包依赖是 core.tree.model 的 Issue/NodeMeta 形状）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..tree.model import Issue

__all__ = [
    "ANGLES",
    "ASPECT_RATIOS",
    "Board",
    "BoardCharacter",
    "BoardLocation",
    "CastMember",
    "CodexSnapshot",
    "DialogueLine",
    "DramaBoardError",
    "RefDecision",
    "SHOT_SIZES",
    "Shot",
    "ShotRef",
    "TERM_BLACKLIST",
    "board_from_data",
    "board_to_data",
    "compile_keyframe_prompt",
    "pick_reference",
    "validate_board",
]

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"

ASPECT_RATIOS: tuple[str, ...] = ("9:16", "16:9")
DEFAULT_ASPECT_RATIO = "9:16"

# 景别（03 §1.2）：英文查表用；EWS…ECU 由小到大取景范围
SHOT_SIZES: tuple[str, ...] = ("EWS", "WS", "FS", "MS", "MCU", "CU", "ECU")
# 近景特写三档（03 §2.3：面面板优先；特写不带房间描述）
CLOSE_SHOTS: frozenset[str] = frozenset({"CU", "ECU", "MCU"})
_SHOT_SIZE_EN = {
    "EWS": "extreme wide shot",
    "WS": "wide shot",
    "FS": "full shot",
    "MS": "medium shot",
    "MCU": "medium close-up",
    "CU": "close-up",
    "ECU": "extreme close-up",
}

ANGLES: tuple[str, ...] = ("eye_level", "low_angle", "high_angle", "dutch")
_R_ANGLE_EN = {
    "low_angle": "slight low angle",
    "high_angle": "slight high angle",
    "dutch": "canted angle",
    "eye_level": "eye level",
}

# 参考图用途分类（03 §1.2 ref.kind）
REF_KINDS: tuple[str, ...] = ("face", "sheet", "prev_frame", "location_view", "master_plate")
REF_FACE = "face"
REF_SHEET = "sheet"
REF_PREV = "prev_frame"
REF_LOCVIEW = "location_view"
REF_MASTER = "master_plate"

# 镜头媒体状态机（03 §1.2；重抽是动作不是状态——回到 pending_review）
MEDIA_STATUSES: tuple[str, ...] = ("empty", "pending_review", "approved", "skipped", "failed")

# 台词模式（03 §1.2）
DIALOGUE_MODES: tuple[str, ...] = ("on", "VO", "OS")

# 调度术语黑名单（03 §1.3 硬规则 1）：生图模型看不懂，一律不得进提示词。
# 自由文本字段命中即拒绝编译（见 compile_keyframe_prompt）——确定性翻译
# 不可枚举，杜撰翻译比拒绝更危险。
TERM_BLACKLIST: tuple[str, ...] = ("反打", "轴线", "越轴", "推轨", "拉轨", "摇镜")


class DramaBoardError(ValueError):
    """分镜数据形状非法 / 编译前置不满足（可读中文）。"""


# ---- 数据模型（03 §1.2）----


@dataclass(frozen=True)
class CastMember:
    """在场角色：身体朝向与转头方向分开写（Toonflow 连戏核对，03 §6）。"""

    id: str
    expression: str = ""
    position: str = "中"  # 左 | 中 | 右
    body_facing: str = ""
    head_facing: str = ""


@dataclass(frozen=True)
class DialogueLine:
    """镜头内台词：`text` 默认必须是正文逐字子串（非子串须标 adaptation_added）。"""

    speaker: str = ""
    text: str = ""
    mode: str = "on"


@dataclass(frozen=True)
class ShotRef:
    """参考图选取结果（03 §1.2 / §2.3）。"""

    kind: str
    entity: str = ""


@dataclass(frozen=True)
class Shot:
    """一个叙事镜头。`keyframe_prompt` 是派生字段（compile 生成，不入 LLM 输出）。"""

    id: str
    scene: str = ""
    source_span: Mapping[str, int] = field(default_factory=dict)  # {start, end}
    purpose: str = ""
    shot_size: str = "MS"
    angle: str = "eye_level"
    camera_move: str = ""
    start: str = ""
    action: str = ""
    end: str = ""
    cast: tuple[CastMember, ...] = ()
    dialogue: tuple[DialogueLine, ...] = ()
    sfx: tuple[str, ...] = ()
    music_cue: str = ""
    duration_s: float = 0.0
    ref: ShotRef = field(default_factory=lambda: ShotRef(kind=REF_MASTER))
    media: Mapping[str, Any] = field(default_factory=dict)
    lettering: tuple[str, ...] = ()
    adaptation_added: bool = False


@dataclass(frozen=True)
class BoardCharacter:
    """分镜侧的角色条目（03 §1.2）：id 指 Codex 实体，lock_words 静态名词短语。"""

    id: str
    names: tuple[str, ...] = ()
    lock_words: tuple[str, ...] = ()
    sheet_refs: tuple[Mapping[str, Any], ...] = ()  # [{kind: face|sheet, material_id}]


@dataclass(frozen=True)
class BoardLocation:
    id: str
    name: str = ""
    views: tuple[Mapping[str, Any], ...] = ()  # [{kind: master|angle, material_id}]
    anchors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    aspect_ratio: str = DEFAULT_ASPECT_RATIO
    style_lock: str = ""
    era_anchor: str = ""
    prompt_language: str = "en"
    rhythm_profile: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Board:
    project: Project
    characters: tuple[BoardCharacter, ...] = ()
    locations: tuple[BoardLocation, ...] = ()
    shots: tuple[Shot, ...] = ()


@dataclass(frozen=True)
class CodexSnapshot:
    """校验 `validate_board` 用的 Codex 只读快照（服务层注入，core 不读盘）。"""

    entity_ids: frozenset[str] = frozenset()
    present: frozenset[str] = frozenset()  # 本章在场（场景围栏 present ∪ pov）


@dataclass(frozen=True)
class RefDecision:
    """`pick_reference` 结果：确定性参考图 + 降级警告（03 §2.3）。"""

    ref: ShotRef
    warnings: tuple[str, ...] = ()


# ---- YAML/JSON 双向（宽容解析：形状错抛 DramaBoardError）----


def _cast_of(rows: Any) -> tuple[CastMember, ...]:
    out: list[CastMember] = []
    for row in rows or ():
        if isinstance(row, Mapping):
            out.append(
                CastMember(
                    id=str(row.get("id") or ""),
                    expression=str(row.get("expression") or ""),
                    position=str(row.get("position") or "中"),
                    body_facing=str(row.get("body_facing") or ""),
                    head_facing=str(row.get("head_facing") or ""),
                )
            )
    return tuple(out)


def _dialogue_of(rows: Any) -> tuple[DialogueLine, ...]:
    out: list[DialogueLine] = []
    for row in rows or ():
        if isinstance(row, Mapping):
            out.append(
                DialogueLine(
                    speaker=str(row.get("speaker") or ""),
                    text=str(row.get("text") or ""),
                    mode=str(row.get("mode") or "on"),
                )
            )
    return tuple(out)


def _ref_of(row: Any) -> ShotRef:
    if isinstance(row, Mapping):
        return ShotRef(kind=str(row.get("kind") or REF_MASTER), entity=str(row.get("entity") or ""))
    return ShotRef(kind=REF_MASTER)


def board_from_data(data: Mapping[str, Any]) -> Board:
    """dict/YAML → Board（宽容：缺字段取缺省；类型完全不对抛 DramaBoardError）。"""
    if not isinstance(data, Mapping):
        raise DramaBoardError("分镜表不是映射")
    raw_proj = data.get("project")
    proj: Mapping[str, Any] = raw_proj if isinstance(raw_proj, Mapping) else {}
    project = Project(
        aspect_ratio=str(proj.get("aspect_ratio") or DEFAULT_ASPECT_RATIO),
        style_lock=str(proj.get("style_lock") or ""),
        era_anchor=str(proj.get("era_anchor") or ""),
        prompt_language=str(proj.get("prompt_language") or "en"),
        rhythm_profile=dict(proj.get("rhythm_profile") or {}),
    )
    chars: list[BoardCharacter] = []
    for row in data.get("characters") or ():
        if not isinstance(row, Mapping):
            continue
        chars.append(
            BoardCharacter(
                id=str(row.get("id") or ""),
                names=tuple(str(n) for n in row.get("names") or ()),
                lock_words=tuple(str(w) for w in row.get("lock_words") or ()),
                sheet_refs=tuple(r for r in row.get("sheet_refs") or () if isinstance(r, Mapping)),
            )
        )
    locs: list[BoardLocation] = []
    for row in data.get("locations") or ():
        if not isinstance(row, Mapping):
            continue
        locs.append(
            BoardLocation(
                id=str(row.get("id") or ""),
                name=str(row.get("name") or ""),
                views=tuple(r for r in row.get("views") or () if isinstance(r, Mapping)),
                anchors=tuple(str(a) for a in row.get("anchors") or ()),
            )
        )
    shots: list[Shot] = []
    for row in data.get("shots") or ():
        if not isinstance(row, Mapping):
            continue
        raw_span = row.get("source_span")
        span: Mapping[str, Any] = raw_span if isinstance(raw_span, Mapping) else {}
        shots.append(
            Shot(
                id=str(row.get("id") or ""),
                scene=str(row.get("scene") or ""),
                source_span={
                    "start": int(span.get("start") or 0),
                    "end": int(span.get("end") or 0),
                },
                purpose=str(row.get("purpose") or ""),
                shot_size=str(row.get("shot_size") or "MS"),
                angle=str(row.get("angle") or "eye_level"),
                camera_move=str(row.get("camera_move") or ""),
                start=str(row.get("start") or ""),
                action=str(row.get("action") or ""),
                end=str(row.get("end") or ""),
                cast=_cast_of(row.get("cast")),
                dialogue=_dialogue_of(row.get("dialogue")),
                sfx=tuple(str(s) for s in row.get("sfx") or ()),
                music_cue=str(row.get("music_cue") or ""),
                duration_s=float(row.get("duration_s") or 0.0),
                ref=_ref_of(row.get("ref")),
                media=dict(row.get("media") or {}),
                lettering=tuple(str(x) for x in row.get("lettering") or ()),
                adaptation_added=bool(row.get("adaptation_added") or False),
            )
        )
    return Board(project=project, characters=tuple(chars), locations=tuple(locs), shots=tuple(shots))


def board_to_data(board: Board) -> dict[str, Any]:
    """Board → 可序列化 dict（round-trip：board_from_data(board_to_data(b)) == b）。"""
    return {
        "project": {
            "aspect_ratio": board.project.aspect_ratio,
            "style_lock": board.project.style_lock,
            "era_anchor": board.project.era_anchor,
            "prompt_language": board.project.prompt_language,
            "rhythm_profile": dict(board.project.rhythm_profile),
        },
        "characters": [
            {
                "id": c.id,
                "names": list(c.names),
                "lock_words": list(c.lock_words),
                "sheet_refs": [dict(r) for r in c.sheet_refs],
            }
            for c in board.characters
        ],
        "locations": [
            {
                "id": loc.id,
                "name": loc.name,
                "views": [dict(r) for r in loc.views],
                "anchors": list(loc.anchors),
            }
            for loc in board.locations
        ],
        "shots": [
            {
                "id": s.id,
                "scene": s.scene,
                "source_span": dict(s.source_span),
                "purpose": s.purpose,
                "shot_size": s.shot_size,
                "angle": s.angle,
                "camera_move": s.camera_move,
                "start": s.start,
                "action": s.action,
                "end": s.end,
                "cast": [
                    {
                        "id": m.id,
                        "expression": m.expression,
                        "position": m.position,
                        "body_facing": m.body_facing,
                        "head_facing": m.head_facing,
                    }
                    for m in s.cast
                ],
                "dialogue": [
                    {"speaker": d.speaker, "text": d.text, "mode": d.mode} for d in s.dialogue
                ],
                "sfx": list(s.sfx),
                "music_cue": s.music_cue,
                "duration_s": s.duration_s,
                "ref": {"kind": s.ref.kind, "entity": s.ref.entity},
                "media": dict(s.media),
                "lettering": list(s.lettering),
                "adaptation_added": s.adaptation_added,
            }
            for s in board.shots
        ],
    }


# ---- 校验（03 §1.2 校验清单）----


def validate_board(
    board: Board,
    chapter_text: str,
    codex: CodexSnapshot,
    *,
    approved_scene_assets: Mapping[str, frozenset[str]] | None = None,
    source_sha256: str | None = None,
    current_sha256: str | None = None,
) -> tuple[Issue, ...]:
    """分镜表校验 → Issue 元组（error 阻断，warning 人工确认项）。

    - `SHOT_DUP_ID`（error）/ `SHOT_UNKNOWN_CAST`（error）/ 
      `SHOT_SOURCE_SPAN_OUT_OF_RANGE`（error）/ `SHOT_NO_DURATION`（error）
    - `SHOT_DIALOGUE_UNANCHORED`（warning：台词非正文子串且未标 adaptation_added）
    - `LOCATION_ANCHOR_UNSEEN`（warning：anchors 未在任何已确认场景图中出现）
    - `BOARD_STALE_SOURCE`（warning：`source_sha256` ≠ 当前章）
    """
    issues: list[Issue] = []
    seen: set[str] = set()
    length = len(chapter_text or "")
    for shot in board.shots:
        if not shot.id:
            issues.append(_issue("SHOT_NO_ID", shot.id, "镜头缺少 id", SEVERITY_ERROR))
        elif shot.id in seen:
            issues.append(_issue("SHOT_DUP_ID", shot.id, f"镜头 id 重复: {shot.id}", SEVERITY_ERROR))
        seen.add(shot.id)
        for member in shot.cast:
            if member.id not in codex.entity_ids:
                issues.append(
                    _issue("SHOT_UNKNOWN_CAST", shot.id, f"cast 实体不在 Codex: {member.id}", SEVERITY_ERROR)
                )
            elif codex.present and member.id not in codex.present:
                issues.append(
                    _issue(
                        "SHOT_UNKNOWN_CAST",
                        shot.id,
                        f"cast 实体不在本场在场名单: {member.id}",
                        SEVERITY_ERROR,
                    )
                )
        span = shot.source_span
        start = int(span.get("start") or 0)
        end = int(span.get("end") or 0)
        if start < 0 or end < start or end > length:
            issues.append(
                _issue(
                    "SHOT_SOURCE_SPAN_OUT_OF_RANGE",
                    shot.id,
                    f"source_span 越界: [{start}, {end}]，正文长度 {length}",
                    SEVERITY_ERROR,
                )
            )
        if shot.duration_s <= 0:
            issues.append(_issue("SHOT_NO_DURATION", shot.id, "镜头缺少时长（duration_s）", SEVERITY_ERROR))
        if not shot.adaptation_added:
            for line in shot.dialogue:
                if line.text and line.text not in (chapter_text or ""):
                    issues.append(
                        _issue(
                            "SHOT_DIALOGUE_UNANCHORED",
                            shot.id,
                            f"台词不是正文逐字子串且未标 adaptation_added: {line.text[:24]!r}",
                            SEVERITY_WARNING,
                        )
                    )
    if approved_scene_assets is not None:
        for loc in board.locations:
            seen_anchors = approved_scene_assets.get(loc.id, frozenset())
            for anchor in loc.anchors:
                if anchor not in seen_anchors:
                    issues.append(
                        _issue(
                            "LOCATION_ANCHOR_UNSEEN",
                            loc.id,
                            f"地点 {loc.id} 的锚点未在任何已确认场景图中出现: {anchor}",
                            SEVERITY_WARNING,
                        )
                    )
    if source_sha256 and current_sha256 and source_sha256 != current_sha256:
        issues.append(
            _issue("BOARD_STALE_SOURCE", "", "分镜表的来源章已改动（source_sha256 不符）", SEVERITY_WARNING)
        )
    return tuple(issues)


def _issue(code: str, node_id: str, message: str, severity: str) -> Issue:
    return Issue(code=code, node_id=node_id, message=message, severity=severity)


# ---- 首帧提示词确定性编译（03 §1.3）----


def compile_keyframe_prompt(board: Board, shot: Shot) -> str:
    """五段固定顺序拼首帧提示词（确定性：同一输入两次结果逐字节一致）。

    ① 画幅取景焦段 ② 空间层次与陈设（特写不带房间描述）③ 人物落位与朝向
    ④ 定格神态与肢体（起点 + 神态 + 各角色 lock_words 原字）⑤ 光线画风与
    排除项。调度术语（`TERM_BLACKLIST`）出现在会用到的自由文本里即
    `DramaBoardError`——确定性翻译不可枚举，拒绝比杜撰安全。
    """
    _reject_terms(shot)
    aspect = board.project.aspect_ratio if board.project.aspect_ratio in ASPECT_RATIOS else DEFAULT_ASPECT_RATIO
    orientation = "vertical" if aspect == "9:16" else "horizontal"
    size_en = _SHOT_SIZE_EN.get(shot.shot_size, "medium shot")
    angle_en = _R_ANGLE_EN.get(shot.angle, "eye level")

    segments: list[str] = []
    # ① 画幅、取景与焦段透视
    segments.append(f"{aspect} {orientation} {size_en}, 50mm lens at chest height, {angle_en}")
    # ② 空间层次与陈设（近景特写与道具插入镜不带房间描述）
    if shot.shot_size not in CLOSE_SHOTS and shot.scene:
        loc = _location_of(board, shot.scene)
        if loc is not None and loc.anchors:
            segments.append(
                f"the setting is {loc.name or loc.id}, with {'; '.join(loc.anchors)} visible in the space"
            )
    # ③ 人物落位与朝向（写明本镜只有哪些人 + 左右顺序）
    if shot.cast:
        ordered = _ordered_cast(shot.cast)
        roster = "; ".join(f"{m.id} ({m.position})" for m in ordered)
        segments.append(f"{_ltr(board)}: {roster}")
    # ④ 定格神态与肢体（只写起点事实 + 各角色锁定词原字）
    if shot.cast:
        poses = "; ".join(_pose_phrase(m, board) for m in _ordered_cast(shot.cast))
        segments.append(f"frozen at this moment: {poses}")
    if shot.start:
        segments.append(f"starting state: {shot.start}")
    # ⑤ 实景光线、画风、时代锚点与排除项
    if board.project.style_lock:
        segments.append(board.project.style_lock)
    if board.project.era_anchor:
        segments.append(f"period anchor: {board.project.era_anchor}")
    segments.append(_negative_sentence())
    return ". ".join(s.strip().rstrip(".") for s in segments if s.strip()) + "."


def _ltr(board: Board) -> str:
    """换朝向镜的左右顺序指示句（03 §1.3 硬规则 1：调度术语→可见事实）。"""
    if board.project.prompt_language == "zh":
        return "画面从左到右依次是"
    return "on frame from left to right"


def _reject_terms(shot: Shot) -> None:
    for label, text in (("start", shot.start), ("action", shot.action), ("end", shot.end)):
        for term in TERM_BLACKLIST:
            if term in (text or ""):
                raise DramaBoardError(
                    f"镜头 {shot.id} 的 {label} 含调度术语 {term!r}——请改写成可见的画面事实"
                )


def _negative_sentence() -> str:
    """排除项写进正文（Kontext 官方 schema 无负向字段，03 §1.3 硬规则 4）。"""
    return (
        "no text, no watermark, no speech bubbles, no captions, no on-screen lettering"
    )


def _location_of(board: Board, scene: str) -> BoardLocation | None:
    for loc in board.locations:
        if loc.id == scene:
            return loc
    return None


def _ordered_cast(cast: Sequence[CastMember]) -> list[CastMember]:
    order = {"左": 0, "中": 1, "右": 2}
    return sorted(cast, key=lambda m: (order.get(m.position, 1), m.id))


def _pose_phrase(member: CastMember, board: Board) -> str:
    """当前景别看得见的静态神态：神态 + 朝向 + 该角色 lock_words 原字。"""
    parts = [member.id]
    if member.expression:
        parts.append(f"({member.expression})")
    if member.body_facing:
        parts.append(f"body facing {member.body_facing}")
    if member.head_facing:
        parts.append(f"head turned {member.head_facing}")
    char = _character_of(board, member.id)
    if char is not None and char.lock_words:
        parts.append("wearing " + "; ".join(char.lock_words))
    return " ".join(parts)


# ---- 单参考图下的一致性工作法（03 §2.3）----


def pick_reference(
    board: Board,
    shot: Shot,
    *,
    prev_shot: Shot | None = None,
    prev_approved: bool = False,
) -> RefDecision:
    """确定性选取参考图（纯函数）。

    规则链（03 §2.3）：近景特写 → 主角面面板（只有全身板则降级 + MISSING_SHEET）；
    与上一镜同场景同机位且有已确认首帧 → 上一镜首帧；同场景换机位（反打）→
    场景视角图；都不可用 → 场景母图（兜底）。
    """
    warnings: list[str] = []
    lead = _ordered_cast(shot.cast)[0] if shot.cast else None
    loc = _location_of(board, shot.scene) if shot.scene else None

    if shot.shot_size in CLOSE_SHOTS and lead is not None:
        char = _character_of(board, lead.id)
        if char is not None:
            face = _ref_of_kind(char.sheet_refs, REF_FACE)
            if face is not None:
                return RefDecision(ShotRef(kind=REF_FACE, entity=lead.id))
            if _ref_of_kind(char.sheet_refs, REF_SHEET) is not None:
                warnings.append(f"MISSING_SHEET:{lead.id}")
                return RefDecision(ShotRef(kind=REF_SHEET, entity=lead.id), tuple(warnings))

    if (
        prev_shot is not None
        and prev_approved
        and prev_shot.scene == shot.scene
        and prev_shot.angle == shot.angle
        and prev_shot.shot_size == shot.shot_size
    ):
        return RefDecision(ShotRef(kind=REF_PREV, entity=prev_shot.id))

    if loc is not None:
        angle_view = _ref_of_kind(loc.views, "angle")
        if prev_shot is not None and prev_shot.scene == shot.scene and angle_view is not None:
            return RefDecision(ShotRef(kind=REF_LOCVIEW, entity=loc.id))
        master = _ref_of_kind(loc.views, "master")
        if master is not None:
            return RefDecision(ShotRef(kind=REF_MASTER, entity=loc.id))
    return RefDecision(ShotRef(kind=REF_MASTER, entity=shot.scene or ""))


def _character_of(board: Board, entity_id: str) -> BoardCharacter | None:
    for char in board.characters:
        if char.id == entity_id:
            return char
    return None


def _ref_of_kind(refs: Sequence[Mapping[str, Any]], kind: str) -> Mapping[str, Any] | None:
    for ref in refs:
        if str(ref.get("kind") or "") == kind:
            return ref
    return None
