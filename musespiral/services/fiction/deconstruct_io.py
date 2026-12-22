"""拆书实验室 · 常量、异常与磁盘 IO 子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write

JOB_KIND = "fiction_deconstruct"
TASK = "chapter_digest"
TASK_MAP = "fiction_deconstruct_map"
TASK_ARC = "fiction_deconstruct_arc"
TASK_REDUCE = "fiction_deconstruct_reduce"

DECONSTRUCT_DIR = "_deconstruct"
TEMPLATES_SUBDIR = "templates"
CHAPTERS_SUBDIR = "chapters"
BOOKS_CACHE_SUBDIR = "books"
ARCS_SUBDIR = "arcs"
MANIFEST_FILE = "manifest.json"
SOURCE_FILE = "source.md"
INDEX_FILE = "index.json"
REPORT_FILE = "report.md"
BEATS_CANDIDATE_FILE = "beats_candidate.yaml"

MODES: tuple[str, ...] = ("classic", "funnel", "auto")

DEFAULT_MAX_CHAPTERS = 10
HARD_MAX_CHAPTERS = 30
FUNNEL_HARD_MAX_CHAPTERS = 5000
MIN_CHAPTER_CHARS = 100
MAX_PROMPT_CHARS = 30_000
MAP_PROMPT_MAX_CHARS = 4_000
REDUCE_GOLD_MAX_CHARS = 4_000
REDUCE_PEAK_TOP_K = 10
REDUCE_TIMEOUT_SECONDS = 180

DEFAULT_TEMPERATURE = 0.4
RETRY_TEMPERATURE = 0.2
FUNNEL_MAP_TEMPERATURE = 0.3
FUNNEL_MAP_RETRY_TEMPERATURE = 0.1
_RAW_CAP = 20_000

_ENCODING = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RUN_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


class DeconstructError(ValueError):
    """拆书请求不合法（表现层 400）。"""


class TemplateExistsError(DeconstructError):
    """模板重名（模板只增不改；要改就换新名）。"""


class DeconstructBusyError(RuntimeError):
    """同一次拆解已有 job 在跑（表现层 409）。"""


class RunNotFoundError(LookupError):
    """拆解 run 不存在（表现层 404）。"""


class ChapterBeatsError(RuntimeError):
    """单章两次输出都无法解析成合法节拍表（该章 failed，原始输出随异常带回）。"""

    def __init__(self, message: str, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw


def deconstruct_root(root: str | Path) -> Path:
    """应用级拆书工作区 `<root>/_deconstruct/`（不挂在任何书目录下）。"""
    return Path(root) / DECONSTRUCT_DIR


def templates_dir(root: str | Path) -> Path:
    """跨书共享的 Beat 模板目录 `<root>/_deconstruct/templates/`。"""
    return deconstruct_root(root) / TEMPLATES_SUBDIR


def _run_dir(root: str | Path, run_id: str) -> Path:
    """run 目录；run_id 先过 ULID 形状门（拒绝任何路径段穿越）。"""
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise DeconstructError(f"缺少合法字段 run_id（26 位 ULID）: {run_id!r}")
    return deconstruct_root(root) / run_id


def new_run_id(root: str | Path | None = None) -> str:
    """新 run id（26 字符 ULID）；给出 root 时重试到目录不冲突。"""
    while True:
        ts = int(time.time() * 1000) & ((1 << 48) - 1)
        raw = (ts << 80) | secrets.randbits(80)
        run_id = "".join(_ENCODING[(raw >> shift) & 0x1F] for shift in range(130 - 5, -1, -5))
        if root is None or not _run_dir(root, run_id).exists():
            return run_id


def _book_cache_dir(root: str | Path, book_hash: str) -> Path:
    """跨 run 共享的内容寻址缓存目录 `<root>/_deconstruct/books/<book_hash>/`。"""
    return deconstruct_root(root) / BOOKS_CACHE_SUBDIR / book_hash


def _write_yaml(path: Path, data: Mapping[str, Any]) -> None:
    """原子写 YAML（UTF-8，不重排键序）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False)
    _atomic_write(path, text.encode("utf-8"))


def _read_yaml(path: Path) -> Any:
    """读 YAML；缺失/损坏 → None（读面宽容）。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None


def _write_json(path: Path, data: Any) -> None:
    """原子写 JSON（indent=1：人可读、体积可控）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _read_json(path: Path) -> Any:
    """读 JSON；坏文件/缺失 → None（读面宽容）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _str(value: Any) -> str:
    """可选文本字段 → 去空白 str（非字符串一律当缺省）。"""
    return value.strip() if isinstance(value, str) else ""


def _load_manifest(root: str | Path, run_id: str) -> dict[str, Any]:
    """读 manifest；缺失/坏文件 → RunNotFoundError（表现层 404）。"""
    data = _read_json(_run_dir(root, run_id) / MANIFEST_FILE)
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        raise RunNotFoundError(f"拆解任务不存在（先 plan）: {run_id}")
    return data


def _counts(chapters: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """done/failed/skipped 三计数（manifest 与 job result 共用）。"""
    counts = {"done": 0, "failed": 0, "skipped": 0}
    for ch in chapters:
        status = str(ch.get("status") or "")
        if status in counts:
            counts[status] += 1
    return counts


def _rel_run_dir(run_id: str) -> str:
    """run 目录的 root 相对路径（result 里不放绝对路径）。"""
    return f"{DECONSTRUCT_DIR}/{run_id}"


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
