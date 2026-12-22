"""materials.jsonl 压缩维护（P0-3b，正典=docs/项目方案/musespiral/musespiral-
拆书与素材架构补强-P0P1-详细设计-2026-12-10.md §3.2 B2）——追加式素材库的
确定性压实。

追加式 JSONL 的代价是历史行堆积：同一素材的每次分诊（update_triage 追加
全量新行）、重复写入都留在文件里，读侧靠「同 id 末次胜出」合并。本模块把
文件压回终态（每 id 一行：活跃素材终态行或唯一墓碑行），消除的只是历史
冗余行——读面结果（list_materials/deleted_ids/get_detail）逐字段不变。

纪律（详见设计 §2.3/§2.5）：
  - 与 crud 写面共用 ``crud._WRITE_LOCK``：压缩的「读→备份→原子替换」
    全程持锁，窗口内并发 _append 不丢失（防丢更新——压缩唯一真正的
    并发风险）；
  - 备份先行：替换前复制原文件为 ``materials.jsonl.bak.<YYYYMMDD-HHMMSS>``
    （同秒冲突追加 -N 序号），滚动只保最近 ``MAX_COMPACT_BACKUPS`` 份
    （文件名字典序=时间序，与 F43 版本池同约定）；
  - 落盘走 ``infra.storage.filesystem.atomic_write_bytes``——半写不损坏
    原库；阈值不达（且非 force）零写盘。
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from ... import config
from ...core.materials import model
from ...infra.storage.filesystem import atomic_write_bytes
from ...infra.storage.jsonl import read_rows as _jsonl_rows
from .crud import MATERIALS_DIR, MATERIALS_FILE, _WRITE_LOCK, invalidate_index_cache

__all__ = ["MAX_COMPACT_BACKUPS", "compact_materials"]

# 滚动保留的 .bak 备份数
MAX_COMPACT_BACKUPS = 5
# 备份文件名前缀：materials.jsonl.bak.
_BAK_PREFIX = MATERIALS_FILE + ".bak."


def _final_rows(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """读序合并后的终态行（按各 id 末次出现位置排序——保持原文件序）+ 索引。

    normalize_material（宽容归一）+ merge_rows（同 id 末次胜出）与读面
    _read_index 完全同口径；坏行（归一 None）就此淘汰——读侧本来也不可见。
    """
    normalized = [n for n in (model.normalize_material(r) for r in rows) if n is not None]
    index = model.merge_rows(normalized)
    last_pos: dict[str, int] = {}
    for pos, row in enumerate(normalized):
        last_pos[row["id"]] = pos
    kept = [index[mid] for mid in sorted(last_pos, key=lambda mid: last_pos[mid])]
    return kept, index


def _make_backup(path: Path) -> Path:
    """复制原文件为 .bak.<YYYYMMDD-HHMMSS>（同秒冲突追加 -N 序号）。"""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{_BAK_PREFIX}{ts}")
    seq = 0
    while bak.exists():
        seq += 1
        bak = path.with_name(f"{_BAK_PREFIX}{ts}-{seq}")
    shutil.copy2(path, bak)
    return bak


def _rotate_backups(directory: Path) -> None:
    """滚动清理：只保最近 MAX_COMPACT_BACKUPS 份 .bak.*（名字典序=时间序）。"""
    baks = sorted(directory.glob(_BAK_PREFIX + "*"))
    for old in baks[:-MAX_COMPACT_BACKUPS]:
        old.unlink(missing_ok=True)


def compact_materials(
    home_dir: Path | None = None,
    *,
    min_ratio: float = 2.0,
    force: bool = False,
) -> dict[str, Any]:
    """压缩 materials.jsonl 历史冗余行（每 id 留终态行；墓碑不丢）。

    - 路径：home_dir 显式传入，缺省走 config.home_dir()（随
      MUSESPIRAL_HOME——测试与多实例隔离同款惯例）；
    - 阈值：非 force 且 raw_lines < max(100, len(kept) * min_ratio) 时
      跳过（小库零收益不动盘）；
    - 墓碑语义：已删 id 的唯一终态墓碑行保留——add_many 的「已删素材
      重采不复活」依赖墓碑在册；
    - 不变量：压缩前后 list_materials()/deleted_ids()/get_detail(mid)
      逐字段相等（读序合并同口径保证）。
    """
    base = (Path(home_dir) if home_dir is not None else config.home_dir()) / MATERIALS_DIR
    path = base / MATERIALS_FILE
    if not path.exists():
        return {"ok": True, "compacted": False, "reason": "empty", "raw_lines": 0, "active_count": 0}
    with _WRITE_LOCK:
        rows = _jsonl_rows(path)
        raw_lines = len(rows)
        kept, index = _final_rows(rows)
        active, _deleted = model.split_active(index)
        active_count = len(active)
        if not force and raw_lines < max(100, len(kept) * min_ratio):
            return {
                "ok": True,
                "compacted": False,
                "reason": "below_threshold",
                "raw_lines": raw_lines,
                "active_count": active_count,
            }
        before_bytes = path.stat().st_size
        payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept).encode("utf-8")
        bak_path = _make_backup(path)
        _rotate_backups(path.parent)
        atomic_write_bytes(path, payload)
        invalidate_index_cache()
        return {
            "ok": True,
            "compacted": True,
            "before_lines": raw_lines,
            "after_lines": len(kept),
            "active_count": active_count,
            "bytes_saved": max(0, before_bytes - len(payload)),
            "backup": bak_path.name,
        }
