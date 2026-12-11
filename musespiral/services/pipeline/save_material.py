"""插件流水线产物一键存入素材库（L3）。

将指定 ``run_id`` 的输出产物（``output/<artifact>`` 文件，或工作区节点内联
``article`` / ``segments`` / ``ranges`` 等端口，优先读取编辑版）沉淀为素材库
正式资产，带完整血统溯源（``provenance.chain=[{from_id: run_id, op: "plugin_pipeline"}]``）、
自动标签（``pipeline:<pipe_id>`` + 自定义标签）与可选集合追加。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...core.materials import model as material_model
from ...jobs.store import now_iso as _now_iso
from .. import collections_service, materials_service
from .engine import _RUN_ID_RE, pipeline_runs_root

_TEXT_MAX_CHARS = 200_000
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_SOURCE_ID = "plugin_pipeline"


class SaveMaterialError(ValueError):
    """参数或产物校验失败（studio 映射 400）。"""


class RunNotFoundError(FileNotFoundError):
    """run_id 不存在（studio 映射 404）。"""


def _validate_safe_name(value: str, field: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise SaveMaterialError(f"{field} 不能为空")
    if "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise SaveMaterialError(f"{field} 含非法路径字符: {value!r}")
    return raw


def _read_edited_list(node_dir: Path, filename: str, wrapper_key: str, original: Any) -> Any:
    edited = node_dir / filename
    if not edited.is_file():
        return original
    try:
        data = json.loads(edited.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return original
    if isinstance(data, dict):
        data = data.get(wrapper_key)
    return data if isinstance(data, list) else original


def _format_segments_md(segments: list[Any]) -> str:
    lines: list[str] = []
    for item in segments:
        if isinstance(item, dict):
            start = item.get("start")
            end = item.get("end")
            text = str(item.get("text") or "").strip()
            if start is not None and end is not None:
                lines.append(f"[{start} - {end}] {text}")
            elif text:
                lines.append(text)
        elif isinstance(item, str) and item.strip():
            lines.append(item.strip())
    return "\n".join(lines)


def _format_ranges_md(ranges: list[Any]) -> str:
    lines: list[str] = []
    for i, item in enumerate(ranges, 1):
        if isinstance(item, dict):
            start = item.get("start")
            end = item.get("end")
            label = str(item.get("title") or item.get("reason") or item.get("summary") or f"片段 {i}").strip()
            status = str(item.get("status") or "").strip()
            badge = f" ({status})" if status else ""
            if start is not None and end is not None:
                lines.append(f"- [{start} - {end}] {label}{badge}")
            else:
                lines.append(f"- {label}{badge}")
        else:
            lines.append(f"- {item}")
    return "\n".join(lines)


def _format_article_md(article: Any) -> tuple[str, str]:
    if isinstance(article, str):
        return "", article
    if isinstance(article, dict):
        atitle = str(article.get("title") or "").strip()
        body = (
            article.get("markdown")
            or article.get("body")
            or article.get("content")
            or article.get("text")
            or ""
        )
        if not isinstance(body, str):
            body = json.dumps(body, ensure_ascii=False, indent=2)
        return atitle, body
    return "", json.dumps(article, ensure_ascii=False, indent=2)


def _normalize_tags(pipe_id: str, extra_tags: list[str] | None) -> list[str]:
    out: list[str] = []
    if pipe_id:
        out.append(f"pipeline:{pipe_id}")
    if extra_tags:
        for t in extra_tags:
            if isinstance(t, str) and t.strip() and t.strip() not in out:
                out.append(t.strip())
    return out


def _save_image_artifact(
    *,
    run_id: str,
    pipe_id: str,
    artifact: str,
    target_path: Path,
    title: str,
    tags: list[str],
) -> dict[str, Any]:
    from ...infra import media_store

    try:
        raw = target_path.read_bytes()
    except OSError as exc:
        raise SaveMaterialError(f"产物文件读取失败: {exc}") from None
    try:
        info = media_store.inspect_image(raw)
    except ValueError as exc:
        raise SaveMaterialError(str(exc)) from None

    uri = f"pipeline://{run_id}/output/{artifact}"
    mid = material_model.make_material_id(_SOURCE_ID, "image", uri)
    final_title = (title or "").strip() or artifact
    existing = materials_service.get_material(mid)
    if existing is not None:
        return {
            "id": mid,
            "dedup": True,
            "title": str((existing.get("origin") or {}).get("title") or final_title),
            "type": "image",
        }
    row = material_model.make_material(
        mtype="image",
        source_id=_SOURCE_ID,
        uri=uri,
        title=final_title,
        license="UNKNOWN",
        payload={
            "local_path": media_store.local_rel_path(mid, info["ext"]),
            "meta": {
                "width": info["width"],
                "height": info["height"],
                "bytes": info["bytes"],
                "format": info["format"],
                "sha256": info["sha256"],
                "pipeline_run_id": run_id,
                "pipeline_id": pipe_id,
                "artifact": artifact,
            },
        },
        provenance={"chain": [{"from_id": run_id, "op": "plugin_pipeline"}], "derived_from": []},
        triage={"read": False, "starred": False, "enabled": True, "tags": tags},
        fetched_at=_now_iso(),
    )
    media_store.store_original(mid, info["ext"], raw)
    media_store.make_thumbnail(mid, raw)
    try:
        saved = materials_service.add_material(row)
        return {"id": saved["id"], "dedup": False, "title": final_title, "type": "image"}
    except ValueError as exc:
        if "immutable" in str(exc):
            return {"id": mid, "dedup": True, "title": final_title, "type": "image"}
        raise SaveMaterialError(str(exc)) from None


def save_run_output_to_material(
    run_id: str,
    *,
    artifact: str = "",
    node_id: str = "",
    port: str = "",
    title: str = "",
    tags: list[str] | None = None,
    collection_id: str = "",
) -> dict[str, Any]:
    """将流水线运行产物或节点内联输出沉淀至素材库。"""
    rid = (run_id or "").strip()
    if not _RUN_ID_RE.match(rid):
        raise RunNotFoundError(f"运行不存在: {run_id!r}")
    run_dir = pipeline_runs_root() / rid
    meta_path = run_dir / "meta.json"
    if not meta_path.is_file():
        raise RunNotFoundError(f"运行不存在: {rid}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        meta = {}
    pipe_id = str(meta.get("pipeline") or meta.get("pipeline_id") or "").strip()
    merged_tags = _normalize_tags(pipe_id, tags)

    art = (artifact or "").strip()
    nid = (node_id or "").strip()
    prt = (port or "").strip()
    if not art and not (nid and prt):
        raise SaveMaterialError("必须提供 artifact 或 (node_id + port) 之一")

    if art:
        safe_art = _validate_safe_name(art, "artifact")
        out_root = (run_dir / "output").resolve()
        target = (out_root / safe_art).resolve()
        if not target.is_relative_to(out_root):
            raise SaveMaterialError(f"artifact 路径越界: {art!r}")
        if not target.is_file():
            raise SaveMaterialError(f"产物文件不存在: {safe_art}")
        if target.suffix.lower() in _IMAGE_SUFFIXES:
            res = _save_image_artifact(
                run_id=rid,
                pipe_id=pipe_id,
                artifact=safe_art,
                target_path=target,
                title=title,
                tags=merged_tags,
            )
            if collection_id:
                try:
                    collections_service.append_members(collection_id.strip(), [res["id"]])
                except ValueError as exc:
                    raise SaveMaterialError(str(exc)) from None
            return {"ok": True, **res}
        try:
            text = target.read_text(encoding="utf-8", errors="replace")[:_TEXT_MAX_CHARS]
        except OSError as exc:
            raise SaveMaterialError(f"产物文件读取失败: {exc}") from None
        if not text.strip():
            raise SaveMaterialError(f"产物文件为空: {safe_art}")
        target_key = f"output/{safe_art}"
        final_title = (title or "").strip() or safe_art
        payload_meta: dict[str, Any] = {
            "pipeline_run_id": rid,
            "pipeline_id": pipe_id,
            "artifact": safe_art,
        }
    else:
        safe_nid = _validate_safe_name(nid, "node_id")
        safe_prt = _validate_safe_name(prt, "port")
        ws_root = (run_dir / "workspace").resolve()
        node_dir = (ws_root / safe_nid).resolve()
        if not node_dir.is_relative_to(ws_root) or not node_dir.is_dir():
            raise SaveMaterialError(f"节点输出目录不存在: {safe_nid}")
        outputs_file = node_dir / "outputs.json"
        if not outputs_file.is_file():
            raise SaveMaterialError(f"节点缺少 outputs.json: {safe_nid}")
        try:
            doc = json.loads(outputs_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SaveMaterialError(f"outputs.json 读取失败: {exc}") from None
        inline = doc.get("inline") if isinstance(doc, dict) else None
        if not isinstance(inline, dict) or safe_prt not in inline:
            raise SaveMaterialError(f"节点 {safe_nid} 不含内联端口: {safe_prt}")
        val = inline[safe_prt]
        inferred_title = ""
        if safe_prt == "segments":
            eff = _read_edited_list(node_dir, "segments.edited.json", "segments", val)
            text = _format_segments_md(eff) if isinstance(eff, list) else str(eff)
            inferred_title = f"{safe_nid} · 转写段落"
        elif safe_prt == "ranges":
            eff = _read_edited_list(node_dir, "ranges.edited.json", "ranges", val)
            text = _format_ranges_md(eff) if isinstance(eff, list) else str(eff)
            inferred_title = f"{safe_nid} · 精选切片"
        elif safe_prt == "article":
            inferred_title, text = _format_article_md(val)
        elif isinstance(val, str):
            text = val
        else:
            text = json.dumps(val, ensure_ascii=False, indent=2)
        text = text[:_TEXT_MAX_CHARS]
        if not text.strip():
            raise SaveMaterialError(f"节点 {safe_nid}.{safe_prt} 内容为空")
        target_key = f"node/{safe_nid}/{safe_prt}"
        final_title = (title or "").strip() or inferred_title or f"{safe_nid} · {safe_prt}"
        payload_meta = {
            "pipeline_run_id": rid,
            "pipeline_id": pipe_id,
            "node_id": safe_nid,
            "port": safe_prt,
        }

    uri = f"pipeline://{rid}/{target_key}"
    mid = material_model.make_material_id(_SOURCE_ID, "derived", uri)
    existing = materials_service.get_material(mid)
    dedup = False
    if existing is not None:
        dedup = True
        saved_id = mid
        final_title = str((existing.get("origin") or {}).get("title") or final_title)
    else:
        row = material_model.make_material(
            mtype="derived",
            source_id=_SOURCE_ID,
            uri=uri,
            title=final_title,
            license="AI-GENERATED",
            payload={"text": text, "meta": payload_meta},
            provenance={"chain": [{"from_id": rid, "op": "plugin_pipeline"}], "derived_from": []},
            triage={"read": False, "starred": False, "enabled": True, "tags": merged_tags},
            fetched_at=_now_iso(),
        )
        try:
            saved = materials_service.add_material(row)
            saved_id = saved["id"]
        except ValueError as exc:
            if "immutable" in str(exc):
                dedup = True
                saved_id = mid
            else:
                raise SaveMaterialError(str(exc)) from None

    if collection_id and collection_id.strip():
        try:
            collections_service.append_members(collection_id.strip(), [saved_id])
        except ValueError as exc:
            raise SaveMaterialError(str(exc)) from None

    return {
        "ok": True,
        "id": saved_id,
        "dedup": dedup,
        "title": final_title,
        "type": "derived",
    }


__all__ = [
    "RunNotFoundError",
    "SaveMaterialError",
    "save_run_output_to_material",
]
