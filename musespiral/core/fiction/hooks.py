"""伏笔注册表（Tier C 02 §四：宿主三态 + 九态派生 + 三类告警码）。

唯一真值 = `state/hooks.json`（宿主只存 `open | resolved | dropped` 三态与
追加式事件列表）；九态是**随时可重算、不落盘**的派生态（02 §4.2），所以
永远不会和宿主脱节。判定顺序前者压过后者：`dropped`（显式放弃）压过一切；
`resolved / mis_resolved` 只看宿主 resolved 与五项校验；`planned`（正文未
写到埋设章）→ `abandoned`（≥ abandon_after 章无事件，排在前——41 章没人碰
的伏笔显示「疑似弃置」而不是继续按逾期刷屏）→ `overdue`（≥ stale_after 章
无事件或已过预期回收章）→ `advanced` → `reinforced` → `planted`。

告警零 LLM、随时重算；**豁免键不含措辞与章号**（`hook:<id>:<code 小写>`）：
作者点过「这是故意的」之后，改文案、过章节都不会让同一条告警复活（02 §4.3）。
判据缺一半就不判：没有 `target_chapter_index` 的伏笔不产生 `HOOK_FORECAST`。

纯 dataclass + 纯函数，零 I/O、零 LLM；宿主记录的读写由
`services/fiction/hooks_service.py` 完成。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Collection, Iterable, Mapping, Sequence

from ..entities.progressions import parse_cursor

__all__ = [
    "HOST_STATUSES",
    "DERIVED_STATES",
    "EVENT_ACTIONS",
    "ALERT_CODES",
    "HOOK_ID_RE",
    "DEFAULT_STALE_AFTER",
    "DEFAULT_ABANDON_AFTER",
    "FORECAST_WITHIN",
    "MISSING_DATA_PASS",
    "HOOK_OVERDUE",
    "HOOK_MIS_RESOLVED",
    "HOOK_FORECAST",
    "HookThresholds",
    "HookEvent",
    "HookRecord",
    "HookAlert",
    "HooksError",
    "hook_from_data",
    "hook_alerts",
    "alert_exempt_keys",
    "derive_hook_state",
    "exempt_key_for",
    "stale_chapters",
    "validate_hook_data",
]

import re

# 宿主三态（00 §3.3：派生九态不落盘）
HOST_STATUSES: tuple[str, ...] = ("open", "resolved", "dropped")
# 派生九态（判定顺序即本元组顺序的语义；见模块 docstring）
DERIVED_STATES: tuple[str, ...] = (
    "dropped",
    "resolved",
    "mis_resolved",
    "planned",
    "abandoned",
    "overdue",
    "advanced",
    "reinforced",
    "planted",
)
# 事件动作（CFPG 的 Foreshadow–Trigger–Payoff 三元组 + reinforce）
EVENT_ACTIONS: tuple[str, ...] = ("plant", "advance", "reinforce", "payoff")
# 告警码（02 §4.3）
HOOK_OVERDUE = "HOOK_OVERDUE"
HOOK_MIS_RESOLVED = "HOOK_MIS_RESOLVED"
HOOK_FORECAST = "HOOK_FORECAST"
ALERT_CODES: tuple[str, ...] = (HOOK_OVERDUE, HOOK_MIS_RESOLVED, HOOK_FORECAST)

# 伏笔 id：h + 3 位十进制（00 §3.2）
HOOK_ID_RE = re.compile(r"^h\d{3}$")

# 阈值默认值（02 §4.2；书级可覆盖——网文章短可调 20/60）
DEFAULT_STALE_AFTER = 12
DEFAULT_ABANDON_AFTER = 40
# HOOK_FORECAST：距预期回收章 ≤ 3 章仍未回收
FORECAST_WITHIN = 3

# 五项校验里「判据缺失」的处理：注入（chapter_exists / known_hook_ids）没给
# 时该项按通过计——判据缺一半就不判，不把「无法校验」伪造成立。
MISSING_DATA_PASS = True


class HooksError(ValueError):
    """伏笔注册表的可读失败（形状非法；表现层 400 语义）。"""


@dataclass(frozen=True)
class HookThresholds:
    """逾期 / 弃置阈值（章数；书级 `book.yaml::fiction.hook_*` 可覆盖）。"""

    stale_after: int = DEFAULT_STALE_AFTER
    abandon_after: int = DEFAULT_ABANDON_AFTER


@dataclass(frozen=True)
class HookEvent:
    """追加到宿主 `events` 的一条事件（派生态由它折叠）。"""

    action: str
    cursor: tuple[int, int]  # 0 基（章下标, 场下标）
    scene: str  # 可读场景引用 n000123/s03（自愈用）
    quote: str = ""
    by: str = "author"  # author | llm
    patch: str | None = None  # 来源提案 id（llm 事件带）
    ref: str | None = None  # payoff 对其他伏笔 id 的引用（五项校验⑤）

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "action": self.action,
            "cursor": f"{self.cursor[0]}/{self.cursor[1]}",
            "scene": self.scene,
        }
        if self.quote:
            row["quote"] = self.quote
        if self.by != "author":
            row["by"] = self.by
        if self.patch:
            row["patch"] = self.patch
        if self.ref:
            row["ref"] = self.ref
        return row


@dataclass(frozen=True)
class HookRecord:
    """宿主记录（`state/hooks.json` 一项的内存形态）。"""

    id: str
    title: str
    summary: str = ""
    priority: int = 2  # 1 高 – 3 低；决定危害排序
    status: str = "open"  # 宿主三态
    planted: tuple[int, int] | None = None  # 0 基游标
    planted_scene: str = ""
    target_chapter_index: int | None = None  # 预期回收章（0 基；可空）
    trigger: str = ""
    implications: str = ""
    linked_entities: tuple[str, ...] = ()
    plot: str = ""
    events: tuple[HookEvent, ...] = ()
    exempt: tuple[Mapping[str, str], ...] = ()  # [{key, reason}]；键不含措辞与章号
    origin: str = ""  # 可选溯源标记（如 story_bible；空时不落盘）
    source_uri: str = ""  # 可选幂等来源 URI（如 bible://<hash>/hook_ledger/<id>）

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "priority": self.priority,
            "status": self.status,
        }
        if self.summary:
            row["summary"] = self.summary
        if self.planted is not None:
            row["planted"] = {
                "cursor": f"{self.planted[0]}/{self.planted[1]}",
                "scene": self.planted_scene,
            }
        if self.target_chapter_index is not None:
            row["target_chapter_index"] = self.target_chapter_index
        for key in ("trigger", "implications", "plot", "origin", "source_uri"):
            value = getattr(self, key)
            if value:
                row[key] = value
        if self.linked_entities:
            row["linked_entities"] = list(self.linked_entities)
        row["events"] = [e.to_dict() for e in self.events]
        if self.exempt:
            row["exempt"] = [dict(e) for e in self.exempt]
        return row


@dataclass(frozen=True)
class HookAlert:
    """一条零 LLM 告警；`key` 是豁免键（不含措辞与章号）。"""

    code: str
    hook_id: str
    key: str
    message: str


def _cursor_of(value: Any) -> tuple[int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return int(value[0]), int(value[1])
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        return parse_cursor(value)
    return None


def hook_from_data(data: Mapping[str, Any]) -> HookRecord:
    """dict（hooks.json 一项）→ HookRecord；形状非法抛 HooksError。"""
    if not isinstance(data, Mapping):
        raise HooksError("伏笔记录必须是映射")
    hid = str(data.get("id") or "").strip()
    if not HOOK_ID_RE.fullmatch(hid):
        raise HooksError(f"非法伏笔 id（h + 3 位十进制）: {hid!r}")
    status = str(data.get("status") or "open").strip()
    if status not in HOST_STATUSES:
        raise HooksError(f"宿主状态只能是 {'/'.join(HOST_STATUSES)}: {status!r}")
    try:
        priority = int(data.get("priority", 2))
    except (TypeError, ValueError):
        raise HooksError(f"priority 须为 1–3 整数: {data.get('priority')!r}") from None
    if not 1 <= priority <= 3:
        raise HooksError(f"priority 须为 1–3 整数: {priority}")
    planted_raw = data.get("planted") or {}
    planted = None
    planted_scene = ""
    if isinstance(planted_raw, Mapping) and planted_raw:
        planted = _cursor_of(planted_raw.get("cursor"))
        planted_scene = str(planted_raw.get("scene") or "")
        if planted is None:
            raise HooksError(f"伏笔 {hid}: planted.cursor 形态非法（应写 章下标/场下标）")
    target_raw = data.get("target_chapter_index")
    target: int | None = None
    if target_raw is not None:
        try:
            target = int(target_raw)
        except (TypeError, ValueError):
            raise HooksError(f"target_chapter_index 须为整数: {target_raw!r}") from None
    events: list[HookEvent] = []
    for i, row in enumerate(data.get("events") or ()):
        if not isinstance(row, Mapping):
            raise HooksError(f"伏笔 {hid}: 第 {i + 1} 条事件不是映射")
        action = str(row.get("action") or "").strip()
        if action not in EVENT_ACTIONS:
            raise HooksError(f"伏笔 {hid}: 未知事件动作 {action!r}")
        cursor = _cursor_of(row.get("cursor"))
        if cursor is None:
            raise HooksError(f"伏笔 {hid}: 事件 cursor 形态非法（应写 章下标/场下标）")
        events.append(
            HookEvent(
                action=action,
                cursor=cursor,
                scene=str(row.get("scene") or ""),
                quote=str(row.get("quote") or ""),
                by=str(row.get("by") or "author"),
                patch=str(row["patch"]) if row.get("patch") else None,
                ref=str(row["ref"]) if row.get("ref") else None,
            )
        )
    exempt_raw = data.get("exempt") or ()
    exempt: list[Mapping[str, str]] = []
    if isinstance(exempt_raw, Mapping):
        exempt_raw = (exempt_raw,)
    for row in exempt_raw:
        if isinstance(row, Mapping) and str(row.get("key") or "").strip():
            exempt.append({"key": str(row["key"]).strip(), "reason": str(row.get("reason") or "")})
    return HookRecord(
        id=hid,
        title=str(data.get("title") or hid),
        summary=str(data.get("summary") or ""),
        priority=priority,
        status=status,
        planted=planted,
        planted_scene=planted_scene,
        target_chapter_index=target,
        trigger=str(data.get("trigger") or ""),
        implications=str(data.get("implications") or ""),
        linked_entities=tuple(str(x) for x in data.get("linked_entities") or ()),
        plot=str(data.get("plot") or ""),
        events=tuple(events),
        exempt=tuple(exempt),
        origin=str(data.get("origin") or ""),
        source_uri=str(data.get("source_uri") or ""),
    )


def validate_hook_data(data: Mapping[str, Any]) -> list[str]:
    """宿主记录落盘前校验（POST /api/book/hooks/save）→ 错误清单（空 = 合法）。"""
    errors: list[str] = []
    try:
        hook_from_data(data)
    except HooksError as exc:
        errors.append(str(exc))
    return errors


def alert_exempt_keys(hook: HookRecord) -> frozenset[str]:
    """该伏笔已登记的豁免键集合（键形如 `hook:h003:overdue`）。"""
    return frozenset(str(e.get("key")) for e in hook.exempt if e.get("key"))


def exempt_key_for(hook_id: str, code: str) -> str:
    """告警码 → 豁免键（**不含措辞与章号**——改文案、过章节不复活告警）。"""
    return f"hook:{hook_id}:{code.removeprefix('HOOK_').lower()}"


def _event_chapter(event: HookEvent) -> int:
    return event.cursor[0]


def stale_chapters(hook: HookRecord, cursor: tuple[int, int]) -> int:
    """连续无事件章数 = 当前章下标 − 最近一次事件的章下标（无事件按埋设章算）。"""
    anchors = [_event_chapter(e) for e in hook.events]
    if hook.planted is not None:
        anchors.append(hook.planted[0])
    if not anchors:
        return 0
    return max(0, cursor[0] - max(anchors))


def derive_hook_state(
    hook: HookRecord,
    cursor: tuple[int, int],
    thresholds: HookThresholds | None = None,
    *,
    chapter_exists: Mapping[str, bool] | None = None,
    known_hook_ids: Collection[str] | None = None,
) -> str:
    """九态派生（02 §4.2 判定顺序，前者压过后者；纯函数零 LLM）。

    `cursor` = 当前写作游标（已写到该章该场，0 基）。`chapter_exists` 给出
    「node_id → 是否仍存在」（校验②：回收章已删 → mis_resolved）；
    `known_hook_ids` 给出全书伏笔 id 集（校验⑤：引用了不存在的伏笔）。
    """
    t = thresholds or HookThresholds()
    if hook.status == "dropped":
        return "dropped"
    if hook.status == "resolved":
        return "resolved" if _payoff_ok(hook, cursor, chapter_exists, known_hook_ids) else "mis_resolved"
    if not any(e.action == "plant" and e.cursor[0] <= cursor[0] for e in hook.events):
        return "planned"  # 已登记、正文未写到埋设章
    if stale_chapters(hook, cursor) >= t.abandon_after:
        return "abandoned"
    target = hook.target_chapter_index
    if (target is not None and cursor[0] > target) or stale_chapters(hook, cursor) >= t.stale_after:
        return "overdue"
    actions = {e.action for e in hook.events}
    if "advance" in actions:
        return "advanced"
    if "reinforce" in actions:
        return "reinforced"
    return "planted"


def _payoff_ok(
    hook: HookRecord,
    cursor: tuple[int, int],
    chapter_exists: Mapping[str, bool] | None,
    known_hook_ids: Collection[str] | None,
) -> bool:
    """宿主 resolved 的五项校验（02 §4.2）：① 存在 payoff 事件 ② 该事件所在
    章存在 ③ 不早于埋设 ④ 不在未来章 ⑤ 事件引用的伏笔属于本书。"""
    payoffs = [e for e in hook.events if e.action == "payoff"]
    if not payoffs:  # ① 回收事件缺失
        return False
    planted_at = hook.planted
    plant_events = [e for e in hook.events if e.action == "plant"]
    if planted_at is None and plant_events:
        planted_at = plant_events[0].cursor
    for event in payoffs:
        if chapter_exists is not None and not _chapter_exists(event, chapter_exists):
            return False  # ② 回收事件所在章已删
        if planted_at is not None and event.cursor < planted_at:
            return False  # ③ 早于埋设
        if event.cursor[0] > cursor[0]:
            return False  # ④ 在未来章
        if event.ref is not None and known_hook_ids is not None and event.ref not in known_hook_ids:
            return False  # ⑤ 引用了不存在的伏笔
    return True


def _chapter_exists(event: HookEvent, chapter_exists: Mapping[str, bool]) -> bool:
    """校验②：事件 scene 引用（n000123/s03）的章是否仍存在；scene 缺失时按
    通过计（判据缺一半就不判）。"""
    node_id = event.scene.split("/")[0] if event.scene else ""
    if not node_id:
        return MISSING_DATA_PASS
    return bool(chapter_exists.get(node_id, MISSING_DATA_PASS))


def hook_alerts(
    hooks: Iterable[HookRecord],
    cursor: tuple[int, int],
    thresholds: HookThresholds | None = None,
    *,
    chapter_exists: Mapping[str, bool] | None = None,
    known_hook_ids: Collection[str] | None = None,
) -> list[HookAlert]:
    """三类告警（零 LLM，随任何树/状态变更重算；豁免键命中即跳过）。"""
    t = thresholds or HookThresholds()
    out: list[HookAlert] = []
    known = set(known_hook_ids) if known_hook_ids is not None else None
    for hook in hooks:
        derived = derive_hook_state(
            hook, cursor, t, chapter_exists=chapter_exists, known_hook_ids=known
        )
        exempt = alert_exempt_keys(hook)
        title = hook.title or hook.id
        if derived == "overdue":
            key = exempt_key_for(hook.id, HOOK_OVERDUE)
            if key not in exempt:
                planted_ch = (hook.planted[0] if hook.planted else 0) + 1
                out.append(
                    HookAlert(
                        code=HOOK_OVERDUE,
                        hook_id=hook.id,
                        key=key,
                        message=f"伏笔『{title}』第 {planted_ch} 章埋下，已 {stale_chapters(hook, cursor)} 章未触碰",
                    )
                )
        elif derived == "mis_resolved":
            key = exempt_key_for(hook.id, HOOK_MIS_RESOLVED)
            if key not in exempt:
                out.append(
                    HookAlert(
                        code=HOOK_MIS_RESOLVED,
                        hook_id=hook.id,
                        key=key,
                        message=f"『{title}』标记已回收，但回收依据经校验不成立（回收场景缺失 / 时序矛盾 / 引用缺失）",
                    )
                )
        else:
            # HOOK_FORECAST：距预期回收章 ≤ 3 章仍未回收；没有 target 就不判
            target = hook.target_chapter_index
            remaining = None if target is None else target - cursor[0]
            if (
                remaining is not None
                and 0 <= remaining <= FORECAST_WITHIN
                and derived not in ("resolved", "dropped")
            ):
                key = exempt_key_for(hook.id, HOOK_FORECAST)
                if key not in exempt:
                    out.append(
                        HookAlert(
                            code=HOOK_FORECAST,
                            hook_id=hook.id,
                            key=key,
                            message=f"『{title}』预计 {remaining} 章内回收",
                        )
                    )
    out.sort(key=lambda a: (a.code, a.hook_id))
    return out
