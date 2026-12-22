"""持久化 Brand Kit 视觉资产包服务（Wave 1 · Phase 1B，L2 Service）。

原子持久化到 `~/.musespiral/brand_kits.json`，无文件时只读回退内置暖纸默认 Kit
（零副作用读面）。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .. import config
from ..core.visual import brand_kit as bk_core
from ..infra.storage.filesystem import atomic_write_bytes

BRAND_KITS_FILENAME = "brand_kits.json"
_LOCK = threading.Lock()


class BrandKitError(ValueError):
    """Brand Kit 业务校验或不存在错误。"""


def brand_kits_path(*, home_dir: Path | None = None) -> Path:
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    return base / BRAND_KITS_FILENAME


def _load_raw(path: Path) -> tuple[list[dict[str, Any]], str]:
    if not path.is_file():
        default = bk_core.default_brand_kit()
        return [default], default["id"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        default = bk_core.default_brand_kit()
        return [default], default["id"]
    raw_kits = data.get("kits") if isinstance(data, dict) else None
    if not isinstance(raw_kits, list) or not raw_kits:
        default = bk_core.default_brand_kit()
        return [default], default["id"]
    kits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_kits:
        if not isinstance(row, dict) or bk_core.validate_brand_kit(row):
            continue
        norm = bk_core.normalize_brand_kit(row)
        if norm["id"] in seen:
            continue
        seen.add(norm["id"])
        kits.append(norm)
    if not kits:
        default = bk_core.default_brand_kit()
        return [default], default["id"]
    default_id = str(data.get("default_id") or "").strip().lower()
    if default_id not in seen:
        flagged = next((k["id"] for k in kits if k.get("is_default")), "")
        default_id = flagged or kits[0]["id"]
    for kit in kits:
        kit["is_default"] = kit["id"] == default_id
    return kits, default_id


def _save_raw(path: Path, kits: list[dict[str, Any]], default_id: str) -> None:
    for kit in kits:
        kit["is_default"] = kit["id"] == default_id
    payload = {
        "schema_version": bk_core.SCHEMA_VERSION,
        "default_id": default_id,
        "kits": kits,
    }
    raw_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, raw_bytes)


def list_brand_kits(*, home_dir: Path | None = None) -> dict[str, Any]:
    """列出全部 Brand Kit 与当前默认 ID（纯只读）。"""
    path = brand_kits_path(home_dir=home_dir)
    kits, default_id = _load_raw(path)
    return {"ok": True, "default_id": default_id, "kits": kits, "total": len(kits)}


def get_brand_kit(kit_id: str | None = None, *, home_dir: Path | None = None) -> dict[str, Any] | None:
    """按 ID 读取 Brand Kit；kit_id 为空时返回当前默认 Kit。"""
    path = brand_kits_path(home_dir=home_dir)
    kits, default_id = _load_raw(path)
    target = str(kit_id or "").strip().lower() or default_id
    for kit in kits:
        if kit["id"] == target:
            return dict(kit)
    return None


def save_brand_kit(raw: dict[str, Any], *, home_dir: Path | None = None) -> dict[str, Any]:
    """新增或更新一个 Brand Kit，原子落盘。"""
    errors = bk_core.validate_brand_kit(raw)
    if errors:
        raise BrandKitError("; ".join(errors))
    norm = bk_core.normalize_brand_kit(raw)
    path = brand_kits_path(home_dir=home_dir)
    with _LOCK:
        kits, default_id = _load_raw(path)
        idx = next((i for i, k in enumerate(kits) if k["id"] == norm["id"]), None)
        if idx is None:
            if len(kits) >= bk_core.MAX_KITS:
                raise BrandKitError(f"Brand Kit 数量已达上限 ({bk_core.MAX_KITS})")
            kits.append(norm)
        else:
            kits[idx] = norm
        if norm.get("is_default"):
            default_id = norm["id"]
        _save_raw(path, kits, default_id)
    return {"ok": True, "kit": norm, "default_id": default_id, "kits": kits}


def set_default_brand_kit(kit_id: str, *, home_dir: Path | None = None) -> dict[str, Any]:
    """将指定 Brand Kit 设为默认。"""
    target = str(kit_id or "").strip().lower()
    path = brand_kits_path(home_dir=home_dir)
    with _LOCK:
        kits, _default_id = _load_raw(path)
        if not any(k["id"] == target for k in kits):
            raise BrandKitError(f"Brand Kit 不存在: {kit_id}")
        _save_raw(path, kits, target)
    return {"ok": True, "default_id": target, "kits": kits}


def delete_brand_kit(kit_id: str, *, home_dir: Path | None = None) -> dict[str, Any]:
    """删除指定 Brand Kit（至少保留 1 个有效 Kit）。"""
    target = str(kit_id or "").strip().lower()
    path = brand_kits_path(home_dir=home_dir)
    with _LOCK:
        kits, default_id = _load_raw(path)
        remaining = [k for k in kits if k["id"] != target]
        if len(remaining) == len(kits):
            raise BrandKitError(f"Brand Kit 不存在: {kit_id}")
        if not remaining:
            raise BrandKitError("至少保留 1 个 Brand Kit，不能全部删除")
        if default_id == target:
            default_id = remaining[0]["id"]
        _save_raw(path, remaining, default_id)
    return {"ok": True, "deleted_id": target, "default_id": default_id, "kits": remaining}


def resolve_media_gen_defaults(
    brand_kit_id: str | None = None, *, home_dir: Path | None = None
) -> dict[str, Any] | None:
    """解析生图默认 Brand Kit 锚点（仅在用户已落盘持久化 brand_kits.json 时生效，未配置返 None）。"""
    path = brand_kits_path(home_dir=home_dir)
    if not path.is_file():
        return None
    kit = get_brand_kit(brand_kit_id, home_dir=home_dir)
    if kit is None:
        return None
    refs = [str(r).strip() for r in (kit.get("style_ref_material_ids") or []) if str(r).strip()]
    return {
        "brand_kit_id": kit["id"],
        "theme": kit.get("theme"),
        "style_ref_material_id": refs[0] if refs else None,
    }
