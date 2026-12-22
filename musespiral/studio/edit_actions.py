"""Studio R7 编辑环节 POST 动作（Phase A 自 actions.py 拆出，行为零变更）。

正典 §八 Phase A「actions 拆为 actions（路由表+薄壳）+ annotate（批注动作）」
的落点：save / 批注增删（瞬时本地，数据面在 annotations.py）与按批注 AI
改写（长动作，执行体在 services.annotate_service）。_runner 延迟导入——
actions 顶部导入本模块装配路由表，反向顶部互导会成环（与 payload/scan 的
既有纪律一致）。

闭环收口 C3（2026-12-01）新增 `_action_article_apply`：把 AI 改写稿 / 质量环修复稿
应用到原文正文（整篇或按选段，服务层 services.article_apply；落盘仍走 annotations._save_body）。
"""
from __future__ import annotations

import secrets
from typing import Any

from pathlib import Path
from ..infra import ai
from ..infra.storage.filesystem import atomic_write_bytes, backup_article
from ..jobs.store import now_iso
from ..services import annotate_service, article_apply
from .annotations import _mutate_annotations, _read_annotations, _save_body
from .security import (
    _HttpError,
    _StudioContext,
    _error_payload,
    _rel,
    _require_str,
    _resolve_file,
    _resolve_inside,
)


def _action_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/article/save {article, content, confirm:true}：仅替换正文。

    frontmatter 字节不动（annotations._save_body 行级改写，保存前当前版入
    .md.bak.<时间戳> 滚动版本池——F43 三处写回共用 helper）；本地瞬时文件
    操作，保持同步不建 job。
    """
    article_rel = _require_str(data, "article")
    content = data.get("content")
    if not isinstance(content, str):
        raise _HttpError(400, "缺少必填字段 content（新正文，字符串；空串=清空正文）")
    path = _resolve_file(ctx.root, article_rel)
    try:
        _save_body(path, content)
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    return {"ok": True, "article": article_rel}


def _extract_md_title(content: str, fallback: str) -> str:
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("# "):
            title = s[2:].strip()
            if title:
                return title
    return fallback


def _ensure_frontmatter(content: str, title: str) -> str:
    stripped = content.lstrip("\ufeff")
    if stripped.startswith("---\n") or stripped.startswith("---\r\n"):
        return stripped
    safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
    header = (
        "---\n"
        f'title: "{safe_title}"\n'
        "status: draft\n"
        f"created_at: {now_iso()}\n"
        "---\n\n"
    )
    return header + stripped


def _action_article_import_local(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/article/import_local {filename, content, overwrite?, confirm:true}（v1.0.1）。

    用于发布中心导入本地 `.md`/`.markdown` 文件：
    - 校验路径安全（禁止绝对路径与 `..` 越界）且仅接受 `.md`/`.markdown`；
    - 目标已存在且 `overwrite` 非真时返回 `409 Conflict`；
    - 若原文缺少 YAML frontmatter，自动注入最小头（title/status/created_at）并原子落盘。
    """
    raw_name = data.get("filename") if data.get("filename") is not None else data.get("article")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise _HttpError(400, "缺少必填字段 filename（需 .md 文件名或工作区内相对路径）")
    content = data.get("content")
    if not isinstance(content, str):
        raise _HttpError(400, "缺少必填字段 content（Markdown 文本内容）")
    overwrite = bool(data.get("overwrite", False))

    rel_raw = raw_name.strip().replace("\\", "/")
    if rel_raw.lower().endswith(".markdown"):
        rel_raw = rel_raw[:-9] + ".md"
    if not rel_raw.lower().endswith(".md"):
        raise _HttpError(400, "仅支持导入 .md 或 .markdown 文件")

    target = _resolve_inside(ctx.root, rel_raw)
    existed = target.exists()
    rel = _rel(ctx.root, target)
    if existed and not overwrite:
        raise _HttpError(409, f"文章已存在: {rel}（请重命名或确认覆盖）")

    title = _extract_md_title(content, target.stem)
    final_text = _ensure_frontmatter(content, title)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if existed:
            backup_article(target)
        atomic_write_bytes(target, final_text.encode("utf-8"))
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    return {"ok": True, "article": rel, "created": not existed}


def _action_article_apply(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/article/apply {confirm:true, article, source, scope?, selected?, hunks?, base_sha256?}（A3.1 扩展）。

    把 AI 产物应用到原文正文：source=annotated（按批注改写稿）/ quality_fix（质量环修复稿）/
    editorial（编审行级补丁，仅 scope=hunks）。scope=all（缺省）整篇替换；scope=selection 只换与
    选段相交的改动块（仅 quality_fix）；scope=hunks 按 0-based 半开区间 [old_start, old_end)
    逐块精确应用并校验 base_sha256 乐观锁（不匹配恒返 409 Conflict）。正文经 annotations._save_body
    落盘：应用前当前版自动入版本池 + frontmatter 字节不动 + 原子写。
    """
    article_rel = _require_str(data, "article")
    scope = data.get("scope", "all")
    if not isinstance(scope, str) or scope not in article_apply.SCOPES:
        raise _HttpError(400, f"scope 必须是 {'|'.join(article_apply.SCOPES)} 之一: {scope!r}")
    source = data.get("source")
    allowed_sources = article_apply.HUNK_SOURCES if scope == "hunks" else tuple(article_apply.SOURCE_SUFFIXES)
    if not isinstance(source, str) or source not in allowed_sources:
        raise _HttpError(400, f"source 必须是 {'/'.join(allowed_sources)} 之一: {source!r}")
    if scope == "selection" and source != "quality_fix":
        raise _HttpError(400, article_apply.SELECTION_ONLY_HINT)
    selected = data.get("selected")
    if selected is not None and not isinstance(selected, str):
        raise _HttpError(400, "selected 必须是字符串（选中的原文片段，可省略）")
    selected = (selected or "").strip()
    if scope == "selection" and not selected:
        raise _HttpError(400, "scope=selection 时缺少必填字段 selected（选中的原文片段）")
    hunks = data.get("hunks")
    base_sha256 = data.get("base_sha256")
    article_path = _resolve_file(ctx.root, article_rel)
    try:
        new_body, applied = article_apply.new_body(
            article_path,
            source=source,
            scope=scope,
            selected=selected or None,
            hunks=hunks,
            base_sha256=base_sha256,
        )
    except FileNotFoundError:
        product = article_apply.product_path(article_path, source)
        how = "按批注改写" if source == "annotated" else "质量环"
        raise _HttpError(404, f"产物不存在: {product.name}（先运行一次{how}生成）") from None
    except article_apply.ConflictError as err:
        raise _HttpError(409, str(err)) from None
    except ValueError as err:
        raise _HttpError(400, str(err)) from None
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    try:
        backup = _save_body(article_path, new_body)
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    # Wave B-2 BUG-B2-1②：回传落盘后的正文与乐观锁摘要（原字段全保留，纯追加）。
    # 前端据此更新 CM6/CM5/textarea 正文并把 activeBaseSha 推到新值——否则一次
    # 应用后前端仍持有旧正文与旧摘要，下一次「应用建议」必撞 409。
    return {
        "ok": True,
        "backup": backup.name,
        "applied": applied,
        "body": new_body,
        "body_sha256": article_apply.body_sha256(new_body),
    }


def _action_annotation_add(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/annotations/add {path, line_start, line_end?, comment}：追加批注。

    路径用 /add 而非与 GET 同名：server 分派先查 GET 路由表，同名 POST 会
    先撞上 405（方法不符），动作分支不可达。sidecar <stem>.annotations.json
    追加一条；id 服务端生成（8 位 hex 短 id），created 用任务层同一时间源。
    line_end 缺省 = line_start（单行批注）。
    """
    rel = _require_str(data, "path")
    comment = data.get("comment")
    if not isinstance(comment, str) or not comment.strip():
        raise _HttpError(400, "缺少必填字段 comment（批注内容）")
    start = data.get("line_start")
    end = data.get("line_end", start)
    for name, value in (("line_start", start), ("line_end", end)):
        # bool 是 int 子类，True 会被当行号 1 —— 一并排除
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise _HttpError(400, f"{name} 必须是 ≥1 的整数（正文行号）")
    path = _resolve_file(ctx.root, rel)
    item = {
        "id": secrets.token_hex(4),
        "line_start": start,
        "line_end": end,
        "comment": comment.strip(),
        "created": now_iso(),
    }
    try:
        # 锁内读改写（并发 add 交错会把 sidecar 写坏，复核实证）；坏 sidecar
        # → err 拒绝覆写（防空表整表覆写清空既有批注）
        _, err = _mutate_annotations(path, lambda items: items.append(item))
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    if err is not None:
        return err
    return {"ok": True, "annotation": item}


def _action_annotation_delete(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/annotations/delete {path, id, confirm:true}：按 id 删批注。

    id 不存在 → {ok:false} 可读错误（不静默成功）。承载形态为主 agent 裁决：
    server 方法表仅 GET/POST（§15.3），删除动作与其它动作同走 POST 管线。
    """
    rel = _require_str(data, "path")
    anno_id = _require_str(data, "id")
    path = _resolve_file(ctx.root, rel)
    removed = {"n": 0}

    def _drop(items: list[dict[str, Any]]) -> None:
        before = len(items)
        items[:] = [item for item in items if str(item.get("id")) != anno_id]
        removed["n"] = before - len(items)

    try:
        _, err = _mutate_annotations(path, _drop)  # 锁内读改写（同 add 的并发纪律）
    except OSError as exc:
        return _error_payload(exc, ctx.root)
    if err is not None:
        return err
    if removed["n"] == 0:
        return _error_payload(ValueError(f"批注不存在: {anno_id}"), ctx.root)
    return {"ok": True, "deleted": anno_id}


def _action_annotate_rewrite(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/action/annotate_rewrite {article, confirm:true, annotation_ids?, overwrite?}。

    提交期同步校验（快、本地）：路径解析/批注非空/AI 已配置——不满足即
    {ok:false} 可读错误，不建 job。AI 调用是长动作进 job（执行体
    annotate_service.annotate_rewrite）：批注列表+正文 → 逐条回应的修改稿，
    产出 <stem>.annotated.md 预览文件（frontmatter 沿袭原文，绝不在原文上
    落笔）；job result 记 {output, annotations_used}。

    Wave B-2 B2-S1（§3.4.1）新增可选字段：`annotation_ids?: string[]` 只按
    选中批注改写（「仅按此条改写」）；`overwrite?: boolean`（缺省 false）
    允许覆盖既有预览件。类型错 400；ids 过滤后为空 200 {ok:false} 可读。
    """
    from .actions import _submit  # 延迟导入（actions 顶部导入本模块，避免成环）

    article_rel = _require_str(data, "article")
    article_path = _resolve_file(ctx.root, article_rel)
    raw_ids = data.get("annotation_ids")
    annotation_ids: list[str] | None = None
    if raw_ids is not None:
        if not isinstance(raw_ids, list) or not all(
            isinstance(x, str) and x.strip() for x in raw_ids
        ):
            raise _HttpError(400, "annotation_ids 必须是非空字符串数组（选填）")
        annotation_ids = [x.strip() for x in raw_ids]
        if not annotation_ids:
            raise _HttpError(400, "annotation_ids 不能为空数组（不给=按全部批注改写）")
    overwrite = data.get("overwrite")
    if overwrite is not None and not isinstance(overwrite, bool):
        raise _HttpError(400, "overwrite 必须是布尔值（选填，缺省 false）")
    # 严格读：坏 sidecar 报「文件损坏」而非误导性的「没有批注」（同根缺陷）
    annotations, ann_err = _read_annotations(article_path)
    if ann_err is not None:
        return {"ok": False, "error": ann_err}
    if not annotations:
        return _error_payload(ValueError("没有批注可应用：先在编辑 tab 添加批注"), ctx.root)
    if annotation_ids is not None:
        wanted = set(annotation_ids)
        if not any(str(item.get("id")) in wanted for item in annotations):
            return _error_payload(ValueError("指定的批注不存在或已删除"), ctx.root)
    if not ai.ai_configured("annotate_rewrite"):  # 文案与 ai.rewrite 同款（引导 musespiral ai config）
        return _error_payload(
            ai.AIError(
                "AI 未配置。请先运行: musespiral ai config --profile <名> --base-url <URL> --api-key <KEY> --model <MODEL>"
            ),
            ctx.root,
        )

    def _body(_job_id: str) -> dict[str, Any]:
        out = annotate_service.annotate_rewrite(
            article_path,
            annotations,
            annotation_ids=annotation_ids,
            overwrite=bool(overwrite),
        )
        used = len(annotations)
        if annotation_ids is not None:
            used = len([a for a in annotations if str(a.get("id")) in set(annotation_ids)])
        return {"output": _rel(ctx.root, out), "annotations_used": used}

    params: dict[str, Any] = {"article": article_rel}
    if annotation_ids is not None:
        params["annotation_ids"] = annotation_ids
    if overwrite is not None:
        params["overwrite"] = bool(overwrite)
    return _submit(ctx, "annotate_rewrite", params, _body)
