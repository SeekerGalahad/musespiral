"""官方配方读面与预检编排（Studio 2.0 Phase 1 正典 §2.1/§2.2/C7）——L3 服务。

编排三个数据源：plugins_service（插件在装与否）、materials_service（素材行
与本地文件解析）、infra.ai.profiles（ai.json 只读摘要），联表 L2 纯常量
（core/pipeline/recipes）与纯函数（core/pipeline/preflight）。四个入口：

  - ``list_recipes()``——GET /api/pipelines/recipes 数据面（ready/missing
    按当前插件区实时计算，缺插件不 500）；
  - ``get_recipe_as_pipeline(pid)``——内置配方 → 引擎形状定义（{id, name,
    nodes: [{id, plugin}]}，与已存流水线同形）；
  - ``load_pipeline_or_recipe(pid)``——已存定义优先，无同名文件回退内置
    配方（C7 只读回退；均无 → PipelineNotFound）；
  - ``preflight_pipeline(pid, mids)``——预检载荷装配（纯读零 LLM 零落盘）；
  - ``resolve_first_compatible_path(nodes, material_ids)``——首条兼容素材
    的本地文件路径（C7 运行注入；路径不出素材仓/KB 根安全边界）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ... import config
from ...core.pipeline.preflight import MATERIALS_MAX, build_preflight_summary
from ...core.pipeline.recipes import BUILTIN_RECIPES, FIRST_NODE_ACCEPTS, get_builtin_recipe
from ...infra.ai import profiles as ai_profiles
from .. import materials_service, plugins_service, sources_service


class RecipeError(ValueError):
    """预检/绑定参数非法（400 面：mids 超限、形状非法、定义损坏）。"""


class PipelineNotFound(LookupError):
    """流水线与内置配方均不存在（404 面）。"""


def _pipelines_root() -> Path:
    return config.home_dir() / "pipelines"


def _dedupe(items: list[str]) -> list[str]:
    """去重保序（§2.2 mids 语义）。"""
    return list(dict.fromkeys(items))


def list_recipes() -> dict[str, Any]:
    """GET /api/pipelines/recipes 数据面：4 条官方配方 + 实时插件就绪度。"""
    valid, _skipped = plugins_service.scan_plugins()
    installed = {item["manifest"]["id"] for item in valid}
    recipes: list[dict[str, Any]] = []
    for recipe in BUILTIN_RECIPES:
        missing = [
            str(n["plugin"]) for n in recipe["nodes"]
            if str(n["plugin"]) not in installed
        ]
        recipes.append({
            "id": str(recipe["id"]),
            "name": str(recipe["name"]),
            "category": str(recipe["category"]),
            "summary": str(recipe["summary"]),
            "accepts_label": str(recipe["accepts_label"]),
            "accepts_material_types": list(recipe["accepts_material_types"]),
            "accepts_extensions": list(recipe["accepts_extensions"]),
            "uses_ai": bool(recipe["uses_ai"]),
            "ai_nodes_count": int(recipe["ai_nodes_count"]),
            "batch_mode": str(recipe["batch_mode"]),
            "ready": not missing,
            "missing_plugins": missing,
            "nodes": [dict(n) for n in recipe["nodes"]],
        })
    return {"ok": True, "recipes": recipes}


def get_recipe_as_pipeline(pid: str) -> dict[str, Any] | None:
    """内置配方 → 引擎形状流水线定义（深拷贝，调用方可改写）；未命中 None。"""
    recipe = get_builtin_recipe(pid)
    if recipe is None:
        return None
    return {
        "id": str(recipe["id"]),
        "name": str(recipe["name"]),
        "nodes": [dict(n) for n in recipe["nodes"]],
    }


def load_pipeline_or_recipe(pid: str) -> dict[str, Any]:
    """已存 ~/.musespiral/pipelines/<id>.json 优先 → 内置官方配方（C7）。"""
    path = _pipelines_root() / f"{pid}.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise RecipeError(f"流水线定义读取失败: {pid}") from None
        if isinstance(data, dict) and isinstance(data.get("nodes"), list):
            return data
        raise RecipeError(f"流水线定义损坏: {pid}")
    recipe = get_recipe_as_pipeline(pid)
    if recipe is None:
        raise PipelineNotFound(f"流水线不存在: {pid}")
    return recipe


# ── 素材 → 本地文件（安全边界：素材仓 materials/ 与 KB 根，防 ../ 逃逸） ──────


def _material_local_file(material: dict[str, Any]) -> Path | None:
    """payload.local_path → 绝对路径；仅认可素材仓/KB 根内且真实存在的文件。

    形态两源（triage KB 引用 = KB 根相对；upload/save_material = ~/.musespiral
    相对 materials/files/…）。绝对路径/NUL/越界/不存在一律 None（不猜测）。
    """
    payload = material.get("payload") if isinstance(material.get("payload"), dict) else {}
    rel = str((payload or {}).get("local_path") or "").strip()
    if not rel or "\x00" in rel or Path(rel).is_absolute():
        return None
    home = config.home_dir()
    kb = sources_service.kb_root()
    bases = [home] + ([kb] if kb is not None else [])
    boundaries = [home / "materials"] + ([kb] if kb is not None else [])
    for base in bases:
        try:
            target = (base / rel).resolve()
        except (OSError, ValueError):
            continue
        inside = any(target.is_relative_to(b.resolve()) for b in boundaries)
        if inside and target.is_file():
            return target
    return None


def _material_summary(mid: str) -> dict[str, Any]:
    """单素材预检摘要（id/标题/类型/后缀/有无本地文件；不存在 → missing）。"""
    material = materials_service.get_material(mid)
    if material is None:
        return {"id": mid, "title": "（素材不存在或已删）", "type": "",
                "ext": None, "has_file": False, "missing": True}
    path = _material_local_file(material)
    raw_origin = material.get("origin")
    origin: dict[str, Any] = raw_origin if isinstance(raw_origin, dict) else {}
    title = str(origin.get("title") or material.get("title") or mid)
    return {
        "id": str(material.get("id") or mid),
        "title": title,
        "type": str(material.get("type") or ""),
        "ext": path.suffix.lower() if path is not None else None,
        "has_file": path is not None,
        "missing": False,
    }


def _ai_state() -> dict[str, Any]:
    """ai.json 只读摘要（list_profiles 掩码形——零明文密钥零网络探测）。"""
    state = ai_profiles.list_profiles()
    profiles = state["profiles"] if isinstance(state.get("profiles"), dict) else {}
    default = state["default"]
    routing = state["routing"] if isinstance(state.get("routing"), dict) else {}
    configured = bool((profiles.get(default) or {}).get("configured")) or any(
        bool((profiles.get(name) or {}).get("configured")) for name in routing.values()
    )
    return {"configured": configured, "default": default, "routing": dict(routing)}


def preflight_pipeline(pipeline_id: str, material_ids: list[str]) -> dict[str, Any]:
    """GET /api/pipelines/preflight 数据面（纯读：不落盘、不出网、零 LLM）。"""
    mids = _dedupe([str(m).strip() for m in material_ids if str(m).strip()])
    if len(mids) > MATERIALS_MAX:
        raise RecipeError(f"mids 超上限（{len(mids)} > {MATERIALS_MAX}）——预检最多绑定 50 项素材")
    data = load_pipeline_or_recipe(pipeline_id)
    valid, _skipped = plugins_service.scan_plugins()
    by_id = {item["manifest"]["id"]: item["manifest"] for item in valid}
    contract_nodes: list[dict[str, Any]] = []
    missing: list[str] = []
    for node in data["nodes"]:
        pid = str((node or {}).get("plugin") or "")
        manifest = by_id.get(pid)
        if manifest is None:
            missing.append(pid)
            manifest = {"id": pid, "kind": "process", "inputs": {}, "outputs": {}}
        node_entry: dict[str, Any] = {"id": str((node or {}).get("id") or pid), "plugin": manifest}
        if isinstance((node or {}).get("inputs"), dict) and node["inputs"]:
            node_entry["inputs"] = dict(node["inputs"])
        contract_nodes.append(node_entry)
    return build_preflight_summary(
        pipeline_id=str(data.get("id") or pipeline_id),
        pipeline_name=str(data.get("name") or pipeline_id),
        contract_nodes=contract_nodes,
        materials=[_material_summary(mid) for mid in mids],
        missing_plugins=missing,
        ai=_ai_state(),
    )


def resolve_first_compatible_path(
    pipeline_nodes: list[dict[str, Any]], material_ids: list[str]
) -> str | None:
    """首条兼容素材的本地文件路径（C7 运行注入面；无兼容 → None）。

    兼容口径=首节点插件的 FIRST_NODE_ACCEPTS 后缀表（local-file/subtitle/
    doc-extract）；未收录插件无法判定 → None（调用方 400 可读拒绝）。
    """
    if not pipeline_nodes:
        return None
    first_pid = str((pipeline_nodes[0] or {}).get("plugin") or "")
    accepts = FIRST_NODE_ACCEPTS.get(first_pid)
    exts = accepts[1] if accepts else ()
    if not exts:
        return None
    for mid in _dedupe([str(m).strip() for m in material_ids if str(m).strip()]):
        material = materials_service.get_material(mid)
        if material is None:
            continue
        path = _material_local_file(material)
        if path is not None and path.suffix.lower() in exts:
            return str(path)
    return None
