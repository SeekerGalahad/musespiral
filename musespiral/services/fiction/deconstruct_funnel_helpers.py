"""拆书实验室 · 四级漏斗提示词与状态辅助子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...core.fiction.beats import BeatSheet, validate_beats
from ...core.fiction.deconstruct import (
    extract_yaml_fence,
    normalize_beats,
    sample_chapter_head_tail,
)
from ...infra.ai.gateway import BudgetExceeded
from ...jobs.runner import JobFailure
from .beats_service import _extract_yaml_block
from .deconstruct_chapters import summarize
from .deconstruct_io import (
    CHAPTERS_SUBDIR,
    MANIFEST_FILE,
    REDUCE_GOLD_MAX_CHARS,
    _counts,
    _rel_run_dir,
    _run_dir,
    _write_json,
)
from .deconstruct_templates import _renumber

_MAP_PROMPT_TEMPLATE = """[任务]
提炼下面这一章小说的客观事实卡。只输出一个 ```yaml 代码围栏，不要输出围栏以外的任何文字。

[前情滚动线索]
{carry_tail}

[输出格式]
```yaml
summary: <本章节核心事件客观摘要，1–2 句话，用自己的话概括>
characters:
  - <本章出场的角色名>
conflict_type: <本章主要冲突类型短语，如 势力压迫-隐忍反击>
end_hook: <章末悬念或钩子概述，无明显钩子则写 无>
value_shift: <本章发生的价值翻转/地位变化，1 句，无则写 无>
payoff_or_setup: <本章节奏角色，取值 setup|escalate|payoff|transition 之一>
arc_shift: <本章末是否为副本/单元切换点，true 或 false>
```

[要求]
- 只做客观事实概括，**不要复制或摘抄原文句子**；
- 角色列表只放本章实际出场人物。

[章节标题]
{title}

[章节正文]
{text}"""

_ARC_PROMPT_TEMPLATE = """[任务]
把下面这个剧情单元（第 {start_chapter}–{end_chapter} 章）的单章事实卡聚合为一张单元副本卡。
只输出一个 ```yaml 代码围栏，不要输出围栏以外的任何文字。

[输出格式]
```yaml
arc_title: <本单元剧情标题，简洁概括>
core_conflict: <本单元贯穿的核心矛盾，1 句话>
payoff_type: <本单元爽点或收束类型，如 逆转破局 / 揭秘伏笔 / 实力跃迁>
progression_summary: <本单元起承转合推进摘要，2–3 句话>
key_characters:
  - <本单元核心角色名>
```

[单章事实卡列表]
{cards_block}"""

_REDUCE_PROMPT_TEMPLATE = """[任务]
你是资深长篇小说结构分析师。基于下面压缩后的全书黄金开篇原文、RAPTOR 剧情单元卡与峰值章节骨架，完成两项产出：
1. 一份清晰可读的 Markdown 结构与套路拆解报告（包含：开篇黄金钩子策略、全书单元节奏模型、张力峰值设计、核心冲突与人物驱动配方）；
2. 在报告末尾附上一个标准 ```yaml 代码围栏，给出可复用的结构节拍模板（beats）。

[YAML 节拍围栏格式]
```yaml
beats:
  - purpose: <hook|setup|turn|escalate|reveal|climax|cool_down|transition|payoff>
    summary: <该节拍在结构上承担的功能，用自己的话概括>
    target_chars: <正整数，建议字数>
    goal: <视角人物目标>
    conflict: <核心阻碍>
    outcome: <节拍收束结果>
```

[要求]
- beats 列表至少 4 拍、按结构顺序排列，所有 purpose 必须属于上述 9 类功能位；
- 禁止直接复制原文句子进入节拍表。

[全书统计概览]
{overview_block}

[黄金开篇章节]
{gold_block}

[全书剧情单元卡]
{arcs_block}

[高张力峰值章节骨架]
{peaks_block}"""


def _set_phase(runner: Any, job_id: str | None, phase: str) -> None:
    if runner is not None and job_id and hasattr(runner, "set_phase"):
        runner.set_phase(job_id, phase)


def _set_progress(runner: Any, job_id: str | None, *, done: int, total: int, stage: str) -> None:
    if runner is None or not job_id:
        return
    if hasattr(runner, "set_progress"):
        runner.set_progress(job_id, done=done, total=total, stage=stage)
        return
    if hasattr(runner, "set_phase"):
        runner.set_phase(job_id, stage)
    store = getattr(runner, "store", None)
    if store is not None and hasattr(store, "update"):
        store.update(job_id, progress={"done": done, "total": total, "stage": stage})


def _is_cancelled(runner: Any, job_id: str | None) -> bool:
    return bool(runner is not None and job_id and runner.is_cancelled(job_id))


def _write_chapter_funnel(root: str | Path, run_id: str, chapter: Mapping[str, Any]) -> None:
    """落漏斗模式轻章节 JSON（4 位零填充，兼容 run_detail/summarize）。"""
    rel = f"{int(chapter.get('index') or 0):04d}.json"
    _write_json(_run_dir(root, run_id) / CHAPTERS_SUBDIR / rel, dict(chapter))


def _format_arc_cards_input(cards: Sequence[Mapping[str, Any]]) -> str:
    lines: list[str] = []
    for c in cards:
        chars = "、".join(str(x) for x in (c.get("characters") or [])[:6])
        lines.append(
            f"- 第{c.get('chapter_index')}章 [{c.get('tier')}|张力={c.get('tension_score')}]: "
            f"{c.get('summary')} | 角色:{chars or '无'} | 冲突:{c.get('conflict_type') or '无'} | "
            f"钩子:{c.get('end_hook') or '无'} | 价值:{c.get('value_shift') or '无'} | "
            f"节奏:{c.get('payoff_or_setup') or 'transition'}"
        )
    return "\n".join(lines)


def _build_reduce_prompt(
    *,
    book_title: str,
    total_chapters: int,
    sampling: Mapping[str, int],
    gold_items: Sequence[Mapping[str, Any]],
    arc_cards: Sequence[Mapping[str, Any]],
    peak_items: Sequence[Mapping[str, Any]],
    card_by_idx: Mapping[int, Mapping[str, Any]],
) -> str:
    overview_block = (
        f"- 书名：{book_title}\n"
        f"- 拆解总章数：{total_chapters}\n"
        f"- 分层采样：gold={sampling.get('gold_chapters', 0)}, "
        f"peak={sampling.get('peak_chapters', 0)}, "
        f"body={sampling.get('body_chapters', 0)}, "
        f"raptor_arcs={sampling.get('raptor_arcs', 0)}"
    )
    gold_parts: list[str] = []
    for it in gold_items:
        hooks = it.get("hooks") or []
        hook_types = ",".join(sorted({str(h.get("type") or "") for h in hooks if isinstance(h, dict)})) or "无"
        dlg = float((it.get("structure") or {}).get("dialogue_ratio") or 0.0)
        excerpt = sample_chapter_head_tail(str(it.get("text") or ""), max_chars=REDUCE_GOLD_MAX_CHARS)
        gold_parts.append(
            f"### 第{it['index']}章 {it['title']}（张力={it['tension_score']}，对话占比={dlg:.2f}，钩子={hook_types}）\n{excerpt}"
        )
    gold_block = "\n\n".join(gold_parts) or "（无）"

    arc_lines: list[str] = []
    for a in arc_cards:
        arc_lines.append(
            f"- 单元{a.get('arc_index')}（第{a.get('start_chapter')}–{a.get('end_chapter')}章，"
            f"均张力={a.get('mean_tension')}，峰值章={a.get('peak_chapter')}）"
            f"《{a.get('arc_title')}》：冲突={a.get('core_conflict')} | 爽点={a.get('payoff_type')} | "
            f"推进={a.get('progression_summary')}"
        )
    arcs_block = "\n".join(arc_lines) or "（无）"

    peak_lines: list[str] = []
    for it in peak_items:
        card = card_by_idx.get(int(it["index"])) or {}
        hooks = it.get("hooks") or []
        hook_types = ",".join(sorted({str(h.get("type") or "") for h in hooks if isinstance(h, dict)})) or "无"
        peak_lines.append(
            f"- 第{it['index']}章 {it['title']}（张力={it['tension_score']}，钩子={hook_types}）："
            f"{card.get('summary') or '（无摘要）'} | 冲突={card.get('conflict_type') or '无'} | 钩子={card.get('end_hook') or '无'} | "
            f"价值={card.get('value_shift') or '无'} | 节奏={card.get('payoff_or_setup') or 'transition'}"
        )
    peaks_block = "\n".join(peak_lines) or "（无）"

    return _REDUCE_PROMPT_TEMPLATE.format(
        overview_block=overview_block,
        gold_block=gold_block,
        arcs_block=arcs_block,
        peaks_block=peaks_block,
    )


def _extract_reduce_sheet(raw: str, *, brief: str) -> BeatSheet:
    """从 Stage 3 Reduce 输出提取并校验候选节拍表（必须零 error）。"""
    yaml_text = extract_yaml_fence(raw)
    try:
        parsed: Any = yaml.safe_load(yaml_text)
    except yaml.YAMLError:
        parsed = yaml.safe_load(_extract_yaml_block(raw))
    sheet = normalize_beats(parsed)
    if not sheet.beats:
        raise ValueError("Reduce 输出里没有任何节拍")
    sheet = _renumber(sheet.beats, brief=brief)
    errors = [i for i in validate_beats(sheet) if i.severity == "error"]
    if errors:
        raise ValueError("; ".join(i.message for i in errors))
    return sheet


def _fail_funnel_cancelled(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    stats: Mapping[str, Any],
    chapters: Sequence[Mapping[str, Any]],
    started: float,
) -> JobFailure:
    from . import deconstruct_service as svc

    notes = "任务已取消（已完成章节已缓存，可随时续跑）"
    manifest.update(
        status="failed",
        finished_at=svc._now_iso(),
        calls=int(stats["local_calls"]) + int(stats["cloud_calls"]),
        cache_hits=int(stats["local_cache_hits"]) + int(stats["cloud_cache_hits"]),
        counts=_counts(chapters),
        cost_summary=dict(stats),
        last_error=notes,
        elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    svc._write_index(root)
    return JobFailure(
        notes,
        result={
            "run_id": run_id,
            "mode": "funnel",
            "status": "failed",
            "notes": notes,
            "counts": dict(manifest["counts"]),
            "cost_summary": dict(stats),
            "templates_written": [],
            "run_dir": _rel_run_dir(run_id),
        },
    )


def _raise_funnel_budget(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    stats: Mapping[str, Any],
    chapter_jsons: Sequence[Mapping[str, Any]],
    started: float,
    exc: BudgetExceeded,
) -> None:
    from . import deconstruct_service as svc

    used = int(stats["local_calls"]) + int(stats["cloud_calls"])
    notes = (
        f"预算不足，本次已用 {used} 次 LLM 调用（{exc}）；"
        "拆书未完成，不产出任何模板（已完成章节已缓存，可续跑）"
    )
    manifest.update(
        status="failed",
        finished_at=svc._now_iso(),
        calls=used,
        cache_hits=int(stats["local_cache_hits"]) + int(stats["cloud_cache_hits"]),
        counts=_counts(chapter_jsons),
        cost_summary=dict(stats),
        last_error=notes,
        elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    svc._write_index(root)
    raise JobFailure(
        notes,
        result={
            "run_id": run_id, "mode": "funnel", "status": "failed", "notes": notes,
            "used_calls": used, "calls": used, "cache_hits": manifest["cache_hits"],
            "counts": dict(manifest["counts"]), "cost_summary": dict(stats),
            "templates_written": [], "run_dir": _rel_run_dir(run_id),
        },
    ) from None


def _finish_funnel_partial(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    stats: Mapping[str, Any],
    chapter_jsons: Sequence[Mapping[str, Any]],
    arc_cards: Sequence[Mapping[str, Any]],
    sampling: Mapping[str, int],
    book_hash: str,
    degraded_reason: str,
    started: float,
    notes: str,
) -> dict[str, Any]:
    from . import deconstruct_service as svc

    summary = summarize(chapter_jsons)
    counts = _counts(chapter_jsons)
    total_calls = int(stats["local_calls"]) + int(stats["cloud_calls"])
    total_hits = int(stats["local_cache_hits"]) + int(stats["cloud_cache_hits"])
    manifest.update(
        status="partial", stage="reduce", finished_at=svc._now_iso(),
        calls=total_calls, cache_hits=total_hits, counts=counts, summary=summary,
        cost_summary=dict(stats), degraded_reason=degraded_reason or notes,
        last_error=notes, elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    svc._write_index(root)
    return {
        "run_id": run_id, "mode": "funnel", "book_hash": book_hash, "status": "partial",
        "chapters": len(chapter_jsons), "arcs": len(arc_cards), "counts": counts,
        "calls": total_calls, "cache_hits": total_hits, "cost_summary": dict(stats),
        "sampling": sampling, "summary": summary, "notes": notes, "error": notes,
        "run_dir": _rel_run_dir(run_id), "templates_written": [],
    }
