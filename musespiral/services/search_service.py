"""素材语义搜索编排（v1.4 Wave 3 索引存储拆至 search_index.py，本文件聚焦检索、推荐与增量钩子）。"""

from __future__ import annotations

import os
import re
import threading
from typing import Any, Callable, Sequence

from ..core.materials import search as mat_search
from ..core.materials import vector
from ..infra import embedding
from .search_index import (  # noqa: F401
    INDEX_BATCH,
    INDEX_FILE,
    INDEX_FULL_TEXT_MAX,
    INDEX_TEXT_MAX,
    _AVAIL_TTL,
    _connect,
    _highlight_index_text,
    _index_texts,
    _load_chunk_rows,
    _load_highlight_rows,
    _load_vectors,
    _material_text,
    _pack,
    _text_hash,
    _up_to_date,
    _write_chunk_batch,
    index_highlight,
    index_material,
    index_materials,
    index_store_path,
    indexed_ids,
    rebuild_index,
    remove_highlight_indexed,
    remove_indexed,
    reset_ready_cache,
    semantic_ready,
)

RRF_K = 60.0
SEMANTIC_LANE_K = 50
SEMANTIC_MIN_SIM = 0.35
_LANES = ("keyword", "tag", "semantic")
_INTERNAL_TAG_RE = re.compile(r"(?:^|\s)(?:local_book|case|meta|system|internal):\S*")


def _clamp_limit(limit: int) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return 10
    return max(1, min(n, 100))


def _clean_snippet(snippet: str | None, material: dict[str, Any] | None = None) -> str | None:
    """剥离 matched_snippet 中的内部系统标签前缀；剥空时优先回退正文/摘录/标题。"""
    if not snippet:
        return None
    cleaned = re.sub(r"\s+", " ", _INTERNAL_TAG_RE.sub(" ", str(snippet))).strip()
    if cleaned:
        return cleaned[:120]
    if isinstance(material, dict):
        payload = material.get("payload") or {}
        origin = material.get("origin") or {}
        for candidate in (
            payload.get("text"),
            payload.get("body"),
            payload.get("excerpt"),
            origin.get("title"),
        ):
            if isinstance(candidate, str) and candidate.strip():
                return re.sub(r"\s+", " ", candidate).strip()[:120]
    return None


def _item(
    material: dict[str, Any],
    *,
    score: float | None,
    similarity: float | None,
    lanes: list[str],
    matched_snippet: str | None = None,
    matched_chunk_index: int | None = None,
    matched_highlight_id: str | None = None,
) -> dict[str, Any]:
    origin = material.get("origin") or {}
    triage = material.get("triage") or {}
    raw_tags = triage.get("tags")
    tags: list[Any] = raw_tags if isinstance(raw_tags, list) else []
    out = {
        "id": material.get("id"),
        "type": material.get("type"),
        "title": str(origin.get("title") or ""),
        "uri": str(origin.get("uri") or ""),
        "source_id": str(origin.get("source_id") or ""),
        "fetched_at": material.get("fetched_at"),
        "tags": [str(t) for t in tags if isinstance(t, str)],
        "score": score,
        "similarity": similarity,
        "matched_lanes": lanes,
    }
    cleaned_snippet = _clean_snippet(matched_snippet, material) if matched_snippet else None
    if cleaned_snippet:
        out["matched_snippet"] = cleaned_snippet
        if matched_chunk_index is not None:
            out["matched_chunk_index"] = matched_chunk_index
    if matched_highlight_id:
        out["matched_highlight_id"] = matched_highlight_id
    return out


def _semantic_ranked(
    qvec: list[float], by_id: dict[str, dict[str, Any]]
) -> list[tuple[str, float, str, int, str | None]]:
    """语义路排名（P0-3a max-pooling + 旧表回退 + P2-1 高亮加权）。"""
    hl_rows = {mid: rows for mid, rows in _load_highlight_rows().items() if mid in by_id}
    chunk_rows = {mid: rows for mid, rows in _load_chunk_rows().items() if mid in by_id}
    ranked: list[tuple[str, float, str, int, str | None]] = []
    for mid, rows in chunk_rows.items():
        best_score = -2.0
        best_snippet = ""
        best_cidx = 0
        for cidx, chunk_vec, snippet in rows:
            score = vector.cosine_similarity(qvec, chunk_vec)
            if score > best_score:
                best_score, best_snippet, best_cidx = score, snippet, cidx
        ranked.append((mid, best_score, best_snippet, best_cidx, None))
    legacy = {
        mid: v for mid, v in _load_vectors().items() if mid in by_id and mid not in chunk_rows
    }
    for mid, score in vector.top_k(qvec, legacy, len(legacy)):
        ranked.append((mid, score, "", 0, None))
    hl_best: dict[str, tuple[float, str, str]] = {}
    for mid, rows in hl_rows.items():
        for hl_id, hl_vec, quote in rows:
            sim = vector.cosine_similarity(qvec, hl_vec)
            boosted = min(1.0, sim + 0.05)
            if mid not in hl_best or boosted > hl_best[mid][0]:
                hl_best[mid] = (boosted, hl_id, quote)
    merged: dict[str, tuple[str, float, str, int, str | None]] = {
        mid: (mid, sc, sn, ci, hid) for mid, sc, sn, ci, hid in ranked
    }
    for mid, (boosted, hl_id, quote) in hl_best.items():
        if mid not in merged or boosted > merged[mid][1]:
            merged[mid] = (mid, boosted, quote, 0, hl_id)
    ranked = list(merged.values())
    ranked.sort(key=lambda t: (-t[1], t[0]))
    return ranked


def _exclude_set(exclude_ids: Sequence[str] | set[str] | None) -> set[str]:
    return {str(mid) for mid in (exclude_ids or ())}


def keyword_search(
    query: str,
    limit: int = 10,
    *,
    exclude_ids: Sequence[str] | set[str] | None = None,
) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        raise ValueError("搜索词不能为空")
    n = _clamp_limit(limit)
    exclude = _exclude_set(exclude_ids)
    from . import materials_service

    hits = [
        m
        for m in materials_service.list_materials()
        if m["id"] not in exclude and mat_search.matches_query(m, q)
    ]
    return [_item(m, score=None, similarity=None, lanes=["keyword"]) for m in hits[:n]]


def semantic_search(
    query: str,
    limit: int = 10,
    *,
    exclude_ids: Sequence[str] | set[str] | None = None,
) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        raise ValueError("搜索词不能为空")
    n = _clamp_limit(limit)
    exclude = _exclude_set(exclude_ids)
    from . import materials_service

    by_id = {m["id"]: m for m in materials_service.list_materials() if m["id"] not in exclude}
    try:
        qvec = embedding.embed([q])[0]
    except embedding.EmbeddingError:
        reset_ready_cache()
        raise
    ranked = _semantic_ranked(qvec, by_id)
    return [
        _item(
            by_id[mid],
            score=round(score, 6),
            similarity=round(score, 6),
            lanes=["semantic"],
            matched_snippet=snippet or None,
            matched_chunk_index=cidx if snippet and hid is None else None,
            matched_highlight_id=hid,
        )
        for mid, score, snippet, cidx, hid in ranked[:n]
    ]


def hybrid_search(
    query: str,
    limit: int = 10,
    *,
    exclude_ids: Sequence[str] | set[str] | None = None,
) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        raise ValueError("搜索词不能为空")
    n = _clamp_limit(limit)
    exclude = _exclude_set(exclude_ids)
    from . import materials_service

    rows = [m for m in materials_service.list_materials() if m["id"] not in exclude]
    by_id = {m["id"]: m for m in rows}
    lanes: dict[str, list[str]] = {}
    similarity: dict[str, float] = {}
    snippets: dict[str, str] = {}
    chunk_ids: dict[str, int] = {}
    hl_ids: dict[str, str] = {}

    kw_ids = [m["id"] for m in rows if mat_search.matches_query(m, q)]
    if kw_ids:
        lanes["keyword"] = kw_ids

    terms = [t for kind, t in mat_search.parse_query(q) if kind == "word"]
    if terms:
        tag_hits: list[tuple[int, str]] = []
        for m in rows:
            tags = (m.get("triage") or {}).get("tags")
            if not isinstance(tags, list):
                continue
            hits = sum(
                1 for t in tags if isinstance(t, str) and any(term in t.lower() for term in terms)
            )
            if hits:
                tag_hits.append((-hits, m["id"]))
        if tag_hits:
            tag_hits.sort()
            lanes["tag"] = [mid for _, mid in tag_hits]

    try:
        if semantic_ready():
            qvec = embedding.embed([q])[0]
            top = [
                (mid, score, snippet, cidx, hid)
                for mid, score, snippet, cidx, hid in _semantic_ranked(qvec, by_id)[
                    :SEMANTIC_LANE_K
                ]
                if score >= SEMANTIC_MIN_SIM
            ]
            if top:
                lanes["semantic"] = [mid for mid, _, _, _, _ in top]
                similarity = {mid: score for mid, score, _, _, _ in top}
                snippets = {mid: snippet for mid, _, snippet, _, _ in top}
                chunk_ids = {mid: cidx for mid, _, _, cidx, _ in top}
                hl_ids = {mid: hid for mid, _, _, _, hid in top if hid}
    except embedding.EmbeddingError:
        reset_ready_cache()

    fused: dict[str, float] = {}
    for lane in _LANES:
        for rank, mid in enumerate(lanes.get(lane, []), 1):
            fused[mid] = fused.get(mid, 0.0) + 1.0 / (RRF_K + rank)
    lane_sets = {lane: set(ids) for lane, ids in lanes.items()}
    ordered = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    out: list[dict[str, Any]] = []
    for mid, score in ordered:
        hit_lanes = [lane for lane in _LANES if mid in lane_sets.get(lane, set())]
        sim = similarity.get(mid)
        out.append(
            _item(
                by_id[mid],
                score=round(score, 6),
                similarity=round(sim, 6) if sim is not None else None,
                lanes=hit_lanes,
                matched_snippet=snippets.get(mid) or None,
                matched_chunk_index=(
                    chunk_ids.get(mid)
                    if mid in snippets and snippets[mid] and mid not in hl_ids
                    else None
                ),
                matched_highlight_id=hl_ids.get(mid),
            )
        )
    return out


def related(
    material_id: str, limit: int = 5, *, exclude_id: str | None = None
) -> list[dict[str, Any]]:
    if not index_store_path().exists():
        return []
    n = _clamp_limit(limit)
    from . import materials_service

    try:
        if not semantic_ready():
            return []
        vectors = _load_vectors()
        if material_id not in vectors:
            return []
        qvec = vectors[material_id]
        by_id = {m["id"]: m for m in materials_service.list_materials()}
        skip = {material_id}
        if exclude_id:
            skip.add(exclude_id)
        candidates = {mid: v for mid, v in vectors.items() if mid in by_id and mid not in skip}
        if not candidates:
            return []
        ranked = vector.top_k(qvec, candidates, n)
        return [
            _item(by_id[mid], score=round(score, 6), similarity=round(score, 6), lanes=["semantic"])
            for mid, score in ranked
            if score >= SEMANTIC_MIN_SIM
        ]
    except embedding.EmbeddingError:
        reset_ready_cache()
        return []


def _hook_mode() -> str:
    return os.environ.get("MUSESPIRAL_INDEX_HOOK", "async").strip().lower()


def _guarded(fn: Callable[[], Any]) -> None:
    try:
        fn()
    except Exception:
        pass


def _run_hook(fn: Callable[[], Any]) -> None:
    mode = _hook_mode()
    if mode == "off":
        return
    if mode == "sync":
        _guarded(fn)
        return
    threading.Thread(target=_guarded, args=(fn,), daemon=True, name="musespiral-index").start()


def on_material_added(material_id: str) -> None:
    _run_hook(lambda: index_material(material_id))


def on_materials_added(material_ids: list[str]) -> None:
    if not material_ids:
        return
    _run_hook(lambda: index_materials(list(material_ids)))


def on_material_deleted(material_id: str) -> None:
    _run_hook(lambda: remove_indexed(material_id))


def on_highlight_upsert(material_id: str, hl: dict[str, Any]) -> None:
    try:
        index_highlight(material_id, hl)
    except Exception:
        pass


def on_highlight_delete(material_id: str, hl_id: str) -> None:
    try:
        remove_highlight_indexed(material_id, hl_id)
    except Exception:
        pass
