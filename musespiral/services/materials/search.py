"""materials 包：search（查询谓词 + 发现页评分现算 + drafted 推导）。

原 materials_service.py 按 ARCH-2 拆出的查询簇：query（全参数正交 AND
——分诊 + 类型/子类型/源/标签/集合 + 词面搜索谓词，F62/F63/F64/N-2/N-4
扩展都在）、query_scored（F56 发现页收编后端：查询 + 评分现算 + drafted
推导 + total 截断可见性契约）、_kb_root_for_scoring/_score_kb_material/
_sort_scored（评分现算三助手）、_sort_recent（闭环收口 C1 起的默认序：
fetched_at 降序，score 只作并列次序）与 drafted_uris/_frontmatter_source/is_drafted
（迁移件三：discovered.json 读侧兼容的骨架已生成推导面）。
"""
from __future__ import annotations

import base64
import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.discovery import scanner, scorer
from ...core.materials import confidence as confidence_mod  # N-4 低置信阈值单一权威
from ...core.materials import search as mat_search
from ...core.materials import triage  # core.materials.triage（域层分诊谓词）
from .crud import list_materials
from .triage import _confidence_of

# 轻载荷投影正文截断上限（覆盖前端 matPreview 120 字展示 + 空白折叠余量）
SLIM_TEXT_MAX = 240

# 创作域枚举（左轨按创作心智分组，与 sqlite_index / 前端 rail 严格对齐）
VALID_DOMAINS: tuple[str, ...] = ("books_bible", "kb", "media", "radar", "spark")


def domain_of(material: Mapping[str, Any]) -> str:
    """将单条素材映射到 5 大创作域之一（``other`` 表示不属特定域）。"""
    origin = material.get("origin") if isinstance(material.get("origin"), Mapping) else {}
    sid = str(origin.get("source_id") or "")
    uri = str(origin.get("uri") or "")
    mtype = str(material.get("type") or "")
    payload = material.get("payload") if isinstance(material.get("payload"), Mapping) else {}
    meta = payload.get("meta") if isinstance(payload.get("meta"), Mapping) else {}
    if sid in ("localbook", "book", "story_bible") or uri.startswith(("bible://", "book://")) or bool(meta.get("book")):
        return "books_bible"
    if sid == "kb":
        return "kb"
    if mtype in ("image", "video"):
        return "media"
    if mtype in ("radar_signal", "crawled", "link") or sid == "radarhub":
        return "radar"
    if meta.get("sub_type") == "spark" or mtype == "derived" or sid == "synthesis":
        return "spark"
    return "other"

# 内置来源友好展示名（未在 sources.json 显式注册时兜底）
_BUILTIN_SOURCE_LABELS: dict[str, str] = {
    "kb": "知识库",
    "spark": "灵感速记",
    "upload": "本地上传",
    "article": "文章反哺",
    "novel": "人物卡",
    "video": "视频素材",
    "ai_gen": "AI 生成",
    "localbook": "本地书架",
    "bookengine": "网络书源",
    "capture": "移动端捕获",
}

# drafted_uris 目录级 mtime/size 签名缓存（避免每次列表请求全扫 articles_root/*.md）
_DRAFTED_CACHE_LOCK = threading.RLock()
_DRAFTED_CACHE_MAX = 16
_DRAFTED_CACHE: dict[str, tuple[tuple[tuple[str, int, int], ...], frozenset[str]]] = {}


def encode_cursor(fetched_at: str, material_id: str, score: int | None = None) -> str:
    """编码 sort=recent 键集游标（Base64URL 无填充 JSON）。"""
    payload: dict[str, Any] = {"t": str(fetched_at or ""), "id": str(material_id)}
    if isinstance(score, int) and not isinstance(score, bool):
        payload["s"] = score
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(token: str) -> tuple[str, str, int | None]:
    """解码键集游标 → (fetched_at, id, score_or_none)；格式非法抛 ValueError。"""
    if not isinstance(token, str) or not token.strip():
        raise ValueError("cursor 不能为空")
    s = token.strip()
    pad = "=" * (-len(s) % 4)
    try:
        raw = base64.urlsafe_b64decode(s + pad)
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"cursor 格式无效: {token!r}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("t"), str) or not isinstance(data.get("id"), str) or not data["id"]:
        raise ValueError(f"cursor 缺少合法的 t/id 字段: {token!r}")
    score_val = data.get("s")
    score: int | None = None
    if score_val is not None:
        if isinstance(score_val, bool) or not isinstance(score_val, int):
            raise ValueError(f"cursor 的 s 字段必须是整数: {token!r}")
        score = score_val
    return data["t"], data["id"], score


def _after_cursor(item: dict[str, Any], cur_t: str, cur_id: str, cur_s: int | None) -> bool:
    """判定条目是否严格位于游标之后（与 _sort_recent 同序：fetched_at DESC → score DESC → id ASC）。"""
    item_t = str(item.get("fetched_at") or "")
    if item_t != cur_t:
        return item_t < cur_t
    if cur_s is not None:
        item_s = item["score"] if isinstance(item.get("score"), int) else -1
        if item_s != cur_s:
            return item_s < cur_s
    return str(item.get("id") or "") > cur_id


def _slim_material(row: dict[str, Any]) -> dict[str, Any]:
    """列表轻载荷投影：裁剪超长 payload.text，保留元信息与原文字符数，不改写缓存原对象。"""
    payload = row.get("payload")
    if isinstance(payload, dict):
        raw_text = payload.get("text")
        if isinstance(raw_text, str) and len(raw_text) > SLIM_TEXT_MAX:
            new_payload = dict(payload)
            new_payload["text"] = raw_text[:SLIM_TEXT_MAX]
            new_payload["text_truncated"] = True
            new_payload.setdefault("chars", len(raw_text))
            row["payload"] = new_payload
    return row


def query(
    *,
    starred: bool | None = None,
    read: bool | None = None,
    enabled: bool | None = None,
    mtype: str | None = None,
    sub_type: str | None = None,
    source_id: str | None = None,
    exclude_source: str | None = None,
    domain: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    collection: str | None = None,
    confidence: str | None = None,
) -> list[dict[str, Any]]:
    """素材查询（全参数正交 AND：分诊 + 类型/子类型/源/标签/集合 + 搜索谓词）。

    第二十一期扩展（F62/F63/F64）：tag=triage.tags 成员判定；collection=
    手工集合活跃成员集（集合不存在 → 空集，宽容读）；q=词面搜索（最后
    应用——先过滤后搜索谓词，正典 §二-F64）。
    N-2 扩展（2026-11-21）：sub_type=payload.meta.sub_type 判别——spark
    chip 筛选读 sub_type 而非 type（裁决：类型枚举不动，语义在 meta 内）；
    未携带 sub_type 键的存量素材在该过滤下天然不命中（普通 text 不受影响）。
    N-4 扩展（2026-11-21）：confidence='low' → triage.confidence 非 None 且
    < confidence.CONFIDENCE_LOW_THRESHOLD（0.5）——只筛「AI 给过低分」的；
    confidence=None（未自评）与 verified=true 的素材不命中（三态语义：
    低置信与已核验互斥）；枚举外取值 ValueError（400 呈现，不静默恒真）。
    """
    rows = triage.filter_materials(list_materials(), starred=starred, read=read, enabled=enabled)
    if mtype is not None:
        rows = [m for m in rows if m.get("type") == mtype]
    if sub_type is not None:
        rows = [
            m for m in rows
            if ((m.get("payload") or {}).get("meta") or {}).get("sub_type") == sub_type
        ]
    if source_id is not None:
        rows = [m for m in rows if (m.get("origin") or {}).get("source_id") == source_id]
    if exclude_source is not None:
        rows = [m for m in rows if (m.get("origin") or {}).get("source_id") != exclude_source]
    if domain is not None:
        if domain not in VALID_DOMAINS:
            raise ValueError(f"domain 只支持 {'/'.join(VALID_DOMAINS)}: {domain!r}")
        rows = [m for m in rows if domain_of(m) == domain]
    if tag is not None:
        rows = [m for m in rows if triage.matches(m, tags=tag)]
    if collection is not None:
        from .. import collections_service  # 函数体内导入（层内解耦）

        members = collections_service.active_member_ids(collection)
        rows = [m for m in rows if m["id"] in members]
    if confidence is not None:
        if confidence != "low":
            raise ValueError(f"confidence 只支持 'low' 筛选: {confidence!r}")
        rows = [
            m for m in rows
            if _confidence_of(m) is not None
            and _confidence_of(m) < confidence_mod.CONFIDENCE_LOW_THRESHOLD
            and not (m.get("triage") or {}).get("verified", False)
        ]
    if q:
        rows = [m for m in rows if mat_search.matches_query(m, q)]
    return rows


# ── 发现页收编后端（F56：查询 + 评分现算，M2）───────────────────────


def _kb_root_for_scoring(kb_root: str | Path | None) -> Path | None:
    """评分用 KB 根解析（sources_service.kb_root 单一权威级联的薄壳）。"""
    from .. import sources_service  # 函数体内导入（层内解耦）

    return sources_service.kb_root(kb_root)


def _score_kb_material(material: dict[str, Any], kb_root: Path | None, families: set[str] | None) -> dict[str, Any] | None:
    """kb 类 text 素材评分现算：scanner 重扫原文 → F27 scorer（正典 §二-F56）。

    文档缺失（KB 侧已删/移动）→ None（视图按无分沉底，不炸查询）；评分是
    现算派生值，不回写素材库（immutable 红线——分值随文档与新鲜度演进）。
    """
    if kb_root is None:
        return None
    uri = str((material.get("origin") or {}).get("uri") or "")
    if not uri:
        return None
    path = kb_root / uri
    if not path.is_file():
        return None
    try:
        meta = scanner.scan_file(path)
    except OSError:
        return None
    return scorer.score_doc(meta, families=families)


def query_scored(
    *,
    articles_root: str | Path,
    kb_root: str | Path | None = None,
    families: set[str] | None = None,
    mtype: str | None = None,
    sub_type: str | None = None,
    source_id: str | None = None,
    exclude_source: str | None = None,
    domain: str | None = None,
    starred: bool | None = None,
    read: bool | None = None,
    enabled: bool | None = None,
    tag: str | None = None,
    q: str | None = None,
    collection: str | None = None,
    confidence: str | None = None,
    sort: str = "recent",
    limit: int | None = None,
    slim: bool = False,
    cursor: str | None = None,
) -> dict[str, Any]:
    """发现页（素材视图）查询面：materials 查询 + 评分现算 + drafted 推导 + 游标分页。

    评分口径（正典 §二-F56「评分现算」）：
      - radar_signal：分值/评级取自 payload.meta（采集时落的 grade/score），
        附 grade 键供四维条与「查看原文」直跳（meta.url）；
      - kb 类 text 素材：沿 F27 评分函数对原文现算（_score_kb_material），
        附 score_breakdown 四维；
      - 其余类型（link/crawled/derived/非 kb 源 text/第二十一期 image/
        video）：无分（None，沉底——正典 §1.4 枚举零变更不新造评分）。

    排序（闭环收口 C1 §3.2，2026-12-01）：`sort=recent`（**默认**）按
    fetched_at 降序，score 只作并列时的次序，id 升序兜底；`sort=score`
    为旧语义：score 降序 → fetched_at 降序 → id 升序。
    Phase 1 扩展（2026-12-15）：`cursor` 键集游标（仅 `sort=recent` 生效，
    `sort=score` 下传 cursor 抛 ValueError），响应附 `has_more` 与 `next_cursor`
    （向后兼容新增键，不影响既有 `items`/`total` 消费方）。
    """
    from .. import sources_service  # 函数体内导入（导入期解耦）

    if sort not in SORT_MODES:
        raise ValueError(f"sort 只支持 {'/'.join(SORT_MODES)}: {sort!r}")
    parsed_cursor: tuple[str, str, int | None] | None = None
    if cursor is not None:
        if sort != "recent":
            raise ValueError("cursor 仅支持 sort=recent")
        parsed_cursor = decode_cursor(cursor)

    rows = query(
        mtype=mtype, sub_type=sub_type, source_id=source_id, exclude_source=exclude_source,
        domain=domain, starred=starred, read=read, enabled=enabled,
        tag=tag, q=q, collection=collection, confidence=confidence,
    )
    total = len(rows)  # 命中总数（先于游标与截断——F64 截断可见性契约）
    eff_limit = int(limit) if (limit is not None and int(limit) > 0) else None
    if not rows:
        return {"items": [], "total": 0, "has_more": False, "next_cursor": None}

    # sort=recent 键集预切片：rows 来自 list_materials() 已按 fetched_at 降序。
    has_older_outside_window = False
    if sort == "recent":
        working = rows
        if parsed_cursor is not None:
            cur_t = parsed_cursor[0]
            working = [m for m in rows if str(m.get("fetched_at") or "") <= cur_t]
            if not working:
                return {"items": [], "total": total, "has_more": False, "next_cursor": None}
        if eff_limit is not None:
            if parsed_cursor is not None:
                cur_t = parsed_cursor[0]
                same_ts = [m for m in working if str(m.get("fetched_at") or "") == cur_t]
                older = [m for m in working if str(m.get("fetched_at") or "") < cur_t]
                if len(older) > eff_limit:
                    cutoff_ts = str(older[eff_limit].get("fetched_at") or "")
                    kept_older = [m for m in older if str(m.get("fetched_at") or "") >= cutoff_ts]
                    has_older_outside_window = len(kept_older) < len(older)
                    candidates = same_ts + kept_older
                else:
                    candidates = working
            elif len(working) > eff_limit:
                cutoff_ts = str(working[eff_limit - 1].get("fetched_at") or "")
                candidates = [m for m in working if str(m.get("fetched_at") or "") >= cutoff_ts]
                has_older_outside_window = len(candidates) < len(working)
            else:
                candidates = working
        else:
            candidates = working
    else:
        candidates = rows

    drafted = drafted_uris(articles_root)
    root = _kb_root_for_scoring(kb_root)
    source_types = {s["id"]: s.get("type") for s in sources_service.list_sources()}
    has_kb_candidate = any(
        m.get("type") == "text"
        and source_types.get((m.get("origin") or {}).get("source_id")) == "kb"
        for m in candidates
    )
    if has_kb_candidate and families is None and root is not None and root.is_dir():
        from .. import discover_service

        families = discover_service.load_family_titles(root)

    items: list[dict[str, Any]] = []
    for m in candidates:
        row = dict(m)
        row["drafted"] = is_drafted(m, drafted, kb_root=root)
        meta = (m.get("payload") or {}).get("meta") or {}
        if m.get("type") == "radar_signal":
            try:
                row["score"] = int(meta.get("score") or 0)
            except (TypeError, ValueError):
                row["score"] = 0
            row["grade"] = str(meta.get("grade") or "")
        elif m.get("type") == "text" and source_types.get((m.get("origin") or {}).get("source_id")) == "kb":
            scored = _score_kb_material(m, root, families)
            if scored is not None:
                row["score"] = scored["score"]
                row["score_breakdown"] = scored["score_breakdown"]
            else:
                row["score"] = None
        else:
            row["score"] = None
        items.append(row)

    items = _sort_recent(items) if sort == "recent" else _sort_scored(items)
    if parsed_cursor is not None:
        cur_t, cur_id, cur_s = parsed_cursor
        items = [it for it in items if _after_cursor(it, cur_t, cur_id, cur_s)]

    has_more = False
    if eff_limit is not None:
        has_more = len(items) > eff_limit or has_older_outside_window
        items = items[:eff_limit]

    next_cursor: str | None = None
    if sort == "recent" and has_more and items:
        last = items[-1]
        last_s = last["score"] if isinstance(last.get("score"), int) else -1
        next_cursor = encode_cursor(str(last.get("fetched_at") or ""), str(last["id"]), last_s)

    if slim:
        items = [_slim_material(row) for row in items]
    return {
        "items": items,
        "total": total,
        "has_more": has_more,
        "next_cursor": next_cursor,
    }


def material_facets() -> dict[str, Any]:
    """服务端左轨聚合面（GET /api/materials/facets）：全库真实计数，零截断误差。

    优先走派生 SQLite 索引（`materials/index.sqlite`，千级素材 < 5 ms）；
    若文件系统只读或 SQLite 不可用，自动降级为内存 `list_materials()` 单趟扫描。
    """
    from .. import collections_service, sources_service
    from . import sqlite_index

    try:
        agg = sqlite_index.query_facets_sql()
    except Exception:
        agg = _facets_fallback_memory()

    source_labels: dict[str, str] = dict(_BUILTIN_SOURCE_LABELS)
    for src in sources_service.list_sources():
        sid = str(src.get("id") or "")
        if sid:
            source_labels[sid] = str(src.get("name") or src.get("label") or source_labels.get(sid) or sid)

    by_source = [
        {
            "id": item["id"],
            "label": source_labels.get(item["id"], item["id"]),
            "count": item["count"],
            "unread": item["unread"],
        }
        for item in agg["by_source_raw"]
    ]

    collections = []
    for col in collections_service.list_collections():
        total_m = int(col.get("member_count") or 0)
        active_m = int(col.get("active_member_count") or 0)
        collections.append(
            {
                "id": str(col.get("id") or ""),
                "name": str(col.get("name") or ""),
                "color": str(col.get("color") or "slate"),
                "member_count": total_m,
                "active_member_count": active_m,
                "deleted_member_count": max(0, total_m - active_m),
            }
        )

    return {
        "ok": True,
        "total": agg["total"],
        "triage_unread": agg.get("triage_unread", 0),
        "counts": agg["counts"],
        "by_domain": agg.get("by_domain", {d: 0 for d in VALID_DOMAINS}),
        "by_source": by_source,
        "by_type": agg["by_type"],
        "collections": collections,
        "tags": agg["tags"],
    }


def _facets_fallback_memory() -> dict[str, Any]:
    """SQLite 不可用时的内存单趟聚合兜底（同口径）。"""
    rows = list_materials()
    low_thresh = float(confidence_mod.CONFIDENCE_LOW_THRESHOLD)
    starred = unread = triage_unread = hiunread = derived = low_conf = spark = 0
    by_domain: dict[str, int] = {d: 0 for d in VALID_DOMAINS}
    by_source_map: dict[str, list[int]] = {}
    by_type: dict[str, int] = {}
    tag_map: dict[str, int] = {}

    for m in rows:
        tr = m.get("triage") if isinstance(m.get("triage"), dict) else {}
        payload = m.get("payload") if isinstance(m.get("payload"), dict) else {}
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        mtype = str(m.get("type") or "")
        sid = str((m.get("origin") or {}).get("source_id") or "")
        dom = domain_of(m)
        if dom in by_domain:
            by_domain[dom] += 1

        is_read = bool(tr.get("read"))
        if tr.get("starred"):
            starred += 1
        if not is_read:
            unread += 1
            if sid != "kb":
                triage_unread += 1
            if mtype == "radar_signal":
                try:
                    sc = int(meta.get("score") or 0)
                except (TypeError, ValueError):
                    sc = 0
                if sc >= 80:
                    hiunread += 1
        if mtype == "derived":
            derived += 1
        conf = _confidence_of(m)
        if conf is not None and conf < low_thresh and not tr.get("verified", False):
            low_conf += 1
        if meta.get("sub_type") == "spark":
            spark += 1

        if sid:
            pair = by_source_map.setdefault(sid, [0, 0])
            pair[0] += 1
            if not is_read:
                pair[1] += 1
        if mtype:
            by_type[mtype] = by_type.get(mtype, 0) + 1
        tags = tr.get("tags")
        if isinstance(tags, list):
            for t in tags:
                if isinstance(t, str) and t:
                    tag_map[t] = tag_map.get(t, 0) + 1

    by_source_raw = [
        {"id": sid, "count": cnt[0], "unread": cnt[1]}
        for sid, cnt in sorted(by_source_map.items(), key=lambda kv: (-kv[1][0], kv[0]))
    ]
    by_type_sorted = dict(sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0])))
    tags_sorted = [
        {"name": name, "count": count}
        for name, count in sorted(tag_map.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "total": len(rows),
        "triage_unread": triage_unread,
        "counts": {
            "starred": starred,
            "unread": unread,
            "hiunread": hiunread,
            "derived": derived,
            "low_conf": low_conf,
            "spark": spark,
        },
        "by_domain": by_domain,
        "by_source_raw": by_source_raw,
        "by_type": by_type_sorted,
        "tags": tags_sorted,
    }


# query_scored 的排序模式（闭环收口 C1 §3.2）：recent=默认（新者在前），score=旧语义
SORT_MODES: tuple[str, ...] = ("recent", "score")


def _sort_recent(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """展示序（三趟稳定排序合成多向序）：fetched_at 降序 → score 降序（仅并列时）→ id 升序。"""
    ordered = sorted(items, key=lambda m: m["id"])
    ordered.sort(key=lambda m: -(m["score"] if isinstance(m.get("score"), int) else -1))
    ordered.sort(key=lambda m: str(m.get("fetched_at") or ""), reverse=True)
    return ordered


def _sort_scored(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """展示序（三趟稳定排序合成多向序）：score 降序 → fetched_at 降序 → id 升序（sort=score）。"""
    ordered = sorted(items, key=lambda m: m["id"])
    ordered.sort(key=lambda m: str(m.get("fetched_at") or ""), reverse=True)
    ordered.sort(key=lambda m: -(m["score"] if isinstance(m.get("score"), int) else -1))
    return ordered


# ── 迁移件三：drafted 推导面（discovered.json 读侧兼容）─────────────


def drafted_uris(articles_root: str | Path) -> set[str]:
    """正稿 frontmatter.source 指回集合（骨架已生成判定面）。

    扫文章根 *.md（不递归——骨架平铺在 root，discover_service.DEFAULT_
    ARTICLES_ROOT 同约定），解析 frontmatter 块内 `source:` 行原值；
    坏文件/无 frontmatter 跳过。discovered.json 的 drafted 标记自此由
    本推导面替代（正典 §1.2 迁移表：查询视图内推导，不存结果集）。
    进程级按目录内 *.md 的 (name, mtime_ns, size) 签名缓存，未变更时零读盘。
    """
    root = Path(articles_root)
    if not root.is_dir():
        return set()
    files: list[Path] = []
    sig_parts: list[tuple[str, int, int]] = []
    for path in sorted(root.glob("*.md")):
        try:
            st = path.stat()
        except OSError:
            continue
        files.append(path)
        sig_parts.append((path.name, st.st_mtime_ns, st.st_size))
    key = str(root.resolve())
    sig = tuple(sig_parts)
    with _DRAFTED_CACHE_LOCK:
        hit = _DRAFTED_CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return set(hit[1])
    out: set[str] = set()
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        value = _frontmatter_source(text)
        if value:
            out.add(value)
    with _DRAFTED_CACHE_LOCK:
        if len(_DRAFTED_CACHE) >= _DRAFTED_CACHE_MAX and key not in _DRAFTED_CACHE:
            _DRAFTED_CACHE.pop(next(iter(_DRAFTED_CACHE)))
        _DRAFTED_CACHE[key] = (sig, frozenset(out))
    return out


def _frontmatter_source(text: str) -> str | None:
    """取 frontmatter 块内 source 行原值（宽容：无块/无键 → None）。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        stripped = line.strip()
        if stripped == "---":
            return None  # 块结束未遇 source
        if stripped.startswith("source:"):
            return stripped[len("source:"):].strip()
    return None


def is_drafted(material: dict[str, Any], drafted: set[str], kb_root: str | Path | None = None) -> bool:
    """素材的骨架已生成判定：origin.uri 命中正稿指回集合。

    双形态命中（discover_service._source_label 两种落点）：KB 相对路径
    直接命中；kb_root 给定时绝对形态 str(kb_root/uri) 也命中——同一篇
    文档无论骨架以何种路径形态溯源都判定为 drafted。
    """
    uri = str((material.get("origin") or {}).get("uri") or "")
    if not uri:
        return False
    if uri in drafted:
        return True
    if kb_root is not None:
        try:
            return str((Path(kb_root) / uri).resolve()) in drafted
        except (OSError, ValueError):
            return False
    return False
