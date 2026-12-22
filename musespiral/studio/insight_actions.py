"""发布归因读面与简报。简报样本不足时不建任务、不调用模型。"""

from __future__ import annotations

from typing import Any

from ..services import attribution_service, metrics_import_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "attribution_payload"]


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


def _days_from_text(raw: str | None) -> int:
    if raw is None:
        return 90
    if not raw.isdigit():
        raise _HttpError(400, "days 必须是 7 到 365 的整数")
    return int(raw)


def attribution_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/insight/attribution?days=90。"""
    try:
        report = attribution_service.build_attribution_report(ctx.root, days=_days_from_text(_q(query, "days")))
    except attribution_service.AttributionError as exc:
        raise _HttpError(400, str(exc)) from None
    return {
        "ok": True,
        "days": report["days"],
        "sufficient": report["sufficient"],
        "sample_count": report["sample_count"],
        "reason": report.get("reason") or "",
        "baselines": report.get("baselines") or {},
        "top_outliers": (report.get("outliers") or [])[:10],
        "dimensions": report.get("features") or {},
        "title_style_weights": metrics_import_service.compute_title_style_weights(report),
    }


def _action_brief(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/insight/attribution_brief。

    默认生成归因简报（样本不足返回 200 ok:false）；
    `action == "import_metrics"` 时执行 HR-05 平台表现 CSV/Excel 导入回填。
    """
    _require_confirm(data)
    days = data.get("days", 90)
    if isinstance(days, bool) or not isinstance(days, int):
        raise _HttpError(400, "days 必须是 7 到 365 的整数")
    if data.get("action") == "import_metrics":
        try:
            return metrics_import_service.import_platform_metrics(
                ctx.root,
                csv_text=data.get("csv_text") if isinstance(data.get("csv_text"), str) else None,
                xlsx_b64=data.get("xlsx_b64") if isinstance(data.get("xlsx_b64"), str) else None,
                platform=str(data.get("platform") or "mp"),
                days=days,
            )
        except (ValueError, attribution_service.AttributionError) as exc:
            raise _HttpError(400, str(exc)) from None
    try:
        return attribution_service.generate_attribution_brief(ctx.root, days=days)
    except attribution_service.AttributionError as exc:
        raise _HttpError(400, str(exc)) from None


ROUTES: dict[str, Any] = {
    "/api/insight/attribution_brief": _action_brief,
}
