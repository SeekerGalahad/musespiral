"""materials 派生只读 SQLite 索引（~/.musespiral/materials/index.sqlite）。

架构红线（《musespiral-素材库性能优化与TS化重构详细设计-2026-12-15》§2.2 / §3.3）：
  - ``materials.jsonl`` 是唯一不可变追加真值；本 SQLite 文件仅为派生读加速索引，
    可随时删除并从 ``materials.jsonl`` 全量重建，绝不反向影响真值安全。
  - WAL 模式 + 单进程 ``_SQLITE_LOCK``（锁序严格为 ``_WRITE_LOCK -> _SQLITE_LOCK``，
    绝不逆向获取 ``_WRITE_LOCK``）。
  - 自愈同步策略：
    1) ``_meta`` 匹配 ``(schema_version, mtime_ns, size, ino)`` → 零读盘直接命中；
    2) ``ino`` 一致且 ``size`` 增大（追加写）→ 增量 ``f.seek(source_size)`` 追读尾部；
    3) 缺库 / ``ino`` 变更（如 ``compact_materials`` 原子替换）/ 截断 / 损坏 /
       版本变更 → 临时文件原子全量重建后 ``os.replace``。
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

from ... import config
from ...core.materials import confidence as confidence_mod
from ...core.materials import model
from .crud import MATERIALS_DIR, materials_path

INDEX_DB_FILE = "index.sqlite"
SCHEMA_VERSION = "1"
PREVIEW_MAX = 240

_SQLITE_LOCK = threading.RLock()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS _meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materials_idx (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    sub_type TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    uri TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    preview TEXT NOT NULL DEFAULT '',
    chars INTEGER NOT NULL DEFAULT 0,
    license TEXT NOT NULL DEFAULT 'UNKNOWN',
    fetched_at TEXT NOT NULL DEFAULT '',
    starred INTEGER NOT NULL DEFAULT 0,
    read INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    verified INTEGER NOT NULL DEFAULT 0,
    confidence REAL,
    book_name TEXT NOT NULL DEFAULT '',
    score_cached INTEGER,
    raw_offset INTEGER NOT NULL,
    raw_length INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mat_recent ON materials_idx(fetched_at DESC, id ASC);
CREATE INDEX IF NOT EXISTS idx_mat_source ON materials_idx(source_id, fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_mat_triage ON materials_idx(starred, read, enabled);
CREATE INDEX IF NOT EXISTS idx_mat_book   ON materials_idx(book_name, fetched_at DESC);

CREATE TABLE IF NOT EXISTS material_tags (
    material_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (material_id, tag)
);

CREATE INDEX IF NOT EXISTS idx_tag_name ON material_tags(tag);

CREATE VIRTUAL TABLE IF NOT EXISTS materials_fts USING fts5(
    id UNINDEXED,
    title,
    preview,
    uri,
    tags,
    tokenize = 'unicode61'
);
"""


def index_db_path() -> Path:
    """派生索引路径：~/.musespiral/materials/index.sqlite（随 MUSESPIRAL_HOME）。"""
    return config.home_dir() / MATERIALS_DIR / INDEX_DB_FILE


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    return conn


def _extract_book_name(meta: dict[str, Any]) -> str:
    """与 services/materials/books.py 同口径提取整书归属名。"""
    book_meta = meta.get("book")
    if isinstance(book_meta, dict):
        name = str(book_meta.get("name") or "").strip()
        if name:
            return name
    local_meta = meta.get("local_book")
    if isinstance(local_meta, dict):
        name = str(local_meta.get("title") or "").strip()
        if name:
            return name
    return ""


def _extract_index_fields(
    row: dict[str, Any], raw_offset: int, raw_length: int
) -> tuple[tuple[Any, ...], list[str]]:
    """把归一化后的活跃素材行拆成 (materials_idx 列元组, 去重标签列表)。"""
    mid = str(row["id"])
    mtype = str(row.get("type") or "")
    origin = row.get("origin") if isinstance(row.get("origin"), dict) else {}
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    triage = row.get("triage") if isinstance(row.get("triage"), dict) else {}

    sub_type = str(meta.get("sub_type") or "")
    source_id = str(origin.get("source_id") or "")
    uri = str(origin.get("uri") or "")
    title = str(origin.get("title") or row.get("title") or "")

    raw_text = payload.get("text")
    if not isinstance(raw_text, str):
        raw_text = payload.get("excerpt") if isinstance(payload.get("excerpt"), str) else ""
    preview = raw_text[:PREVIEW_MAX]
    chars = len(raw_text)
    if chars == 0 and isinstance(payload.get("chars"), int):
        chars = int(payload["chars"])

    lic = str(row.get("license") or "UNKNOWN")
    fetched_at = str(row.get("fetched_at") or "")
    starred = 1 if triage.get("starred") else 0
    read = 1 if triage.get("read") else 0
    enabled = 1 if triage.get("enabled", True) else 0
    verified = 1 if triage.get("verified") else 0

    conf_raw = triage.get("confidence")
    confidence: float | None = None
    if not isinstance(conf_raw, bool) and isinstance(conf_raw, (int, float)):
        val = float(conf_raw)
        if 0.0 <= val <= 1.0:
            confidence = val

    book_name = _extract_book_name(meta)

    score_cached: int | None = None
    if mtype == "radar_signal":
        try:
            score_cached = int(meta.get("score") or 0)
        except (TypeError, ValueError):
            score_cached = 0

    raw_tags = triage.get("tags")
    tags: list[str] = []
    if isinstance(raw_tags, list):
        seen: set[str] = set()
        for t in raw_tags:
            if isinstance(t, str) and t and t not in seen:
                seen.add(t)
                tags.append(t)

    cols = (
        mid,
        mtype,
        sub_type,
        source_id,
        uri,
        title,
        preview,
        chars,
        lic,
        fetched_at,
        starred,
        read,
        enabled,
        verified,
        confidence,
        book_name,
        score_cached,
        raw_offset,
        raw_length,
    )
    return cols, tags


def _upsert_row(
    conn: sqlite3.Connection, row: dict[str, Any], raw_offset: int, raw_length: int
) -> None:
    mid = str(row["id"])
    if model.is_tombstone(row):
        conn.execute("DELETE FROM materials_idx WHERE id = ?", (mid,))
        conn.execute("DELETE FROM material_tags WHERE material_id = ?", (mid,))
        conn.execute("DELETE FROM materials_fts WHERE id = ?", (mid,))
        return

    cols, tags = _extract_index_fields(row, raw_offset, raw_length)
    conn.execute(
        """
        INSERT INTO materials_idx (
            id, type, sub_type, source_id, uri, title, preview, chars,
            license, fetched_at, starred, read, enabled, verified,
            confidence, book_name, score_cached, raw_offset, raw_length
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            type=excluded.type,
            sub_type=excluded.sub_type,
            source_id=excluded.source_id,
            uri=excluded.uri,
            title=excluded.title,
            preview=excluded.preview,
            chars=excluded.chars,
            license=excluded.license,
            fetched_at=excluded.fetched_at,
            starred=excluded.starred,
            read=excluded.read,
            enabled=excluded.enabled,
            verified=excluded.verified,
            confidence=excluded.confidence,
            book_name=excluded.book_name,
            score_cached=excluded.score_cached,
            raw_offset=excluded.raw_offset,
            raw_length=excluded.raw_length
        """,
        cols,
    )
    conn.execute("DELETE FROM material_tags WHERE material_id = ?", (mid,))
    if tags:
        conn.executemany(
            "INSERT OR IGNORE INTO material_tags (material_id, tag) VALUES (?, ?)",
            [(mid, t) for t in tags],
        )
    conn.execute("DELETE FROM materials_fts WHERE id = ?", (mid,))
    conn.execute(
        "INSERT INTO materials_fts (id, title, preview, uri, tags) VALUES (?, ?, ?, ?, ?)",
        (mid, cols[5], cols[6], cols[4], " ".join(tags)),
    )


def _write_meta(
    conn: sqlite3.Connection,
    *,
    mtime_ns: int,
    size: int,
    ino: int,
    line_count: int,
) -> None:
    meta_rows = [
        ("schema_version", SCHEMA_VERSION),
        ("source_mtime_ns", str(mtime_ns)),
        ("source_size", str(size)),
        ("source_ino", str(ino)),
        ("line_count", str(line_count)),
    ]
    conn.executemany(
        "INSERT INTO _meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        meta_rows,
    )


def _read_meta(conn: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = conn.execute("SELECT key, value FROM _meta").fetchall()
    except sqlite3.Error:
        return {}
    return {str(k): str(v) for k, v in rows}


def _scan_jsonl_with_offsets(
    src_path: Path, start_offset: int = 0
) -> tuple[list[tuple[dict[str, Any], int, int]], int]:
    """按字节偏移扫描 materials.jsonl（宽容跳过坏行），返回 ([(normalized, offset, length)], raw_line_count)。"""
    entries: list[tuple[dict[str, Any], int, int]] = []
    line_count = 0
    with src_path.open("rb") as f:
        if start_offset > 0:
            f.seek(start_offset)
        while True:
            offset = f.tell()
            raw_bytes = f.readline()
            if not raw_bytes:
                break
            line_count += 1
            stripped = raw_bytes.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(parsed, dict):
                continue
            norm = model.normalize_material(parsed)
            if norm is None:
                continue
            entries.append((norm, offset, len(raw_bytes)))
    return entries, line_count


def rebuild_index() -> dict[str, Any]:
    """从 materials.jsonl 原子全量重建 index.sqlite（可随时删库重建）。"""
    src_path = materials_path()
    db_path = index_db_path()
    with _SQLITE_LOCK:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if not src_path.is_file():
            # 无真值文件 → 落空表并记 size=0
            fd, tmp_name = tempfile.mkstemp(
                prefix=".index.", suffix=".sqlite.tmp", dir=str(db_path.parent)
            )
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                conn = _connect(tmp_path)
                try:
                    conn.executescript(_SCHEMA_SQL)
                    _write_meta(conn, mtime_ns=0, size=0, ino=0, line_count=0)
                    conn.commit()
                finally:
                    conn.close()
                os.replace(tmp_path, db_path)
                _cleanup_wal_sidecars(tmp_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                _cleanup_wal_sidecars(tmp_path)
                raise
            return {
                "ok": True,
                "indexed": 0,
                "deleted": 0,
                "source_size": 0,
                "db_path": str(db_path),
            }

        st = src_path.stat()
        entries, line_count = _scan_jsonl_with_offsets(src_path, start_offset=0)
        # 读序合并：同 id 末次胜出（保留末次行的真实字节偏移）
        latest: dict[str, tuple[dict[str, Any], int, int]] = {}
        for norm, offset, length in entries:
            latest[str(norm["id"])] = (norm, offset, length)

        active_count = 0
        deleted_count = 0
        fd, tmp_name = tempfile.mkstemp(
            prefix=".index.", suffix=".sqlite.tmp", dir=str(db_path.parent)
        )
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            conn = _connect(tmp_path)
            try:
                conn.executescript(_SCHEMA_SQL)
                idx_rows: list[tuple[Any, ...]] = []
                tag_rows: list[tuple[str, str]] = []
                fts_rows: list[tuple[str, str, str, str, str]] = []
                for norm, offset, length in latest.values():
                    if model.is_tombstone(norm):
                        deleted_count += 1
                        continue
                    active_count += 1
                    cols, tags = _extract_index_fields(norm, offset, length)
                    idx_rows.append(cols)
                    for t in tags:
                        tag_rows.append((cols[0], t))
                    fts_rows.append((cols[0], cols[5], cols[6], cols[4], " ".join(tags)))
                if idx_rows:
                    conn.executemany(
                        """
                        INSERT INTO materials_idx (
                            id, type, sub_type, source_id, uri, title, preview, chars,
                            license, fetched_at, starred, read, enabled, verified,
                            confidence, book_name, score_cached, raw_offset, raw_length
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        idx_rows,
                    )
                if tag_rows:
                    conn.executemany(
                        "INSERT OR IGNORE INTO material_tags (material_id, tag) VALUES (?, ?)",
                        tag_rows,
                    )
                if fts_rows:
                    conn.executemany(
                        "INSERT INTO materials_fts (id, title, preview, uri, tags) VALUES (?, ?, ?, ?, ?)",
                        fts_rows,
                    )
                _write_meta(
                    conn,
                    mtime_ns=st.st_mtime_ns,
                    size=st.st_size,
                    ino=st.st_ino,
                    line_count=line_count,
                )
                conn.commit()
                # 切回 DELETE journal 后再 replace，避免遗留旧 WAL 指向旧 inode
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.execute("PRAGMA journal_mode=DELETE;")
            finally:
                conn.close()
            _cleanup_wal_sidecars(db_path)
            os.replace(tmp_path, db_path)
            _cleanup_wal_sidecars(tmp_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            _cleanup_wal_sidecars(tmp_path)
            raise

        return {
            "ok": True,
            "indexed": active_count,
            "deleted": deleted_count,
            "source_size": st.st_size,
            "db_path": str(db_path),
        }


def _cleanup_wal_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def ensure_synced() -> Path:
    """校验 index.sqlite 与 materials.jsonl 同步态：命中直返 / 尾部增量追读 / 原子重建。"""
    src_path = materials_path()
    db_path = index_db_path()
    with _SQLITE_LOCK:
        try:
            st = src_path.stat()
            src_mtime, src_size, src_ino = st.st_mtime_ns, st.st_size, st.st_ino
        except OSError:
            src_mtime, src_size, src_ino = 0, 0, 0

        if not db_path.is_file():
            rebuild_index()
            return db_path

        try:
            conn = _connect(db_path)
        except sqlite3.Error:
            rebuild_index()
            return db_path

        try:
            meta = _read_meta(conn)
            if meta.get("schema_version") != SCHEMA_VERSION:
                conn.close()
                rebuild_index()
                return db_path

            meta_mtime = int(meta.get("source_mtime_ns") or -1)
            meta_size = int(meta.get("source_size") or -1)
            meta_ino = int(meta.get("source_ino") or -1)
            meta_lines = int(meta.get("line_count") or 0)

            # ① 签名完全匹配 → 零读盘命中
            if meta_mtime == src_mtime and meta_size == src_size and meta_ino == src_ino:
                return db_path

            # ② 同 inode 且仅尾部追加 → 增量 seek 追读
            if (
                src_size > 0
                and meta_ino == src_ino
                and src_size > meta_size
                and meta_size >= 0
            ):
                entries, added_lines = _scan_jsonl_with_offsets(src_path, start_offset=meta_size)
                for norm, offset, length in entries:
                    _upsert_row(conn, norm, offset, length)
                _write_meta(
                    conn,
                    mtime_ns=src_mtime,
                    size=src_size,
                    ino=src_ino,
                    line_count=meta_lines + added_lines,
                )
                conn.commit()
                return db_path
        except (sqlite3.Error, ValueError, OSError):
            pass
        finally:
            try:
                conn.close()
            except sqlite3.Error:
                pass

        # ③ 其余变化（compact 换 ino / 截断 / 删空 / 损坏）→ 全量原子重建
        rebuild_index()
        return db_path


def on_row_appended(
    row: dict[str, Any], raw_offset: int, raw_length: int, st_after: os.stat_result
) -> None:
    """写面追加后的增量同步钩子（仅在 index.sqlite 已存在且同步时更新；永不阻断真值写）。"""
    db_path = index_db_path()
    if not db_path.is_file():
        return
    norm = model.normalize_material(row)
    if norm is None:
        return
    try:
        with _SQLITE_LOCK:
            if not db_path.is_file():
                return
            conn = _connect(db_path)
            try:
                meta = _read_meta(conn)
                if (
                    meta.get("schema_version") == SCHEMA_VERSION
                    and int(meta.get("source_ino") or -1) == st_after.st_ino
                    and int(meta.get("source_size") or -1) == raw_offset
                ):
                    _upsert_row(conn, norm, raw_offset, raw_length)
                    _write_meta(
                        conn,
                        mtime_ns=st_after.st_mtime_ns,
                        size=st_after.st_size,
                        ino=st_after.st_ino,
                        line_count=int(meta.get("line_count") or 0) + 1,
                    )
                    conn.commit()
            finally:
                conn.close()
    except Exception:
        # 派生索引失败绝不阻塞或污染 materials.jsonl 真值写，下次读自动自愈
        return


def read_raw_material(material_id: str) -> dict[str, Any] | None:
    """利用 raw_offset + raw_length 对 materials.jsonl 做 O(1) seek 单行读取。"""
    db_path = ensure_synced()
    src_path = materials_path()
    if not src_path.is_file():
        return None
    with _SQLITE_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute(
                "SELECT raw_offset, raw_length FROM materials_idx WHERE id = ?",
                (material_id,),
            ).fetchone()
        finally:
            conn.close()
    if row is None:
        return None
    offset, length = int(row[0]), int(row[1])
    try:
        with src_path.open("rb") as f:
            f.seek(offset)
            chunk = f.read(length)
        parsed = json.loads(chunk.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict):
        return None
    norm = model.normalize_material(parsed)
    if norm is None or model.is_tombstone(norm) or norm.get("id") != material_id:
        return None
    return norm


def query_facets_sql() -> dict[str, Any]:
    """基于派生 SQLite 索引的单连接聚合查询（千级素材 < 5 ms）。"""
    db_path = ensure_synced()
    low_thresh = float(confidence_mod.CONFIDENCE_LOW_THRESHOLD)
    with _SQLITE_LOCK:
        conn = _connect(db_path)
        try:
            summary = conn.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(starred), 0),
                    COALESCE(SUM(CASE WHEN read = 0 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN read = 0 AND COALESCE(score_cached, 0) >= 80 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN type = 'derived' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN confidence IS NOT NULL AND confidence < ? AND verified = 0 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN sub_type = 'spark' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN read = 0 AND source_id != 'kb' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN source_id IN ('localbook','book','story_bible') OR uri LIKE 'bible://%' OR uri LIKE 'book://%' OR book_name != '' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN NOT (source_id IN ('localbook','book','story_bible') OR uri LIKE 'bible://%' OR uri LIKE 'book://%' OR book_name != '') AND source_id = 'kb' THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN NOT (source_id IN ('localbook','book','story_bible') OR uri LIKE 'bible://%' OR uri LIKE 'book://%' OR book_name != '') AND source_id != 'kb' AND type IN ('image','video') THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN NOT (source_id IN ('localbook','book','story_bible') OR uri LIKE 'bible://%' OR uri LIKE 'book://%' OR book_name != '') AND source_id != 'kb' AND type NOT IN ('image','video') AND (type IN ('radar_signal','crawled','link') OR source_id = 'radarhub') THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN NOT (source_id IN ('localbook','book','story_bible') OR uri LIKE 'bible://%' OR uri LIKE 'book://%' OR book_name != '') AND source_id != 'kb' AND type NOT IN ('image','video') AND NOT (type IN ('radar_signal','crawled','link') OR source_id = 'radarhub') AND (sub_type = 'spark' OR type = 'derived' OR source_id = 'synthesis') THEN 1 ELSE 0 END), 0)
                FROM materials_idx
                """,
                (low_thresh,),
            ).fetchone()

            by_source_rows = conn.execute(
                """
                SELECT source_id, COUNT(*), COALESCE(SUM(CASE WHEN read = 0 THEN 1 ELSE 0 END), 0)
                FROM materials_idx
                WHERE source_id != ''
                GROUP BY source_id
                ORDER BY COUNT(*) DESC, source_id ASC
                """
            ).fetchall()

            by_type_rows = conn.execute(
                """
                SELECT type, COUNT(*)
                FROM materials_idx
                WHERE type != ''
                GROUP BY type
                ORDER BY COUNT(*) DESC, type ASC
                """
            ).fetchall()

            tag_rows = conn.execute(
                """
                SELECT tag, COUNT(*)
                FROM material_tags
                GROUP BY tag
                ORDER BY COUNT(*) DESC, tag ASC
                """
            ).fetchall()
        finally:
            conn.close()

    total = int(summary[0] or 0) if summary else 0
    counts = {
        "starred": int(summary[1] or 0) if summary else 0,
        "unread": int(summary[2] or 0) if summary else 0,
        "hiunread": int(summary[3] or 0) if summary else 0,
        "derived": int(summary[4] or 0) if summary else 0,
        "low_conf": int(summary[5] or 0) if summary else 0,
        "spark": int(summary[6] or 0) if summary else 0,
    }
    triage_unread = int(summary[7] or 0) if summary else 0
    by_domain = {
        "books_bible": int(summary[8] or 0) if summary else 0,
        "kb": int(summary[9] or 0) if summary else 0,
        "media": int(summary[10] or 0) if summary else 0,
        "radar": int(summary[11] or 0) if summary else 0,
        "spark": int(summary[12] or 0) if summary else 0,
    }
    by_source_raw = [
        {"id": str(r[0]), "count": int(r[1]), "unread": int(r[2])}
        for r in by_source_rows
    ]
    by_type = {str(r[0]): int(r[1]) for r in by_type_rows}
    tags = [{"name": str(r[0]), "count": int(r[1])} for r in tag_rows]
    return {
        "total": total,
        "triage_unread": triage_unread,
        "counts": counts,
        "by_domain": by_domain,
        "by_source_raw": by_source_raw,
        "by_type": by_type,
        "tags": tags,
    }


def _safe_fts_query(q: str) -> str:
    """将用户输入安全转义为 FTS5 短语 AND 查询，避免特殊符号触发语法错。"""
    tokens = [tok.replace('"', '""') for tok in q.strip().split() if tok]
    if not tokens:
        return ""
    return " ".join(f'"{t}"' for t in tokens)


def fts_search_ids(q: str, limit: int = 200) -> list[str]:
    """FTS5 词面检索，按 bm25 相关性返回命中素材 id 列表。"""
    expr = _safe_fts_query(q)
    if not expr:
        return []
    db_path = ensure_synced()
    eff_limit = max(1, min(int(limit), 1000))
    with _SQLITE_LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM materials_fts WHERE materials_fts MATCH ? ORDER BY bm25(materials_fts) LIMIT ?",
                (expr, eff_limit),
            ).fetchall()
        except sqlite3.Error:
            return []
        finally:
            conn.close()
    return [str(r[0]) for r in rows]


__all__ = [
    "INDEX_DB_FILE",
    "SCHEMA_VERSION",
    "ensure_synced",
    "fts_search_ids",
    "index_db_path",
    "on_row_appended",
    "query_facets_sql",
    "read_raw_material",
    "rebuild_index",
]
