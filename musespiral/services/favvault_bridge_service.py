"""FavVault-Nexus 显式文章反哺服务（v1.4 Wave 1 / F1，≤ 180L）。

安全与业务不变量：
- 仅接受位于工作区根（root）内且存在的 .md 常规文件，拒绝路径穿越与敏感雷达归档；
- 仅摘取文章 frontmatter（title/digest/tags）与正文前 1,200 字符，不整篇倾倒；
- 通过 FavVaultNexusClient.push_ingest_candidate 推送，内部硬编码 producer="musespiral"；
- 宕机/超时按灰灯降级返回 {"ok": False, "status": "down", ...}，不抛 500。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import frontmatter

from ..infra.sources import favvault_nexus
from . import radar_bridge_service, sources_service

MAX_PUSH_BODY_CHARS = 1200


def _resolve_nexus_base(source_id: str | None = None) -> tuple[str | None, str | None]:
    """解析目标 FavVault-Nexus 地址 → (base_url_or_None, resolved_source_id_or_None)。"""
    if source_id is not None and source_id.strip():
        sid = source_id.strip()
        src = sources_service.get_source(sid)
        if src is None:
            raise ValueError(f"源不存在: {sid!r}")
        if src.get("type") != "favvault_nexus":
            raise ValueError(f"源 {sid!r} 不是 favvault_nexus 类型（实际: {src.get('type')!r}）")
        raw = (src.get("config") or {}).get("base")
        base = str(raw).strip() if isinstance(raw, str) and raw.strip() else None
        return base, sid
    for src in sources_service.list_sources():
        if src.get("type") == "favvault_nexus" and src.get("enabled") is True:
            raw = (src.get("config") or {}).get("base")
            base = str(raw).strip() if isinstance(raw, str) and raw.strip() else None
            return base, str(src["id"])
    return None, None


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


def push_article_to_favvault(
    root: Path,
    resolved_article: Path,
    *,
    article_rel: str,
    source_id: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """显式将单篇已校验文章摘要反哺至 FavVault-Nexus（producer='musespiral'）。"""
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

    title, body, merged_tags = _extract_article_payload(art_res, extra_tags=tags)
    base, resolved_sid = _resolve_nexus_base(source_id)
    client = favvault_nexus.FavVaultNexusClient(base_url=base)
    res = client.push_ingest_candidate(title=title, body=body, tags=merged_tags)
    if favvault_nexus.is_down(res):
        if resolved_sid:
            sources_service.mark_health(resolved_sid, "down")
        return {
            "ok": False,
            "status": "down",
            "error": str(res.get("error") or "FavVault-Nexus 未响应"),
            "article_path": article_rel,
            "source_id": resolved_sid,
            "base_url": client.base_url,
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
        "base_url": client.base_url,
        "nexus": res,
    }
