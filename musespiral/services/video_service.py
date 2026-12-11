"""B6-2 Track B V1 确定性文章→讲解视频服务（L2 Service 层，零 studio.* 导入）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.2

端到端 4 步流水线：
  1. 分镜切卡（`core/video/storyboard.py`）：按 H2 分节与容量分页，纯代码卡走估时停留，未进片元素落 `unmapped.json`；
  2. 逐卡带时间戳 TTS（`services/publish/tts_service.py:synthesize_timed`）或用户自备 `external_audio + external_srt`；
  3. 底图渲染（Playwright `file://` + `_offline_route` 禁触网 + `scrollHeight` 溢出检测；无浏览器自动降级 Pillow）+
     `core/video/frame_burn.py` 字幕 Cue 与底部进度条烙帧；
  4. FFmpeg `concat` demuxer 合成 H.264+AAC MP4 + `ffprobe` 音画时长差验收（`infra/video_encode.py`）。

显式绑定（`attach_video`，严守规则 1 与 Q1/Q3/Q4）：
  - 渲染完成绝不自动修改原文；
  - 用户显式确认后：登记本地视频至素材库（`register_local_video`）→ 生成 `poster.jpg` →
    `infra/storage/filesystem.backup_article` 落 5 槽备份 → 更新 `frontmatter.media`（及可选章节锚）→
    `infra/storage/filesystem.atomic_write_bytes` 原子写回，零改动对接 `pack_service._build_video_pack`。
"""
from __future__ import annotations

import io
import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Callable

import frontmatter
from PIL import Image

from ..browser.session import BrowserNotInstalled, _sync_playwright
from ..core.content.parser import parse_article
from ..core.video.frame_burn import burn_subtitle_frame, render_slide_base_pillow
from ..core.video.storyboard import (
    DEFAULT_INTER_SLIDE_GAP_S,
    VIDEO_RATIOS,
    Storyboard,
    build_chapters,
    build_storyboard,
    format_timestamp_anchor,
    parse_srt,
    render_srt,
    render_storyboard_markdown,
)
from ..core.visual.cards.templates import (
    document as cards_document,
    load_palette,
    video_slide_card,
)
from ..infra import events as event_bus
from ..infra import video_encode
from ..infra.storage.filesystem import atomic_write_bytes, backup_article
from . import video_bundle_service
from .materials.upload import register_local_video
from .publish import tts_service
# B3-S1 轻量物料包（GET /api/video/export 的服务面）：实现拆在独立模块
# `video_bundle_service`（单文件 ≤400 行硬红线），此处只做设计文档点名入口的
# re-export——`video_service.export_video_bundle_bytes` 恒可用。
VIDEO_BUNDLE_README = video_bundle_service.VIDEO_BUNDLE_README
VideoBundleError = video_bundle_service.VideoBundleError
export_video_bundle_bytes = video_bundle_service.export_video_bundle_bytes

# 同文章并发渲染互斥（Q5：同文章已在渲染中 → VideoBusyError，Studio 映射 409 Conflict）
_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PATHS: set[Path] = set()

_CHAPTER_BLOCK_RE = re.compile(
    r"\n*<!--\s*video-chapters:start\s*-->.*?<!--\s*video-chapters:end\s*-->\n*",
    re.DOTALL,
)


class VideoServiceError(ValueError):
    """业务校验错误（可读中文；Studio 转 400）。"""


class VideoBusyError(RuntimeError):
    """同文章已有正在执行的视频渲染任务（Studio 转 409 Conflict）。"""


def video_dir_for(article_path: str | Path) -> Path:
    """讲解视频产物目录：`<文章目录>/<slug>.video/`。"""
    p = Path(article_path)
    return p.parent / f"{p.stem}.video"


def mp4_path_for(article_path: str | Path) -> Path:
    """成品 MP4 路径：`<文章目录>/<slug>.video/<slug>.mp4`。"""
    p = Path(article_path)
    return video_dir_for(p) / f"{p.stem}.mp4"


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(path, raw)


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, text.encode("utf-8"))


def _save_image_atomic(img: Image.Image, path: Path, fmt: str = "PNG", **kwargs: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    atomic_write_bytes(path, buf.getvalue())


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


def _synthesize_slides_audio(
    storyboard: Storyboard,
    audio_dir: Path,
    *,
    voice: str | None,
    rate: str | None,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> tuple[Path, list[dict[str, Any]], float]:
    """逐卡 TTS 合成（纯代码卡走静音估时）+ 卡间 0.4s 静音合并为 merged.mp3。"""
    gap_s = storyboard.inter_slide_gap_s
    gap_mp3: Path | None = None
    segments: list[Path] = []
    all_cues: list[dict[str, Any]] = []
    cursor_s = 0.0
    total = len(storyboard.slides)

    for idx, slide in enumerate(storyboard.slides):
        if cancel_event is not None and cancel_event.is_set():
            raise video_encode.VideoCancelledError("视频渲染已取消")
        if progress_cb is not None:
            progress_cb(idx + 1, total, f"合成音频 {slide.slide_id}")

        slide_mp3 = audio_dir / f"{slide.slide_id}.mp3"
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
        else:
            dur_s = max(3.0, float(slide.silent_duration_s or 3.0))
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


def _burn_all_frames(
    storyboard: Storyboard,
    video_dir: Path,
    frames_dir: Path,
    *,
    total_duration_s: float,
    accent_color: str,
    cancel_event: threading.Event | None = None,
) -> list[tuple[Path, float]]:
    """按每卡底图 + 字幕 Cue 时间轴批量生成烙字幕帧，返回 [(frame_path, duration_s)]。"""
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

        def _emit(sub_text: str, seg_start: float, seg_end: float) -> None:
            nonlocal frame_no
            dur = seg_end - seg_start
            if dur < 0.04:
                return
            frame_no += 1
            mid = (seg_start + seg_end) / 2.0
            burned = burn_subtitle_frame(
                base_img,
                sub_text,
                progress=min(1.0, max(0.0, mid / denom)),
                accent_color=accent_color,
            )
            fpath = frames_dir / f"f{frame_no:04d}.png"
            _save_image_atomic(burned, fpath, fmt="PNG")
            entries.append((fpath, round(dur, 4)))

        for cue in slide.cues:
            cs = max(cursor, float(cue["start_s"]))
            ce = min(slide_end, float(cue["end_s"]))
            if cs > cursor + 0.05:
                _emit("", cursor, cs)
            if ce > cs + 0.04:
                _emit(str(cue.get("text") or ""), cs, ce)
                cursor = ce

        if span_end > cursor + 0.04:
            _emit("", cursor, span_end)

    # 精确对齐帧总时长与合并音轨实测总时长（保证 |v - a| <= 0.2s）
    if entries and total_duration_s > 0.0:
        frames_sum = sum(d for _, d in entries)
        if frames_sum > 0.0 and abs(total_duration_s - frames_sum) > 0.01:
            scale = total_duration_s / frames_sum
            entries = [(p, max(0.04, round(d * scale, 4))) for p, d in entries]

    return entries


def render_video(
    article_path: str | Path,
    *,
    article_rel: str = "",
    ratio: str = "16:9",
    theme: str = "lapis",
    voice: str | None = None,
    rate: str | None = None,
    external_audio: str | Path | None = None,
    external_srt: str | Path | None = None,
    keep_frames: bool = False,
    use_playwright: bool = True,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """端到端确定性文章→讲解视频合成流水线。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")
    if ratio not in VIDEO_RATIOS:
        raise VideoServiceError(f"不支持的视频画幅: {ratio!r}（可选: {', '.join(VIDEO_RATIOS)}）")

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

        # Step 3a: 渲染底图（Playwright 优先，缺席自动降级 Pillow）
        if use_playwright and _render_slides_playwright(
            storyboard, slides_dir, palette, cancel_event=cancel_event
        ):
            storyboard.renderer = "playwright"
        else:
            _render_slides_pillow(storyboard, slides_dir, palette, cancel_event=cancel_event)
            storyboard.renderer = "pillow_fallback"

        # Step 2: 音频与字幕时间戳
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
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )

        storyboard.total_duration_s = round(total_dur, 3)
        storyboard.chapters = build_chapters(storyboard)

        # Step 3b: Pillow 烙字幕帧
        frame_entries = _burn_all_frames(
            storyboard,
            vdir,
            frames_dir,
            total_duration_s=total_dur,
            accent_color=palette.get("primary", "#2563eb"),
            cancel_event=cancel_event,
        )

        # Step 4: FFmpeg 封装 MP4 + ffprobe 验收
        out_mp4 = mp4_path_for(article_file)
        encode_info = video_encode.encode_video(
            frame_entries,
            merged_audio,
            out_mp4,
            concat_path=vdir / "concat.txt",
            cancel_event=cancel_event,
        )

        # 落盘清单、SRT 与剪映参考脚本（全部原子写）
        storyboard_path = vdir / "storyboard.json"
        srt_path = vdir / "subtitles.srt"
        script_path = vdir / "分镜脚本.md"
        _write_json_atomic(storyboard_path, storyboard.to_dict())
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
            "renderer": storyboard.renderer,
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


def video_status(article_path: str | Path) -> dict[str, Any]:
    """读取 `<slug>.video/storyboard.json` 与产物存在状态（纯只读）。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")

    vdir = video_dir_for(article_file)
    sb_path = vdir / "storyboard.json"
    mp4_path = mp4_path_for(article_file)
    srt_path = vdir / "subtitles.srt"
    script_path = vdir / "分镜脚本.md"
    unmapped_path = vdir / "unmapped.json"

    storyboard_data: dict[str, Any] | None = None
    if sb_path.is_file():
        try:
            storyboard_data = json.loads(sb_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            storyboard_data = None

    attached = False
    media_meta: dict[str, Any] | None = None
    try:
        post = frontmatter.load(article_file)
        m = post.metadata.get("media")
        if isinstance(m, dict) and m.get("kind") == "video":
            media_meta = dict(m)
            attached = str(m.get("src") or "").endswith(mp4_path.name)
    except Exception:
        pass

    return {
        "ok": True,
        "exists": mp4_path.is_file() or sb_path.is_file(),
        "mp4_exists": mp4_path.is_file(),
        "srt_exists": srt_path.is_file(),
        "script_exists": script_path.is_file(),
        "unmapped_exists": unmapped_path.is_file(),
        "attached": attached,
        "media": media_meta,
        "mp4_bytes": mp4_path.stat().st_size if mp4_path.is_file() else 0,
        "storyboard": storyboard_data,
    }


def _build_chapters_section(chapters: list[dict[str, Any]]) -> str:
    """将章节时间点渲染为带 [mm:ss](#t=秒) 锚点的 Markdown 段落（对接 _build_video_pack）。"""
    if not chapters:
        return ""
    lines = ["<!-- video-chapters:start -->", "## 视频章节时间点", ""]
    for ch in chapters:
        t_sec = int(ch.get("t", 0))
        ts = str(ch.get("ts") or format_timestamp_anchor(t_sec))
        label = str(ch.get("label") or "").strip()
        lines.append(f"- [{ts}](#t={t_sec}) {label}".rstrip())
    lines.append("<!-- video-chapters:end -->")
    return "\n".join(lines)


def attach_video(
    article_path: str | Path,
    *,
    add_chapters: bool = True,
) -> dict[str, Any]:
    """显式确认将 `<slug>.video/<slug>.mp4` 绑定为文章视频（零改动对接 `_build_video_pack`）。

    严格遵守四层架构规则 1（零 studio.* 导入）与 cover_service._write_back_cover 同款纪律：
      1. `register_local_video()` 登记 MP4 至素材库；
      2. 复用封面底图生成 `poster.jpg`；
      3. `backup_article()` 落 5 槽滚动版本池备份；
      4. 写回 `frontmatter.media: {kind: "video", src, poster, duration}` 与可选章节时间点锚；
      5. `atomic_write_bytes()` 原子落盘。
    """
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")

    vdir = video_dir_for(article_file)
    mp4_path = mp4_path_for(article_file)
    if not mp4_path.is_file():
        raise VideoServiceError(f"尚未生成讲解视频: {mp4_path.name}（请先执行视频合成）")

    # 读取分镜元数据（章节与时长）
    sb_path = vdir / "storyboard.json"
    sb_data: dict[str, Any] = {}
    if sb_path.is_file():
        try:
            sb_data = json.loads(sb_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            sb_data = {}

    # 1. 生成 poster.jpg（复用封面底图 s01_base.png）
    poster_path = vdir / "poster.jpg"
    cover_png = vdir / "slides" / "s01_base.png"
    if cover_png.is_file():
        with Image.open(cover_png) as im:
            _save_image_atomic(im.convert("RGB"), poster_path, fmt="JPEG", quality=90)

    # 2. 登记本地视频至素材库（幂等）
    reg = register_local_video(
        str(mp4_path.resolve()),
        title=str(sb_data.get("title") or article_file.stem),
    )
    material = reg.get("material") or {}
    probed_dur = (material.get("payload") or {}).get("meta", {}).get("duration")
    duration_s = (
        round(float(probed_dur), 3)
        if probed_dur is not None
        else sb_data.get("total_duration_s")
    )

    # 3. 5 槽版本池备份先行
    backup_path = backup_article(article_file)

    # 4. 更新 frontmatter.media 与可选章节锚
    post = frontmatter.load(article_file)
    media_obj: dict[str, Any] = {
        "kind": "video",
        "src": f"{vdir.name}/{mp4_path.name}",
    }
    if poster_path.is_file():
        media_obj["poster"] = f"{vdir.name}/{poster_path.name}"
    if duration_s is not None:
        media_obj["duration"] = duration_s
    post.metadata["media"] = media_obj

    chapters = list(sb_data.get("chapters") or [])
    if add_chapters and chapters:
        cleaned_body = _CHAPTER_BLOCK_RE.sub("\n\n", post.content or "").rstrip()
        chapter_md = _build_chapters_section(chapters)
        post.content = (f"{cleaned_body}\n\n{chapter_md}\n" if cleaned_body else f"{chapter_md}\n")

    # 5. 原子落盘
    rendered = frontmatter.dumps(post, allow_unicode=True, sort_keys=False)
    if not rendered.endswith("\n"):
        rendered += "\n"
    atomic_write_bytes(article_file, rendered.encode("utf-8"))

    return {
        "ok": True,
        "media": media_obj,
        "material_id": material.get("id"),
        "backup": backup_path.name,
        "chapters_count": len(chapters) if add_chapters else 0,
    }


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
