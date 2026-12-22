"""B6-2 Track B V1 确定性文章→讲解视频服务（L3 编排门面）。

底图渲染与烙帧拆至 `video_render_backends.py`，状态查询与显式绑定拆至 `video_status.py`；
本模块保留 `render_video` / `_synthesize_slides_audio` 与全部历史导出兼容。
"""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any, Callable

from ..core.content.parser import article_body_sha256, parse_article
from ..core.video.html_stage import DEFAULT_RENDER_MODE, normalize_render_mode
from ..core.video.storyboard import (
    DEFAULT_INTER_SLIDE_GAP_S,
    VIDEO_RATIOS,
    Storyboard,
    build_chapters,
    build_storyboard,
    render_srt,
    render_storyboard_markdown,
)
from ..core.visual.cards.templates import load_palette
from ..infra import events as event_bus
from ..infra import video_encode
from . import brand_kit_service, style_dna_service, video_bundle_service, video_storyboard_service
from .publish import tts_service
from .video_render_backends import (  # noqa: F401
    _burn_all_frames,
    _cue_text_at,
    _offline_route,
    _prepare_external_audio_and_cues,
    _render_slides_html_motion,
    _render_slides_pillow,
    _render_slides_playwright,
)
from .video_status import (  # noqa: F401
    _CHAPTER_BLOCK_RE,
    VideoBusyError,
    VideoServiceError,
    _build_chapters_section,
    _save_image_atomic,
    _write_json_atomic,
    _write_text_atomic,
    attach_video,
    mp4_path_for,
    video_dir_for,
    video_status,
)

VIDEO_BUNDLE_README = video_bundle_service.VIDEO_BUNDLE_README
VideoBundleError = video_bundle_service.VideoBundleError
export_video_bundle_bytes = video_bundle_service.export_video_bundle_bytes
preview_storyboard = video_storyboard_service.preview_storyboard
save_storyboard_override = video_storyboard_service.save_storyboard_override
load_storyboard_override = video_storyboard_service.load_storyboard_override
override_path_for = video_storyboard_service.override_path_for

_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PATHS: set[Path] = set()

def _synthesize_slides_audio(
    storyboard: Storyboard,
    audio_dir: Path,
    *,
    voice: str | None,
    rate: str | None,
    min_durations: dict[str, float] | None = None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> tuple[Path, list[dict[str, Any]], float]:
    """逐卡 TTS 合成（纯代码卡走静音估时；支持单卡 min_duration_sec 尾静音补足）+ 卡间 0.4s 静音合并为 merged.mp3。"""
    gap_s = storyboard.inter_slide_gap_s
    gap_mp3: Path | None = None
    segments: list[Path] = []
    all_cues: list[dict[str, Any]] = []
    cursor_s = 0.0
    total = len(storyboard.slides)
    min_dur_map = min_durations or {}

    for idx, slide in enumerate(storyboard.slides):
        if cancel_event is not None and cancel_event.is_set():
            raise video_encode.VideoCancelledError("视频渲染已取消")
        if progress_cb is not None:
            progress_cb(idx + 1, total, f"合成音频 {slide.slide_id}")

        slide_mp3 = audio_dir / f"{slide.slide_id}.mp3"
        pad_mp3: Path | None = None
        if slide.speech_text.strip():
            tts_res = tts_service.synthesize_timed(
                slide.speech_text,
                voice=voice,
                rate=rate,
                out_path=slide_mp3,
            )
            # 优先以 ffprobe 实测音频时长为准，确保后续音画时长差 ≤0.2s
            try:
                probed = video_encode.probe_media(slide_mp3)
                actual_dur = float(probed.get("audio_duration_s") or probed.get("duration_s") or 0.0)
            except video_encode.VideoEncodeError:
                actual_dur = 0.0
            dur_s = actual_dur if actual_dur > 0.05 else float(tts_res["duration_s"])
            raw_words = tts_res.get("words") or []
            raw_cues = tts_res.get("cues") or []
            min_floor = float(min_dur_map.get(slide.slide_id, 0.0) or 0.0)
            if min_floor > dur_s + 0.08:
                pad_s = round(min_floor - dur_s, 3)
                pad_mp3 = audio_dir / f"{slide.slide_id}_pad.mp3"
                video_encode.generate_silence_mp3(pad_s, pad_mp3, cancel_event=cancel_event)
                dur_s = round(dur_s + pad_s, 3)
        else:
            min_floor = float(min_dur_map.get(slide.slide_id, 0.0) or 0.0)
            dur_s = max(3.0, float(slide.silent_duration_s or 3.0), min_floor)
            video_encode.generate_silence_mp3(dur_s, slide_mp3, cancel_event=cancel_event)
            try:
                probed = video_encode.probe_media(slide_mp3)
                actual_dur = float(probed.get("audio_duration_s") or probed.get("duration_s") or 0.0)
                if actual_dur > 0.05:
                    dur_s = actual_dur
            except video_encode.VideoEncodeError:
                pass
            raw_words = []
            raw_cues = []

        slide.start_s = round(cursor_s, 3)
        slide.duration_s = round(dur_s, 3)
        slide.audio_file = f"audio/{slide_mp3.name}"

        # 平移词级与字幕 Cue 时间戳到全局时间轴，并钳制在当前卡区间内
        shifted_words: list[dict[str, Any]] = []
        for w in raw_words:
            ws = min(dur_s, max(0.0, float(w.get("start_s", 0.0))))
            we = min(dur_s, max(ws, float(w.get("end_s", ws))))
            shifted_words.append(
                {
                    "text": str(w.get("text") or ""),
                    "start_s": round(cursor_s + ws, 3),
                    "end_s": round(cursor_s + we, 3),
                }
            )
        slide.words = shifted_words

        shifted_cues: list[dict[str, Any]] = []
        for c in raw_cues:
            cs = min(dur_s, max(0.0, float(c.get("start_s", 0.0))))
            ce = min(dur_s, max(cs + 0.05, float(c.get("end_s", cs + 0.05))))
            cue_item = {
                "index": len(all_cues) + 1,
                "start_s": round(cursor_s + cs, 3),
                "end_s": round(cursor_s + min(ce, dur_s), 3),
                "text": str(c.get("text") or ""),
                "slide_id": slide.slide_id,
            }
            shifted_cues.append(cue_item)
            all_cues.append(cue_item)
        slide.cues = shifted_cues

        segments.append(slide_mp3)
        if pad_mp3 is not None:
            segments.append(pad_mp3)
        cursor_s += dur_s

        # 非末卡后插入 0.4s 静音间隙
        if idx < total - 1 and gap_s > 0.0:
            if gap_mp3 is None:
                gap_mp3 = audio_dir / "_gap.mp3"
                video_encode.generate_silence_mp3(gap_s, gap_mp3, cancel_event=cancel_event)
            segments.append(gap_mp3)
            cursor_s += gap_s

    merged_mp3 = audio_dir / "merged.mp3"
    video_encode.concat_audio_mp3(segments, merged_mp3, cancel_event=cancel_event)
    try:
        merged_probe = video_encode.probe_media(merged_mp3)
        actual_total = float(
            merged_probe.get("audio_duration_s") or merged_probe.get("duration_s") or cursor_s
        )
    except video_encode.VideoEncodeError:
        actual_total = cursor_s

    return merged_mp3, all_cues, round(actual_total, 3)



def render_video(
    article_path: str | Path,
    *,
    article_rel: str = "",
    ratio: str = "16:9",
    theme: str = "lapis",
    voice: str | None = None,
    rate: str | None = None,
    render_mode: str = DEFAULT_RENDER_MODE,
    brand_kit_id: str | None = None,
    external_audio: str | Path | None = None,
    external_srt: str | Path | None = None,
    bgm_path: str | Path | None = None,
    bgm_volume: float = 0.18,
    bgm_volume_db: float | None = None,
    bgm_ducking: bool = True,
    transition: str | None = None,
    transition_sec: float = 0.35,
    keep_frames: bool = False,
    use_playwright: bool = True,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """端到端确定性文章→讲解视频合成流水线（支持 pillow / html_motion、分镜微调、转场与 BGM 压低）。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")
    if ratio not in VIDEO_RATIOS:
        raise VideoServiceError(f"不支持的视频画幅: {ratio!r}（可选: {', '.join(VIDEO_RATIOS)}）")
    try:
        mode = normalize_render_mode(render_mode)
    except ValueError as exc:
        raise VideoServiceError(str(exc)) from None

    dna = style_dna_service.resolve_style_dna_for_article(article_file)
    dna_video = dict(dna.get("video_defaults") or {}) if isinstance(dna, dict) else {}
    effective_transition = transition if transition is not None else (dna_video.get("transition") or "none")
    try:
        effective_transition = video_encode.normalize_transition(effective_transition)
    except ValueError as exc:
        raise VideoServiceError(str(exc)) from None
    effective_brand_kit_id = brand_kit_id or (dna.get("brand_kit_id") if isinstance(dna, dict) else None)
    effective_bgm_db = bgm_volume_db
    if effective_bgm_db is None and bgm_path is not None and dna_video.get("bgm_volume_db") is not None:
        try:
            effective_bgm_db = float(dna_video["bgm_volume_db"])
        except (TypeError, ValueError):
            effective_bgm_db = None

    resolved = article_file.resolve()
    with _ACTIVE_LOCK:
        if resolved in _ACTIVE_PATHS:
            raise VideoBusyError("该文章正在渲染视频中，请稍后再试")
        _ACTIVE_PATHS.add(resolved)

    try:
        parsed = parse_article(article_file)
        storyboard = build_storyboard(
            parsed,
            article_rel=article_rel or article_file.name,
            ratio=ratio,
            theme=theme,
        )
        try:
            storyboard, min_durations, override_applied = video_storyboard_service.apply_storyboard_overrides(
                storyboard, article_file
            )
        except ValueError as exc:
            raise VideoServiceError(str(exc)) from None

        vdir = video_dir_for(article_file)
        slides_dir = vdir / "slides"
        audio_dir = vdir / "audio"
        frames_dir = vdir / "frames"
        for d in (slides_dir, audio_dir, frames_dir):
            d.mkdir(parents=True, exist_ok=True)

        # 未进片元素先落盘（不静默丢弃）
        unmapped_path = vdir / "unmapped.json"
        _write_json_atomic(unmapped_path, storyboard.unmapped)

        palette = load_palette(theme)
        motion_frames: dict[str, list[tuple[Path, float]]] | None = None
        fallback_reason: str | None = None

        # Step 2: 音频与字幕时间戳（先定各卡时长，供 html_motion 精确规划入场与稳态帧）
        if external_audio is not None:
            merged_audio, all_cues, total_dur = _prepare_external_audio_and_cues(
                storyboard,
                audio_dir,
                Path(external_audio),
                Path(external_srt) if external_srt is not None else None,
            )
        else:
            merged_audio, all_cues, total_dur = _synthesize_slides_audio(
                storyboard,
                audio_dir,
                voice=voice,
                rate=rate,
                min_durations=min_durations,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )

        storyboard.total_duration_s = round(total_dur, 3)
        storyboard.chapters = build_chapters(storyboard)

        # Step 3a: 渲染底图（html_motion 声明式动效舞台优先，缺 Playwright 无痛降级 Pillow）
        if mode == "html_motion":
            if use_playwright:
                kit: dict[str, Any] | None = None
                try:
                    kit = brand_kit_service.get_brand_kit(effective_brand_kit_id)
                except Exception:
                    kit = None
                motion_frames, fallback_reason = _render_slides_html_motion(
                    storyboard,
                    slides_dir,
                    palette,
                    brand_kit=kit,
                    cancel_event=cancel_event,
                )
            else:
                fallback_reason = "Playwright 已禁用"
            if motion_frames is not None:
                storyboard.renderer = "html_motion"
            else:
                _render_slides_pillow(storyboard, slides_dir, palette, cancel_event=cancel_event)
                storyboard.renderer = "pillow_fallback"
        elif use_playwright and _render_slides_playwright(
            storyboard, slides_dir, palette, cancel_event=cancel_event
        ):
            storyboard.renderer = "playwright"
        else:
            _render_slides_pillow(storyboard, slides_dir, palette, cancel_event=cancel_event)
            storyboard.renderer = "pillow_fallback"

        # Step 3b: Pillow 烙字幕帧
        frame_entries = _burn_all_frames(
            storyboard,
            vdir,
            frames_dir,
            total_duration_s=total_dur,
            accent_color=palette.get("primary", "#2563eb"),
            motion_frames=motion_frames,
            cancel_event=cancel_event,
        )

        # Step 4: 可选 BGM 混音（sidechaincompress 闪避）+ 转场封装 MP4 + ffprobe 验收
        final_audio = merged_audio
        if bgm_path is not None:
            final_audio = video_encode.mix_audio_with_bgm(
                merged_audio,
                Path(bgm_path),
                audio_dir / "merged_bgm.mp3",
                bgm_volume=bgm_volume,
                bgm_volume_db=effective_bgm_db,
                ducking=bgm_ducking,
                cancel_event=cancel_event,
            )
        out_mp4 = mp4_path_for(article_file)
        slide_boundaries_s = [round(s.start_s, 3) for s in storyboard.slides[1:] if s.start_s > 0.0]
        encode_info = video_encode.encode_video(
            frame_entries,
            final_audio,
            out_mp4,
            concat_path=vdir / "concat.txt",
            transition=effective_transition,
            transition_sec=transition_sec,
            slide_boundaries_s=slide_boundaries_s,
            cancel_event=cancel_event,
        )

        # 落盘清单、SRT 与剪映参考脚本（全部原子写）
        storyboard_path = vdir / "storyboard.json"
        srt_path = vdir / "subtitles.srt"
        script_path = vdir / "分镜脚本.md"
        sb_dict = storyboard.to_dict()
        sb_dict["source_sha256"] = article_body_sha256(parsed.raw_body)
        sb_dict["transition"] = encode_info.get("transition", effective_transition)
        sb_dict["override_applied"] = override_applied
        sb_dict["bgm_used"] = bgm_path is not None
        sb_dict["bgm_ducking"] = bool(bgm_ducking) if bgm_path is not None else False
        if encode_info.get("degraded_reason"):
            sb_dict["degraded_reason"] = encode_info["degraded_reason"]
        _write_json_atomic(storyboard_path, sb_dict)
        _write_text_atomic(srt_path, render_srt(all_cues))
        _write_text_atomic(script_path, render_storyboard_markdown(storyboard))

        if not keep_frames:
            shutil.rmtree(frames_dir, ignore_errors=True)

        summary = {
            "output": str(out_mp4),
            "video_dir": str(vdir),
            "storyboard": str(storyboard_path),
            "srt": str(srt_path),
            "script_md": str(script_path),
            "unmapped": str(unmapped_path),
            "ratio": ratio,
            "theme": theme,
            "render_mode": mode,
            "renderer": storyboard.renderer,
            "transition": encode_info.get("transition", effective_transition),
            "override_applied": override_applied,
            "bgm_used": bgm_path is not None,
            "bgm_ducking": bool(bgm_ducking) if bgm_path is not None else False,
            "degraded_reason": encode_info.get("degraded_reason"),
            "fallback_reason": fallback_reason,
            "slides_count": len(storyboard.slides),
            "cues_count": len(all_cues),
            "unmapped_count": len(storyboard.unmapped),
            "duration_s": encode_info.get("duration_s") or storyboard.total_duration_s,
            "video_codec": encode_info.get("video_codec"),
            "audio_codec": encode_info.get("audio_codec"),
            "bytes": encode_info.get("bytes", 0),
        }
        # Q4 落盘先行：所有产物与 storyboard.json 原子落盘后再发 SSE 事件
        event_bus.default_bus().publish(
            "video.done",
            {
                "article": storyboard.article,
                "output": out_mp4.name,
                "duration_s": summary["duration_s"],
                "slides_count": summary["slides_count"],
                "renderer": summary["renderer"],
            },
        )
        return summary
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_PATHS.discard(resolved)



__all__ = [
    "VIDEO_BUNDLE_README",
    "VideoBundleError",
    "VideoBusyError",
    "VideoServiceError",
    "attach_video",
    "export_video_bundle_bytes",
    "mp4_path_for",
    "render_video",
    "video_dir_for",
    "video_status",
]
