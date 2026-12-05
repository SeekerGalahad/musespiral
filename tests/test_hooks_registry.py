"""伏笔注册表 · 九态派生 / 告警 / 豁免（Tier C 02 §四 / §7.2 #17–19）。

纯函数直测九态判定顺序与阈值（12/40），服务层走 tmp_path 工作区——
零出网、零计费、不触真实 docs/ 与 ~/.musespiral。零源码字符串锚。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from musespiral.core.fiction.hooks import (
    HOOK_FORECAST,
    HOOK_MIS_RESOLVED,
    HOOK_OVERDUE,
    HookEvent,
    HookRecord,
    HookThresholds,
    HooksError,
    derive_hook_state,
    exempt_key_for,
    hook_alerts,
    hook_from_data,
    validate_hook_data,
)
from musespiral.services.fiction import hooks_service
from musespiral.services.book import store
from musespiral.core.tree import NodeMeta


# ── 宿主记录构造助手 ──────────────────────────────────────────────────────


def _hook(
    hid: str = "h003",
    *,
    status: str = "open",
    planted: tuple[int, int] | None = (0, 1),
    target: int | None = 23,
    events: tuple[HookEvent, ...] | None = None,
    exempt: tuple[dict[str, str], ...] = (),
    title: str = "半块玉佩",
) -> HookRecord:
    if events is None:
        events = (HookEvent(action="plant", cursor=planted or (0, 1), scene="n000004/s02"),)
    return HookRecord(
        id=hid,
        title=title,
        status=status,
        planted=planted,
        target_chapter_index=target,
        events=events,
        exempt=exempt,
    )


# ── #17 九态判定顺序 ──────────────────────────────────────────────────────


def test_dropped_overrides_everything() -> None:
    # 显式放弃压过一切：哪怕已逾期 50 章、目标章已过
    hook = _hook(status="dropped", target=1, events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
    ))
    assert derive_hook_state(hook, (50, 0), HookThresholds()) == "dropped"


def test_resolved_requires_five_checks_and_future_payoff_is_mis_resolved() -> None:
    # 回收事件在未来章（游标只写到第 10 章，payoff 在第 23 章）→ mis_resolved
    hook = _hook(status="resolved", events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
        HookEvent(action="payoff", cursor=(23, 0), scene="n000023/s01"),
    ))
    assert derive_hook_state(hook, (10, 0), HookThresholds()) == "mis_resolved"
    # 游标写到了第 23 章、回收章仍存在 → resolved
    assert (
        derive_hook_state(
            hook, (23, 0), HookThresholds(), chapter_exists={"n000004": True, "n000023": True}
        )
        == "resolved"
    )


def test_mis_resolved_when_payoff_missing_or_chapter_deleted() -> None:
    # ① 回收事件缺失
    no_payoff = _hook(status="resolved")
    assert derive_hook_state(no_payoff, (5, 0), HookThresholds()) == "mis_resolved"
    # ② 回收事件所在章已删
    deleted = _hook(status="resolved", events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
        HookEvent(action="payoff", cursor=(9, 0), scene="n000009/s01"),
    ))
    assert (
        derive_hook_state(
            deleted, (10, 0), HookThresholds(), chapter_exists={"n000004": True, "n000009": False}
        )
        == "mis_resolved"
    )


def test_planned_when_plant_not_yet_written() -> None:
    # 登记了埋设在第 12 章，正文只写到第 5 章 → planned
    hook = _hook(events=(HookEvent(action="plant", cursor=(12, 0), scene="n000012/s01"),))
    assert derive_hook_state(hook, (5, 0), HookThresholds()) == "planned"
    # 写到埋设章之后恢复常规派生（planted）
    assert derive_hook_state(hook, (13, 0), HookThresholds(stale_after=20, abandon_after=60)) == "planted"


def test_stale_and_abandon_thresholds_order() -> None:
    # 连续 13 章无事件 → overdue；41 章 → abandoned（abandoned 排在 overdue 前判）
    hook = _hook(target=None, planted=(0, 1), events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
    ))
    assert derive_hook_state(hook, (13, 0), HookThresholds()) == "overdue"
    assert derive_hook_state(hook, (39, 0), HookThresholds()) == "overdue"
    assert derive_hook_state(hook, (41, 0), HookThresholds()) == "abandoned"
    # 书级阈值可覆盖（网文短章 20/60）
    assert derive_hook_state(hook, (25, 0), HookThresholds(stale_after=20, abandon_after=60)) == "overdue"
    assert derive_hook_state(hook, (15, 0), HookThresholds(stale_after=20, abandon_after=60)) == "planted"


def test_advanced_reinforced_planted_order() -> None:
    plant = HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02")
    base = _hook(target=None, events=(plant,))
    assert derive_hook_state(base, (2, 0), HookThresholds()) == "planted"
    reinforced = _hook(target=None, events=(plant, HookEvent(action="reinforce", cursor=(2, 0), scene="n000006/s01")))
    assert derive_hook_state(reinforced, (2, 0), HookThresholds()) == "reinforced"
    advanced = _hook(target=None, events=(plant, HookEvent(action="advance", cursor=(5, 2), scene="n000123/s03")))
    assert derive_hook_state(advanced, (6, 0), HookThresholds()) == "advanced"
    # advance 压过 reinforce
    both = _hook(target=None, events=(plant, HookEvent(action="reinforce", cursor=(2, 0), scene="n000006/s01"), HookEvent(action="advance", cursor=(5, 2), scene="n000123/s03")))
    assert derive_hook_state(both, (6, 0), HookThresholds()) == "advanced"


# ── #18 判据缺一半就不判 ──────────────────────────────────────────────────


def test_no_target_no_forecast() -> None:
    hook = _hook(target=None)
    alerts = hook_alerts([hook], (10, 0), HookThresholds())
    assert all(a.code != HOOK_FORECAST for a in alerts)


def test_forecast_within_three_chapters() -> None:
    hook = _hook(target=12)
    assert [a.code for a in hook_alerts([hook], (10, 0), HookThresholds())] == [HOOK_FORECAST]
    # 距离 > 3 章不预报；已回收不预报
    assert hook_alerts([hook], (5, 0), HookThresholds()) == []
    resolved = _hook(target=12, status="resolved", events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
        HookEvent(action="payoff", cursor=(12, 0), scene="n000012/s01"),
    ))
    assert hook_alerts([resolved], (12, 0), HookThresholds()) == []


# ── #19 豁免键不含措辞与章号 ──────────────────────────────────────────────


def test_exempt_key_survives_rewording_and_chapters() -> None:
    hook = _hook(target=None, events=(HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),))
    # 第 13 章时逾期告警出现，作者点「这是故意的」→ 豁免入账
    first = hook_alerts([hook], (13, 0), HookThresholds())
    assert [a.code for a in first] == [HOOK_OVERDUE]
    key = exempt_key_for(hook.id, HOOK_OVERDUE)
    assert key == "hook:h003:overdue"  # 键不含文案与章号
    exempted = _hook(target=None, events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
    ), exempt=({"key": key, "reason": "故意的慢线索"},))
    # 改摘要 + 再推进 5 章 → 同键告警不复活
    reworded = hook_from_data({**exempted.to_dict(), "title": "半块玉佩（改题）", "summary": "换了说法"})
    assert hook_alerts([reworded], (18, 0), HookThresholds()) == []
    # 豁免只压对应码：abandoned（41 章）不在豁免范围，但 abandoned 本不产生告警
    from musespiral.core.fiction.hooks import derive_hook_state

    assert derive_hook_state(exempted, (41, 0), HookThresholds()) == "abandoned"


def test_mis_resolved_alert_and_exempt() -> None:
    hook = _hook(status="resolved", events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
        HookEvent(action="payoff", cursor=(23, 0), scene="n000023/s01"),
    ))
    alerts = hook_alerts([hook], (10, 0), HookThresholds())
    assert [a.code for a in alerts] == [HOOK_MIS_RESOLVED]
    key = exempt_key_for(hook.id, HOOK_MIS_RESOLVED)
    assert key == "hook:h003:mis_resolved"
    exempted = _hook(status="resolved", events=(
        HookEvent(action="plant", cursor=(0, 1), scene="n000004/s02"),
        HookEvent(action="payoff", cursor=(23, 0), scene="n000023/s01"),
    ), exempt=({"key": key, "reason": "回收章确实删了，故意的"},))
    assert hook_alerts([exempted], (10, 0), HookThresholds()) == []


# ── 宿主记录形状校验与服务层 ──────────────────────────────────────────────


def test_hook_data_validation() -> None:
    assert validate_hook_data({"id": "h001", "title": "x"}) == []
    assert validate_hook_data({"id": "hook1", "title": "x"})  # id 形态
    assert validate_hook_data({"id": "h001", "title": "x", "status": "gone"})  # 宿主三态
    assert validate_hook_data({"id": "h001", "title": "x", "priority": 9})  # 1–3
    assert validate_hook_data({"id": "h001", "title": "x", "events": [{"action": "boom", "cursor": "1/0"}]})
    with pytest.raises(HooksError):
        hook_from_data({"id": "h001", "planted": {"cursor": "章三"}})


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    return tmp_path


def _book_with_chapters(root: Path, slug: str = "demo", n: int = 2) -> list[str]:
    store.create_book(root, slug, "演示书")
    ids = []
    for i in range(n):
        node = store.create_node(root, slug, None, NodeMeta(id="", title=f"第{i + 1}章"))
        ids.append(node["node_id"])
        text = f"<!-- ms:scene s01 pov=lin_wan present=\"lin_wan gu_yan\" -->\n正文第{i + 1}章。\n<!-- /ms:scene -->\n"
        store.save_node(root, slug, ids[-1], text, store.load_node(root, slug, ids[-1]).sha256)
    return ids


def test_save_hook_and_append_event_and_view(ws: Path) -> None:
    _book_with_chapters(ws)
    out = hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "湿脚印", "priority": 1, "target_chapter_index": 5})
    assert out["id"] == "h001"
    # 形状非法 → HooksError（表现层 400 语义）
    with pytest.raises(HooksError):
        hooks_service.save_hook(ws, "demo", {"id": "bad", "title": "x"})
    # 保存不重置事件；显式 dropped 被保留
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="plant", cursor=(0, 0), scene="n000001/s01"))
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="advance", cursor=(1, 0), scene="n000002/s01", by="llm", patch="p_x"))
    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "湿脚印二"})
    view = hooks_service.hooks_view(ws, "demo")
    row = next(h for h in view["hooks"] if h["id"] == "h001")
    assert len(row["events"]) == 2 and row["derived"] == "advanced"  # 保存不重置事件
    # payoff 采纳 → 宿主态置 resolved（事件推导宿主态）
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="payoff", cursor=(1, 0), scene="n000002/s01"))
    row = next(h for h in hooks_service.hooks_view(ws, "demo")["hooks"] if h["id"] == "h001")
    assert row["status"] == "resolved"
    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "湿脚印", "status": "dropped"})
    row = next(h for h in hooks_service.hooks_view(ws, "demo")["hooks"] if h["id"] == "h001")
    assert row["status"] == "dropped" and row["derived"] == "dropped"


def test_next_hook_id_and_impact_hooks(ws: Path) -> None:
    ids = _book_with_chapters(ws, n=3)
    assert hooks_service.next_hook_id([]) == "h001"
    hooks_service.save_hook(ws, "demo", {"id": "h041", "title": "x"})
    assert hooks_service.next_hook_id(hooks_service.load_hooks(ws, "demo")) == "h042"
    # 本章埋设、后续章触达 → 影响分析返回该伏笔与后续触达章
    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "半块玉佩"})
    ch1 = ids[0]
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="plant", cursor=(0, 0), scene=f"{ch1}/s01"))
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="advance", cursor=(2, 0), scene=f"{ids[2]}/s01"))
    impact = hooks_service.impact_hooks(ws, "demo", ch1)
    assert impact["hooks"][0]["id"] == "h001"
    assert ids[2] in impact["hooks"][0]["later_touches"]
    assert 3 in impact["hooks"][0]["later_chapters_display"]


def test_hooks_view_alerts_on_disk_state(ws: Path) -> None:
    ids = _book_with_chapters(ws, n=14)
    hooks_service.save_hook(ws, "demo", {"id": "h001", "title": "寒毒", "target_chapter_index": 13})
    hooks_service.save_hook(ws, "demo", {"id": "h002", "title": "湿脚印"})
    ch1 = ids[0]
    hooks_service.append_event(ws, "demo", "h001", HookEvent(action="plant", cursor=(11, 0), scene=f"{ids[11]}/s01"))
    hooks_service.append_event(ws, "demo", "h002", HookEvent(action="plant", cursor=(0, 0), scene=f"{ch1}/s01"))
    view = hooks_service.hooks_view(ws, "demo")
    codes = {a["code"] for a in view["alerts"]}
    assert HOOK_FORECAST in codes  # 距 target ≤ 3 章仍未回收（第 12 章埋、target 第 14 章）
    assert HOOK_OVERDUE in codes  # 另一条：13+ 章无事件（连续 ≥ 12 章）
    hooks_file = ws / "demo.book" / "state" / "hooks.json"
    data = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert data["hooks"][0]["id"] == "h001"  # 真值在磁盘，派生态不落盘
    assert "derived" not in data["hooks"][0]
