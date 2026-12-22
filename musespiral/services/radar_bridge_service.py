"""轨道 D2：knowledge-hub 资讯雷达 → musespiral 素材池与半自动草稿编排服务（L3 Service）。

红线：
  1. 敏感域绝对隔离：任何命中 `is_sensitive_radar_path()` 的文件或目录（如 `99-敏感归档.md`）
     在解析前硬拒绝抛出 ValueError，绝不读取内容、绝不入库、绝不送入任何 LLM；
  2. 只读消费 `docs/资讯雷达/`：绝不修改 `knowledge-hub` 源码或其 Markdown 产物；
  3. 幂等入池：复用 `materials_service.add_material` 与 `type="radar_signal"` 内容寻址去重，
     重复导入同一份雷达日报零追加；
  4. 草稿门控：`draft_from_radar()` 仅生成 `status: draft` 文章初稿，永不自动发布。
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.materials import model as mat_model
from ..core.radar_bridge import (
    DEFAULT_TIERS,
    RADAR_SOURCE_ID,
    VALID_TIERS,
    filter_radar_items,
    is_sensitive_radar_path,
    parse_radar_markdown,
)
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso as _now_iso
from . import feedback_loop_service, materials_service, style_dna_service

_RADAR_FILE_RE = re.compile(r"^资讯雷达-(\d{4}-\d{2}-\d{2})\.md$")
_SLUG_BAD_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff_-]+")
_DRAFT_WRITE_LOCK = threading.RLock()


def default_radar_dir() -> Path:
    """默认定位 monorepo 下的 `docs/资讯雷达`（可通过 MUSESPIRAL_RADAR_DIR 覆盖）。"""
    env_dir = os.environ.get("MUSESPIRAL_RADAR_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    # modules/musespiral/musespiral/services/radar_bridge_service.py -> parents[4] = repo root
    here = Path(__file__).resolve()
    if len(here.parents) >= 5:
        candidate = here.parents[4] / "docs" / "资讯雷达"
        if candidate.is_dir():
            return candidate
    return Path.cwd() / "docs" / "资讯雷达"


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


def resolve_radar_file(
    path_or_dir: str | Path | None = None,
    *,
    date: str | None = None,
) -> Path:
    """解析目标雷达 Markdown 文件路径，并强制执行敏感路径硬拒绝。"""
    target = Path(path_or_dir).expanduser() if path_or_dir else default_radar_dir()
    if is_sensitive_radar_path(str(target)):
        raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {target.name}")

    if target.is_file():
        resolved = target.resolve()
        if is_sensitive_radar_path(str(resolved)):
            raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {resolved.name}")
        return resolved

    if not target.is_dir():
        raise ValueError(f"资讯雷达路径不存在: {target}")

    if date:
        day = str(date).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError(f"date 须为 YYYY-MM-DD 格式: {day!r}")
        exact = target / f"资讯雷达-{day}.md"
        if not exact.is_file():
            raise ValueError(f"未找到指定日期的资讯雷达文件: {exact.name}")
        resolved = exact.resolve()
        if is_sensitive_radar_path(str(resolved)):
            raise ValueError(f"敏感归档路径已硬拒绝: {resolved.name}")
        return resolved

    candidates: list[tuple[str, Path]] = []
    for entry in sorted(target.iterdir()):
        if not entry.is_file() or is_sensitive_radar_path(str(entry)):
            continue
        m = _RADAR_FILE_RE.match(entry.name)
        if m:
            candidates.append((m.group(1), entry))
    if not candidates:
        raise ValueError(f"目录内未找到标准资讯雷达日报（资讯雷达-YYYY-MM-DD.md）: {target}")
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    chosen = candidates[0][1].resolve()
    if is_sensitive_radar_path(str(chosen)):
        raise ValueError(f"敏感归档路径已硬拒绝: {chosen.name}")
    return chosen


def list_radar_dates(
    path_or_dir: str | Path | None = None,
    *,
    limit: int = 30,
) -> dict[str, Any]:
    """列出受控资讯雷达目录内可用的历史日报日期（降序，硬过滤敏感归档）。"""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 90:
        raise ValueError("limit 须为 1–90 之间的整数")
    target = Path(path_or_dir).expanduser() if path_or_dir else default_radar_dir()
    if is_sensitive_radar_path(str(target)):
        raise ValueError(f"敏感归档路径已硬拒绝，禁止读取或导入: {target.name}")
    if not target.is_dir():
        return {
            "ok": True,
            "available": False,
            "reason": f"资讯雷达路径不存在: {target}",
            "count": 0,
            "latest": "",
            "dates": [],
        }
    rows: list[tuple[str, str]] = []
    for entry in sorted(target.iterdir()):
        if not entry.is_file() or is_sensitive_radar_path(str(entry)):
            continue
        m = _RADAR_FILE_RE.match(entry.name)
        if m:
            rows.append((m.group(1), entry.name))
    rows.sort(key=lambda pair: pair[0], reverse=True)
    sliced = rows[:limit]
    dates = [{"date": day, "source_file": fname} for day, fname in sliced]
    return {
        "ok": True,
        "available": len(dates) > 0,
        "count": len(dates),
        "latest": dates[0]["date"] if dates else "",
        "dates": dates,
    }


def _build_material_row(
    item: dict[str, Any],
    *,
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
        body_lines.append("")
        body_lines.append(summary)
    if url:
        body_lines.append("")
        body_lines.append(f"来源链接：{url}")

    payload: dict[str, Any] = {
        "text": "\n".join(body_lines).strip(),
        "meta": {
            "radar_tier": tier,
            "radar_date": date,
            "radar_source": str(item.get("source") or "info_radar"),
            "radar_category": category,
            "license_note": "knowledge-hub internal radar digest",
        },
    }
    if url:
        payload["url"] = url
    if item.get("evidence_links"):
        payload["meta"]["evidence_links"] = item["evidence_links"]

    return mat_model.make_material(
        mtype="radar_signal",
        source_id=RADAR_SOURCE_ID,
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


def preview_radar_digest(
    path_or_dir: str | Path | None = None,
    *,
    date: str | None = None,
    tiers: Sequence[str] | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """只读预览资讯雷达日报的候选条目与去重状态（零落盘）。"""
    tier_tuple = _normalize_tiers(tiers)
    radar_file = resolve_radar_file(path_or_dir, date=date)
    raw_text = radar_file.read_text(encoding="utf-8")
    parsed = parse_radar_markdown(raw_text, source_name=radar_file.name)
    selected = filter_radar_items(parsed["items"], tiers=tier_tuple, limit=limit)

    preview_items: list[dict[str, Any]] = []
    already_count = 0
    for item in selected:
        mid = mat_model.make_material_id(RADAR_SOURCE_ID, "radar_signal", str(item["uri"]))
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
) -> dict[str, Any]:
    """将资讯雷达日报的合规条目幂等导入 musespiral 素材池。"""
    tier_tuple = _normalize_tiers(tiers)
    extra_tags = tuple(str(t).strip() for t in (tags or ()) if str(t).strip())
    uri_filter = {str(u).strip() for u in (only_uris or ()) if str(u).strip()}
    radar_file = resolve_radar_file(path_or_dir, date=date)
    raw_text = radar_file.read_text(encoding="utf-8")
    parsed = parse_radar_markdown(raw_text, source_name=radar_file.name)
    selected = filter_radar_items(parsed["items"], tiers=tier_tuple, limit=limit)
    if uri_filter:
        selected = [it for it in selected if str(it.get("uri") or "") in uri_filter]

    fetched_at = _now_iso()
    imported = 0
    skipped_dup = 0
    material_ids: list[str] = []
    out_items: list[dict[str, Any]] = []

    for item in selected:
        row = _build_material_row(item, extra_tags=extra_tags, fetched_at=fetched_at)
        mid = row["id"]
        existing = materials_service.get_material(mid)
        if existing is not None:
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
    if not cleaned:
        return fallback
    return cleaned[:36].strip("-") or fallback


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
) -> dict[str, Any]:
    """串联雷达导入 → Style DNA + 历史反馈约束 → 生成 `status: draft` 初稿。"""
    target_uri = str(uri or "").strip()
    imp = import_radar_digest(
        path_or_dir,
        date=date,
        tiers=tiers,
        limit=max(50 if target_uri else 15, topic_index + 1),
        dry_run=False,
        only_uris=(target_uri,) if target_uri else None,
    )
    if not imp["items"]:
        if target_uri:
            raise ValueError(f"资讯雷达日报内未找到指定条目 uri: {target_uri}")
        raise ValueError("资讯雷达日报内没有可起稿的合规条目")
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
        for d in dna_list.get("items") or []:
            if isinstance(d, dict) and d.get("id") == style_dna_id:
                resolved_dna = d
                break
        if resolved_dna is None:
            raise ValueError(f"未找到指定 Style DNA: {style_dna_id!r}")
    else:
        default_id = dna_list.get("default_id")
        for d in dna_list.get("items") or []:
            if isinstance(d, dict) and d.get("id") == default_id:
                resolved_dna = d
                break

    constraints_res = feedback_loop_service.list_constraints(enabled_only=True)
    constraints = constraints_res.get("items") or []
    applied_constraint_ids = [
        str(c.get("id")) for c in constraints if isinstance(c, dict) and c.get("id")
    ]

    title = str(chosen["title"]).strip()
    radar_date = str(imp.get("date") or "undated")
    mat_text = str((mat.get("payload") or {}).get("text") or "").strip()

    # 剥离素材正文首行与主标题重复的 `# <title>`，防止确定性骨架与提示词重复标题
    mat_body = mat_text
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
            if resolved_dna.get("name"):
                dna_lines.append(f"- 风格档案：{resolved_dna['name']}")
            if resolved_dna.get("tone"):
                dna_lines.append(f"- 语气基调：{resolved_dna['tone']}")
            if resolved_dna.get("description"):
                dna_lines.append(f"- 风格说明：{resolved_dna['description']}")
            for rule in (resolved_dna.get("rhetoric_rules") or resolved_dna.get("rules") or [])[:6]:
                if str(rule).strip():
                    dna_lines.append(f"- 风格规则：{str(rule).strip()}")
        prompt = (
            f"请基于以下资讯雷达素材撰写一篇中文技术专栏初稿（Markdown 正文，不含 frontmatter，以 `# {title}` 开头）。\n"
            f"主题：{title}\n\n"
            f"素材内容：\n{mat_body or title}\n"
        )
        if dna_lines:
            prompt += "\n风格基因要求：\n" + "\n".join(dna_lines) + "\n"
        if constraint_lines:
            prompt += f"\n必须遵守的读者反馈写作约束：\n{constraint_lines}\n"

        if chat_fn is not None:
            body = str(chat_fn(prompt) or "").strip()
        elif ai_configured("compose"):
            try:
                res = chat_policed(
                    [{"role": "user", "content": prompt}],
                    task="compose",
                    cache=False,
                    timeout=90,
                )
            except AIError as exc:
                raise ValueError(f"资讯雷达 AI 起稿调用失败: {exc}") from None
            body = str(res.get("text") or "").strip()
        else:
            raise ValueError("use_ai=true 但尚未配置可用的 AI 模型档案，请先在设置页配置或改用 use_ai=false")

        if not body:
            raise ValueError("资讯雷达 AI 起稿返回空正文")
        used_ai = True

    if not body:
        lines = [
            f"# {title}",
            "",
            "> 本稿由资讯雷达半自动飞轮生成，当前为 `draft` 态，请人工审阅后定稿。",
            "",
            "## 核心信号与背景",
            "",
            mat_body or title,
            "",
            "## 深度拆解与实践建议",
            "",
            "- 结合实际业务场景评估落地成本与收益。",
            "- 补充实测数据或对照案例以强化论证。",
        ]
        if constraints:
            lines.extend(["", "## 本次生效的读者反馈约束清单", ""])
            for c in constraints[:8]:
                rule_val = (c.get("rule_text") or c.get("rule") or "") if isinstance(c, dict) else ""
                if rule_val:
                    lines.append(f"- [ ] {rule_val}")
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
        ids_yaml = ", ".join(f'"{cid}"' for cid in applied_constraint_ids)
        fm_lines.append(f"applied_constraint_ids: [{ids_yaml}]")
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
    "list_radar_dates",
    "preview_radar_digest",
    "resolve_radar_file",
]
