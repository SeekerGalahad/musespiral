"""书籍章节 AI 提炼循环与进度存证回填（自 book_fetch_service.py 拆分）。"""
from __future__ import annotations

from typing import Any, Callable

from ..core.agent.interp import run_plan
from ..core.agent.plans_builtin import (
    BOOK_SYNTHESIS_MIN_CHAPTERS,
    PLAN_BOOK_DIGEST,
    build_book_digest,
)
from ..infra.ai import TASKS, ai_configured
from ..infra.ai.gateway import chat_policed
from .agent_service import apply_prompt_overrides, finish_attached_run, step_templates

MAX_CONSECUTIVE_AI_DEGRADES = 3

ChatFn = Callable[..., dict[str, Any]]


def _chat_step(
    job_id: str, templates: dict[str, str] | None, chat_fn: ChatFn | None
) -> Callable[..., dict[str, Any]]:
    """interp 的 chat_fn 闭包：gateway 治理（cache/budget/usage）+ run_id 对账。"""

    def _step(prompt: str, *, task: str, cache: bool) -> dict[str, Any]:
        return chat_policed(
            [{"role": "user", "content": prompt}],
            task=task,
            cache=cache,
            run_id=job_id,
            template=templates.get(task) if templates is not None else None,
            chat_fn=chat_fn,
        )

    return _step


def _chapter_prompt(index: int, title: str, cleaned: str) -> str:
    """ctx.materials[i] 的形状：章节头一行 + 清洗后全文。"""
    return f"【章节】第 {index} 章 {title}\n{cleaned}"


def _run_digest_pass(
    pending: list[dict[str, Any]],
    *,
    job_id: str,
    chat_fn: ChatFn | None,
    synthesis: bool = False,
) -> dict[str, Any]:
    """对 pending 章节跑一趟 plan（digest 步 + 可选综述步）→ interp RunResult。"""
    plan = build_book_digest(
        [{"url": f["url"], "title": f["title"]} for f in pending], synthesis=synthesis
    )
    plan = apply_prompt_overrides(plan)
    ctx = {
        "materials": [
            _chapter_prompt(f["index"], f["title"], f["cleaned"]) for f in pending
        ]
    }
    return run_plan(plan, ctx, _chat_step(job_id, step_templates(plan), chat_fn), tasks=TASKS)


def _digest_loop(
    fetched: list[dict[str, Any]],
    *,
    job_id: str,
    chat_fn: ChatFn | None,
    on_phase: Callable[[str], None] | None,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[dict[int, str], list[dict[str, Any]], str | None, list[dict[str, Any]]]:
    """失败续跑循环：跑 plan→已完成章收卡→首个失败章降级→剩余章重跑。"""
    cards: dict[int, str] = {}
    degraded: list[dict[str, Any]] = []
    progress_steps: list[dict[str, Any]] = []
    pending = list(fetched)
    consecutive = 0
    while pending:
        if should_stop is not None and should_stop():
            break
        if on_phase is not None:
            on_phase(f"提炼中 {len(cards)}/{len(fetched)}")
        result = _run_digest_pass(pending, job_id=job_id, chat_fn=chat_fn)
        slots = result.get("slots") or {}
        steps_meta = result.get("steps") or []
        remaining: list[dict[str, Any]] = []
        for i, chapter in enumerate(pending, 1):
            card = slots.get(f"digest_{i}")
            if isinstance(card, str) and card.strip():
                cards[chapter["index"]] = card
                meta_i = steps_meta[i - 1] if i - 1 < len(steps_meta) else {}
                progress_steps.append({
                    "id": f"digest_{chapter['index']}",
                    "task": "chapter_digest",
                    "status": "done",
                    "chars_in": int(meta_i.get("chars_in") or 0),
                    "chars_out": int(meta_i.get("chars_out") or len(card)),
                    "cache_hit": bool(meta_i.get("cache_hit")),
                    "attempts": int(meta_i.get("attempts") or 1),
                })
            else:
                remaining.append(chapter)
        error_text = str(result.get("error") or "")
        if result.get("status") == "done":
            break
        if not remaining:
            break
        if should_stop is not None and should_stop():
            break
        if "预算触顶" in error_text:
            for chapter in remaining:
                degraded.append({**chapter, "reason": "AI 预算触顶，降级原文"})
            break
        consecutive += 1
        first, rest = remaining[0], remaining[1:]
        degraded.append({**first, "reason": "AI 提炼失败，降级原文"})
        if consecutive >= MAX_CONSECUTIVE_AI_DEGRADES and rest:
            for chapter in rest:
                degraded.append({**chapter, "reason": "AI 连续失败，剩余章降级原文"})
            break
        pending = rest

    synthesis_text: str | None = None
    distilled_chapters = [f for f in fetched if f["index"] in cards]
    if (
        len(distilled_chapters) >= BOOK_SYNTHESIS_MIN_CHAPTERS
        and ai_configured("book_digest")
        and not (should_stop is not None and should_stop())
    ):
        if on_phase is not None:
            on_phase("全书综述")
        result = _run_digest_pass(
            distilled_chapters, job_id=job_id, chat_fn=chat_fn, synthesis=True
        )
        text = (result.get("slots") or {}).get("synthesis")
        if result.get("status") == "done" and isinstance(text, str) and text.strip():
            synthesis_text = text
            synth_meta = next(
                (s for s in (result.get("steps") or []) if s.get("id") == "book_synthesis"),
                {},
            )
            progress_steps.append({
                "id": "book_synthesis",
                "task": "book_digest",
                "status": "done",
                "chars_in": int(synth_meta.get("chars_in") or 0),
                "chars_out": int(synth_meta.get("chars_out") or len(text)),
                "cache_hit": bool(synth_meta.get("cache_hit")),
                "attempts": int(synth_meta.get("attempts") or 1),
            })
    return cards, degraded, synthesis_text, progress_steps


def _finish_progress_run(
    job_id: str,
    cards: dict[int, str],
    synthesis_text: str | None,
    progress_steps: list[dict[str, Any]],
    *,
    error: str = "",
) -> None:
    """提炼进度 run 终态回填（agent_runs/<job_id>——前端步级双源的第二源）。"""
    try:
        slots: dict[str, str] = {f"digest_{i}": t for i, t in cards.items()}
        if synthesis_text:
            slots["book_synthesis"] = synthesis_text
        in_chars = sum(int(s.get("chars_in") or 0) for s in progress_steps)
        out_chars = sum(int(s.get("chars_out") or 0) for s in progress_steps)
        status = "failed" if (error and not cards) else "done"
        plan = {
            "plan": PLAN_BOOK_DIGEST,
            "steps": [{"id": s["id"], "out": s["id"]} for s in progress_steps],
            "budget": {"steps": len(progress_steps), "in_chars": in_chars, "out_chars": out_chars},
        }
        result: dict[str, Any] = {
            "status": status,
            "steps": list(progress_steps),
            "slots": slots,
            "budget": {"steps": len(progress_steps), "in_chars": in_chars, "out_chars": out_chars},
        }
        if error:
            result["error"] = error
        finish_attached_run(job_id, plan, result)
    except OSError:
        pass
