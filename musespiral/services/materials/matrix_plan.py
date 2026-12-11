"""证据矩阵执行器（P2-2，L3）——绕过 interp 纯引擎的专用执行路径。

设计 §2.1 步骤 2：`plan["plan"] == evidence_matrix_v1` 时 `_execute` 分流到本模块，
直接经 `gateway.chat_policed` + `gateway.drop_cached` 完成 Map 抽取、坏 YAML 降温
重试、L2 确定性核验与可选综述，再把 matrix 原子落 `<run_dir>/matrix.json`，返回与
interp 同形的 RunResult 交 `_finish_and_persist` 落盘。**不改 interp 纯引擎**；本模块
只组装上下文——指令模板来自 `plans_builtin`（已受 F45 方言守门），自身不含任何提示词
模板文本，仅以换行拼接。materials.jsonl 全程零写，写面仍唯 `adopt`。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from ...core.agent import budgets
from ...core.agent.interp import STATUS_BUDGET_STOPPED, STATUS_DONE
from ...core.materials import evidence_matrix as matrix_core
from ...infra.ai.gateway import BudgetExceeded, chat_policed, drop_cached
from ...infra.ai.profiles import AIError
from ...infra.storage.filesystem import atomic_write_bytes
from .. import material_body, materials_service, sources_service
from . import highlights_service

EVIDENCE_TASK = "evidence_extract"
SUMMARY_TASK = "agent_synthesize"
MATRIX_FILE = "matrix.json"
MATRIX_TEMPERATURE = 0.6
MATRIX_RETRY_TEMPERATURE = 0.1
MATRIX_CONTEXT_CHARS = 4000
MATRIX_HIGHLIGHTS_MAX = 20

ChatFn = Callable[..., Any]


def _is_true(value: Any) -> bool:
    """include_summary 参数（"1"/"0"/true/false）→ 布尔；缺省 None 视为真。"""
    return str(value).strip().lower() not in ("0", "false", "no", "")


def _affordable(budget: dict[str, Any], used: dict[str, int], step: dict[str, Any]) -> bool:
    """步前前瞻对账（与 interp 同口径）：已用 + 本步上界 不超 run 级三键上限。"""
    return (
        used["steps"] + 1 <= int(budget.get("steps", budgets.RUN_STEPS))
        and used["in_chars"] + int(step.get("budget_in", 0))
        <= int(budget.get("in_chars", budgets.RUN_IN_CHARS))
        and used["out_chars"] + int(step.get("max_out", 0))
        <= int(budget.get("out_chars", budgets.RUN_OUT_CHARS))
    )


def _highlights_text(mid: str) -> str:
    """该素材人工高亮的引句拼块（置顶注入；读侧全吞错，无高亮→空串）。"""
    try:
        rows = highlights_service.list_highlights(mid)
    except Exception:
        rows = []
    quotes = (str(r.get("quote") or "").strip() for r in rows[:MATRIX_HIGHLIGHTS_MAX])
    return "\n".join(q for q in quotes if q)


def _material_source(mid: str) -> tuple[str, str]:
    """取素材标题与正文节选（≤MATRIX_CONTEXT_CHARS）；不存在/无正文面 → 空串。"""
    material = materials_service.get_material(mid)
    if material is None:
        return "", ""
    title = str((material.get("origin") or {}).get("title") or mid)
    try:
        return title, material_body.material_text(material, max_chars=MATRIX_CONTEXT_CHARS)
    except material_body.MaterialTextError:
        return title, ""


def _extract_one(
    run_id: str, mid: str, step: dict[str, Any], columns: list[dict[str, str]],
    chat_fn: ChatFn | None, overrides: dict[str, Any],
) -> dict[str, Any]:
    """单素材 Map：装配上下文 → chat_policed(cache) → 宽容解析；坏 YAML 降温重试一次。

    返回 `{material_id, material_title, source_text, cells|None, raw, charged_in,
    charged_out, cache_hit, attempts}`（cells=None 即 parse_error 行）。
    """
    title, source_text = _material_source(mid)
    instruction = str((step.get("inputs") or {}).get("instruction") or "")
    hl = _highlights_text(mid)
    body = "\n\n".join(part for part in (hl, source_text) if part)
    messages = [{"role": "user", "content": instruction + "\n\n" + body}]
    template = instruction or None
    res = chat_policed(
        messages, task=EVIDENCE_TASK, cache=True, temperature=MATRIX_TEMPERATURE,
        run_id=run_id, template=template, chat_fn=chat_fn, **overrides,
    )
    cells = matrix_core.parse_matrix_row_yaml(res.get("text"), columns)
    cache_hit = bool(res.get("cache_hit"))
    charged_in = 0 if cache_hit else int(res.get("chars_in") or 0)
    charged_out = 0 if cache_hit else len(res.get("text") or "")
    raw = str(res.get("text") or "")
    attempts = 1
    if cells is None:
        # 坏产出：清掉缓存条目（免坏稿永久命中）→ 降温重试一次
        drop_cached(messages, task=EVIDENCE_TASK, temperature=MATRIX_TEMPERATURE,
                    template=template, **overrides)
        res2 = chat_policed(
            messages, task=EVIDENCE_TASK, cache=True, temperature=MATRIX_RETRY_TEMPERATURE,
            run_id=run_id, template=template, chat_fn=chat_fn, **overrides,
        )
        cells = matrix_core.parse_matrix_row_yaml(res2.get("text"), columns)
        charged_in += int(res2.get("chars_in") or 0)
        charged_out += len(res2.get("text") or "")
        raw = str(res2.get("text") or "")
        attempts = 2
        if cells is None:  # 仍坏：重试缓存也清掉，标 parse_error 不炸整表
            drop_cached(messages, task=EVIDENCE_TASK,
                        temperature=MATRIX_RETRY_TEMPERATURE, template=template, **overrides)
    return {
        "material_id": mid, "material_title": title, "source_text": source_text,
        "cells": cells, "raw": raw, "charged_in": charged_in, "charged_out": charged_out,
        "cache_hit": cache_hit, "attempts": attempts,
    }


def _summary_text(
    run_id: str, step: dict[str, Any], matrix: dict[str, Any],
    chat_fn: ChatFn | None, overrides: dict[str, Any],
) -> str:
    """跨源分歧综述（≤1 次 LLM）：仅喂已装配矩阵的 Markdown。"""
    instruction = str((step.get("inputs") or {}).get("instruction") or "")
    content = instruction + "\n\n" + matrix_core.render_matrix_markdown(matrix)
    res = chat_policed(
        [{"role": "user", "content": content}], task=SUMMARY_TASK, cache=False,
        run_id=run_id, template=instruction or None, chat_fn=chat_fn, **overrides,
    )
    return str(res.get("text") or "").strip()


def _write_matrix(run_directory: Path, matrix: dict[str, Any]) -> None:
    """原子落 `<run_dir>/matrix.json`（与 run.json/steps 同域，合规不触 D5 写面）。"""
    blob = json.dumps(matrix, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(run_directory / MATRIX_FILE, blob)


def execute_matrix_run(
    run_id: str, plan: dict[str, Any], ctx: dict[str, Any], *,
    run_directory: Path, material_ids: list[str],
    chat_fn: ChatFn | None = None, ai_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行一次证据矩阵 run → interp 同形 RunResult（`{status, steps, slots, budget, error}`）。

    Map 抽取逐素材隔离（单行 parse_error 不停整表）；BudgetExceeded → `budget_stopped`
    （不落不完整采纳面）；rows_ok==0 时跳过综述、`run.status` 仍 `done`（采纳面另拒）。
    """
    params = ctx.get("params") or {}
    columns = matrix_core.parse_columns(params.get("columns", ""))
    topic = matrix_core.validate_topic(params.get("topic", ""))
    include_summary = _is_true(params.get("include_summary", "1"))
    overrides = sources_service.override_kwargs(ai_cfg or {})
    budget = plan.get("budget") or {}
    used = {"steps": 0, "in_chars": 0, "out_chars": 0}
    steps_meta: list[dict[str, Any]] = []
    slots: dict[str, str] = {}
    entries: list[dict[str, Any]] = []
    status = STATUS_DONE

    extract_steps = [s for s in (plan.get("steps") or []) if s.get("task") == EVIDENCE_TASK]
    for idx, step in enumerate(extract_steps):
        if not _affordable(budget, used, step):
            status = STATUS_BUDGET_STOPPED
            break
        used["steps"] += 1
        mid = material_ids[idx] if idx < len(material_ids) else ""
        try:
            got = _extract_one(run_id, mid, step, columns, chat_fn, overrides)
        except BudgetExceeded:
            status = STATUS_BUDGET_STOPPED
            break
        except AIError:  # 单源 AI 失败隔离为坏行（不炸整表）
            got = {
                "material_id": mid, "material_title": "", "source_text": "", "cells": None,
                "raw": "", "charged_in": 0, "charged_out": 0, "cache_hit": False, "attempts": 1,
            }
        entries.append(got)
        used["in_chars"] += got["charged_in"]
        used["out_chars"] += got["charged_out"]
        slots[str(step.get("out"))] = got["raw"]
        steps_meta.append({
            "id": step.get("id"), "task": EVIDENCE_TASK, "status": "done",
            "chars_in": got["charged_in"], "chars_out": len(got["raw"]),
            "cache_hit": got["cache_hit"], "attempts": got["attempts"],
        })

    if status != STATUS_BUDGET_STOPPED:
        matrix = matrix_core.assemble_and_verify_matrix(
            topic=topic, columns=columns, entries=entries, include_summary=include_summary
        )
        summary_step = next(
            (s for s in (plan.get("steps") or []) if s.get("task") == SUMMARY_TASK), None
        )
        if (
            include_summary and summary_step is not None
            and matrix["stats"]["rows_ok"] >= 1 and _affordable(budget, used, summary_step)
        ):
            used["steps"] += 1
            try:
                text = _summary_text(run_id, summary_step, matrix, chat_fn, overrides)
                matrix["summary_md"] = text
                slots[str(summary_step.get("out"))] = text
                steps_meta.append({
                    "id": summary_step.get("id"), "task": SUMMARY_TASK, "status": "done",
                    "chars_in": int(summary_step.get("budget_in", 0)), "chars_out": len(text),
                    "cache_hit": False, "attempts": 1,
                })
            except BudgetExceeded:
                status = STATUS_BUDGET_STOPPED
            except AIError:  # 综述失败不阻断矩阵（summary_md 留空）
                pass
        if status != STATUS_BUDGET_STOPPED:
            _write_matrix(run_directory, matrix)

    return {"status": status, "steps": steps_meta, "slots": slots, "budget": used, "error": None}
