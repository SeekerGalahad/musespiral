"""Studio 讲解视频动作端点处理器（B6-2 + 轨道 C3 视频引擎 v2，L3 Presentation）。

路由映射：
  - GET  /api/video/status              → _video_status_payload（只读状态与分镜清单）
  - GET  /api/video/storyboard          → _video_storyboard_payload（C3：分镜前置预览）
  - GET  /api/video/export              → _video_export_response（B3-S1：轻量物料包 ZIP 流）
  - POST /api/video/storyboard/override → _action_video_storyboard_override（C3：分镜逐卡微调落盘）
  - POST /api/action/video_render       → _action_video_render（异步 job kind=video_render）
  - POST /api/video/attach              → _action_video_attach（同步显式绑定 frontmatter.media）
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..core.tts.voice import normalize_rate, validate_voice
from ..core.video.html_stage import normalize_render_mode
from ..core.video.storyboard import VIDEO_RATIOS
from ..services import video_service
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _rel,
    _require_str,
    _resolve_file,
)

_TRUE_STRS: tuple[str, ...] = ("1", "true", "yes", "on")


def _first(query: dict[str, list[str]], key: str) -> str:
    vals = query.get(key)
    return vals[0] if vals else ""


def _optional_voice(data: dict[str, Any]) -> str | None:
    voice = data.get("voice")
    if voice is None:
        return None
    try:
        return validate_voice(voice)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _optional_rate(data: dict[str, Any]) -> str | None:
    rate = data.get("rate")
    if rate is None:
        return None
    try:
        return normalize_rate(rate)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _video_status_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/video/status?article=<rel>：读取 `<slug>.video/storyboard.json` 与产物状态。

    0.9.1（D5）：补 `mp4_path`（root 内相对路径）——前端讲解视频面板渲染 `<video>` 的条件是
    `mp4_exists && mp4_path`，而服务层 `video_status()` 只回 `mp4_exists`/`mp4_bytes`/`storyboard`，
    从未给过 `mp4_path` → 视频合成成功也永远不显示（同族缺陷：引用了不存在的字段）。
    """
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    try:
        payload = video_service.video_status(article_path)
    except video_service.VideoServiceError as exc:
        raise _HttpError(400, str(exc)) from None
    payload["article"] = _rel(ctx.root, article_path)
    mp4 = video_service.mp4_path_for(article_path)
    payload["mp4_path"] = _rel(ctx.root, mp4) if mp4.is_file() else None
    return payload


def _video_export_response(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> tuple[int, str, bytes, tuple[tuple[str, str], ...]]:
    """GET /api/video/export?article=<rel>&include_mp4=0|1 → 轻量物料包 ZIP 字节流。

    B3-S1 §3.4.2 三道门（与 `localbook_actions._localbook_export_file_response`
    同款二进制响应路径）：
      1. 缺 ``article`` → 400（必填查询参数）；
      2. ``_resolve_file``：绝对路径/越界/符号链接逃逸 → 400，不存在 → 404；
      3. ``video_service.export_video_bundle_bytes``：未生成视频目录 → 400
         （``VideoBundleError``，可读中文）。
    默认 ``include_mp4=0``（不打包成品 MP4，避免百 MB 撑爆内存）。
    """
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    include_raw = (_first(query, "include_mp4") or "").strip().lower()
    include_mp4 = include_raw in _TRUE_STRS
    try:
        filename, payload = video_service.export_video_bundle_bytes(
            article_path, include_mp4=include_mp4
        )
    except video_service.VideoBundleError as exc:
        raise _HttpError(400, str(exc)) from None
    encoded = quote(filename, safe="")
    disp = f'attachment; filename="video-pack.zip"; filename*=UTF-8\'\'{encoded}'
    return 200, "application/zip", payload, (("Content-Disposition", disp),)


def _video_storyboard_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/video/storyboard?article=<rel>&ratio=&theme=：前置切卡预览并合并已有微调。"""
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    ratio = (_first(query, "ratio") or "16:9").strip()
    theme = (_first(query, "theme") or "lapis").strip() or "lapis"
    try:
        return video_service.preview_storyboard(
            article_path,
            article_rel=_rel(ctx.root, article_path),
            ratio=ratio,
            theme=theme,
        )
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_video_storyboard_override(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/video/storyboard/override {article, slides, confirm:true}：原子落盘分镜微调。"""
    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    slides = data.get("slides")
    if slides is None:
        raise _HttpError(400, "缺少必填字段 slides")
    try:
        res = video_service.save_storyboard_override(article_path, slides)
        res["article"] = _rel(ctx.root, article_path)
        return res
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_video_render(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/video_render {article, ratio?, theme?, voice?, rate?, render_mode?, transition?, transition_sec?, bgm_path?, bgm_volume?, bgm_volume_db?, bgm_ducking?, external_audio?, external_srt?, keep_frames?}。"""
    from ..infra.video_encode import normalize_transition
    from .actions import _submit

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)

    ratio = str(data.get("ratio") or "16:9").strip()
    if ratio not in VIDEO_RATIOS:
        raise _HttpError(
            400, f"不支持的视频画幅: {ratio!r}（可选: {', '.join(VIDEO_RATIOS)}）"
        )
    try:
        render_mode = normalize_render_mode(data.get("render_mode"))
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    transition: str | None = None
    if data.get("transition") is not None and str(data.get("transition")).strip():
        try:
            transition = normalize_transition(data.get("transition"))
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
    transition_sec = 0.35
    if data.get("transition_sec") is not None:
        try:
            transition_sec = max(0.08, min(1.5, float(data["transition_sec"])))
        except (TypeError, ValueError):
            raise _HttpError(400, "transition_sec 必须为数值") from None
    theme = str(data.get("theme") or "lapis").strip() or "lapis"
    voice = _optional_voice(data)
    rate = _optional_rate(data)
    keep_frames = bool(data.get("keep_frames", False))

    ext_audio_path: Path | None = None
    ext_srt_path: Path | None = None
    bgm_path: Path | None = None
    if data.get("external_audio"):
        ext_audio_rel = str(data["external_audio"]).strip()
        ext_audio_path = _resolve_file(ctx.root, ext_audio_rel)
    if data.get("external_srt"):
        ext_srt_rel = str(data["external_srt"]).strip()
        ext_srt_path = _resolve_file(ctx.root, ext_srt_rel)
    if data.get("bgm_path"):
        bgm_rel = str(data["bgm_path"]).strip()
        bgm_path = _resolve_file(ctx.root, bgm_rel)
    bgm_volume = 0.18
    if data.get("bgm_volume") is not None:
        try:
            bgm_volume = max(0.0, min(1.0, float(data["bgm_volume"])))
        except (TypeError, ValueError):
            raise _HttpError(400, "bgm_volume 必须是 0.0 到 1.0 之间的数值") from None
    bgm_volume_db: float | None = None
    if data.get("bgm_volume_db") is not None and str(data.get("bgm_volume_db")).strip() != "":
        try:
            bgm_volume_db = max(-40.0, min(0.0, float(data["bgm_volume_db"])))
        except (TypeError, ValueError):
            raise _HttpError(400, "bgm_volume_db 必须是 -40 到 0 之间的数值") from None
    bgm_ducking = bool(data.get("bgm_ducking", True))

    # 提交期先检同文章是否正在渲染中（或已有同文章任务排队/运行中）→ 409 Conflict（Q5 并发互斥）。
    # 仅查 _ACTIVE_PATHS 有竞态：首个 job 提交后 worker 尚未进入 render_video 时集合为空，
    # 紧接着的第二个请求会漏过（实测 200 双入队）；故同时扫描 job store 的 queued/running 行。
    def _pending_same_article() -> bool:
        from .actions import _runner as _studio_runner

        for job in _studio_runner().list(limit=100):
            if job.get("kind") != "video_render" or job.get("status") not in ("queued", "running"):
                continue
            params = job.get("params") if isinstance(job.get("params"), dict) else {}
            rel = str(params.get("article") or "").strip()
            if not rel:
                continue
            try:
                if _resolve_file(ctx.root, rel).resolve() == article_path.resolve():
                    return True
            except Exception:  # noqa: BLE001 - 历史坏行/越界参数跳过，不阻断新提交
                continue
        return False

    def _body(job_id: str) -> dict[str, Any]:
        from ..infra.video_encode import VideoCancelledError
        from ..jobs.runner import JobPaused
        from .actions import _runner as _studio_runner

        cancel_evt = _studio_runner().cancel_event(job_id)
        try:
            res = video_service.render_video(
                article_path,
                article_rel=article_rel,
                ratio=ratio,
                theme=theme,
                voice=voice,
                rate=rate,
                render_mode=render_mode,
                external_audio=ext_audio_path,
                external_srt=ext_srt_path,
                bgm_path=bgm_path,
                bgm_volume=bgm_volume,
                bgm_volume_db=bgm_volume_db,
                bgm_ducking=bgm_ducking,
                transition=transition,
                transition_sec=transition_sec,
                keep_frames=keep_frames,
                cancel_event=cancel_evt,
            )
        except VideoCancelledError as exc:
            raise JobPaused(str(exc) or "视频渲染已取消", status="cancelled") from None
        return {
            "output": _rel(ctx.root, Path(res["output"])),
            "storyboard": _rel(ctx.root, Path(res["storyboard"])),
            "srt": _rel(ctx.root, Path(res["srt"])),
            "ratio": res["ratio"],
            "render_mode": res["render_mode"],
            "renderer": res["renderer"],
            "transition": res.get("transition"),
            "override_applied": res.get("override_applied", False),
            "bgm_used": res.get("bgm_used", False),
            "bgm_ducking": res.get("bgm_ducking", False),
            "degraded_reason": res.get("degraded_reason"),
            "fallback_reason": res.get("fallback_reason"),
            "slides_count": res["slides_count"],
            "cues_count": res["cues_count"],
            "unmapped_count": res["unmapped_count"],
            "duration_s": res["duration_s"],
            "bytes": res["bytes"],
        }

    with video_service._ACTIVE_LOCK:
        if article_path.resolve() in video_service._ACTIVE_PATHS or _pending_same_article():
            raise _HttpError(409, "该文章正在渲染视频中，请稍后再试")
        return _submit(
            ctx,
            "video_render",
            {"article": article_rel, "ratio": ratio, "theme": theme, "render_mode": render_mode},
            _body,
        )


def _action_video_attach(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/video/attach {article, add_chapters?}：显式确认将 MP4 绑定为文章视频。"""
    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    add_chapters = bool(data.get("add_chapters", True))
    try:
        return video_service.attach_video(article_path, add_chapters=add_chapters)
    except video_service.VideoServiceError as exc:
        raise _HttpError(400, str(exc)) from None
    except OSError as exc:
        return _error_payload(exc, ctx.root)


__all__ = [
    "_action_video_attach",
    "_action_video_render",
    "_action_video_storyboard_override",
    "_video_export_response",
    "_video_status_payload",
    "_video_storyboard_payload",
]
