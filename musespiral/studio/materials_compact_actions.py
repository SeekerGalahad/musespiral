"""POST /api/materials/compact：素材库 JSONL 压缩维护（P0-3b）。

同步执行零 job（压缩是本地毫秒级文件操作，不值 job 轨道）；confirm 闸门
照常（人审红线——写盘动作统一过 _require_confirm）。ROUTES 由 actions.py
合并注册（Integrator 收口批挂入；本模块只导出不自挂）。
"""

from __future__ import annotations

from typing import Any

from ..services.materials import compact as compact_service
from .security import _HttpError, _StudioContext, _require_confirm

__all__ = ["ROUTES", "materials_compact_payload"]


def materials_compact_payload(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/materials/compact。force 可选（跳过阈值判定，仍先备份）。"""
    del ctx  # 素材库真源在 MUSESPIRAL_HOME（config.home_dir()），不随 studio root
    _require_confirm(data)
    force = data.get("force", False)
    if not isinstance(force, bool):
        raise _HttpError(400, "force 必须是布尔值")
    result = compact_service.compact_materials(force=force)
    return {"ok": True, **result}


ROUTES: dict[str, Any] = {
    "/api/materials/compact": materials_compact_payload,
}
