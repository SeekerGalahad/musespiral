"""AI 文生图服务采纳与修图史回溯子模块（从 media_gen_service.py 拆出，ENG-02）。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from ..core.materials import model
from ..infra import media_store
from ..jobs.store import now_iso as _now_iso
from . import materials_service
from .media_gen_io import (
    _drop_preview_files,
    _png_bytes_with_text,
    _publish_event,
    _read_sidecar,
)
from .media_gen_tree import _remember_tree_node, _tree_position

DEFAULT_COLLECTION_COLOR = "indigo"


def adopt(
    preview_id: str,
    *,
    title: str = "",
    fetched_at: str | None = None,
    tags: list[str] | None = None,
    enabled: bool | None = None,
    collection_id: str = "",
    collection_name: str = "",
    collection_color: str | None = None,
) -> dict[str, Any]:
    """采纳预览为正式素材：tEXt 标注 → 搬正 materials/files → 落库（对同一预览幂等）。"""
    from . import media_gen_service as svc

    if not isinstance(preview_id, str) or not svc._PREVIEW_ID_RE.match(preview_id):
        raise svc.MediaGenServiceError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    event_node: dict[str, Any] | None = None
    with svc._ADOPT_LOCK:
        svc._ensure_tree_loaded_locked()
        base = svc._adopted.get(preview_id)
        if base is None:
            sidecar_exists = (svc.preview_dir() / f"{preview_id}.json").is_file()
            persisted = svc._ADOPTED_TREE.get(preview_id) if not sidecar_exists else None
            if persisted is not None:
                mid = str(persisted.get("material_id") or "")
                row = materials_service.get_material(mid) if svc._MATERIAL_ID_RE.match(mid) else None
                if row is not None:
                    base = {"ok": True, "id": row["id"], "material": row, "dedup": True}
                    svc._adopted[preview_id] = base
                    while len(svc._adopted) > svc._ADOPTED_MAX:
                        svc._adopted.popitem(last=False)
        if base is None:
            position = _tree_position(preview_id)
            base = _adopt_once(preview_id, title=title, fetched_at=fetched_at)
            svc._adopted[preview_id] = base
            while len(svc._adopted) > svc._ADOPTED_MAX:
                svc._adopted.popitem(last=False)
            if position is not None:
                event_node = _remember_tree_node(preview_id, position, base)
            result = dict(base)
            replayed = False
        else:
            result = {**base, "dedup": True, "replayed": True}
            replayed = True
        result.update(
            _adopt_side_effects(
                result["material"],
                tags=tags, enabled=enabled, fresh=not replayed,
                collection_id=collection_id, collection_name=collection_name,
                collection_color=collection_color,
            )
        )
    if event_node is not None:
        _publish_event(
            "media.tree_updated",
            {
                "root_preview_id": event_node["root_preview_id"],
                "preview_id": preview_id,
                "parent_preview_id": event_node["parent_preview_id"],
                "material_id": event_node["material_id"],
                "op": event_node["op"],
                "action": "adopt",
            },
        )
    return result


def _resolve_collection(
    collection_id: str, collection_name: str, collection_color: str | None
) -> tuple[str, str]:
    """副作用要并入的集合 → (id, name)：按 id 取既有；按名复用、不存在才新建。"""
    from . import collections_service

    if collection_name:
        for row in collections_service.list_collections():
            if row.get("name") == collection_name:
                return row["id"], row["name"]
        created = collections_service.create_collection(
            collection_name, collection_color or DEFAULT_COLLECTION_COLOR
        )
        return created["id"], created["name"]
    row = collections_service.get_collection(collection_id)
    if row is None:
        raise ValueError(f"集合不存在: {collection_id!r}")
    return row["id"], row["name"]


def _adopt_side_effects(
    material: dict[str, Any],
    *,
    tags: list[str] | None,
    enabled: bool | None,
    fresh: bool,
    collection_id: str,
    collection_name: str,
    collection_color: str | None,
) -> dict[str, Any]:
    """落素材之后的副作用阶段（顺序固定：tags → enabled → 集合；失败不回滚素材）。"""
    from . import collections_service

    mid = material["id"]
    row = materials_service.get_material(mid) or material
    warnings: list[str] = []
    if tags is not None:
        try:
            row = materials_service.update_triage(mid, {"tags": tags})
        except (ValueError, OSError) as err:
            warnings.append(f"标签写入失败：{err}")
    wants_enable = (enabled is not False) if fresh else (enabled is True)
    if wants_enable and (row.get("triage") or {}).get("confidence") is None:
        try:
            row = materials_service.update_triage(mid, {"enabled": True})
        except (ValueError, OSError) as err:
            warnings.append(f"启用标记写入失败：{err}")
    collection: dict[str, str] | None = None
    if collection_id or collection_name:
        try:
            cid, name = _resolve_collection(collection_id, collection_name, collection_color)
            collections_service.append_members(cid, [mid])
            collection = {"id": cid, "name": name}
        except (ValueError, OSError) as err:
            warnings.append(f"并入集合失败：{err}")
    return {
        "material": row,
        "collection": collection,
        "tags": list((row.get("triage") or {}).get("tags") or []),
        "warnings": warnings,
    }


def _adopt_once(
    preview_id: str, *, title: str = "", fetched_at: str | None = None
) -> dict[str, Any]:
    """单次采纳的执行体（调用方 `adopt` 已持锁并做过回放判定）。"""
    from . import media_gen_service as svc

    directory = svc.preview_dir()
    sidecar_path = directory / f"{preview_id}.json"
    if not sidecar_path.is_file():
        raise svc.MediaGenServiceError(f"预览不存在或已过期: {preview_id}")
    try:
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise svc.MediaGenServiceError(f"预览元数据损坏: {preview_id}") from None
    if not isinstance(sidecar, dict):
        raise svc.MediaGenServiceError(f"预览元数据损坏: {preview_id}")
    raw = None
    for ext in ("png", "jpeg", "gif", "webp"):
        path = directory / f"{preview_id}.{ext}"
        if path.is_file():
            raw = path.read_bytes()
            break
    if raw is None:
        raise svc.MediaGenServiceError(f"预览图缺失（元数据孤立）: {preview_id}")

    info = media_store.inspect_image(raw)
    texts = {k: str(sidecar.get(k) or "") for k in svc.TEXT_KEYS}
    png = _png_bytes_with_text(raw, texts)
    if len(png) > media_store.MAX_UPLOAD_BYTES:
        raise svc.MediaGenServiceError(
            f"标注后超过 {media_store.MAX_UPLOAD_BYTES // (1024 * 1024)}MiB 上限，拒绝采纳"
        )
    sha256 = hashlib.sha256(png).hexdigest()
    fingerprint = hashlib.sha256(
        _png_bytes_with_text(raw, {**texts, "generated_at": ""})
    ).hexdigest()
    uri = f"generate://sha256:{fingerprint}"
    mid = model.make_material_id(svc.GEN_SOURCE_ID, "image", uri)
    extras = svc._sidecar_extras(sidecar)
    op = "edit" if sidecar.get("op") == "edit" else "generate"
    counts_prompt = extras.get("prompt_id") if op == "generate" else None
    existing = materials_service.get_material(mid)
    if existing is not None:
        if not (media_store.files_dir() / f"{mid}.png").is_file():
            media_store.store_original(mid, "png", png)
        if not (media_store.files_dir() / f"{mid}.thumb.webp").is_file():
            media_store.make_thumbnail(mid, png)
        _drop_preview_files(preview_id)
        _bump_prompt_stat(counts_prompt, "adopted", version=extras.get("prompt_version"))
        return {"ok": True, "id": existing["id"], "material": existing, "dedup": True}
    prompt_text = str(sidecar.get("prompt") or "").strip()
    parent_mid = str(sidecar.get("parent_material_id") or "")
    ts = fetched_at or _now_iso()
    meta = {
        "width": info["width"],
        "height": info["height"],
        "bytes": len(png),
        "format": "PNG",
        "sha256": sha256,
        "ai_generated": True,
        "prompt": prompt_text,
        "provider": str(sidecar.get("provider") or ""),
        "model": str(sidecar.get("model") or ""),
        "generated_at": str(sidecar.get("generated_at") or ts),
    }
    meta.update(extras)
    if op == "edit":
        meta["edit_chain"] = model.truncate_edit_chain(_edit_history(preview_id, sidecar))
    material = model.make_material(
        mtype="image",
        source_id=svc.GEN_SOURCE_ID,
        uri=uri,
        title=(title.strip() if isinstance(title, str) else "")
        or (prompt_text[:40] + ("…" if len(prompt_text) > 40 else ""))
        or f"ai-gen-{sha256[:8]}",
        license="AI-GENERATED",
        payload={
            "local_path": media_store.local_rel_path(mid, "png"),
            "meta": meta,
        },
        provenance={
            "chain": [{
                "from_id": parent_mid if svc._MATERIAL_ID_RE.match(parent_mid) else svc.GEN_FROM_ID,
                "op": op,
            }],
            "derived_from": [],
        },
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=ts,
    )
    media_store.store_original(mid, "png", png)
    media_store.make_thumbnail(mid, png)
    try:
        saved = materials_service.add_material(material)
    finally:
        _drop_preview_files(preview_id)
    _bump_prompt_stat(counts_prompt, "adopted", version=extras.get("prompt_version"))
    return {"ok": True, "id": saved["id"], "material": saved, "dedup": False}


def _bump_prompt_stat(prompt_id: Any, key: str, *, version: Any = None) -> None:
    """给提示词记录的一次性计数 +1（`previewed` / `adopted`）。"""
    if not isinstance(prompt_id, str) or not prompt_id:
        return
    from . import media_prompt_service as prompts

    try:
        prompts.bump_stats(prompt_id, key, version=version)
    except (prompts.MediaPromptError, prompts.MediaPromptInputError):
        pass
    except OSError:  # pragma: no cover - 盘满/权限：统计让位于主流程
        pass


def _chain_step(sidecar: dict[str, Any]) -> dict[str, Any]:
    """旁车 → 链上一步：generate 记 prompt，edit 记 instruction。"""
    if sidecar.get("op") == "edit":
        return {"op": "edit", "instruction": str(sidecar.get("edit_instruction") or "")}
    return {"op": "generate", "prompt": str(sidecar.get("prompt") or "")}


def _material_steps(row: dict[str, Any]) -> list[dict[str, Any]]:
    """素材作为祖先时的那几步。"""
    meta = (row.get("payload") or {}).get("meta") or {}
    chain = [step for step in (meta.get("edit_chain") or []) if isinstance(step, dict)]
    if chain:
        return chain
    if meta.get("ai_generated"):
        return [{"op": "generate", "prompt": str(meta.get("prompt") or "")}]
    return []


def _edit_history(preview_id: str, sidecar: dict[str, Any]) -> list[dict[str, Any]]:
    """本预览的修图史（根→叶）：从旁车向上回溯。"""
    from . import media_gen_service as svc

    steps = [_chain_step(sidecar)]
    current, seen = sidecar, {preview_id}
    while True:
        parent_id = str(current.get("parent_preview_id") or "")
        fresh = bool(parent_id) and parent_id not in seen
        parent = _read_sidecar(parent_id) if fresh else None
        if parent is not None:
            steps.append(_chain_step(parent))
            seen.add(parent_id)
            current = parent
            continue
        ancestor = (svc._adopted.get(parent_id) or {}).get("material") if fresh else None
        if ancestor is None and fresh:
            persisted = svc._ADOPTED_TREE.get(parent_id)
            if persisted is not None:
                persisted_mid = str(persisted.get("material_id") or "")
                if svc._MATERIAL_ID_RE.match(persisted_mid):
                    ancestor = materials_service.get_material(persisted_mid)
        parent_mid = str(current.get("parent_material_id") or "")
        if ancestor is None and svc._MATERIAL_ID_RE.match(parent_mid):
            ancestor = materials_service.get_material(parent_mid)
        if ancestor is not None:
            steps.extend(reversed(_material_steps(ancestor)))
        return list(reversed(steps))
