"""StoryBible Phase 2 · 全局语义实体消歧与支线聚类（SB-M1；正典=《musespiral-百万级长篇逆向设定集
详细设计-2026-12-12》§2/§3.2/§4.1）。

读 Phase 1 的 ``bible/ledger/*.json``，先用 **L2 确定性候选预统计**（``build_resolution_candidates``：
人名频次/首末章/共现/身份描述/边缘名预归 ``minor_pool``，线索标签与世界观词条频次），再经**唯一 LLM 出口**
``gateway.chat_policed(task="bible_resolve_global", cache=False)`` 走**3 次分域裁决**（A 人物别名/马甲合并 +
重要性分层、B 分卷大阶段 + 主/支线聚类、C 世界观词条归一化），落盘 ``bible/resolution_map.yaml``（人工改表前
自动备份 ``.bak.<ts>``）。``pause_after_resolve=True``（默认）置 ``status="awaiting_review"`` 供人工核对续跑。

纪律：本文件是提示词组装点（零模型/供应商方言，F45）；LLM 只经 gateway；表走 ``atomic_write_bytes``。"""
from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ...core.fiction.bible_index import build_inverted_index, build_name_map
from ...core.fiction.story_bible import partition_character_candidates, precluster_hooks, strip_json_fence
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.storage.filesystem import atomic_write_bytes
from .bible_extract import bible_dir, load_ledgers, report_progress

__all__ = ["RESOLUTION_FILE", "TASK", "build_resolution_candidates", "load_resolution",
           "resolution_path", "run_phase2", "save_resolution"]

TASK = "bible_resolve_global"
RESOLUTION_FILE = "resolution_map.yaml"
RESOLVE_TEMPERATURE = 0.3
WORLD_CATEGORIES: tuple[str, ...] = (
    "power_system", "factions", "items_and_cheats", "locations", "world_rules",
)
IMPORTANCE_LEVELS: tuple[str, ...] = ("protagonist", "major", "antagonist", "supporting", "minor")
_CAND_CHARS_CAP = 60   # 送模型的人物候选上限
_CAND_LORE_CAP = 60    # 送模型的世界观词条上限
_COOC_CAP = 8

_RESOLVE_HEAD = """[任务]
你是长篇小说全要素设定集的**全局消歧裁决器**。下方 [输入] 是 L2 确定性预统计的候选数据；
请据其裁决，**只输出一个 ```json 代码围栏**，围栏内为 JSON 对象，不要输出任何解释。"""

_SECTION_A = """[裁决A · 人物消歧与分层]
输入为全部原始人名的频次/首末章/共现/身份描述。合并同一人的别名/马甲/身份反转，按重要度分层；
仅出现 1–2 次且无关键事件者归 minor；id 用英文短标识。输出格式：
{"characters": [{"id": "c_main", "canonical": "规范名", "aliases": ["别名/马甲"],
  "importance": "protagonist|major|antagonist|supporting|minor", "merge_note": "合并依据"}]}"""

_SECTION_B = """[裁决B · 分卷大阶段与主/支线聚类]
输入为线索标签分布与章号区间。划分全书剧情大阶段，并抽取 1 条主线 + 3..15 条独立具名支线。
每条支线须显式列出其归并覆盖的原始 raw_threads 标签与核心人物 key_characters。输出格式：
{"phases": [{"id": "p1", "name": "阶段名", "chapter_start": 1, "chapter_end": 100}],
 "main": {"id": "main", "name": "主线名", "chapter_start": 1, "chapter_end": 100, "summary": "一句话"},
 "subplots": [{"id": "sp1", "name": "支线名", "chapters": [10, 40], "raw_threads": ["原始标签"], "key_characters": ["核心人物名"], "summary": "一句话"}]}"""

_SECTION_A_TAIL = """[裁决A2 · 长尾马甲归队]
输入包含已确立的核心人物锚点（core）以及长尾候选人物（long_tail）。
判断每个长尾候选是否为某核心人物的别名/马甲（merge_into 填 core.id），或独立配角（new_supporting），或龙套（drop）。输出格式：
{"merges": [{"alias": "长尾名", "target_id": "c_main"}],
 "supporting": [{"id": "c_sub", "canonical": "配角名", "aliases": [], "importance": "supporting"}]}"""

_SECTION_D_HOOKS = """[裁决D · 伏笔归并与分级]
输入为 L2 预聚类后的伏笔簇清单。请合并语义相同的伏笔簇，确认回收状态并标注 tier（major=长线关键伏笔 / minor=短线小悬念）。输出格式：
{"hooks": [{"id": "hook_001", "title": "规范伏笔名", "tier": "major|minor", "status": "resolved|open|dropped|orphan_resolve",
  "merge_ids": ["hook_001", "hook_005"]}]}"""

_SECTION_C = """[裁决C · 世界观词条归一化]
输入为世界观词条频次。把同义/近义词条归并为规范词条，分入五类。输出格式：
{"power_system": [{"id": "w1", "canonical": "规范词", "aliases": [], "summary": "一句话"}],
 "factions": [], "items_and_cheats": [], "locations": [], "world_rules": []}"""


# ── L2 确定性候选预统计（§3.2.1）────────────────────────────────────────────


def _has_key_event(signals: Sequence[Any]) -> bool:
    """信号中是否带关键事件/立场/境界标记（边缘名预归 minor 的反例）。"""
    return any(str(s.get("key_event") or s.get("stance") or s.get("realm") or "").strip()
               for s in signals if isinstance(s, Mapping))


def build_resolution_candidates(ledgers: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """全部账本 → 候选表 ``{characters, threads, lore}``（零 I/O，确定性排序）。"""
    items = [led for led in ledgers if isinstance(led, Mapping)]
    index = build_inverted_index(items)
    per_chapter: dict[int, set[str]] = {}
    for led in items:
        ch = led.get("chapter")
        ch = ch if isinstance(ch, int) else 0
        names = {str(s.get("name") or "").strip() for s in led.get("character_signals") or []
                 if isinstance(s, Mapping) and str(s.get("name") or "").strip()}
        per_chapter.setdefault(ch, set()).update(names)
    cooc: dict[str, dict[str, int]] = {}
    for names in per_chapter.values():
        for a in names:
            for b in names:
                if a != b:
                    cooc.setdefault(a, {}).setdefault(b, 0)
                    cooc[a][b] += 1
    characters: list[dict[str, Any]] = []
    for cid, row in index.items():
        signals = row["signals"]
        descs = [str(s.get("text") or s.get("summary") or "").strip() for s in signals if isinstance(s, Mapping)]
        descs = [d for d in descs if d][:5]
        near = sorted(cooc.get(cid, {}).items(), key=lambda kv: (-kv[1], kv[0]))
        characters.append({
            "name": cid, "count": row["count"], "first_chapter": row["first_chapter"],
            "last_chapter": row["last_chapter"], "descriptions": descs,
            "co_occurrence": [name for name, _ in near[:_COOC_CAP]],
            "minor_pool": row["count"] <= 2 and not _has_key_event(signals),
        })
    characters.sort(key=lambda c: (-c["count"], c["name"]))
    threads: dict[str, int] = {}
    lore: dict[str, int] = {}
    for led in items:
        for ev in led.get("events") or []:
            label = str(ev.get("thread") or "").strip() if isinstance(ev, Mapping) else ""
            if label:
                threads[label] = threads.get(label, 0) + 1
        for entry in led.get("world_lore") or []:
            term = ""
            if isinstance(entry, Mapping):
                term = str(entry.get("term") or entry.get("name") or "").strip()
            if term:
                lore[term] = lore.get(term, 0) + 1
    return {
        "characters": characters,
        "threads": [{"label": k, "count": v} for k, v in sorted(threads.items(), key=lambda kv: (-kv[1], kv[0]))[:40]],
        "lore": [{"term": k, "count": v} for k, v in sorted(lore.items(), key=lambda kv: (-kv[1], kv[0]))[:80]],
    }


# ── 三次分域裁决（唯一 LLM 出口）────────────────────────────────────────────


def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any, run_id: str | None = None) -> dict[str, Any]:
    """唯一 LLM 出口（治理层：预算 → 记账；生成类恒 ``cache=False``）。"""
    kwargs: dict[str, Any] = {"task": TASK, "temperature": temperature, "cache": False, "chat_fn": chat_fn}
    if run_id:
        kwargs["run_id"] = run_id
    return gateway.chat_policed(messages, **kwargs)


def _resolve_call(section: str, body: str, chat_fn: Any, stats: dict[str, Any]) -> dict[str, Any]:
    """一次分域裁决 → 解析后的 JSON 段（预算态上抛；坏产出/传输异常 → 空段，不拖垮整批）。"""
    messages = [{"role": "user", "content": f"{_RESOLVE_HEAD}\n\n{section}\n\n[输入]\n{body}"}]
    with stats["lock"]:
        stats["calls"] += 1
    try:
        out = _chat(messages, temperature=RESOLVE_TEMPERATURE, chat_fn=chat_fn, run_id=stats.get("run_id"))
        if stats.get("tracker") is not None:
            stats["tracker"].record_call(out)
    except BudgetExceeded:
        raise
    except Exception:  # noqa: BLE001
        return {}
    try:
        data = json.loads(strip_json_fence(str(out.get("text") or "")))
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _character_entries(section: Mapping[str, Any]) -> list[dict[str, Any]]:
    """人物裁决段 → 规整条目（``id`` 缺失丢弃；``canonical`` 缺省用 ``id``）。"""
    out: list[dict[str, Any]] = []
    for entry in _as_list(section.get("characters")):
        if not isinstance(entry, Mapping):
            continue
        cid = str(entry.get("id") or entry.get("canonical") or "").strip()
        if not cid:
            continue
        importance = str(entry.get("importance") or "supporting").strip()
        out.append({
            "id": cid, "canonical": str(entry.get("canonical") or cid).strip(),
            "aliases": [str(a).strip() for a in _as_list(entry.get("aliases")) if str(a).strip()],
            "importance": importance if importance in IMPORTANCE_LEVELS else "supporting",
            "merge_note": str(entry.get("merge_note") or "").strip(),
        })
    return out


def _merge_hook_clusters(pre: list[dict[str, Any]], llm_section: Mapping[str, Any]) -> list[dict[str, Any]]:
    """将 Phase 2D LLM 归并结果回填到 L2 预聚类伏笔簇；LLM 未返回则保留 L2 确定性结果。"""
    by_id = {c["id"]: dict(c) for c in pre}
    llm_hooks = _as_list(llm_section.get("hooks"))
    if not llm_hooks:
        return pre
    consumed: set[str] = set()
    merged: list[dict[str, Any]] = []
    for h in llm_hooks:
        if not isinstance(h, Mapping):
            continue
        mids = [str(x) for x in _as_list(h.get("merge_ids")) if str(x) in by_id and str(x) not in consumed]
        hid = str(h.get("id") or "")
        if not mids and hid in by_id and hid not in consumed:
            mids = [hid]
        if not mids:
            continue
        base = dict(by_id[mids[0]])
        for mid in mids[1:]:
            other = by_id[mid]
            for k in ("plant_chapters", "advance_chapters", "resolve_chapters", "drop_chapters", "entities", "raw_local_ids"):
                base[k] = sorted(set(base.get(k) or []) | set(other.get(k) or []))
        for mid in mids:
            consumed.add(mid)
        if str(h.get("title") or "").strip():
            base["title"] = str(h["title"]).strip()
        if str(h.get("tier") or "").strip() in ("major", "minor"):
            base["tier"] = str(h["tier"]).strip()
        if str(h.get("status") or "").strip() in ("resolved", "open", "dropped", "orphan_resolve"):
            base["status"] = str(h["status"]).strip()
        merged.append(base)
    for c in pre:
        if c["id"] not in consumed:
            merged.append(c)
    return merged


def _assemble(book_hash: str, chars: Mapping[str, Any], plot: Mapping[str, Any],
              world: Mapping[str, Any], hooks: list[dict[str, Any]] | None = None,
              background_count: int = 0) -> dict[str, Any]:
    """四段裁决 → ``resolution_map``（``characters`` 为单一真相源，同步生成兼容 ``name_map``）。"""
    characters = _character_entries(chars)
    name_map: dict[str, str] = {}
    for entry in characters:
        for name in (entry["canonical"], entry["id"], *entry["aliases"]):
            name_map.setdefault(name, entry["id"])
    main = plot.get("main")
    out: dict[str, Any] = {
        "book_hash": str(book_hash), "schema_version": 2,
        "generated": datetime.now().isoformat(timespec="seconds"),
        "characters": characters, "name_map": name_map,
        "phases": [p for p in _as_list(plot.get("phases")) if isinstance(p, Mapping)],
        "main": dict(main) if isinstance(main, Mapping) else {},
        "subplots": [s for s in _as_list(plot.get("subplots")) if isinstance(s, Mapping)],
        "world_lore": {cat: [e for e in _as_list(world.get(cat)) if isinstance(e, Mapping)]
                       for cat in WORLD_CATEGORIES},
    }
    if hooks is not None:
        out["hooks"] = hooks
    if background_count:
        out["background_mentions_count"] = int(background_count)
    return out


def resolution_path(root: str | Path, book_hash: str) -> Path:
    """消歧映射文件 ``.../bible/resolution_map.yaml``（人工可编辑）。"""
    return bible_dir(root, book_hash) / RESOLUTION_FILE


def load_resolution(root: str | Path, book_hash: str) -> dict[str, Any] | None:
    """读 ``resolution_map.yaml``；缺失/损坏 → None（读面宽容）。"""
    try:
        data = yaml.safe_load(resolution_path(root, book_hash).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def _backup(path: Path) -> Path | None:
    """改写前备份既有表为 ``<name>.bak.<ts>``（同秒冲突加 ``-N``）；无表则 None。"""
    if not path.exists():
        return None
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{path.name}.bak.{ts}")
    seq = 0
    while bak.exists():
        seq += 1
        bak = path.with_name(f"{path.name}.bak.{ts}-{seq}")
    atomic_write_bytes(bak, path.read_bytes())
    return bak


def save_resolution(root: str | Path, book_hash: str, text: str) -> dict[str, Any]:
    """人工校正后的消歧表落盘（SB-M3 检查点续跑入口，设计 §3.2.3）：先 YAML 解析与别名冲突校验，
    再 ``.bak.<ts>`` 备份既有表，最后 ``atomic_write_bytes`` **逐字节写入人工文本**（不重排、不丢注释）；
    解析或结构校验失败抛 ``ValueError`` 且**零写入**（既有表与备份都不动）。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"resolution_map 不是合法 YAML：{exc}") from None
    if not isinstance(data, dict):
        raise ValueError("resolution_map 必须是 YAML 映射（对象）")
    chars = data.get("characters")
    if chars is not None:
        if not isinstance(chars, list):
            raise ValueError("resolution_map.characters 必须是数组")
        claimed: dict[str, str] = {}
        for i, entry in enumerate(chars):
            if not isinstance(entry, Mapping):
                raise ValueError(f"characters[{i}] 必须是对象")
            cid = str(entry.get("id") or entry.get("canonical") or "").strip()
            if not cid:
                raise ValueError(f"characters[{i}] 缺少 id/canonical")
            aliases = entry.get("aliases") or []
            if not isinstance(aliases, list):
                raise ValueError(f"characters[{i}].aliases 必须是数组")
            for raw in (entry.get("canonical"), *aliases):
                name = str(raw or "").strip()
                if not name:
                    continue
                prev = claimed.get(name)
                if prev is not None and prev != cid:
                    raise ValueError(f"别名冲突：「{name}」同时归属 {prev} 与 {cid}")
                claimed[name] = cid
    path = resolution_path(root, book_hash)
    backup = _backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, str(text).encode("utf-8"))
    return {"book_hash": str(book_hash), "resolution_map": str(path),
            "backup": str(backup) if backup else "", "characters": len(data.get("characters") or []),
            "subplots": len(data.get("subplots") or [])}


def _section_body(candidates: Mapping[str, Any], items: Sequence[Mapping[str, Any]], kind: str) -> str:
    """三段裁决各自的输入正文（JSON，限面防腐；B 段附章节跨度与线索标签）。"""
    if kind == "A":
        payload = candidates["characters"][:_CAND_CHARS_CAP]
    elif kind == "B":
        chapters = [int(led["chapter"]) for led in items if isinstance(led.get("chapter"), int)]
        payload = {"chapter_span": [min(chapters), max(chapters)] if chapters else [0, 0],
                   "total_chapters": len(chapters), "threads": candidates["threads"]}
    else:
        payload = {"lore": candidates["lore"][:_CAND_LORE_CAP]}
    return json.dumps(payload, ensure_ascii=False, indent=1)


def run_phase2(root: str | Path, book_hash: str, *, ledgers: Iterable[Mapping[str, Any]] | None = None,
               pause_after_resolve: bool = True, chat_fn: Any = None,
               runner: Any = None, job_id: str | None = None, on_progress: Any = None,
               usage_tracker: Any = None) -> dict[str, Any]:
    """Phase 2 主入口：账本 → ``resolution_map.yaml``（3 次分域裁决 + 检查点 + 备份）。"""
    items = [led for led in (ledgers if ledgers is not None else load_ledgers(root, book_hash))
             if isinstance(led, Mapping)]
    candidates = build_resolution_candidates(items)
    stats: dict[str, Any] = {"calls": 0, "lock": threading.Lock(), "run_id": f"bible:{book_hash}", "tracker": usage_tracker}
    _meta = lambda: (usage_tracker.snapshot(phase_key="phase2") if usage_tracker is not None else {"phase_key": "phase2"})
    core_chars, long_tail, background = partition_character_candidates(candidates["characters"], core_cap=_CAND_CHARS_CAP)
    has_hooks = any(bool(led.get("hooks")) for led in items)
    total_steps = 3 + (1 if long_tail else 0) + (1 if has_hooks else 0)
    step = 0
    report_progress(runner, job_id, done=step, total=total_steps, phase="phase2:resolve",
                    stage=f"Phase 2 全局消歧 {step}/{total_steps}", on_progress=on_progress, meta=_meta())
    chars = _resolve_call(_SECTION_A, json.dumps(core_chars, ensure_ascii=False, indent=1), chat_fn, stats)
    step += 1
    if long_tail:
        char_list = _character_entries(chars)
        by_cid = {c["id"]: c for c in char_list}
        anchors = [{"id": c["id"], "canonical": c["canonical"], "aliases": c["aliases"][:4]} for c in char_list]
        for off in range(0, len(long_tail), _CAND_CHARS_CAP):
            batch = long_tail[off:off + _CAND_CHARS_CAP]
            tail_out = _resolve_call(
                _SECTION_A_TAIL,
                json.dumps({"core": anchors, "long_tail": batch}, ensure_ascii=False, indent=1),
                chat_fn, stats,
            )
            for m in _as_list(tail_out.get("merges")):
                if isinstance(m, Mapping):
                    tid, alias = str(m.get("target_id") or "").strip(), str(m.get("alias") or "").strip()
                    if tid in by_cid and alias and alias not in by_cid[tid]["aliases"]:
                        by_cid[tid]["aliases"].append(alias)
            for s in _character_entries({"characters": tail_out.get("supporting") or []}):
                if s["id"] not in by_cid:
                    char_list.append(s)
                    by_cid[s["id"]] = s
        chars = {"characters": char_list}
        step += 1
    report_progress(runner, job_id, done=step, total=total_steps, phase="phase2:resolve",
                    stage=f"Phase 2 全局消歧 {step}/{total_steps}", on_progress=on_progress, meta=_meta())
    plot = _resolve_call(_SECTION_B, _section_body(candidates, items, "B"), chat_fn, stats)
    step += 1
    report_progress(runner, job_id, done=step, total=total_steps, phase="phase2:resolve",
                    stage=f"Phase 2 全局消歧 {step}/{total_steps}", on_progress=on_progress, meta=_meta())
    world = _resolve_call(_SECTION_C, _section_body(candidates, items, "C"), chat_fn, stats)
    step += 1
    canonical_hooks: list[dict[str, Any]] | None = None
    if has_hooks:
        nmap = build_name_map({"characters": _character_entries(chars)})
        pre_hooks = precluster_hooks(items, nmap)
        if len(pre_hooks) > 1:
            llm_hooks = _resolve_call(
                _SECTION_D_HOOKS,
                json.dumps(pre_hooks[:80], ensure_ascii=False, indent=1),
                chat_fn, stats,
            )
            canonical_hooks = _merge_hook_clusters(pre_hooks, llm_hooks)
        else:
            canonical_hooks = pre_hooks
        step += 1
    resolution = _assemble(str(book_hash), chars, plot, world, hooks=canonical_hooks,
                           background_count=len(background))
    path = resolution_path(root, book_hash)
    backup = _backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, yaml.safe_dump(resolution, allow_unicode=True, sort_keys=False).encode("utf-8"))
    status = "awaiting_review" if pause_after_resolve else "resolved"
    report_progress(runner, job_id, done=total_steps, total=total_steps, phase="phase2:resolve",
                    stage=f"Phase 2 全局消歧 {total_steps}/{total_steps}", on_progress=on_progress, meta=_meta())
    return {
        "book_hash": str(book_hash), "phase": "phase2", "status": status,
        "resolution_map": str(path), "backup": str(backup) if backup else "",
        "calls": stats["calls"], "pause_after_resolve": bool(pause_after_resolve),
        "characters": len(resolution["characters"]),
        "plotlines": 1 + len(resolution["subplots"]),
        "hooks": len(canonical_hooks or []),
    }
