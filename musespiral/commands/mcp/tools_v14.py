"""MCP v1.4 工具模块（轨道 F4，2 个工具，严控 ≤ 250 行）。

  1. `list_radar_dates`     (L0 只读：`--read-only` 下可用，列出资讯雷达历史可用日期)
  2. `sync_favvault_sparks` (L1 写入：默认 confirm=false 仅 Dry-Run；confirm=true 受 `--read-only` 拒绝；
                             未注册 favvault_nexus 源时校验 base 白名单并灰灯降级，零明文 token 泄漏)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...infra.sources import favvault_nexus
from ...services import ingest_service, radar_bridge_service, sources_service

__all__ = ["V14_HANDLERS", "V14_TOOL_DEFINITIONS"]

V14_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_radar_dates",
        "description": "列出 knowledge-hub 资讯雷达目录中可用的历史日期（YYYY-MM-DD 降序，纯只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "可选：资讯雷达目录路径"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 60, "default": 14},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "sync_favvault_sparks",
        "description": "同步 FavVault-Nexus 今日火花流至本地素材库（默认 confirm=false 仅 Dry-Run 探活；写入受 --read-only 拒绝，防环过滤 producer=musespiral）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string", "minLength": 1, "description": "可选：已注册的 favvault_nexus 源 ID（缺省取首条启用源）"},
                "base": {"type": "string", "minLength": 1, "description": "可选：未注册源时用于白名单校验与探活的 FavVault-Nexus 地址（仅限 loopback/Tailscale）"},
                "confirm": {"type": "boolean", "default": False, "description": "写盘确认闸门（受 --read-only 拒绝）"},
            },
            "additionalProperties": False,
        },
    },
]


def _resolve_favvault_source(source_id: str | None) -> dict[str, Any] | None:
    if source_id:
        src = sources_service.get_source(source_id)
        if src is None:
            raise ValueError(f"未找到指定信息源: {source_id}")
        if src.get("type") != "favvault_nexus":
            raise ValueError(f"信息源 {source_id!r} 类型为 {src.get('type')!r}，非 favvault_nexus")
        return src
    for src in sources_service.list_sources():
        if src.get("type") == "favvault_nexus" and src.get("enabled") is True:
            return src
    return None


def _handle_list_radar_dates(
    args: dict[str, Any], _root: Path, _read_only: bool
) -> dict[str, Any]:
    limit = int(args.get("limit", 14))
    return radar_bridge_service.list_radar_dates(args.get("source"), limit=limit)


def _handle_sync_favvault_sparks(
    args: dict[str, Any], _root: Path, read_only: bool
) -> dict[str, Any]:
    confirm = bool(args.get("confirm", False))
    if confirm and read_only:
        raise PermissionError("只读模式（--read-only）禁止执行 sync_favvault_sparks(confirm=true)")

    source_id = str(args.get("source_id") or "").strip() or None
    explicit_base = str(args.get("base") or "").strip() or None
    if explicit_base is not None:
        favvault_nexus.validate_nexus_base(explicit_base)

    src = _resolve_favvault_source(source_id)
    if src is None:
        client = favvault_nexus.FavVaultNexusClient(base_url=explicit_base)
        hz = client.healthz()
        reachable = not favvault_nexus.is_down(hz)
        if not confirm:
            return {
                "ok": True,
                "dry_run": True,
                "requires_confirm": True,
                "registered": False,
                "base": client.base_url,
                "status": "ok" if reachable else "down",
                "message": "尚未注册 favvault_nexus 信息源，请先在 #sources 注册后再执行同步",
            }
        return {
            "ok": True,
            "dry_run": False,
            "registered": False,
            "base": client.base_url,
            "status": "down",
            "added": 0,
            "skipped": 0,
            "skipped_loop": 0,
            "message": "尚未注册 favvault_nexus 信息源，已降级返回灰灯态；请先在 #sources 注册",
        }

    cfg = src.get("config") or {}
    cfg_base = str(cfg.get("base") or "").strip() or None
    if not confirm:
        client = favvault_nexus.FavVaultNexusClient(base_url=cfg_base)
        hz = client.healthz()
        reachable = not favvault_nexus.is_down(hz)
        return {
            "ok": True,
            "dry_run": True,
            "requires_confirm": True,
            "registered": True,
            "source_id": src["id"],
            "base": client.base_url,
            "status": "ok" if reachable else "down",
        }

    res = ingest_service.refresh_source(src["id"])
    return {
        "ok": True,
        "dry_run": False,
        "registered": True,
        **res,
    }


V14_HANDLERS = {
    "list_radar_dates": _handle_list_radar_dates,
    "sync_favvault_sparks": _handle_sync_favvault_sparks,
}
