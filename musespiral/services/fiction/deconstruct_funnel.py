"""拆书实验室 · 四级混合算力漏斗编排入口与 Stage 3 Reduce（ENG-02）。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping

import yaml

from ...core.fiction.beats import BeatSheet, sheet_from_yaml, sheet_to_yaml, validate_beats
from ...core.fiction.deconstruct import classify_chapter_tiers, segment_story_arcs
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.ai.profiles import AIError
from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write
from .deconstruct_chapters import summarize
from .deconstruct_funnel_helpers import (
    _REDUCE_PROMPT_TEMPLATE,
    _build_reduce_prompt,
    _extract_reduce_sheet,
    _fail_funnel_cancelled,
    _finish_funnel_partial,
    _is_cancelled,
    _raise_funnel_budget,
    _set_progress,
)
from .deconstruct_funnel_stages import (
    _flush_funnel_progress,
    _stage0_scan,
    _stage1_map,
    _stage2_arcs,
)
from .deconstruct_io import (
    BEATS_CANDIDATE_FILE,
    DEFAULT_TEMPERATURE,
    MANIFEST_FILE,
    REDUCE_PEAK_TOP_K,
    REPORT_FILE,
    RETRY_TEMPERATURE,
    TASK_REDUCE,
    _book_cache_dir,
    _counts,
    _read_json,
    _rel_run_dir,
    _run_dir,
    _sha256_text,
    _write_json,
)
from .deconstruct_source import _sampling_from_tags


def _run_funnel(
    root: str | Path,
    run_id: str,
    manifest: dict[str, Any],
    source: Mapping[str, Any],
    local_text: str | None,
    *,
    chat_fn: Any = None,
    runner: Any = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """四级混合算力漏斗编排：Stage 0 → Stage 1 Map → Stage 2 RAPTOR Arc → Stage 3 Reduce。"""
    from . import deconstruct_service as svc

    started = time.monotonic()
    book_hash = str(manifest.get("book_hash") or svc.compute_book_hash(source))
    manifest["book_hash"] = book_hash
    cache_root = _book_cache_dir(root, book_hash)
    rows = list(manifest.get("chapters") or [])
    total = len(rows)
    stats: dict[str, Any] = {
        "local_calls": 0, "local_cache_hits": 0, "cloud_calls": 0, "cloud_cache_hits": 0,
        "degraded_chapters": 0, "degraded_arcs": 0, "sample_only": False,
    }
    chapter_jsons: list[dict[str, Any]] = []
    arc_cards: list[dict[str, Any]] = []
    degraded_reason = ""

    stage0_items = _stage0_scan(
        root, run_id, manifest, source, local_text, rows, stats, chapter_jsons, started, runner, job_id,
    )
    tension_curve = [{"index": it["index"], "tension_score": it["tension_score"]} for it in stage0_items]
    tier_tags = classify_chapter_tiers(tension_curve)
    tier_by_idx = {tag.index: tag for tag in tier_tags}
    arcs = segment_story_arcs(tension_curve)
    sampling = _sampling_from_tags(tier_tags, len(arcs))
    manifest.update(sampling=sampling, arcs_count=len(arcs), chars_total=sum(it["chars"] for it in stage0_items), stage="scan")
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)

    planned_total = max(1, total + len(arcs) + 1)
    try:
        map_cards, sample_only, degraded_reason = _stage1_map(
            root, run_id, manifest, cache_root, stage0_items, tier_by_idx, stats,
            chapter_jsons, planned_total, started, chat_fn=chat_fn, runner=runner, job_id=job_id,
        )
        arc_shifts = [bool(c.get("arc_shift", False)) for c in map_cards]
        if any(arc_shifts):
            arcs = segment_story_arcs(tension_curve, arc_shifts=arc_shifts)
            sampling = _sampling_from_tags(tier_tags, len(arcs))
            manifest.update(sampling=sampling, arcs_count=len(arcs))
            _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)

        planned_total = max(1, total + len(arcs) + 1)
        card_by_idx = {int(c["chapter_index"]): c for c in map_cards}
        arc_cards, degraded_reason = _stage2_arcs(
            root, run_id, manifest, cache_root, arcs, card_by_idx, stats, chapter_jsons,
            total, planned_total, sample_only, degraded_reason, started,
            chat_fn=chat_fn, runner=runner, job_id=job_id,
        )

        _flush_funnel_progress(root, run_id, manifest, stats, chapter_jsons, "reduce")
        _set_progress(runner, job_id, done=total + len(arcs), total=planned_total, stage="Stage 3 终稿合成")
        if _is_cancelled(runner, job_id):
            raise _fail_funnel_cancelled(root, run_id, manifest, stats, chapter_jsons, started)

        gold_items = [it for it in stage0_items if tier_by_idx[it["index"]].tier == "gold"]
        peak_items = sorted(
            [it for it in stage0_items if tier_by_idx[it["index"]].tier == "peak"],
            key=lambda it: (-float(it["tension_score"]), int(it["index"])),
        )[:REDUCE_PEAK_TOP_K]
        reduce_sha256 = _sha256_text("\n".join([
            _REDUCE_PROMPT_TEMPLATE,
            *[f"g:{it['index']}:{it['source_sha256']}" for it in gold_items],
            *[f"a:{a.get('arc_index')}:{a.get('arc_sha256')}:{a.get('progression_summary')}" for a in arc_cards],
            *[f"p:{it['index']}:{it['source_sha256']}:{(card_by_idx.get(it['index']) or {}).get('summary', '')}" for it in peak_items],
        ]))
        reduce_cache_path = cache_root / f"reduce_{reduce_sha256[7:23]}.json"
        brief = f"拆自 {source.get('label') or run_id}"
        report_md, beats_yaml_text = "", ""
        cached_reduce = _read_json(reduce_cache_path)
        if (
            isinstance(cached_reduce, dict)
            and cached_reduce.get("reduce_sha256") == reduce_sha256
            and isinstance(cached_reduce.get("beats_yaml"), str)
            and cached_reduce["beats_yaml"].strip()
        ):
            try:
                cached_sheet = sheet_from_yaml(cached_reduce["beats_yaml"])
                if cached_sheet.beats and not [i for i in validate_beats(cached_sheet) if i.severity == "error"]:
                    report_md = str(cached_reduce.get("report") or "")
                    beats_yaml_text = cached_reduce["beats_yaml"]
                    stats["cloud_cache_hits"] += 1
            except (yaml.YAMLError, ValueError):
                report_md, beats_yaml_text = "", ""

        if not beats_yaml_text:
            messages = [{"role": "user", "content": _build_reduce_prompt(
                book_title=str(source.get("label") or run_id), total_chapters=total, sampling=sampling,
                gold_items=gold_items, arc_cards=arc_cards, peak_items=peak_items, card_by_idx=card_by_idx,
            )}]
            last_error, raw_reduce = "", ""
            validated_sheet: BeatSheet | None = None
            reduce_timeout = int(manifest.get("reduce_timeout") or svc.REDUCE_TIMEOUT_SECONDS)
            for attempt, temp in enumerate((DEFAULT_TEMPERATURE, RETRY_TEMPERATURE)):
                try:
                    out = svc._chat_stage(
                        messages, task=TASK_REDUCE, temperature=temp, cache=True,
                        timeout=reduce_timeout, chat_fn=chat_fn,
                    )
                except BudgetExceeded:
                    raise
                except (AIError, TimeoutError) as exc:
                    return _finish_funnel_partial(
                        root, run_id, manifest, stats, chapter_jsons, arc_cards, sampling, book_hash,
                        degraded_reason, started,
                        f"Stage 3 Reduce 调用失败或超时（已完成 Map 与 Arc 产物已保留）: {exc}",
                    )
                stats["cloud_cache_hits" if out.get("cache_hit") else "cloud_calls"] += 1
                raw_reduce = str(out.get("text") or "")
                try:
                    validated_sheet = _extract_reduce_sheet(raw_reduce, brief=brief)
                    break
                except (yaml.YAMLError, ValueError) as exc:
                    last_error = str(exc) or exc.__class__.__name__
                    if attempt == 0:
                        gateway.drop_cached(messages, task=TASK_REDUCE, temperature=temp)
            if validated_sheet is None:
                return _finish_funnel_partial(
                    root, run_id, manifest, stats, chapter_jsons, arc_cards, sampling, book_hash,
                    degraded_reason, started,
                    f"Stage 3 Reduce 两次输出均未通过节拍表校验（{last_error}；已完成 Map 与 Arc 产物已保留）",
                )
            report_md = raw_reduce.strip() + "\n"
            beats_yaml_text = sheet_to_yaml(validated_sheet)
            _write_json(reduce_cache_path, {
                "reduce_sha256": reduce_sha256, "report": report_md,
                "beats_yaml": beats_yaml_text, "created_at": svc._now_iso(),
            })
    except BudgetExceeded as exc:
        _raise_funnel_budget(root, run_id, manifest, stats, chapter_jsons, started, exc)

    run_path = _run_dir(root, run_id)
    _atomic_write(run_path / REPORT_FILE, report_md.encode("utf-8"))
    _atomic_write(run_path / BEATS_CANDIDATE_FILE, beats_yaml_text.encode("utf-8"))
    summary, counts = summarize(chapter_jsons), _counts(chapter_jsons)
    total_calls = int(stats["local_calls"]) + int(stats["cloud_calls"])
    total_hits = int(stats["local_cache_hits"]) + int(stats["cloud_cache_hits"])
    artifacts = {
        "report": f"{_rel_run_dir(run_id)}/{REPORT_FILE}",
        "beats_candidate": f"{_rel_run_dir(run_id)}/{BEATS_CANDIDATE_FILE}",
    }
    manifest.update(
        status="ready", stage="done", finished_at=svc._now_iso(), calls=total_calls,
        cache_hits=total_hits, counts=counts, summary=summary, cost_summary=dict(stats),
        degraded_reason=degraded_reason, reduce_sha256=reduce_sha256, artifacts=artifacts,
        elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(run_path / MANIFEST_FILE, manifest)
    svc._write_index(root)
    _set_progress(runner, job_id, done=planned_total, total=planned_total, stage="完成")
    return {
        "run_id": run_id, "mode": "funnel", "book_hash": book_hash, "status": "ready",
        "chapters": len(chapter_jsons), "arcs": len(arc_cards), "counts": counts,
        "calls": total_calls, "cache_hits": total_hits, "cost_summary": dict(stats),
        "sampling": sampling, "artifacts": artifacts, "summary": summary,
        "run_dir": _rel_run_dir(run_id), "templates_written": [],
    }
