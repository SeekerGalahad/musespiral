"""拆书实验室 · 书源解析与章节读取子模块（从 deconstruct_service.py 拆出，ENG-02）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from ...core.booksource.clean import clean_chapter
from ...core.fiction.deconstruct import (
    DEFAULT_GOLD_COUNT,
    DEFAULT_PEAK_RATIO,
    TierTag,
)
from ...core.localbook import chapters as lb_chapters
from ...core.localbook.reader import slice_chapter
from ...core.tree.count import count_chars
from ...infra.bookengine import BookEngineUnavailable
from ...infra.engine_select import get_engine_client
from .deconstruct_io import (
    DEFAULT_MAX_CHAPTERS,
    FUNNEL_HARD_MAX_CHAPTERS,
    HARD_MAX_CHAPTERS,
    MODES,
    DeconstructError,
    _str,
)


def _source_of(payload: Mapping[str, Any]) -> dict[str, Any]:
    """请求载荷 → 来源描述（§1.2 二选一）；形状非法 → DeconstructError。"""
    kind = _str(payload.get("source"))
    if not kind:
        kind = "local" if _str(payload.get("book_id")) else "bookengine"
    if kind == "bookengine":
        source_url = _str(payload.get("sourceUrl"))
        book_url = _str(payload.get("bookUrl"))
        if not source_url or not book_url:
            raise DeconstructError("书源拆解需要 sourceUrl 与 bookUrl（缺失任何一个都没有书）")
        return {
            "kind": "bookengine",
            "sourceUrl": source_url,
            "bookUrl": book_url,
            "label": _str(payload.get("title")) or book_url,
        }
    if kind == "local":
        from . import deconstruct_service as svc
        book_id = _str(payload.get("book_id"))
        if not book_id:
            raise DeconstructError("本地拆解需要 book_id（先经书架导入 TXT）")
        meta = svc._local_meta(book_id)
        return {
            "kind": "local",
            "book_id": book_id,
            "path": str(meta.get("path") or ""),
            "label": str(meta.get("title") or book_id),
        }
    raise DeconstructError(f"未知来源类型: {kind!r}（可选 bookengine / local）")


def _local_meta(book_id: str) -> dict[str, Any]:
    """本地书架单书 meta（缺失/原文件被移走 → DeconstructError）。"""
    from . import deconstruct_service as svc

    try:
        info = svc.localbook_service.book_info(book_id)
    except svc.localbook_service.LocalBookError as exc:
        raise DeconstructError(str(exc)) from None
    if not info.get("file_ok"):
        raise DeconstructError(
            f"本地书原文件已不可读（被移动/删除）: {info['book'].get('path')}"
            "——拆解需要真实文件，不给陈旧快照"
        )
    return dict(info["book"])


def _local_rule(meta: Mapping[str, Any]) -> dict[str, Any]:
    """书架 meta 的切章规则（自定义规则已覆盖内置同 id；未知 id → 内置首档）。"""
    from . import deconstruct_service as svc

    rules = svc.localbook_service.all_rules().get("rules") or []
    wanted = str(meta.get("rule") or "")
    for row in rules:
        if isinstance(row, dict) and row.get("id") == wanted:
            return dict(row)
    return dict(rules[0]) if rules else {}


def _max_chapters(payload_value: Any) -> int:
    """经典模式章数上限（缺省 10；1..30）。"""
    if payload_value is None:
        return DEFAULT_MAX_CHAPTERS
    if isinstance(payload_value, bool) or not isinstance(payload_value, int) or payload_value <= 0:
        raise DeconstructError("max_chapters 必须是正整数")
    if payload_value > HARD_MAX_CHAPTERS:
        raise DeconstructError(
            f"max_chapters 超过硬上限 {HARD_MAX_CHAPTERS}（先拆首卷就够看出配方）"
        )
    return payload_value


def _resolve_mode_and_limit(payload: Mapping[str, Any]) -> tuple[str, int]:
    """解析拆书模式与章数上限 → `(effective_mode, max_chapters)`。"""
    raw_mode = _str(payload.get("mode")) or "auto"
    if raw_mode not in MODES:
        raise DeconstructError(f"未知 mode: {raw_mode!r}（可选 classic / funnel / auto）")
    raw_max = payload.get("max_chapters")
    if raw_mode == "classic":
        return "classic", _max_chapters(raw_max)
    if raw_mode == "funnel":
        if raw_max is None:
            return "funnel", 0
        if isinstance(raw_max, bool) or not isinstance(raw_max, int) or raw_max < 0:
            raise DeconstructError("funnel 模式下 max_chapters 必须是非负整数（0 表示整本）")
        if raw_max > FUNNEL_HARD_MAX_CHAPTERS:
            raise DeconstructError(f"max_chapters 超过硬上限 {FUNNEL_HARD_MAX_CHAPTERS}")
        return "funnel", raw_max
    if raw_max is None:
        return "classic", DEFAULT_MAX_CHAPTERS
    if isinstance(raw_max, bool) or not isinstance(raw_max, int) or raw_max < 0:
        raise DeconstructError("max_chapters 必须是非负整数")
    if 1 <= raw_max <= HARD_MAX_CHAPTERS:
        return "classic", raw_max
    if raw_max == 0 or raw_max <= FUNNEL_HARD_MAX_CHAPTERS:
        return "funnel", raw_max
    raise DeconstructError(f"max_chapters 超过硬上限 {FUNNEL_HARD_MAX_CHAPTERS}")


_VOLUME_HEADER_RE = None


def _is_empty_volume_header(title: str, chars: int) -> bool:
    """0 字的卷/部/篇/集分卷标头（如「第一卷」）不占正文章节槽位。"""
    import re

    global _VOLUME_HEADER_RE
    if _VOLUME_HEADER_RE is None:
        _VOLUME_HEADER_RE = re.compile(r"^第\s*[0-9一二三四五六七八九十百千万两零〇]+\s*[卷集部篇]")
    return chars == 0 and bool(_VOLUME_HEADER_RE.match(title.strip()))


def _describe_local(meta: Mapping[str, Any], max_chapters: int) -> tuple[str, str, list[dict[str, Any]]]:
    """本地 TXT → (structure, notes, 章节描述行)；整书只读一次。"""
    from . import deconstruct_service as svc

    path = Path(str(meta.get("path") or ""))
    try:
        text, _info = svc.localbook_service.read_book_text(path)
    except OSError as exc:
        raise DeconstructError(f"本地书读取失败: {exc}") from None
    chapters, structure, hits = lb_chapters.parse_with_rule(text, _local_rule(meta))
    rows: list[dict[str, Any]] = []
    for ch in chapters:
        sliced = slice_chapter(text, int(ch["start"]), int(ch["end"]))
        title = str(ch["title"])
        chars = count_chars(sliced["content"])
        if structure == "chapters" and _is_empty_volume_header(title, chars):
            continue
        rows.append(
            {
                "index": len(rows) + 1,
                "title": title,
                "start": int(ch["start"]),
                "end": int(ch["end"]),
                "chars": chars,
            }
        )
        if max_chapters > 0 and len(rows) >= max_chapters:
            break
    if not rows:
        raise DeconstructError("本地书切不出任何章节（文件为空？）")
    if structure == "chapters":
        return "chapters", "", rows
    notes = (
        f"未识别章节结构（四族正则命中 {hits} 章 < 3），已按 "
        f"{lb_chapters.DEFAULT_CHUNK_CHARS} 字切块——节拍边界不可靠，模板质量自行判断"
    )
    return "fallback_chunks", notes, rows


def _describe_engine(source: Mapping[str, Any], max_chapters: int) -> tuple[str, str, list[dict[str, Any]]]:
    """bookengine 书源 → (structure, notes, 章节描述行)；不可达即失败（§六）。"""
    from . import deconstruct_service as svc
    client = svc.get_engine_client()
    source_url, book_url = source["sourceUrl"], source["bookUrl"]
    try:
        toc = client.toc(source_url, book_url)
    except BookEngineUnavailable as exc:
        raise DeconstructError(f"书源不可达（目录取不到）: {exc}") from None
    chapters = [c for c in (toc.get("chapters") or []) if isinstance(c, dict) and c.get("url")]
    if not chapters:
        raise DeconstructError("书源目录为空（这本书没有可拆的章节）")
    rows: list[dict[str, Any]] = []
    for i, ch in enumerate(chapters[:max_chapters], 1):
        try:
            payload = client.content(source_url, book_url, str(ch["url"]))
        except BookEngineUnavailable as exc:
            raise DeconstructError(f"书源不可达（取第 {i} 章正文失败）: {exc}") from None
        text = clean_chapter(str(payload.get("content") or ""))
        rows.append(
            {
                "index": i,
                "title": str(ch.get("title") or f"第 {i} 章"),
                "url": str(ch["url"]),
                "chars": count_chars(text),
            }
        )
    if len(chapters) < 3:
        return (
            "fallback_chunks",
            f"书源目录只有 {len(chapters)} 章（< 3）——节拍边界参考价值有限",
            rows,
        )
    return "chapters", "", rows


def _sampling_from_tags(tags: Sequence[TierTag], arcs_count: int) -> dict[str, int]:
    """TierTag 列表 + 单元数 → sampling 摘要。"""
    gold = sum(1 for t in tags if t.tier == "gold")
    peak = sum(1 for t in tags if t.tier == "peak")
    body = sum(1 for t in tags if t.tier == "body")
    return {
        "gold_chapters": gold,
        "peak_chapters": peak,
        "body_chapters": body,
        "raptor_arcs": arcs_count,
    }


def _estimate_sampling(total: int) -> dict[str, int]:
    """按章数确定性估算 sampling（bookengine funnel 仅拉 TOC 时用）。"""
    if total <= 0:
        return {"gold_chapters": 0, "peak_chapters": 0, "body_chapters": 0, "raptor_arcs": 0}
    gold = min(DEFAULT_GOLD_COUNT, total)
    rem = max(0, total - gold)
    peak = min(rem, max(1, round(total * DEFAULT_PEAK_RATIO))) if rem > 0 else 0
    body = max(0, total - gold - peak)
    arcs = max(1, round(total / 20))
    return {
        "gold_chapters": gold,
        "peak_chapters": peak,
        "body_chapters": body,
        "raptor_arcs": arcs,
    }


def _parse_chapter_range(payload: Mapping[str, Any]) -> tuple[int | None, int | None]:
    """校验可选 chapter_start / chapter_end（1 基正整数，start <= end）。"""
    out: list[int | None] = []
    for key in ("chapter_start", "chapter_end"):
        raw = payload.get(key)
        if raw is None:
            out.append(None)
            continue
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
            raise DeconstructError(f"{key} 必须是正整数")
        out.append(raw)
    if out[0] is not None and out[1] is not None and out[0] > out[1]:
        raise DeconstructError(f"chapter_start({out[0]}) 不能大于 chapter_end({out[1]})")
    return out[0], out[1]


def _read_local_text(source: Mapping[str, Any]) -> str:
    """整书读一次（本地来源；原文件被移走 → DeconstructError）。"""
    from . import deconstruct_service as svc

    meta = svc._local_meta(str(source["book_id"]))
    try:
        text, _info = svc.localbook_service.read_book_text(Path(str(meta.get("path") or "")))
    except OSError as exc:
        raise DeconstructError(f"本地书读取失败: {exc}") from None
    return text


def _chapter_text(
    source: Mapping[str, Any], row: Mapping[str, Any], local_text: str | None
) -> str:
    """取单章正文（本地按偏移现切；书源现取 + 清洗）。失败 = 该章 failed。"""
    if source.get("kind") == "local":
        if local_text is None:
            raise DeconstructError("本地书正文未载入")
        sliced = slice_chapter(local_text, int(row.get("start") or 0), int(row.get("end") or 0))
        return str(sliced["content"])
    from . import deconstruct_service as svc
    client = svc.get_engine_client()
    try:
        payload = client.content(
            str(source["sourceUrl"]), str(source["bookUrl"]), str(row.get("url") or "")
        )
    except BookEngineUnavailable as exc:
        raise DeconstructError(f"书源不可达（该章取文失败）: {exc}") from None
    return clean_chapter(str(payload.get("content") or ""))
