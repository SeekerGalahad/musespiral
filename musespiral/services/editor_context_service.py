"""文章语境服务（Wave B-2 B2-S1，L3）：AI 语境装配 / 实时 Slop / 素材绑定写入。

正典：《musespiral-WaveB2-专栏与深度长文工作台-详细设计-2026-12-07》§3.3.1。
公开面：`load_article_ai_context`（voice_persona + ≤1500 字绑定素材块，单条素材
缺失静默跳过）/ `slop_check_buffer`（零 LLM、零写盘：5 维得分 + 行级命中 + 违禁词）
/ `bind_article_sources`（去重合并 frontmatter.sources，正文零改动，写前版本池留档）。

分层：只 import core（L2）+ services 同层 + infra（L1）；HTTP 形状在
studio/quality_actions.py。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Sequence

import frontmatter

from ..core.article import _fm_close_index
from ..core.article_sources import (
    MAX_BUNDLE_CONTEXT_CHARS,
    MAX_EXCERPT_CHARS,
    SourceBinding,
    format_bundle_context,
    merge_frontmatter_sources,
    normalize_source_binding,
)
from ..core.quality.banned_words import load_words, scan as scan_banned
from ..core.quality.slop import score_slop
from ..core.style.voice import load_voice_profile_from_home, resolve_persona
from ..infra.storage.filesystem import backup_article
from . import material_body, materials_service

SLOP_CONTENT_MAX_CHARS = 200_000

# score_slop 的 dimensions 键 → 对外编号 / 中文标签 / 权重上限
_DIMENSIONS = (
    ("blacklist", "D1", "黑名单词密度", 35.0),
    ("low_burstiness", "D2", "句长单调度", 25.0),
    ("parallel_list", "D3", "排比与模板列表", 15.0),
    ("ai_ending", "D4", "AI 总结腔", 15.0),
    ("filler", "D5", "空洞填充与标点", 10.0),
)
_TERM_FALLBACK = {"low_burstiness": "句长趋同", "parallel_list": "排比模板", "ai_ending": "总结腔"}
_BL_TERM_RE = re.compile(r"命中黑名单词「(.+?)」（分类: (\S+?)）")
_FILLER_TERM_RE = re.compile(r"空洞过渡词「(.+?)」")


def _excerpt_of(material: dict[str, Any]) -> str:
    """素材正文 → 单行摘录 ≤180 字；无可摘正文（link/radar_signal 等）→ 空串。"""
    try:
        return " ".join(material_body.material_text(material).split())[:MAX_EXCERPT_CHARS]
    except (ValueError, OSError):
        return ""


def _binding_from_raw(raw: Any) -> SourceBinding | None:
    """单条 frontmatter 条目 → SourceBinding（标题/摘录缺失时回素材库补全）。"""
    if isinstance(raw, str):
        raw = {"id": raw.strip()}
    if not isinstance(raw, dict):
        return None
    enriched = dict(raw)
    mat_id = str(raw.get("material_id") or raw.get("id") or "").strip()
    try:
        material = materials_service.get_material(mat_id) if mat_id else None
    except (ValueError, OSError):
        material = None
    if material is not None:
        origin = material.get("origin") if isinstance(material.get("origin"), dict) else {}
        enriched["material_id"] = str(enriched.get("material_id") or "").strip() or mat_id
        if not str(enriched.get("title") or "").strip():
            enriched["title"] = str(origin.get("title") or "").strip()
        if not str(enriched.get("excerpt") or "").strip():
            enriched["excerpt"] = _excerpt_of(material)
    try:
        return normalize_source_binding(enriched)
    except ValueError:
        return None  # 脏条目跳过，不挡整篇语境


def load_article_ai_context(
    article_path: str | Path,
    *,
    persona_override: str | None = None,
) -> dict[str, Any]:
    """读取文章的 (voice_persona, bundle_context, source_count)。"""
    post = frontmatter.load(Path(article_path))
    persona = str(persona_override or "").strip() or str(
        post.metadata.get("voice_persona") or ""
    ).strip()
    bindings = [b for b in (_binding_from_raw(r) for r in (post.metadata.get("sources") or [])) if b]
    return {
        "voice_persona": persona,
        "bundle_context": format_bundle_context(bindings, max_chars=MAX_BUNDLE_CONTEXT_CHARS),
        "source_count": len(bindings),
    }


def _hit_row(hit: Any) -> dict[str, Any]:
    """SlopHit → 对外行级命中行（term 尽量取词本身，规则类取可读标签）。"""
    term, category = _TERM_FALLBACK.get(hit.rule_id, hit.rule_id), hit.rule_id
    pattern = {"blacklist": _BL_TERM_RE, "filler": _FILLER_TERM_RE}.get(hit.rule_id)
    m = pattern.search(hit.detail) if pattern else None
    if m:
        term = m.group(1)
        category = m.group(2) if hit.rule_id == "blacklist" else "filler"
    return {"line": hit.line_start, "term": term, "category": category, "snippet": hit.snippet}


def slop_check_buffer(
    body: str,
    *,
    article_path: str | Path | None = None,
    persona: str | None = None,
) -> dict[str, Any]:
    """纯本地、零 LLM、零写盘检测正文 AI 味与违禁词。

    `article_path` 仅用于 persona 缺省时的兜底（读 frontmatter.voice_persona；
    正文本身来自请求体——可未保存，绝不读盘正文）。
    """
    if not isinstance(body, str):
        raise ValueError("content 必须是字符串")
    if persona is None and article_path is not None:
        try:
            meta = frontmatter.load(Path(article_path)).metadata
        except OSError:
            meta = {}
        persona = str(meta.get("voice_persona") or "").strip() or None
    profile, _source, _warnings = load_voice_profile_from_home()
    report = score_slop(body, profile, persona=persona)
    return {
        "ok": True,
        "score": report.score,
        "grade": report.grade,
        "threshold": report.threshold,
        "persona": resolve_persona(profile, persona).id,
        "dimensions": [
            {"id": sid, "label": label, "score": float(report.dimensions.get(key, 0)), "max": cap}
            for key, sid, label, cap in _DIMENSIONS
        ],
        "hits": [_hit_row(h) for h in report.hits],
        "banned_hits": [{"line": ln, "word": w} for w, ln in scan_banned(body, load_words())],
    }


def _split_head(text: str) -> tuple[str, str]:
    """切 (frontmatter 头含闭合行, 正文)——与 studio/annotations 同一刀法（core 界定）。"""
    lines = text.splitlines(keepends=True)
    close = _fm_close_index(lines)
    return ("", text) if close is None else ("".join(lines[: close + 1]), "".join(lines[close + 1 :]))


def _incoming_bindings(
    material_ids: Sequence[str], extra_bindings: Sequence[dict[str, Any]] | None
) -> tuple[list[SourceBinding], list[str]]:
    """素材 id 清单 + 手工条目 → (有效绑定, 无效 id)；无效不中断。"""
    incoming: list[SourceBinding] = []
    skipped: list[str] = []
    for raw_id in material_ids or []:
        mid = str(raw_id or "").strip()
        if not mid:
            continue
        material = materials_service.get_material(mid)
        if material is None:
            skipped.append(mid)
            continue
        origin = material.get("origin") if isinstance(material.get("origin"), dict) else {}
        incoming.append(
            SourceBinding(
                id=mid,
                material_id=mid,
                title=str(origin.get("title") or "").strip() or mid,
                url=str(origin.get("uri") or origin.get("url") or "").strip(),
                kind=str(material.get("type") or "material").strip() or "material",
                excerpt=_excerpt_of(material),
            )
        )
    for raw in extra_bindings or []:
        try:
            incoming.append(normalize_source_binding(raw))
        except ValueError:
            continue
    return incoming, skipped


def bind_article_sources(
    article_path: str | Path,
    material_ids: Sequence[str],
    *,
    extra_bindings: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """将素材 ID 列表（及可选手工条目）写入文章 frontmatter.sources（正文零改动）。"""
    path = Path(article_path)
    incoming, skipped = _incoming_bindings(material_ids, extra_bindings)
    if not incoming:
        if not skipped:
            raise ValueError("material_ids 为空：至少给一条有效素材 id 或手工条目")
        raise ValueError(f"素材全部无效（不存在或已删）: {', '.join(skipped)}")

    with open(path, "r", encoding="utf-8", newline="") as f:
        head, body = _split_head(f.read())
    post = frontmatter.loads(head) if head else frontmatter.Post("")
    existing = post.metadata.get("sources")
    existing_list = existing if isinstance(existing, list) else []
    merged = merge_frontmatter_sources(existing_list, incoming)
    added = len(merged) - len(existing_list)
    backup_name = ""
    if added > 0:  # 无新增 = 幂等命中：不落盘、不产生空备份
        post.metadata["sources"] = merged
        newline = "\r\n" if "\r\n" in head else "\n"
        new_head = frontmatter.dumps(post, allow_unicode=True, sort_keys=False)
        backup = backup_article(path)  # 写前版本池留档（滚动保 N 份，单一持有者）
        backup_name = backup.name
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write((new_head.replace("\n", newline) if newline != "\n" else new_head) + newline + body)
    return {
        "ok": True,
        "added": added,
        "skipped": skipped,
        "sources": [dict(item) for item in merged],
        "backup": backup_name,
    }


__all__ = [
    "SLOP_CONTENT_MAX_CHARS",
    "bind_article_sources",
    "load_article_ai_context",
    "slop_check_buffer",
]
