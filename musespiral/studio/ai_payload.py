"""Studio F1 AI 治理读面（两个 GET，零写面）。

  - GET /api/ai/usage?days=7：`ai_usage.jsonl` 读侧现算（infra/ai/usage.
    summarize 单一权威——与 CLI `musespiral ai usage` **同数同口径**，任务×档案
    聚合 调用/命中/命中率/chars）。days ∈[1,90] 与 CLI IntRange 同限。
  - GET /api/ai/budget：三层预算读（infra/ai/budget.load——全局
    daily_calls/daily_out_chars + per_task 覆盖，缺省兜底零配置可用）。

设置面 AI 域「近 7 日用量」pbar 行+预算行的数据面（F1）；零 secret
（usage 行本就无 prompt/key，budget 纯数值）。
"""
from __future__ import annotations

from typing import Any

from ..infra.ai import budget as budget_mod
from ..infra.ai import usage as usage_mod
from .security import _HttpError, _StudioContext


def _ai_usage_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/ai/usage?days=7 → summarize 原样（+ok 布尔）。

    days 缺省 7；非整数/超 [1,90] → 400（CLI IntRange(1,90) 同限）。
    """
    raw_days = query.get("days") or []
    days_text = raw_days[-1].strip() if raw_days else "7"
    try:
        days = int(days_text)
    except ValueError:
        raise _HttpError(400, f"days 必须是整数（1-90）: {days_text!r}") from None
    if not 1 <= days <= 90:
        raise _HttpError(400, f"days 必须在 1-90 之间: {days}")
    return {"ok": True, **usage_mod.summarize(days=days)}


def _ai_budget_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/ai/budget → {ok, budget:{daily_calls, daily_out_chars, per_task}}。"""
    return {"ok": True, "budget": budget_mod.load()}


def compute_usage_summary(window: str = "today") -> dict[str, Any]:
    """按 window=today|7d|30d 聚合 AI 用量（calls/hits/cache_hit_rate/chars/tokens）。

    严格遵守 F79 红线：仅读计量数值，绝不包含 prompt 正文、输出文本或 API Key。
    """
    from datetime import date, timedelta

    win_map = {"today": 1, "7d": 7, "30d": 30}
    if window not in win_map:
        raise _HttpError(400, f"window 仅支持 today / 7d / 30d: {window!r}")
    days = win_map[window]
    end = date.today()
    wanted = {(end - timedelta(days=i)).isoformat() for i in range(days)}

    totals: dict[str, Any] = {
        "calls": 0,
        "hits": 0,
        "chars_in": 0,
        "chars_out": 0,
        "tokens_in": 0,
        "tokens_out": 0,
    }
    by_task: dict[str, dict[str, int]] = {}
    by_profile: dict[str, dict[str, int]] = {}

    def _bump(bucket: dict[str, int], row: dict[str, Any], is_hit: bool) -> None:
        if is_hit:
            bucket["hits"] += 1
            return
        bucket["calls"] += 1
        for k in ("chars_in", "chars_out", "tokens_in", "tokens_out"):
            try:
                bucket[k] += max(int(row.get(k) or 0), 0)
            except (TypeError, ValueError):
                continue

    for row in usage_mod.read_all():
        ts = row.get("ts")
        if not isinstance(ts, str) or ts[:10] not in wanted:
            continue
        is_hit = row.get("cache_hit") is True
        _bump(totals, row, is_hit)
        t_key = str(row.get("task") or "unknown")
        p_key = str(row.get("profile") or "default")
        _bump(
            by_task.setdefault(
                t_key,
                {"calls": 0, "hits": 0, "chars_in": 0, "chars_out": 0, "tokens_in": 0, "tokens_out": 0},
            ),
            row,
            is_hit,
        )
        _bump(
            by_profile.setdefault(
                p_key,
                {"calls": 0, "hits": 0, "chars_in": 0, "chars_out": 0, "tokens_in": 0, "tokens_out": 0},
            ),
            row,
            is_hit,
        )

    total_events = totals["calls"] + totals["hits"]
    totals["cache_hit_rate"] = round(totals["hits"] / total_events, 3) if total_events else 0.0

    def _fmt(mapping: dict[str, dict[str, int]], key_name: str) -> list[dict[str, Any]]:
        rows_out: list[dict[str, Any]] = []
        for name, slot in sorted(mapping.items(), key=lambda kv: (-kv[1]["calls"], kv[0])):
            n = slot["calls"] + slot["hits"]
            rows_out.append(
                {
                    key_name: name,
                    **slot,
                    "cache_hit_rate": round(slot["hits"] / n, 3) if n else 0.0,
                }
            )
        return rows_out

    return {
        "ok": True,
        "window": window,
        "days": days,
        "totals": totals,
        "by_task": _fmt(by_task, "task"),
        "by_profile": _fmt(by_profile, "profile"),
    }


def _ai_usage_summary_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/ai/usage/summary?window=today|7d|30d → 全局成本托盘与首页用量读面。"""
    raw = query.get("window") or []
    window = (raw[-1].strip().lower() if raw else "today") or "today"
    return compute_usage_summary(window)

