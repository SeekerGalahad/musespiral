"""Studio 拆书实验室端点（拆书设计 §2.1 用户流 / §5.1 API 增量，契约 §3.32）。

5 个端点（GET +1 / POST +4；`TASKS` +0、job kind +1 `fiction_deconstruct`）：

  POST /api/deconstruct/plan            {confirm, source?, sourceUrl?, bookUrl?,
                                         book_id?, max_chapters?, mode?} → 零费用计划（零 LLM）
  POST /api/deconstruct/run             {confirm, run_id, mode?} → job fiction_deconstruct（计费）
  POST /api/deconstruct/template/save   {confirm, run_id, name, chapters?, beats?, brief?}
                                        → `_deconstruct/templates/<name>.yaml`
  POST /api/deconstruct/discard         {confirm, run_id} → 标记 discarded（留档不删）
  GET  /api/deconstruct                 ?run=&limit= → run 列表 + 模板列表
                                        （给 run= 时回单 run 详情：manifest + 逐章 JSON）

两个人工闸都在本层：`plan` 也要 confirm（先看计划再付的闸——与 run 的
计费闸同一纪律，契约 §1.2 凡 POST 必带 confirm）；`template/save` 的
confirm 是「模板进写作真值必须人认可」（Tier C D3：AI 只产候选）。

错误映射：DeconstructError / ValueError → 400 · RunNotFoundError → 404 ·
DeconstructBusyError（同 run 已有 job 在跑）→ 409（00 §3.5 状态口径）。
"""

from __future__ import annotations

from typing import Any

from ..services.fiction import deconstruct_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "deconstruct_payload"]

_GET_DECONSTRUCT = "/api/deconstruct"

# SB-M3 深度模式（story_bible）经本端点转发给 bible_service 的字段（设计 §5.2 复用 plan/run）
_BIBLE_RUN_KEYS = ("mode", "source", "sourceUrl", "bookUrl", "book_id", "chapter_start", "chapter_end",
                   "pause_after_resolve", "incremental", "title", "retry_failed_cards", "book_hash")


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


def _runner() -> Any:
    """借用 Studio 共享 runner（actions._runner：首取即孤儿恢复）。"""
    from .actions import _runner as studio_runner

    return studio_runner()


# ---- GET 读面（由 routing.py 以字面量分派）----


def deconstruct_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/deconstruct?run=&limit=&template=：run/模板列表（详情形态二选一）。

    `?template=` 为纯读单模板（meta + sheet + tension_curve），与 `?run=` 互斥
    ——同传 400（两种详情形态混传无从合并），非法模板名 400、不存在 404。
    """
    limit_raw = _q(query, "limit")
    limit = 50
    if limit_raw is not None:
        if not limit_raw.isdigit() or int(limit_raw) <= 0:
            raise _HttpError(400, f"limit 必须是正整数: {limit_raw!r}")
        limit = int(limit_raw)
    run_id = _q(query, "run")
    template = _q(query, "template")
    if run_id is not None and template is not None:
        raise _HttpError(400, "?run= 与 ?template= 互斥，不能同时传")
    try:
        if template is not None:
            return deconstruct_service.load_template(ctx.root, template)
        if run_id is not None:
            return deconstruct_service.run_detail(ctx.root, run_id)
        return deconstruct_service.overview(ctx.root, limit=limit)
    except deconstruct_service.RunNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (deconstruct_service.DeconstructError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None


# ---- POST 写面 ----


def _action_deconstruct_plan(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/plan：零费用计划（识别章节/调用数/结构可靠性）。"""
    _require_confirm(data)
    try:
        return deconstruct_service.plan(ctx.root, data)
    except (deconstruct_service.DeconstructError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None


def _action_deconstruct_run(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/run：执行拆解 → job `fiction_deconstruct`（计费）。

    `mode="story_bible"`（SB-M3，设计 §5.2 复用本端点）无 run 目录：来源/区间/检查点参数随请求
    转发给 `bible_service`（其 `_source_of` 只认 source+坐标），`run_id` 在深度模式下不适用。
    """
    _require_confirm(data)
    if data.get("mode") == "story_bible":
        run_payload: dict[str, Any] = {k: data[k] for k in _BIBLE_RUN_KEYS if data.get(k) is not None}
        try:
            out = deconstruct_service.submit_run(_runner(), ctx.root, run_payload)
        except deconstruct_service.DeconstructBusyError as exc:
            raise _HttpError(409, str(exc)) from None
        except (deconstruct_service.DeconstructError, ValueError) as exc:
            raise _HttpError(400, str(exc)) from None
        return {"ok": True, "run_id": str(out.get("run_id") or ""), "job_id": out["job_id"],
                "book_hash": out.get("book_hash")}
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise _HttpError(400, "缺少必填字段 run_id（plan 返回的那个）")
    run_payload = {"run_id": run_id.strip()}
    if data.get("mode") is not None:
        run_payload["mode"] = data.get("mode")
    try:
        out = deconstruct_service.submit_run(_runner(), ctx.root, run_payload)
    except deconstruct_service.RunNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except deconstruct_service.DeconstructBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except (deconstruct_service.DeconstructError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "run_id": out["run_id"], "job_id": out["job_id"]}


def _action_deconstruct_template_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/template/save：把某次拆解存为 Beat 模板（人工闸）。

    `beats` 可省略（取该 run 全部 done 章的拍；跨章 id 重编 `b01..`）；
    给出 `beats` 即按作者修改后的拍落盘（删拍/改字数）。
    """
    _require_confirm(data)
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise _HttpError(400, "缺少必填字段 run_id（要存为模板的那次拆解）")
    try:
        return deconstruct_service.save_template(ctx.root, {**data, "run_id": run_id.strip()})
    except deconstruct_service.RunNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (deconstruct_service.DeconstructError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None


def _action_deconstruct_discard(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/deconstruct/discard：不认可，标记 discarded（留档不删）。"""
    _require_confirm(data)
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise _HttpError(400, "缺少必填字段 run_id（要标记 discarded 的拆解）")
    try:
        return deconstruct_service.discard(ctx.root, run_id.strip())
    except deconstruct_service.RunNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except deconstruct_service.DeconstructBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except (deconstruct_service.DeconstructError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None


# POST 动作注册片段（actions.py::_ACTION_ROUTES 合并）：4 条
ROUTES: dict[str, Any] = {
    "/api/deconstruct/plan": _action_deconstruct_plan,
    "/api/deconstruct/run": _action_deconstruct_run,
    "/api/deconstruct/template/save": _action_deconstruct_template_save,
    "/api/deconstruct/discard": _action_deconstruct_discard,
}
