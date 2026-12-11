"""Studio 质量循环 + 标题 A/B 动作（P1 双件，契约 §3.26；2026-11-23）。

  - POST /api/action/quality_loop `{confirm:true, article, max_rounds?}`：
    check → AI 修复 → 再 check 多轮长动作 → **job（kind=`quality_loop`）**
    → `{ok:true, job_id}`。AI 多次调用是长动作进 job（annotate_rewrite
    判例）；修复稿写 `<stem>.quality_fix.md` 预览（服务层红线：原文零触碰）。
  - POST /api/action/title_ab `{confirm:true, article, mode?, title?}`：
    `mode=generate`（缺省）= AI/启发式三风格候选，**同步瞬时零落盘零 job**
    （assist.py 判例：AI 只起草、预览即焚——job result 持久化即预览留痕）；
    `mode=apply` = 三选一写回 frontmatter.title（版本池先行，title --apply
    同款）。**不接微信 A/B API**——本地预览三选一。

**400 vs 200{ok:false} 分界**（契约 §1.3）：形状/枚举/路径错误 400 提交期
拒；业务失败（AI 不可用/循环内异常）落 job.error（quality_loop）或
_error_payload（title_ab，200 ok:false 可读错误）。
"""
from __future__ import annotations

from typing import Any

from ..core.quality.editorial import EDITORIAL_ROLES, RESOLUTIONS
from ..services import citation_service, editorial_service, provenance_service, quality_loop, title_ab
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _rel,
    _require_str,
    _resolve_file,
)


def _first(query: dict[str, list[str]], key: str) -> str:
    vals = query.get(key)
    return vals[0] if vals else ""


def _action_quality_loop(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/quality_loop：质量循环 → job（kind=quality_loop）。"""
    from .actions import _submit

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    rounds = data.get("max_rounds", 3)
    # bool 是 int 子类（True==1）一并排除；范围 1-5 与前端下拉一致
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1 <= rounds <= 5:
        raise _HttpError(400, "max_rounds 必须是 1-5 的整数")

    def _body(_job_id: str) -> dict[str, Any]:
        out = quality_loop.loop(article_path, max_rounds=rounds, auto_fix=True)
        result: dict[str, Any] = {
            "rounds": out["rounds"],
            "fixes_applied": out["fixes_applied"],
            "final_result": [
                {"level": level, "message": message} for level, message in out["final_result"]
            ],
        }
        preview = quality_loop.fix_preview_path(article_path)
        if out["fixes_applied"] and preview.exists():
            result["output"] = _rel(ctx.root, preview)
        return result

    return _submit(ctx, "quality_loop", {"article": article_rel, "max_rounds": rounds}, _body)


def _action_title_ab(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/title_ab：三风格候选生成（同步）与三选一写回（同步）。"""
    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    mode = data.get("mode", "generate")
    if mode not in ("generate", "apply"):
        raise _HttpError(400, "mode 必须是 generate|apply")
    if mode == "apply":
        picked = data.get("title")
        if not isinstance(picked, str) or not picked.strip():
            raise _HttpError(400, "mode=apply 时 title 必填（非空字符串）")
        try:
            applied = title_ab.apply_variant(article_path, picked)
        except (OSError, ValueError) as exc:
            return _error_payload(exc, ctx.root)
        return {"ok": True, "applied": applied}
    try:
        out = title_ab.generate_variants(article_path)
    except (OSError, ValueError) as exc:
        return _error_payload(exc, ctx.root)
    return {"ok": True, "source": out["source"], "variants": out["variants"]}


def _action_article_slop_check(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/article/slop-check {confirm:true, content, article?, persona?}（Wave B-2 B2-S1）。

    纯本地确定性检测（零 LLM、零写盘、永不因 AI 未配置报错）：返回 5 维得分
    + 分级 + 行级命中 + 违禁词命中。`content` 是编辑器里的完整正文（可未保存），
    必填字符串、上限 200,000 字；`article` 仅用于 persona 缺省时的兜底（读
    frontmatter.voice_persona），`persona` 显式优先。
    """
    from ..services import editor_context_service

    content = data.get("content")
    if not isinstance(content, str):
        raise _HttpError(400, "缺少必填字段 content（当前编辑器中的完整正文，字符串）")
    if len(content) > editor_context_service.SLOP_CONTENT_MAX_CHARS:
        raise _HttpError(
            400,
            f"content 过长（{len(content)} 字符，上限 {editor_context_service.SLOP_CONTENT_MAX_CHARS}）",
        )
    persona = data.get("persona")
    if persona is not None and not isinstance(persona, str):
        raise _HttpError(400, "persona 必须是字符串（选填，VOICE.md 人设 id）")
    article_path = None
    article_rel = data.get("article")
    if article_rel is not None:
        if not isinstance(article_rel, str) or not article_rel.strip():
            raise _HttpError(400, "article 必须是 root 内相对路径字符串（选填）")
        article_path = _resolve_file(ctx.root, article_rel.strip())
    try:
        return editor_context_service.slop_check_buffer(
            content,
            article_path=article_path,
            persona=(persona or "").strip() or None,
        )
    except (OSError, ValueError) as exc:
        return _error_payload(exc, ctx.root)


def _action_article_bind_sources(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/article/bind-sources {confirm:true, article, material_ids, extra_bindings?}。

    Wave B-2 B2-S1：素材 ID 列表（及可选手工条目）去重合并进 frontmatter.sources，
    正文零改动；写前 `.md.bak` 版本池留档。无效 material_id 记入 skipped 不中断
    有效条目；全部无效 200 {ok:false} 可读错误（形状错才 400；**空数组属形状错
    → 400**，无素材可绑没有成功语义，B2 设计 §3.4.2）。
    """
    from ..services import editor_context_service

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    raw_ids = data.get("material_ids")
    if (
        not isinstance(raw_ids, list)
        or not all(isinstance(x, str) for x in raw_ids)
        or not raw_ids
    ):
        raise _HttpError(400, "material_ids 必须是非空字符串数组（素材库 id 清单）")
    extra = data.get("extra_bindings")
    if extra is not None:
        if not isinstance(extra, list) or not all(isinstance(x, dict) for x in extra):
            raise _HttpError(400, "extra_bindings 必须是对象数组（选填，手工外链条目）")
    try:
        return editor_context_service.bind_article_sources(
            article_path, raw_ids, extra_bindings=extra
        )
    except ValueError as exc:
        return _error_payload(exc, ctx.root)
    except OSError as exc:
        return _error_payload(exc, ctx.root)


def _article_citations_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/article/citations?article=<rel>：解析文章全部 [@src_id] / [@vid_id#mm:ss] 引用卡数据。"""
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    return citation_service.resolve_article_citations(article_path)


def _editorial_latest_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/editorial/latest?article=<rel>：读取 `<stem>.editorial.json` 与过期校验状态。"""
    article_rel = (_first(query, "article") or _first(query, "path") or "").strip()
    if not article_rel:
        raise _HttpError(400, "缺少必填查询参数 article")
    article_path = _resolve_file(ctx.root, article_rel)
    try:
        return editorial_service.load_latest(article_path)
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None


def _action_editorial_review(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/editorial_review {article, roles?, persona?, material_ids?} → 异步 job。"""
    from .actions import _submit

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)

    raw_roles = data.get("roles")
    roles: list[str] | None = None
    if raw_roles is not None:
        if not isinstance(raw_roles, list) or not raw_roles:
            raise _HttpError(400, "roles 必须是非空数组")
        roles = []
        for r in raw_roles:
            if not isinstance(r, str) or r not in EDITORIAL_ROLES:
                raise _HttpError(400, f"不支持的编审角色: {r!r}（可选: {'/'.join(EDITORIAL_ROLES)}）")
            if r not in roles:
                roles.append(r)

    raw_persona = data.get("persona")
    persona: str | None = None
    if raw_persona is not None:
        if not isinstance(raw_persona, str) or not raw_persona.strip():
            raise _HttpError(400, "persona 必须为非空字符串")
        persona = raw_persona.strip()

    raw_mats = data.get("material_ids")
    material_ids: list[str] | None = None
    if raw_mats is not None:
        if not isinstance(raw_mats, list) or not all(isinstance(x, str) and x.strip() for x in raw_mats):
            raise _HttpError(400, "material_ids 必须是字符串数组")
        material_ids = [x.strip() for x in raw_mats]

    def _body(job_id: str) -> dict[str, Any]:
        out = editorial_service.run_board(
            article_path,
            material_ids=material_ids,
            roles=roles,
            persona=persona,
            job_id=job_id,
            article_rel=article_rel,
        )
        ed_file = editorial_service.editorial_path(article_path)
        return {
            "output": _rel(ctx.root, ed_file),
            "body_sha256": out["body_sha256"],
            "persona": out["persona"],
            "slop_score": out["slop_score"],
            "annotation_count": len(out.get("annotations") or []),
            "role_status": out.get("role_status") or {},
        }

    params: dict[str, Any] = {"article": article_rel}
    if roles is not None:
        params["roles"] = roles
    if persona is not None:
        params["persona"] = persona
    return _submit(ctx, "editorial_review", params, _body)


def _action_editorial_resolve(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/editorial/resolve {article, id, resolution}：更新单条批注人工裁决状态。"""
    article_rel = _require_str(data, "article")
    annotation_id = _require_str(data, "id")
    resolution = _require_str(data, "resolution")
    if resolution not in RESOLUTIONS:
        raise _HttpError(400, f"resolution 必须是 {'|'.join(RESOLUTIONS)} 之一")
    article_path = _resolve_file(ctx.root, article_rel)
    try:
        return editorial_service.resolve_annotation(article_path, annotation_id, resolution)
    except FileNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise _HttpError(400, str(exc)) from None
    except OSError as exc:
        return _error_payload(exc, ctx.root)


def provenance_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/provenance/report?target_type=article|book&target=。只读。"""
    target_type = _first(query, "target_type").strip()
    target = _first(query, "target").strip()
    if target_type not in {"article", "book"}:
        raise _HttpError(400, "target_type 必须是 article|book")
    if not target:
        raise _HttpError(400, "缺少 target")
    try:
        if target_type == "article":
            return provenance_service.build_article_provenance(
                ctx.root, _resolve_file(ctx.root, target), home_dir=None,
            )
        return provenance_service.build_book_provenance(ctx.root, target)
    except provenance_service.ProvenanceError as exc:
        raise _HttpError(400, str(exc)) from None


__all__ = [
    "_action_article_bind_sources",
    "_action_article_slop_check",
    "_action_editorial_resolve",
    "_action_editorial_review",
    "_action_quality_loop",
    "_action_title_ab",
    "_article_citations_payload",
    "_editorial_latest_payload",
    "provenance_payload",
]
