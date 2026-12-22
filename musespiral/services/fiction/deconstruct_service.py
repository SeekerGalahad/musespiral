"""拆书实验室 · 服务编排门面（ENG-02 模块化拆分）。

保留公开契约、共享锁/活跃集、monkeypatch 钩子（`localbook_service`、`_now_iso`、
`REDUCE_TIMEOUT_SECONDS`、`_chat`、`_chat_stage`、`compute_book_hash`）以及
`run_now` / `submit_run` 总入口，其余职责分置于兄弟子模块：
`deconstruct_io.py`、`deconstruct_source.py`、`deconstruct_plan.py`、
`deconstruct_chapters.py`、`deconstruct_funnel_helpers.py`、`deconstruct_funnel.py`、
`deconstruct_templates.py`。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Mapping

from ...core.fiction.deconstruct import compute_book_hash
from ...infra.ai.gateway import BudgetExceeded
from ...infra.engine_select import get_engine_client
from ...jobs.runner import JobFailure
from ...jobs.store import now_iso as _now_iso
from .. import localbook_service
from .deconstruct_chapters import (
    _beat_row,
    _chat,
    _chat_stage,
    _evidence_spans,
    _llm_beats,
    _model_name,
    _raw_rows,
    _run_chapter,
    _write_chapter,
    summarize,
)
from .deconstruct_funnel import _run_funnel
from .deconstruct_funnel_helpers import (
    _build_reduce_prompt,
    _extract_reduce_sheet,
    _fail_funnel_cancelled,
    _format_arc_cards_input,
    _is_cancelled,
    _set_phase,
    _set_progress,
    _write_chapter_funnel,
)
from .deconstruct_io import (
    ARCS_SUBDIR,
    BEATS_CANDIDATE_FILE,
    BOOKS_CACHE_SUBDIR,
    CHAPTERS_SUBDIR,
    DECONSTRUCT_DIR,
    DEFAULT_MAX_CHAPTERS,
    DEFAULT_TEMPERATURE,
    FUNNEL_HARD_MAX_CHAPTERS,
    FUNNEL_MAP_RETRY_TEMPERATURE,
    FUNNEL_MAP_TEMPERATURE,
    HARD_MAX_CHAPTERS,
    INDEX_FILE,
    JOB_KIND,
    MANIFEST_FILE,
    MAP_PROMPT_MAX_CHARS,
    MAX_PROMPT_CHARS,
    MIN_CHAPTER_CHARS,
    MODES,
    REDUCE_GOLD_MAX_CHARS,
    REDUCE_PEAK_TOP_K,
    REDUCE_TIMEOUT_SECONDS,
    REPORT_FILE,
    RETRY_TEMPERATURE,
    RUN_ID_RE,
    SOURCE_FILE,
    TASK,
    TASK_ARC,
    TASK_MAP,
    TASK_REDUCE,
    TEMPLATES_SUBDIR,
    ChapterBeatsError,
    DeconstructBusyError,
    DeconstructError,
    RunNotFoundError,
    TemplateExistsError,
    _book_cache_dir,
    _counts,
    _load_manifest,
    _read_json,
    _read_yaml,
    _rel_run_dir,
    _run_dir,
    _sha256_text,
    _str,
    _write_json,
    _write_yaml,
    deconstruct_root,
    new_run_id,
    templates_dir,
)
from .deconstruct_plan import (
    _count_book_cache,
    _describe,
    _describe_engine_funnel,
    _describe_local_funnel,
    _estimate_cost_plan,
    _source_pointer,
    plan,
)
from .deconstruct_source import (
    _chapter_text,
    _describe_engine,
    _describe_local,
    _estimate_sampling,
    _local_meta,
    _local_rule,
    _max_chapters,
    _parse_chapter_range,
    _read_local_text,
    _resolve_mode_and_limit,
    _sampling_from_tags,
    _source_of,
)
from .deconstruct_templates import (
    _done_indexes,
    _load_chapter_json,
    _renumber,
    _run_row,
    _template_name,
    _template_rows,
    _write_index,
    discard,
    load_template,
    overview,
    run_detail,
    save_template,
)

__all__ = [
    "JOB_KIND",
    "TASK",
    "TASK_MAP",
    "TASK_ARC",
    "TASK_REDUCE",
    "DECONSTRUCT_DIR",
    "BOOKS_CACHE_SUBDIR",
    "REPORT_FILE",
    "BEATS_CANDIDATE_FILE",
    "MODES",
    "DEFAULT_MAX_CHAPTERS",
    "HARD_MAX_CHAPTERS",
    "FUNNEL_HARD_MAX_CHAPTERS",
    "MIN_CHAPTER_CHARS",
    "DeconstructError",
    "DeconstructBusyError",
    "TemplateExistsError",
    "RunNotFoundError",
    "deconstruct_root",
    "discard",
    "new_run_id",
    "overview",
    "plan",
    "run_detail",
    "run_now",
    "save_template",
    "load_template",
    "submit_run",
    "summarize",
    "templates_dir",
]

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


def run_now(
    root: str | Path,
    run_id: str,
    *,
    chat_fn: Any = None,
    runner: Any = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """执行一次拆解（job body / 测试直调）→ job.result 形状。"""
    manifest = _load_manifest(root, run_id)
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不再执行（重新 plan 一次）")
    source = manifest["source"]
    local_text: str | None = None
    if source.get("kind") == "local":
        try:
            local_text = _read_local_text(source)
        except DeconstructError as exc:
            notes = f"本地来源不可读，本次未执行任何章节: {exc}"
            manifest.update(status="failed", finished_at=_now_iso(), last_error=notes)
            _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
            _write_index(root)
            raise JobFailure(notes, result={"run_id": run_id, "status": "failed", "notes": notes}) from None
    manifest.update(status="running", started_at=_now_iso())
    manifest.pop("last_error", None)
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)

    if manifest.get("mode") == "funnel":
        return _run_funnel(
            root, run_id, manifest, source, local_text,
            chat_fn=chat_fn, runner=runner, job_id=job_id,
        )

    stats = {"calls": 0, "cache_hits": 0}
    started = time.monotonic()
    chapters: list[dict[str, Any]] = []
    try:
        for row in manifest.get("chapters") or []:
            chapters.append(
                _run_chapter(
                    root, run_id, source, row,
                    local_text=local_text, chat_fn=chat_fn, stats=stats,
                )
            )
    except BudgetExceeded as exc:
        used = stats["calls"] - stats["cache_hits"]
        notes = (
            f"预算不足，本次已用 {used} 次 LLM 调用（{exc}）；"
            "拆书未完成，不产出任何模板（已跑章节留作诊断件）"
        )
        manifest.update(
            status="failed", finished_at=_now_iso(),
            calls=stats["calls"], cache_hits=stats["cache_hits"],
            counts=_counts(chapters), last_error=notes,
            elapsed_s=round(time.monotonic() - started, 3),
        )
        _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
        _write_index(root)
        raise JobFailure(
            notes,
            result={
                "run_id": run_id, "status": "failed", "notes": notes,
                "used_calls": used, "calls": stats["calls"], "cache_hits": stats["cache_hits"],
                "counts": dict(manifest["counts"]), "templates_written": [],
                "run_dir": _rel_run_dir(run_id),
            },
        ) from None

    summary = summarize(chapters)
    counts = _counts(chapters)
    manifest.update(
        status="ready", stage="done", finished_at=_now_iso(),
        calls=stats["calls"], cache_hits=stats["cache_hits"],
        counts=counts, summary=summary, elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    _write_index(root)
    result: dict[str, Any] = {
        "run_id": run_id, "status": "ready", "chapters": len(chapters),
        "counts": counts, "calls": stats["calls"], "cache_hits": stats["cache_hits"],
        "summary": summary, "run_dir": _rel_run_dir(run_id), "templates_written": [],
    }
    if counts["done"] == 0:
        notes = f"全部 {len(chapters)} 章拆解失败（done=0）——诊断件已留 _deconstruct/ 下，不产出模板"
        manifest.update(status="failed", last_error=notes)
        _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
        raise JobFailure(notes, result={**result, "status": "failed", "notes": notes})
    return result


def submit_run(runner: Any, root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """提交拆解 job（kind=`fiction_deconstruct`）→ `{job_id, run_id}`。"""
    if _str(payload.get("mode")) == "story_bible":
        from . import bible_service
        return bible_service.submit_run(runner, root, payload)
    run_id = _str(payload.get("run_id"))
    manifest = _load_manifest(root, run_id)
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不再执行")
    raw_mode = _str(payload.get("mode"))
    if raw_mode:
        if raw_mode not in MODES:
            raise DeconstructError(f"未知 mode: {raw_mode!r}（可选 classic / funnel / auto）")
        if raw_mode in ("classic", "funnel") and manifest.get("status") == "planned":
            manifest["mode"] = raw_mode
            _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    with _ACTIVE_LOCK:
        if run_id in _ACTIVE:
            raise DeconstructBusyError("这次拆解已有正在执行的任务，请稍后再试")
        _ACTIVE.add(run_id)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return run_now(root, run_id, runner=runner, job_id=job_id)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(run_id)

    try:
        job_id = runner.submit(JOB_KIND, {"run_id": run_id}, _run)
    except BaseException:
        with _ACTIVE_LOCK:
            _ACTIVE.discard(run_id)
        raise
    return {"job_id": job_id, "run_id": run_id}
