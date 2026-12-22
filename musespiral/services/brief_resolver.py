"""统一简报目录多源解析器（Brief Resolver，L3 Service 辅助模块）。

解析顺序（§4.2）：
  1. 显式 `source_id`（AR-7 kebab 校验）→ 查找已注册且具备 `brief` 能力的源；
  2. 未传 `source_id` → 首个 `enabled=True` 且具备 `brief` 能力的源；
  3. 环境变量级联回退：`MUSESPIRAL_BRIEF_DIR` → `MUSESPIRAL_RADAR_DIR` → `docs/资讯雷达`。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.digest_engine import (
    RADAR_SOURCE_ID,
    DigestProfile,
    is_sensitive_digest_path,
)
from ..infra.connectors.digest_dir import (
    profile_from_config,
    safe_resolve_digest_file,
    scan_digest_files,
)
from . import sources_service

_SOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class BriefTarget:
    base_dir: Path
    profile: DigestProfile
    source_id: str
    source_label: str


def default_radar_dir() -> Path:
    """默认定位简报目录：MUSESPIRAL_BRIEF_DIR → MUSESPIRAL_RADAR_DIR → monorepo docs/资讯雷达。"""
    for env_key in ("MUSESPIRAL_BRIEF_DIR", "MUSESPIRAL_RADAR_DIR"):
        env_dir = os.environ.get(env_key, "").strip()
        if env_dir:
            return Path(env_dir).expanduser()
    here = Path(__file__).resolve()
    if len(here.parents) >= 5:
        candidate = here.parents[4] / "docs" / "资讯雷达"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "docs" / "资讯雷达"


def default_radar_profile() -> DigestProfile:
    return DigestProfile(file_glob="资讯雷达-*.md", parser="auto")


def validate_brief_source_id(source_id: str) -> str:
    val = str(source_id or "").strip()
    if not val or "/" in val or "\\" in val or ".." in val or is_sensitive_digest_path(val):
        raise ValueError(f"非法 source_id: {source_id!r}")
    if not _SOURCE_ID_RE.fullmatch(val):
        raise ValueError(f"source_id 须为 kebab ID（小写字母/数字/连字符/下划线）: {source_id!r}")
    return val


def list_brief_sources() -> list[dict[str, Any]]:
    """返回所有已启用的 brief 能力源（含环境变量/默认目录兜底项）。"""
    from ..infra.connectors.registry import get_connector_registry

    reg = get_connector_registry()
    out: list[dict[str, Any]] = []
    for src in sources_service.list_sources():
        if src.get("enabled") is False:
            continue
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is not None and "brief" in conn.spec.capabilities:
            out.append({"id": str(src["id"]), "label": str(src.get("label") or src["id"])})
    env_dir = default_radar_dir()
    if env_dir.is_dir() and not is_sensitive_digest_path(str(env_dir)):
        if not any(s["id"] == RADAR_SOURCE_ID for s in out):
            out.append({"id": RADAR_SOURCE_ID, "label": "资讯雷达"})
    return out


def resolve_brief_target(source_id: str | None = None) -> BriefTarget:
    """统一简报源解析序：显式 source_id → 首个启用 brief 源 → 环境变量/默认目录。"""
    from ..infra.connectors.registry import get_connector_registry

    reg = get_connector_registry()
    if source_id is not None and str(source_id).strip():
        sid = validate_brief_source_id(source_id)
        if sid == RADAR_SOURCE_ID and sources_service.get_source(sid) is None:
            return BriefTarget(default_radar_dir(), default_radar_profile(), RADAR_SOURCE_ID, "资讯雷达")
        src = sources_service.get_source(sid)
        if src is None:
            raise ValueError(f"简报源 source_id 不存在: {sid!r}")
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is None or "brief" not in conn.spec.capabilities:
            raise ValueError(f"源 {sid!r} 不具备 brief 简报能力")
        cfg = src.get("config") or {}
        return BriefTarget(
            Path(str(cfg["path"])).expanduser(),
            profile_from_config(cfg),
            sid,
            str(src.get("label") or sid),
        )

    for src in sources_service.list_sources():
        if src.get("enabled") is False:
            continue
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is not None and "brief" in conn.spec.capabilities:
            cfg = src.get("config") or {}
            return BriefTarget(
                Path(str(cfg["path"])).expanduser(),
                profile_from_config(cfg),
                str(src["id"]),
                str(src.get("label") or src["id"]),
            )
    return BriefTarget(default_radar_dir(), default_radar_profile(), RADAR_SOURCE_ID, "资讯雷达")


def resolve_radar_file(
    path_or_dir: str | Path | None = None,
    *,
    date: str | None = None,
    profile: DigestProfile | None = None,
) -> Path:
    """解析目标简报 Markdown 文件路径，并强制执行敏感路径与符号链接逃逸硬拒绝。"""
    target = Path(path_or_dir).expanduser() if path_or_dir else default_radar_dir()
    if is_sensitive_digest_path(str(target)):
        raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {target.name}")

    if target.is_file():
        resolved = target.resolve()
        if is_sensitive_digest_path(str(resolved)):
            raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {resolved.name}")
        return resolved

    if not target.is_dir():
        raise ValueError(f"资讯雷达路径不存在: {target}")

    prof = profile or default_radar_profile()
    files = scan_digest_files(target, prof)
    if date:
        day = str(date).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError(f"date 须为 YYYY-MM-DD 格式: {day!r}")
        chosen = next((p for d, p in files if d == day), None)
        if chosen is None:
            raise ValueError(f"未找到指定日期的资讯雷达文件: {day}")
        return safe_resolve_digest_file(target, chosen)

    if not files:
        raise ValueError(f"目录内未找到标准资讯雷达日报（{prof.file_glob}）: {target}")
    return safe_resolve_digest_file(target, files[0][1])


def list_radar_dates(
    path_or_dir: str | Path | None = None,
    *,
    limit: int = 30,
    source_id: str | None = None,
) -> dict[str, Any]:
    """列出受控简报目录内可用的历史日报日期（降序，硬过滤敏感归档与越界符号链接）。"""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 90:
        raise ValueError("limit 须为 1–90 之间的整数")
    if path_or_dir is not None:
        target_dir = Path(path_or_dir).expanduser()
        prof = default_radar_profile()
        active_sid = RADAR_SOURCE_ID
        active_label = "资讯雷达"
        sources_list: list[dict[str, Any]] = []
    else:
        bt = resolve_brief_target(source_id)
        target_dir, prof, active_sid, active_label = bt.base_dir, bt.profile, bt.source_id, bt.source_label
        sources_list = [{**s, "active": s["id"] == active_sid} for s in list_brief_sources()]

    if is_sensitive_digest_path(str(target_dir)):
        raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {target_dir.name}")
    if not target_dir.is_dir():
        return {
            "ok": True,
            "available": False,
            "reason": f"简报目录路径不存在: {target_dir}",
            "source_id": active_sid,
            "source_label": active_label,
            "sources": sources_list,
            "count": 0,
            "latest": "",
            "dates": [],
        }
    rows = scan_digest_files(target_dir, prof, max_files=limit)
    dates = [{"date": day, "source_file": p.name} for day, p in rows]
    return {
        "ok": True,
        "available": len(dates) > 0,
        "source_id": active_sid,
        "source_label": active_label,
        "sources": sources_list,
        "count": len(dates),
        "latest": dates[0]["date"] if dates else "",
        "dates": dates,
    }
