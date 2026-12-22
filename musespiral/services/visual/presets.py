"""视觉预设管理（~/.musespiral/visual_presets.d；纯 JSON 零代码）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ...core.visual.canvas import REGISTRY, validate_params
from ...infra.storage.filesystem import atomic_write_bytes

PRESETS_SUBDIR = "visual_presets.d"
KINDS: tuple[str, ...] = ("cover", "social", "infographic", "article")
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def presets_dir() -> Path:
    """预设目录 ~/.musespiral/visual_presets.d（随 MUSESPIRAL_HOME 复位）。"""
    from ... import config

    return config.home_dir() / PRESETS_SUBDIR


def _preset_path(preset_id: str) -> Path:
    pid = str(preset_id or "").strip()
    if not _KEBAB_RE.match(pid):
        raise ValueError(f"预设 id 非法: {pid!r}（须 kebab 形态，如 my-cover-1）")
    return presets_dir() / f"{pid}.json"


def _load_preset_file(preset_id: str) -> dict[str, Any] | None:
    path = _preset_path(preset_id)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def _preset_params(preset_id: Any) -> dict[str, Any] | None:
    if not isinstance(preset_id, str) or not preset_id:
        return None
    preset = _load_preset_file(preset_id)
    params = (preset or {}).get("params")
    return params if isinstance(params, dict) else None


def list_presets() -> list[dict[str, Any]]:
    """全部预设（按 id 升序；坏行宽容跳过）。"""
    d = presets_dir()
    if not d.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(d.glob("*.json")):
        row = _load_preset_file(path.stem)
        if row is None or not _KEBAB_RE.match(path.stem):
            continue
        items.append({
            "id": path.stem,
            "label": row.get("label") or path.stem,
            "template": row.get("template"),
            "kind": row.get("kind"),
        })
    return items


def save_preset(
    *,
    preset_id: str,
    template: str,
    params: dict[str, Any] | None = None,
    label: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    """预设保存（纯 JSON 落盘，同 id 幂等覆盖；零可执行痕迹）。"""
    path = _preset_path(preset_id)
    meta = REGISTRY.get(str(template or "").strip())
    if meta is None:
        raise ValueError(f"未知模板: {template!r}（注册表: {'/'.join(sorted(REGISTRY))}）")
    resolved_kind = str(kind or meta.kind).strip()
    if resolved_kind not in KINDS:
        raise ValueError(f"kind 非法: {kind!r}（可选: {'/'.join(KINDS)}）")
    if resolved_kind != meta.kind:
        raise ValueError(f"模板 {meta.id!r} 属 {meta.kind} 类，与 kind={resolved_kind!r} 不符")
    merged = validate_params(meta.params_schema, dict(params or {}), where="预设 params")
    row = {
        "id": path.stem,
        "label": str(label or path.stem),
        "template": meta.id,
        "params": merged,
        "kind": resolved_kind,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, json.dumps(row, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"id": path.stem, "path": str(path), "template": meta.id, "kind": resolved_kind}
