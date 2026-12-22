"""素材语义向量索引存储与写面（v1.4 Wave 3 自 services/search_service.py 拆出，行为零变更）。"""

from __future__ import annotations

import array
import hashlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .. import config
from ..core.materials import search as mat_search
from ..core.materials import vector
from ..infra import embedding
from ..jobs.store import now_iso as _now_iso

INDEX_FILE = "material_vectors.sqlite"
INDEX_BATCH = 32
INDEX_TEXT_MAX = 4000
INDEX_FULL_TEXT_MAX = 24_000
_AVAIL_TTL = 300.0

_avail_cache: bool | None = None
_avail_cache_at: float = 0.0
_avail_lock = threading.Lock()


def index_store_path() -> Path:
    """向量索引库路径：~/.musespiral/material_vectors.sqlite（随 MUSESPIRAL_HOME）。"""
    return config.home_dir() / INDEX_FILE


def _connect() -> sqlite3.Connection:
    path = index_store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=5)
    con.execute(
        "CREATE TABLE IF NOT EXISTS material_vectors ("
        "material_id TEXT PRIMARY KEY, "
        "model TEXT NOT NULL, "
        "dim INTEGER NOT NULL, "
        "text_hash TEXT NOT NULL, "
        "vec BLOB NOT NULL, "
        "indexed_at TEXT NOT NULL)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS material_vector_chunks ("
        "material_id TEXT NOT NULL, "
        "chunk_index INTEGER NOT NULL, "
        "source_kind TEXT NOT NULL DEFAULT 'body', "
        "model TEXT NOT NULL, "
        "dim INTEGER NOT NULL, "
        "text_hash TEXT NOT NULL, "
        "char_start INTEGER NOT NULL DEFAULT 0, "
        "char_end INTEGER NOT NULL DEFAULT 0, "
        "snippet TEXT NOT NULL, "
        "vec BLOB NOT NULL, "
        "indexed_at TEXT NOT NULL, "
        "PRIMARY KEY (material_id, source_kind, chunk_index, model))"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS material_highlight_vectors ("
        "material_id TEXT NOT NULL, "
        "highlight_id TEXT NOT NULL, "
        "model TEXT NOT NULL, "
        "dim INTEGER NOT NULL, "
        "text_hash TEXT NOT NULL, "
        "quote TEXT NOT NULL, "
        "note TEXT NOT NULL, "
        "vec BLOB NOT NULL, "
        "indexed_at TEXT NOT NULL, "
        "PRIMARY KEY (material_id, highlight_id, model))"
    )
    return con


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pack(vec: list[float]) -> bytes:
    return array.array("f", vec).tobytes()


def _up_to_date(con: sqlite3.Connection, material_id: str, text: str) -> bool:
    row = con.execute(
        "SELECT text_hash FROM material_vector_chunks"
        " WHERE material_id = ? AND model = ? AND source_kind = 'body' AND chunk_index = 0",
        (material_id, embedding._model()),
    ).fetchone()
    return row is not None and row[0] == _text_hash(text)


def _write_chunk_batch(
    batch: list[tuple[str, str, dict[str, Any]]],
    vecs: list[list[float]],
) -> None:
    if not batch:
        return
    model = embedding._model()
    stamped = _now_iso()
    con = _connect()
    try:
        cleared: set[str] = set()
        for (mid, text, chunk), vec in zip(batch, vecs):
            if mid not in cleared:
                con.execute(
                    "DELETE FROM material_vector_chunks"
                    " WHERE material_id = ? AND model = ? AND source_kind = 'body'",
                    (mid, model),
                )
                cleared.add(mid)
            con.execute(
                "INSERT OR REPLACE INTO material_vector_chunks"
                "(material_id, chunk_index, source_kind, model, dim, text_hash,"
                " char_start, char_end, snippet, vec, indexed_at)"
                " VALUES (?, ?, 'body', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    mid,
                    int(chunk["chunk_index"]),
                    model,
                    len(vec),
                    _text_hash(text),
                    int(chunk.get("start", 0)),
                    int(chunk.get("end", 0)),
                    str(chunk["text"])[:120].strip(),
                    _pack(vec),
                    stamped,
                ),
            )
            if int(chunk["chunk_index"]) == 0:
                con.execute(
                    "INSERT OR REPLACE INTO material_vectors"
                    "(material_id, model, dim, text_hash, vec, indexed_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (mid, model, len(vec), _text_hash(text), _pack(vec), stamped),
                )
        con.commit()
    finally:
        con.close()


def _load_vectors() -> dict[str, list[float]]:
    con = _connect()
    out: dict[str, list[float]] = {}
    try:
        cur = con.execute(
            "SELECT material_id, dim, vec FROM material_vectors WHERE model = ?",
            (embedding._model(),),
        )
        for mid, dim, blob in cur.fetchall():
            arr = array.array("f")
            try:
                arr.frombytes(bytes(blob))
            except (ValueError, OverflowError):
                continue
            if len(arr) != dim:
                continue
            out[str(mid)] = arr.tolist()
    finally:
        con.close()
    return out


def _load_chunk_rows() -> dict[str, list[tuple[int, list[float], str]]]:
    con = _connect()
    out: dict[str, list[tuple[int, list[float], str]]] = {}
    try:
        cur = con.execute(
            "SELECT material_id, chunk_index, dim, snippet, vec FROM material_vector_chunks"
            " WHERE model = ? AND source_kind = 'body'",
            (embedding._model(),),
        )
        for mid, cidx, dim, snippet, blob in cur.fetchall():
            arr = array.array("f")
            try:
                arr.frombytes(bytes(blob))
            except (ValueError, OverflowError):
                continue
            if len(arr) != dim:
                continue
            out.setdefault(str(mid), []).append((int(cidx), arr.tolist(), str(snippet)))
    finally:
        con.close()
    for rows in out.values():
        rows.sort(key=lambda t: t[0])
    return out


def _load_highlight_rows() -> dict[str, list[tuple[str, list[float], str]]]:
    if not index_store_path().exists():
        return {}
    con = _connect()
    out: dict[str, list[tuple[str, list[float], str]]] = {}
    try:
        cur = con.execute(
            "SELECT material_id, highlight_id, dim, quote, vec FROM material_highlight_vectors"
            " WHERE model = ?",
            (embedding._model(),),
        )
        for mid, hl_id, dim, quote, blob in cur.fetchall():
            arr = array.array("f")
            try:
                arr.frombytes(bytes(blob))
            except (ValueError, OverflowError):
                continue
            if len(arr) != dim:
                continue
            out.setdefault(str(mid), []).append((str(hl_id), arr.tolist(), str(quote)))
    finally:
        con.close()
    return out


def remove_indexed(material_id: str) -> bool:
    con = _connect()
    try:
        cur = con.execute("DELETE FROM material_vectors WHERE material_id = ?", (material_id,))
        cur2 = con.execute(
            "DELETE FROM material_vector_chunks WHERE material_id = ?", (material_id,)
        )
        cur3 = con.execute(
            "DELETE FROM material_highlight_vectors WHERE material_id = ?", (material_id,)
        )
        con.commit()
        return cur.rowcount > 0 or cur2.rowcount > 0 or cur3.rowcount > 0
    finally:
        con.close()


def _highlight_index_text(hl: dict[str, Any]) -> str:
    return f"{hl.get('quote') or ''}\n{hl.get('note') or ''}".strip()[:INDEX_TEXT_MAX]


def index_highlight(material_id: str, hl: dict[str, Any]) -> bool:
    text = _highlight_index_text(hl)
    hl_id = str(hl.get("id") or "")
    if not text or not hl_id or not semantic_ready():
        return False
    vec = embedding.embed([text])[0]
    con = _connect()
    try:
        existing = con.execute(
            "SELECT text_hash FROM material_highlight_vectors"
            " WHERE material_id = ? AND highlight_id = ? AND model = ?",
            (material_id, hl_id, embedding._model()),
        ).fetchone()
        digest = _text_hash(text)
        if existing is not None and existing[0] == digest:
            return True
        con.execute(
            "INSERT OR REPLACE INTO material_highlight_vectors"
            "(material_id, highlight_id, model, dim, text_hash, quote, note, vec, indexed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                material_id,
                hl_id,
                embedding._model(),
                len(vec),
                digest,
                str(hl.get("quote") or ""),
                str(hl.get("note") or ""),
                _pack(vec),
                _now_iso(),
            ),
        )
        con.commit()
    finally:
        con.close()
    return True


def remove_highlight_indexed(material_id: str, highlight_id: str) -> bool:
    con = _connect()
    try:
        cur = con.execute(
            "DELETE FROM material_highlight_vectors WHERE material_id = ? AND highlight_id = ?",
            (material_id, highlight_id),
        )
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def indexed_ids() -> set[str]:
    con = _connect()
    try:
        return {str(r[0]) for r in con.execute("SELECT material_id FROM material_vectors")}
    finally:
        con.close()


def semantic_ready() -> bool:
    global _avail_cache, _avail_cache_at
    with _avail_lock:
        now = time.monotonic()
        if _avail_cache is not None and now - _avail_cache_at < _AVAIL_TTL:
            return _avail_cache
        ok = embedding.embed_available()
        _avail_cache, _avail_cache_at = ok, now
        return ok


def reset_ready_cache() -> None:
    global _avail_cache, _avail_cache_at
    with _avail_lock:
        _avail_cache, _avail_cache_at = None, 0.0


def _material_text(material: dict[str, Any]) -> str:
    return mat_search.searchable_text(material)[:INDEX_FULL_TEXT_MAX]


def _index_texts(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    result: dict[str, Any] = {"indexed": 0, "skipped_unchanged": 0, "missing": 0, "empty_text": 0}
    pending: list[tuple[str, str, list[dict[str, Any]]]] = []
    con = _connect()
    try:
        for mid, text in pairs:
            if not text.strip():
                con.execute("DELETE FROM material_vectors WHERE material_id = ?", (mid,))
                con.execute(
                    "DELETE FROM material_vector_chunks WHERE material_id = ? AND source_kind = 'body'",
                    (mid,),
                )
                result["empty_text"] += 1
                continue
            if _up_to_date(con, mid, text):
                result["skipped_unchanged"] += 1
                continue
            chunks = vector.chunk_text_for_embedding(text)
            if not chunks:
                result["empty_text"] += 1
                continue
            pending.append((mid, text, chunks))
        con.commit()
    finally:
        con.close()
    flat: list[tuple[str, str, dict[str, Any]]] = [
        (mid, text, chunk) for mid, text, chunks in pending for chunk in chunks
    ]
    for start in range(0, len(flat), INDEX_BATCH):
        batch = flat[start : start + INDEX_BATCH]
        vecs = embedding.embed([chunk["text"] for _, _, chunk in batch])
        _write_chunk_batch(batch, vecs)
    result["indexed"] += len(pending)
    return result


def index_material(material_id: str) -> bool:
    if not semantic_ready():
        return False
    from . import materials_service

    material = materials_service.get_material(material_id)
    if material is None:
        return False
    res = _index_texts([(material_id, _material_text(material))])
    return res["indexed"] == 1 or res["skipped_unchanged"] == 1


def index_materials(material_ids: list[str]) -> dict[str, Any]:
    if not material_ids:
        return {
            "indexed": 0,
            "skipped_unchanged": 0,
            "missing": 0,
            "empty_text": 0,
            "embedding_ready": True,
        }
    if not semantic_ready():
        return {
            "indexed": 0,
            "skipped_unchanged": 0,
            "missing": 0,
            "empty_text": 0,
            "embedding_ready": False,
        }
    from . import materials_service

    pairs: list[tuple[str, str]] = []
    missing = 0
    for mid in material_ids:
        material = materials_service.get_material(mid)
        if material is None:
            missing += 1
            continue
        pairs.append((mid, _material_text(material)))
    result = _index_texts(pairs)
    result["missing"] += missing
    result["embedding_ready"] = True
    return result


def rebuild_index() -> dict[str, Any]:
    from . import materials_service

    rows = materials_service.list_materials()
    active = {m["id"] for m in rows}
    stale = sorted(indexed_ids() - active)
    for mid in stale:
        remove_indexed(mid)
    result = _index_texts(sorted((m["id"], _material_text(m)) for m in rows))
    result["removed_stale"] = len(stale)
    result["total"] = len(active)
    return result
