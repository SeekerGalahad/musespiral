"""Beat 契约（01 §4.1：AI 的写作单位是「拍」，不是「章」）。

吸收 PlotPilot 墨枢的 `beat_contracts`（`must_include / must_not_include /
delta / handoff_to_next`）、yWriter 的 `Goal / Conflict / Outcome` 与
Long-Novel-GPT 的 `xy_pairs` 绑定（正文里的 `<!-- ms:beat <id> -->` 锚）。
解析原语在 `core/tree/scene_parse`（通用块锚），typed 绑定状态
（`binding_status`）在本模块。纯 dataclass + 纯函数，零 I/O、零网络。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Mapping, Sequence

import yaml

from ..tree.model import Issue, Span

__all__ = [
    "PURPOSES",
    "BEAT_STATUSES",
    "BAD_ID",
    "DUP_ID",
    "BAD_TARGET_CHARS",
    "UNKNOWN_HOOK_REF",
    "DANGLING_HANDOFF",
    "Beat",
    "BeatSheet",
    "BeatsError",
    "BEATS_SCHEMA_VERSION",
    "binding_status",
    "find_beat",
    "merge_by_target",
    "sheet_from_data",
    "sheet_from_yaml",
    "sheet_to_yaml",
    "validate_beats",
]

# 节拍功能位（01 §4.1 枚举）
PURPOSES: tuple[str, ...] = (
    "hook",
    "setup",
    "turn",
    "escalate",
    "reveal",
    "climax",
    "cool_down",
    "transition",
    "payoff",
)
# 节拍状态机（00 §3.3：可改名不可增删的是节点状态；节拍四态独立）
BEAT_STATUSES: tuple[str, ...] = ("todo", "drafting", "done", "dropped")

# 校验码（01 §4.1：id 唯一、target_chars > 0、hook_refs 指向存在的伏笔、
# handoff_to_next 非空时下一拍必须存在）
BAD_ID = "BAD_ID"
DUP_ID = "DUP_ID"
BAD_TARGET_CHARS = "BAD_TARGET_CHARS"
UNKNOWN_HOOK_REF = "UNKNOWN_HOOK_REF"
DANGLING_HANDOFF = "DANGLING_HANDOFF"

BEATS_SCHEMA_VERSION = 1

BOUND = "bound"      # 有锚且锚后有正文
EMPTY = "empty"      # 有锚无正文（前端渲染幽灵段落的判定面）
UNBOUND = "unbound"  # 无锚


class BeatsError(ValueError):
    """Beat 契约的可读失败（形状非法；表现层 400 语义）。"""


@dataclass(frozen=True)
class Beat:
    """单拍契约（01 §4.1 YAML 形状的内存形态；全部字段可缺省）。"""

    id: str
    title: str = ""
    purpose: str = "setup"
    summary: str = ""
    target_chars: int = 0
    goal: str = ""
    conflict: str = ""
    outcome: str = ""
    must_include: tuple[str, ...] = ()
    must_not_include: tuple[str, ...] = ()
    delta: str = ""
    handoff_to_next: str = ""
    hook_refs: tuple[str, ...] = ()
    cast_refs: tuple[str, ...] = ()
    status: str = "todo"


@dataclass(frozen=True)
class BeatSheet:
    """章节节拍表（`beats/<node_id>.yaml` 的内存形态）。"""

    schema_version: int = BEATS_SCHEMA_VERSION
    chapter: str = ""
    brief: str = ""
    beats: tuple[Beat, ...] = ()


# ---- 双向序列化 ----


def _str_list(value: object) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(x).strip() for x in value if str(x).strip())
    if isinstance(value, str) and value.strip():
        return (value.strip(),)
    return ()


def sheet_from_data(data: object) -> BeatSheet:
    """dict（JSON / YAML 解析产物）→ BeatSheet；结构非法抛 BeatsError。"""
    if not isinstance(data, dict):
        raise BeatsError("节拍表顶层必须是映射")
    beats_raw = data.get("beats")
    if beats_raw is None:
        beats_raw = []
    if not isinstance(beats_raw, list):
        raise BeatsError("节拍表的 beats 必须是列表")
    beats: list[Beat] = []
    for i, row in enumerate(beats_raw, 1):
        if not isinstance(row, dict):
            raise BeatsError(f"第 {i} 拍不是映射")
        target = row.get("target_chars", 0)
        if isinstance(target, bool) or not isinstance(target, int):
            try:
                target = int(str(target).strip())
            except ValueError:
                target = 0
        beats.append(
            Beat(
                id=str(row.get("id") or "").strip(),
                title=str(row.get("title") or "").strip(),
                purpose=str(row.get("purpose") or "setup").strip(),
                summary=str(row.get("summary") or "").strip(),
                target_chars=target,
                goal=str(row.get("goal") or "").strip(),
                conflict=str(row.get("conflict") or "").strip(),
                outcome=str(row.get("outcome") or "").strip(),
                must_include=_str_list(row.get("must_include")),
                must_not_include=_str_list(row.get("must_not_include")),
                delta=str(row.get("delta") or "").strip(),
                handoff_to_next=str(row.get("handoff_to_next") or "").strip(),
                hook_refs=_str_list(row.get("hook_refs")),
                cast_refs=_str_list(row.get("cast_refs")),
                status=str(row.get("status") or "todo").strip(),
            )
        )
    return BeatSheet(
        schema_version=int(data.get("schema_version") or BEATS_SCHEMA_VERSION),
        chapter=str(data.get("chapter") or "").strip(),
        brief=str(data.get("brief") or "").strip(),
        beats=tuple(beats),
    )


def sheet_from_yaml(text: str) -> BeatSheet:
    """节拍表 YAML 文本 → BeatSheet（解析失败/结构非法 → BeatsError）。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise BeatsError(f"节拍表 YAML 解析失败: {exc}") from None
    return sheet_from_data(data)


def _beat_row(beat: Beat) -> dict[str, object]:
    row: dict[str, object] = {"id": beat.id}
    if beat.title:
        row["title"] = beat.title
    if beat.purpose and beat.purpose != "setup":
        row["purpose"] = beat.purpose
    if beat.summary:
        row["summary"] = beat.summary
    if beat.target_chars:
        row["target_chars"] = beat.target_chars
    if beat.goal:
        row["goal"] = beat.goal
    if beat.conflict:
        row["conflict"] = beat.conflict
    if beat.outcome:
        row["outcome"] = beat.outcome
    if beat.must_include:
        row["must_include"] = list(beat.must_include)
    if beat.must_not_include:
        row["must_not_include"] = list(beat.must_not_include)
    if beat.delta:
        row["delta"] = beat.delta
    if beat.handoff_to_next:
        row["handoff_to_next"] = beat.handoff_to_next
    if beat.hook_refs:
        row["hook_refs"] = list(beat.hook_refs)
    if beat.cast_refs:
        row["cast_refs"] = list(beat.cast_refs)
    if beat.status != "todo":
        row["status"] = beat.status
    return row


def sheet_to_yaml(sheet: BeatSheet) -> str:
    """BeatSheet → 节拍表 YAML（键序稳定；空字段省略）。"""
    data = {
        "schema_version": sheet.schema_version,
        "chapter": sheet.chapter,
        "brief": sheet.brief,
        "beats": [_beat_row(b) for b in sheet.beats],
    }
    dumped = str(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return dumped


# ---- 校验与绑定状态 ----


def validate_beats(
    sheet: BeatSheet,
    *,
    hook_exists: Mapping[str, object] | Collection[str] | None = None,
) -> tuple[Issue, ...]:
    """节拍表校验（01 §4.1）→ Issue 元组：id 唯一、`target_chars > 0`、
    `hook_refs` 指向存在的伏笔（`hook_exists` 由服务层注入——core 不认识
    伏笔注册表）、`handoff_to_next` 非空时下一拍必须存在。"""
    known_hooks: set[str] | None = None
    if hook_exists is not None:
        if isinstance(hook_exists, Mapping):
            known_hooks = {str(k) for k in hook_exists}
        else:
            known_hooks = {str(x) for x in hook_exists}
    issues: list[Issue] = []
    seen: set[str] = set()
    for i, beat in enumerate(sheet.beats):
        where = f"拍 {beat.id or f'#{i + 1}'}"
        if not beat.id:
            issues.append(Issue(BAD_ID, sheet.chapter, f"{where}: 节拍 id 缺失"))
            continue
        if beat.id in seen:
            issues.append(Issue(DUP_ID, sheet.chapter, f"{where}: 节拍 id 重复"))
            continue
        seen.add(beat.id)
        if beat.target_chars <= 0:
            issues.append(
                Issue(BAD_TARGET_CHARS, sheet.chapter, f"{where}: target_chars 必须 > 0")
            )
        if known_hooks is not None:
            for ref in beat.hook_refs:
                if ref not in known_hooks:
                    issues.append(
                        Issue(
                            UNKNOWN_HOOK_REF,
                            sheet.chapter,
                            f"{where}: hook_refs 指向不存在的伏笔 {ref}",
                        )
                    )
        is_last = i == len(sheet.beats) - 1
        if beat.handoff_to_next and is_last:
            issues.append(
                Issue(DANGLING_HANDOFF, sheet.chapter, f"{where}: 下一拍不存在，handoff_to_next 悬空")
            )
    return tuple(issues)


def binding_status(beat: Beat, spans: Mapping[str, Span]) -> str:
    """节拍与正文的绑定状态（01 §4.1）：`bound`（有锚且锚后有正文）/
    `empty`（有锚无正文）/ `unbound`（无锚）。"""
    span = spans.get(beat.id)
    if span is None:
        return UNBOUND
    return EMPTY if span.start_line > span.end_line else BOUND


def find_beat(sheet: BeatSheet, bid: str) -> Beat | None:
    """按 id 找拍（缺失 → None）。"""
    for beat in sheet.beats:
        if beat.id == bid:
            return beat
    return None


def merge_by_target(beats: Sequence[Beat], max_chars: int) -> tuple[tuple[Beat, ...], ...]:
    """按目标字数合批（01 §4.1：供「一次扩多拍」减少调用次数；不改变单次
    调用的字数上限）。顺序保持；单拍超过 `max_chars` 自成一批（不切开）。"""
    if max_chars <= 0:
        return tuple((b,) for b in beats)
    batches: list[tuple[Beat, ...]] = []
    current: list[Beat] = []
    used = 0
    for beat in beats:
        need = max(beat.target_chars, 0)
        if current and used + need > max_chars:
            batches.append(tuple(current))
            current, used = [], 0
        current.append(beat)
        used += need
    if current:
        batches.append(tuple(current))
    return tuple(batches)
