"""拆书实验室 · 模板存取、丢弃与读面查询子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...core.fiction.beats import (
    BEATS_SCHEMA_VERSION,
    Beat,
    BeatSheet,
    sheet_from_data,
    sheet_from_yaml,
    sheet_to_yaml,
    validate_beats,
)
from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write
from ...infra.storage.tree_fs import SLUG_RE
from .deconstruct_chapters import _beat_row
from .deconstruct_io import (
    BEATS_CANDIDATE_FILE,
    CHAPTERS_SUBDIR,
    DECONSTRUCT_DIR,
    INDEX_FILE,
    MANIFEST_FILE,
    REPORT_FILE,
    RUN_ID_RE,
    TEMPLATES_SUBDIR,
    DeconstructBusyError,
    DeconstructError,
    RunNotFoundError,
    TemplateExistsError,
    _load_manifest,
    _read_json,
    _run_dir,
    _str,
    _write_json,
    deconstruct_root,
    templates_dir,
)


def _load_chapter_json(root: str | Path, run_id: str, index: int) -> dict[str, Any]:
    """读单章 JSON（兼容 3 位 classic 与 4 位 funnel 命名；缺失 → DeconstructError）。"""
    ch_dir = _run_dir(root, run_id) / CHAPTERS_SUBDIR
    data = _read_json(ch_dir / f"{index:03d}.json")
    if not isinstance(data, dict):
        data = _read_json(ch_dir / f"{index:04d}.json")
    if not isinstance(data, dict):
        raise DeconstructError(f"该章还没有拆解产物: 第 {index} 章")
    return data


def _done_indexes(root: str | Path, run_id: str) -> list[int]:
    """本次拆解里已 `done` 的章号（按章序；模板缺省合并面）。"""
    manifest = _load_manifest(root, run_id)
    ch_dir = _run_dir(root, run_id) / CHAPTERS_SUBDIR
    done: list[int] = []
    for row in manifest.get("chapters") or []:
        index = int(row.get("index") or 0)
        chapter = _read_json(ch_dir / f"{index:03d}.json")
        if not isinstance(chapter, dict):
            chapter = _read_json(ch_dir / f"{index:04d}.json")
        if isinstance(chapter, dict) and chapter.get("status") == "done":
            done.append(index)
    return done


def _template_rows(
    root: str | Path, run_id: str, payload: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[int]]:
    """模板拍行：作者显式 `beats` 优先，其次 funnel 候选节拍表，否则章节产物按序拼接。"""
    explicit = payload.get("beats")
    if explicit is not None:
        if not isinstance(explicit, list) or not all(isinstance(b, dict) for b in explicit):
            raise DeconstructError("beats 必须是节拍对象数组（每项至少 purpose/target_chars）")
        return [dict(b) for b in explicit], []

    raw_indexes = payload.get("chapters")
    if raw_indexes is None:
        manifest = _load_manifest(root, run_id)
        if manifest.get("mode") == "funnel":
            cand_path = _run_dir(root, run_id) / BEATS_CANDIDATE_FILE
            if cand_path.is_file():
                try:
                    sheet = sheet_from_yaml(cand_path.read_text(encoding="utf-8"))
                except (OSError, yaml.YAMLError, ValueError) as exc:
                    raise DeconstructError(f"候选节拍表损坏，无法读取: {exc}") from None
                return [_beat_row(beat) for beat in sheet.beats], []
        indexes = _done_indexes(root, run_id)
    elif isinstance(raw_indexes, list) and raw_indexes and all(
        isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in raw_indexes
    ):
        indexes = list(raw_indexes)
    else:
        raise DeconstructError("chapters 必须是正整数数组（要合并哪几章）")
    rows: list[dict[str, Any]] = []
    for index in indexes:
        chapter = _load_chapter_json(root, run_id, index)
        if chapter.get("status") != "done":
            continue
        for beat in chapter.get("beats") or []:
            if isinstance(beat, dict):
                rows.append(dict(beat))
    return rows, indexes


def _template_name(raw: Any) -> str:
    """模板名（与书稿 slug 同形态：小写字母数字 + `_-`，≤64）。"""
    name = _str(raw)
    if not SLUG_RE.fullmatch(name):
        raise DeconstructError(
            f"缺少合法字段 name（^[a-z0-9][a-z0-9_-]{{0,63}}$，模板只增不改）: {raw!r}"
        )
    return name


def _renumber(beats: Sequence[Beat], *, brief: str) -> BeatSheet:
    """模板拍 id 重编 `b01..`（跨章拼接后 id 会重复）+ 末拍 handoff 清空。"""
    rows = tuple(replace(beat, id=f"b{i:02d}") for i, beat in enumerate(beats, 1))
    if rows:
        rows = rows[:-1] + (replace(rows[-1], handoff_to_next=""),)
    return BeatSheet(schema_version=BEATS_SCHEMA_VERSION, chapter="", brief=brief, beats=rows)


def save_template(root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """把某次拆解存为 Beat 模板（重名拒绝、校验零 error 才落盘）。"""
    from . import deconstruct_service as svc

    run_id = _str(payload.get("run_id"))
    name = _template_name(payload.get("name"))
    manifest = _load_manifest(root, run_id)
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不能存为模板")
    target = templates_dir(root) / f"{name}.yaml"
    if target.exists():
        raise TemplateExistsError(f"模板已存在（模板只增不改，要改请换新名）: {name}")
    rows, indexes = _template_rows(root, run_id, payload)
    if not rows:
        raise DeconstructError("这次拆解没有可用的节拍（先 run 且至少一章 done，或在 beats 里给拍）")
    brief = _str(payload.get("brief")) or f"拆自 {manifest['source'].get('label') or run_id}"
    sheet = _renumber(sheet_from_data({"schema_version": 1, "brief": brief, "beats": rows}).beats, brief=brief)
    errors = [issue for issue in validate_beats(sheet) if issue.severity == "error"]
    if errors:
        raise DeconstructError(
            "模板校验未过（落盘前必须零 error）: " + "; ".join(i.message for i in errors)
        )
    rel = f"{DECONSTRUCT_DIR}/{TEMPLATES_SUBDIR}/{name}.yaml"
    templates_dir(root).mkdir(parents=True, exist_ok=True)
    _atomic_write(target, sheet_to_yaml(sheet).encode("utf-8"))
    meta = {
        "schema_version": 1,
        "name": name,
        "run_id": run_id,
        "chapters": indexes,
        "beats": len(sheet.beats),
        "brief": brief,
        "source": {
            "kind": manifest["source"].get("kind"),
            "label": manifest["source"].get("label"),
        },
        "created_at": svc._now_iso(),
    }
    _write_json(templates_dir(root) / f"{name}.meta.json", meta)
    manifest["status"] = "adopted"
    adopted = [str(x) for x in manifest.get("adopted_templates") or []]
    if name not in adopted:
        adopted.append(name)
    manifest["adopted_templates"] = adopted
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    svc._write_index(root)
    return {
        "ok": True,
        "name": name,
        "file": rel,
        "beats": len(sheet.beats),
        "run_id": run_id,
        "chapters": indexes,
        "meta": meta,
        "preview": [_beat_row(beat) for beat in sheet.beats],
    }


def load_template(root: str | Path, name: str) -> dict[str, Any]:
    """读回单个 Beat 模板（`?template=<name>` 纯读）：meta + sheet + 张力曲线。"""
    name = _template_name(name)
    yaml_path = templates_dir(root) / f"{name}.yaml"
    if not yaml_path.is_file():
        raise RunNotFoundError(f"模板不存在: {name}")
    try:
        sheet = sheet_from_yaml(yaml_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise RunNotFoundError(f"模板损坏不可读: {name}（{exc}）") from None
    meta = _read_json(templates_dir(root) / f"{name}.meta.json")
    if not isinstance(meta, dict):
        meta = {}
    curve: list[float] = []
    run_id = str(meta.get("run_id") or "")
    if RUN_ID_RE.fullmatch(run_id):
        manifest = _read_json(_run_dir(root, run_id) / MANIFEST_FILE)
        summary = (manifest or {}).get("summary") if isinstance(manifest, dict) else None
        per = (summary or {}).get("tension", {}).get("per_chapter_mean") if isinstance(summary, dict) else None
        if isinstance(per, list):
            curve = [float(row["mean"]) for row in per if isinstance(row, dict) and "mean" in row]
    return {
        "ok": True,
        "name": name,
        "meta": meta,
        "sheet": {
            "schema_version": sheet.schema_version,
            "chapter": sheet.chapter,
            "brief": sheet.brief,
            "beats": [_beat_row(beat) for beat in sheet.beats],
        },
        "tension_curve": curve,
    }


def discard(root: str | Path, run_id: str) -> dict[str, Any]:
    """标记 discarded（作者不认可；留档不删，已存模板不受影响）。"""
    from . import deconstruct_service as svc

    with svc._ACTIVE_LOCK:
        if run_id in svc._ACTIVE:
            raise DeconstructBusyError("这次拆解正在执行，不能 discard（先等 job 结束）")
    manifest = _load_manifest(root, run_id)
    manifest["status"] = "discarded"
    manifest["discarded_at"] = svc._now_iso()
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    svc._write_index(root)
    return {"ok": True, "run_id": run_id, "status": "discarded"}


def _run_row(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """manifest → 列表行（轻投影：不带逐章张力曲线，列表不撑大）。"""
    summary = manifest.get("summary") or {}
    tension = summary.get("tension") or {}
    chapters = manifest.get("chapters") or []
    source = manifest.get("source") or {}
    return {
        "run_id": manifest.get("run_id"),
        "mode": manifest.get("mode", "classic"),
        "book_hash": manifest.get("book_hash", ""),
        "status": manifest.get("status"),
        "stage": manifest.get("stage", ""),
        "created_at": manifest.get("created_at"),
        "finished_at": manifest.get("finished_at"),
        "structure": manifest.get("structure"),
        "notes": manifest.get("notes"),
        "source": {"kind": source.get("kind"), "label": source.get("label")},
        "chapters": len(chapters),
        "planned_calls": manifest.get("planned_calls", 0),
        "calls": manifest.get("calls", 0),
        "cache_hits": manifest.get("cache_hits", 0),
        "chars_total": manifest.get("chars_total", 0),
        "counts": manifest.get("counts") or {"done": 0, "failed": 0, "skipped": 0},
        "templates": list(manifest.get("adopted_templates") or []),
        "error": manifest.get("last_error") or "",
        "summary": {
            "dialogue_ratio": summary.get("dialogue_ratio", 0.0),
            "hooks_total": summary.get("hooks_total", 0),
            "hook_counts": summary.get("hook_counts") or {},
            "beats_total": summary.get("beats_total", 0),
            "tension_overall_mean": tension.get("overall_mean", 0.0),
        },
    }


def overview(root: str | Path, *, limit: int = 50) -> dict[str, Any]:
    """run 列表 + 模板列表（从磁盘现算；index.json 只是可重建的派生缓存）。"""
    root_dir = deconstruct_root(root)
    runs: list[dict[str, Any]] = []
    if root_dir.is_dir():
        for entry in sorted(p for p in root_dir.iterdir() if p.is_dir()):
            if not RUN_ID_RE.fullmatch(entry.name):
                continue
            data = _read_json(entry / MANIFEST_FILE)
            if isinstance(data, dict) and data.get("run_id") == entry.name:
                runs.append(_run_row(data))
    runs.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    templates: list[dict[str, Any]] = []
    tdir = templates_dir(root)
    if tdir.is_dir():
        for meta_path in sorted(tdir.glob("*.meta.json")):
            meta = _read_json(meta_path)
            if isinstance(meta, dict):
                templates.append(meta)
    return {
        "ok": True,
        "runs": runs[: max(1, int(limit))],
        "runs_total": len(runs),
        "templates": templates,
        "templates_total": len(templates),
    }


def run_detail(root: str | Path, run_id: str) -> dict[str, Any]:
    """单 run 详情（manifest + 全部章节 JSON + 漏斗产物 report / beats_candidate）。"""
    manifest = _load_manifest(root, run_id)
    run_path = _run_dir(root, run_id)
    chapters: list[dict[str, Any]] = []
    ch_dir = run_path / CHAPTERS_SUBDIR
    if ch_dir.is_dir():
        for path in sorted(ch_dir.glob("*.json")):
            data = _read_json(path)
            if isinstance(data, dict):
                chapters.append(data)
    out: dict[str, Any] = {
        "ok": True,
        "run": _run_row(manifest),
        "manifest": manifest,
        "chapters": chapters,
    }
    report_path = run_path / REPORT_FILE
    if report_path.is_file():
        try:
            out["report"] = report_path.read_text(encoding="utf-8")
        except OSError:
            pass
    cand_path = run_path / BEATS_CANDIDATE_FILE
    if cand_path.is_file():
        try:
            sheet = sheet_from_yaml(cand_path.read_text(encoding="utf-8"))
            out["beats_candidate"] = [_beat_row(beat) for beat in sheet.beats]
        except (OSError, yaml.YAMLError, ValueError):
            pass
    return out


def _write_index(root: str | Path) -> None:
    """派生缓存 `_deconstruct/index.json`（run id + 模板名；删了可重建）。"""
    from . import deconstruct_service as svc

    root_dir = deconstruct_root(root)
    root_dir.mkdir(parents=True, exist_ok=True)
    runs = (
        sorted(p.name for p in root_dir.iterdir() if p.is_dir() and RUN_ID_RE.fullmatch(p.name))
        if root_dir.is_dir()
        else []
    )
    tdir = templates_dir(root)
    templates = sorted(p.stem for p in tdir.glob("*.yaml")) if tdir.is_dir() else []
    _write_json(
        root_dir / INDEX_FILE,
        {"runs": runs, "templates": templates, "updated_at": svc._now_iso()},
    )
