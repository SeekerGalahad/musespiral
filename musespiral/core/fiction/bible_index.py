"""拆书实验室 · StoryBible L2 倒排/核验/投影（SB-M0；依据=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.2/§3.3/§3.4 与 §4.2）。

纯件（零 I/O、零网络、仅 stdlib）：``build_inverted_index``/``axis_slice_text`` 人物轴倒排切片；``bucket_phases`` 超长轴（>``AXIS_SYNTH_MAX_CHARS``）按剧情大阶段分桶；``verify_cards`` 章号越界 + 台词归一化子串核验；``build_quality_scorecard`` 质量体检卡；``project_character_for_material`` → ``payload.meta.character``（过 ``validate_character``）；``project_bible_item_to_material``/``project_plot_matrix`` Material 与 2D 矩阵投影。

口径：倒排不改写账本（仅内存映射规范 ID）；核验只分级不编造（命中 ``verified``/未中 ``paraphrased``）；投影与 ``validate_character`` 共用 ``CHARACTER_NAME_MAX``/``CHARACTER_TEXT_MAX`` 常量，故恒过校验。
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ..composition.novel import (
    CHARACTER_MAX_EVENTS,
    CHARACTER_MAX_RELATIONS,
    CHARACTER_NAME_MAX,
    CHARACTER_TEXT_MAX,
)

# 单体轴一次合成上限（设计 §3.3.2：>32,000 字触发阶段分桶）；阶段桶目标 15,000~28,000 字
AXIS_SYNTH_MAX_CHARS = 32_000
PHASE_BUCKET_MIN_CHARS = 15_000
PHASE_BUCKET_MAX_CHARS = 28_000
# 采纳入素材库的子类型（设计 §1.2.3：统一 type="text" + meta.sub_type）
MATERIAL_SUB_TYPES: tuple[str, ...] = (
    "character", "plotline", "world_lore", "hook_ledger", "craft_element",
)
# 引证归一化：剔除空白与中英标点后再做子串匹配（设计 §3.4）
_QUOTE_NOISE_RE = re.compile(r"[\s，。、；：！？…—－·「」『』（）()\[\]{}<>\"'“”‘’,.!?;:\-]+")


# ── 人物轴倒排切片（设计 §3.2.1 / §3.3.1）────────────────────────────────────


def build_name_map(resolution: Mapping[str, Any] | None) -> dict[str, str]:
    """``resolution_map`` → 原始名→规范 ID（SSOT：有 ``characters`` 列表时永远由其现算，
    确保人工修改 ``characters[].aliases`` 立即生效不被陈旧 ``name_map`` 遮蔽；仅当输入不含
    ``characters`` 列表时回退读取平铺 ``name_map``）。"""
    if not isinstance(resolution, Mapping):
        return {}
    chars = resolution.get("characters")
    if isinstance(chars, list):
        out: dict[str, str] = {}
        for entry in chars:
            if not isinstance(entry, Mapping):
                continue
            cid = str(entry.get("id") or entry.get("canonical") or "").strip()
            if not cid:
                continue
            for name in (entry.get("canonical"), entry.get("name"), cid, *(entry.get("aliases") or [])):
                name = str(name or "").strip()
                if name:
                    out[name] = cid
        return out
    flat = resolution.get("name_map")
    if isinstance(flat, Mapping):
        return {str(k): str(v) for k, v in flat.items()}
    return {}


def build_inverted_index(
    ledgers: Iterable[Mapping[str, Any]], resolution: Mapping[str, Any] | None = None
) -> dict[str, dict[str, Any]]:
    """全部账本 → 规范 ID 倒排表，每行 ``{id,names,chapters,signals,count,first_chapter,last_chapter}``。

    ``names``=该 ID 名下原始名（别名证据）；``chapters``=出现章号升序去重；``signals``=带章号的信号原文（**不改写账本**）。"""
    names = build_name_map(resolution)
    people: dict[str, dict[str, Any]] = {}
    for ledger in ledgers:
        if not isinstance(ledger, Mapping):
            continue
        base = ledger.get("chapter")
        base = base if isinstance(base, int) else 0
        for sig in ledger.get("character_signals") or []:
            if not isinstance(sig, Mapping):
                continue
            raw = str(sig.get("name") or "").strip()
            if not raw:
                continue
            cid = names.get(raw, raw)
            row = people.setdefault(cid, {"id": cid, "names": [], "chapters": [], "signals": []})
            if raw not in row["names"]:
                row["names"].append(raw)
            ch = sig.get("chapter")
            ch = ch if isinstance(ch, int) else base
            if ch and (not row["chapters"] or row["chapters"][-1] != ch):
                row["chapters"].append(ch)
            row["signals"].append({**sig, "chapter": ch})
    for row in people.values():
        row["count"] = len(row["signals"])
        row["first_chapter"] = row["chapters"][0] if row["chapters"] else 0
        row["last_chapter"] = row["chapters"][-1] if row["chapters"] else 0
    return people


# 逐字引证字段（典型台词原话 quote / 名场面原文 anchor）→ 切片内标签；原样带入切片，合成器才能逐字复用（§3.4）。
_VERBATIM_LABELS: tuple[tuple[str, str], ...] = (("quote", "原话"), ("anchor", "原文"))


def axis_slice_text(row: Mapping[str, Any]) -> str:
    """单行倒排 → 零噪音轴切片文本（逐章信号拼接，直接喂合成层）；逐字引证字段 ``quote``/``anchor`` 原样带入。"""
    lines: list[str] = []
    for sig in row.get("signals") or []:
        if not isinstance(sig, Mapping):
            continue
        body = "｜".join(p for p in [str(sig.get("text") or sig.get("summary") or "").strip(),
                                     *(f"{label}：{str(sig.get(f) or '').strip()}"
                                       for f, label in _VERBATIM_LABELS if str(sig.get(f) or "").strip())] if p)
        if body:
            lines.append(f"[{sig.get('chapter', 0)}] {body}")
    return "\n".join(lines)


# ── 超长轴阶段分桶（设计 §3.3.2）────────────────────────────────────────────


def _chunk_by_chars(rows: Sequence[dict[str, Any]], bucket_max: int) -> list[list[dict[str, Any]]]:
    """贪心装箱：累积到超过 ``bucket_max`` 即封桶（末桶可残）。"""
    chunks: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    size = 0
    for row in rows:
        if cur and size + row["chars"] > bucket_max:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(row)
        size += row["chars"]
    if cur:
        chunks.append(cur)
    return chunks


def bucket_phases(
    signals: Iterable[Mapping[str, Any]], phases: Any = None, *,
    axis_max: int = AXIS_SYNTH_MAX_CHARS, bucket_max: int = PHASE_BUCKET_MAX_CHARS,
) -> list[dict[str, Any]]:
    """单实体全量信号 → 阶段桶（设计 §3.3.2）：总字数 ≤ ``axis_max`` 时单桶；否则按 Phase 2 大阶段分组、组内再按 ``bucket_max`` 细分（每桶 15,000~28,000 字量级），无阶段定义则顺序装箱。"""
    rows: list[dict[str, Any]] = [
        {"signal": s, "chapter": s.get("chapter") if isinstance(s.get("chapter"), int) else 0,
         "chars": sum(len(v) for v in s.values() if isinstance(v, str))}
        for s in signals if isinstance(s, Mapping)
    ]
    out: list[dict[str, Any]] = []

    def pack(bid: str, label: str, group: Sequence[dict[str, Any]], lo: int, hi: int) -> dict[str, Any]:
        return {"id": bid, "label": label, "bucket_index": len(out), "chapter_start": lo, "chapter_end": hi,
                "chars": sum(r["chars"] for r in group), "signals": [r["signal"] for r in group]}

    if sum(r["chars"] for r in rows) <= axis_max:
        out.append(pack("all", "全篇", rows, rows[0]["chapter"] if rows else 0, rows[-1]["chapter"] if rows else 0))
        return out

    ranges: list[tuple[str, str, int, int]] = []
    for i, phase in enumerate(phases or []):
        if not isinstance(phase, Mapping):
            continue
        pid = str(phase.get("id") or f"phase_{i + 1}")
        start = phase.get("chapter_start")
        end = phase.get("chapter_end")
        ranges.append((pid, str(phase.get("name") or phase.get("label") or pid),
                       start if isinstance(start, int) else 1, end if isinstance(end, int) else 10**9))
    if not ranges:
        return [pack(f"bucket_{i + 1}", f"阶段{i + 1}", chunk, 0, 0)
                for i, chunk in enumerate(_chunk_by_chars(rows, bucket_max))]

    groups: list[list[dict[str, Any]]] = [[] for _ in ranges]
    for row in rows:
        gi = next((i for i, r in enumerate(ranges) if r[2] <= row["chapter"] <= r[3]),
                  0 if row["chapter"] < ranges[0][2] else len(ranges) - 1)
        groups[gi].append(row)
    for (pid, label, start, end), group in zip(ranges, groups):
        for chunk in _chunk_by_chars(group, bucket_max):
            out.append(pack(pid, label, chunk, start, end))
    return out


# ── 原文核验与质量体检（设计 §3.4）──────────────────────────────────────────


def normalize_quote(text: str) -> str:
    """剔除空白与中英标点（引证核验归一口径）。"""
    return _QUOTE_NOISE_RE.sub("", str(text or ""))


def quote_grounded(quote: str, chapter_text: str) -> bool:
    """归一化后引证是否为对应章正文子串（命中=原话级 grounding）。"""
    q = normalize_quote(quote)
    return bool(q) and q in normalize_quote(chapter_text)


MIN_QUOTE_NORM_CHARS = 4


def _parse_quote_entry(entry: Any) -> tuple[str, int | None]:
    """引文条目 → ``(text, chapter|None)``；兼容纯字符串与 ``{chapter, text|quote}`` 对象。"""
    if isinstance(entry, Mapping):
        text = str(entry.get("text") or entry.get("quote") or "").strip()
        ch = entry.get("chapter")
        return text, (ch if isinstance(ch, int) and not isinstance(ch, bool) else None)
    return str(entry or "").strip(), None


def verify_cards(
    items: Iterable[Mapping[str, Any]], chapter_texts: Mapping[int, str], total_chapters: int
) -> dict[str, Any]:
    """D4 四态逐卡核验（章号越界 + 章号绑定/相邻/宽泛核验 + 最小引文长度 + 零引证标 ``ungrounded``）。"""
    cache: dict[int, str] = {}

    def norm(ch: int) -> str:
        if ch not in cache:
            cache[ch] = normalize_quote(str(chapter_texts.get(ch) or ""))
        return cache[ch]

    verified = strict_verified = broad_verified = paraphrased = invalid = ungrounded_cards = 0
    out_items: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        ok: list[int] = []
        bad: list[Any] = []
        for ch in item.get("evidence_chapters") or []:
            legal = isinstance(ch, int) and not isinstance(ch, bool) and 1 <= ch <= total_chapters
            (ok if legal else bad).append(ch)
        invalid += len(bad)
        raw_quotes = item.get("quotes") or item.get("lines") or []
        parsed = [_parse_quote_entry(q) for q in raw_quotes]
        parsed = [(t, ch) for t, ch in parsed if t]
        if not parsed:
            ungrounded_cards += 1
            out_items.append({"id": str(item.get("id") or ""), "anchors": ok, "invalid_anchors": bad,
                              "status": "ungrounded"})
            continue
        item_strict = item_broad = 0
        for q_text, q_ch in parsed:
            qn = normalize_quote(q_text)
            if len(qn) < MIN_QUOTE_NORM_CHARS:
                paraphrased += 1
                continue
            if q_ch is not None and 1 <= q_ch <= total_chapters:
                if qn in norm(q_ch):
                    strict_verified += 1
                    verified += 1
                    item_strict += 1
                elif any(1 <= adj <= total_chapters and qn in norm(adj) for adj in (q_ch - 1, q_ch + 1)):
                    strict_verified += 1
                    verified += 1
                    item_strict += 1
                elif any(qn in norm(c) for c in ok):
                    broad_verified += 1
                    verified += 1
                    item_broad += 1
                else:
                    paraphrased += 1
            else:
                if any(qn in norm(c) for c in ok):
                    if len(ok) <= 1:
                        strict_verified += 1
                        item_strict += 1
                    else:
                        broad_verified += 1
                        item_broad += 1
                    verified += 1
                else:
                    paraphrased += 1
        status = "verified" if item_strict else ("broad_verified" if item_broad else "paraphrased")
        out_items.append({"id": str(item.get("id") or ""), "anchors": ok, "invalid_anchors": bad,
                          "status": status})
    return {"items": out_items, "verified": verified, "strict_verified": strict_verified,
            "broad_verified": broad_verified, "paraphrased": paraphrased,
            "ungrounded_cards": ungrounded_cards, "invalid_anchor": invalid}


def build_quality_scorecard(
    *, total_chapters: int, ledger_chapters: Iterable[int] = (), grounding: Mapping[str, Any] | None = None,
    characters: Iterable[Mapping[str, Any]] = (), hooks: Iterable[Mapping[str, Any]] = (), plotlines: Iterable[Any] = (),
    canonical_hooks: Iterable[Mapping[str, Any]] | None = None,
    failed_cards_count: int = 0, subplot_purity_ratio: float | None = None,
) -> dict[str, Any]:
    """Phase 4 体检卡 v2（D4 去水分 + D1 规范伏笔闭合率）：覆盖率/引证率/严格引证率/零引证卡/别名合并/伏笔闭合。"""
    total = int(total_chapters)
    chapters = {ch for ch in ledger_chapters if isinstance(ch, int)}
    g = grounding or {}
    v_total = int(g.get("verified") or 0)
    strict_v = int(g.get("strict_verified") if g.get("strict_verified") is not None else v_total)
    quotes = v_total + int(g.get("paraphrased") or 0)
    planted = resolved = dropped = 0
    for hook in hooks or []:
        action = str(hook.get("action") or "").strip().lower() if isinstance(hook, Mapping) else ""
        planted += action == "plant"
        resolved += action == "resolve"
        dropped += action == "drop"
    coverage = round(len(chapters) / total, 4) if total else 0.0
    grounding_ratio = round(v_total / quotes, 4) if quotes else 0.0
    strict_ratio = round(strict_v / quotes, 4) if quotes else 0.0
    out: dict[str, Any] = {
        "chapter_coverage_ratio": coverage,
        "quote_grounding_ratio": grounding_ratio,
        "strict_quote_grounding_ratio": strict_ratio,
        "ungrounded_card_count": int(g.get("ungrounded_cards") or 0),
        "failed_cards_count": int(failed_cards_count),
        "alias_merge_count": sum(max(0, len(r.get("names") or []) - 1) for r in characters),
        "hook_closure_stats": {"planted": planted, "resolved": resolved, "dropped": dropped,
                               "open": max(0, planted - resolved - dropped),
                               "closure_ratio": round(resolved / planted, 4) if planted else 0.0},
        "plotlines_count": len(list(plotlines)),
        "invalid_anchor_count": int(g.get("invalid_anchor") or 0),
        "pass_coverage": coverage >= 0.98,
        "pass_grounding": grounding_ratio >= 0.80,
        "pass_strict_grounding": strict_ratio >= 0.70,
    }
    if subplot_purity_ratio is not None:
        out["subplot_purity_ratio"] = round(float(subplot_purity_ratio), 4)
    if canonical_hooks is not None:
        ch_list = [h for h in canonical_hooks if isinstance(h, Mapping)]
        majors = [h for h in ch_list if str(h.get("tier") or "") == "major"]
        m_res = sum(1 for h in majors if str(h.get("status") or "") == "resolved")
        all_res = sum(1 for h in ch_list if str(h.get("status") or "") == "resolved")
        out["canonical_hook_stats"] = {
            "total": len(ch_list),
            "major_total": len(majors),
            "major_resolved": m_res,
            "major_closure_ratio": round(m_res / len(majors), 4) if majors else 0.0,
            "overall_closure_ratio": round(all_res / len(ch_list), 4) if ch_list else 0.0,
            "open": sum(1 for h in ch_list if str(h.get("status") or "") == "open"),
            "dropped": sum(1 for h in ch_list if str(h.get("status") or "") == "dropped"),
            "orphan_resolves": sum(1 for h in ch_list if str(h.get("status") or "") == "orphan_resolve"),
        }
    return out


# ── 纯投影：Material / validate_character / 2D 矩阵（设计 §4.2）─────────────


def _clip(value: Any, limit: int) -> str:
    """去空白并截断到 ``limit`` 字（与 ``validate_character`` 的上限同源）。"""
    return str(value or "").strip()[:limit]


def project_character_for_material(character: Mapping[str, Any] | None) -> dict[str, Any]:
    """人物卡（富结构）→ ``payload.meta.character``（设计 §4.2 出口 A / C2 裁决）：关系 ``{target_name,trajectory}`` 转 ``{"to","relation"}``（亦接受已成形形态），按 ``CHARACTER_NAME_MAX``/``CHARACTER_TEXT_MAX`` 裁剪、丢空 ``to`` 与自指、去重并截至上限——恒过校验。"""
    card = character if isinstance(character, Mapping) else {}
    name = _clip(card.get("canonical") or card.get("name") or card.get("id"), CHARACTER_NAME_MAX) or "未命名"
    events = [_clip(e, CHARACTER_TEXT_MAX) for e in (card.get("key_events") or []) if str(e).strip()]
    relations: list[dict[str, str]] = []
    seen: set[str] = set()
    for rel in card.get("relations") or []:
        if not isinstance(rel, Mapping):
            continue
        to = _clip(rel.get("to") or rel.get("target_name") or rel.get("target"), CHARACTER_NAME_MAX)
        if not to or to == name or to in seen:
            continue
        seen.add(to)
        relations.append({"to": to, "relation": _clip(rel.get("relation") or rel.get("trajectory"), CHARACTER_TEXT_MAX)})
        if len(relations) >= CHARACTER_MAX_RELATIONS:
            break
    return {"name": name, "role": _clip(card.get("role"), CHARACTER_TEXT_MAX),
            "appearance": _clip(card.get("appearance"), CHARACTER_TEXT_MAX),
            "speech_style": _clip(card.get("speech_style"), CHARACTER_TEXT_MAX),
            "key_events": events[:CHARACTER_MAX_EVENTS], "relations": relations}


def render_bible_material_text(
    item: Mapping[str, Any] | None, *, sub_type: str, book_title: str = "",
) -> str:
    """设定卡 → 结构化 Markdown 正文（写入 ``payload.text``，供素材库详情展示与语义检索）。"""
    card = item if isinstance(item, Mapping) else {}
    title = str(card.get("canonical") or card.get("name") or card.get("id") or "未命名").strip()
    lines: list[str] = [f"# {title}"]
    if book_title:
        lines.append(f"> 来源：《{book_title}》（{sub_type}）")
    if sub_type == "character":
        proj = project_character_for_material(card)
        if proj["role"]:
            lines.append(f"- 定位：{proj['role']}")
        if proj["appearance"]:
            lines.append(f"- 外貌：{proj['appearance']}")
        if proj["speech_style"]:
            lines.append(f"- 说话风格：{proj['speech_style']}")
        for ev in proj["key_events"]:
            lines.append(f"- {ev}")
        for rel in proj["relations"]:
            lines.append(f"- 与 {rel['to']}：{rel['relation'] or '关系未注明'}")
    else:
        for key, label in (("summary", "摘要"), ("formula", "公式"), ("arc", "弧线"), ("role", "定位")):
            val = str(card.get(key) or "").strip()
            if val:
                lines.append(f"- {label}：{val}")
        for ev in (card.get("milestones") or card.get("items") or card.get("hooks") or card.get("examples") or [])[:20]:
            if isinstance(ev, Mapping):
                text = str(ev.get("summary") or ev.get("title") or ev.get("note") or ev.get("name") or "").strip()
                ch = ev.get("chapter")
                if text:
                    lines.append(f"- {f'第{ch}章：' if isinstance(ch, int) else ''}{text}")
            elif isinstance(ev, str) and ev.strip():
                lines.append(f"- {ev.strip()}")
    chapters = [c for c in (card.get("evidence_chapters") or []) if isinstance(c, int)]
    if chapters:
        lines.append(f"- 证据章号：第 {min(chapters)}–{max(chapters)} 章（共 {len(chapters)} 处）")
    return "\n".join(lines)


def project_bible_item_to_material(
    item: Mapping[str, Any] | None, *, sub_type: str, book_hash: str = "", book_title: str = "",
    item_id: str = "", grounding_ratio: float = 0.0,
) -> dict[str, Any]:
    """设定卡 → 素材行投影（出口 A）：``type="text"`` + ``payload.text`` Markdown 正文 + ``payload.meta``
    （含幂等 ``bible://`` URI）；``sub_type=="character"`` 时人物六键**平铺在 meta 顶层**，直接兼容
    ``crud.list_characters()`` 与 ``novel.character_from_meta()``。落库/校验/索引由 L3 ``add_material`` 承接。"""
    card = item if isinstance(item, Mapping) else {}
    iid = item_id or str(card.get("id") or "")
    meta: dict[str, Any] = {"sub_type": str(sub_type), "source_kind": "story_bible", "book_hash": str(book_hash),
                            "book_title": str(book_title), "bible_item_id": iid,
                            "evidence_chapters": list(card.get("evidence_chapters") or []),
                            "grounding_ratio": float(grounding_ratio)}
    if sub_type == "character":
        proj = project_character_for_material(card)
        meta.update(proj)
    text = render_bible_material_text(card, sub_type=str(sub_type), book_title=str(book_title))
    return {"type": "text", "payload": {"text": text, "meta": meta},
            "origin": {"uri": f"bible://{book_hash}/{sub_type}/{iid}"}}


def _chapter_node_map(nodes: Sequence[Mapping[str, Any]] | None) -> dict[int, str]:
    """卷/章节点树 → 章号→节点 id（``chapter`` 键优先，缺失按展开序 1 基）。"""
    mapping: dict[int, str] = {}
    counter = 0

    def walk(items: Any) -> None:
        nonlocal counter
        for node in items or []:
            if not isinstance(node, Mapping):
                continue
            if str(node.get("kind")) == "chapter":
                counter += 1
                ch = node.get("chapter")
                ch = ch if isinstance(ch, int) else counter
                mapping[ch] = str(node.get("id") or f"ch{ch}")
            walk(node.get("children"))

    walk(nodes)
    return mapping


def _hook_action_for_matrix(raw: Any) -> str:
    """StoryBible 伏笔动作 → 2D 矩阵前端动作契约（resolve → payoff）。"""
    act = str(raw or "plant").strip().lower()
    if act == "resolve":
        return "payoff"
    return act if act in ("plant", "advance", "payoff", "drop") else "plant"


def _hook_derived_for_matrix(raw: Any) -> str:
    """StoryBible 伏笔状态 → 2D 矩阵 derived 态。"""
    st = str(raw or "open").strip().lower()
    if st in ("drop", "dropped"):
        return "dropped"
    if st in ("resolve", "resolved", "payoff"):
        return "payoff"
    return "open"


def project_plot_matrix(
    *, nodes: Sequence[Mapping[str, Any]] | None, characters: Iterable[Mapping[str, Any]] = (),
    hooks: Iterable[Mapping[str, Any]] = (), locations: Iterable[Mapping[str, Any]] = (),
    axis: str = "characters", current_chapter: int | None = None, gap_threshold: int | None = None,
) -> dict[str, Any]:
    """设定集 → 2D 情节矩阵 ``PlotMatrixInput`` 同构 JSON（设计 §4.2 出口 B / C1）；键与
    ``frontend/src/views/book_plot_matrix_model.ts::PlotMatrixInput`` 对齐（``cards`` 为 ``codexCards`` 别名）。

    游标统一为 0-based ``"{ch - 1}/0"``（与前端 ``chapterOfCursor`` 严格一致，消除 +1 章偏移）。"""
    node_of = _chapter_node_map(nodes)
    cards: list[dict[str, Any]] = []
    appearances: list[dict[str, str]] = []

    def _add_entity_cards(entries: Iterable[Mapping[str, Any]], card_type: str) -> None:
        for c in entries or []:
            if not isinstance(c, Mapping):
                continue
            cid = str(c.get("id") or c.get("name") or "").strip()
            if not cid:
                continue
            chapters = [ch for ch in (c.get("chapters") or []) if isinstance(ch, int) and ch >= 1]
            cards.append({
                "id": cid, "type": card_type,
                "name": str(c.get("canonical") or c.get("name") or cid),
                "progressions": [{"at": f"{ch - 1}/0"} for ch in chapters],
            })
            for ch in chapters:
                if ch in node_of:
                    appearances.append({"nodeId": node_of[ch], "cardId": cid, "role": "present"})

    _add_entity_cards(characters, "character")
    _add_entity_cards(locations, "location")

    m_hooks: list[dict[str, Any]] = []
    for idx, h in enumerate(hooks or [], 1):
        if not isinstance(h, Mapping):
            continue
        if isinstance(h.get("plant_chapters"), list):
            plants = [c for c in h.get("plant_chapters") or [] if isinstance(c, int) and c >= 1]
            advances = [c for c in h.get("advance_chapters") or [] if isinstance(c, int) and c >= 1]
            resolves = [c for c in h.get("resolve_chapters") or [] if isinstance(c, int) and c >= 1]
            drops = [c for c in h.get("drop_chapters") or [] if isinstance(c, int) and c >= 1]
            planted = plants[0] if plants else (resolves[0] if resolves else None)
            hid = str(h.get("id") or f"hook_{idx:03d}")
            events = [
                *[{"action": "plant", "cursor": f"{c - 1}/0"} for c in plants],
                *[{"action": "advance", "cursor": f"{c - 1}/0"} for c in advances],
                *[{"action": "payoff", "cursor": f"{c - 1}/0"} for c in resolves],
                *[{"action": "drop", "cursor": f"{c - 1}/0"} for c in drops],
            ]
            cursor = f"{planted - 1}/0" if isinstance(planted, int) else ""
            m_hooks.append({
                "id": hid,
                "title": str(h.get("title") or h.get("summary") or hid),
                "derived": _hook_derived_for_matrix(h.get("status")),
                "planted_chapter_display": planted,
                "planted": {"cursor": cursor} if cursor else {},
                "events": events,
            })
        else:
            planted = h.get("chapter")
            valid_ch = isinstance(planted, int) and planted >= 1
            cursor = f"{planted - 1}/0" if valid_ch else ""
            hid = str(h.get("id") or h.get("local_id") or f"hk_c{planted if valid_ch else 0}_{idx}")
            act = _hook_action_for_matrix(h.get("action"))
            m_hooks.append({
                "id": hid,
                "title": str(h.get("summary") or h.get("title") or hid),
                "derived": _hook_derived_for_matrix(h.get("action")),
                "planted_chapter_display": planted if valid_ch else None,
                "planted": {"cursor": cursor} if cursor else {},
                "events": [{"action": act, "cursor": cursor}] if cursor else [],
            })
    return {"nodes": list(nodes or []), "codexCards": cards, "cards": cards, "hooks": m_hooks,
            "axis": str(axis), "appearances": appearances,
            "gapThreshold": gap_threshold if isinstance(gap_threshold, int) else 3,
            "currentChapter": current_chapter if isinstance(current_chapter, int) else (max(node_of) if node_of else 0)}
