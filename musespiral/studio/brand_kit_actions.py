"""Studio Brand Kit 视觉资产包读/写处理器（Wave 1 · Phase 1B，L3 Presentation）。

路由：
  - `GET /api/brand_kits`（可选 `?id=<kit_id>` 查单条，默认返回全部与 default_id）
  - `POST /api/brand_kits`（`action`: `save` | `delete` | `set_default`，走全局 confirm 闸门）
"""
from __future__ import annotations

from typing import Any

from ..services import brand_kit_service
from .security import _HttpError, _StudioContext


def brand_kits_payload(_ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    kit_id = (query.get("id") or [""])[0].strip()
    if kit_id:
        kit = brand_kit_service.get_brand_kit(kit_id)
        if kit is None:
            return {"ok": False, "error": f"Brand Kit 不存在: {kit_id}"}
        return {"ok": True, "kit": kit}
    return brand_kit_service.list_brand_kits()


def _brand_kits_action(_ctx: _StudioContext, body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action") or "save").strip().lower()
    try:
        if action == "save":
            kit = body.get("kit") if isinstance(body.get("kit"), dict) else body
            return brand_kit_service.save_brand_kit(kit)
        if action == "set_default":
            return brand_kit_service.set_default_brand_kit(str(body.get("id") or ""))
        if action == "delete":
            return brand_kit_service.delete_brand_kit(str(body.get("id") or ""))
    except brand_kit_service.BrandKitError as exc:
        raise _HttpError(400, str(exc)) from None
    raise _HttpError(400, f"不支持的 action: {action!r}")


ROUTES = {
    "/api/brand_kits": _brand_kits_action,
}
