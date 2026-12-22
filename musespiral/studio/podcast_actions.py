"""Studio 双人对话播客路由（Wave 2 · Phase 2A，L3 Presentation）。

  - GET  /api/podcast/status?article=<rel>：只读查询播客脚本/音频产物状态；
  - POST /api/action/podcast_render：异步提交 `podcast_render` 任务，生成双声线 MP3 + 逐字稿。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.tts.voice import normalize_rate, validate_voice
from ..services.publish import podcast_service
from .security import _HttpError, _StudioContext, _query_str, _rel, _resolve_file


def _optional_voice(data: dict[str, Any], key: str) -> str | None:
    raw = data.get(key)
    if raw is None or raw == "":
        return None
    try:
        return validate_voice(raw)
    except ValueError as err:
        raise _HttpError(400, str(err)) from None


def _optional_rate(data: dict[str, Any]) -> str | None:
    raw = data.get("rate")
    if raw is None or raw == "":
        return None
    try:
        return normalize_rate(raw)
    except ValueError as err:
        raise _HttpError(400, str(err)) from None


def podcast_status_payload(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> dict[str, Any]:
    """GET /api/podcast/status?article=<rel>：返回播客状态与相对路径。"""
    article = _query_str(query, "article")
    if not article:
        raise _HttpError(400, "缺少必填参数 article（root 内相对路径）")
    art_path = _resolve_file(ctx.root, article)
    return podcast_service.podcast_status(art_path, root=ctx.root)


def action_podcast_render(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/podcast_render：提交双人播客合成 job（kind=podcast_render）。"""
    from .actions import _submit

    article = data.get("article")
    if not isinstance(article, str) or not article.strip():
        raise _HttpError(400, "缺少必填字段 article（root 内相对路径）")
    article_rel = article.strip()
    art_path = _resolve_file(ctx.root, article_rel)
    host_voice = _optional_voice(data, "host_voice")
    guest_voice = _optional_voice(data, "guest_voice")
    rate = _optional_rate(data)
    mode = str(data.get("mode") or "ai").strip().lower()
    if mode not in ("ai", "deterministic"):
        raise _HttpError(400, "mode 须为 ai 或 deterministic")
    stage = str(data.get("stage") or "full").strip().lower()
    if stage not in ("full", "script", "audio"):
        raise _HttpError(400, "stage 须为 full、script 或 audio")
    turns = data.get("turns")
    if turns is not None and not isinstance(turns, list):
        raise _HttpError(400, "turns 必须是对话轮次数组")

    def _body(_job_id: str) -> dict[str, Any]:
        res = podcast_service.render_podcast(
            art_path,
            host_voice=host_voice,
            guest_voice=guest_voice,
            rate=rate,
            mode=mode,
            stage=stage,
            turns=turns,
        )
        out: dict[str, Any] = {
            "ok": True,
            "stage": res.get("stage", stage),
            "mode": res["mode"],
            "fallback_reason": res["fallback_reason"],
            "turns_count": res["turns_count"],
            "duration_s": res["duration_s"],
            "bytes": res.get("bytes", 0),
            "host_voice": res["host_voice"],
            "guest_voice": res["guest_voice"],
            "rate": res.get("rate", rate),
            "style_dna_id": res.get("style_dna_id"),
            "transcript_rel": _rel(ctx.root, Path(res["transcript_path"])),
        }
        if res.get("audio_path"):
            out["audio_rel"] = _rel(ctx.root, Path(res["audio_path"]))
        if res.get("turns") is not None:
            out["turns"] = res["turns"]
        return out

    return _submit(
        ctx,
        "podcast_render",
        {
            "article": article_rel,
            "host_voice": host_voice,
            "guest_voice": guest_voice,
            "rate": rate,
            "mode": mode,
            "stage": stage,
        },
        _body,
    )


__all__ = ["action_podcast_render", "podcast_status_payload"]
