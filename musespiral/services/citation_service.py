"""类型化引用图谱服务层（B5，L2 Service 层，零 studio 依赖）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §3.1。

职责：
  - `resolve_article_citations(article_path)`：解析文章内全部 `[@src_id]` / `[@src_id#span]` /
    `[@vid_id#mm:ss]` 令牌，按 `frontmatter.sources` 优先 + `materials` 库回退解析标题、URL、
    摘录与视频秒数，返回供 Studio 编辑台悬浮引用卡与 MCP 消费的纯 JSON dict；
  - `build_citation_map(article_path)`：装配供 L1 `Renderer.render(article, citation_map=...)`
    使用的纯 dict 映射，保持渲染层零 I/O。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.content.citations import (
    extract_citations,
    parse_frontmatter_sources,
)
from ..core.content.parser import parse_article
from . import material_body, materials_service

_EXCERPT_MAX_CHARS = 180
_PARA_SPAN_RE = re.compile(r"^p(\d+)$", re.IGNORECASE)
# P2-1 高亮引文 span：[@mid#hl:hl_<12hex>]（span 18 字符 ≤ CITATION_RE 32）
_HL_SPAN_RE = re.compile(r"^hl:(hl_[0-9a-f]{12})$")


def _extract_excerpt(full_text: str, span: str | None) -> str:
    """按 `#pN` 提取对应段落摘录，否则取首 180 字。"""
    text = (full_text or "").strip()
    if not text:
        return ""
    if span:
        pm = _PARA_SPAN_RE.match(span.strip())
        if pm:
            idx = int(pm.group(1))
            paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
            if 1 <= idx <= len(paras):
                para = paras[idx - 1]
                return para[:_EXCERPT_MAX_CHARS]
    return text[:_EXCERPT_MAX_CHARS]


def _read_material_summary(mat: dict[str, Any], span: str | None) -> tuple[str, str, str, str]:
    """从素材记录读取 `(title, url, kind, excerpt)`。"""
    origin = mat.get("origin") if isinstance(mat.get("origin"), dict) else {}
    payload = mat.get("payload") if isinstance(mat.get("payload"), dict) else {}
    title = str(origin.get("title") or mat.get("title") or "").strip()
    url = str(origin.get("uri") or origin.get("url") or "").strip()
    kind = str(mat.get("type") or "material").strip() or "material"
    try:
        raw_text = material_body.material_text(mat)
    except material_body.MaterialTextError:
        raw_text = str(payload.get("text") or payload.get("summary") or "")
    excerpt = _extract_excerpt(raw_text, span)
    return title, url, kind, excerpt


def resolve_article_citations(article_path: str | Path) -> dict[str, Any]:
    """解析文章内全部引用令牌并返回标准 JSON 载荷（Doc 03 §3.1.2）。"""
    path = Path(article_path)
    parsed = parse_article(path)
    bound_sources = parse_frontmatter_sources(parsed.metadata)
    tokens = extract_citations(parsed.raw_body, skip_frontmatter=False)

    mat_cache: dict[str, dict[str, Any] | None] = {}

    def _get_mat(mid: str) -> dict[str, Any] | None:
        if not mid:
            return None
        if mid not in mat_cache:
            try:
                mat_cache[mid] = materials_service.get_material(mid)
            except Exception:
                mat_cache[mid] = None
        return mat_cache[mid]

    citations_out: list[dict[str, Any]] = []
    broken_count = 0

    for tok in tokens:
        binding = bound_sources.get(tok.src_id)
        mat_id = str(binding.get("material_id") or tok.src_id) if binding else tok.src_id
        mat = _get_mat(mat_id)

        resolved = False
        title = ""
        url = ""
        kind = str(binding.get("kind") or "material") if binding else "material"
        excerpt = ""

        highlight_note = ""
        matched_highlight_id: str | None = None
        if isinstance(mat, dict):
            resolved = True
            m_title, m_url, m_kind, m_excerpt = _read_material_summary(mat, tok.span)
            title = (binding.get("title") if binding else "") or m_title or mat_id
            url = (binding.get("url") if binding else "") or m_url
            if not binding or not binding.get("kind"):
                kind = m_kind
            excerpt = (binding.get("excerpt") if binding else "") or m_excerpt
            # P2-1：#hl: 高亮 span 命中时以摘录 quote 覆写 excerpt 并附 note；
            # 未命中/高亮已删回退素材默认摘录（向后兼容不破）。
            hm = _HL_SPAN_RE.match(tok.span.strip()) if isinstance(tok.span, str) else None
            if hm:
                try:
                    from .materials import highlights_service

                    hl = highlights_service.get_highlight(mat_id, hm.group(1))
                except Exception:
                    hl = None
                if isinstance(hl, dict) and hl.get("quote"):
                    excerpt = str(hl["quote"])
                    highlight_note = str(hl.get("note") or "")
                    matched_highlight_id = str(hl.get("id") or hm.group(1))
        elif binding is not None:
            # 仅在 frontmatter.sources 声明了元数据的外部/手工引用源同样视为已绑定
            title = str(binding.get("title") or binding.get("id") or tok.src_id)
            url = str(binding.get("url") or "")
            excerpt = str(binding.get("excerpt") or "")
            resolved = bool(title or url or excerpt)

        if not resolved:
            broken_count += 1

        citations_out.append(
            {
                "token": tok.token,
                "src_id": tok.src_id,
                "span": tok.span,
                "kind": kind,
                "line": tok.line,
                "col": tok.col,
                "resolved": resolved,
                "material_id": mat_id if resolved else None,
                "title": title,
                "url": url,
                "excerpt": excerpt,
                "timestamp_s": tok.timestamp_s,
                **(
                    {"highlight_note": highlight_note, "matched_highlight_id": matched_highlight_id}
                    if matched_highlight_id
                    else {}
                ),
            }
        )

    return {
        "ok": True,
        "citations": citations_out,
        "broken_count": broken_count,
    }


def build_citation_map(article_path: str | Path) -> dict[str, dict[str, Any]]:
    """为 `Renderer.render(article, citation_map=...)` 装配纯 dict 引文映射。"""
    resolved = resolve_article_citations(article_path)
    out: dict[str, dict[str, Any]] = {}
    for item in resolved["citations"]:
        if not item.get("resolved"):
            continue
        src_id = str(item["src_id"])
        if src_id not in out:
            out[src_id] = {
                "title": item.get("title") or src_id,
                "url": item.get("url") or "",
                "kind": item.get("kind") or "material",
                "material_id": item.get("material_id") or src_id,
                "excerpt": item.get("excerpt") or "",
            }
    return out


__all__ = [
    "build_citation_map",
    "resolve_article_citations",
]
