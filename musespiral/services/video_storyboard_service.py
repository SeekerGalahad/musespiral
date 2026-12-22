"""轨道 C3：讲解视频分镜前置预览与逐卡微调服务（L2 Service 层，零 studio.* 导入）。

职责：
  1. `preview_storyboard()`：仅运行第 1 步确定性分镜切卡（不触发 TTS / Playwright / FFmpeg），
     合并已保存的 `<slug>.video/storyboard_override.json` 并附带文章绑定的 Style DNA 视频默认参数；
  2. `save_storyboard_override()`：将用户对单卡的微调（口播文案、最小停留时长、强调模式、启用开关）
     原子落盘至 `<slug>.video/storyboard_override.json`，**绝不修改原文章 `.md` 字节**；
  3. `apply_storyboard_overrides()`：供 `video_service.render_video()` 在渲染前合并微调。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..core.content.parser import parse_article
from ..core.video.storyboard import (
    VIDEO_RATIOS,
    Storyboard,
    build_storyboard,
)
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso
from . import style_dna_service

EMPHASIS_MODES: tuple[str, ...] = ("normal", "highlight", "minimal")
MAX_MIN_DURATION_S = 60.0
MIN_DURATION_FLOOR_S = 0.0


def override_path_for(article_path: str | Path) -> Path:
    p = Path(article_path)
    return p.parent / f"{p.stem}.video" / "storyboard_override.json"


def _estimate_slide_duration(speech_text: str, silent_duration_s: float, min_duration_sec: float = 0.0) -> float:
    text = speech_text.strip()
    if text:
        # 中文平均语速约 4.2 字/秒 + 句间微停顿
        base = max(1.8, round(len(text) / 4.2, 2))
    else:
        base = max(3.0, float(silent_duration_s or 3.0))
    return round(max(base, float(min_duration_sec or 0.0)), 2)


def load_storyboard_override(article_path: str | Path) -> dict[str, Any]:
    path = override_path_for(article_path)
    if not path.is_file():
        return {"version": 1, "slides": {}, "updated_at": ""}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"version": 1, "slides": {}, "updated_at": ""}
        slides = raw.get("slides")
        if not isinstance(slides, dict):
            slides = {}
        return {
            "version": int(raw.get("version", 1)),
            "slides": slides,
            "updated_at": str(raw.get("updated_at") or ""),
        }
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "slides": {}, "updated_at": ""}


def _normalize_slide_override(entry: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "speech_text" in entry and entry["speech_text"] is not None:
        out["speech_text"] = str(entry["speech_text"]).strip()
    if "min_duration_sec" in entry and entry["min_duration_sec"] is not None and entry["min_duration_sec"] != "":
        try:
            dur = float(entry["min_duration_sec"])
        except (TypeError, ValueError) as exc:
            raise ValueError("min_duration_sec 必须为数字") from exc
        if dur < MIN_DURATION_FLOOR_S or dur > MAX_MIN_DURATION_S:
            raise ValueError(f"min_duration_sec 须在 {MIN_DURATION_FLOOR_S}–{MAX_MIN_DURATION_S} 秒之间")
        out["min_duration_sec"] = round(dur, 2)
    if "emphasis_mode" in entry and entry["emphasis_mode"] is not None:
        mode = str(entry["emphasis_mode"]).strip().lower() or "normal"
        if mode not in EMPHASIS_MODES:
            raise ValueError(f"不支持的 emphasis_mode: {mode!r}（可选: {', '.join(EMPHASIS_MODES)}）")
        out["emphasis_mode"] = mode
    if "enabled" in entry and entry["enabled"] is not None:
        out["enabled"] = bool(entry["enabled"])
    return out


def save_storyboard_override(
    article_path: str | Path,
    slides_input: dict[str, Any] | list[dict[str, Any]],
) -> dict[str, Any]:
    """校验并原子落盘 `<slug>.video/storyboard_override.json`（绝不触碰原 `.md`）。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise ValueError(f"文章不存在: {article_file}")

    existing = load_storyboard_override(article_file)
    merged_slides: dict[str, dict[str, Any]] = dict(existing.get("slides") or {})

    if isinstance(slides_input, list):
        for item in slides_input:
            if not isinstance(item, dict):
                continue
            key = str(item.get("slide_id") or "").strip()
            if not key and item.get("index") is not None:
                try:
                    key = f"s{int(item['index']):02d}"
                except (TypeError, ValueError):
                    continue
            if not key:
                continue
            norm = _normalize_slide_override(item)
            if norm:
                prev = dict(merged_slides.get(key) or {})
                prev.update(norm)
                merged_slides[key] = prev
    elif isinstance(slides_input, dict):
        for raw_key, item in slides_input.items():
            if not isinstance(item, dict):
                continue
            key = str(raw_key).strip()
            if key.isdigit():
                key = f"s{int(key):02d}"
            if not key:
                continue
            norm = _normalize_slide_override(item)
            if norm:
                prev = dict(merged_slides.get(key) or {})
                prev.update(norm)
                merged_slides[key] = prev
    else:
        raise ValueError("slides 必须为对象或数组")

    payload = {
        "version": 1,
        "slides": merged_slides,
        "updated_at": now_iso(),
    }
    target = override_path_for(article_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(target, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
    return {
        "ok": True,
        "override_path": str(target),
        "slides_overridden": len(merged_slides),
        "slides": merged_slides,
        "updated_at": payload["updated_at"],
    }


def apply_storyboard_overrides(
    storyboard: Storyboard,
    article_path: str | Path,
) -> tuple[Storyboard, dict[str, float], bool]:
    """将 `<slug>.video/storyboard_override.json` 合并到 Storyboard。

    返回 `(storyboard, min_duration_by_slide_id, override_applied)`。
    """
    data = load_storyboard_override(article_path)
    ov_map: dict[str, Any] = data.get("slides") or {}
    if not ov_map:
        return storyboard, {}, False

    kept = []
    min_durations: dict[str, float] = {}
    applied = False

    for slide in storyboard.slides:
        ov = ov_map.get(slide.slide_id) or ov_map.get(str(slide.index))
        if isinstance(ov, dict):
            if ov.get("enabled") is False:
                applied = True
                continue
            if "speech_text" in ov and isinstance(ov["speech_text"], str):
                if ov["speech_text"] != slide.speech_text:
                    slide.speech_text = ov["speech_text"]
                    applied = True
            if "min_duration_sec" in ov:
                try:
                    md = float(ov["min_duration_sec"])
                    if md > 0:
                        min_durations[slide.slide_id] = md
                        if not slide.speech_text.strip():
                            slide.silent_duration_s = max(slide.silent_duration_s, md)
                        applied = True
                except (TypeError, ValueError):
                    pass
        kept.append(slide)

    if not kept:
        raise ValueError("分镜微调不能跳过全部卡片，至少需保留 1 张有效分镜")

    # 重新编号，但保留 min_durations 按新 slide_id 映射
    new_min_durations: dict[str, float] = {}
    for new_idx, slide in enumerate(kept, start=1):
        old_id = slide.slide_id
        new_id = f"s{new_idx:02d}"
        slide.index = new_idx
        slide.slide_id = new_id
        if old_id in min_durations:
            new_min_durations[new_id] = min_durations[old_id]

    storyboard.slides = kept
    return storyboard, new_min_durations, applied


def preview_storyboard(
    article_path: str | Path,
    *,
    article_rel: str = "",
    ratio: str = "16:9",
    theme: str = "lapis",
) -> dict[str, Any]:
    """GET /api/video/storyboard 服务面：仅切卡预览 + 合并微调 + 解析 Style DNA 视频默认。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise ValueError(f"文章不存在: {article_file}")
    if ratio not in VIDEO_RATIOS:
        raise ValueError(f"不支持的视频画幅: {ratio!r}（可选: {', '.join(VIDEO_RATIOS)}）")

    parsed = parse_article(article_file)
    storyboard = build_storyboard(
        parsed,
        article_rel=article_rel or article_file.name,
        ratio=ratio,
        theme=theme,
    )
    ov_data = load_storyboard_override(article_file)
    ov_map: dict[str, Any] = ov_data.get("slides") or {}

    slides_out: list[dict[str, Any]] = []
    est_total = 0.0
    for slide in storyboard.slides:
        ov = ov_map.get(slide.slide_id) or ov_map.get(str(slide.index)) or {}
        if not isinstance(ov, dict):
            ov = {}
        enabled = ov.get("enabled", True) is not False
        speech_text = str(ov["speech_text"]) if "speech_text" in ov and ov["speech_text"] is not None else slide.speech_text
        min_dur = float(ov.get("min_duration_sec") or 0.0)
        emphasis_mode = str(ov.get("emphasis_mode") or "normal")
        est_dur = _estimate_slide_duration(speech_text, slide.silent_duration_s, min_dur)
        if enabled:
            est_total += est_dur
        visual_bullets = list(slide.bullets) if slide.bullets else list(slide.paragraphs[:3])
        slides_out.append(
            {
                "index": slide.index,
                "slide_id": slide.slide_id,
                "kind": slide.kind,
                "title": slide.title,
                "speech_text": speech_text,
                "visual_bullets": visual_bullets,
                "est_duration_sec": est_dur,
                "min_duration_sec": min_dur,
                "emphasis_mode": emphasis_mode,
                "enabled": enabled,
            }
        )

    dna = style_dna_service.resolve_style_dna_for_article(article_file)
    video_defaults = dict(dna.get("video_defaults") or {}) if isinstance(dna, dict) else {}

    return {
        "ok": True,
        "article": article_rel or article_file.name,
        "title": storyboard.title,
        "ratio": ratio,
        "theme": theme,
        "has_override": bool(ov_map),
        "est_total_duration_sec": round(est_total, 2),
        "slides": slides_out,
        "unmapped_count": len(storyboard.unmapped),
        "style_dna_id": dna.get("id") if isinstance(dna, dict) else None,
        "style_dna_defaults": video_defaults,
    }


__all__ = [
    "EMPHASIS_MODES",
    "apply_storyboard_overrides",
    "load_storyboard_override",
    "override_path_for",
    "preview_storyboard",
    "save_storyboard_override",
]
