"""Studio 小说能力包端点 · C2 + C3 + C4（Tier C 02 §0.4 / 01 §四/§2.5，契约 §3.30/§3.29）。

本文件按 Wave 分段追加：C2 落 Codex 读写与上下文预览；C3 落节拍与按拍
扩写（GET beats + POST beats/{save,generate} + expand + expand/discard）；
C4 落伏笔 / 提案 / POV 审计 / 定稿重开（GET hooks + patches + pov/audit +
reopen/impact；POST patch/{adopt,discard} + hooks/save + pov/audit_llm +
finalize + reopen）。

  GET  /api/book/codex        {slug, type?, ids?, node?} → 实体卡列表（带指定章提及数）
  GET  /api/book/context      {slug, node, scene?, budget?} → 上下文预览（manifest + 每层正文）
  GET  /api/book/beats        {slug, node} → 章节节拍表（含绑定状态与校验 issues）   [C3]
  GET  /api/book/hooks        {slug, node?} → 伏笔注册表（宿主态 + 派生态 + 告警）  [C4]
  GET  /api/book/patches      {slug, node?, status?} → 章后抽取提案清单              [C4]
  GET  /api/book/pov/audit    {slug, node} → 确定性 POV 审计（零 LLM 纯读）          [C4]
  GET  /api/book/reopen/impact {slug, node} → 重开影响分析（纯读零 LLM）             [C4]
  POST /api/book/codex/save    {confirm, slug, card, base_revision?} → 乐观锁保存
  POST /api/book/codex/delete  {confirm, slug, id, base_revision?} → 先留快照，被引用则拒绝
  POST /api/book/beats/save    {slug, node_id, sheet} → 保存节拍表（校验零 error）   [C3]
  POST /api/book/beats/generate {confirm, slug, node_id, brief?} → job fiction_beats  [C3]
  POST /api/book/expand        {confirm, slug, node_id, bids[], rewrite?} → job fiction_expand [C3]
  POST /api/book/expand/discard {confirm, slug, node_id, name} → 候选稿移入 discarded/ [C3]
  POST /api/book/patch/adopt   {confirm, slug, ids[]} → 采纳提案（单事务，双陈旧检查）  [C4]
  POST /api/book/patch/discard {confirm, slug, ids[]} → 丢弃提案（只改状态）           [C4]
  POST /api/book/hooks/save    {confirm, slug, hook} → 手工增改伏笔宿主记录           [C4]
  POST /api/book/pov/audit_llm {confirm, slug, node_id} → job fiction_pov_audit（计费）[C4]
  POST /api/book/finalize      {confirm, slug, node_id} → 定稿（锁 + 快照 + 入队抽取）  [C4]
  POST /api/book/reopen        {confirm, slug, node_id} → 重开已定稿章                 [C4]

handler 全部薄壳：confirm 闸 / 形状校验 / 调 services/fiction / 包响应。
错误映射：CodexError / ContextError / BeatsError / ExpandError（含超字数闸）
/ HooksError / ExtractError / PovAuditError / BookError（lifecycle）/
ValueError → 400 · BookNotFoundError / CandidateNotFoundError →
404 · ConflictError（base_revision 过期）/ *BusyError（同书同类 job 在跑）
→ 409（00 §3.5 状态口径）。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..core.entities import ENTITY_TYPES, card_from_yaml
from ..core.fiction.beats import BeatsError, binding_status, sheet_from_data, validate_beats
from ..infra.storage.tree_fs import SLUG_RE, BookFs
from ..services.article_apply import ConflictError
from ..services.book import lifecycle
from ..services.book.store import BookNotFoundError, load_node
from ..services.fiction import beats_service, codex_service, context_service, expand_service
from ..services.fiction import extract_service, hooks_service, pov_service
from ..services.voice_service import load_voice_profile
from .security import _HttpError, _require_confirm, _StudioContext

__all__ = [
    "ROUTES",
    "beats_payload",
    "codex_payload",
    "context_payload",
    "hooks_payload",
    "patches_payload",
    "pov_audit_payload",
    "reopen_impact_payload",
]

_GET_CODEC = "/api/book/codex"
_GET_CONTEXT = "/api/book/context"


def _slug_of(data: dict[str, Any]) -> str:
    slug = data.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug.strip()):
        raise _HttpError(400, f"缺少合法字段 slug（^[a-z0-9][a-z0-9_-]{{0,63}}$）: {slug!r}")
    return slug.strip()


def _node_of(data: dict[str, Any]) -> str:
    node_id = data.get("node_id")
    if not isinstance(node_id, str) or not node_id.startswith("n") or not node_id[1:].isdigit():
        raise _HttpError(400, f"缺少合法字段 node_id（n + 6 位十进制）: {node_id!r}")
    return node_id


# ---- GET 读面（由 routing.py 以字面量分派）----


def codex_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/codex：实体卡列表与内容（type / ids 过滤；node=指定章提及数）。"""
    slug = _slug_of({"slug": _q(query, "slug")})
    type_filter = _q(query, "type")
    if type_filter is not None and type_filter not in ENTITY_TYPES:
        raise _HttpError(400, f"未知实体类型: {type_filter!r}")
    ids = [i for i in (_q(query, "ids") or "").split(",") if i] or None
    node_id = _q(query, "node")
    if node_id is not None:
        _node_of({"node_id": node_id})
    try:
        cards = codex_service.list_cards(ctx.root, slug, node_id=node_id)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    if type_filter:
        cards = [c for c in cards if c["type"] == type_filter]
    if ids:
        wanted = set(ids)
        cards = [c for c in cards if c["id"] in wanted]
    out: dict[str, Any] = {"ok": True, "slug": slug, "cards": cards}
    if _q(query, "matrix") == "1":
        out["matrix"] = codex_service.plot_matrix_data(ctx.root, slug)
    return out


def context_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/context：某场景实际会装配的内容与 manifest（纯读、零 LLM）。"""
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _node_of({"node_id": _q(query, "node")})
    scene_id = _q(query, "scene")
    budget_raw = _q(query, "budget")
    budget: int | None = None
    if budget_raw is not None:
        if not budget_raw.isdigit() or int(budget_raw) <= 0:
            raise _HttpError(400, f"budget 必须是正整数（字）: {budget_raw!r}")
        budget = int(budget_raw)
    try:
        out = context_service.assemble_context(
            ctx.root,
            context_service.SceneRequest(slug=slug, node_id=node_id, scene_id=scene_id, budget=budget),
            style_text=_style_text(ctx, slug),
        )
    except context_service.ContextError as exc:
        if scene_id is None and "没有场景围栏" in str(exc):
            return {
                "ok": True,
                "slug": slug,
                "node_id": node_id,
                "empty_scene": True,
                "context": None,
                "manifest": None,
                "layers": {},
                "entities": [],
                "foreshadows": [],
            }
        raise _HttpError(400, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, **out}


def _style_text(ctx: _StudioContext, slug: str) -> str:
    """style 层正文：全局风格块 + 书级 style.md 覆盖（唯一注入口仍是 style_block）。

    `load_voice_profile(scope_path=…)` 已把书级 persona / slop_threshold 合并进
    档案；这里用合并后的人设取指令交给 `style_block`——与 core/quality 等
    调用方同一形状，不另造第二套注入路径。
    """
    from ..core.style.voice import parse_voice_markdown, voice_to_directives
    from ..infra.ai.habits_inject import style_block

    data = load_voice_profile(scope_path=ctx.root / f"{slug}.book" / "style.md")
    profile, _warnings = parse_voice_markdown(str(data.get("markdown") or ""))
    directives = voice_to_directives(profile, str(data.get("active_persona") or "") or None)
    scope = str(data.get("scope_directives") or "").strip()
    parts = [part for part in (style_block((), voice_directives=directives), scope) if part]
    return "\n".join(parts)


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


# ---- POST 写面 ----


def _action_codex_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/codex/save：新建 / 修改实体卡（base_revision 乐观锁 → 409）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    raw = data.get("card")
    if not isinstance(raw, dict):
        raise _HttpError(400, "缺少必填字段 card（实体卡对象）")
    body = raw.get("body", "")
    if not isinstance(body, str):
        raise _HttpError(400, "card.body 必须是字符串")
    base_revision = data.get("base_revision")
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise _HttpError(400, "base_revision 必须是整数（新建可省略）")
    try:
        card = card_from_yaml({k: v for k, v in raw.items() if k != "body"})
        card = replace(card, body=body.strip("\n"))
        out = codex_service.save_card(ctx.root, slug, card, base_revision=base_revision)
    except ConflictError as exc:
        raise _HttpError(409, str(exc)) from None
    except (codex_service.CodexError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_codex_delete(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/codex/delete：删除实体卡（先留快照；被引用则拒绝）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    entity_id = data.get("id")
    if not isinstance(entity_id, str) or not entity_id:
        raise _HttpError(400, "缺少必填字段 id（实体 id）")
    base_revision = data.get("base_revision")
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise _HttpError(400, "base_revision 必须是整数")
    try:
        out = codex_service.delete_card(ctx.root, slug, entity_id, base_revision=base_revision)
    except ConflictError as exc:
        raise _HttpError(409, str(exc)) from None
    except (codex_service.CodexError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


# ── C3：节拍与按拍扩写（Tier C 01 §四，契约 §3.29.2）────────────────────


def _issue_rows(issues: Any) -> list[dict[str, str]]:
    return [
        {"code": i.code, "node_id": i.node_id, "message": i.message, "severity": i.severity}
        for i in issues
    ]


def _beat_dict(beat: Any, binding: str) -> dict[str, Any]:
    return {
        "id": beat.id,
        "title": beat.title,
        "purpose": beat.purpose,
        "summary": beat.summary,
        "target_chars": beat.target_chars,
        "goal": beat.goal,
        "conflict": beat.conflict,
        "outcome": beat.outcome,
        "must_include": list(beat.must_include),
        "must_not_include": list(beat.must_not_include),
        "delta": beat.delta,
        "handoff_to_next": beat.handoff_to_next,
        "hook_refs": list(beat.hook_refs),
        "cast_refs": list(beat.cast_refs),
        "status": beat.status,
        "binding": binding,
    }


def _beats_candidates(fs: Any, node_id: str) -> list[str]:
    """`state/candidates/<node_id>-beats-<ts>.yaml` 候选节拍表清单（旧→新）。"""
    prefix = f"{node_id}-beats-"
    return [
        p.name
        for p in fs.list_dir(expand_service.CANDIDATES_DIR)
        if p.name.startswith(prefix) and p.name.endswith(".yaml")
    ]


def beats_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/beats?slug=&node=：章节节拍表（绑定状态 + 校验 issues）。

    无节拍表 → 200 `{ok, sheet: null}`（缺表不是 404——404 语义留给书/节点
    不存在）；节拍候选表（AI 起节拍进候选区的 yaml）随读面返回供对比替换。
    """
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _node_of({"node_id": _q(query, "node")})
    try:
        load_node(ctx.root, slug, node_id)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    fs = BookFs(ctx.root, slug)
    issues: list[dict[str, str]] = []
    sheet_dict: dict[str, Any] | None = None
    try:
        sheet = beats_service.load_sheet(ctx.root, slug, node_id)
    except BeatsError as exc:
        sheet = None
        issues.append({"code": "BAD_SHEET", "node_id": node_id, "message": str(exc), "severity": "error"})
    if sheet is not None:
        spans = _book_node_spans(ctx.root, slug, node_id)
        issues.extend(_issue_rows(validate_beats(sheet, hook_exists=beats_service.hook_ids(fs))))
        sheet_dict = {
            "schema_version": sheet.schema_version,
            "chapter": sheet.chapter,
            "brief": sheet.brief,
            "beats": [_beat_dict(b, binding_status(b, spans)) for b in sheet.beats],
        }
    return {
        "ok": True,
        "slug": slug,
        "node_id": node_id,
        "sheet": sheet_dict,
        "issues": issues,
        "candidates": _beats_candidates(fs, node_id),
    }


def _book_node_spans(root: Any, slug: str, node_id: str) -> dict[str, Any]:
    """节点正文里的节拍锚绑定区间（锚缺失/书损坏时兜空表）。"""
    try:
        return load_node(root, slug, node_id).beats
    except BookNotFoundError:
        return {}


def _action_beats_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/beats/save：保存节拍表（无 confirm——落盘前校验零 error
    即闸门；正文零触碰）。"""
    slug = _slug_of(data)
    node_id = _node_of(data)
    raw = data.get("sheet")
    if not isinstance(raw, dict):
        raise _HttpError(400, "缺少必填字段 sheet（节拍表对象）")
    try:
        sheet = sheet_from_data(raw)
        out = beats_service.save_sheet(ctx.root, slug, node_id, sheet)
    except BeatsError as exc:
        raise _HttpError(400, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, **out}


def _runner() -> Any:
    """借用 Studio 共享 runner（actions._runner：首取即孤儿恢复）。"""
    from .actions import _runner as studio_runner

    return studio_runner()


def _action_beats_generate(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/beats/generate：AI 起节拍 → job fiction_beats。

    brief 可选（缺省取既有节拍表 brief / 节点提要）；已有节拍表时结果进
    候选区，不覆盖作者手写的表（01 §4.2）。
    """
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    brief = data.get("brief")
    if brief is not None and (not isinstance(brief, str) or not brief.strip()):
        raise _HttpError(400, "brief 必须是非空字符串（可省略走节点提要）")
    try:
        out = beats_service.submit_beats_generate(
            _runner(),
            ctx.root,
            {
                "slug": slug,
                "node_id": node_id,
                "brief": brief,
                "style_text": _style_text(ctx, slug),  # 风格唯一注入口（style_block 产物）
            },
        )
    except beats_service.BeatsBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (BeatsError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_book_expand(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/expand：按拍扩写成候选稿 → job fiction_expand。

    bids 为 1–N 个节拍 id；done 拍须显式 rewrite=true；sum(target_chars)
    超过 book.yaml::fiction.expand_max_chars → 400（零 LLM 调用零 job）。
    """
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    bids = data.get("bids")
    if not isinstance(bids, list) or not bids:
        raise _HttpError(400, "缺少必填字段 bids（非空节拍 id 数组）")
    rewrite = data.get("rewrite", False)
    if not isinstance(rewrite, bool):
        raise _HttpError(400, "rewrite 必须是布尔值")
    try:
        out = expand_service.submit_expand(
            _runner(),
            ctx.root,
            {
                "slug": slug,
                "node_id": node_id,
                "bids": bids,
                "rewrite": rewrite,
                "style_text": _style_text(ctx, slug),  # 风格唯一注入口（style_block 产物）
            },
        )
    except expand_service.ExpandBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (expand_service.ExpandError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_expand_discard(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/expand/discard：候选稿移入 state/candidates/discarded/
    （正文与节拍表都不动；不存在 → 404）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _HttpError(400, "缺少必填字段 name（候选稿名）")
    try:
        out = expand_service.discard_candidate(ctx.root, slug, node_id, name.strip())
    except expand_service.CandidateNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (expand_service.ExpandError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, **out}


# ── C4：账本 · 抽取 · 伏笔 · POV · 定稿重开（Tier C 02 §三/§四/§五、01 §2.5）──


def _cursor_from_book(root: Any, slug: str, node_id: str | None) -> tuple[int, int]:
    """派生游标：指定章按其章序（场取 0）；缺省取全书末章。"""
    from ..core.tree import ops
    from ..services.book.store import load_book as _load_book

    chapters = [m for m in ops.flatten(_load_book(root, slug).doc) if m.kind == "chapter"]
    if node_id:
        idx = next((i for i, m in enumerate(chapters) if m.id == node_id), 0)
        return idx, 0
    return (len(chapters) - 1 if chapters else 0), 0


def hooks_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/hooks?slug=&node=：伏笔注册表（宿主态 + 派生态 + 告警）。"""
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _q(query, "node")
    if node_id is not None:
        _node_of({"node_id": node_id})
        try:
            load_node(ctx.root, slug, node_id)
        except BookNotFoundError as exc:
            raise _HttpError(404, str(exc)) from None
    try:
        cursor = _cursor_from_book(ctx.root, slug, node_id)
        out = hooks_service.hooks_view(ctx.root, slug, cursor=cursor)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (hooks_service.HooksError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def patches_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/patches?slug=&node=&status=：某章的抽取提案（按状态过滤）。"""
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _q(query, "node")
    if node_id is not None:
        _node_of({"node_id": node_id})
    status = _q(query, "status")
    if status is not None and status not in ("pending", "applied", "rejected", "stale", "superseded"):
        raise _HttpError(400, f"未知提案状态: {status!r}")
    try:
        if node_id is not None:
            load_node(ctx.root, slug, node_id)  # 404 语义
        proposals = extract_service.list_patches(ctx.root, slug, node_id=node_id, status=status)
        rows = extract_service.enrich_proposals(ctx.root, slug, proposals, node_id=node_id)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {
        "ok": True,
        "slug": slug,
        "node_id": node_id,
        "proposals": rows,
    }


def pov_audit_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/pov/audit?slug=&node=：确定性 POV 审计 + 章节实时体检（零 LLM 纯读）。"""
    from ..core.fiction.chapter_health import check_chapter_health

    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _node_of({"node_id": _q(query, "node")})
    try:
        out = pov_service.audit_node(ctx.root, slug, node_id)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (pov_service.PovAuditError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None

    # Phase 5B (HR-03)：零新增路由，附带三维度实时体检（新实体 / 伏笔提醒 / 设定冲突）
    try:
        node = load_node(ctx.root, slug, node_id)
        cards = codex_service.list_cards(ctx.root, slug)
        cursor = _cursor_from_book(ctx.root, slug, node_id)
        hv = hooks_service.hooks_view(ctx.root, slug, cursor=cursor)
        hooks_list = hv.get("hooks") if isinstance(hv, dict) else []
        health = check_chapter_health(
            getattr(node, "body", "") or "",
            cards=cards,
            hooks=hooks_list if isinstance(hooks_list, list) else [],
        )
    except Exception:
        health = check_chapter_health("")
    return {"ok": True, **out, "health": health}


def reopen_impact_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/reopen/impact?slug=&node=：重开影响分析（纯读零写入）。

    fiction 侧的四个读函数在此注入 lifecycle（00 §2.1 依赖注入表）——
    services/book 不 import services/fiction。"""
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _node_of({"node_id": _q(query, "node")})
    try:
        out = lifecycle.reopen_impact(
            ctx.root,
            slug,
            node_id,
            impact_readers=(
                hooks_service.impact_hooks,
                extract_service.impact_patches,
                extract_service.impact_knowledge,
                extract_service.impact_timeline,
            ),
        )
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (lifecycle.BookError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_patch_adopt(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/patch/adopt：采纳提案条目（单事务 + 双陈旧检查）。

    陈旧条目整批标 `stale` 零覆盖（响应 stale 数组点名）；事务中途失败
    按快照回退并标 `superseded`（服务层抛出 → 500 语义由统一异常面处理）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        raise _HttpError(400, "缺少必填字段 ids（非空提案 id 数组）")
    try:
        out = extract_service.adopt_patch(ctx.root, slug, ids)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (extract_service.ExtractError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_patch_discard(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/patch/discard：丢弃提案条目（只改状态，不动设定）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        raise _HttpError(400, "缺少必填字段 ids（非空提案 id 数组）")
    try:
        out = extract_service.discard_patch(ctx.root, slug, ids)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_hooks_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/hooks/save：手工增改伏笔宿主记录（含显式 dropped）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    raw = data.get("hook")
    if not isinstance(raw, dict):
        raise _HttpError(400, "缺少必填字段 hook（伏笔宿主记录对象）")
    try:
        out = hooks_service.save_hook(ctx.root, slug, raw)
    except (hooks_service.HooksError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_pov_audit_llm(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/pov/audit_llm：POV 审计 LLM 二遍 → job fiction_pov_audit（计费）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    try:
        out = pov_service.submit_pov_audit(_runner(), ctx.root, {"slug": slug, "node_id": node_id})
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (pov_service.PovAuditError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_book_finalize(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/finalize：定稿（锁定 + 快照 + 入队 fiction_extract）。

    抽取入队经 lifecycle 的 enqueue 注入（只引用 job kind 字符串）；入队
    失败不回滚锁定，响应带 extract_error。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)

    def _enqueue(kind: str, payload: dict[str, Any]) -> str:
        # kind 白名单：finalize 第④步目前只有 fiction_extract 一种
        if kind != extract_service.JOB_KIND:
            raise ValueError(f"finalize 不支持入队 {kind}")
        return extract_service.submit_extract(_runner(), ctx.root, {"slug": slug, "node_id": node_id, **payload})[
            "job_id"
        ]

    try:
        out = lifecycle.finalize(ctx.root, slug, node_id, enqueue=_enqueue)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (lifecycle.BookError, extract_service.ExtractError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


def _action_book_reopen(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/reopen：重开已定稿章（先出影响分析；confirm 后执行）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    try:
        out = lifecycle.reopen(
            ctx.root, slug, node_id, mark_stale=extract_service.reopen_mark_stale
        )
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (lifecycle.BookError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, **out}


# POST 动作注册片段（actions.py::_ACTION_ROUTES 合并）：C2 两条 + C3 四条 + C4 六条
ROUTES: dict[str, Any] = {
    "/api/book/codex/save": _action_codex_save,
    "/api/book/codex/delete": _action_codex_delete,
    "/api/book/beats/save": _action_beats_save,
    "/api/book/beats/generate": _action_beats_generate,
    "/api/book/expand": _action_book_expand,
    "/api/book/expand/discard": _action_expand_discard,
    "/api/book/patch/adopt": _action_patch_adopt,
    "/api/book/patch/discard": _action_patch_discard,
    "/api/book/hooks/save": _action_hooks_save,
    "/api/book/pov/audit_llm": _action_pov_audit_llm,
    "/api/book/finalize": _action_book_finalize,
    "/api/book/reopen": _action_book_reopen,
}
