"""AI 文生图服务门面（G1）——preview 零落盘 / adopt 人工采纳 / verify 健康三态。

ENG-02 模块化拆分后，本文件保留公开契约、共享常量/锁/在途取消表与 `preview` 主入口，
其余职责分置于兄弟模块：`media_gen_io.py`、`media_gen_tree.py`、`media_gen_adopt.py`。
"""
from __future__ import annotations

import collections
import inspect
import json
import logging
import re
import secrets
import threading
from pathlib import Path
from typing import Any

from ..infra import media_store
from ..infra.media_gen import (
    CancelHandle,
    MediaGenCancelledError,
    MediaGenError,
    billing_for_stage,
    edit_image as _edit_image,
    generate_image as _generate_image,
    verify_connection as _verify_connection,
)
from ..jobs.store import now_iso as _now_iso
from .media_gen_adopt import (
    DEFAULT_COLLECTION_COLOR,
    _adopt_once,
    _adopt_side_effects,
    _bump_prompt_stat,
    _chain_step,
    _edit_history,
    _material_steps,
    _resolve_collection,
    adopt,
)
from .media_gen_io import (
    _attach_parent,
    _drop_preview_files,
    _gc_stale_previews,
    _health_path,
    _inherited_root,
    _png_bytes_with_text,
    _publish_event,
    _read_edit_source,
    _read_sidecar,
    _sidecar_extras,
    _validate_edit_params,
    preview_dir,
    read_health,
    read_preview_image,
    read_preview_sidecar,
    verify,
)
from .media_gen_tree import (
    _adopted_node,
    _adopted_node_locked,
    _ensure_tree_loaded_locked,
    _flush_tree_index_locked,
    _live_sidecars,
    _normalize_tree_node,
    _quarantine_corrupt_tree_index,
    _remember_tree_node,
    _serialize_tree_node,
    _sidecar_root,
    _tree_index_path,
    _tree_position,
    _tree_root,
    preview_tree,
    reset_tree_cache,
)

logger = logging.getLogger(__name__)

GEN_FROM_ID = "ai"
GEN_SOURCE_ID = "ai_gen"
PREVIEW_TTL_HOURS = 24.0
ADOPTED_TREE_TTL_DAYS = 30.0
ADOPTED_TREE_MAX = 512
TREE_INDEX_FILENAME = "tree_index.json"
TREE_INDEX_SCHEMA_VERSION = 1
_PREVIEW_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_MATERIAL_ID_RE = re.compile(r"^[0-9a-f]{12}$")
PREVIEW_OPS: tuple[str, ...] = ("generate", "edit")
TEXT_KEYS: tuple[str, ...] = ("prompt", "provider", "model", "generated_at")
SIDECAR_PROMPT_KEYS: tuple[str, ...] = (
    "profile", "prompt_id", "prompt_version", "values",
    "edit_instruction", "aspect_ratio", "source_kind", "parent_material_id",
    "brand_kit_id", "style_ref_material_id", "style_dna_id", "lock_mode",
)


class MediaGenServiceError(ValueError):
    """业务校验错误（可读消息；Studio 转 400）。"""


# ── 共享状态与并发锁（测试 monkeypatch 入口保持原位）────────────────────

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[str, dict[str, Any]] = {}

_ADOPT_LOCK = threading.Lock()
_ADOPTED_MAX = 64
_adopted: "collections.OrderedDict[str, dict[str, Any]]" = collections.OrderedDict()
_ADOPTED_TREE: "collections.OrderedDict[str, dict[str, Any]]" = collections.OrderedDict()
_TREE_CACHE_PATH: Path | None = None


def _call_with_cancel_handle(fn: Any, handle: CancelHandle, **kwargs: Any) -> Any:
    """调用 _generate_image/_edit_image：目标接受 cancel_handle 或 **kwargs 时透传。"""
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        accepts = "cancel_handle" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
    except (TypeError, ValueError):
        accepts = False
    if accepts:
        kwargs["cancel_handle"] = handle
    return fn(**kwargs)


def cancel_inflight(request_id: str) -> dict[str, Any]:
    """中断在途生图/修图请求并明确返回计费状态（A1.4；重复取消幂等）。"""
    if not isinstance(request_id, str) or not _PREVIEW_ID_RE.match(request_id):
        raise MediaGenServiceError(f"request_id 必须是 16 位 hex: {request_id!r}")
    with _INFLIGHT_LOCK:
        entry = _INFLIGHT.get(request_id)
    if entry is None:
        return {
            "ok": True,
            "request_id": request_id,
            "cancelled": False,
            "stage": "finished_or_unknown",
            "billing_status": "unknown",
            "message": "该请求已结束或不存在",
        }
    handle: CancelHandle = entry["handle"]
    first_cancel, stage = handle.cancel()
    billing_status, message = billing_for_stage(stage)
    if first_cancel:
        _publish_event(
            "media.cancelled",
            {
                "request_id": request_id,
                "stage": stage,
                "billing_status": billing_status,
            },
        )
    return {
        "ok": True,
        "request_id": request_id,
        "cancelled": True,
        "stage": stage,
        "billing_status": billing_status,
        "message": message,
    }


def preview(
    prompt: str,
    *,
    size: str = "1024x1024",
    seed: int | None = None,
    params: dict[str, Any] | None = None,
    profile: str | None = None,
    opener: Any = None,
    prompt_id: str = "",
    prompt_version: int | None = None,
    values: dict[str, str] | None = None,
    op: str | None = None,
    parent_preview_id: str = "",
    parent_material_id: str = "",
    edit_instruction: str = "",
    aspect_ratio: str | None = None,
    request_id: str | None = None,
    brand_kit_id: str | None = None,
    use_brand_kit: bool = True,
    style_dna_id: str | None = None,
) -> dict[str, Any]:
    """生成一张预览图 → `{preview_id, url, width, height, bytes, format, model, provider}`。"""
    if not isinstance(prompt, str) or not prompt.strip():
        raise MediaGenServiceError("prompt 必须是非空字符串")
    if request_id is not None and request_id != "":
        if not isinstance(request_id, str) or not _PREVIEW_ID_RE.match(request_id):
            raise MediaGenServiceError(f"request_id 必须是 16 位 hex: {request_id!r}")
        rid = request_id
    else:
        rid = secrets.token_hex(8)
    op_name, parent_preview_id, parent_material_id = _validate_edit_params(
        op, parent_preview_id, parent_material_id
    )
    dna_meta: dict[str, Any] = {}
    effective_prompt = prompt.strip()
    effective_seed = seed
    if style_dna_id and op_name != "edit":
        from . import style_dna_service

        dna = style_dna_service.get_style_dna(style_dna_id)
        if dna is not None:
            effective_prompt, dna_meta = style_dna_service.apply_visual_lock_to_prompt(
                effective_prompt, dna, supports_reference_images=False
            )
            if effective_seed is None and dna_meta.get("seed") is not None:
                effective_seed = int(dna_meta["seed"])
            if not brand_kit_id and dna.get("brand_kit_id"):
                brand_kit_id = str(dna["brand_kit_id"])
    root_preview_id = ""
    handle = CancelHandle()
    with _INFLIGHT_LOCK:
        _INFLIGHT[rid] = {"handle": handle, "op": op_name, "started_at": _now_iso()}
    try:
        if op_name == "edit":
            image, image_format, root_preview_id = _read_edit_source(
                parent_preview_id, parent_material_id
            )
            handle.raise_if_cancelled()
            result = _call_with_cancel_handle(
                _edit_image,
                handle,
                prompt=effective_prompt, image=image, image_format=image_format,
                aspect_ratio=aspect_ratio, seed=effective_seed, profile=profile, opener=opener,
            )
        else:
            handle.raise_if_cancelled()
            result = _call_with_cancel_handle(
                _generate_image,
                handle,
                prompt=effective_prompt, size=size, seed=effective_seed, params=params,
                profile=profile, opener=opener,
            )
        handle.raise_if_cancelled()
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(rid, None)
    data = result["data"]
    info = media_store.inspect_image(data)
    preview_id = secrets.token_hex(8)
    ts = _now_iso()
    if op_name == "edit":
        size = f"{info['width']}x{info['height']}"
        root_preview_id = root_preview_id or preview_id
    else:
        size = str(result.get("size") or size)
    sidecar = {
        "prompt": prompt.strip(),
        "provider": result["provider"],
        "model": result["model"],
        "generated_at": ts,
        "size": size,
        "format": info["ext"],
        "width": info["width"],
        "height": info["height"],
        "seed": seed,
    }
    if profile:
        sidecar["profile"] = str(profile)
    if values is not None:
        sidecar["prompt_id"] = str(prompt_id or "")
        sidecar["prompt_version"] = prompt_version
        sidecar["values"] = dict(values)
    if dna_meta:
        sidecar["style_dna_id"] = dna_meta["style_dna_id"]
        sidecar["lock_mode"] = dna_meta["lock_mode"]
        sidecar["seed"] = effective_seed
    bk_defaults: dict[str, Any] | None = None
    if use_brand_kit and op_name != "edit":
        from . import brand_kit_service

        bk_defaults = brand_kit_service.resolve_media_gen_defaults(brand_kit_id)
        if bk_defaults:
            sidecar["brand_kit_id"] = bk_defaults["brand_kit_id"]
            if bk_defaults.get("style_ref_material_id"):
                sidecar["style_ref_material_id"] = bk_defaults["style_ref_material_id"]
    sidecar["op"] = op_name
    if op_name == "edit":
        if parent_preview_id:
            sidecar["parent_preview_id"] = parent_preview_id
        if parent_material_id:
            sidecar["parent_material_id"] = parent_material_id
        sidecar["source_kind"] = "preview" if parent_preview_id else "material"
        sidecar["root_preview_id"] = root_preview_id
        instruction = edit_instruction.strip() if isinstance(edit_instruction, str) else ""
        sidecar["edit_instruction"] = instruction or prompt.strip()
        sent_ratio = result.get("aspect_ratio")
        if sent_ratio:
            sidecar["aspect_ratio"] = sent_ratio
    directory = preview_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{preview_id}.{info['ext']}").write_bytes(data)
    (directory / f"{preview_id}.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
    )
    _gc_stale_previews()
    if values is not None and op_name != "edit":
        _bump_prompt_stat(prompt_id, "previewed", version=prompt_version)
    _publish_event(
        "media.tree_updated",
        {
            "root_preview_id": root_preview_id or preview_id,
            "preview_id": preview_id,
            "parent_preview_id": parent_preview_id,
            "material_id": "",
            "op": op_name,
            "action": "edit" if op_name == "edit" else "generate",
        },
    )
    out = {
        "preview_id": preview_id,
        "url": f"/api/media/preview?id={preview_id}",
        "width": info["width"],
        "height": info["height"],
        "bytes": info["bytes"],
        "format": info["ext"],
        "size": size,
        "model": result["model"],
        "provider": result["provider"],
        "generated_at": ts,
    }
    if dna_meta:
        out["style_dna_id"] = dna_meta["style_dna_id"]
        out["lock_mode"] = dna_meta["lock_mode"]
        out["effective_prompt"] = effective_prompt
        if effective_seed is not None:
            out["seed"] = effective_seed
    if bk_defaults:
        out["brand_kit_id"] = bk_defaults["brand_kit_id"]
        if bk_defaults.get("style_ref_material_id"):
            out["style_ref_material_id"] = bk_defaults["style_ref_material_id"]
    if op_name == "edit":
        out.update({"op": "edit", "root_preview_id": root_preview_id,
                    "aspect_ratio": result.get("aspect_ratio")})
        _attach_parent(out, parent_preview_id, parent_material_id)
    return out


__all__ = [
    "ADOPTED_TREE_MAX",
    "ADOPTED_TREE_TTL_DAYS",
    "DEFAULT_COLLECTION_COLOR",
    "GEN_FROM_ID",
    "GEN_SOURCE_ID",
    "MediaGenCancelledError",
    "MediaGenError",
    "MediaGenServiceError",
    "PREVIEW_OPS",
    "PREVIEW_TTL_HOURS",
    "SIDECAR_PROMPT_KEYS",
    "TEXT_KEYS",
    "TREE_INDEX_FILENAME",
    "TREE_INDEX_SCHEMA_VERSION",
    "adopt",
    "cancel_inflight",
    "preview",
    "preview_dir",
    "preview_tree",
    "read_health",
    "read_preview_image",
    "read_preview_sidecar",
    "reset_tree_cache",
    "verify",
]
