"""F73 信息图抽数层（文章要点 / 雷达信号 / 信息源生态）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any


def extract_points(article_path: str | Path) -> dict[str, Any]:
    """文章要点抽取：各级小节标题 → (标题, 小节内内容块数)。"""
    from ...core.content.parser import parse_article

    parsed = parse_article(article_path)
    points: list[dict[str, Any]] = []
    warnings: list[str] = []
    current: str | None = None
    count = 0

    def _flush() -> None:
        if current is None:
            return
        if count > 0:
            points.append({"label": current, "value": float(count)})
        else:
            warnings.append(f"小节「{current}」无内容块，已跳过")

    for block in parsed.blocks:
        if block.get("type") == "heading":
            _flush()
            current = str(block.get("text") or "").strip()
            count = 0
        elif current is not None:
            count += 1
    _flush()
    return {"points": points, "warnings": warnings}


def extract_radar(materials: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """radar_signal 素材 → 雷达线计数条（meta.line 分组；grade 缺失行跳过+warning）。"""
    if materials is None:
        from .. import materials_service

        materials = materials_service.list_materials()
    counts: dict[str, int] = {}
    warnings: list[str] = []
    for m in materials:
        if m.get("type") != "radar_signal":
            continue
        meta = (m.get("payload") or {}).get("meta") or {}
        grade = meta.get("grade")
        line = meta.get("line") or (m.get("origin") or {}).get("source_id") or "unknown"
        if not grade:
            warnings.append(f"素材 {m.get('id')!r} 缺 grade，已跳过")
            continue
        counts[str(line)] = counts.get(str(line), 0) + 1
    points = [{"label": k, "value": float(v)} for k, v in sorted(counts.items())]
    return {"points": points, "warnings": warnings}


def extract_sources(materials: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """sources 生态 → 每源素材计数条（origin.source_id 分组，label 取源 label）。"""
    from .. import sources_service

    if materials is None:
        from .. import materials_service

        materials = materials_service.list_materials()
    labels = {s["id"]: str(s.get("label") or s["id"]) for s in sources_service.list_sources()}
    counts: dict[str, int] = {}
    for m in materials:
        sid = (m.get("origin") or {}).get("source_id")
        if isinstance(sid, str) and sid:
            counts[sid] = counts.get(sid, 0) + 1
    points = [
        {"label": labels.get(sid, sid), "value": float(cnt)}
        for sid, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {"points": points, "warnings": []}


def build_infographic(
    article_path: str | Path, *, source_ref: dict[str, Any], theme: str = "lapis"
) -> dict[str, Any]:
    """source_ref → 信息图渲染（F73：前端只传引用，数值全由服务层取）。"""
    from ...core.content.parser import parse_article
    from .. import visual_service as vs

    kind = (source_ref or {}).get("kind")
    if kind not in ("points", "radar", "sources"):
        raise ValueError(f"source_ref.kind 非法: {kind!r}（可选: points/radar/sources）")
    if kind == "points":
        data = extract_points(article_path)
    elif kind == "radar":
        data = extract_radar()
    else:
        data = extract_sources()

    title = str(parse_article(article_path).metadata.get("title") or Path(article_path).stem)
    params = {"title": title, "points": data["points"], "footer": ""}
    svg, _merged = vs.render(
        template="points-three", params=params, spec="wide16x9", theme=theme
    )
    return {"svg": svg, "params": params, "warnings": data["warnings"]}
