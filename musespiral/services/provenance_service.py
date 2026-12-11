"""原创度与引文血统装配。只读，不调用模型。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.quality.provenance_report import (
    compute_article_provenance,
    compute_book_provenance,
    render_disclosure_footnote,
)
from ..core.tree import ops
from ..infra.storage.filesystem import list_backups
from ..services import citation_service, voice_service
from ..services.book.store import load_book, split_node_text
from ..services.fiction.pov_service import audit_node

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ProvenanceError(ValueError):
    """目标类型或书名不合法。"""


def _is_outline_mode(folder: Path) -> bool:
    outline_path = folder / "outline.json"
    if not outline_path.is_file():
        return False
    try:
        raw = json.loads(outline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    sections = raw.get("sections") if isinstance(raw, dict) else raw
    if not isinstance(sections, list):
        return False
    return any(isinstance(sec, dict) and sec.get("status") == "expanded" for sec in sections)


def _article_blocks(article_path: Path) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
    folder = article_path.with_name(article_path.stem + ".compose")
    meta_path = folder / "session.json"
    if not meta_path.is_file():
        return None, None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    rounds = meta.get("rounds") if isinstance(meta, dict) else None
    if not isinstance(rounds, list) or not rounds:
        return [], []
    valid_rounds = [rnd for rnd in rounds if isinstance(rnd, dict)]
    if not valid_rounds:
        return [], []
    selected_rounds = valid_rounds if _is_outline_mode(folder) else [valid_rounds[-1]]
    blocks: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for rnd in selected_rounds:
        number = rnd.get("n")
        prefix = f"r{number}:"
        for row in rnd.get("blocks") or []:
            if isinstance(row, dict):
                blocks.append({**row, "id": f"{prefix}{row.get('id')}"})
        path = folder / "rounds" / f"{number}.decisions.json"
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = []
        if not isinstance(raw, list):
            continue
        for row in raw:
            if not isinstance(row, dict):
                continue
            entry: dict[str, Any] = {
                "block_id": f"{prefix}{row.get('block')}",
                "action": row.get("action"),
            }
            if row.get("action") == "adopt_edited" and isinstance(row.get("text"), str):
                entry["text"] = row["text"]
            decisions.append(entry)
    return blocks, decisions


def _citations(article_path: Path) -> dict[str, Any]:
    raw = citation_service.resolve_article_citations(article_path)
    items = [row for row in (raw.get("citations") or []) if isinstance(row, dict)]
    resolved = [row for row in items if row.get("resolved")]
    return {
        "total_tokens": len(items),
        "resolved_count": len(resolved),
        "broken_count": int(raw.get("broken_count") or 0),
        "unique_sources": len({str(row.get("src_id") or "") for row in resolved if row.get("src_id")}),
    }


def build_article_provenance(
    root: Path,
    article_path: Path,
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    del root
    try:
        body = article_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProvenanceError(f"读不到文章: {article_path.name}") from exc
    blocks, decisions = _article_blocks(article_path)
    slop = voice_service.check_slop(body, home_dir=home_dir)
    report = compute_article_provenance(
        body_text=body,
        compose_blocks=blocks,
        compose_decisions=decisions,
        version_count=len(list_backups(article_path)),
        citations_payload=_citations(article_path),
        slop_report=slop,
    )
    report["disclosure_footnote"] = render_disclosure_footnote(report)
    report["ok"] = True
    report["target_type"] = "article"
    return report


def _is_candidate_adopted(meta: dict[str, Any], text: str, node_body: str, *, discarded: bool) -> bool:
    if discarded:
        return False
    if meta.get("adopted") is True or str(meta.get("status") or "") == "adopted":
        return True
    stripped = text.strip()
    if not stripped or not node_body:
        return False
    if stripped in node_body:
        return True
    norm_cand = " ".join(stripped.split())
    return len(norm_cand) >= 12 and norm_cand in " ".join(node_body.split())


def _candidate_chars(book_dir: Path, node_id: str, node_body: str = "") -> tuple[int, int, bool]:
    base = book_dir / "state" / "candidates"
    if not base.is_dir():
        return 0, 0, False
    candidate = adopted = 0
    found = False
    for path in base.rglob("*.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict) or meta.get("node_id") != node_id:
            continue
        found = True
        try:
            text = path.with_suffix(".md").read_text(encoding="utf-8")
        except OSError:
            text = ""
        candidate += len(text)
        discarded = "discarded" in path.relative_to(base).parts
        if _is_candidate_adopted(meta, text, node_body, discarded=discarded):
            adopted += len(text)
    return candidate, adopted, found


def build_book_provenance(root: Path, slug: str) -> dict[str, Any]:
    if not _SLUG.fullmatch(slug or ""):
        raise ProvenanceError("书名只允许字母、数字、点、下划线和连字符")
    book_dir = Path(root) / f"{slug}.book"
    if not book_dir.is_dir():
        raise ProvenanceError(f"书不存在: {slug}")
    view = load_book(root, slug)
    chapters: list[dict[str, Any]] = []
    unprotected = 0
    for meta in ops.flatten(view.doc):
        if meta.kind == "volume":
            continue
        final = 0
        node_body = ""
        node_path = book_dir / "nodes" / f"{meta.id}.md"
        if node_path.is_file():
            try:
                node_body = split_node_text(node_path.read_text(encoding="utf-8"))[1]
                final = len(node_body)
            except OSError:
                final = 0
        candidate, adopted, found = _candidate_chars(book_dir, meta.id, node_body)
        guarded = False
        try:
            audit = audit_node(root, slug, meta.id)
            scenes = audit.get("scenes") or []
            bad_pov = any(
                row.get("unprotected") or row.get("flag") == "SCENE_BAD_POV"
                for row in scenes
                if isinstance(row, dict)
            )
            guarded = bool(scenes) and not bad_pov
            if bad_pov:
                unprotected += 1
        except Exception:
            guarded = False
        chapters.append({
            "candidate_chars": candidate,
            "has_candidates": found,
            "adopted_chars": adopted,
            "final_chars": final,
            "pov_guarded": guarded,
        })
    report = compute_book_provenance(
        book_title=str(view.book.get("title") or slug),
        chapters=chapters,
        pov_audit_summary={"chapters": len(chapters), "unprotected": unprotected},
    )
    report["ok"] = True
    report["target_type"] = "book"
    report["evidence_level"] = "chapter_tracked" if chapters else "empty"
    report["disclosure_footnote"] = (
        f"> 创作披露：{report['book_title']} 共 {report['chapters_total']} 章，"
        f"其中 {report['chapters_with_candidates']} 章留有候选稿。"
    )
    return report
