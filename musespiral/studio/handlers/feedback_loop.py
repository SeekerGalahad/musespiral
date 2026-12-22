"""读者反馈回流闭环 Studio 端点处理器（轨道 C2，L3 Presentation）。

路由映射：
  - GET  /api/feedback/constraints         → _feedback_constraints_payload
  - POST /api/feedback/distill_actions     → _action_feedback_distill_actions
  - POST /api/feedback/promote_constraints → _action_feedback_promote_constraints
  - POST /api/feedback/promote_topics      → _action_feedback_promote_topics
"""
from __future__ import annotations

from typing import Any

from ...services import feedback_loop_service
from ..security import _HttpError, _StudioContext, _query_str


def _feedback_constraints_payload(
    ctx: _StudioContext, qs: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/feedback/constraints — 列出已采纳的读者反馈写作约束。"""
    enabled_raw = (_query_str(qs, "enabled_only") or "").strip().lower()
    enabled_only = enabled_raw in ("1", "true", "yes")
    scope = _query_str(qs, "scope")
    return feedback_loop_service.list_constraints(
        enabled_only=enabled_only, scope=scope
    )


def _action_feedback_distill_actions(
    ctx: _StudioContext, data: dict[str, Any]
) -> dict[str, Any]:
    """POST /api/feedback/distill_actions {feedback_ids?, text?, use_ai?, confirm:true}。"""
    feedback_ids = data.get("feedback_ids")
    if feedback_ids is not None and not isinstance(feedback_ids, list):
        raise _HttpError(400, "feedback_ids 必须是字符串数组")
    raw_text = data.get("text") or ""
    if not isinstance(raw_text, str):
        raise _HttpError(400, "text 必须是字符串")
    use_ai = bool(data.get("use_ai", True))
    try:
        return feedback_loop_service.distill_actions(
            feedback_ids=feedback_ids, raw_text=raw_text, use_ai=use_ai
        )
    except feedback_loop_service.FeedbackLoopError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_feedback_promote_constraints(
    ctx: _StudioContext, data: dict[str, Any]
) -> dict[str, Any]:
    """POST /api/feedback/promote_constraints {constraints:[...], sync_voice_md?, confirm:true}。"""
    constraints = data.get("constraints")
    if not isinstance(constraints, list) or not constraints:
        raise _HttpError(400, "缺少必填字段 constraints（非空数组）")
    sync_voice_md = bool(data.get("sync_voice_md", False))
    try:
        return feedback_loop_service.promote_constraints(
            constraints, sync_voice_md=sync_voice_md
        )
    except feedback_loop_service.FeedbackLoopError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_feedback_promote_topics(
    ctx: _StudioContext, data: dict[str, Any]
) -> dict[str, Any]:
    """POST /api/feedback/promote_topics {topics:[...], confirm:true}。"""
    topics = data.get("topics")
    if not isinstance(topics, list) or not topics:
        raise _HttpError(400, "缺少必填字段 topics（非空数组）")
    try:
        return feedback_loop_service.promote_topics(topics)
    except feedback_loop_service.FeedbackLoopError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_feedback_constraints_update(
    ctx: _StudioContext, data: dict[str, Any]
) -> dict[str, Any]:
    """POST /api/feedback/constraints/update {id, enabled?, rule_text?, scope?, confirm:true}。"""
    cid = str(data.get("id") or "").strip()
    if not cid:
        raise _HttpError(400, "缺少必填字段 id")
    enabled = data.get("enabled") if "enabled" in data else None
    if enabled is not None and not isinstance(enabled, bool):
        raise _HttpError(400, "enabled 必须是布尔值")
    rule_text = data.get("rule_text") if "rule_text" in data else None
    if rule_text is not None and not isinstance(rule_text, str):
        raise _HttpError(400, "rule_text 必须是字符串")
    scope = data.get("scope") if "scope" in data else None
    if scope is not None and not isinstance(scope, str):
        raise _HttpError(400, "scope 必须是字符串")
    try:
        return feedback_loop_service.update_constraint(
            cid, enabled=enabled, rule_text=rule_text, scope=scope
        )
    except feedback_loop_service.FeedbackLoopError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_feedback_constraints_delete(
    ctx: _StudioContext, data: dict[str, Any]
) -> dict[str, Any]:
    """POST /api/feedback/constraints/delete {id, confirm:true}。"""
    cid = str(data.get("id") or "").strip()
    if not cid:
        raise _HttpError(400, "缺少必填字段 id")
    try:
        return feedback_loop_service.delete_constraint(cid)
    except feedback_loop_service.FeedbackLoopError as exc:
        raise _HttpError(400, str(exc)) from None


__all__ = [
    "_action_feedback_constraints_delete",
    "_action_feedback_constraints_update",
    "_action_feedback_distill_actions",
    "_action_feedback_promote_constraints",
    "_action_feedback_promote_topics",
    "_feedback_constraints_payload",
]
