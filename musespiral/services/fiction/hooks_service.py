"""伏笔注册表服务（Tier C 02 §四：真值 = `state/hooks.json`）。

宿主记录的手工增改（POST /api/book/hooks/save，含显式 `dropped`）、读面
（GET /api/book/hooks：宿主态 + 派生态 + 告警）、采纳事务的事件落点
（payoff 采纳 → 宿主态置 resolved——02 §3.5「宿主态由事件推导」）、以及
重开影响分析的伏笔读函数。全部写路径按 slug 串行（book.store 同一把锁）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from ...core.fiction.hooks import (
    HookEvent,
    HookRecord,
    HookThresholds,
    HooksError,
    derive_hook_state,
    hook_alerts,
    hook_from_data,
)
from ...core.tree import ops
from ...infra.storage.tree_fs import BookFs
from ..book.store import BookNotFoundError, _slug_lock, load_book
from .codex_service import _fs as _codex_fs

__all__ = [
    "HOOKS_FILE",
    "HooksError",
    "append_event",
    "hooks_view",
    "impact_hooks",
    "load_hooks",
    "next_hook_id",
    "save_hook",
]

HOOKS_FILE = "state/hooks.json"


def _fs(root: str | Path, slug: str) -> BookFs:
    return _codex_fs(root, slug)  # slug 校验 + 书目录存在性同一口径


def _read_hooks(fs: BookFs) -> list[dict[str, Any]]:
    try:
        data = json.loads(fs.read_text(HOOKS_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    rows = data.get("hooks") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("id")]


def _write_hooks(fs: BookFs, rows: list[dict[str, Any]]) -> None:
    fs.write_text_atomic(
        HOOKS_FILE, json.dumps({"schema_version": 1, "hooks": rows}, ensure_ascii=False, indent=1) + "\n"
    )


def load_hooks(root: str | Path, slug: str) -> list[HookRecord]:
    """全部宿主记录（坏行跳过不塌——可读性优先于完整性）。"""
    out: list[HookRecord] = []
    for row in _read_hooks(_fs(root, slug)):
        try:
            out.append(hook_from_data(row))
        except HooksError:
            continue
    return sorted(out, key=lambda h: h.id)


def next_hook_id(hooks: list[HookRecord]) -> str:
    """下一个空闲伏笔 id（h + 3 位十进制，取现有最大 +1）。"""
    top = 0
    for hook in hooks:
        if hook.id.startswith("h") and hook.id[1:].isdigit():
            top = max(top, int(hook.id[1:]))
    return f"h{top + 1:03d}"


def save_hook(root: str | Path, slug: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """手工增改宿主记录（含显式 dropped；事件列表不随保存重置）。"""
    record = hook_from_data(data)  # 形状非法 → HooksError（表现层 400）
    with _slug_lock(slug):
        fs = _fs(root, slug)
        rows = _read_hooks(fs)
        existing = next((r for r in rows if str(r.get("id")) == record.id), None)
        if existing is not None and not data.get("events"):
            # 保留既有事件（save 是宿主元数据编辑，不是事件通道）——请求里
            # 显式给出 events 才整体替换
            record = _with_events(record, _events_of(existing))
        idx = next((i for i, r in enumerate(rows) if str(r.get("id")) == record.id), None)
        if idx is None:
            rows.append(record.to_dict())
        else:
            rows[idx] = record.to_dict()
        _write_hooks(fs, rows)
    return {"hook": record.to_dict(), "id": record.id}


def _events_of(existing: Mapping[str, Any]) -> tuple[HookEvent, ...]:
    try:
        return hook_from_data({**existing, "id": existing.get("id")}).events
    except HooksError:
        return ()


def _with_events(record: HookRecord, events: tuple[HookEvent, ...]) -> HookRecord:
    row = record.to_dict()
    row["events"] = [e.to_dict() for e in events]
    return hook_from_data(row)


def append_event(
    root: str | Path,
    slug: str,
    hook_id: str,
    event: HookEvent,
    *,
    resolve_on_payoff: bool = True,
) -> HookRecord:
    """采纳事务的事件落点：追加事件；payoff → 宿主态置 resolved（02 §3.5③
    「宿主态由事件推导」）。伏笔不存在 → BookNotFoundError。"""
    with _slug_lock(slug):
        fs = _fs(root, slug)
        rows = _read_hooks(fs)
        idx = next((i for i, r in enumerate(rows) if str(r.get("id")) == hook_id), None)
        if idx is None:
            raise BookNotFoundError(f"伏笔不存在: {hook_id}")
        record = hook_from_data(rows[idx])
        events = record.events + (event,)
        status = record.status
        if resolve_on_payoff and event.action == "payoff" and status == "open":
            status = "resolved"
        updated = hook_from_data({**record.to_dict(), "status": status})
        updated = _with_events(updated, events)
        rows[idx] = updated.to_dict()
        _write_hooks(fs, rows)
        return updated


def hooks_view(
    root: str | Path,
    slug: str,
    *,
    cursor: tuple[int, int] | None = None,
    thresholds: HookThresholds | None = None,
) -> dict[str, Any]:
    """读面（GET /api/book/hooks）：宿主态 + 派生态 + 告警。

    `cursor` 缺省取「全书已写到的末章末场」；派生态随时重算、不落盘。
    """
    view = load_book(root, slug)
    chapters = [m for m in ops.flatten(view.doc) if m.kind == "chapter"]
    on_disk = {p.stem for p in _fs(root, slug).list_dir("nodes")}
    chapter_exists = {m.id: m.id in on_disk for m in chapters}
    if cursor is None:
        cursor = (max((i for i, _ in enumerate(chapters)), default=0), 0)
    known_ids = {h.id for h in load_hooks(root, slug)}
    records = load_hooks(root, slug)
    t = thresholds or _book_thresholds(_fs(root, slug))
    hooks: list[dict[str, Any]] = []
    for record in records:
        derived = derive_hook_state(
            record, cursor, t, chapter_exists=chapter_exists, known_hook_ids=known_ids
        )
        hooks.append(
            {
                **record.to_dict(),
                "derived": derived,
                "planted_chapter_display": (record.planted[0] + 1) if record.planted else None,
            }
        )
    alerts = hook_alerts(
        records, cursor, t, chapter_exists=chapter_exists, known_hook_ids=known_ids
    )
    return {
        "slug": slug,
        "cursor": {"chapter": cursor[0], "scene": cursor[1]},
        "hooks": hooks,
        "alerts": [
            {"code": a.code, "hook_id": a.hook_id, "key": a.key, "message": a.message}
            for a in alerts
        ],
        "counts": {
            "total": len(hooks),
            "open": sum(1 for h in hooks if h["status"] == "open"),
            "derived_overdue": sum(1 for h in hooks if h["derived"] == "overdue"),
        },
    }


def _book_thresholds(fs: BookFs) -> HookThresholds:
    """book.yaml::fiction.hook_{stale,abandon}_after_chapters（缺省/坏值回落 12/40）。"""
    import yaml

    try:
        book = yaml.safe_load(fs.read_text("book.yaml"))
    except (FileNotFoundError, yaml.YAMLError):
        return HookThresholds()
    fiction = book.get("fiction") if isinstance(book, dict) else None
    values: dict[str, int] = {}
    if isinstance(fiction, dict):
        for key, attr in (
            ("hook_stale_after_chapters", "stale_after"),
            ("hook_abandon_after_chapters", "abandon_after"),
        ):
            value = fiction.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                values[attr] = value
    return HookThresholds(**values)


def impact_hooks(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析的伏笔读函数：本章埋设 / 触达过的伏笔 + 后续触达章。"""
    fs = _fs(root, slug)
    records = load_hooks(root, slug)
    chapters = [m for m in ops.flatten(load_book(root, slug).doc) if m.kind == "chapter"]
    chapter_pos = {m.id: i for i, m in enumerate(chapters)}
    here = chapter_pos.get(node_id)
    touched: list[dict[str, Any]] = []
    for record in records:
        events_here = [e for e in record.events if e.scene.split("/")[0] == node_id]
        if not events_here:
            continue
        later = sorted(
            {
                f"{e.scene.split('/')[0]}"
                for e in record.events
                if here is not None
                and chapter_pos.get(e.scene.split("/")[0], -1) > here
            }
        )
        touched.append(
            {
                "id": record.id,
                "title": record.title,
                "status": record.status,
                "actions_here": sorted({e.action for e in events_here}),
                "later_touches": later,
                "later_chapters_display": [
                    chapter_pos[x] + 1 for x in later if x in chapter_pos
                ],
            }
        )
    return {"hooks": touched}
