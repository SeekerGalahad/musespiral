"""AI 文生图服务版本树与持久化索引子模块（从 media_gen_service.py 拆出，ENG-02）。"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from ..jobs.store import now_iso as _now_iso
from . import materials_service
from .media_gen_io import _attach_parent

logger = logging.getLogger(__name__)


def _tree_index_path() -> Path:
    """已采纳版本树索引路径 `~/.musespiral/media_preview/tree_index.json`。"""
    from . import media_gen_service as svc

    return Path(svc.preview_dir()) / svc.TREE_INDEX_FILENAME


def _quarantine_corrupt_tree_index(target: Path) -> None:
    """坏文件宽容（A1.3）：JSON 损坏时重命名为 `.corrupt.<ts>` 并以空索引继续。"""
    from . import media_gen_service as svc

    corrupt = target.parent / f"{svc.TREE_INDEX_FILENAME}.corrupt.{int(time.time())}"
    try:
        os.replace(target, corrupt)
    except OSError:
        pass


def _normalize_tree_node(preview_id: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    """将磁盘或内存节点归一为完整内部表示（同时保留 root_preview_id 与 root 别名）。"""
    from . import media_gen_service as svc

    root_pid = str(raw.get("root_preview_id") or raw.get("root") or preview_id)
    if not svc._PREVIEW_ID_RE.match(root_pid):
        root_pid = preview_id
    try:
        mtime = float(raw.get("mtime") or 0.0)
    except (TypeError, ValueError):
        return None
    if mtime <= 0.0:
        return None
    return {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(raw.get("parent_preview_id") or ""),
        "parent_material_id": str(raw.get("parent_material_id") or ""),
        "op": "edit" if raw.get("op") == "edit" else "generate",
        "edit_instruction": str(raw.get("edit_instruction") or ""),
        "material_id": str(raw.get("material_id") or ""),
        "mtime": mtime,
        "adopted_at": str(raw.get("adopted_at") or ""),
        "w": int(raw.get("w") or 0),
        "h": int(raw.get("h") or 0),
        "bytes": int(raw.get("bytes") or 0),
        "created_at": str(raw.get("created_at") or ""),
    }


_TREE_SERIALIZE_KEYS: tuple[str, ...] = (
    "preview_id", "root_preview_id", "parent_preview_id", "parent_material_id",
    "op", "edit_instruction", "material_id", "mtime", "adopted_at",
    "w", "h", "bytes", "created_at",
)


def _serialize_tree_node(node: dict[str, Any]) -> dict[str, Any]:
    """内部树节点 → tree_index.json 落盘 Schema（不含内部 root 别名）。"""
    return {k: node[k] for k in _TREE_SERIALIZE_KEYS}


def _ensure_tree_loaded_locked() -> None:
    """路径感知懒加载（调用方须已持 `_ADOPT_LOCK`）：路径变化或首次访问时从盘加载。"""
    from . import media_gen_service as svc

    target = _tree_index_path()
    if svc._TREE_CACHE_PATH == target:
        return
    svc._ADOPTED_TREE.clear()
    svc._TREE_CACHE_PATH = target
    if not target.is_file():
        return
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), dict):
            raise ValueError("tree_index schema invalid")
    except (OSError, json.JSONDecodeError, ValueError):
        _quarantine_corrupt_tree_index(target)
        return
    cutoff = time.time() - svc.ADOPTED_TREE_TTL_DAYS * 86400
    items: list[tuple[str, dict[str, Any]]] = []
    for pid, raw in payload["nodes"].items():
        if not isinstance(pid, str) or not svc._PREVIEW_ID_RE.match(pid) or not isinstance(raw, dict):
            continue
        norm = _normalize_tree_node(pid, raw)
        if norm is None or norm["mtime"] < cutoff:
            continue
        items.append((pid, norm))
    items.sort(key=lambda kv: (kv[1]["adopted_at"], kv[1]["mtime"], kv[0]))
    if len(items) > svc.ADOPTED_TREE_MAX:
        items = items[-svc.ADOPTED_TREE_MAX:]
    for pid, norm in items:
        svc._ADOPTED_TREE[pid] = norm


def _flush_tree_index_locked() -> None:
    """原子落盘 `tree_index.json`（mkstemp → flush → fsync → os.replace；须持 `_ADOPT_LOCK`）。"""
    from . import media_gen_service as svc

    target = _tree_index_path()
    directory = target.parent
    tmp_path: str | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        cutoff = time.time() - svc.ADOPTED_TREE_TTL_DAYS * 86400
        nodes_out: dict[str, dict[str, Any]] = {}
        for pid, node in svc._ADOPTED_TREE.items():
            if node.get("mtime", 0.0) >= cutoff:
                nodes_out[pid] = _serialize_tree_node(node)
        doc = {
            "schema_version": svc.TREE_INDEX_SCHEMA_VERSION,
            "updated_at": _now_iso(),
            "nodes": nodes_out,
        }
        fd, tmp_path = tempfile.mkstemp(
            dir=str(directory), prefix=".tree_index.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        os.replace(tmp_path, target)
        tmp_path = None
    except OSError as err:
        logger.warning("tree_index.json 落盘失败（不回滚素材）: %s", err)
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def reset_tree_cache() -> None:
    """清空内存树缓存与路径标记（用于测试模拟进程重启）。"""
    from . import media_gen_service as svc

    with svc._ADOPT_LOCK:
        svc._adopted.clear()
        svc._ADOPTED_TREE.clear()
        svc._TREE_CACHE_PATH = None


def _tree_position(preview_id: str) -> dict[str, Any] | None:
    """读一个预览在版本树里的位置 {root_preview_id, parent_*, op, ...}（旁车不在/损坏 → None）。"""
    from . import media_gen_service as svc

    path = svc.preview_dir() / f"{preview_id}.json"
    try:
        mtime = path.stat().st_mtime
        sidecar = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(sidecar, dict):
        return None
    root_pid = str(sidecar.get("root_preview_id") or preview_id)
    return {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(sidecar.get("parent_preview_id") or ""),
        "parent_material_id": str(sidecar.get("parent_material_id") or ""),
        "op": "edit" if sidecar.get("op") == "edit" else "generate",
        "edit_instruction": str(sidecar.get("edit_instruction") or ""),
        "mtime": mtime,
        "w": int(sidecar.get("width") or 0),
        "h": int(sidecar.get("height") or 0),
        "created_at": str(sidecar.get("generated_at") or ""),
    }


def _remember_tree_node(
    preview_id: str, position: dict[str, Any], adopted_base: dict[str, Any] | None = None
) -> dict[str, Any]:
    """登记树位置并原子落盘（调用方 adopt 已持锁，且该预览已落库成功）。"""
    from . import media_gen_service as svc

    row = (adopted_base or {}).get("material") or {}
    meta = (row.get("payload") or {}).get("meta") or {}
    root_pid = str(position.get("root_preview_id") or position.get("root") or preview_id)
    node = {
        "preview_id": preview_id,
        "root_preview_id": root_pid,
        "root": root_pid,
        "parent_preview_id": str(position.get("parent_preview_id") or ""),
        "parent_material_id": str(position.get("parent_material_id") or ""),
        "op": "edit" if position.get("op") == "edit" else "generate",
        "edit_instruction": str(position.get("edit_instruction") or meta.get("edit_instruction") or ""),
        "material_id": str((adopted_base or {}).get("id") or row.get("id") or ""),
        "mtime": float(position.get("mtime") or time.time()),
        "adopted_at": _now_iso(),
        "w": int(meta.get("width") or position.get("w") or 0),
        "h": int(meta.get("height") or position.get("h") or 0),
        "bytes": int(meta.get("bytes") or 0),
        "created_at": str(meta.get("generated_at") or position.get("created_at") or ""),
    }
    svc._ADOPTED_TREE.pop(preview_id, None)
    svc._ADOPTED_TREE[preview_id] = node
    while len(svc._ADOPTED_TREE) > svc.ADOPTED_TREE_MAX:
        svc._ADOPTED_TREE.popitem(last=False)
    svc._flush_tree_index_locked()
    return node


def preview_tree(ref: str) -> dict[str, Any]:
    """版本树查询 → `{ok, root, nodes}`（节点按生成先后）。"""
    from . import media_gen_service as svc

    if not isinstance(ref, str) or not (svc._PREVIEW_ID_RE.match(ref) or svc._MATERIAL_ID_RE.match(ref)):
        raise svc.MediaGenServiceError(
            f"id 必须是 16 位 hex 预览 id 或 12 位 hex 素材 id: {ref!r}"
        )
    adopted_cutoff = time.time() - svc.ADOPTED_TREE_TTL_DAYS * 86400
    with svc._ADOPT_LOCK:
        svc._ensure_tree_loaded_locked()
        remembered = [
            (pid, dict(tree))
            for pid, tree in svc._ADOPTED_TREE.items()
            if float(tree.get("mtime") or 0.0) >= adopted_cutoff
        ]
        adopted = {pid: svc._adopted[pid] for pid, _tree in remembered if pid in svc._adopted}
    live = svc._live_sidecars()
    root = _tree_root(ref, live, dict(remembered), adopted)
    nodes: list[tuple[float, dict[str, Any]]] = []
    for pid, (sidecar, _image, mtime) in live.items():
        if _sidecar_root(pid, sidecar) != root:
            continue
        try:
            size = _image.stat().st_size
        except OSError:
            node = svc._adopted_node_locked(pid)
            if node is not None:
                nodes.append((mtime, node))
            continue
        node = {
            "preview_id": pid,
            "op": "edit" if sidecar.get("op") == "edit" else "generate",
            "edit_instruction": str(sidecar.get("edit_instruction") or ""),
            "w": sidecar.get("width") or 0,
            "h": sidecar.get("height") or 0,
            "bytes": size,
            "created_at": str(sidecar.get("generated_at") or ""),
            "adopted": False,
        }
        _attach_parent(node, sidecar.get("parent_preview_id"), sidecar.get("parent_material_id"))
        nodes.append((mtime, node))
    for pid, tree in remembered:
        node_root = str(tree.get("root_preview_id") or tree.get("root") or pid)
        if node_root == root and pid not in live:
            rendered = _adopted_node(pid, tree, adopted.get(pid))
            if rendered is not None:
                nodes.append((float(tree["mtime"]), rendered))
    nodes.sort(key=lambda item: (item[0], item[1]["preview_id"]))
    return {"ok": True, "root": root, "nodes": [node for _mtime, node in nodes]}


def _adopted_node_locked(preview_id: str) -> dict[str, Any] | None:
    """锁内取一个已采纳节点的树呈现（未登记树位置 / 已过 30d TTL → None）。"""
    from . import media_gen_service as svc

    cutoff = time.time() - svc.ADOPTED_TREE_TTL_DAYS * 86400
    with svc._ADOPT_LOCK:
        svc._ensure_tree_loaded_locked()
        tree = svc._ADOPTED_TREE.get(preview_id)
        tree_copy = dict(tree) if tree is not None else None
        entry = svc._adopted.get(preview_id)
    if tree_copy is None or float(tree_copy.get("mtime") or 0.0) < cutoff:
        return None
    return _adopted_node(preview_id, tree_copy, entry)


def _live_sidecars() -> dict[str, tuple[dict[str, Any], Any, float]]:
    """未过期预览 → {preview_id: (旁车, 图像路径, 旁车 mtime)}。"""
    from . import media_gen_service as svc

    cutoff = time.time() - svc.PREVIEW_TTL_HOURS * 3600
    out: dict[str, tuple[dict[str, Any], Any, float]] = {}
    try:
        entries = list(svc.preview_dir().iterdir())
    except OSError:
        return out
    for path in entries:
        if path.suffix != ".json" or not svc._PREVIEW_ID_RE.match(path.stem):
            continue
        try:
            mtime = path.stat().st_mtime
            sidecar = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if mtime < cutoff or not isinstance(sidecar, dict):
            continue
        for ext in ("png", "jpeg", "gif", "webp"):
            image = path.with_suffix(f".{ext}")
            if image.is_file():
                out[path.stem] = (sidecar, image, mtime)
                break
    return out


def _sidecar_root(preview_id: str, sidecar: dict[str, Any]) -> str:
    """节点所在树的根：旁车记的 root_preview_id；没记即自己是根。"""
    return str(sidecar.get("root_preview_id") or preview_id)


def _tree_root(
    ref: str,
    live: dict[str, tuple[dict[str, Any], Any, float]],
    remembered: dict[str, dict[str, Any]],
    adopted: dict[str, dict[str, Any] | None],
) -> str | None:
    """tree?id= 的 id → 树根；查不到 → None。"""
    from . import media_gen_service as svc

    if svc._PREVIEW_ID_RE.match(ref):
        if ref in live:
            return _sidecar_root(ref, live[ref][0])
        if ref in remembered:
            return str(remembered[ref].get("root_preview_id") or remembered[ref].get("root") or ref)
        for pid, (sidecar, _image, _mtime) in live.items():
            if sidecar.get("parent_preview_id") == ref:
                return _sidecar_root(pid, sidecar)
        return ref
    for pid in reversed(remembered):
        entry = adopted.get(pid)
        mid = (entry.get("id") if entry else None) or remembered[pid].get("material_id")
        if mid == ref:
            return _tree_root(pid, live, remembered, adopted)
    for pid, (sidecar, _image, _mtime) in live.items():
        if sidecar.get("parent_material_id") == ref:
            return _sidecar_root(pid, sidecar)
    return None


def _adopted_node(
    preview_id: str, tree: dict[str, Any], entry: dict[str, Any] | None
) -> dict[str, Any] | None:
    """已采纳节点：优先以 materials_service 当前素材元数据补全，已删则降级快照字段。"""
    from . import media_gen_service as svc

    mid = str((entry.get("id") if entry else None) or tree.get("material_id") or "")
    if not mid:
        return None
    row: dict[str, Any] | None = None
    if svc._MATERIAL_ID_RE.match(mid):
        row = materials_service.get_material(mid)
    material_deleted = False
    if row is None and entry is not None:
        material_deleted = True
        row = entry.get("material") or {}
    elif row is None:
        material_deleted = True

    if row:
        meta = (row.get("payload") or {}).get("meta") or {}
        chain = (row.get("provenance") or {}).get("chain") or [{}]
        op_val = "edit" if (chain[0] or {}).get("op") == "edit" else "generate"
        edit_ins = str(meta.get("edit_instruction") or tree.get("edit_instruction") or "")
        w_val = meta.get("width") or tree.get("w") or 0
        h_val = meta.get("height") or tree.get("h") or 0
        b_val = meta.get("bytes") or tree.get("bytes") or 0
        c_val = str(meta.get("generated_at") or tree.get("created_at") or "")
    else:
        op_val = "edit" if tree.get("op") == "edit" else "generate"
        edit_ins = str(tree.get("edit_instruction") or "")
        w_val, h_val, b_val = int(tree.get("w") or 0), int(tree.get("h") or 0), int(tree.get("bytes") or 0)
        c_val = str(tree.get("created_at") or "")
    node: dict[str, Any] = {
        "preview_id": preview_id, "op": op_val, "edit_instruction": edit_ins,
        "w": w_val, "h": h_val, "bytes": b_val, "created_at": c_val,
        "adopted": True, "material_id": mid,
    }
    if material_deleted:
        node["material_deleted"] = True
    _attach_parent(node, tree.get("parent_preview_id"), tree.get("parent_material_id"))
    return node
