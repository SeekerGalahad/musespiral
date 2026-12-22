"""StoryBible 精准额度估算与运行期实耗计量器（L3；零厂商/模型字面量，F45）。

负责两件事：
1. ``build_quota_plan``：在 ``plan()`` 阶段（零 LLM）基于待抽字数、真实窗口数、
   章节规模估算 Phase 1/2/3 调用次数与 Token 区间，并结合当日已用量与目标档案
   （本机免费 vs 云端计费）同时校验 ``daily_calls`` 与 ``daily_out_chars``。
2. ``UsageTracker``：在 ``run_bible()`` 周期内线程安全累计本次实跑的真实调用次数、
   字符/Token 实耗（含推理 Token / 缓存命中 Token）、本地缓存命中与耗时，
   同步供 ``manifest["usage"]`` 落盘与 SSE ``job.phase`` 遥测外抛。
"""
from __future__ import annotations

import threading
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from ...core.fiction.story_bible import pack_chapter_windows
from ...infra.ai import budget as ai_budget
from ...infra.ai import profiles as ai_profiles
from ...infra.ai import usage as ai_usage

__all__ = ["UsageTracker", "build_quota_plan", "phase_key_of"]

_ROSTER_TOKENS_PER_WINDOW = 1_500
_EST_OUT_CHARS_PER_CHAPTER = 1_100
_EST_SYNTH_IN_CHARS = 12_000
_EST_SYNTH_OUT_CHARS = 2_400
_CHARS_PER_TOKEN_CN = 1.5


def phase_key_of(phase_str: str) -> str:
    """将阶段标识归一化为 P1~P4 键（``phase1``/``phase2``/``awaiting_review``/``phase3``/``phase4``/``ready``）。"""
    raw = str(phase_str or "").strip().lower()
    if raw in ("ready", "done"):
        return "phase4"
    if raw == "awaiting_review":
        return "phase2"
    head = raw.split(":", 1)[0]
    return head if head in ("phase1", "phase2", "phase3", "phase4") else "phase1"


def _active_profile(task: str = "bible_extract_ledger") -> tuple[str, bool]:
    """读取目标任务当前路由档案名及是否本地端点（零抛错兜底）。"""
    try:
        cfg = ai_profiles.load_ai_config(task)
    except Exception:
        return "default", False
    profile = str(cfg.get("profile") or ai_profiles.resolve_profile_name(task) or "default")
    base_url = str(cfg.get("base_url") or "")
    return profile, ai_profiles.is_local_endpoint(base_url)


def build_quota_plan(
    chapters: Sequence[tuple[int, str]],
    pending: Sequence[tuple[int, str]],
    *,
    has_resolution: bool = False,
    day: str | None = None,
) -> dict[str, Any]:
    """零 LLM 计算精准分阶段调用数、Token/耗时区间与剩余日预算校验。"""
    n_total = len(chapters)
    n_pending = len(pending)
    chars_total = sum(len(t) for _, t in chapters)
    pending_chars = sum(len(t) for _, t in pending)
    p1_calls = len(pack_chapter_windows(pending))
    p2_calls = 4 if (n_total > 0 and not has_resolution) else 0
    # Phase 3：核心角色 + 分卷折叠 + 主/支线 + 世界观 5 类 + 伏笔 + 技法（随章节规模线性估算）
    p3_calls = max(12, min(180, round(n_total * 0.25) + 12)) if n_total > 0 else 0
    estimated_calls = p1_calls + p2_calls + p3_calls

    est_in_chars = pending_chars + p2_calls * 8_000 + p3_calls * _EST_SYNTH_IN_CHARS
    est_out_chars = n_pending * _EST_OUT_CHARS_PER_CHAPTER + p2_calls * 4_500 + p3_calls * _EST_SYNTH_OUT_CHARS
    est_tokens_in = int(round(est_in_chars / _CHARS_PER_TOKEN_CN)) + p1_calls * _ROSTER_TOKENS_PER_WINDOW
    est_tokens_out = int(round(est_out_chars / _CHARS_PER_TOKEN_CN))

    # 耗时估算：普通并发窗口每轮 ~4-12s；长思考端点会更慢，给予区间提示
    if estimated_calls == 0:
        min_mins, max_mins = 0, 1
    else:
        min_mins = max(1, round((estimated_calls * 3.5) / 60))
        max_mins = max(min_mins + 1, round((estimated_calls * 12.0) / 60))

    profile, is_local = _active_profile("bible_extract_ledger")
    today = day or datetime.now().strftime("%Y-%m-%d")
    limits = ai_budget.limits_for("bible_extract_ledger", is_local=is_local)
    used = ai_usage.task_summary("bible_extract_ledger", today)
    calls_used = int(used.get("calls") or 0)
    out_used = int(used.get("out_chars") or 0)
    calls_limit = int(limits.get("daily_calls") or 0)
    out_limit = int(limits.get("daily_out_chars") or 0)

    p1_est_out = n_pending * _EST_OUT_CHARS_PER_CHAPTER
    warnings: list[str] = []
    if calls_limit > 0 and (calls_used + p1_calls) > calls_limit:
        warnings.append(
            f"今日已用 {calls_used} 次 + Phase 1 预计 {p1_calls} 次 > 日配额 {calls_limit} 次"
        )
    if out_limit > 0 and (out_used + p1_est_out) > out_limit:
        warnings.append(
            f"今日已出 {out_used:,} 字 + 预计 {p1_est_out:,} 字 > 字符配额 {out_limit:,} 字"
        )
    budget_ok = len(warnings) == 0
    budget_warning = (
        ""
        if budget_ok
        else f"{'；'.join(warnings)}。建议先调高日配额，或用 chapter_start/chapter_end 分段拆书。"
    )

    return {
        "chars_total": chars_total,
        "pending_chars": pending_chars,
        "cached_chapters": n_total - n_pending,
        "estimated_calls": estimated_calls,
        "p1_windows": p1_calls,
        "budget_ok": budget_ok,
        "budget_warning": budget_warning,
        "quota_plan": {
            "profile": profile,
            "is_local": is_local,
            "phase_breakdown": {"phase1": p1_calls, "phase2": p2_calls, "phase3": p3_calls},
            "chars_total": chars_total,
            "pending_chars": pending_chars,
            "cached_chapters": n_total - n_pending,
            "estimated_calls": estimated_calls,
            "estimated_tokens_in": est_tokens_in,
            "estimated_tokens_out": est_tokens_out,
            "estimated_minutes_min": min_mins,
            "estimated_minutes_max": max_mins,
            "daily_calls_used": calls_used,
            "daily_calls_limit": calls_limit,
            "daily_out_chars_used": out_used,
            "daily_out_chars_limit": out_limit,
            "reasoning_tip": (
                "若所选模型启用长思考模式，实际 completion_tokens 与耗时可能高于基准区间，建议使用直出快速档案跑 Phase 1。"
            ),
        },
    }


class UsageTracker:
    """线程安全的运行期消耗累加器（同步写入 manifest["usage"] 与 SSE 遥测）。"""

    def __init__(self, *, run_id: str = "", started_mono: float | None = None) -> None:
        self.run_id = run_id
        self._start = time.monotonic() if started_mono is None else started_mono
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "calls": 0,
            "cache_hits": 0,
            "chars_in": 0,
            "chars_out": 0,
            "tokens_in": 0,
            "tokens_out": 0,
            "tokens_reasoning": 0,
            "tokens_cached": 0,
            "bisect": 0,
            "degraded": 0,
        }

    def record_call(self, out: Mapping[str, Any] | None) -> None:
        if not isinstance(out, Mapping):
            return
        with self._lock:
            if out.get("cache_hit"):
                self._data["cache_hits"] += 1
                return
            self._data["calls"] += 1
            for k in ("chars_in", "chars_out", "tokens_in", "tokens_out", "tokens_reasoning", "tokens_cached"):
                val = out.get(k)
                if val is not None:
                    try:
                        self._data[k] += max(0, int(val))
                    except (TypeError, ValueError):
                        pass

    def add_cache_hits(self, n: int) -> None:
        if n > 0:
            with self._lock:
                self._data["cache_hits"] += int(n)

    def add_diag(self, *, bisect: int = 0, degraded: int = 0) -> None:
        with self._lock:
            self._data["bisect"] += max(0, int(bisect))
            self._data["degraded"] += max(0, int(degraded))

    def snapshot(self, *, phase_key: str = "") -> dict[str, Any]:
        with self._lock:
            snap = dict(self._data)
        snap["elapsed_s"] = round(max(0.0, time.monotonic() - self._start), 1)
        if phase_key:
            snap["phase_key"] = phase_key
        return snap
