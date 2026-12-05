"""Progressions：字段增量的时间维（Tier C 02 §1.4：纯函数）。

卡片某字段的「当前值」= 初值按游标顺序折叠 `at ≤ 当前场景游标` 的增量：
`replace` 覆盖、`addition` 追加一句。写第 5 章时看不到第 12 章才出现的变化。
游标无法解析的增量（引用了已删除的场景）产出 `ORPHAN_PROGRESSION`，
**不猜位置**。
"""
from __future__ import annotations

from typing import Mapping

from .model import EntityCard

__all__ = ["ORPHAN_PROGRESSION", "fold_fields", "parse_cursor"]

ORPHAN_PROGRESSION = "ORPHAN_PROGRESSION"


def parse_cursor(text: str) -> tuple[int, int] | None:
    """'章/场'（0 基）→ (章下标, 场下标)；形态非法返回 None。"""
    chapter, sep, scene = (text or "").strip().partition("/")
    if not sep or not chapter.isdigit() or not scene.isdigit():
        return None
    return int(chapter), int(scene)


def fold_fields(
    card: EntityCard,
    cursor: tuple[int, int] | None,
    *,
    scene_exists: Mapping[str, bool] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """按游标折叠字段 → (字段名 → 当前值, 告警码列表)。

    `cursor=None` 表示不折叠（取初值）。`scene_exists` 给出时，`scene`
    引用不在其中的增量记 `ORPHAN_PROGRESSION` 并被跳过——不猜位置。
    """
    values = {name: f.value for name, f in card.fields.items()}
    warnings: list[str] = []
    if cursor is None:
        return values, warnings
    ordered = sorted(
        enumerate(card.progressions),
        key=lambda pair: (parse_cursor(pair[1].at) or (10**9, 0), pair[0]),
    )
    for _, prog in ordered:
        at = parse_cursor(prog.at)
        if at is None or at > cursor:
            continue
        if scene_exists is not None and not scene_exists.get(prog.scene, False):
            if ORPHAN_PROGRESSION not in warnings:
                warnings.append(ORPHAN_PROGRESSION)
            continue
        current = values.get(prog.field, "")
        if prog.mode == "replace":
            values[prog.field] = prog.value
        elif prog.mode == "addition":
            values[prog.field] = f"{current}{prog.value}" if current else prog.value
    return values, warnings
