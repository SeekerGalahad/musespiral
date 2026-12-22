"""拆书实验室 · 零费用计划与漏斗成本预算子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from ...core.fiction.deconstruct import (
    chapter_tension_score,
    classify_chapter_tiers,
    segment_story_arcs,
)
from ...core.localbook import chapters as lb_chapters
from ...core.localbook.reader import slice_chapter
from ...core.tree.count import count_chars
from ...infra.ai import budget as ai_budget, usage as ai_usage
from ...infra.ai.profiles import (
    is_local_endpoint,
    load_ai_config,
    resolve_profile_name,
)
from ...infra.bookengine import BookEngineUnavailable
from ...infra.engine_select import get_engine_client
from .deconstruct_chapters import _model_name
from .deconstruct_io import (
    ARCS_SUBDIR,
    CHAPTERS_SUBDIR,
    FUNNEL_HARD_MAX_CHAPTERS,
    MANIFEST_FILE,
    MIN_CHAPTER_CHARS,
    REDUCE_PEAK_TOP_K,
    SOURCE_FILE,
    TASK_MAP,
    TASK_REDUCE,
    DeconstructError,
    _book_cache_dir,
    _read_yaml,
    _run_dir,
    _str,
    _write_json,
    new_run_id,
)
from .deconstruct_source import (
    _describe_engine,
    _describe_local,
    _estimate_sampling,
    _local_meta,
    _local_rule,
    _parse_chapter_range,
    _resolve_mode_and_limit,
    _sampling_from_tags,
)


def _describe_local_funnel(
    meta: Mapping[str, Any],
    max_chapters: int,
    *,
    chapter_start: int | None = None,
    chapter_end: int | None = None,
) -> tuple[str, str, list[dict[str, Any]], int, dict[str, int]]:
    """本地 TXT 漏斗模式计划：整书只读一次 + 可选章节区间过滤 + Stage 0 确定性采样。"""
    from . import deconstruct_service as svc

    path = Path(str(meta.get("path") or ""))
    try:
        text, _info = svc.localbook_service.read_book_text(path)
    except OSError as exc:
        raise DeconstructError(f"本地书读取失败: {exc}") from None
    chapters, structure, hits = lb_chapters.parse_with_rule(text, _local_rule(meta))
    chapters_total = len(chapters)
    if chapter_start is not None:
        chapters = [ch for ch in chapters if int(ch["n"]) >= chapter_start]
    if chapter_end is not None:
        chapters = [ch for ch in chapters if int(ch["n"]) <= chapter_end]
    limit = FUNNEL_HARD_MAX_CHAPTERS if max_chapters == 0 else min(max_chapters, FUNNEL_HARD_MAX_CHAPTERS)
    rows: list[dict[str, Any]] = []
    tension_stats: list[dict[str, Any]] = []
    for ch in chapters[:limit]:
        sliced = slice_chapter(text, int(ch["start"]), int(ch["end"]))
        content = str(sliced["content"])
        t_score = chapter_tension_score(content)
        idx = int(ch["n"])
        rows.append(
            {
                "index": idx,
                "title": str(ch["title"]),
                "start": int(ch["start"]),
                "end": int(ch["end"]),
                "chars": count_chars(content),
                "tension_score": t_score,
            }
        )
        tension_stats.append({"index": idx, "tension_score": t_score})
    if not rows:
        raise DeconstructError("本地书切不出任何章节（文件为空或章节区间无匹配）")
    tags = classify_chapter_tiers(tension_stats)
    arcs = segment_story_arcs(tension_stats)
    sampling = _sampling_from_tags(tags, len(arcs))
    if structure == "chapters":
        return "chapters", "", rows, chapters_total, sampling
    notes = (
        f"未识别章节结构（四族正则命中 {hits} 章 < 3），已按 "
        f"{lb_chapters.DEFAULT_CHUNK_CHARS} 字切块——节拍边界不可靠，模板质量自行判断"
    )
    return "fallback_chunks", notes, rows, chapters_total, sampling


def _describe_engine_funnel(
    source: Mapping[str, Any],
    max_chapters: int,
    *,
    chapter_start: int | None = None,
    chapter_end: int | None = None,
) -> tuple[str, str, list[dict[str, Any]], int, dict[str, int]]:
    """bookengine 漏斗模式计划：仅拉取目录 TOC 估算（支持 chapter_start/chapter_end 过滤）。"""
    from . import deconstruct_service as svc
    client = svc.get_engine_client()
    source_url, book_url = source["sourceUrl"], source["bookUrl"]
    try:
        toc = client.toc(source_url, book_url)
    except BookEngineUnavailable as exc:
        raise DeconstructError(f"书源不可达（目录取不到）: {exc}") from None
    chapters = [c for c in (toc.get("chapters") or []) if isinstance(c, dict) and c.get("url")]
    if not chapters:
        raise DeconstructError("书源目录为空（这本书没有可拆的章节）")
    chapters_total = len(chapters)
    indexed = [(i, ch) for i, ch in enumerate(chapters, 1)]
    if chapter_start is not None:
        indexed = [(i, ch) for i, ch in indexed if i >= chapter_start]
    if chapter_end is not None:
        indexed = [(i, ch) for i, ch in indexed if i <= chapter_end]
    limit = FUNNEL_HARD_MAX_CHAPTERS if max_chapters == 0 else min(max_chapters, FUNNEL_HARD_MAX_CHAPTERS)
    rows: list[dict[str, Any]] = []
    for i, ch in indexed[:limit]:
        rows.append(
            {
                "index": i,
                "title": str(ch.get("title") or f"第 {i} 章"),
                "url": str(ch["url"]),
                "chars": 0,
            }
        )
    if not rows:
        raise DeconstructError("书源目录在指定章节区间内没有可拆章节")
    sampling = _estimate_sampling(len(rows))
    if len(chapters) < 3:
        return (
            "fallback_chunks",
            f"书源目录只有 {len(chapters)} 章（< 3）——节拍边界参考价值有限",
            rows,
            chapters_total,
            sampling,
        )
    return "chapters", "", rows, chapters_total, sampling


def _count_book_cache(root: str | Path, book_hash: str) -> tuple[int, int]:
    """统计 `<root>/_deconstruct/books/<book_hash>/` 中已有有效（非降级）缓存数量。"""
    cache_root = _book_cache_dir(root, book_hash)
    ch_hits = 0
    ch_dir = cache_root / CHAPTERS_SUBDIR
    if ch_dir.is_dir():
        for path in ch_dir.glob("*.map.yaml"):
            data = _read_yaml(path)
            if isinstance(data, dict) and data.get("degraded") is False and data.get("summary"):
                ch_hits += 1
    arc_hits = 0
    arc_dir = cache_root / ARCS_SUBDIR
    if arc_dir.is_dir():
        for path in arc_dir.glob("arc_*.yaml"):
            data = _read_yaml(path)
            if isinstance(data, dict) and data.get("degraded") is False and data.get("progression_summary"):
                arc_hits += 1
    return ch_hits, arc_hits


def _estimate_cost_plan(
    root: str | Path,
    book_hash: str,
    n_chapters: int,
    sampling: Mapping[str, int],
) -> dict[str, Any]:
    """漏斗模式分层算力预算（区分本地零边际调用与云端精简调用）。"""
    from . import deconstruct_service as svc

    map_cfg = load_ai_config(TASK_MAP) or {}
    reduce_cfg = load_ai_config(TASK_REDUCE) or {}
    local_profile = resolve_profile_name(TASK_MAP) or ""
    cloud_profile = resolve_profile_name(TASK_REDUCE) or ""
    map_configured = bool(map_cfg.get("base_url") and map_cfg.get("model"))
    cached_ch, cached_arcs = _count_book_cache(root, book_hash)
    local_cached_hits = cached_ch + cached_arcs
    n_arcs = int(sampling.get("raptor_arcs") or 0)
    fallback_mode = "none" if map_configured else "sample_only"
    local_calls = 0 if fallback_mode == "sample_only" else max(0, (n_chapters + n_arcs) - local_cached_hits)
    cloud_calls = 1
    gold_n = int(sampling.get("gold_chapters") or 0)
    peak_n = int(sampling.get("peak_chapters") or 0)
    est_tokens_in = min(
        30_000,
        gold_n * 3000 + n_arcs * 250 + min(REDUCE_PEAK_TOP_K, peak_n) * 300,
    )
    est_cost_cny = 0.0 if is_local_endpoint(reduce_cfg) else round(est_tokens_in / 1000.0 * 0.015, 2)
    day = svc._now_iso()[:10]
    today = ai_usage.today_summary(day)
    budget_cfg = ai_budget.load()
    warnings: list[str] = []
    if local_calls > 0:
        map_is_local = is_local_endpoint(map_cfg)
        map_usage = ai_usage.task_summary(TASK_MAP, day)
        ok_map, reason_map = ai_budget.check(
            TASK_MAP, today, task_usage=map_usage, data=budget_cfg, is_local=map_is_local
        )
        if not ok_map and reason_map:
            warnings.append(reason_map)
        else:
            map_limits = ai_budget.limits_for(TASK_MAP, budget_cfg, is_local=map_is_local)
            used_map = int(map_usage.get("calls") or 0)
            if used_map + local_calls > map_limits["daily_calls"]:
                warnings.append(
                    f"任务 {TASK_MAP} 本轮预计 {local_calls} 次调用（今日已用 {used_map}/上限 {map_limits['daily_calls']} 次），可能触发日预算上限"
                )
    if cloud_calls > 0:
        reduce_is_local = is_local_endpoint(reduce_cfg)
        reduce_usage = ai_usage.task_summary(TASK_REDUCE, day)
        ok_reduce, reason_reduce = ai_budget.check(
            TASK_REDUCE, today, task_usage=reduce_usage, data=budget_cfg, is_local=reduce_is_local
        )
        if not ok_reduce and reason_reduce:
            warnings.append(reason_reduce)
    return {
        "local_calls": local_calls,
        "local_profile": local_profile,
        "local_cached_hits": local_cached_hits,
        "cloud_calls": cloud_calls,
        "cloud_profile": cloud_profile,
        "estimated_cloud_tokens_in": est_tokens_in,
        "estimated_cost_cny": est_cost_cny,
        "fallback_mode": fallback_mode,
        "budget_ok": not warnings,
        "budget_warning": "；".join(warnings) if warnings else None,
    }


def _describe(root: str | Path, source: Mapping[str, Any], max_chapters: int) -> tuple[str, str, list[dict[str, Any]]]:
    """来源 → 章节描述（零 LLM；I/O 只在引擎与本地文件）。"""
    from . import deconstruct_service as svc
    if source["kind"] == "local":
        return _describe_local(svc._local_meta(str(source["book_id"])), max_chapters)
    return _describe_engine(source, max_chapters)


def _source_pointer(source: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], created_at: str) -> str:
    """`source.md`：来源指针——只记地址与计划，不复制原文。"""
    lines = [
        "# 拆书来源（指针，不含原文）",
        "",
        f"- 来源类型：{'书源' if source.get('kind') == 'bookengine' else '本地书籍'}",
    ]
    if source.get("kind") == "bookengine":
        lines.append(f"- 源地址（sourceUrl）：{source.get('sourceUrl')}")
        lines.append(f"- 书籍地址（bookUrl）：{source.get('bookUrl')}")
    else:
        lines.append(f"- 本地书 id：{source.get('book_id')}")
        lines.append(f"- 本地文件：{source.get('path')}")
    lines += [
        f"- 计划章节数：{len(rows)}",
        f"- 创建于：{created_at}",
        "",
    ]
    return "\n".join(lines)


def plan(root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """零费用计划（零 LLM）：识别章节结构、估算调用与成本、落 manifest + source.md。"""
    from . import deconstruct_service as svc

    if _str(payload.get("mode")) == "story_bible":
        from . import bible_service
        return bible_service.plan(root, payload)
    source = svc._source_of(payload)
    mode, max_chapters = _resolve_mode_and_limit(payload)
    book_hash = svc.compute_book_hash(source)
    run_id = new_run_id(root)
    created_at = svc._now_iso()

    if mode == "funnel":
        ch_start, ch_end = _parse_chapter_range(payload)
        if source["kind"] == "local":
            structure, notes, rows, chapters_total, sampling = _describe_local_funnel(
                svc._local_meta(str(source["book_id"])), max_chapters,
                chapter_start=ch_start, chapter_end=ch_end,
            )
        else:
            structure, notes, rows, chapters_total, sampling = _describe_engine_funnel(
                source, max_chapters, chapter_start=ch_start, chapter_end=ch_end,
            )
        cost_plan = _estimate_cost_plan(root, book_hash, len(rows), sampling)
        planned_calls = int(cost_plan["local_calls"]) + int(cost_plan["cloud_calls"])
        chars_total = sum(int(row.get("chars") or 0) for row in rows)
        manifest: dict[str, Any] = {
            "schema_version": 1, "run_id": run_id, "mode": "funnel", "book_hash": book_hash,
            "status": "planned", "created_at": created_at, "source": source,
            "structure": structure, "notes": notes, "max_chapters": max_chapters,
            "chapter_start": ch_start, "chapter_end": ch_end, "chapters_total": chapters_total,
            "chapters": [dict(row) for row in rows], "sampling": sampling, "cost_plan": cost_plan,
            "planned_calls": planned_calls, "chars_total": chars_total,
            "calls": 0, "cache_hits": 0, "counts": {"done": 0, "failed": 0, "skipped": 0},
            "model": _model_name(TASK_REDUCE), "adopted_templates": [],
        }
        run_path = _run_dir(root, run_id)
        (run_path / CHAPTERS_SUBDIR).mkdir(parents=True, exist_ok=True)
        _write_json(run_path / MANIFEST_FILE, manifest)
        (run_path / SOURCE_FILE).write_text(_source_pointer(source, rows, created_at), encoding="utf-8")
        svc._write_index(root)
        return {
            "ok": True, "run_id": run_id, "mode": "funnel", "book_hash": book_hash,
            "book_title": str(source.get("label") or ""), "structure": structure, "notes": notes,
            "chapters": len(rows), "chapters_total": chapters_total, "calls": planned_calls,
            "chars_total": chars_total, "chapter_rows": rows, "sampling": sampling,
            "cost_plan": cost_plan, "status": "planned",
        }

    structure, notes, rows = _describe(root, source, max_chapters)
    planned_calls = sum(1 for row in rows if int(row.get("chars") or 0) >= MIN_CHAPTER_CHARS)
    manifest = {
        "schema_version": 1, "run_id": run_id, "mode": "classic", "book_hash": book_hash,
        "status": "planned", "created_at": created_at, "source": source,
        "structure": structure, "notes": notes, "max_chapters": max_chapters,
        "chapters": [dict(row) for row in rows], "planned_calls": planned_calls,
        "chars_total": sum(int(row.get("chars") or 0) for row in rows),
        "calls": 0, "cache_hits": 0, "counts": {"done": 0, "failed": 0, "skipped": 0},
        "model": _model_name(), "adopted_templates": [],
    }
    run_path = _run_dir(root, run_id)
    (run_path / CHAPTERS_SUBDIR).mkdir(parents=True, exist_ok=True)
    _write_json(run_path / MANIFEST_FILE, manifest)
    (run_path / SOURCE_FILE).write_text(_source_pointer(source, rows, created_at), encoding="utf-8")
    svc._write_index(root)
    return {
        "ok": True, "run_id": run_id, "mode": "classic", "book_hash": book_hash,
        "structure": structure, "notes": notes, "chapters": len(rows),
        "calls": planned_calls, "chars_total": manifest["chars_total"],
        "chapter_rows": rows, "status": "planned",
    }
