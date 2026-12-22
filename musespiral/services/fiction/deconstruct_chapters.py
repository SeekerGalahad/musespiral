"""拆书实验室 · 单章节拍抽取与汇总子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...core.fiction.beats import PURPOSES, Beat, BeatSheet, validate_beats
from ...core.fiction.deconstruct import (
    HOOK_TYPES,
    TENSION_BASIS,
    classify_hooks,
    compute_tension,
    extract_structure,
    normalize_beats,
)
from ...core.tree.count import count_chars
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.ai.profiles import AIError, load_ai_config
from .beats_service import _extract_yaml_block
from .deconstruct_io import (
    CHAPTERS_SUBDIR,
    DEFAULT_TEMPERATURE,
    MAX_PROMPT_CHARS,
    MIN_CHAPTER_CHARS,
    RETRY_TEMPERATURE,
    TASK,
    ChapterBeatsError,
    DeconstructError,
    _RAW_CAP,
    _run_dir,
    _write_json,
)
from .deconstruct_source import _chapter_text

_PROMPT_TEMPLATE = """[任务]
把下面这一章小说拆成节拍（结构功能位）。只输出一个 ```yaml 代码围栏，围栏内
严格遵循[输出格式]，不要输出围栏以外的任何文字。

[输出格式]
```yaml
beats:
  - purpose: <hook|setup|turn|escalate|reveal|climax|cool_down|transition|payoff>
    summary: <这一拍在结构上起什么作用，一句话，用你自己的话>
    target_chars: <正整数，这一拍在原文里大致占多少字>
    goal: <这一拍里视角人物想要什么>
    conflict: <阻碍是什么>
    outcome: <这一拍结束时结果如何>
```

[要求]
- 拍数按原文结构自定（通常 3–8 拍），按原文出现顺序排列；
- 输出语言必须与[章节正文]一致（中文正文全部用简体中文描述，不要混入英文词句）；
- 只描述结构功能，**不复制原文句子**、不输出原文段落；
- 无法判断时少给拍，不要编造。

[章节正文]
{text}"""


def _chat(
    messages: list[dict[str, str]], *, temperature: float, chat_fn: Any = None
) -> dict[str, Any]:
    """唯一 LLM 出口（复用 chapter_digest 的治理全套——cache=True）。"""
    return gateway.chat_policed(
        messages, task=TASK, temperature=temperature, cache=True, chat_fn=chat_fn
    )


def _chat_stage(
    messages: list[dict[str, str]],
    *,
    task: str,
    temperature: float,
    cache: bool = True,
    timeout: int | None = None,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """四级漏斗各阶段统一 LLM 出口（经 gateway.chat_policed 继承缓存/路由/预算/方言门）。"""
    kwargs: dict[str, Any] = {
        "task": task,
        "temperature": temperature,
        "cache": cache,
        "chat_fn": chat_fn,
    }
    if timeout is not None:
        kwargs["timeout"] = timeout
    return gateway.chat_policed(messages, **kwargs)


def _model_name(task: str = TASK) -> str:
    """生效档案的模型名（manifest 记账用；未配置 → 空串，不编造）。"""
    return str((load_ai_config(task) or {}).get("model") or "")


def _llm_beats(
    text: str, *, chat_fn: Any, stats: dict[str, int]
) -> tuple[BeatSheet, list[list[int]], bool]:
    """单章 → (BeatSheet, evidence_spans, prompt_truncated)（解析/校验失败降温重试一次）。"""
    from . import deconstruct_service as svc

    prompt_text = text
    truncated = len(prompt_text) > MAX_PROMPT_CHARS
    if truncated:
        prompt_text = prompt_text[:MAX_PROMPT_CHARS]
    messages = [{"role": "user", "content": _PROMPT_TEMPLATE.format(text=prompt_text)}]
    raw = ""
    last_error = ""
    for temperature in (DEFAULT_TEMPERATURE, RETRY_TEMPERATURE):
        out = svc._chat(messages, temperature=temperature, chat_fn=chat_fn)
        stats["calls"] += 1
        if out.get("cache_hit"):
            stats["cache_hits"] += 1
        raw = str(out.get("text") or "")
        try:
            parsed = yaml.safe_load(_extract_yaml_block(raw))
            sheet = normalize_beats(parsed)
            if not sheet.beats:
                raise ValueError("模型输出里没有任何节拍")
            errors = [i for i in validate_beats(sheet) if i.severity == "error"]
            if errors:
                raise ValueError("; ".join(i.message for i in errors))
            return sheet, _evidence_spans(parsed), truncated
        except (yaml.YAMLError, ValueError) as exc:
            last_error = str(exc) or exc.__class__.__name__
            continue
    raise ChapterBeatsError(
        f"两次输出都无法解析成合法节拍表（{last_error}；原始输出已留存供人工查看）", raw
    )


def _raw_rows(raw: object) -> list[object]:
    """模型原始输出 → 节拍行列表。"""
    if not isinstance(raw, dict):
        return list(raw) if isinstance(raw, (list, tuple)) else []
    rows = raw.get("beats")
    return list(rows) if isinstance(rows, (list, tuple)) else []


def _evidence_spans(raw: object) -> list[list[int]]:
    """原始拍行 → 合法偏移对（缺失/非法 → 空表；绝不编造）。"""
    spans: list[list[int]] = []
    for row in _raw_rows(raw):
        if not isinstance(row, dict):
            continue
        span = row.get("evidence_span")
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            continue
        try:
            start, end = int(span[0]), int(span[1])
        except (TypeError, ValueError):
            continue
        if end > start >= 0:
            spans.append([start, end])
    return spans


def _beat_row(beat: Beat, evidence_span: list[int] | None = None) -> dict[str, Any]:
    """`Beat` → 章节 JSON 的 beat 行（四约束按需投影；与 beats/<node>.yaml 同 schema）。"""
    row: dict[str, Any] = {
        "id": beat.id,
        "purpose": beat.purpose,
        "title": beat.title,
        "summary": beat.summary,
        "target_chars": beat.target_chars,
        "goal": beat.goal,
        "conflict": beat.conflict,
        "outcome": beat.outcome,
        "delta": beat.delta,
        "handoff_to_next": beat.handoff_to_next,
        "status": beat.status,
    }
    if beat.must_include:
        row["must_include"] = list(beat.must_include)
    if beat.must_not_include:
        row["must_not_include"] = list(beat.must_not_include)
    if beat.hook_refs:
        row["hook_refs"] = list(beat.hook_refs)
    if beat.cast_refs:
        row["cast_refs"] = list(beat.cast_refs)
    if evidence_span is not None:
        row["evidence_span"] = list(evidence_span)
    return row


def _run_chapter(
    root: str | Path,
    run_id: str,
    source: Mapping[str, Any],
    row: Mapping[str, Any],
    *,
    local_text: str | None,
    chat_fn: Any,
    stats: dict[str, int],
) -> dict[str, Any]:
    """跑一章（除 BudgetExceeded 外，任何失败都落成该章的 failed/skipped）。"""
    base: dict[str, Any] = {
        "schema_version": 1,
        "index": int(row.get("index") or 0),
        "title": str(row.get("title") or ""),
        "chars": int(row.get("chars") or 0),
        "beats": [],
        "hooks": [],
        "rhythm": {"tension": [], "tension_basis": TENSION_BASIS},
        "structure": {},
        "model": _model_name(),
        "calls": 0,
        "cache_hit": False,
    }
    try:
        text = _chapter_text(source, row, local_text)
    except DeconstructError as exc:
        chapter = {**base, "status": "failed", "error": str(exc)}
        _write_chapter(root, run_id, chapter)
        return chapter
    chars = count_chars(text)
    if chars < MIN_CHAPTER_CHARS:
        chapter = {
            **base,
            "chars": chars,
            "status": "skipped",
            "note": f"正文过短（{chars} 字 < {MIN_CHAPTER_CHARS}），不送模型",
        }
        _write_chapter(root, run_id, chapter)
        return chapter
    chapter = {
        **base,
        "chars": chars,
        "structure": extract_structure(text),
        "rhythm": compute_tension(text),
        "hooks": classify_hooks(text),
    }
    before_calls, before_hits = stats["calls"], stats["cache_hits"]
    try:
        sheet, spans, truncated = _llm_beats(text, chat_fn=chat_fn, stats=stats)
    except BudgetExceeded:
        raise
    except ChapterBeatsError as exc:
        chapter.update(
            status="failed",
            error=str(exc),
            raw_output=exc.raw[:_RAW_CAP],
            calls=stats["calls"] - before_calls,
        )
        _write_chapter(root, run_id, chapter)
        return chapter
    except AIError as exc:
        chapter.update(
            status="failed",
            error=str(exc),
            calls=stats["calls"] - before_calls,
        )
        _write_chapter(root, run_id, chapter)
        return chapter
    made = stats["calls"] - before_calls
    chapter.update(
        beats=[
            _beat_row(beat, spans[i] if i < len(spans) else None)
            for i, beat in enumerate(sheet.beats)
        ],
        status="done",
        calls=made,
        cache_hit=made > 0 and (stats["cache_hits"] - before_hits) == made,
        prompt_truncated=truncated,
    )
    _write_chapter(root, run_id, chapter)
    return chapter


def _write_chapter(root: str | Path, run_id: str, chapter: Mapping[str, Any]) -> None:
    """落 `chapters/<idx>.json`（3 位零填充）。"""
    rel = f"{int(chapter.get('index') or 0):03d}.json"
    _write_json(_run_dir(root, run_id) / CHAPTERS_SUBDIR / rel, dict(chapter))


def summarize(chapters: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """逐章产物 → 汇总（节奏曲线 / 钩子分布 / 对话描写占比；纯函数、可复算）。"""
    done = [c for c in chapters if c.get("status") == "done"]
    purposes: dict[str, int] = {p: 0 for p in PURPOSES}
    hook_counts: dict[str, int] = {h: 0 for h in HOOK_TYPES}
    per_chapter: list[dict[str, Any]] = []
    dialogue_sum = 0.0
    for ch in done:
        for beat in ch.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            purpose = str(beat.get("purpose") or "")
            purposes[purpose] = purposes.get(purpose, 0) + 1
        for hook in ch.get("hooks") or []:
            if not isinstance(hook, dict):
                continue
            kind = str(hook.get("type") or "")
            hook_counts[kind] = hook_counts.get(kind, 0) + 1
        tension = [float(x) for x in ((ch.get("rhythm") or {}).get("tension") or [])]
        per_chapter.append(
            {
                "index": int(ch.get("index") or 0),
                "mean": round(sum(tension) / len(tension), 4) if tension else 0.0,
                "paragraphs": len(tension),
            }
        )
        dialogue_sum += float((ch.get("structure") or {}).get("dialogue_ratio") or 0.0)
    per_chapter.sort(key=lambda row: row["index"])
    means = [row["mean"] for row in per_chapter]
    return {
        "chapters_done": len(done),
        "chars_total": sum(int(ch.get("chars") or 0) for ch in done),
        "beats_total": sum(purposes.values()),
        "beat_purposes": purposes,
        "hook_counts": hook_counts,
        "hooks_total": sum(hook_counts.values()),
        "dialogue_ratio": round(dialogue_sum / len(done), 4) if done else 0.0,
        "tension": {
            "basis": TENSION_BASIS,
            "per_chapter_mean": per_chapter,
            "overall_mean": round(sum(means) / len(means), 4) if means else 0.0,
        },
    }
