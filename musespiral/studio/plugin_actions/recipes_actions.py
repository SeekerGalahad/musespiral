"""plugin_actions · recipes 域——官方配方墙与运行前预检的 HTTP 载荷（Phase 1 §2.1/§2.2）。

L4 薄层：参数校验/错误码映射归此，数据装配归 services/pipeline/recipes_service。
路由接线（GET /api/pipelines/{recipes,preflight} 注册于 /api/pipelines/ 动态
分支之前）归 Integrator 收口单元——本模块不自注册，不改包门面 ``__all__``
（C9）。另含 run_adjudicate 复用的素材绑定入口（C7：material_ids → 首节点
必填 file/path 端口）。
"""
from __future__ import annotations

from typing import Any

from ...services.pipeline import recipes_service
from ..security import _HttpError, _StudioContext, _query_str
from .list_detail import _manifests_by_id
from .pipeline_crud import _PIPE_ID_RE


def _pipelines_recipes_payload(ctx: _StudioContext) -> dict[str, Any]:
    """GET /api/pipelines/recipes：4 条官方配方（ready 按当前插件区实时算）。"""
    return recipes_service.list_recipes()


def _pipelines_preflight_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/pipelines/preflight?id=<pid>&mids=<csv>：运行前透明预检（纯读）。"""
    pid = _query_str(query, "id")
    if pid is None:
        raise _HttpError(400, "缺少必填参数 id（流水线或官方配方 id）")
    if not _PIPE_ID_RE.match(pid):
        raise _HttpError(400, f"id 非法（字母数字连字符，≤64 字符）: {pid!r}")
    raw = _query_str(query, "mids")
    mids = [x.strip() for x in raw.split(",") if x.strip()] if raw else []
    try:
        return recipes_service.preflight_pipeline(pid, mids)
    except recipes_service.RecipeError as err:
        raise _HttpError(400, str(err)) from None
    except recipes_service.PipelineNotFound as err:
        raise _HttpError(404, str(err)) from None


def _first_file_port(plugin_id: str) -> str | None:
    """插件 manifest 的必填 file/path 输入端口名（local-file.path / subtitle.
    subtitle_path / doc-extract.doc_path；无必填端口时回退首个 file/path 端口）。"""
    manifest = _manifests_by_id().get(plugin_id) or {}
    inputs = manifest.get("inputs") if isinstance(manifest.get("inputs"), dict) else {}
    fallback: str | None = None
    for name, port in inputs.items():
        if not isinstance(port, dict) or str(port.get("type")) != "file/path":
            continue
        if port.get("required", True):
            return str(name)
        if fallback is None:
            fallback = str(name)
    return fallback


def apply_material_binding(
    saved: dict[str, Any], overrides: dict[str, dict[str, Any]]
) -> None:
    """C7 运行注入：config_overrides[首节点].material_ids → 首条兼容素材的
    本地文件路径，绑定到首节点必填 file/path 端口（就地写 saved.nodes[0]
    的 ``inputs`` wiring；同时弹掉 overrides 里的 material_ids，防其落进
    节点 config）。无该键时零改动；无兼容文件/无可绑端口 → 400 可读拒绝。"""
    nodes = saved.get("nodes") if isinstance(saved.get("nodes"), list) else []
    if not nodes or not isinstance(nodes[0], dict):
        return
    first = nodes[0]
    nid = str(first.get("id") or "")
    cfg = overrides.get(nid) if nid else None
    if not isinstance(cfg, dict) or "material_ids" not in cfg:
        return
    raw = cfg.pop("material_ids")
    if not isinstance(raw, list) or not all(
        isinstance(x, str) and x.strip() for x in raw
    ):
        raise _HttpError(400, f"material_ids 须为素材 id 字符串数组: {raw!r}")
    mids = [x.strip() for x in raw]
    path = recipes_service.resolve_first_compatible_path(nodes, mids)
    if path is None:
        raise _HttpError(
            400, f"绑定的 {len(mids)} 项素材中无兼容文件（首节点需要可吃的本地文件）"
        )
    port = _first_file_port(str(first.get("plugin") or ""))
    if port is None:
        raise _HttpError(
            400, f"首节点 {str(first.get('plugin') or '')!r} 无 file/path 输入端口，无法绑定素材"
        )
    wiring = dict(first.get("inputs") or {})
    wiring[port] = path
    first["inputs"] = wiring
