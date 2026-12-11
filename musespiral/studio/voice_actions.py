"""文风读面与蒸馏、保存。

GET  /api/voice          同步纯读
POST /api/voice/distill  confirm；样本不足不建任务
POST /api/voice/save     confirm；整篇或勾选提案，二选一
"""

from __future__ import annotations

from typing import Any

from .. import config
from ..core.style.voice import list_personas, load_voice_profile_from_home
from ..core.style.voice_distill import MAX_DISTILL_ARTICLES, MIN_DISTILL_ARTICLES
from ..jobs.store import JobStore
from ..services import voice_diff_service, voice_service
from .security import _HttpError, _StudioContext, _require_confirm, _resolve_file

__all__ = ["ROUTES", "voice_payload"]

_GET = "/api/voice"


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


def _active_voice_job() -> str | None:
    for job in JobStore().list(limit=None):
        if job.get("kind") == "voice_distill" and job.get("status") in {"queued", "running"}:
            job_id = job.get("id")
            if isinstance(job_id, str) and job_id:
                return job_id
    return None


def voice_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/voice?persona=：当前文风、提案摘要、样本预览。"""
    home = config.home_dir()
    persona = _q(query, "persona")
    out = voice_service.load_voice_profile(persona, home_dir=home)
    profile, _, _ = load_voice_profile_from_home(home)
    out["personas_list"] = list_personas(profile)
    out["proposals"] = voice_diff_service.list_proposals(home_dir=home)
    out["diff_signals_preview"] = voice_diff_service.collect_diff_signals(ctx.root, home_dir=home)
    return out


def _action_distill(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/voice/distill。样本不足返回 200，不建任务。"""
    _require_confirm(data)
    mode = data.get("mode", "diff")
    if mode not in {"diff", "articles"}:
        raise _HttpError(400, "mode 必须是 diff|articles")
    use_ai = data.get("use_ai", True)
    if not isinstance(use_ai, bool):
        raise _HttpError(400, "use_ai 必须是布尔值")
    persona = data.get("persona_id")
    if persona is not None and (not isinstance(persona, str) or not persona.strip()):
        raise _HttpError(400, "persona_id 必须是非空字符串")
    persona_id = persona.strip() if isinstance(persona, str) else None
    from .actions import _submit

    if mode == "articles":
        raw_paths = data.get("article_paths")
        if not isinstance(raw_paths, list) or not all(isinstance(item, str) and item.strip() for item in raw_paths):
            raise _HttpError(400, "article_paths 必须是非空字符串数组")
        resolved = [_resolve_file(ctx.root, rel) for rel in raw_paths]
        if len(resolved) < MIN_DISTILL_ARTICLES or len(resolved) > MAX_DISTILL_ARTICLES:
            raise _HttpError(
                400,
                f"文风蒸馏需要 {MIN_DISTILL_ARTICLES}–{MAX_DISTILL_ARTICLES} 篇文章，当前传入 {len(resolved)} 篇",
            )
        existing = _active_voice_job()
        if existing:
            return {"ok": True, "sufficient": True, "job_id": existing}

        def _articles_body(_job_id: str) -> dict[str, Any]:
            return voice_service.distill_voice_from_articles(
                resolved,
                persona_id=persona_id or "custom",
                use_ai=use_ai,
                home_dir=config.home_dir(),
            )

        submitted = _submit(
            ctx,
            "voice_distill",
            {"mode": mode, "use_ai": use_ai, "article_count": len(resolved)},
            _articles_body,
        )
        submitted["sufficient"] = True
        return submitted

    signals = voice_diff_service.collect_diff_signals(ctx.root, home_dir=config.home_dir())
    if not signals["sufficient"]:
        return {"ok": True, "sufficient": False, "signals": signals}
    existing = _active_voice_job()
    if existing:
        return {"ok": True, "sufficient": True, "job_id": existing}

    def _body(_job_id: str) -> dict[str, Any]:
        return voice_diff_service.generate_distill_proposal(
            ctx.root,
            persona_id=persona_id,
            use_ai=use_ai,
            home_dir=config.home_dir(),
        )

    submitted = _submit(ctx, "voice_distill", {"mode": mode, "use_ai": use_ai}, _body)
    submitted["sufficient"] = True
    return submitted


def _action_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/voice/save。整篇 markdown，或 proposal_id + accepted_ids。"""
    del ctx
    _require_confirm(data)
    markdown = data.get("markdown")
    proposal_id = data.get("proposal_id")
    has_markdown = isinstance(markdown, str) and bool(markdown.strip())
    has_proposal = isinstance(proposal_id, str) and bool(proposal_id.strip())
    if has_markdown and has_proposal:
        raise _HttpError(400, "markdown 与 proposal_id 只能二选一")
    home = config.home_dir()
    if has_markdown:
        try:
            return voice_service.save_voice_profile(markdown, home_dir=home)
        except voice_service.VoiceError as exc:
            raise _HttpError(400, str(exc)) from None
    if has_proposal:
        accepted = data.get("accepted_ids")
        if not isinstance(accepted, list) or not all(isinstance(item, str) for item in accepted):
            raise _HttpError(400, "accepted_ids 必须是字符串数组")
        try:
            return voice_diff_service.apply_proposal(proposal_id.strip(), accepted, home_dir=home)
        except ValueError as exc:
            raise _HttpError(400, str(exc)) from None
    raise _HttpError(400, "需要 markdown，或 proposal_id 与 accepted_ids")


ROUTES: dict[str, Any] = {
    "/api/voice/distill": _action_distill,
    "/api/voice/save": _action_save,
}
