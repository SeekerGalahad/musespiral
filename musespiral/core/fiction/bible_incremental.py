"""StoryBible 增量追更拆书 L1 纯规则（Phase 2C）。

纯数据与确定性哈希比对（零 I/O、零 LLM、零厂商方言）：
- 按章节内容 SHA-256 与提示词版本（prompt_hash）比对既有单章账本，将当前章节列表划分为
  ``unchanged``（可跳过旧章）/ ``added``（新增章）/ ``modified``（正文或提示词已变/曾降级章）。
- 输出结构化 ``ChapterLedgerDiff``，供 ``bible_service.plan()`` 精准估算省下的 Phase 1 抽取比例。
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .story_bible import LEDGER_LIST_FIELDS

__all__ = [
    "ChapterLedgerDiff",
    "chapter_content_sha256",
    "diff_chapter_ledger",
    "filter_pending_chapters",
]


def chapter_content_sha256(text: str) -> str:
    """单章正文 SHA-256 摘要（与 Phase 1 ``source_sha256`` 口径一致）。"""
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _is_valid_cached_ledger(
    ledger: Mapping[str, Any],
    *,
    source_sha256: str,
    prompt_hash: str,
) -> bool:
    if ledger.get("degraded") is True:
        return False
    if str(ledger.get("source_sha256") or "") != source_sha256:
        return False
    if prompt_hash and str(ledger.get("prompt_hash") or "") != prompt_hash:
        return False
    return all(isinstance(ledger.get(field), list) for field in LEDGER_LIST_FIELDS)


@dataclass(frozen=True)
class ChapterLedgerDiff:
    """既有账本与当前连载正文的增量差异结果。"""

    incremental: bool
    total_chapters: int
    unchanged: tuple[int, ...]
    added: tuple[int, ...]
    modified: tuple[int, ...]
    skipped_chapters: int
    delta_chapters: int
    estimated_saved_ratio: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "incremental": self.incremental,
            "total_chapters": self.total_chapters,
            "unchanged_chapters": list(self.unchanged),
            "added_chapters": len(self.added),
            "modified_chapters": len(self.modified),
            "skipped_chapters": self.skipped_chapters,
            "delta_chapters": self.delta_chapters,
            "estimated_saved_ratio": self.estimated_saved_ratio,
        }


def diff_chapter_ledger(
    existing_ledgers: Iterable[Mapping[str, Any]],
    current_chapters: Iterable[tuple[int, str]],
    *,
    prompt_hash: str = "",
    incremental: bool = True,
) -> ChapterLedgerDiff:
    """比对既有单章账本与当前章节正文，产出增量追更差异（确定性纯函数）。"""
    by_chapter: dict[int, Mapping[str, Any]] = {}
    for row in existing_ledgers:
        if isinstance(row, Mapping) and isinstance(row.get("chapter"), int):
            by_chapter[int(row["chapter"])] = row

    unchanged: list[int] = []
    added: list[int] = []
    modified: list[int] = []
    total = 0

    for raw_idx, text in current_chapters:
        idx = int(raw_idx)
        total += 1
        prev = by_chapter.get(idx)
        if prev is None:
            added.append(idx)
            continue
        sha = chapter_content_sha256(text)
        if _is_valid_cached_ledger(prev, source_sha256=sha, prompt_hash=prompt_hash):
            unchanged.append(idx)
        else:
            modified.append(idx)

    inc = bool(incremental)
    skipped = len(unchanged) if inc else 0
    delta = (len(added) + len(modified)) if inc else total
    ratio = round(skipped / total, 4) if total > 0 else 0.0

    return ChapterLedgerDiff(
        incremental=inc,
        total_chapters=total,
        unchanged=tuple(unchanged),
        added=tuple(added),
        modified=tuple(modified),
        skipped_chapters=skipped,
        delta_chapters=delta,
        estimated_saved_ratio=ratio,
    )


def filter_pending_chapters(
    current_chapters: Iterable[tuple[int, str]],
    diff: ChapterLedgerDiff,
) -> list[tuple[int, str]]:
    """根据 ``ChapterLedgerDiff`` 过滤出需要进入 Phase 1 抽取的待处理章节列表。"""
    if not diff.incremental:
        return [(int(i), str(t)) for i, t in current_chapters]
    skip_set = set(diff.unchanged)
    return [(int(i), str(t)) for i, t in current_chapters if int(i) not in skip_set]
