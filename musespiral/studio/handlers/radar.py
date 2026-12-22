"""Studio v1.3/v1.4 资讯雷达可视化飞轮端点处理器（轨道 E1 / F2，L4 Presentation）。

路由映射：
  - GET  /api/radar/dates   → _radar_dates_payload（纯读可用历史日报日期清单）
  - GET  /api/radar/preview → _radar_preview_payload（纯读零落盘）
  - POST /api/radar/import  → _action_radar_import（confirm:true，幂等入池）
  - POST /api/radar/draft   → _action_radar_draft（confirm:true，仅生成 status: draft）

安全红线：
  - HTTP 层禁止接受任意外部 `source` 文件路径，仅允许在 `default_radar_dir()` 内按
    `date`（YYYY-MM-DD）解析，并强制执行 `is_sensitive_radar_path()` 双重硬拒绝。
"""
from __future__ import annotations

import re
from typing import Any

from ...core.radar_bridge import DEFAULT_TIERS, VALID_TIERS, is_sensitive_radar_path
from ...services import radar_bridge_service
from ..security import _HttpError, _StudioContext, _query_str

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date_opt(raw: Any) -> str | None:
    if raw is None:
        return None
    val = str(raw).strip()
    if not val:
        return None
    if is_sensitive_radar_path(val):
        raise _HttpError(400, "敏感归档路径已硬拒绝，禁止读取或导入")
    if not _DATE_RE.fullmatch(val):
        raise _HttpError(400, f"date 须为 YYYY-MM-DD 格式: {val!r}")
    return val


def _parse_tiers_opt(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return DEFAULT_TIERS
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
    elif isinstance(raw, list):
        parts = [str(p).strip() for p in raw if str(p).strip()]
    else:
        raise _HttpError(400, "tiers 必须是字符串数组或逗号分隔字符串")
    if not parts:
        return DEFAULT_TIERS
    out: list[str] = []
    for p in parts:
        if p not in VALID_TIERS:
            raise _HttpError(400, f"不支持的雷达层级: {p!r}（可选: {', '.join(VALID_TIERS)}）")
        if p not in out:
            out.append(p)
    return tuple(out)


def _parse_limit_opt(raw: Any, default: int = 15) -> int:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise _HttpError(400, "limit 必须是整数")
    try:
        val = int(raw)
    except (TypeError, ValueError):
        raise _HttpError(400, "limit 必须是整数") from None
    if val < 1 or val > 50:
        raise _HttpError(400, "limit 须在 1–50 之间")
    return val


def _reject_arbitrary_source(data: dict[str, Any]) -> None:
    """HTTP 层硬拒绝任意外部路径参数，防止本地文件探测或路径穿越。"""
    if "source" in data and data.get("source") not in (None, ""):
        raw = str(data.get("source") or "")
        if is_sensitive_radar_path(raw):
            raise _HttpError(400, "敏感归档路径已硬拒绝，禁止读取或导入")
        raise _HttpError(400, "HTTP 雷达接口仅允许通过 date 读取受控雷达目录，禁止传入自定义 source 路径")


def _radar_dates_payload(ctx: _StudioContext, qs: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/radar/dates?limit= — 只读返回受控雷达目录内的可用历史日报日期。"""
    if qs.get("source"):
        raw = (qs.get("source") or [""])[0]
        if is_sensitive_radar_path(raw):
            raise _HttpError(400, "敏感归档路径已硬拒绝，禁止读取或导入")
        raise _HttpError(400, "HTTP 雷达接口仅允许读取受控雷达目录，禁止传入自定义 source 路径")
    limit = _parse_limit_opt(_query_str(qs, "limit"), default=30)
    try:
        return radar_bridge_service.list_radar_dates(None, limit=limit)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _radar_preview_payload(ctx: _StudioContext, qs: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/radar/preview?date=&tiers=&limit= — 只读预览资讯雷达日报。"""
    if qs.get("source"):
        raw = (qs.get("source") or [""])[0]
        if is_sensitive_radar_path(raw):
            raise _HttpError(400, "敏感归档路径已硬拒绝，禁止读取或导入")
        raise _HttpError(400, "HTTP 雷达接口仅允许通过 date 读取受控雷达目录，禁止传入自定义 source 路径")
    day = _parse_date_opt(_query_str(qs, "date"))
    tiers = _parse_tiers_opt(_query_str(qs, "tiers"))
    limit = _parse_limit_opt(_query_str(qs, "limit"), default=15)
    try:
        res = radar_bridge_service.preview_radar_digest(
            None, date=day, tiers=tiers, limit=limit
        )
        return {"available": True, **res}
    except ValueError as exc:
        msg = str(exc)
        if "敏感" in msg:
            raise _HttpError(400, msg) from None
        if day is not None:
            raise _HttpError(404, msg) from None
        return {
            "ok": True,
            "available": False,
            "reason": msg,
            "date": "",
            "source_file": "",
            "items": [],
        }


def _action_radar_import(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/radar/import {confirm:true, date?, tiers?, limit?, uris?, dry_run?, tags?}。"""
    _reject_arbitrary_source(data)
    day = _parse_date_opt(data.get("date"))
    tiers = _parse_tiers_opt(data.get("tiers"))
    limit = _parse_limit_opt(data.get("limit"), default=15)
    dry_run = bool(data.get("dry_run", False))
    uris = data.get("uris")
    if uris is not None and not isinstance(uris, list):
        raise _HttpError(400, "uris 必须是字符串数组")
    tags = data.get("tags")
    if tags is not None and not isinstance(tags, list):
        raise _HttpError(400, "tags 必须是字符串数组")
    try:
        return radar_bridge_service.import_radar_digest(
            None,
            date=day,
            tiers=tiers,
            limit=limit,
            dry_run=dry_run,
            tags=tags,
            only_uris=uris,
        )
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_radar_draft(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/radar/draft {confirm:true, date?, tiers?, topic_index?, uri?, style_dna_id?, use_ai?}。"""
    _reject_arbitrary_source(data)
    day = _parse_date_opt(data.get("date"))
    tiers = _parse_tiers_opt(data.get("tiers"))
    uri = str(data.get("uri") or "").strip() or None
    raw_idx = data.get("topic_index", 0)
    if isinstance(raw_idx, bool):
        raise _HttpError(400, "topic_index 必须是非负整数")
    try:
        topic_index = int(raw_idx)
    except (TypeError, ValueError):
        raise _HttpError(400, "topic_index 必须是非负整数") from None
    if topic_index < 0:
        raise _HttpError(400, "topic_index 必须是非负整数")
    style_dna_id = str(data.get("style_dna_id") or "").strip() or None
    use_ai = bool(data.get("use_ai", False))
    try:
        return radar_bridge_service.draft_from_radar(
            ctx.root,
            path_or_dir=None,
            date=day,
            tiers=tiers,
            topic_index=topic_index,
            uri=uri,
            style_dna_id=style_dna_id,
            use_ai=use_ai,
        )
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


__all__ = [
    "_action_radar_draft",
    "_action_radar_import",
    "_radar_dates_payload",
    "_radar_preview_payload",
]
