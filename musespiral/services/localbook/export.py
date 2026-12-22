"""本地书架素材化与整书聚合包：create_book_bundle 与 localbook_fetch job。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Sequence

from ...core.localbook.reader import slice_chapter
from ...core.materials import model as material_model
from ...jobs.store import now_iso as _now_iso
from .. import materials_service
from .query import _load_chapters, _load_meta, _read_chapter
from .storage import (
    BOOK_BUNDLE_MAX_CHAPTERS,
    EXCERPT_CHARS,
    LOCALBOOK_SOURCE_ID,
    LOCALBOOK_URI_SCHEME,
    LocalBookError,
    MAX_MATERIALIZE_CHAPTERS,
    _BUNDLE_EXCERPT_CHARS,
    _BUNDLE_TEXT_CAP,
    _LOCALBOOK_WRITE_LOCK,
    read_book_text,
)


def _make_book_bundle_material(
    book_meta: dict[str, Any], chapters: list[dict[str, Any]], *, fetched_at: str
) -> dict[str, Any]:
    """本地书 → 整书聚合包素材行（type=text + meta.sub_type=book_bundle）。"""
    path = Path(str(book_meta.get("path") or ""))
    text, _info = read_book_text(path)
    total = len(chapters)
    rows = chapters[:BOOK_BUNDLE_MAX_CHAPTERS]
    bundle_chapters = [
        {
            "index": int(ch["n"]),
            "title": str(ch.get("title") or ""),
            "start": int(ch.get("start") or 0),
            "end": int(ch.get("end") or 0),
            "chars": max(0, int(ch.get("end") or 0) - int(ch.get("start") or 0)),
        }
        for ch in rows
    ]
    title = str(book_meta.get("title") or "")
    lines = [
        f"# 《{title}》整书聚合包",
        f"- 作者：{book_meta.get('author') or '未知'}",
        "- 来源：本地书架",
        f"- 章节数：{total} 章",
        f"- 总字数：{len(text)}",
        "",
        "## 目录索引",
    ]
    for ch in rows[:200]:
        lines.append(f"- 第 {ch['n']} 章 {ch.get('title') or ''}")
    if total > 200:
        lines.append(f"- ……其余 {total - 200} 章见原书")
    lines.append("")
    lines.append("## 前三章摘录")
    for ch in chapters[:3]:
        sliced = slice_chapter(text, int(ch.get("start") or 0), int(ch.get("end") or 0))
        excerpt = str(sliced["content"])[:_BUNDLE_EXCERPT_CHARS].strip()
        lines.append(f"### 第 {ch['n']} 章 {ch.get('title') or ''}\n{excerpt}")
    body = "\n".join(lines)[:_BUNDLE_TEXT_CAP]
    meta = {
        "sub_type": "book_bundle",
        "is_book_root": True,
        "book": {
            "name": title,
            "author": str(book_meta.get("author") or ""),
            "source_name": "本地书架",
            "chapter_index": 0,
            "chapter_title": "整书聚合包",
            "original_chars": len(text),
            "distilled": False,
            "local_book_id": book_meta["id"],
            "format": str(book_meta.get("format") or ""),
            "total_chapters": total,
            "cached_chapters": total,
        },
        "bundle_chapters": bundle_chapters,
    }
    return material_model.make_material(
        mtype="text",
        source_id=LOCALBOOK_SOURCE_ID,
        uri=f"{LOCALBOOK_URI_SCHEME}:{book_meta['id']}#bundle",
        title=f"《{title or '本地书'}》整书聚合包（{total} 章）",
        license="UNKNOWN",
        payload={"text": body, "meta": meta},
        provenance={
            "chain": [{"from_id": f"{LOCALBOOK_URI_SCHEME}:{book_meta['id']}", "op": "adopt"}],
            "derived_from": [],
        },
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=fetched_at,
    )


def create_book_bundle(book_id: str) -> dict[str, Any]:
    """整书聚合包（同步零 LLM）→ `{created, dedup, material_id}`。"""
    meta = _load_meta(book_id)
    chapters = _load_chapters(book_id)
    if not chapters:
        raise LocalBookError(f"本书无章节可聚合（请先重解析）: {book_id!r}")
    row = _make_book_bundle_material(meta, chapters, fetched_at=_now_iso())
    with _LOCALBOOK_WRITE_LOCK:
        existing = materials_service.get_material(row["id"])
        if existing is not None:
            return {"created": True, "dedup": True, "material_id": existing["id"]}
        try:
            saved = materials_service.add_material(row)
        except ValueError as exc:
            if "immutable" in str(exc):
                return {"created": True, "dedup": True, "material_id": row["id"]}
            raise
    return {"created": True, "dedup": False, "material_id": saved["id"]}


def _excerpt(content: str) -> str:
    """摘录：压空白后取前 EXCERPT_CHARS 字符。"""
    flat = re.sub(r"\s+", " ", content).strip()
    return flat[:EXCERPT_CHARS]


def _make_chapter_material(
    *,
    book_meta: dict[str, Any],
    n: int,
    title: str,
    content: str,
    fetched_at: str,
    case: dict[str, Any],
) -> dict[str, Any]:
    """一章一条素材（type=text，uri=`localbook:<id>#<n>`，payload 只放摘录）。"""
    meta = {
        "local_book": {
            "id": book_meta["id"],
            "title": book_meta.get("title", ""),
            "author": book_meta.get("author", ""),
            "chapter_n": n,
            "chapter_title": title,
            "chars": len(content),
            "path": book_meta.get("path", ""),
            "charset": book_meta.get("charset", ""),
        },
        "case": case,
    }
    return material_model.make_material(
        mtype="text",
        source_id=LOCALBOOK_SOURCE_ID,
        uri=f"{LOCALBOOK_URI_SCHEME}:{book_meta['id']}#{n}",
        title=f"《{book_meta.get('title') or '本地书'}》第 {n} 章 {title}".strip(),
        license="UNKNOWN",
        payload={
            "local_book_id": book_meta["id"],
            "chapter_n": n,
            "chars": len(content),
            "excerpt": _excerpt(content),
            "meta": meta,
        },
        provenance={
            "chain": [{"from_id": f"{LOCALBOOK_URI_SCHEME}:{book_meta['id']}:{n}", "op": "adopt"}],
            "derived_from": [],
        },
        triage={"read": False, "starred": False, "enabled": False, "tags": []},
        fetched_at=fetched_at,
    )


def run_fetch(
    book_id: str,
    chapter_numbers: Sequence[int],
    *,
    case: dict[str, Any] | None = None,
    on_phase=None,
    should_stop=None,
) -> dict[str, Any]:
    """job 执行体：逐章现读现切 → 素材落库（幂等同章 skip）。"""
    meta = _load_meta(book_id)
    chapters = _load_chapters(book_id)
    total = len(chapter_numbers)
    fetched_at = _now_iso()
    added_ids: list[str] = []
    skipped: list[int] = []
    failed: list[dict[str, Any]] = []
    for i, n in enumerate(chapter_numbers, 1):
        if should_stop is not None and should_stop():
            break
        if on_phase is not None:
            on_phase(f"选章入素材库 {i}/{total} 第 {n} 章")
        try:
            sliced = _read_chapter(meta, chapters, int(n))
        except LocalBookError as exc:
            failed.append({"n": int(n), "error": str(exc)})
            continue
        row = _make_chapter_material(
            book_meta=meta,
            n=int(n),
            title=sliced["title"],
            content=sliced["content"],
            fetched_at=fetched_at,
            case=case or {},
        )
        if materials_service.get_material(row["id"]) is not None:
            skipped.append(int(n))
            continue
        try:
            saved = materials_service.add_material(row)
        except ValueError as exc:
            if "immutable" in str(exc):
                skipped.append(int(n))
                continue
            failed.append({"n": int(n), "error": str(exc)})
            continue
        added_ids.append(saved["id"])
    return {
        "ok": True,
        "status": "done",
        "book": {"id": book_id, "title": meta.get("title", "")},
        "chapters_total": total,
        "added_n": len(added_ids),
        "skipped_n": len(skipped),
        "skipped": sorted(set(skipped)),
        "failed": failed,
        "materials": added_ids,
    }


def job_fn(
    book_id: str,
    chapter_numbers: list[int],
    *,
    case: dict[str, Any] | None = None,
    runner: Any = None,
) -> Any:
    """把一次选章素材化包成 jobs 闭包（kind=localbook_fetch）。"""

    def _run(job_id: str) -> dict[str, Any]:
        def _phase(text: str) -> None:
            if runner is not None:
                runner.set_phase(job_id, text)

        def _stop() -> bool:
            return bool(runner is not None and runner.is_cancelled(job_id))

        return run_fetch(
            book_id, chapter_numbers, case=case, on_phase=_phase, should_stop=_stop
        )

    return _run


def _check_chapter_numbers(chapters: Any) -> list[int]:
    """入参章号校验：非空、整数、≤ 上限、去重保序。"""
    if not isinstance(chapters, (list, tuple)) or not chapters:
        raise LocalBookError("缺少必填字段 chapters（非空章号数组）")
    out: list[int] = []
    seen: set[int] = set()
    for i, value in enumerate(chapters):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise LocalBookError(f"chapters[{i}] 必须是 ≥1 的整数: {value!r}")
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    if len(out) > MAX_MATERIALIZE_CHAPTERS:
        raise LocalBookError(
            f"章节数超上限：{len(out)} 章（单次 ≤{MAX_MATERIALIZE_CHAPTERS} 章，更多请分批）"
        )
    return out


def submit_to_runner(
    runner: Any,
    book_id: str,
    chapters: Any,
    *,
    case: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """提交一次素材化 job（kind=localbook_fetch）→ `{job_id, chapters}`。"""
    meta = _load_meta(book_id)
    numbers = _check_chapter_numbers(chapters)
    path = Path(str(meta.get("path") or ""))
    if not path.is_file():
        raise LocalBookError(f"原文件已不可读（可能被移动/删除）: {meta.get('path')}")
    fn = job_fn(book_id, numbers, case=case, runner=runner)
    job_id = runner.submit(
        "localbook_fetch",
        {"id": book_id, "chapters": numbers, "book": {"name": meta.get("title", "")}},
        fn,
    )
    return {"job_id": job_id, "chapters": numbers}
