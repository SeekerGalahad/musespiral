"""拆书实验室 · 漏斗 Stage 0/1/2 执行子模块（从 deconstruct_funnel.py 拆出，ENG-02）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...core.fiction.deconstruct import (
    DEFAULT_CARRY_TAIL_CHARS,
    TENSION_BASIS,
    build_carry_tail,
    chapter_tension_score,
    classify_hooks,
    compute_tension,
    extract_structure,
    fallback_arc_card,
    fallback_map_card,
    parse_arc_card,
    parse_map_card,
    sample_chapter_head_tail,
)
from ...core.tree.count import count_chars
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.ai.profiles import AIError
from .deconstruct_chapters import _model_name
from .deconstruct_funnel_helpers import (
    _ARC_PROMPT_TEMPLATE,
    _MAP_PROMPT_TEMPLATE,
    _fail_funnel_cancelled,
    _format_arc_cards_input,
    _is_cancelled,
    _set_phase,
    _set_progress,
    _write_chapter_funnel,
)
from .deconstruct_io import (
    ARCS_SUBDIR,
    CHAPTERS_SUBDIR,
    FUNNEL_MAP_RETRY_TEMPERATURE,
    FUNNEL_MAP_TEMPERATURE,
    MANIFEST_FILE,
    MAP_PROMPT_MAX_CHARS,
    MIN_CHAPTER_CHARS,
    TASK_ARC,
    TASK_MAP,
    DeconstructError,
    _counts,
    _read_yaml,
    _run_dir,
    _sha256_text,
    _write_json,
    _write_yaml,
)
from .deconstruct_source import _chapter_text


def _flush_funnel_progress(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    stats: Mapping[str, Any],
    chapter_jsons: Sequence[Mapping[str, Any]],
    stage: str,
) -> None:
    manifest["stage"] = stage
    manifest["counts"] = _counts(chapter_jsons)
    manifest["calls"] = int(stats["local_calls"]) + int(stats["cloud_calls"])
    manifest["cache_hits"] = int(stats["local_cache_hits"]) + int(stats["cloud_cache_hits"])
    manifest["cost_summary"] = dict(stats)
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)


def _stage0_scan(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    source: Mapping[str, Any],
    local_text: str | None,
    rows: Sequence[Mapping[str, Any]],
    stats: Mapping[str, Any],
    chapter_jsons: Sequence[Mapping[str, Any]],
    started: float,
    runner: Any,
    job_id: str | None,
) -> list[dict[str, Any]]:
    _set_phase(runner, job_id, "stage0:scanning")
    items: list[dict[str, Any]] = []
    for row in rows:
        if _is_cancelled(runner, job_id):
            raise _fail_funnel_cancelled(root, run_id, manifest, stats, chapter_jsons, started)
        idx = int(row.get("index") or 0)
        title = str(row.get("title") or f"第 {idx} 章")
        fetch_error = ""
        try:
            text = _chapter_text(source, row, local_text)
        except DeconstructError as exc:
            text = ""
            fetch_error = str(exc)
        items.append({
            "index": idx, "title": title, "text": text, "chars": count_chars(text),
            "source_sha256": _sha256_text(text),
            "structure": extract_structure(text) if text else {},
            "rhythm": compute_tension(text) if text else {"tension": [], "tension_basis": TENSION_BASIS},
            "tension_score": chapter_tension_score(text) if text else 0.0,
            "hooks": classify_hooks(text) if text else [],
            "fetch_error": fetch_error,
        })
    return items


def _stage1_map(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    cache_root: Path,
    stage0_items: Sequence[Mapping[str, Any]],
    tier_by_idx: Mapping[int, Any],
    stats: dict[str, Any],
    chapter_jsons: list[dict[str, Any]],
    planned_total: int,
    started: float,
    *,
    chat_fn: Any,
    runner: Any,
    job_id: str | None,
) -> tuple[list[dict[str, Any]], bool, str]:
    from . import deconstruct_service as svc

    total = len(stage0_items)
    _flush_funnel_progress(root, run_id, manifest, stats, chapter_jsons, "map")
    _set_progress(runner, job_id, done=0, total=planned_total, stage=f"Stage 1 逐章建卡 0/{total}")
    map_cards: list[dict[str, Any]] = []
    prev_card: dict[str, Any] | None = None
    sample_only = False
    degraded_reason = ""

    for i, item in enumerate(stage0_items, 1):
        if _is_cancelled(runner, job_id):
            raise _fail_funnel_cancelled(root, run_id, manifest, stats, chapter_jsons, started)
        idx = int(item["index"])
        tier = tier_by_idx[idx].tier if idx in tier_by_idx else "body"
        t_score = float(item["tension_score"])
        src_sha = str(item["source_sha256"])
        cache_path = cache_root / CHAPTERS_SUBDIR / f"{idx:04d}.map.yaml"
        cached = _read_yaml(cache_path)
        cache_hit = False

        if (
            isinstance(cached, dict)
            and cached.get("source_sha256") == src_sha
            and cached.get("degraded") is False
            and isinstance(cached.get("summary"), str)
            and cached["summary"].strip()
        ):
            card = dict(cached)
            card.setdefault("value_shift", "")
            card.setdefault("payoff_or_setup", "transition")
            card.setdefault("arc_shift", False)
            card["tier"] = tier
            card["tension_score"] = t_score
            stats["local_cache_hits"] += 1
            cache_hit = True
        else:
            if item["fetch_error"] or item["chars"] < MIN_CHAPTER_CHARS or sample_only:
                card = fallback_map_card(
                    item["text"], chapter_index=idx, title=item["title"], tier=tier,
                    tension_score=t_score, source_sha256=src_sha,
                    structure=item["structure"], hooks=item["hooks"],
                )
                stats["degraded_chapters"] += 1
            else:
                carry_tail = build_carry_tail(prev_card, max_chars=DEFAULT_CARRY_TAIL_CHARS) or "（无）"
                prompt_text = sample_chapter_head_tail(str(item["text"]), max_chars=MAP_PROMPT_MAX_CHARS)
                messages = [{"role": "user", "content": _MAP_PROMPT_TEMPLATE.format(
                    carry_tail=carry_tail, title=item["title"], text=prompt_text,
                )}]
                parsed_card: dict[str, Any] | None = None
                for attempt, temp in enumerate((FUNNEL_MAP_TEMPERATURE, FUNNEL_MAP_RETRY_TEMPERATURE)):
                    try:
                        out = svc._chat_stage(messages, task=TASK_MAP, temperature=temp, cache=True, chat_fn=chat_fn)
                    except BudgetExceeded:
                        raise
                    except AIError as exc:
                        sample_only = True
                        stats["sample_only"] = True
                        degraded_reason = f"本地小模型端点不可用，已降级为 sample_only 模式: {exc}"
                        break
                    stats["local_cache_hits" if out.get("cache_hit") else "local_calls"] += 1
                    try:
                        parsed_card = parse_map_card(
                            str(out.get("text") or ""), chapter_index=idx, title=item["title"],
                            tier=tier, tension_score=t_score, source_sha256=src_sha,
                        )
                        break
                    except (yaml.YAMLError, ValueError):
                        if attempt == 0:
                            gateway.drop_cached(messages, task=TASK_MAP, temperature=temp)
                if parsed_card is not None:
                    card = parsed_card
                else:
                    card = fallback_map_card(
                        item["text"], chapter_index=idx, title=item["title"], tier=tier,
                        tension_score=t_score, source_sha256=src_sha,
                        structure=item["structure"], hooks=item["hooks"],
                    )
                    stats["degraded_chapters"] += 1
            _write_yaml(cache_path, card)

        prev_card = card
        map_cards.append(card)
        ch_status = "skipped" if item["chars"] < MIN_CHAPTER_CHARS and not item["fetch_error"] else "done"
        ch_json: dict[str, Any] = {
            "schema_version": 1, "index": idx, "title": item["title"], "chars": item["chars"],
            "tier": tier, "tension_score": t_score, "status": ch_status, "beats": [],
            "hooks": item["hooks"], "rhythm": item["rhythm"], "structure": item["structure"],
            "map_card": {
                "summary": card.get("summary", ""), "characters": card.get("characters", []),
                "conflict_type": card.get("conflict_type", ""), "end_hook": card.get("end_hook", ""),
                "value_shift": card.get("value_shift", ""),
                "payoff_or_setup": card.get("payoff_or_setup", "transition"),
                "arc_shift": bool(card.get("arc_shift", False)),
                "degraded": bool(card.get("degraded", False)),
            },
            "model": _model_name(TASK_MAP),
            "calls": 0 if cache_hit else (0 if sample_only else 1),
            "cache_hit": cache_hit,
        }
        _write_chapter_funnel(root, run_id, ch_json)
        chapter_jsons.append(ch_json)
        if i == 1 or i % 2 == 0 or i == total:
            _flush_funnel_progress(root, run_id, manifest, stats, chapter_jsons, "map")
            _set_progress(runner, job_id, done=i, total=planned_total, stage=f"Stage 1 逐章建卡 {i}/{total}")
    return map_cards, sample_only, degraded_reason


def _stage2_arcs(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    cache_root: Path,
    arcs: Sequence[Any],
    card_by_idx: Mapping[int, Mapping[str, Any]],
    stats: dict[str, Any],
    chapter_jsons: Sequence[Mapping[str, Any]],
    total: int,
    planned_total: int,
    sample_only: bool,
    degraded_reason: str,
    started: float,
    *,
    chat_fn: Any,
    runner: Any,
    job_id: str | None,
) -> tuple[list[dict[str, Any]], str]:
    from . import deconstruct_service as svc

    _flush_funnel_progress(root, run_id, manifest, stats, chapter_jsons, "arc")
    _set_progress(runner, job_id, done=total, total=planned_total, stage=f"Stage 2 单元聚合 0/{len(arcs)}")
    arc_cards: list[dict[str, Any]] = []
    for a_i, arc in enumerate(arcs, 1):
        if _is_cancelled(runner, job_id):
            raise _fail_funnel_cancelled(root, run_id, manifest, stats, chapter_jsons, started)
        arc_map_cards = [card_by_idx[c_idx] for c_idx in arc.chapter_indices if c_idx in card_by_idx]
        arc_sha256 = _sha256_text("\n".join(
            f"{c.get('chapter_index')}|{c.get('source_sha256')}|{c.get('summary')}" for c in arc_map_cards
        ))
        arc_cache_path = cache_root / ARCS_SUBDIR / f"arc_{arc.arc_index:03d}.yaml"
        cached_arc = _read_yaml(arc_cache_path)

        if (
            isinstance(cached_arc, dict)
            and cached_arc.get("arc_sha256") == arc_sha256
            and cached_arc.get("degraded") is False
            and isinstance(cached_arc.get("progression_summary"), str)
            and cached_arc["progression_summary"].strip()
        ):
            arc_card = dict(cached_arc)
            stats["local_cache_hits"] += 1
        elif sample_only:
            arc_card = fallback_arc_card(arc_map_cards, arc=arc, arc_sha256=arc_sha256)
            stats["degraded_arcs"] += 1
            _write_yaml(arc_cache_path, arc_card)
        else:
            messages = [{"role": "user", "content": _ARC_PROMPT_TEMPLATE.format(
                start_chapter=arc.start_chapter, end_chapter=arc.end_chapter,
                cards_block=_format_arc_cards_input(arc_map_cards),
            )}]
            parsed_arc: dict[str, Any] | None = None
            for attempt, temp in enumerate((FUNNEL_MAP_TEMPERATURE, FUNNEL_MAP_RETRY_TEMPERATURE)):
                try:
                    out = svc._chat_stage(messages, task=TASK_ARC, temperature=temp, cache=True, chat_fn=chat_fn)
                except BudgetExceeded:
                    raise
                except AIError as exc:
                    sample_only = True
                    stats["sample_only"] = True
                    if not degraded_reason:
                        degraded_reason = f"本地小模型端点不可用，单元聚合已降级: {exc}"
                    break
                stats["local_cache_hits" if out.get("cache_hit") else "local_calls"] += 1
                try:
                    parsed_arc = parse_arc_card(str(out.get("text") or ""), arc=arc, arc_sha256=arc_sha256)
                    break
                except (yaml.YAMLError, ValueError):
                    if attempt == 0:
                        gateway.drop_cached(messages, task=TASK_ARC, temperature=temp)
            if parsed_arc is not None:
                arc_card = parsed_arc
            else:
                arc_card = fallback_arc_card(arc_map_cards, arc=arc, arc_sha256=arc_sha256)
                stats["degraded_arcs"] += 1
            _write_yaml(arc_cache_path, arc_card)

        arc_cards.append(arc_card)
        _flush_funnel_progress(root, run_id, manifest, stats, chapter_jsons, "arc")
        _set_progress(
            runner, job_id, done=total + a_i, total=planned_total,
            stage=f"Stage 2 单元聚合 {a_i}/{len(arcs)}",
        )
    return arc_cards, degraded_reason
