"""MCP v1.5 工具模块（MCP 2.2，2 个通用连接器工具，严控 ≤ 250 行）。

  1. `list_connectors` (L0 只读：`--read-only` 可用，列出已注册连接器清单、能力、预设与已绑定实例计数)
  2. `sync_connector`  (L1 写入：默认 confirm=false 仅 Dry-Run 探活；confirm=true 受 `--read-only` 拒绝；
                        走统一 ConnectorRegistry 与 ingest_service，零明文凭据回显)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.connectors.spec import FORBIDDEN_SECRET_KEYS
from ...infra.connectors.registry import get_connector_registry
from ...services import ingest_service, sources_service

__all__ = ["V15_HANDLERS", "V15_TOOL_DEFINITIONS"]

V15_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_connectors",
        "description": "列出已注册的源连接器插件清单（能力、安全域、预设、来源与已绑定源计数，纯只读，绝不暴露凭据）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_disabled": {
                    "type": "boolean",
                    "default": False,
                    "description": "是否一并列出未启用白名单的本地连接器元数据与加载错误",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "sync_connector",
        "description": "按 source_id 同步任意具备 pull 能力的连接器源（默认 confirm=false 仅 Dry-Run 探活；confirm=true 受 --read-only 硬拒绝）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "已在 sources.json 注册的信息源 ID",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "写盘确认闸门（受 --read-only 拒绝）",
                },
            },
            "required": ["source_id"],
            "additionalProperties": False,
        },
    },
]


def _scrub_secrets(obj: Any) -> Any:
    """防御性脱敏：递归剥离任何疑似敏感密钥键，保证 MCP 响应零凭据泄漏。"""
    if isinstance(obj, dict):
        return {
            k: ("***" if str(k).lower() in FORBIDDEN_SECRET_KEYS else _scrub_secrets(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_scrub_secrets(v) for v in obj]
    return obj


def _handle_list_connectors(
    args: dict[str, Any], _root: Path, _read_only: bool
) -> dict[str, Any]:
    include_disabled = bool(args.get("include_disabled", False))
    reg = get_connector_registry(reload=True)
    sources = sources_service.list_sources()

    counts: dict[str, int] = {}
    for src in sources:
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is not None:
            tid = conn.spec.type_id
            counts[tid] = counts.get(tid, 0) + 1

    connectors: list[dict[str, Any]] = []
    for spec in reg.list_specs():
        connectors.append({
            "type_id": spec.type_id,
            "aliases": list(spec.aliases),
            "name": spec.name,
            "capabilities": sorted(spec.capabilities),
            "security_policy": spec.security_policy,
            "origin": spec.origin,
            "addable": spec.addable,
            "presets": [{"id": p.id, "label": p.label} for p in spec.presets],
            "instance_count": counts.get(spec.type_id, 0),
        })

    out: dict[str, Any] = {
        "ok": True,
        "count": len(connectors),
        "connectors": connectors,
    }
    if include_disabled:
        out["disabled_local"] = list(reg.disabled_local)
        out["load_errors"] = list(reg.load_errors)
    return out


def _handle_sync_connector(
    args: dict[str, Any], _root: Path, read_only: bool
) -> dict[str, Any]:
    confirm = bool(args.get("confirm", False))
    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 sync_connector(confirm=true)")

    source_id = str(args.get("source_id") or "").strip()
    if not source_id:
        raise ValueError("缺少必填参数 source_id")

    src = sources_service.get_source(source_id)
    if src is None:
        raise ValueError(f"未找到指定信息源: {source_id!r}")

    reg = get_connector_registry()
    stype = str(src.get("type") or "")
    conn = reg.resolve(stype)
    if conn is None:
        raise ValueError(f"信息源 {source_id!r} 对应的连接器类型未注册: {stype!r}")
    if "pull" not in conn.spec.capabilities:
        raise ValueError(f"连接器 {conn.spec.type_id!r} 不支持 pull 能力")

    if not confirm:
        cfg = dict(src.get("config") or {})
        probe_res = sources_service.probe_source(stype, cfg)
        return _scrub_secrets({
            "ok": True,
            "dry_run": True,
            "requires_confirm": True,
            "source_id": source_id,
            "connector": conn.spec.type_id,
            "status": str(probe_res.get("state") or "down"),
            "detail": str(probe_res.get("detail") or ""),
        })

    res = ingest_service.refresh_source(source_id)
    return _scrub_secrets({
        "ok": True,
        "dry_run": False,
        "source_id": source_id,
        "connector": conn.spec.type_id,
        **res,
    })


V15_HANDLERS = {
    "list_connectors": _handle_list_connectors,
    "sync_connector": _handle_sync_connector,
}
