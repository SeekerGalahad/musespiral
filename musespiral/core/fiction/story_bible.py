"""拆书实验室 · StoryBible 纯域内核（SB-M0；依据=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.1/§4-L2）。

五件 L2 纯件（零 I/O、零网络、仅 stdlib）：``pack_chapter_windows``（连续 1..3 章组窗 ≤12k）、
``split_oversized_chapter``（>12k 按段带 500 字重叠切片，覆盖无损）、``validate_ledger`` /
``parse_ledger_json``（严格 JSON 栅栏剥离 + 根字段校验）、``merge_chapter_ledger_parts``（重叠片
去重无损合并）、``RollingRoster``（滚动名册 ≤2,200 字）。

口径（全确定性）：段落边界=换行符之后，无换行退化为整章一段（硬切仍无损覆盖）；无损=片段并集
恰好覆盖正文每一字符、相邻片重叠 ``CHAPTER_OVERLAP_CHARS``；合并按规范 JSON 去重、只并集不丢相异。
"""
from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

WINDOW_MAX_CHARS = 12_000
WINDOW_MAX_CHAPTERS = 3
CHAPTER_OVERLAP_CHARS = 500
LEDGER_SCHEMA_VERSION = 1
LEDGER_LIST_FIELDS: tuple[str, ...] = (
    "events", "character_signals", "world_lore", "hooks", "craft_elements",
)
LEDGER_REQUIRED_FIELDS: tuple[str, ...] = ("chapter", *LEDGER_LIST_FIELDS)
ROSTER_MAX_CHARS = 2_200
ROSTER_ACTIVE_CAP = 35
ROSTER_THREAD_CAP = 12
ROSTER_HOOK_CAP = 15
ROSTER_LORE_CAP = 25

_NEWLINE_RE = re.compile(r"\n")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _index_and_text(item: Any) -> tuple[int, str]:
    """归一单章输入：dict{chapter|index|idx, text|body} 或 (idx, text) 对。"""
    if isinstance(item, Mapping):
        idx = item.get("chapter", item.get("index", item.get("idx")))
        text = item.get("text", item.get("body", ""))
    else:
        idx, text = item[0], item[1]
    return int(idx), str(text or "")


def pack_chapter_windows(
    chapters: Iterable[Any],
    *,
    max_chars: int = WINDOW_MAX_CHARS,
    max_chapters: int = WINDOW_MAX_CHAPTERS,
    chapter_start: int | None = None,
    chapter_end: int | None = None,
) -> list[dict[str, Any]]:
    """连续 1..max_chapters 章 → 窗口 {chapters,text,chars,oversized}；>max_chars 章独占窗。"""
    items = [_index_and_text(c) for c in chapters]
    if chapter_start is not None:
        items = [(i, t) for i, t in items if i >= chapter_start]
    if chapter_end is not None:
        items = [(i, t) for i, t in items if i <= chapter_end]
    windows: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for idx, text in items:
        chars = len(text)
        if chars > max_chars:  # 超大章：独占窗口，不与邻章拼
            if cur is not None:
                windows.append(cur)
                cur = None
            windows.append({"chapters": [idx], "text": text, "chars": chars, "oversized": True})
            continue
        if cur is None:
            cur = {"chapters": [idx], "text": text, "chars": chars, "oversized": False}
        elif cur["chars"] + chars <= max_chars and len(cur["chapters"]) < max_chapters:
            cur["chapters"].append(idx)
            cur["text"] += text
            cur["chars"] = len(cur["text"])
        else:
            windows.append(cur)
            cur = {"chapters": [idx], "text": text, "chars": chars, "oversized": False}
    if cur is not None:
        windows.append(cur)
    return windows


def _paragraph_ends(text: str) -> list[int]:
    """段落边界=每个换行符之后的偏移；无换行 → 空集（退化为整章一段）。"""
    return [m.end() for m in _NEWLINE_RE.finditer(text)]


def _last_boundary(ends: Sequence[int], floor: int, target: int) -> int | None:
    """最大段界 e 满足 floor<e<=target，无则 None（改走硬切）。"""
    i = bisect.bisect_right(ends, target)
    return ends[i - 1] if i and ends[i - 1] > floor else None


def split_oversized_chapter(
    text: str,
    *,
    max_chars: int = WINDOW_MAX_CHARS,
    overlap: int = CHAPTER_OVERLAP_CHARS,
) -> list[str]:
    """超大章 → 带 overlap 字重叠的片段（优先段界，无段界硬切；并集无损覆盖全文）。"""
    text = str(text or "")
    if max_chars <= 0:
        raise ValueError("max_chars 必须 >0")
    if not 0 <= overlap < max_chars:
        raise ValueError("overlap 必须满足 0<=overlap<max_chars")
    if len(text) <= max_chars:
        return [text]
    ends, total, parts, start = _paragraph_ends(text), len(text), [], 0
    while start < total:
        target = start + max_chars
        if target >= total:
            parts.append(text[start:])
            break
        cut = _last_boundary(ends, start + overlap, target) or target
        parts.append(text[start:cut])
        if cut >= total:
            break
        start = cut - overlap  # cut>start+overlap ⇒ 严格前进
    return parts


def strip_json_fence(raw: str) -> str:
    """剥 ```json 栅栏取正文；无栅栏原样去空白。"""
    text = str(raw or "").strip()
    match = _FENCE_RE.search(text)
    return match.group(1).strip() if match else text


def validate_ledger(payload: Any) -> list[str]:
    """校验账本根（返回错误清单，空=合法）：必填字段在 + 列表类型 + chapter 为整数。"""
    if not isinstance(payload, Mapping):
        return ["账本根必须是对象"]
    errors = [f"缺必填根字段: {f}" for f in LEDGER_REQUIRED_FIELDS if f not in payload]
    chapter = payload.get("chapter")
    if chapter is not None and (isinstance(chapter, bool) or not isinstance(chapter, int)):
        errors.append("chapter 必须是整数")
    errors += [
        f"{f} 必须是数组"
        for f in LEDGER_LIST_FIELDS
        if f in payload and not isinstance(payload.get(f), list)
    ]
    return errors


def parse_ledger_json(raw: str, *, chapter: int | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """栅栏剥离 + json.loads + 根校验 → (payload|None, errors)；未带章号时回填 chapter。"""
    try:
        payload = json.loads(strip_json_fence(raw))
    except (json.JSONDecodeError, ValueError) as exc:
        return None, [f"JSON 解析失败: {exc}"]
    if chapter is not None and isinstance(payload, dict) and not payload.get("chapter"):
        payload["chapter"] = int(chapter)
    errors = validate_ledger(payload)
    return (payload if not errors else None), errors


def _canonical(item: Any) -> str:
    """条目去重键：dict 排序 JSON，其余 repr（确定性、可散列）。"""
    if isinstance(item, Mapping):
        try:
            return json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):  # pragma: no cover - default=str 已兜底
            return repr(item)
    return repr(item)


def group_ledgers_by_chapter(
    items: Any, expected: Sequence[int],
) -> list[dict[str, Any]] | None:
    """模型输出的账本对象列表 → 按 ``expected`` 章号对齐的账本列表（缺失/非法 → None）。

    判例（2026-12-14 实测）：模型常把**同一章**拆成多个对象返回（实测第 11 章
    ``chapters:[11,11]`` 内容均合法）。旧实现按数量严格相等判失败 → 切半重试仍失败
    → 误记 degraded（单次事故累计 46 章）。现按章号归组，同章多对象合并去重。
    """
    if not isinstance(items, list) or not items:
        return None
    buckets: dict[int, list[dict[str, Any]]] = {}
    for i, item in enumerate(items):
        if not isinstance(item, Mapping):
            return None
        ch = item.get("chapter")
        if isinstance(ch, bool) or not isinstance(ch, int) or ch not in expected:
            if i >= len(expected):
                continue  # 多余尾巴丢弃，不臆造新章
            ch = int(expected[i])
            item = {**item, "chapter": ch}
        if validate_ledger(item):
            return None
        buckets.setdefault(ch, []).append(dict(item))
    out: list[dict[str, Any]] = []
    for ch in expected:
        parts = buckets.get(ch)
        if not parts:
            return None  # 缺章 → 整窗失败（绝不半真半假）
        out.append(parts[0] if len(parts) == 1 else merge_chapter_ledger_parts(int(ch), parts))
    return out


def merge_chapter_ledger_parts(
    chapter: int,
    parts: Sequence[Any],
    *,
    source_sha256: str = "",
    prompt_hash: str = "",
) -> dict[str, Any]:
    """重叠片账本 → 单章账本：五个列表字段并集去重（只并集、不丢相异条目）。"""
    merged: dict[str, Any] = {
        "chapter": int(chapter),
        "schema_version": LEDGER_SCHEMA_VERSION,
        "source_sha256": str(source_sha256),
        "prompt_hash": str(prompt_hash),
        "merged_parts": len(parts),
    }
    for field in LEDGER_LIST_FIELDS:
        seen: set[str] = set()
        collected: list[Any] = []
        for part in parts:
            if not isinstance(part, Mapping):
                continue
            for item in part.get(field) or []:
                key = _canonical(item)
                if key not in seen:
                    seen.add(key)
                    collected.append(item)
        merged[field] = collected
    return merged


def _clamp(text: str, max_chars: int) -> str:
    """压进 max_chars：先丢末行，单行仍超长才硬切（恒 ≤ 上限）。"""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    lines = text.split("\n")
    while lines and len("\n".join(lines)) > max_chars:
        lines.pop()
    return "\n".join(lines)[:max_chars]


ROSTER_WINDOW_CHAPTERS = 30
ROSTER_HOOK_WINDOW = 60


def hook_bigram_similarity(a: str, b: str) -> float:
    """两段伏笔摘要的字符二元组 Dice 相似度（L2 纯函数，零外部依赖）。"""
    sa = re.sub(r"\s+", "", str(a or ""))
    sb = re.sub(r"\s+", "", str(b or ""))
    if not sa or not sb:
        return 0.0
    if sa == sb:
        return 1.0
    if len(sa) < 2 or len(sb) < 2:
        return 1.0 if sa in sb or sb in sa else 0.0
    ba = {sa[i:i + 2] for i in range(len(sa) - 1)}
    bb = {sb[i:i + 2] for i in range(len(sb) - 1)}
    return (2.0 * len(ba & bb)) / (len(ba) + len(bb))


def precluster_hooks(
    ledgers: Iterable[Mapping[str, Any]],
    name_map: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """L2 确定性伏笔预链接（D1）：按 target_hook_id → 精确摘要 → 同实体+bigram 相似度归并。"""
    nmap = name_map or {}
    clusters: list[dict[str, Any]] = []
    by_local_id: dict[str, dict[str, Any]] = {}
    by_summary: dict[str, dict[str, Any]] = {}

    def _norm_entities(raw: Any) -> list[str]:
        out: list[str] = []
        for e in (raw or []):
            s = str(e or "").strip()
            if s:
                cid = nmap.get(s, s)
                if cid not in out:
                    out.append(cid)
        return out

    def _find_cluster(summary: str, target_id: str, target_hint: str, entities: list[str], ch: int) -> dict[str, Any] | None:
        if target_id and target_id in by_local_id:
            return by_local_id[target_id]
        if summary in by_summary:
            return by_summary[summary]
        probe = target_hint or summary
        best: tuple[float, dict[str, Any] | None] = (0.0, None)
        eset = set(entities)
        for c in clusters:
            first_ch = min(c["plant_chapters"] or [ch])
            if first_ch > ch:
                continue
            sim = hook_bigram_similarity(probe, c["title"])
            shared = bool(eset and (eset & set(c["entities"])))
            threshold = 0.55 if shared else 0.72
            if sim >= threshold and sim > best[0]:
                best = (sim, c)
        return best[1]

    for led in ledgers:
        if not isinstance(led, Mapping):
            continue
        ch = led.get("chapter")
        ch = ch if isinstance(ch, int) else 0
        for idx, h in enumerate(led.get("hooks") or [], 1):
            if not isinstance(h, Mapping):
                continue
            summary = str(h.get("summary") or h.get("text") or "").strip()
            if not summary:
                continue
            action = str(h.get("action") or "plant").strip().lower()
            lid = str(h.get("local_id") or h.get("id") or f"hk_c{ch:04d}_{idx:02d}")
            target_id = str(h.get("target_hook_id") or "").strip()
            target_hint = str(h.get("target_hint") or "").strip()
            entities = _norm_entities(h.get("entities"))
            cluster = _find_cluster(summary, target_id, target_hint, entities, ch)
            if cluster is None:
                cluster = {
                    "id": f"hook_{len(clusters) + 1:03d}",
                    "title": summary,
                    "tier": "minor",
                    "status": "open",
                    "plant_chapters": [],
                    "advance_chapters": [],
                    "resolve_chapters": [],
                    "drop_chapters": [],
                    "entities": list(entities),
                    "raw_local_ids": [],
                }
                clusters.append(cluster)
                by_summary[summary] = cluster
            by_local_id[lid] = cluster
            if lid not in cluster["raw_local_ids"]:
                cluster["raw_local_ids"].append(lid)
            for e in entities:
                if e not in cluster["entities"]:
                    cluster["entities"].append(e)
            bucket = (
                "resolve_chapters" if action == "resolve" else
                "drop_chapters" if action == "drop" else
                "advance_chapters" if action in ("advance", "reinforce") else
                "plant_chapters"
            )
            if ch and ch not in cluster[bucket]:
                cluster[bucket].append(ch)

    for c in clusters:
        all_ch = sorted(set(c["plant_chapters"] + c["advance_chapters"] + c["resolve_chapters"] + c["drop_chapters"]))
        span = (all_ch[-1] - all_ch[0]) if len(all_ch) >= 2 else 0
        if c["resolve_chapters"]:
            c["status"] = "resolved" if c["plant_chapters"] else "orphan_resolve"
        elif c["drop_chapters"]:
            c["status"] = "dropped"
        else:
            c["status"] = "open"
        if span >= 15 or len(c["advance_chapters"]) >= 2 or (c["plant_chapters"] and c["resolve_chapters"]):
            c["tier"] = "major"
    return clusters


def partition_character_candidates(
    characters: Sequence[Mapping[str, Any]], *, core_cap: int = 60, long_tail_cap: int = 180,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """D2 分层人物候选召回 → ``(core, long_tail, background)``（消灭 60 人硬截断吃掉马甲）。"""
    rows = [dict(c) for c in characters if isinstance(c, Mapping)]
    core = rows[:core_cap]
    core_names = {str(c.get("name") or "") for c in core}
    long_tail: list[dict[str, Any]] = []
    background: list[dict[str, Any]] = []
    for row in rows[core_cap:]:
        count = int(row.get("count") or 0)
        cooc = set(row.get("co_occurrence") or [])
        minor_pool = bool(row.get("minor_pool"))
        if len(long_tail) < long_tail_cap and (count >= 2 or not minor_pool or bool(cooc & core_names)):
            long_tail.append(row)
        else:
            background.append(row)
    return core, long_tail, background


class RollingRoster:
    """滚动实体名册（≤``ROSTER_MAX_CHARS`` 字）：近 30 章滑动窗口活跃角色 + 带 local_id 的活跃伏笔池。"""

    def __init__(self, max_chars: int = ROSTER_MAX_CHARS, window_chapters: int = ROSTER_WINDOW_CHAPTERS) -> None:
        self.max_chars = int(max_chars)
        self.window_chapters = max(1, int(window_chapters))
        self.last_chapter = 0
        self._chars: dict[str, dict[str, Any]] = {}
        self._threads: dict[str, int] = {}
        self._hooks: dict[str, dict[str, Any]] = {}
        self._lore: dict[str, int] = {}

    def _close_hook(self, summary: str, target_id: str, target_hint: str, entities: set[str]) -> None:
        if target_id and target_id in self._hooks:
            self._hooks.pop(target_id, None)
            return
        if summary in self._hooks:
            self._hooks.pop(summary, None)
            return
        for key, info in list(self._hooks.items()):
            if info.get("summary") == summary:
                self._hooks.pop(key, None)
                return
        probe = target_hint or summary
        best_key, best_sim = "", 0.0
        for key, info in self._hooks.items():
            sim = hook_bigram_similarity(probe, str(info.get("summary") or ""))
            shared = bool(entities and (entities & set(info.get("entities") or [])))
            if sim >= (0.65 if shared else 0.75) and sim > best_sim:
                best_key, best_sim = key, sim
        if best_key:
            self._hooks.pop(best_key, None)

    def update(self, ledger: Mapping[str, Any]) -> None:
        """从单章账本增量吸收四类实体（30 章滑窗计数、别名累积、伏笔 ID/模糊匹配出册）。"""
        if not isinstance(ledger, Mapping):
            return
        ch = ledger.get("chapter")
        ch = ch if isinstance(ch, int) else self.last_chapter
        self.last_chapter = max(self.last_chapter, ch)
        for sig in ledger.get("character_signals") or []:
            if not isinstance(sig, Mapping):
                continue
            name = str(sig.get("name") or "").strip()
            if not name:
                continue
            row = self._chars.setdefault(name, {"aliases": [], "count": 0, "last": 0, "chapters": []})
            row["count"] += 1
            row["last"] = max(row["last"], ch)
            if ch and (not row["chapters"] or row["chapters"][-1] != ch):
                row["chapters"].append(ch)
            for alias in sig.get("aliases") or []:
                alias = str(alias).strip()
                if alias and alias != name and alias not in row["aliases"]:
                    row["aliases"].append(alias)
        for ev in ledger.get("events") or []:
            if isinstance(ev, Mapping) and str(ev.get("thread") or "").strip():
                self._threads[str(ev["thread"]).strip()] = ch
        for hook in ledger.get("hooks") or []:
            if not isinstance(hook, Mapping):
                continue
            summary = str(hook.get("summary") or hook.get("text") or "").strip()
            if not summary:
                continue
            action = str(hook.get("action") or "plant").strip().lower()
            lid = str(hook.get("local_id") or hook.get("id") or "").strip()
            target_id = str(hook.get("target_hook_id") or "").strip()
            target_hint = str(hook.get("target_hint") or "").strip()
            entities = {str(e).strip() for e in (hook.get("entities") or []) if str(e).strip()}
            if action in ("resolve", "drop"):
                self._close_hook(summary, target_id, target_hint, entities)
            else:
                key = lid or summary
                self._hooks[key] = {
                    "local_id": lid, "summary": summary, "chapter": ch,
                    "action": action, "entities": sorted(entities),
                }
        for entry in ledger.get("world_lore") or []:
            if isinstance(entry, Mapping):
                term = str(entry.get("term") or entry.get("name") or "").strip()
                if term:
                    self._lore[term] = ch

    def _recent(self, mapping: Mapping[str, int]) -> list[str]:
        """章号新近优先、再字典序（确定性）排序的键清单。"""
        return [k for k, _ in sorted(mapping.items(), key=lambda kv: (-kv[1], kv[0]))]

    def _window_count(self, chapters: Sequence[int]) -> int:
        floor = max(1, self.last_chapter - self.window_chapters + 1)
        return sum(1 for c in chapters if c >= floor)

    def state(self) -> dict[str, list[Any]]:
        """四段名册快照（已按配额 35/12/15/25 截断），角色按近 30 章滑窗活跃度优先排序。"""
        chars = sorted(
            self._chars.items(),
            key=lambda kv: (-self._window_count(kv[1].get("chapters") or []), -kv[1]["count"], -kv[1]["last"], kv[0]),
        )
        hook_floor = max(1, self.last_chapter - ROSTER_HOOK_WINDOW + 1)
        hooks = sorted(
            self._hooks.items(),
            key=lambda kv: (-(1 if kv[1]["chapter"] >= hook_floor else 0), -kv[1]["chapter"], kv[0]),
        )
        return {
            "characters": [
                {"name": n, "aliases": r["aliases"][:3], "count": r["count"],
                 "recent_count": self._window_count(r.get("chapters") or [])}
                for n, r in chars[:ROSTER_ACTIVE_CAP]
            ],
            "threads": self._recent(self._threads)[:ROSTER_THREAD_CAP],
            "hooks": [
                {"local_id": h.get("local_id") or "", "summary": h["summary"],
                 "chapter": h["chapter"], "action": h["action"]}
                for _, h in hooks[:ROSTER_HOOK_CAP]
            ],
            "lore": self._recent(self._lore)[:ROSTER_LORE_CAP],
        }

    def render(self) -> str:
        """四段名册文本，恒 ≤ max_chars 字（注入 Phase 1 窗口提示词头部）。"""
        snap = self.state()
        lines: list[str] = []
        if snap["characters"]:
            lines.append("【活跃角色】" + "、".join(
                f"{c['name']}（{'、'.join(c['aliases'])}）" if c["aliases"] else c["name"]
                for c in snap["characters"]
            ))
        if snap["threads"]:
            lines.append("【未结线索】" + "；".join(snap["threads"]))
        if snap["hooks"]:
            lines.append("【开放伏笔】" + "；".join(
                f"[{h['local_id']}@第{h['chapter']}章]{h['summary']}" if h.get("local_id") else h["summary"]
                for h in snap["hooks"]
            ))
        if snap["lore"]:
            lines.append("【世界观词条】" + "；".join(snap["lore"]))
        return _clamp("\n".join(lines), self.max_chars)
