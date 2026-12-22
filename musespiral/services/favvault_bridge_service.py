"""显式文章反哺服务（v1.4 F1 → v1.5 泛化为通用 push 能力连接器编排，≤ 160L）。

安全与业务不变量：
- 仅接受位于工作区根（root）内且存在的 .md 常规文件，拒绝路径穿越与敏感归档；
- 仅摘取文章 frontmatter（title/digest/tags）与正文前 1,200 字符，不整篇倾倒；
- 通过 ConnectorRegistry 解析具备 "push" 能力的连接器推送，强制注入 producer="musespiral"；
- 宕机/超时按灰灯降级返回 {"ok": False, "status": "down", ...}，不抛 500。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import frontmatter

from ..infra.connectors.registry import get_connector_registry
from . import radar_bridge_service, sources_service

MAX_PUSH_BODY_CHARS = 1200


def _validate_article_file(root: Path, resolved_article: Path, article_rel: str) -> Path:
    root_res = root.resolve()
    art_res = resolved_article.resolve()
    try:
        art_res.relative_to(root_res)
    except ValueError:
        raise ValueError(f"文章路径越出工作区边界: {article_rel!r}") from None
    if not art_res.is_file():
        raise ValueError(f"文章文件不存在: {article_rel!r}")
    if art_res.suffix.lower() != ".md":
        raise ValueError(f"仅支持反哺 .md Markdown 文章: {article_rel!r}")
    if radar_bridge_service.is_sensitive_radar_path(art_res) or radar_bridge_service.is_sensitive_radar_path(
        Path(article_rel)
    ):
        raise ValueError("禁止反哺敏感归档文件")
    return art_res


def _extract_article_payload(path: Path, extra_tags: list[str] | None = None) -> tuple[str, str, list[str]]:
    """读取文章 frontmatter + 正文前 1,200 字作为反哺载荷。"""
    text = path.read_text(encoding="utf-8", errors="replace")
    post = frontmatter.loads(text)
    meta = post.metadata if isinstance(post.metadata, dict) else {}
    body = post.content or ""
    title = str(meta.get("title") or "").strip() or path.stem
    digest = str(meta.get("digest") or meta.get("summary") or "").strip()
    body_excerpt = body.strip()[:MAX_PUSH_BODY_CHARS]
    if digest and digest not in body_excerpt:
        combined = f"{digest}\n\n{body_excerpt}".strip()[:MAX_PUSH_BODY_CHARS]
    else:
        combined = body_excerpt or digest or title

    tags: list[str] = []
    raw_tags = meta.get("tags")
    if isinstance(raw_tags, list):
        tags.extend(str(t).strip() for t in raw_tags if str(t).strip())
    elif isinstance(raw_tags, str) and raw_tags.strip():
        tags.extend(t.strip() for t in raw_tags.split(",") if t.strip())
    if extra_tags:
        for t in extra_tags:
            s = str(t).strip()
            if s and s not in tags:
                tags.append(s)
    return title, combined, tags


def _resolve_push_source(source_id: str | None, *, allow_default_favvault: bool) -> tuple[dict[str, Any], Any, str | None]:
    reg = get_connector_registry()
    if source_id is not None and source_id.strip():
        sid = source_id.strip()
        src = sources_service.get_source(sid)
        if src is None:
            raise ValueError(f"源不存在: {sid!r}")
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is None or "push" not in conn.spec.capabilities:
            raise ValueError(f"源 {sid!r}（type={src.get('type')!r}）不支持 push 反哺能力")
        return src, conn, sid

    for src in sources_service.list_sources():
        if src.get("enabled") is not True:
            continue
        conn = reg.resolve(str(src.get("type") or ""))
        if conn is not None and "push" in conn.spec.capabilities:
            return src, conn, str(src["id"])

    if allow_default_favvault:
        conn = reg.resolve("favvault_nexus")
        assert conn is not None
        return {"id": "", "type": "favvault_nexus", "config": {}}, conn, None
    raise ValueError("未找到支持 push 反哺能力的启用信息源，请先在 #sources 注册或指定 source_id")


def push_article_to_source(
    root: Path,
    resolved_article: Path,
    *,
    article_rel: str,
    source_id: str | None = None,
    tags: list[str] | None = None,
    allow_default_favvault: bool = False,
) -> dict[str, Any]:
    """显式将单篇已校验文章摘要反哺至任意具备 push 能力的连接器（producer='musespiral'）。"""
    art_res = _validate_article_file(root, resolved_article, article_rel)
    title, body, merged_tags = _extract_article_payload(art_res, extra_tags=tags)
    src, connector, resolved_sid = _resolve_push_source(
        source_id, allow_default_favvault=allow_default_favvault
    )
    reg = get_connector_registry()
    ctx = reg.build_context(connector)
    pushed = connector.push(
        src,
        {"title": title, "body": body, "tags": merged_tags, "source_path": article_rel},
        ctx,
    )
    res = pushed.get("response") or {}
    base_url = str(pushed.get("base_url") or "")
    if pushed.get("down"):
        if resolved_sid:
            sources_service.mark_health(resolved_sid, "down")
        return {
            "ok": False,
            "status": "down",
            "error": str(res.get("error") or "目标知识总线未响应"),
            "article_path": article_rel,
            "source_id": resolved_sid,
            "base_url": base_url,
        }
    if resolved_sid:
        sources_service.mark_health(resolved_sid, "ok")
    return {
        "ok": True,
        "status": "ok",
        "article_path": article_rel,
        "title": title,
        "tags": merged_tags,
        "producer": "musespiral",
        "source_id": resolved_sid,
        "base_url": base_url,
        "nexus": res,
    }


def push_article_to_favvault(
    root: Path,
    resolved_article: Path,
    *,
    article_rel: str,
    source_id: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """向后兼容别名（v1.4 `/api/sources/favvault/push` 薄代理至通用 push_article_to_source）。"""
    return push_article_to_source(
        root,
        resolved_article,
        article_rel=article_rel,
        source_id=source_id,
        tags=tags,
        allow_default_favvault=True,
    )
