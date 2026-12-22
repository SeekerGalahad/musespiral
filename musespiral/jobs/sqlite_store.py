"""ENG-04 任务存储 SQLite 后端 —— ~/.musespiral/jobs.db（WAL 模式 + 首次自动迁移 jobs.jsonl）。

设计要点：
  - 零第三方依赖（仅标准库 sqlite3），归属 infra 层（musespiral.jobs）；
  - WAL 日志 + busy_timeout=5000 + 模块级线程锁，消除多 worker 并发写冲突与全文件重写；
  - 路径每次现读 config.home_dir()，保持 MUSESPIRAL_HOME 测试隔离即时生效；
  - 首次打开 jobs.db 且同目录存在旧版 jobs.jsonl 时，幂等导入全部合法行（保留顺序、
    同 id 末次胜出、跳过损坏/非 UTF-8 行），不删除或改写原 jobs.jsonl 以便安全回退。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config

JOBS_FILE = "jobs.jsonl"
JOBS_DB_FILE = "jobs.db"

# 模块级锁：跨 JobStore / JobRunner / CLI 实例共享（同进程内写操作串行）
_LOCK = threading.Lock()
# 已完成建表与迁移检查的 SQLite 文件 (path, inode) 集合，避免高频轮询重复执行 DDL/PRAGMA
_INITIALIZED_DBS: set[tuple[str, int]] = set()

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    created TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status_seq ON jobs(status, seq DESC);
CREATE TABLE IF NOT EXISTS jobs_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def jobs_path() -> Path:
    """旧版 JSONL 日志路径：config.home_dir()/jobs.jsonl（每次现读）。"""
    return config.home_dir() / JOBS_FILE


def jobs_db_path() -> Path:
    """SQLite 任务库路径：config.home_dir()/jobs.db（每次现读）。"""
    return config.home_dir() / JOBS_DB_FILE


def now_iso() -> str:
    """ISO 秒级时间戳（与 publish_log 的 ts 同口径）。"""
    return datetime.now().isoformat(timespec="seconds")


def parse_jsonl_line(raw: bytes) -> dict[str, Any] | None:
    """单行 JSONL 解析；非 UTF-8 / 损坏 JSON / 非对象 → None（容忍，不抛错）。"""
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None
    if not text:
        return None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(_SCHEMA_SQL)
    return conn


def migrate_jsonl_to_sqlite(conn: sqlite3.Connection, jsonl_path: Path) -> int:
    """一次性幂等迁移 jobs.jsonl → jobs.db；不修改或删除原 jsonl 文件。"""
    row = conn.execute(
        "SELECT value FROM jobs_meta WHERE key = 'migrated_jsonl'"
    ).fetchone()
    if row is not None:
        return 0
    imported = 0
    with conn:
        if jsonl_path.is_file():
            # 保序去重：若旧日志中存在同 id 多行，保留最后出现位置与内容
            ordered: dict[str, dict[str, Any]] = {}
            for line in jsonl_path.read_bytes().splitlines():
                obj = parse_jsonl_line(line)
                if obj is None:
                    continue
                jid = obj.get("id")
                if not isinstance(jid, str) or not jid:
                    continue
                if jid in ordered:
                    del ordered[jid]
                ordered[jid] = obj
            for jid, obj in ordered.items():
                payload = json.dumps(obj, ensure_ascii=False, default=str)
                conn.execute(
                    "INSERT OR REPLACE INTO jobs (id, kind, status, created, payload) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        jid,
                        str(obj.get("kind") or ""),
                        str(obj.get("status") or ""),
                        str(obj.get("created") or ""),
                        payload,
                    ),
                )
                imported += 1
        conn.execute(
            "INSERT OR REPLACE INTO jobs_meta (key, value) VALUES ('migrated_jsonl', '1')"
        )
    return imported


def _open_ready(db_path: Path, jsonl_path: Path) -> sqlite3.Connection:
    if db_path.is_file():
        try:
            key = (str(db_path), db_path.stat().st_ino)
        except OSError:
            key = None
        if key is not None and key in _INITIALIZED_DBS:
            conn = sqlite3.connect(str(db_path), timeout=30.0)
            conn.execute("PRAGMA busy_timeout=5000")
            return conn
    conn = _connect(db_path)
    try:
        migrate_jsonl_to_sqlite(conn, jsonl_path)
    except Exception:
        conn.close()
        raise
    try:
        _INITIALIZED_DBS.add((str(db_path), db_path.stat().st_ino))
    except OSError:
        pass
    return conn


def _decode_payload(raw: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


class SqliteJobStore:
    """SQLite (WAL) 任务存储实现：与 JsonlJobStore 接口完全一致。"""

    def create(
        self,
        kind: str,
        params: dict[str, Any],
        *,
        allowed_kinds: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        if allowed_kinds is not None and kind not in allowed_kinds:
            raise ValueError(
                f"未知任务类型: {kind}（可选: {'/'.join(sorted(allowed_kinds))}）"
            )
        with _LOCK:
            conn = _open_ready(jobs_db_path(), jobs_path())
            try:
                job_id = uuid.uuid4().hex[:8]
                while conn.execute(
                    "SELECT 1 FROM jobs WHERE id = ?", (job_id,)
                ).fetchone() is not None:
                    job_id = uuid.uuid4().hex[:8]
                created = now_iso()
                job: dict[str, Any] = {
                    "id": job_id,
                    "kind": kind,
                    "params": params,
                    "status": "queued",
                    "created": created,
                }
                payload = json.dumps(job, ensure_ascii=False, default=str)
                with conn:
                    conn.execute(
                        "INSERT INTO jobs (id, kind, status, created, payload) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (job_id, kind, "queued", created, payload),
                    )
                return job
            finally:
                conn.close()

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        with _LOCK:
            db_path, jsonl_path = jobs_db_path(), jobs_path()
            if not db_path.exists() and not jsonl_path.exists():
                return None
            conn = _open_ready(db_path, jsonl_path)
            try:
                row = conn.execute(
                    "SELECT payload FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if row is None:
                    return None
                obj = _decode_payload(row[0])
                if obj is None:
                    return None
                updated = {**obj, **fields}
                payload = json.dumps(updated, ensure_ascii=False, default=str)
                with conn:
                    conn.execute(
                        "UPDATE jobs SET status = ?, payload = ? WHERE id = ?",
                        (str(updated.get("status") or ""), payload, job_id),
                    )
                return updated
            finally:
                conn.close()

    def clean(self) -> int:
        with _LOCK:
            db_path, jsonl_path = jobs_db_path(), jobs_path()
            if not db_path.exists() and not jsonl_path.exists():
                return 0
            conn = _open_ready(db_path, jsonl_path)
            try:
                with conn:
                    cur = conn.execute(
                        "DELETE FROM jobs WHERE status IN ('done', 'failed')"
                    )
                    return int(cur.rowcount or 0)
            finally:
                conn.close()

    def get(self, job_id: str) -> dict[str, Any] | None:
        with _LOCK:
            db_path, jsonl_path = jobs_db_path(), jobs_path()
            if not db_path.exists() and not jsonl_path.exists():
                return None
            conn = _open_ready(db_path, jsonl_path)
            try:
                row = conn.execute(
                    "SELECT payload FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                return _decode_payload(row[0]) if row is not None else None
            finally:
                conn.close()

    def list(self, limit: int | None = 50) -> list[dict[str, Any]]:
        with _LOCK:
            db_path, jsonl_path = jobs_db_path(), jobs_path()
            if not db_path.exists() and not jsonl_path.exists():
                return []
            conn = _open_ready(db_path, jsonl_path)
            try:
                if limit is None:
                    rows = conn.execute(
                        "SELECT payload FROM jobs ORDER BY seq DESC"
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT payload FROM jobs ORDER BY seq DESC LIMIT ?",
                        (max(0, int(limit)),),
                    ).fetchall()
                out: list[dict[str, Any]] = []
                for (raw,) in rows:
                    obj = _decode_payload(raw)
                    if obj is not None:
                        out.append(obj)
                return out
            finally:
                conn.close()
