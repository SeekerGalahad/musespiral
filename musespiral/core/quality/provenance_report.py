"""原创度与引文血统。没有块级记录时不编造人机占比。"""

from __future__ import annotations

from typing import Any, Sequence


def _round_share(parts: dict[str, int]) -> dict[str, float]:
    total = sum(parts.values())
    if total <= 0:
        return {key: 0.0 for key in parts}
    raw = {key: value / total * 100 for key, value in parts.items()}
    rounded = {key: round(value, 1) for key, value in raw.items()}
    drift = round(100.0 - sum(rounded.values()), 1)
    if drift:
        biggest = max(parts, key=lambda key: parts[key])
        rounded[biggest] = round(rounded[biggest] + drift, 1)
    return rounded


def compute_article_provenance(
    *,
    body_text: str,
    compose_blocks: Sequence[dict[str, Any]] | None,
    compose_decisions: Sequence[dict[str, Any]] | None,
    version_count: int,
    citations_payload: dict[str, Any],
    slop_report: dict[str, Any],
) -> dict[str, Any]:
    total_tokens = int(citations_payload.get("total_tokens") or 0)
    resolved = int(citations_payload.get("resolved_count") or 0)
    citations = {
        "total_tokens": total_tokens,
        "resolved_count": resolved,
        "broken_count": int(citations_payload.get("broken_count") or 0),
        "unique_sources": int(citations_payload.get("unique_sources") or 0),
        "coverage_ratio": round(resolved / max(total_tokens, 1), 3),
    }
    slop = {
        "score": slop_report.get("score"),
        "grade": slop_report.get("grade"),
        "threshold": slop_report.get("threshold"),
    }
    if not compose_blocks:
        return {
            "evidence_level": "version_only",
            "body_chars": len(body_text or ""),
            "block_breakdown": None,
            "human_ratio": None,
            "version_revisions": version_count,
            "note": "非创作工坊起草，无块级人机血统记录",
            "citations": citations,
            "slop": slop,
        }
    decisions = {
        str(item.get("block_id")): item
        for item in (compose_decisions or [])
        if isinstance(item, dict)
    }
    human = edited = ai_kept = source_ref = 0
    for block in compose_blocks:
        chars = len(str(block.get("text") or ""))
        origin = str(block.get("origin") or "")
        decision = decisions.get(str(block.get("id") or "")) or {}
        action = str(decision.get("action") or "")
        if origin == "human":
            human += chars
        elif origin == "source_ref":
            source_ref += chars
        elif origin == "ai" and action == "adopt_edited":
            edited_text = decision.get("text")
            edited += len(edited_text) if isinstance(edited_text, str) else chars
        elif origin == "ai" and action == "keep":
            ai_kept += chars
    parts = {"human": human, "edited": edited, "ai_kept": ai_kept, "source_ref": source_ref}
    shares = _round_share(parts)
    return {
        "evidence_level": "block_tracked",
        "body_chars": len(body_text or ""),
        "block_breakdown": {**parts, **{f"{key}_ratio": shares[key] for key in parts}},
        "human_ratio": min(100.0, round(shares["human"] + shares["edited"], 1)),
        "version_revisions": version_count,
        "note": "",
        "citations": citations,
        "slop": slop,
    }


def compute_book_provenance(
    *,
    book_title: str,
    chapters: Sequence[dict[str, Any]],
    pov_audit_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    total = len(chapters)
    with_candidates = 0
    adopted = 0
    final = 0
    guarded = 0
    for chapter in chapters:
        candidate = int(chapter.get("candidate_chars") or 0)
        if candidate > 0 or chapter.get("has_candidates"):
            with_candidates += 1
        adopted += int(chapter.get("adopted_chars") or 0)
        final += int(chapter.get("final_chars") or 0)
        if chapter.get("pov_guarded"):
            guarded += 1
    return {
        "book_title": book_title,
        "chapters_total": total,
        "chapters_with_candidates": with_candidates,
        "adopted_candidate_chars": adopted,
        "final_chars": final,
        "pov_guarded_chapters": guarded,
        "pov_guarded_ratio": round(guarded / max(total, 1), 3),
        "pov_audit_summary": pov_audit_summary or {},
    }


def render_disclosure_footnote(report: dict[str, Any]) -> str:
    citations = report.get("citations") or {}
    slop = report.get("slop") or {}
    sources = int(citations.get("unique_sources") or 0)
    score = slop.get("score")
    grade = slop.get("grade") or ""
    score_text = "未测" if score is None else f"{score}（{grade}）" if grade else str(score)
    if report.get("evidence_level") == "version_only":
        return f"> 创作披露：非创作工坊起草，引用 {sources} 处独立资料来源，AI 腔检测分值 {score_text}。"
    ratio = report.get("human_ratio")
    ratio_text = "未统计" if ratio is None else f"{ratio}%"
    return (
        f"> 创作披露：本文人工手写/改写占比 {ratio_text}，"
        f"引用 {sources} 处独立资料来源，AI 腔检测分值 {score_text}。"
    )
