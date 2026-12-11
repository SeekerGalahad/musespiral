"""素材预加工端点（P1-2）：GET 批量读候选 + POST 批次提交（confirm 后建 job）。

ROUTES 由 actions.py 合并（POST）与 routing.py 分派（GET）挂入——挂载归
Integrator 收口单元；本模块只导出 ROUTES 与 enrich_batch_payload。
"""
from __future__ import annotations

from typing import Any

from ..services.materials import enrich_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "enrich_batch_payload", "materials_enrich_payload"]


def enrich_batch_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/materials/enrich?ids=id1,id2 → {ok, items:{id: sidecar}}（纯读）。"""
    del ctx  # 素材库真源在 MUSESPIRAL_HOME（config.home_dir()），不随 studio root
    raw = (query.get("ids") or [""])[0]
    ids = [x.strip() for x in raw.split(",") if x.strip()][:100]
    return {"ok": True, "items": enrich_service.read_enrichments_batch(ids)}


def _validated_params(data: dict[str, Any]) -> dict[str, Any]:
    ids = data.get("ids")
    if ids is not None and (not isinstance(ids, list) or not all(isinstance(x, str) for x in ids)):
        raise _HttpError(400, "ids 必须是字符串列表")
    unprocessed = data.get("unprocessed", True)
    if not isinstance(unprocessed, bool):
        raise _HttpError(400, "unprocessed 必须是布尔值")
    limit = data.get("limit", enrich_service.DEFAULT_BATCH_LIMIT)
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise _HttpError(400, "limit 必须是整数")
    return {
        "ids": list(ids) if ids else None,
        "unprocessed_only": unprocessed,
        "limit": max(1, min(enrich_service.MAX_BATCH_LIMIT, limit)),
    }


def materials_enrich_payload(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/materials/enrich {confirm, ids?, unprocessed?, limit?} → {ok, job_id}。

    校验后走 _submit 建 material_enrich job；job 体在线程内取 _runner
    做协作式取消检查并保留已完成条目。
    """
    _require_confirm(data)
    params = _validated_params(data)
    from .actions import _runner, _submit

    def _body(job_id: str) -> dict[str, Any]:
        return enrich_service.enrich_materials(
            params["ids"], unprocessed_only=params["unprocessed_only"],
            limit=params["limit"], runner=_runner(), job_id=job_id,
        )

    return _submit(ctx, enrich_service.JOB_KIND, params, _body)


ROUTES: dict[str, Any] = {
    "/api/materials/enrich": materials_enrich_payload,
}
