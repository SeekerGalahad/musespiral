"""通用简报目录 & 资讯雷达 → musespiral 素材池与半自动草稿编排服务（L3 Service）。

红线：
  1. 敏感域绝对隔离：任何命中基线防敏或符号链接逃逸的路径硬拒绝抛出 ValueError；
  2. 多源解析序：显式 source_id → 首个启用 brief 源 → MUSESPIRAL_BRIEF_DIR → MUSESPIRAL_RADAR_DIR → docs/资讯雷达；
  3. 幂等入池：复用 `materials_service.add_material` 内容寻址去重，重复导入零追加；
  4. 草稿门控：`draft_from_radar()` 仅生成 `status: draft` 文章初稿，永不自动发布。
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.digest_engine import (
    DEFAULT_TIERS,
    RADAR_SOURCE_ID,
    VALID_TIERS,
    filter_digest_items,
    is_sensitive_digest_path,
    is_sensitive_digest_path as is_sensitive_radar_path,
    parse_digest_markdown,
)
from ..core.materials import model as mat_model
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso as _now_iso
from . import feedback_loop_service, materials_service, style_dna_service
from .brief_resolver import (
    BriefTarget,
    default_radar_dir,
    default_radar_profile as _default_radar_profile,
    list_brief_sources,
    list_radar_dates,
    resolve_brief_target,
    resolve_radar_file,
    validate_brief_source_id,
)

_SLUG_BAD_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff_-]+")
_DRAFT_WRITE_LOCK = threading.RLock()


def _normalize_tiers(tiers: Sequence[str] | None) -> tuple[str, ...]:
    if not tiers:
        return DEFAULT_TIERS
    out: list[str] = []
    for raw in tiers:
        t = str(raw).strip()
        if not t:
            continue
        if t not in VALID_TIERS:
            raise ValueError(f"不支持的雷达层级: {t!r}（可选: {', '.join(VALID_TIERS)}）")
        if t not in out:
            out.append(t)
    return tuple(out) or DEFAULT_TIERS


def _build_material_row(
    item: dict[str, Any],
    *,
    source_id: str = RADAR_SOURCE_ID,
    extra_tags: Sequence[str] = (),
    fetched_at: str,
) -> dict[str, Any]:
    tier = str(item.get("tier") or "S")
    date = str(item.get("date") or "")
    category = str(item.get("category") or "").strip()
    tags: list[str] = ["radar", f"radar:{tier}"]
    if date:
        tags.append(date)
    if category:
        tags.append(category)
    for t in extra_tags:
        s = str(t).strip()
        if s and s not in tags:
            tags.append(s)

    title = str(item.get("title") or "").strip()
    summary = str(item.get("summary") or "").strip()
    url = str(item.get("url") or "").strip()
    body_lines = [f"# {title}"]
    if summary:
        body_lines.extend(["", summary])
    if url:
        body_lines.extend(["", f"来源链接：{url}"])

    payload: dict[str, Any] = {
        "text": "\n".join(body_lines).strip(),
        "meta": {
            "radar_tier": tier,
            "radar_date": date,
            "radar_source": str(item.get("source") or source_id),
            "radar_category": category,
            "license_note": "local digest dir",
        },
    }
    if url:
        payload["url"] = url
    if item.get("evidence_links"):
        payload["meta"]["evidence_links"] = item["evidence_links"]

    return mat_model.make_material(
        mtype="radar_signal",
        source_id=source_id,
        uri=str(item["uri"]),
        title=title,
        license="UNKNOWN",
        payload=payload,
        triage={
            "read": False,
            "starred": tier == "synthesis",
            "enabled": True,
            "tags": tags,
            "verified": False,
            "confidence": None,
        },
        fetched_at=fetched_at,
    )


def _load_parsed_brief(
    path_or_dir: str | Path | None,
    *,
    date: str | None,
    source_id: str | None,
) -> tuple[Path, dict[str, Any], str, str]:
    if path_or_dir is not None:
        prof = _default_radar_profile()
        radar_file = resolve_radar_file(path_or_dir, date=date, profile=prof)
        sid, slabel = RADAR_SOURCE_ID, "资讯雷达"
    else:
        bt = resolve_brief_target(source_id)
        prof, sid, slabel = bt.profile, bt.source_id, bt.source_label
        radar_file = resolve_radar_file(bt.base_dir, date=date, profile=prof)
    raw_text = radar_file.read_text(encoding="utf-8")
    parsed = parse_digest_markdown(raw_text, source_name=radar_file.name, source_id=sid, profile=prof)
    return radar_file, parsed, sid, slabel


def preview_radar_digest(
    path_or_dir: str | Path | None = None,
    *,
    date: str | None = None,
    tiers: Sequence[str] | None = None,
    limit: int = 15,
    source_id: str | None = None,
) -> dict[str, Any]:
    """只读预览简报日报的候选条目与去重状态（零落盘）。"""
    tier_tuple = _normalize_tiers(tiers)
    radar_file, parsed, sid, slabel = _load_parsed_brief(path_or_dir, date=date, source_id=source_id)
    selected = filter_digest_items(
        parsed["items"], tiers=tier_tuple, limit=limit, parser_used=str(parsed.get("parser_used") or "tiered_cn")
    )

    preview_items: list[dict[str, Any]] = []
    already_count = 0
    for item in selected:
        mid = mat_model.make_material_id(sid, "radar_signal", str(item["uri"]))
        exists = materials_service.get_material(mid) is not None
        if exists:
            already_count += 1
        preview_items.append(
            {
                "material_id": mid,
                "tier": item["tier"],
                "title": item["title"],
                "url": item.get("url") or "",
                "source": item.get("source") or "",
                "category": item.get("category") or "",
                "summary": item.get("summary") or "",
                "uri": item["uri"],
                "already_imported": exists,
            }
        )

    return {
        "ok": True,
        "source_file": radar_file.name,
        "source_id": sid,
        "source_label": slabel,
        "date": parsed["date"],
        "tiers": list(tier_tuple),
        "total_parsed": len(parsed["items"]),
        "selected": len(preview_items),
        "already_imported": already_count,
        "would_import": len(preview_items) - already_count,
        "items": preview_items,
    }


def import_radar_digest(
    path_or_dir: str | Path | None = None,
    *,
    date: str | None = None,
    tiers: Sequence[str] | None = None,
    limit: int = 15,
    dry_run: bool = False,
    tags: Sequence[str] | None = None,
    only_uris: Sequence[str] | None = None,
    source_id: str | None = None,
) -> dict[str, Any]:
    """将简报日报的合规条目幂等导入 musespiral 素材池。"""
    tier_tuple = _normalize_tiers(tiers)
    extra_tags = tuple(str(t).strip() for t in (tags or ()) if str(t).strip())
    uri_filter = {str(u).strip() for u in (only_uris or ()) if str(u).strip()}
    radar_file, parsed, sid, slabel = _load_parsed_brief(path_or_dir, date=date, source_id=source_id)
    selected = filter_digest_items(
        parsed["items"], tiers=tier_tuple, limit=limit, parser_used=str(parsed.get("parser_used") or "tiered_cn")
    )
    if uri_filter:
        selected = [it for it in selected if str(it.get("uri") or "") in uri_filter]

    fetched_at = _now_iso()
    imported = 0
    skipped_dup = 0
    material_ids: list[str] = []
    out_items: list[dict[str, Any]] = []

    for item in selected:
        row = _build_material_row(item, source_id=sid, extra_tags=extra_tags, fetched_at=fetched_at)
        mid = row["id"]
        if materials_service.get_material(mid) is not None:
            skipped_dup += 1
            material_ids.append(mid)
            out_items.append(
                {
                    "material_id": mid,
                    "tier": item["tier"],
                    "title": item["title"],
                    "uri": str(item.get("uri") or ""),
                    "status": "skipped_dup",
                }
            )
            continue
        if not dry_run:
            materials_service.add_material(row)
        imported += 1
        material_ids.append(mid)
        out_items.append(
            {
                "material_id": mid,
                "tier": item["tier"],
                "title": item["title"],
                "uri": str(item.get("uri") or ""),
                "status": "would_import" if dry_run else "imported",
            }
        )

    return {
        "ok": True,
        "source_file": radar_file.name,
        "source_id": sid,
        "source_label": slabel,
        "date": parsed["date"],
        "tiers": list(tier_tuple),
        "dry_run": dry_run,
        "parsed": len(selected),
        "imported": imported,
        "skipped_dup": skipped_dup,
        "material_ids": material_ids,
        "items": out_items,
    }


def _safe_slug(title: str, fallback: str) -> str:
    cleaned = _SLUG_BAD_RE.sub("-", title.strip()).strip("-")
    return (cleaned[:36].strip("-") or fallback) if cleaned else fallback


def draft_from_radar(
    root: str | Path,
    *,
    path_or_dir: str | Path | None = None,
    date: str | None = None,
    tiers: Sequence[str] | None = None,
    topic_index: int = 0,
    uri: str | None = None,
    style_dna_id: str | None = None,
    use_ai: bool = False,
    chat_fn: Callable[..., str] | None = None,
    source_id: str | None = None,
) -> dict[str, Any]:
    """串联简报导入 → Style DNA + 历史反馈约束 → 生成 `status: draft` 初稿。"""
    target_uri = str(uri or "").strip()
    imp = import_radar_digest(
        path_or_dir,
        date=date,
        tiers=tiers,
        limit=max(50 if target_uri else 15, topic_index + 1),
        dry_run=False,
        only_uris=(target_uri,) if target_uri else None,
        source_id=source_id,
    )
    if not imp["items"]:
        if target_uri:
            raise ValueError(f"简报日报内未找到指定条目 uri: {target_uri}")
        raise ValueError("简报日报内没有可起稿的合规条目")
    if target_uri:
        chosen = imp["items"][0]
    else:
        if topic_index < 0 or topic_index >= len(imp["items"]):
            raise ValueError(f"topic_index 越界: {topic_index}（可用 0–{len(imp['items']) - 1}）")
        chosen = imp["items"][topic_index]
    mat = materials_service.get_material(chosen["material_id"])
    if mat is None:
        raise ValueError(f"已导入素材读取失败: {chosen['material_id']}")

    dna_list = style_dna_service.list_style_dna()
    resolved_dna: dict[str, Any] | None = None
    if style_dna_id:
        resolved_dna = next((d for d in dna_list.get("items") or [] if isinstance(d, dict) and d.get("id") == style_dna_id), None)
        if resolved_dna is None:
            raise ValueError(f"未找到指定 Style DNA: {style_dna_id!r}")
    else:
        default_id = dna_list.get("default_id")
        resolved_dna = next((d for d in dna_list.get("items") or [] if isinstance(d, dict) and d.get("id") == default_id), None)

    constraints = (feedback_loop_service.list_constraints(enabled_only=True).get("items") or [])
    applied_constraint_ids = [str(c.get("id")) for c in constraints if isinstance(c, dict) and c.get("id")]

    title = str(chosen["title"]).strip()
    radar_date = str(imp.get("date") or "undated")
    mat_body = str((mat.get("payload") or {}).get("text") or "").strip()
    if mat_body.startswith("# "):
        first_line, _, rest = mat_body.partition("\n")
        if first_line[2:].strip() == title:
            mat_body = rest.lstrip("\n").strip()

    body = ""
    used_ai = False
    if use_ai:
        constraint_lines = "\n".join(
            f"- {c.get('rule_text') or c.get('rule') or ''}"
            for c in constraints[:8]
            if isinstance(c, dict) and (c.get("rule_text") or c.get("rule"))
        )
        dna_lines: list[str] = []
        if isinstance(resolved_dna, dict):
            for k, lbl in (("name", "风格档案"), ("tone", "语气基调"), ("description", "风格说明")):
                if resolved_dna.get(k):
                    dna_lines.append(f"- {lbl}：{resolved_dna[k]}")
            for rule in (resolved_dna.get("rhetoric_rules") or resolved_dna.get("rules") or [])[:6]:
                if str(rule).strip():
                    dna_lines.append(f"- 风格规则：{str(rule).strip()}")
        prompt = (
            f"请基于以下简报素材撰写一篇中文技术专栏初稿（Markdown 正文，不含 frontmatter，以 `# {title}` 开头）。\n"
            f"主题：{title}\n\n素材内容：\n{mat_body or title}\n"
        )
        if dna_lines:
            prompt += "\n风格基因要求：\n" + "\n".join(dna_lines) + "\n"
        if constraint_lines:
            prompt += f"\n必须遵守的读者反馈写作约束：\n{constraint_lines}\n"
        if chat_fn is not None:
            body = str(chat_fn(prompt) or "").strip()
        elif ai_configured("compose"):
            try:
                res = chat_policed([{"role": "user", "content": prompt}], task="compose", cache=False, timeout=90)
            except AIError as exc:
                raise ValueError(f"简报 AI 起稿调用失败: {exc}") from None
            body = str(res.get("text") or "").strip()
        else:
            raise ValueError("use_ai=true 但尚未配置可用的 AI 模型档案，请先在设置页配置或改用 use_ai=false")
        if not body:
            raise ValueError("简报 AI 起稿返回空正文")
        used_ai = True

    if not body:
        lines = [
            f"# {title}", "", "> 本稿由简报半自动飞轮生成，当前为 `draft` 态，请人工审阅后定稿。", "",
            "## 核心信号与背景", "", mat_body or title, "", "## 深度拆解与实践建议", "",
            "- 结合实际业务场景评估落地成本与收益。", "- 补充实测数据或对照案例以强化论证。",
        ]
        if constraints:
            lines.extend(["", "## 本次生效的读者反馈约束清单", ""])
            for c in constraints[:8]:
                rv = (c.get("rule_text") or c.get("rule") or "") if isinstance(c, dict) else ""
                if rv:
                    lines.append(f"- [ ] {rv}")
        body = "\n".join(lines).strip()

    fm_lines = [
        "---",
        f'title: "{title.replace(chr(34), chr(39))}"',
        "status: draft",
        f'source_radar_date: "{radar_date}"',
        f'source_material_ids: ["{chosen["material_id"]}"]',
    ]
    if resolved_dna and resolved_dna.get("id"):
        fm_lines.append(f'style_dna_id: "{resolved_dna["id"]}"')
    if applied_constraint_ids:
        quoted_cids = ", ".join(f'"{cid}"' for cid in applied_constraint_ids)
        fm_lines.append(f"applied_constraint_ids: [{quoted_cids}]")
    fm_lines.append("---")

    full_md = "\n".join(fm_lines) + "\n\n" + body + "\n"
    root_path = Path(root).expanduser().resolve()
    drafts_dir = root_path / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    slug = _safe_slug(title, chosen["material_id"])
    with _DRAFT_WRITE_LOCK:
        out_file = drafts_dir / f"radar-{radar_date}-{slug}.md"
        suffix = 2
        while out_file.exists():
            out_file = drafts_dir / f"radar-{radar_date}-{slug}-{suffix}.md"
            suffix += 1
        atomic_write_bytes(out_file, full_md.encode("utf-8"))

    return {
        "ok": True,
        "article_path": out_file.relative_to(root_path).as_posix(),
        "status": "draft",
        "mode": "ai" if used_ai else "deterministic",
        "used_ai": used_ai,
        "title": title,
        "source_radar_date": radar_date,
        "source_material_id": chosen["material_id"],
        "style_dna_id": resolved_dna.get("id") if resolved_dna else None,
        "applied_constraint_ids": applied_constraint_ids,
    }


__all__ = [
    "default_radar_dir",
    "draft_from_radar",
    "import_radar_digest",
    "list_brief_sources",
    "list_radar_dates",
    "preview_radar_digest",
    "resolve_brief_target",
    "resolve_radar_file",
]
