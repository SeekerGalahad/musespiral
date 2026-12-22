"""AI 文生图服务 IO/旁车/健康探针子模块（从 media_gen_service.py 拆出，ENG-02）。"""
from __future__ import annotations

import io
import json
import time
from typing import Any

from ..infra import media_store
from . import materials_service


def preview_dir() -> Any:
    """预览目录 `~/.musespiral/media_preview/`（随 MUSESPIRAL_HOME 隔离解析）。"""
    from .. import config

    return config.home_dir() / "media_preview"


def _gc_stale_previews() -> int:
    """顺带 GC：删超过 TTL 的预览文件（图像+sidecar），返回删除数。"""
    from . import media_gen_service as svc

    removed = 0
    cutoff = time.time() - svc.PREVIEW_TTL_HOURS * 3600
    try:
        entries = list(svc.preview_dir().iterdir())
    except OSError:
        return 0
    for path in entries:
        name = path.name
        if (
            name == svc.TREE_INDEX_FILENAME
            or name.startswith(".tree_index.")
            or name.startswith(f"{svc.TREE_INDEX_FILENAME}.corrupt.")
        ):
            continue
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def _publish_event(event_type: str, payload: dict[str, Any]) -> None:
    """向 Tier B2 SSE 事件总线发布事件（失败静默跳过，绝不阻断主流程）。"""
    try:
        from ..infra import events as _events

        bus_fn = getattr(_events, "default_bus", None)
        if callable(bus_fn):
            bus_fn().publish(event_type, payload)
    except Exception:  # noqa: BLE001 - 观测面不阻断主事务
        pass


def _validate_edit_params(
    op: Any, parent_preview_id: Any, parent_material_id: Any
) -> tuple[str, str, str]:
    """修图入参形状门 → (op, 父预览 id, 父素材 id)（空串=未给）。"""
    from . import media_gen_service as svc

    op_name = op or "generate"
    if op_name not in svc.PREVIEW_OPS:
        raise svc.MediaGenServiceError(f"op 只支持 {'/'.join(svc.PREVIEW_OPS)}: {op!r}")
    parent_preview_id = parent_preview_id.strip() if isinstance(parent_preview_id, str) else ""
    parent_material_id = parent_material_id.strip() if isinstance(parent_material_id, str) else ""
    if parent_preview_id and not svc._PREVIEW_ID_RE.match(parent_preview_id):
        raise svc.MediaGenServiceError(
            f"parent_preview_id 必须是 16 位 hex: {parent_preview_id!r}"
        )
    if parent_material_id and not svc._MATERIAL_ID_RE.match(parent_material_id):
        raise svc.MediaGenServiceError(
            f"parent_material_id 必须是 12 位 hex: {parent_material_id!r}"
        )
    if parent_preview_id and parent_material_id:
        raise svc.MediaGenServiceError("parent_preview_id 与 parent_material_id 互斥（父节点恰一个）")
    if op_name == "edit" and not (parent_preview_id or parent_material_id):
        raise svc.MediaGenServiceError("op=edit 需要 parent_preview_id 或 parent_material_id 之一")
    if op_name == "generate" and (parent_preview_id or parent_material_id):
        raise svc.MediaGenServiceError("给了父节点时 op 必须是 edit")
    return op_name, parent_preview_id, parent_material_id


def _read_edit_source(
    parent_preview_id: str, parent_material_id: str
) -> tuple[bytes, str, str]:
    """修图输入图 → (原图字节, 魔数 ext, 继承到的 root_preview_id；继承不到为空串)。"""
    from . import media_gen_service as svc

    if parent_preview_id:
        try:
            image, _ctype = read_preview_image(parent_preview_id)
        except (FileNotFoundError, ValueError) as err:
            raise svc.MediaGenServiceError(f"父预览不可读: {err}") from None
        return image, media_store.sniff_format(image[:64]), _inherited_root(parent_preview_id)
    try:
        image, _ctype = materials_service.read_material_file(parent_material_id, "full")
    except (FileNotFoundError, ValueError) as err:
        raise svc.MediaGenServiceError(f"父素材不可读: {err}") from None
    return image, media_store.sniff_format(image[:64]), ""


def _read_sidecar(preview_id: Any) -> dict[str, Any] | None:
    """宽容读旁车（形状错/不存在/坏 JSON/非对象 → None）。"""
    from . import media_gen_service as svc

    if not isinstance(preview_id, str) or not svc._PREVIEW_ID_RE.match(preview_id):
        return None
    try:
        sidecar = json.loads(
            (svc.preview_dir() / f"{preview_id}.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return None
    return sidecar if isinstance(sidecar, dict) else None


def _inherited_root(preview_id: str) -> str:
    """父旁车记的根（父自己就是根时=父 id）；旁车不在/损坏 → 空串（自己作根）。"""
    sidecar = _read_sidecar(preview_id)
    if sidecar is None:
        return ""
    return str(sidecar.get("root_preview_id") or preview_id)


def _attach_parent(node: dict[str, Any], parent_preview_id: Any, parent_material_id: Any) -> None:
    """节点/出参带父指针（只带有的那一个——前端画分叉连线用）。"""
    if isinstance(parent_preview_id, str) and parent_preview_id:
        node["parent_preview_id"] = parent_preview_id
    if isinstance(parent_material_id, str) and parent_material_id:
        node["parent_material_id"] = parent_material_id


def read_preview_image(preview_id: str) -> tuple[bytes, str]:
    """预览字节流读取（GET /api/media/preview 服务面）→ (bytes, content_type)。"""
    from . import media_gen_service as svc

    if not isinstance(preview_id, str) or not svc._PREVIEW_ID_RE.match(preview_id):
        raise ValueError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    directory = svc.preview_dir()
    for ext in ("png", "jpeg", "gif", "webp"):
        path = directory / f"{preview_id}.{ext}"
        if path.is_file():
            data = path.read_bytes()
            fmt = media_store.sniff_format(data)
            if fmt != ext:
                raise ValueError(f"预览文件魔数与扩展名不符: {preview_id}.{ext}")
            return data, media_store.ALLOWED_FORMATS[ext]
    raise FileNotFoundError(f"预览不存在或已过期: {preview_id}")


def read_preview_sidecar(preview_id: str) -> dict[str, Any]:
    """预览 sidecar（只读不删）；形状/存在性错 → MediaGenServiceError。"""
    from . import media_gen_service as svc

    if not isinstance(preview_id, str) or not svc._PREVIEW_ID_RE.match(preview_id):
        raise svc.MediaGenServiceError(f"preview_id 形状非法（16 位 hex）: {preview_id!r}")
    sidecar_path = svc.preview_dir() / f"{preview_id}.json"
    if not sidecar_path.is_file():
        raise svc.MediaGenServiceError(f"预览不存在或已过期: {preview_id}")
    try:
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise svc.MediaGenServiceError(f"预览元数据损坏: {preview_id}") from None
    if not isinstance(sidecar, dict):
        raise svc.MediaGenServiceError(f"预览元数据损坏: {preview_id}")
    return sidecar


def _sidecar_extras(sidecar: dict[str, Any]) -> dict[str, Any]:
    """旁车的提示词溯源键 + 修图键 + Brand Kit 键（只取存在且形状对的）。"""
    from . import media_gen_service as svc

    extras: dict[str, Any] = {}
    profile = sidecar.get("profile")
    if isinstance(profile, str) and profile:
        extras["profile"] = profile
    prompt_id = sidecar.get("prompt_id")
    if isinstance(prompt_id, str) and prompt_id:
        extras["prompt_id"] = prompt_id
    version = sidecar.get("prompt_version")
    if isinstance(version, int) and not isinstance(version, bool) and version >= 1:
        extras["prompt_version"] = version
    values = sidecar.get("values")
    if isinstance(values, dict):
        extras["values"] = {
            str(k): v for k, v in values.items() if isinstance(v, str) and v
        }
    for key in svc.SIDECAR_PROMPT_KEYS[4:]:
        value = sidecar.get(key)
        if isinstance(value, str) and value:
            extras[key] = value
    return extras


def _png_bytes_with_text(data: bytes, meta: dict[str, str]) -> bytes:
    """字节 → 带 tEXt 的 PNG（A-5 隐式标识；GB 45438-2025）。"""
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    from . import media_gen_service as svc

    png_info = PngInfo()
    for key in svc.TEXT_KEYS:
        png_info.add_text(key, str(meta.get(key) or ""))
    try:
        with Image.open(io.BytesIO(data)) as img:
            frame = img.convert("RGBA") if img.mode not in ("RGB", "RGBA") else img.copy()
            buf = io.BytesIO()
            frame.save(buf, "PNG", pnginfo=png_info)
    except Exception as err:  # noqa: BLE001 - Pillow 异常族统一转可读
        raise svc.MediaGenServiceError(f"生成图标识写入失败: {err}") from None
    return buf.getvalue()


def _drop_preview_files(preview_id: str) -> None:
    """删除一组预览临时文件（sidecar + 四扩展位图像；missing_ok 幂等）。"""
    from . import media_gen_service as svc

    directory = svc.preview_dir()
    (directory / f"{preview_id}.json").unlink(missing_ok=True)
    for ext in ("png", "jpeg", "gif", "webp"):
        (directory / f"{preview_id}.{ext}").unlink(missing_ok=True)


def _health_path() -> Any:
    from .. import config

    return config.home_dir() / "media_health.json"


def verify(*, profile: str | None = None, opener: Any = None) -> dict[str, Any]:
    """探活 media 档案 → `{ok, health:{status, detail, profile, checked_at}}`。"""
    from . import media_gen_service as svc

    health = svc._verify_connection(profile=profile, opener=opener)
    path = _health_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "health": health}


def read_health() -> dict[str, Any] | None:
    """上次验证快照（缺文件/坏 JSON → None，读侧宽容）。"""
    try:
        raw = json.loads(_health_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None
