"""StoryBible Phase 3/4 · 四轴专题合成 + 超长渐进折叠 + 确定性核验（SB-M2）。
正典=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§3.3/§3.4/§4.1/§4.2。

Phase 3：L2 ``build_inverted_index`` 内存投影（**绝不改写账本**）→ 四轴合成（人物/脉络/世界观五类/伏笔与技法）。单轴切片
≤32,000 字一次合成；超长 → ``bucket_phases`` 分桶逐桶《阶段演变卡》，末次终盘归约出完整 ``progressions``；每张卡按
``input_slice_sha256`` 原子缓存（卡文件即缓存，改别名只重跑 1 张，二跑零 LLM）。Phase 4：``verify_cards`` + ``build_quality_scorecard``
→ ``quality_scorecard.json``。唯一 LLM 出口 ``gateway.chat_policed(task=TASK, cache=False)``；本文件是提示词组装点（零厂商/模型方言，F45）；落盘走原子写。
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from ...core.fiction.bible_index import (
    build_inverted_index, build_name_map, build_quality_scorecard, bucket_phases, verify_cards,
)
from ...core.fiction.story_bible import strip_json_fence
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.storage.filesystem import atomic_write_bytes
from .bible_extract import bible_dir, load_ledgers, report_progress
from .bible_resolve import load_resolution

__all__ = ["AXES", "CORE_LEVELS", "SCORECARD_FILE", "TASK", "WORLD_CATEGORIES", "load_cards",
           "run_phase3", "run_phase4"]

TASK = "bible_synthesize_axis"
SYNTH_TEMPERATURE = 0.3
CORE_LEVELS: tuple[str, ...] = ("protagonist", "major", "antagonist")
AXES: tuple[str, ...] = ("character", "plotline", "world_lore", "hook_ledger", "craft_element")
WORLD_CATEGORIES: tuple[str, ...] = ("power_system", "factions", "items_and_cheats", "locations", "world_rules")
SCORECARD_FILE, MINOR_INDEX_CAP = "quality_scorecard.json", 500
# 各轴终版卡的 JSON 形状提示（只给形状，零厂商/模型字样——F45 方言门）
_AXIS_SCHEMA: dict[str, str] = {
    "character": '{"id":"","canonical":"","role":"","appearance":"","personality":"","speech_style":"","narrative_function":"","quotes":[{"text":"","chapter":1}],"progressions":[{"chapter_start":1,"chapter_end":10,"stage":"","change":""}],"relations":[{"target_name":"","trajectory":""}],"evidence_chapters":[1]}',
    "plotline": '{"id":"","name":"","kind":"main|subplot","summary":"","progressions":[{"chapter_start":1,"chapter_end":10,"stage":"","change":""}],"turning_points":[{"chapter":1,"text":""}],"evidence_chapters":[1]}',
    "world_lore": '{"id":"","category":"","canonical":"","summary":"","rules":["规则"],"evidence_chapters":[1]}',
    "hook_ledger": '{"id":"","summary":"","chain":[{"chapter":1,"action":"plant|reinforce|advance|resolve|drop","note":""}],"closed":true,"evidence_chapters":[1]}',
    "craft_element": '{"id":"","kind":"","formula":"","examples":[{"chapter":1,"note":"","quote":""}],"evidence_chapters":[1]}',
}

_SYNTH_HEAD = """[任务]
你是长篇小说逆向设定集的**专题合成器**。下方 [输入] 是倒排切片（每条以 [章号] 起首）。
只输出一个 ```json 代码围栏，围栏内为 JSON 对象，不要输出任何解释。

[专题] {axis}
[输出格式]
{schema}

[硬性规则]
1. evidence_chapters 只能是输入里出现过的章号（整数），不得越界或臆造。
2. 代表台词/引证必须是输入中逐字出现的子串（输入里以「原话：」「原文：」标出的整句可直接逐字引用）；
   引用某句时，其所在章号必须同时列入 evidence_chapters，使该引证可被原文核验；锚不上就改写为概述，绝不冒充原话。
3. 只依据输入，不得编造输入里没有出现的设定。"""

_FOLD_HEAD = """[任务]
你是长篇小说逆向设定集的**阶段折叠器**。下方 [输入] 是同一标题在某一剧情大阶段内的信号切片（每条以 [章号] 起首）。
只输出一个 ```json 代码围栏，围栏内为该阶段的《阶段演变卡》：
{"stage": "阶段名", "chapter_start": 1, "chapter_end": 100,
 "progressions": [{"chapter_start": 1, "chapter_end": 100, "change": "该阶段的关键演变"}],
 "signals": ["该阶段要点"]}"""

_REDUCE_HEAD = """[任务]
你是长篇小说逆向设定集的**终版归约器**。下方 [输入] 是同一标题各阶段的《阶段演变卡》（JSON 数组）。
只输出一个 ```json 代码围栏，归约为终版设定卡；`progressions` 必须**完整覆盖全部阶段**（逐阶段一条，不得丢弃）。

[专题] {axis}
[输出格式]
{schema}"""


# 逐字引证字段（Phase 1 抽取的典型台词原话 ``quote`` / 名场面原文 ``anchor``）→ 切片内标签：
# 原样带入切片，合成器即可把原句**逐字**复用到卡上，使 Phase 4 归一化子串核验能命中（设计 §3.4 verified）。
_VERBATIM_FIELDS: tuple[tuple[str, str], ...] = (("quote", "原话"), ("anchor", "原文"))


def _signal_line(sig: Mapping[str, Any]) -> str:
    """单条信号 → ``[章号] 描述｜原话：…｜原文：…``（逐字字段原样带入；描述与逐字字段皆空 → 空串）。"""
    parts = [str(sig.get("text") or sig.get("summary") or "").strip()]
    parts += [f"{label}：{str(sig.get(f) or '').strip()}"
              for f, label in _VERBATIM_FIELDS if str(sig.get(f) or "").strip()]
    body = "｜".join(p for p in parts if p)
    return f"[{sig.get('chapter', 0)}] {body}" if body else ""


def _signals_text(signals: Sequence[Mapping[str, Any]]) -> str:
    """信号序列 → 逐章文本（``[章号] 内容``；逐字引证字段 ``quote``/``anchor`` 原样带入，空条跳过）。"""
    lines = [_signal_line(s) for s in signals if isinstance(s, Mapping)]
    return "\n".join(line for line in lines if line)


def _card_base(root: str | Path, book_hash: str, rel: str) -> Path:
    """卡基名（无后缀）``.../bible/<rel>``（rel 如 ``characters/c_main``）。"""
    return bible_dir(root, book_hash) / rel


def _read_cached(base: Path, sha: str) -> dict[str, Any] | None:
    """单卡命中判据：``.yaml`` 在 + ``input_slice_sha256`` 与当前切片同 + 非失败占位（防缓存投毒）。"""
    try:
        data = yaml.safe_load(Path(str(base) + ".yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    if (isinstance(data, dict) and data.get("input_slice_sha256") == sha
            and data.get("synth_status") != "failed"):
        return data
    return None


def _render_md(card: Mapping[str, Any]) -> str:
    """设定卡 → 可读 Markdown（仅供人读，不参与任何回读）。"""
    lines = [f"# {card.get('canonical') or card.get('name') or card.get('id') or '设定卡'}"]
    lines += [f"- {k}：{card[k]}" for k in ("summary", "role", "appearance", "personality", "speech_style",
                                            "narrative_function", "formula") if card.get(k)]
    lines += [f"- 第{p.get('chapter_start', '?')}–{p.get('chapter_end', '?')}章：{p.get('change') or ''}"
              for p in card.get("progressions") or [] if isinstance(p, Mapping)]
    return "\n".join(lines) + "\n"


def _write_card(base: Path, card: Mapping[str, Any]) -> None:
    """原子落 ``<base>.yaml`` + ``<base>.md``（tmp + os.replace）。"""
    base.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(Path(str(base) + ".yaml"),
                       yaml.safe_dump(dict(card), allow_unicode=True, sort_keys=False).encode("utf-8"))
    atomic_write_bytes(Path(str(base) + ".md"), _render_md(card).encode("utf-8"))


def _call(prompt: str, body: str, chat_fn: Any, stats: dict[str, Any]) -> dict[str, Any] | None:
    """一次合成调用 → JSON 字典（预算态上抛；坏产出/传输异常 → None，不投毒缓存）。"""
    with stats["lock"]:
        stats["calls"] += 1
    kwargs: dict[str, Any] = {"task": TASK, "temperature": SYNTH_TEMPERATURE, "cache": False, "chat_fn": chat_fn}
    if stats.get("run_id"):
        kwargs["run_id"] = stats["run_id"]
    try:
        out = gateway.chat_policed([{"role": "user", "content": f"{prompt}\n\n[输入]\n{body}"}], **kwargs)
        if stats.get("tracker") is not None:
            stats["tracker"].record_call(out)
    except BudgetExceeded:
        raise
    except Exception:  # noqa: BLE001 — 单卡失败不阻塞其余卡
        return None
    try:
        data = json.loads(strip_json_fence(str(out.get("text") or "")))
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _synth(axis: str, item_id: str, signals: Sequence[Mapping[str, Any]], phases: Any, *, chat_fn: Any,
           stats: dict[str, Any], base: Path, extra: Mapping[str, Any] | None = None,
           incremental: bool = True) -> dict[str, Any]:
    """单张设定卡合成（超长渐进折叠 + ``input_slice_sha256`` 原子缓存；失败不写 sha 防缓存投毒）。"""
    text = _signals_text(signals)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    cached = _read_cached(base, sha) if incremental else None
    if cached is not None:
        with stats["lock"]:
            stats["cache_hits"] += 1
        if stats.get("tracker") is not None:
            stats["tracker"].add_cache_hits(1)
        return cached
    buckets, schema = (bucket_phases(signals, phases) if signals else []), _AXIS_SCHEMA[axis]
    failed = False
    if len(buckets) <= 1:
        raw_card = _call(_SYNTH_HEAD.format(axis=axis, schema=schema), text or "（无信号）", chat_fn, stats)
        if raw_card is None:
            failed = True
            card: dict[str, Any] = {}
        else:
            card = raw_card
    else:
        with stats["lock"]:
            stats["folded"].append(item_id)
        raw_stages = [_call(_FOLD_HEAD, f"[阶段] {b.get('label') or b.get('id')}\n"
                            f"{_signals_text(b.get('signals') or [])}", chat_fn, stats) for b in buckets]
        stages = [st for st in raw_stages if st is not None]
        if not stages:
            failed = True
            card = {}
        else:
            raw_card = _call(_REDUCE_HEAD.format(axis=axis, schema=schema),
                             json.dumps(stages, ensure_ascii=False), chat_fn, stats)
            if raw_card is None:
                failed = True
                card = {}
            else:
                card = raw_card
                if not card.get("progressions"):  # 归约未给 progressions → 并各阶段卡自带，退阶段桶区间（不编造）
                    card["progressions"] = ([p for st in stages for p in (st.get("progressions") or [])
                                             if isinstance(p, Mapping)]
                                            or [{"chapter_start": b.get("chapter_start"), "chapter_end": b.get("chapter_end"),
                                                 "stage": str((st or {}).get("stage") or b.get("label") or b.get("id")),
                                                 "change": "；".join(str(x) for x in ((st or {}).get("signals") or [])[:3])}
                                                for b, st in zip(buckets, raw_stages)])
    if failed:
        with stats["lock"]:
            stats["failed"] = stats.get("failed", 0) + 1
        card = {"id": item_id, "axis": axis, "synth_status": "failed", **dict(extra or {})}
    else:
        # 强制规范 id 与 axis 覆盖 LLM 自报值，杜绝文件名与内部 id 漂移（如 c_linli.yaml 内写 id: lin-li）
        card = {**card, **dict(extra or {}), "id": item_id, "axis": axis, "synth_status": "ok",
                "input_slice_sha256": sha}
    _write_card(base, card)
    return card


def _slice(ledgers: Iterable[Mapping[str, Any]], key: str, *, thread: str | None = None,
           category: str | None = None, lo: int = 0, hi: int = 10 ** 9) -> list[dict[str, Any]]:
    """账本某列表字段 → 带章号信号（可限线索标签 / 世界观分类 / 章区间；events/lore/hooks/craft 共用）。"""
    out: list[dict[str, Any]] = []
    for led in ledgers:
        ch = led.get("chapter")
        ch = ch if isinstance(ch, int) else 0
        if not lo <= ch <= hi:
            continue
        for item in led.get(key) or []:
            if not isinstance(item, Mapping):
                continue
            if category is not None and str(item.get("category") or "") != category:
                continue
            if thread is not None and str(item.get("thread") or "").strip() != thread:
                continue
            row = {**item, "chapter": item.get("chapter") if isinstance(item.get("chapter"), int) else ch}
            row.setdefault("text", str(item.get("text") or ""))
            out.append(row)
    return out


def _core_characters(resolution: Mapping[str, Any] | None, index: Mapping[str, Any]) -> list[dict[str, Any]]:
    """核心角色：消歧表 ``importance ∈ CORE_LEVELS`` 或显式 ``promote: true`` 的配角；无表回退倒排频次前 20（≥2 次）。"""
    out: list[dict[str, Any]] = []
    for entry in (resolution or {}).get("characters") or []:
        if not isinstance(entry, Mapping):
            continue
        cid, importance = str(entry.get("id") or "").strip(), str(entry.get("importance") or "supporting")
        if cid and (importance in CORE_LEVELS or (importance == "supporting" and bool(entry.get("promote")))):
            out.append({"id": cid, "canonical": str(entry.get("canonical") or cid), "importance": importance})
    if out:
        return out
    rows = sorted(index.values(), key=lambda r: (-int(r.get("count") or 0), str(r.get("id"))))
    return [{"id": str(r["id"]), "canonical": str(r["id"]), "importance": "supporting"}
            for r in rows[:20] if int(r.get("count") or 0) >= 2]


def _plotline_row(raw: Any, kind: str, fallback_name: str) -> dict[str, Any]:
    """单条脉络清单行 + 章号跨度（§1.1-2「含起止章」）：优先 chapters，其次 Phase 2 的 chapter_start/end。"""
    m = raw if isinstance(raw, Mapping) else {}
    chs = [c for c in (m.get("chapters") or []) if isinstance(c, int)]
    lo, hi = (min(chs), max(chs)) if chs else (m.get("chapter_start"), m.get("chapter_end"))
    span = {"chapter_start": lo, "chapter_end": hi} if isinstance(lo, int) and isinstance(hi, int) else {}
    raw_threads = [str(t).strip() for t in (m.get("raw_threads") or []) if str(t).strip()]
    key_chars = [str(c).strip() for c in (m.get("key_characters") or []) if str(c).strip()]
    return {"id": str(m.get("id") or m.get("name") or ("main" if kind == "main" else "")),
            "name": str(m.get("name") or fallback_name), "kind": kind, "chapters": chs,
            "raw_threads": raw_threads, "key_characters": key_chars, **span}


def _plotlines(resolution: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """脉络清单：恒 1 条主线 + 各具名支线。"""
    res = resolution or {}
    subs = [sp for sp in (res.get("subplots") or []) if isinstance(sp, Mapping) and str(sp.get("id") or sp.get("name") or "").strip()]
    return [_plotline_row(res.get("main"), "main", "主线"), *(_plotline_row(sp, "subplot", "") for sp in subs)]


def _plot_signals(ledgers: Iterable[Mapping[str, Any]], spec: Mapping[str, Any],
                  *, name_map: Mapping[str, str] | None = None) -> tuple[list[dict[str, Any]], str]:
    """三层支线信号隔离：Tier 1 线索标签映射 → Tier 2 关键角色交集 → Tier 3 章区间回退（标记 impure）。"""
    if spec.get("kind") == "main":
        return _slice(ledgers, "events"), "main"
    thread_names = {str(spec.get("name") or "").strip(), *(str(t).strip() for t in (spec.get("raw_threads") or []))}
    thread_names.discard("")
    all_events = _slice(ledgers, "events")
    if thread_names:
        tier1 = [ev for ev in all_events if str(ev.get("thread") or "").strip() in thread_names]
        if tier1:
            return tier1, "thread"
    lo = spec.get("chapter_start") if isinstance(spec.get("chapter_start"), int) else (
        min(spec["chapters"]) if spec.get("chapters") else 0)
    hi = spec.get("chapter_end") if isinstance(spec.get("chapter_end"), int) else (
        max(spec["chapters"]) if spec.get("chapters") else 10 ** 9)
    key_chars = {str(c).strip() for c in (spec.get("key_characters") or []) if str(c).strip()}
    if key_chars:
        nm = name_map or {}
        resolved_keys = {nm.get(k, k) for k in key_chars} | key_chars
        tier2 = [ev for ev in all_events if lo <= int(ev.get("chapter") or 0) <= hi and any(
            (nm.get(str(a).strip(), str(a).strip()) in resolved_keys or str(a).strip() in resolved_keys)
            for a in (ev.get("actors") or []) if str(a).strip())]
        if tier2:
            return tier2, "actors"
    if spec.get("chapters") or (isinstance(spec.get("chapter_start"), int) and isinstance(spec.get("chapter_end"), int)):
        return [ev for ev in all_events if lo <= int(ev.get("chapter") or 0) <= hi], "span_fallback"
    return [], "empty"


def _hook_signals(items: Sequence[Mapping[str, Any]], res: Mapping[str, Any]) -> list[dict[str, Any]]:
    """伏笔信号切片：Phase 2D 存在 canonical_hooks 时优先主线/长程 major 伏笔，否则退账本原始 hooks。"""
    canonical = [h for h in (res.get("canonical_hooks") or []) if isinstance(h, Mapping)]
    if not canonical:
        return _slice(items, "hooks")
    major = [h for h in canonical if str(h.get("tier") or "major") == "major"]
    chosen = major or canonical
    out: list[dict[str, Any]] = []
    for h in chosen:
        hid = str(h.get("id") or "")
        summary = str(h.get("summary") or "")
        chain = [c for c in (h.get("chain") or []) if isinstance(c, Mapping)]
        if chain:
            for step in chain:
                ch = int(step.get("chapter") or 0)
                act = str(step.get("action") or "plant")
                note = str(step.get("summary") or step.get("note") or summary)
                out.append({"chapter": ch, "text": f"[{hid}][{act}] {note}", "action": act, "hook_id": hid})
        else:
            out.append({"chapter": int(h.get("first_chapter") or 0), "text": f"[{hid}] {summary}", "hook_id": hid})
    return out


def _axis_jobs(root: str | Path, book_hash: str, items: Sequence[Mapping[str, Any]], res: Mapping[str, Any],
               index: Mapping[str, Any]) -> list[tuple]:
    """四轴待合成任务清单 → ``(axis, item_id, signals, base, extra)``。"""
    name_map = build_name_map(res)
    jobs = [("character", e["id"], (index.get(e["id"]) or {}).get("signals") or [],
             _card_base(root, book_hash, f"characters/{e['id']}"),
             {"canonical": e["canonical"], "importance": e["importance"]}) for e in _core_characters(res, index)]
    for p in _plotlines(res):
        sigs, signal_source = _plot_signals(items, p, name_map=name_map)
        extra = {k: p[k] for k in ("name", "kind", "chapter_start", "chapter_end") if k in p}
        if p["kind"] != "main":
            extra["signal_source"] = signal_source
        jobs.append(("plotline", p["id"], sigs, _card_base(
            root, book_hash, "plotlines/main" if p["kind"] == "main" else f"plotlines/subplots/{p['id']}"), extra))
    jobs += [("world_lore", c, _slice(items, "world_lore", category=c),
              _card_base(root, book_hash, f"world/{c}"), {"category": c}) for c in WORLD_CATEGORIES]
    jobs += [("hook_ledger", "hooks_ledger", _hook_signals(items, res), _card_base(root, book_hash, "hooks_ledger"), {}),
             ("craft_element", "craft_elements", _slice(items, "craft_elements"),
              _card_base(root, book_hash, "craft_elements"), {})]
    return jobs


def run_phase3(root: str | Path, book_hash: str, *, ledgers: Iterable[Mapping[str, Any]] | None = None,
               resolution: Mapping[str, Any] | None = None, incremental: bool = True, chat_fn: Any = None,
               runner: Any = None, job_id: str | None = None, on_progress: Any = None,
               usage_tracker: Any = None) -> dict[str, Any]:
    """Phase 3 主入口：账本 + 消歧表 → 四轴设定卡（支持增量单卡缓存与逐卡取消检查）。"""
    items = [led for led in (ledgers if ledgers is not None else load_ledgers(root, book_hash))
             if isinstance(led, Mapping)]
    res = resolution if isinstance(resolution, Mapping) else (load_resolution(root, book_hash) or {})
    index, phases = build_inverted_index(items, res), res.get("phases") or []
    stats: dict[str, Any] = {"calls": 0, "cache_hits": 0, "failed": 0, "folded": [],
                             "lock": threading.Lock(), "run_id": f"bible:{book_hash}", "tracker": usage_tracker}
    _meta = lambda: (usage_tracker.snapshot(phase_key="phase3") if usage_tracker is not None else {"phase_key": "phase3"})
    jobs = _axis_jobs(root, book_hash, items, res, index)
    report_progress(runner, job_id, done=0, total=len(jobs), phase="phase3:synthesize", stage=f"Phase 3 合成 0/{len(jobs)}",
                    on_progress=on_progress, meta=_meta())
    char_rows: list[dict[str, Any]] = []
    cancelled = False
    for done, (axis, item_id, signals, base, extra) in enumerate(jobs, 1):
        if runner is not None and job_id and hasattr(runner, "is_cancelled") and runner.is_cancelled(job_id):
            cancelled = True
            break
        row = _synth(axis, item_id, signals, phases, chat_fn=chat_fn, stats=stats, base=base,
                     extra=extra, incremental=incremental)
        if axis == "character":
            char_rows.append({k: row.get(k) for k in ("id", "canonical", "role", "importance", "evidence_chapters")})
        report_progress(runner, job_id, done=done, total=len(jobs), phase="phase3:synthesize",
                        stage=f"Phase 3 合成 {done}/{len(jobs)}", on_progress=on_progress, meta=_meta())
    index_path = _card_base(root, book_hash, "characters") / "index.json"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    core_ids = {str(r.get("id") or "") for r in char_rows}
    minor = [{"id": str(e.get("id") or e.get("canonical") or ""),
              "canonical": str(e.get("canonical") or e.get("id") or ""),
              "importance": str(e.get("importance") or "minor")}
             for e in res.get("characters") or []
             if isinstance(e, Mapping) and str(e.get("id") or "") not in core_ids][:MINOR_INDEX_CAP]
    atomic_write_bytes(index_path, (json.dumps({"characters": char_rows, "minor": minor},
                                               ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    if not cancelled:
        keep_ids = core_ids | {str(e.get("id") or "") for e in res.get("characters") or []
                               if isinstance(e, Mapping) and str(e.get("id") or "").strip()}
        for orphan in list(index_path.parent.glob("*.yaml")) + list(index_path.parent.glob("*.md")):
            if orphan.stem not in keep_ids:
                orphan.unlink(missing_ok=True)
    return {"book_hash": str(book_hash), "phase": "phase3", "characters": len(char_rows),
            "plotlines": len(_plotlines(res)), "world_categories": len(WORLD_CATEGORIES), "calls": stats["calls"],
            "cache_hits": stats["cache_hits"], "failed": stats["failed"], "folded": list(stats["folded"]),
            "cancelled": cancelled}


def _character_filter_info(base: Path) -> tuple[set[str] | None, set[str]]:
    """返回 ``(active_tokens, canonical_stems)``：活跃角色集与消歧表规范文件名干集。"""
    canonical_stems: set[str] = set()
    res_characters: list[Mapping[str, Any]] = []
    res_path = base / "resolution_map.yaml"
    if res_path.is_file():
        try:
            res = yaml.safe_load(res_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            res = None
        if isinstance(res, Mapping):
            for e in res.get("characters") or []:
                if isinstance(e, Mapping):
                    res_characters.append(e)
                    eid = str(e.get("id") or "").strip()
                    if eid:
                        canonical_stems.add(eid)
    index_path = base / "characters" / "index.json"
    if not index_path.is_file():
        return None, canonical_stems
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, canonical_stems
    rows = raw.get("characters") if isinstance(raw, Mapping) else None
    if not isinstance(rows, list):
        return None, canonical_stems
    tokens: set[str] = set()
    for r in rows:
        if not isinstance(r, Mapping):
            continue
        rid = str(r.get("id") or "").strip()
        if rid:
            tokens.add(rid)
    for e in res_characters:
        if str(e.get("importance") or "") in CORE_LEVELS or bool(e.get("promote")):
            eid = str(e.get("id") or "").strip()
            if eid:
                tokens.add(eid)
    return tokens, canonical_stems


def _active_character_tokens(base: Path) -> set[str] | None:
    """若 ``characters/index.json`` 存在，返回活跃角色 id/主名映射名集（用于过滤磁盘孤儿重复卡）。"""
    tokens, _ = _character_filter_info(base)
    return tokens


def _safe_mtime(path: Path) -> float:
    """读取文件 mtime（失败返回 0.0）。"""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def load_cards(root: str | Path, book_hash: str) -> list[dict[str, Any]]:
    """读全部设定卡（跨四轴）→ ``[{sub_type, item_id, card, path}]``（供核验/采纳/读面消费；
    ``path`` 为绝对路径，SB-M3 六栏浏览器与 MCP ``bible_query`` 据此单读卡正文）。"""
    base = bible_dir(root, book_hash)
    active_chars, canonical_stems = _character_filter_info(base)
    found: list[tuple[str, str, Path]] = [("plotline", p.stem, p)
                                          for p in sorted((base / "plotlines" / "subplots").glob("*.yaml"))]
    for sub, sub_type in (("characters", "character"), ("plotlines", "plotline"), ("world", "world_lore")):
        directory = base / sub
        if not directory.is_dir():
            continue
        files = (sorted(directory.glob("*.yaml"),
                        key=lambda p: (0 if p.stem in canonical_stems else 1, -_safe_mtime(p), p.name))
                 if sub == "characters" else sorted(directory.glob("*.yaml")))
        found += [(sub_type, p.stem, p) for p in files]
    for name, sub_type in (("hooks_ledger", "hook_ledger"), ("craft_elements", "craft_element")):
        found += [(sub_type, name, base / f"{name}.yaml")] if (base / f"{name}.yaml").is_file() else []
    out: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for sub_type, stem, path in found:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(data, dict):
            continue
        raw_id = str(data.get("id") or stem).strip() or stem
        if sub_type == "character" and active_chars is not None:
            if stem not in active_chars and raw_id not in active_chars:
                continue
        item_id = stem if (sub_type == "character" and stem != raw_id and (active_chars is None or raw_id not in active_chars)) else raw_id
        dedup_key = (sub_type, item_id)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        out.append({"sub_type": sub_type, "item_id": item_id, "card": data,
                    "path": str(path)})
    return out


def run_phase4(root: str | Path, book_hash: str, *, ledgers: Iterable[Mapping[str, Any]] | None = None,
               chapter_texts: Mapping[int, str] | None = None,
               resolution: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Phase 4 主入口：确定性原文核验 + 质量体检卡 → ``bible/quality_scorecard.json``。"""
    items = [led for led in (ledgers if ledgers is not None else load_ledgers(root, book_hash))
             if isinstance(led, Mapping)]
    res = resolution if isinstance(resolution, Mapping) else (load_resolution(root, book_hash) or {})
    texts = dict(chapter_texts or {})
    all_nums = [int(led["chapter"]) for led in items if isinstance(led.get("chapter"), int)]
    # 判例（2026-12-14 实测）：覆盖率必须只计「有效账本」——``degraded: true`` 占位账本五字段全空，
    # 若计入会让 coverage 虚报 1.0（实测 51 章空账本仍报 100%）。空账本一律不计入覆盖。
    chapter_nums = [int(led["chapter"]) for led in items
                    if isinstance(led.get("chapter"), int) and led.get("degraded") is not True]
    total = max(all_nums + list(texts), default=0)
    cards = load_cards(root, book_hash)

    def quotes(card: Mapping[str, Any]) -> list[Any]:
        out: list[Any] = []
        for q in card.get("quotes") or []:
            if isinstance(q, Mapping) and q.get("text"):
                entry: dict[str, Any] = {"text": str(q["text"])}
                if isinstance(q.get("chapter"), int):
                    entry["chapter"] = q["chapter"]
                out.append(entry)
        for e in card.get("examples") or []:
            if isinstance(e, Mapping) and e.get("quote"):
                entry = {"text": str(e["quote"])}
                if isinstance(e.get("chapter"), int):
                    entry["chapter"] = e["chapter"]
                out.append(entry)
        return out

    verify_items = [{"id": f"{c['sub_type']}/{c['item_id']}", "evidence_chapters": c["card"].get("evidence_chapters"),
                     "quotes": quotes(c["card"])} for c in cards]
    failed_cards = sum(1 for c in cards if c["card"].get("synth_status") == "failed")
    subplot_cards = [c["card"] for c in cards if c["sub_type"] == "plotline" and c["card"].get("kind") == "subplot"]
    pure_subplots = sum(1 for sc in subplot_cards if sc.get("signal_source") != "span_fallback")
    subplot_purity = round(pure_subplots / len(subplot_cards), 4) if subplot_cards else 1.0
    scorecard = build_quality_scorecard(
        total_chapters=total, ledger_chapters=chapter_nums, grounding=verify_cards(verify_items, texts, total),
        characters=list(build_inverted_index(items, res).values()), hooks=_slice(items, "hooks"),
        plotlines=_plotlines(res), canonical_hooks=res.get("canonical_hooks"),
        failed_cards_count=failed_cards, subplot_purity_ratio=subplot_purity)
    scorecard.update(book_hash=str(book_hash), cards_total=len(cards),
                     # 设计 §3.1.3：极端坏章（``degraded: true`` 占位）计入体检卡 degraded_chapters
                     degraded_chapters=sum(1 for led in items if led.get("degraded") is True))
    path = bible_dir(root, book_hash) / SCORECARD_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, (json.dumps(scorecard, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    return scorecard
