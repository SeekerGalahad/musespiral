"""运行前透明预检摘要（Studio 2.0 Phase 1 正典 §2.2）——L2 纯函数。

build_preflight_summary 输入全部为**已解析的数据**（素材行、manifest 联表、
ai.json 摘要——I/O 与安全边界归 services/pipeline/recipes_service），
输出 §2.2 冻结契约形状的 dict。核心判定语义（正典 §2.2 五条）：
  1. 节点链静态契约错（validate_pipeline_contract 非空）→ can_run=false；
  2. uses_ai 且 AI 未配置 → can_run=false（提示先去 #settings）；
  3. 绑定素材非空且 0 兼容 → can_run=false + 推荐配方；
  4. 素材为空（用户直接开画布）→ 仅受 1/2 约束；
  5. 链尾 material-sink → safety 诚实说明预览态落库语义。
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..plugins.manifest import validate_pipeline_contract
from .recipes import BUILTIN_RECIPES, FIRST_NODE_ACCEPTS, PLUGIN_DISPLAY_META

# 素材绑定上限（§2.2 参数校验；service 层抛 400，本层只消费去重后的清单）
MATERIALS_MAX = 50

_SAFETY_PREVIEW_NOTE = "产物仅生成在右侧预览区，绝不修改或覆盖你的原素材（需手动采纳）"
_SAFETY_SINK_NOTE = (
    "产出将以待审预览态（enabled=false）登记为新素材，绝不修改或覆盖你的原素材"
    "（人工采纳后才正式生效）"
)


def _manifest_name(manifest: Mapping[str, Any], pid: str) -> str:
    """manifest.name.zh 回退插件 id（展示兜底，C3：未命中插件走骨架）。"""
    name = manifest.get("name")
    if isinstance(name, Mapping):
        zh = str(name.get("zh") or "").strip()
        if zh:
            return zh
    return pid


def _port_map(raw: Any) -> Mapping[str, Any]:
    """manifest inputs/outputs → Mapping（非 dict 收成空表，逐端口判定不猜）。"""
    return raw if isinstance(raw, Mapping) else {}


def _ports_raw(manifest: Mapping[str, Any]) -> str:
    """端口契约单行（§2.2 ports_raw 口径）：必需输入端口类型 → 全部输出类型。"""
    inputs = _port_map(manifest.get("inputs"))
    required = [
        str(p.get("type")) for p in inputs.values()
        if isinstance(p, Mapping) and p.get("required", True)
    ]
    outputs = _port_map(manifest.get("outputs"))
    out_types = [str(p.get("type")) for p in outputs.values() if isinstance(p, Mapping)]
    return f"in: {', '.join(required) or '（无）'} → out: {', '.join(out_types) or '（无）'}"


def _node_display(
    node: Mapping[str, Any], step_no: int, ai: Mapping[str, Any]
) -> dict[str, Any]:
    """单节点人话卡：display meta 优先，未命中回退 manifest 中文案（C3）。"""
    manifest = _port_map(node.get("plugin"))
    pid = str(manifest.get("id") or node.get("plugin_id") or "")
    meta = PLUGIN_DISPLAY_META.get(pid, {})
    uses_ai = bool(manifest.get("uses_ai"))
    task = meta.get("ai_task") if uses_ai else None
    routing = _port_map(ai.get("routing"))
    routed: str | None = None
    if isinstance(task, str) and task:
        routed = str(routing.get(task) or ai.get("default") or "") or None
    desc = str(meta.get("plain_desc") or "")
    if not desc:
        raw = manifest.get("description")
        desc = str(raw.get("zh") or "")[:80] if isinstance(raw, Mapping) else ""
    return {
        "id": str(node.get("id") or pid),
        "plugin_id": pid,
        "step_no": step_no,
        "display_title": str(meta.get("display_title") or _manifest_name(manifest, pid)),
        "plain_desc": desc,
        "accepts_summary": str(meta.get("accepts_summary") or ""),
        "uses_ai": uses_ai,
        "routed_profile": routed,
        "ports_raw": _ports_raw(manifest),
    }


def _input_check(
    contract_nodes: Sequence[Mapping[str, Any]],
    materials: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """素材兼容分桶 → (input_check 载荷, 兼容条目, 首节点是否判定了兼容)。"""
    first = contract_nodes[0] if contract_nodes else {}
    manifest = _port_map(first.get("plugin"))
    pid = str(manifest.get("id") or "")
    accepts = FIRST_NODE_ACCEPTS.get(pid)
    exts = accepts[1] if accepts else ()
    compatible: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for m in materials:
        entry = {"id": str(m.get("id") or ""), "title": str(m.get("title") or ""),
                 "type": str(m.get("type") or "")}
        if m.get("missing"):
            skipped.append({**entry, "reason": "素材不存在或已删"})
            continue
        if not m.get("has_file"):
            skipped.append({**entry, "reason": "无本地文件（链接/正文类素材不能作输入文件）"})
            continue
        ext = str(m.get("ext") or "")
        entry["ext"] = ext
        if exts and ext in exts:
            compatible.append(entry)
        elif exts:
            skipped.append({**entry, "reason": f"首节点仅支持 {'/'.join(exts)}"})
        else:
            skipped.append({**entry, "reason": f"首节点 {pid} 无法判定文件兼容性"})
    check = {
        "total": len(materials),
        "compatible": compatible,
        "skipped": skipped,
    }
    if materials:
        check["execution_note"] = "当前流水线每次处理 1 个文件，运行时将自动注入首条兼容项"
    return check, compatible, accepts is not None


def _missing_required_file_ports(contract_nodes: Sequence[Mapping[str, Any]]) -> list[str]:
    """OPT-07：检查首节点是否存在无默认值且未直供的必填 file/path 输入端口。"""
    if not contract_nodes:
        return []
    first = contract_nodes[0]
    manifest = _port_map(first.get("plugin"))
    inputs_schema = _port_map(manifest.get("inputs"))
    supplied = _port_map(first.get("inputs"))
    missing: list[str] = []
    for name, port in inputs_schema.items():
        if not isinstance(port, Mapping) or str(port.get("type")) != "file/path":
            continue
        if not port.get("required", True):
            continue
        if "default" in port and port.get("default") not in (None, ""):
            continue
        if isinstance(supplied.get(name), str) and supplied[name].strip():
            continue
        missing.append(str(name))
    return missing


def _missing_file_block_reason(
    contract_nodes: Sequence[Mapping[str, Any]], missing_ports: Sequence[str]
) -> str:
    first_pid = str(_port_map(contract_nodes[0].get("plugin")).get("id") or "") if contract_nodes else ""
    accepts = FIRST_NODE_ACCEPTS.get(first_pid)
    exts = accepts[1] if accepts else ()
    if first_pid == "doc-extract" and exts:
        return f"请先从素材库勾选至少 1 份文档（{'/'.join(exts)}），或在下方选择本地文件"
    if exts:
        return f"请先从素材库勾选至少 1 份兼容素材（{'/'.join(exts)}），或在下方选择本地文件"
    return f"首节点缺少必填文件输入（{', '.join(missing_ports)}），请先勾选素材或在下方选择本地文件"


def _suggested_recipes(materials: Sequence[Mapping[str, Any]]) -> list[str]:
    """0 兼容时的推荐配方：后缀命中即推荐（按 BUILTIN_RECIPES 声明序）。"""
    exts = {str(m.get("ext")) for m in materials if m.get("has_file") and m.get("ext")}
    return [
        str(r["id"]) for r in BUILTIN_RECIPES
        if exts & {str(x) for x in r["accepts_extensions"]}
    ]


def build_preflight_summary(
    *,
    pipeline_id: str,
    pipeline_name: str,
    contract_nodes: list[dict[str, Any]],
    materials: list[dict[str, Any]],
    missing_plugins: Sequence[str],
    ai: Mapping[str, Any],
) -> dict[str, Any]:
    """纯函数装配 §2.2 预检载荷（can_run 五条判定见模块 docstring）。"""
    contract_errors = validate_pipeline_contract(contract_nodes)
    nodes_display = [
        _node_display(n, i + 1, ai) for i, n in enumerate(contract_nodes)
    ]
    ai_nodes = [n for n in nodes_display if n["uses_ai"]]
    uses_ai = bool(ai_nodes)
    ai_configured = bool(ai.get("configured"))
    routed_profiles = [
        {"node": n["id"], "task": PLUGIN_DISPLAY_META.get(str(n["plugin_id"]), {}).get("ai_task"),
         "profile": n["routed_profile"]}
        for n in ai_nodes
    ]
    if not uses_ai:
        label = "纯本地处理 · 0 次大模型调用（免费）"
    elif ai_configured:
        label = f"含 {len(ai_nodes)} 个 AI 节点 · 约 {len(ai_nodes)} 次大模型调用"
    else:
        label = f"含 {len(ai_nodes)} 个 AI 节点 · AI 未配置（可先在 #settings 配置文本对话模型）"

    last_pid = str(nodes_display[-1]["plugin_id"]) if nodes_display else ""
    has_sink = last_pid == "material-sink"
    safety = {
        "mutates_source_materials": False,
        "writes_preview_material": has_sink,
        "output_scope": "material_preview" if has_sink else "preview_workspace",
        "note": _SAFETY_SINK_NOTE if has_sink else _SAFETY_PREVIEW_NOTE,
    }
    input_check, compatible, _ = _input_check(contract_nodes, materials)

    reasons: list[str] = []
    if missing_plugins:
        reasons.append("链上插件不可用（未安装/未过契约门）: " + "、".join(missing_plugins))
    if contract_errors:
        reasons.append("契约校验未过: " + "；".join(contract_errors))
    if uses_ai and not ai_configured:
        reasons.append("链上含 AI 节点但文本对话模型未配置——请先在 #settings 配置")
    if materials and not compatible:
        reasons.append(
            f"绑定的 {len(materials)} 项素材中无兼容文件"
            f"（{input_check['skipped'][0]['reason'] if input_check['skipped'] else '需要兼容文件'}）"
        )
    elif not materials:
        missing_file_ports = _missing_required_file_ports(contract_nodes)
        if missing_file_ports:
            reasons.append(_missing_file_block_reason(contract_nodes, missing_file_ports))
    suggested = _suggested_recipes(materials) if materials and not compatible else []
    return {
        "ok": True,
        "pipeline_id": pipeline_id,
        "pipeline_name": pipeline_name,
        "can_run": not reasons,
        "block_reason": "；".join(reasons) if reasons else None,
        "input_check": input_check,
        "compute": {
            "uses_ai": uses_ai,
            "ai_nodes_count": len(ai_nodes),
            "estimated_llm_calls": len(ai_nodes),
            "ai_configured": ai_configured,
            "routed_profiles": routed_profiles,
            "label": label,
        },
        "safety": safety,
        "nodes_display": nodes_display,
        "suggested_recipes": suggested,
    }
