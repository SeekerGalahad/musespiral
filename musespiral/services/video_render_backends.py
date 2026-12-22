"""讲解视频底图渲染后端（Playwright / HTML 动效 / Pillow）、外部音轨与烙帧工具（L3）。"""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

from PIL import Image

from ..browser.session import BrowserNotInstalled, _sync_playwright
from ..core.video.frame_burn import burn_subtitle_frame, render_slide_base_pillow
from ..core.video.html_stage import (
    DEFAULT_ENTRANCE_S,
    DEFAULT_MOTION_FPS,
    plan_motion_frames,
    render_slide_stage_html,
)
from ..core.video.storyboard import Storyboard, parse_srt
from ..core.visual.cards.templates import document as cards_document, video_slide_card
from ..infra import video_encode, video_stage_render
from ..infra.storage.filesystem import atomic_write_bytes
from .video_status import VideoServiceError, _save_image_atomic, _write_text_atomic

def _offline_route(route: Any) -> None:
    """光栅不触网红线：拦截全部 http(s) 请求，仅放行 file:// 与 data:。"""
    url = str(getattr(route.request, "url", "") or "")
    if url.startswith(("http://", "https://")):
        route.abort()
    else:
        route.continue_()


def _render_slides_playwright(
    storyboard: Storyboard,
    slides_dir: Path,
    palette: dict[str, str],
    *,
    cancel_event: threading.Event | None = None,
) -> bool:
    """尝试用 Playwright 逐卡截底图（file:// + _offline_route + scrollHeight 溢出检测）。

    返回 True 表示成功，返回 False 表示浏览器不可用需回退 Pillow。
    """
    try:
        sync_playwright = _sync_playwright()
    except BrowserNotInstalled:
        return False

    w, h = storyboard.size
    total = len(storyboard.slides)
    sections = [
        video_slide_card(
            kind=s.kind,
            title=s.title,
            subtitle=s.subtitle,
            paragraphs=s.paragraphs,
            bullets=s.bullets,
            code=s.code,
            tags=s.tags,
            size=(w, h),
            palette=palette,
            slide_index=s.index,
            total_slides=total,
        )
        for s in storyboard.slides
    ]
    html_file = slides_dir / "_slides.html"
    _write_text_atomic(html_file, cards_document(sections, title=storyboard.title))

    try:
        pw = sync_playwright().start()
        try:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context(viewport={"width": w, "height": h})
                page = context.new_page()
                page.route("**/*", _offline_route)
                page.goto(f"file://{html_file.resolve()}")
                loc = page.locator(".musespiral-video-slide")
                for i, slide in enumerate(storyboard.slides):
                    if cancel_event is not None and cancel_event.is_set():
                        raise video_encode.VideoCancelledError("视频渲染已取消")
                    el = loc.nth(i)
                    # 溢出检测：检查内部 .ms-slide-body 的 scrollHeight > clientHeight
                    overflow = el.evaluate(
                        """(node) => {
                            const body = node.querySelector('.ms-slide-body');
                            return body ? (body.scrollHeight > body.clientHeight + 2) : false;
                        }"""
                    )
                    slide.overflow_warn = bool(overflow)
                    target = slides_dir / f"{slide.slide_id}_base.png"
                    png_bytes = el.screenshot(type="png")
                    atomic_write_bytes(target, png_bytes)
                    slide.base_image = f"slides/{target.name}"
            finally:
                browser.close()
        finally:
            pw.stop()
    except video_encode.VideoCancelledError:
        raise
    except Exception:
        return False
    finally:
        html_file.unlink(missing_ok=True)
    return True


def _render_slides_pillow(
    storyboard: Storyboard,
    slides_dir: Path,
    palette: dict[str, str],
    *,
    cancel_event: threading.Event | None = None,
) -> None:
    """确定性 Pillow 底图渲染路径（无 Playwright 或单测指定时使用）。"""
    total = len(storyboard.slides)
    for slide in storyboard.slides:
        if cancel_event is not None and cancel_event.is_set():
            raise video_encode.VideoCancelledError("视频渲染已取消")
        img = render_slide_base_pillow(
            slide,
            size=storyboard.size,
            palette=palette,
            total_slides=total,
        )
        target = slides_dir / f"{slide.slide_id}_base.png"
        _save_image_atomic(img, target, fmt="PNG")
        slide.base_image = f"slides/{target.name}"


def _render_slides_html_motion(
    storyboard: Storyboard,
    slides_dir: Path,
    palette: dict[str, str],
    *,
    brand_kit: dict[str, Any] | None = None,
    entrance_s: float = DEFAULT_ENTRANCE_S,
    motion_fps: int = DEFAULT_MOTION_FPS,
    cancel_event: threading.Event | None = None,
) -> tuple[dict[str, list[tuple[Path, float]]] | None, str | None]:
    """尝试以声明式 HTML 动效舞台渲染入场关键帧 + 稳态底图；失败返回 `(None, reason)` 以无痛降级 Pillow。"""
    total = len(storyboard.slides)
    stage_dir = slides_dir / "_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    tasks: list[dict[str, Any]] = []
    plans: dict[str, list[tuple[float, float]]] = {}
    html_files: list[Path] = []

    try:
        for slide in storyboard.slides:
            plan = plan_motion_frames(
                max(0.08, slide.duration_s or slide.silent_duration_s or 3.0),
                entrance_s=entrance_s,
                fps=motion_fps,
            )
            plans[slide.slide_id] = plan
            html_path = stage_dir / f"{slide.slide_id}.html"
            html_text = render_slide_stage_html(
                slide,
                size=storyboard.size,
                palette=palette,
                brand_kit=brand_kit,
                total_slides=total,
                t_sec=plan[0][0],
            )
            _write_text_atomic(html_path, html_text)
            html_files.append(html_path)

            timestamps = [t for t, _ in plan]
            out_paths = [
                (slides_dir / f"{slide.slide_id}_base.png")
                if i == len(plan) - 1
                else (slides_dir / f"{slide.slide_id}_m{i:02d}.png")
                for i in range(len(plan))
            ]
            tasks.append(
                {
                    "slide_id": slide.slide_id,
                    "html_path": html_path,
                    "timestamps": timestamps,
                    "out_paths": out_paths,
                }
            )

        rendered = video_stage_render.render_stage_batch(
            tasks,
            size=storyboard.size,
            cancel_event=cancel_event,
        )
        motion_map: dict[str, list[tuple[Path, float]]] = {}
        for slide in storyboard.slides:
            info = rendered.get(slide.slide_id) or {}
            slide.overflow_warn = bool(info.get("overflow", False))
            slide.base_image = f"slides/{slide.slide_id}_base.png"
            frame_paths: list[Path] = list(info.get("frames") or [])
            plan = plans[slide.slide_id]
            # 仅保留入场动效帧（不含末帧稳态，末帧即 slide.base_image）
            entrance_frames = [
                (fp, hold)
                for fp, (_, hold) in zip(frame_paths[:-1], plan[:-1])
            ]
            motion_map[slide.slide_id] = entrance_frames
        return motion_map, None
    except video_encode.VideoCancelledError:
        raise
    except video_stage_render.StageRenderError as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise video_encode.VideoCancelledError("视频渲染已取消") from exc
        return None, str(exc)
    except Exception as exc:
        return None, str(exc)
    finally:
        for hf in html_files:
            hf.unlink(missing_ok=True)
        shutil.rmtree(stage_dir, ignore_errors=True)


def _prepare_external_audio_and_cues(
    storyboard: Storyboard,
    audio_dir: Path,
    external_audio: Path,
    external_srt: Path | None,
) -> tuple[Path, list[dict[str, Any]], float]:
    """退路：使用用户自备音频 + 外部 SRT 字幕，绕过 edge-tts。"""
    if not external_audio.is_file():
        raise VideoServiceError(f"外部音频文件不存在: {external_audio}")
    cues: list[dict[str, Any]] = []
    if external_srt is not None:
        if not external_srt.is_file():
            raise VideoServiceError(f"外部字幕文件不存在: {external_srt}")
        cues = parse_srt(external_srt.read_text(encoding="utf-8"))

    merged = audio_dir / f"merged{external_audio.suffix.lower() or '.mp3'}"
    merged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(external_audio, merged)

    probe = video_encode.probe_media(merged)
    total_dur = float(probe.get("audio_duration_s") or probe.get("duration_s") or 0.0)
    if total_dur <= 0.0:
        total_dur = max((c["end_s"] for c in cues), default=float(len(storyboard.slides) * 4.0))

    # 外部音轨为连续整体音频，无人工插入的卡间静音间隙
    storyboard.inter_slide_gap_s = 0.0

    # 按文本权重将总时长分配到各幻灯片
    weights = [max(10, len(s.speech_text) or int(s.silent_duration_s * 4) or 10) for s in storyboard.slides]
    w_sum = sum(weights) or 1
    cursor = 0.0
    for idx, (slide, weight) in enumerate(zip(storyboard.slides, weights)):
        dur = (total_dur - cursor) if idx == len(storyboard.slides) - 1 else round(total_dur * weight / w_sum, 3)
        dur = max(0.5, dur)
        slide.start_s = round(cursor, 3)
        slide.duration_s = round(dur, 3)
        slide.audio_file = f"audio/{merged.name}"
        slide_end = cursor + dur
        slide.cues = [
            {**c, "slide_id": slide.slide_id}
            for c in cues
            if (c["start_s"] + c["end_s"]) / 2.0 >= cursor
            and ((c["start_s"] + c["end_s"]) / 2.0 < slide_end or idx == len(storyboard.slides) - 1)
        ]
        cursor = slide_end

    all_cues: list[dict[str, Any]] = []
    for slide in storyboard.slides:
        all_cues.extend(slide.cues)
    for i, c in enumerate(all_cues, start=1):
        c["index"] = i
    return merged, all_cues, round(total_dur, 3)



def _cue_text_at(cues: list[dict[str, Any]], t_sec: float) -> str:
    for cue in cues:
        if float(cue.get("start_s", 0.0)) <= t_sec < float(cue.get("end_s", 0.0)):
            return str(cue.get("text") or "")
    return ""


def _burn_all_frames(
    storyboard: Storyboard,
    video_dir: Path,
    frames_dir: Path,
    *,
    total_duration_s: float,
    accent_color: str,
    motion_frames: dict[str, list[tuple[Path, float]]] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[tuple[Path, float]]:
    """按每卡底图（含可选入场动效帧）+ 字幕 Cue 时间轴批量生成烙字幕帧，返回 [(frame_path, duration_s)]。"""
    entries: list[tuple[Path, float]] = []
    frame_no = 0
    total_slides = len(storyboard.slides)
    gap_s = storyboard.inter_slide_gap_s
    denom = max(0.01, total_duration_s)

    for idx, slide in enumerate(storyboard.slides):
        if cancel_event is not None and cancel_event.is_set():
            raise video_encode.VideoCancelledError("视频渲染已取消")

        base_path = video_dir / slide.base_image
        with Image.open(base_path) as raw_im:
            base_img = raw_im.convert("RGB")

        slide_start = slide.start_s
        slide_end = slide_start + slide.duration_s
        span_end = slide_end + (gap_s if idx < total_slides - 1 else 0.0)
        cursor = slide_start

        def _emit(img_src: Image.Image, sub_text: str, seg_start: float, seg_end: float) -> None:
            nonlocal frame_no
            dur = seg_end - seg_start
            if dur < 0.04:
                return
            frame_no += 1
            mid = (seg_start + seg_end) / 2.0
            burned = burn_subtitle_frame(
                img_src,
                sub_text,
                progress=min(1.0, max(0.0, mid / denom)),
                accent_color=accent_color,
            )
            fpath = frames_dir / f"f{frame_no:04d}.png"
            _save_image_atomic(burned, fpath, fmt="PNG")
            entries.append((fpath, round(dur, 4)))

        # 若启用了 HTML 动效模式，先铺设入场关键帧（同时叠加对应时刻的字幕与进度条）
        ent_list = (motion_frames or {}).get(slide.slide_id) or []
        for m_path, m_hold in ent_list:
            if cursor + m_hold >= slide_end - 0.04 or not m_path.is_file():
                break
            seg_end = min(slide_end, cursor + m_hold)
            with Image.open(m_path) as raw_m:
                m_img = raw_m.convert("RGB")
            mid = (cursor + seg_end) / 2.0
            _emit(m_img, _cue_text_at(slide.cues, mid), cursor, seg_end)
            cursor = seg_end

        for cue in slide.cues:
            cs = max(cursor, float(cue["start_s"]))
            ce = min(slide_end, float(cue["end_s"]))
            if cs > cursor + 0.05:
                _emit(base_img, "", cursor, cs)
            if ce > cs + 0.04:
                _emit(base_img, str(cue.get("text") or ""), cs, ce)
                cursor = ce

        if span_end > cursor + 0.04:
            _emit(base_img, "", cursor, span_end)

    # 精确对齐帧总时长与合并音轨实测总时长（保证 |v - a| <= 0.2s）
    if entries and total_duration_s > 0.0:
        frames_sum = sum(d for _, d in entries)
        if frames_sum > 0.0 and abs(total_duration_s - frames_sum) > 0.01:
            scale = total_duration_s / frames_sum
            entries = [(p, max(0.04, round(d * scale, 4))) for p, d in entries]

    return entries


