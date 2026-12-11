"""Highlight 端点（P2-1）：GET 双模式只读 + POST 四动作合一（confirm 闸门）。

ROUTES 由 actions.py 合并（POST）与 routing.py 分派（GET）挂入——注册表
接线归 Integrator 收口单元；本模块只导出 ROUTES 与 payload 函数。
"""
from __future__ import annotations

from typing import Any

from ..services.materials import highlights_service as svc
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "highlights_payload", "materials_highlights_payload"]

_ACTIONS = ("add", "update", "delete", "promote_spark")


def _query_one(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key) or []
    return values[-1].strip() if values else ""


def _clamp_limit(raw: str) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 50
    return max(1, min(n, 200))


def highlights_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/highlights：?id= 单素材锚定 或 ?all=1 跨素材精选。"""
    del ctx
    mid = _query_one(query, "id")
    if mid:
        try:
            return svc.anchored_highlights(mid)
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
    if _query_one(query, "all") in ("1", "true", "True"):
        return {
            "ok": True,
            **svc.list_all_highlights(
                q=_query_one(query, "q"),
                color=_query_one(query, "color"),
                limit=_clamp_limit(_query_one(query, "limit") or "50"),
            ),
        }
    raise _HttpError(400, "缺少 id 或 all=1（高亮读面二选一）")


def _require_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _HttpError(400, f"缺少必填字段 {key}")
    return value.strip()


def _opt_int(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _HttpError(400, f"{key} 必须是整数")
    return value


def materials_highlights_payload(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/materials/highlights {confirm, action, ...} 四动作合一。"""
    del ctx
    _require_confirm(data)
    action = data.get("action")
    if action not in _ACTIONS:
        raise _HttpError(400, f"action 必须是 {_ACTIONS} 之一: {action!r}")
    mid = _require_str(data, "material_id")
    try:
        if action == "add":
            hl = svc.add_highlight(
                mid,
                quote=_require_str(data, "quote"),
                start=_opt_int(data, "start"),
                end=_opt_int(data, "end"),
                context_prefix=str(data.get("context_prefix") or ""),
                context_suffix=str(data.get("context_suffix") or ""),
                note=str(data.get("note") or ""),
                color=str(data.get("color") or "amber"),
            )
            return {"ok": True, "highlight": hl}
        hl_id = _require_str(data, "highlight_id")
        if action == "update":
            if "quote" in data:
                raise _HttpError(400, "update 不允许改 quote（高亮摘录不可变）")
            hl = svc.update_highlight(
                mid, hl_id,
                note=str(data["note"]) if "note" in data else None,
                color=str(data["color"]) if "color" in data else None,
            )
            return {"ok": True, "highlight": hl}
        if action == "delete":
            deleted = svc.delete_highlight(mid, hl_id)
            return {"ok": True, "deleted": deleted}
        result = svc.promote_spark(mid, hl_id, title=str(data.get("title") or ""))
        return {"ok": True, "material": result["material"], "dedup": result["dedup"]}
    except LookupError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


ROUTES: dict[str, Any] = {
    "/api/materials/highlights": materials_highlights_payload,
}
