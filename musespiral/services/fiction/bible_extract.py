"""StoryBible Phase 1 · 全文无损精细账本抽取（SB-M1；正典=《musespiral-百万级长篇逆向设定集详细设计
-2026-12-12》§2/§3.1/§4.1）。窗口组批（L2 ``pack_chapter_windows``，1..3 章 ≤12,000 字）逐窗送**唯一 LLM 出口** ``gateway.chat_policed(task="bible_extract_ledger", cache=False)`` 产出 ``bible/ledger/NNNN.json``
（每章原子账本含 ``source_sha256``/``schema_version``/``prompt_hash``，跨 run 断点缓存）。阶梯（§3.1.1/§3.1.3）：JSON 栅栏剥离 + 必填根字段校验 → 多章窗截断/失败 → **自动二分**为单章重试 → 单章内 L2
``split_oversized_chapter`` 切片（超大章 >12,000 字按段带 500 字重叠）逐片抽取、``merge_chapter_ledger_parts`` 无损合并 → 片内 ``drop_cached`` + 降温重试 1 次 → 仍失败 → 单章**切半**切片再合并 1 轮 →
``degraded: true`` 占位（预算态除外，`BudgetExceeded` 整批上抛）。波次小并发（默认 2、上限 4），波末刷新
``RollingRoster``、``runner.set_phase``/``set_progress`` 并查 ``is_cancelled``（可选 ``on_progress`` 回调把阶段进度外抛给编排层）；``manifest.json`` 归 bible_service（SB-M2），本模块不写。本文件是提示词组装点（零模型/供应商方言，F45）；LLM 只经 gateway。"""
from __future__ import annotations

import hashlib
import inspect
import json
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ...core.fiction.story_bible import (
    group_ledgers_by_chapter,
    CHAPTER_OVERLAP_CHARS,
    LEDGER_LIST_FIELDS,
    LEDGER_SCHEMA_VERSION,
    RollingRoster,
    WINDOW_MAX_CHARS,
    merge_chapter_ledger_parts,
    pack_chapter_windows,
    split_oversized_chapter,
    strip_json_fence,
    validate_ledger,
)
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.storage.filesystem import atomic_write_bytes

__all__ = ["DEFAULT_CONCURRENCY", "FatalAuthError", "JOB_KIND", "MAX_CONCURRENCY", "TASK",
           "TRANSIENT_BACKOFF_SECONDS", "bible_dir", "ledger_dir", "load_ledgers",
           "report_progress", "run_phase1"]

JOB_KIND = "fiction_story_bible"
TASK = "bible_extract_ledger"
DECONSTRUCT_DIR = "_deconstruct"
BOOKS_SUBDIR = "books"
BIBLE_SUBDIR = "bible"
LEDGER_SUBDIR = "ledger"
DEFAULT_CONCURRENCY = 2
MAX_CONCURRENCY = 4
DEFAULT_TEMPERATURE = 0.5
RETRY_TEMPERATURE = 0.2
EMPTY_EVENTS_MIN_CHARS = 1_000  # 正文 >此值但 events 为空 → 判不可用（截断/空产出）
TRANSIENT_BACKOFF_SECONDS: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0)


class FatalAuthError(RuntimeError):
    """401/403 鉴权/配额致命错误：立即熔断整批，不重试、不写 degraded 占位。"""

# 提示词组装点（纯拼接，不用 str.format——避免 JSON 花括号转义）
_PROMPT_HEAD = """[任务]
你是长篇小说全要素拆书账本抽取器。阅读下方正文，逐章抽取细粒度叙事账本。只输出一个
```json 代码围栏，围栏内为一个 JSON 对象，不要输出任何解释。

[输出格式]
```json
{"chapters": [{"chapter": 1,
  "events": [{"text": "事件", "actors": [], "place": "地点", "thread": "归属线索"}],
  "character_signals": [{"name": "角色", "aliases": [], "text": "外貌/性格/立场/境界变化", "quote": "逐字原句"}],
  "world_lore": [{"term": "术语", "category": "power_system|factions|items_and_cheats|locations|world_rules", "text": "说明"}],
  "hooks": [{"local_id": "H001", "summary": "伏笔", "action": "plant|reinforce|advance|resolve|drop", "entities": ["相关角色"], "target_hook_id": ""}],
  "craft_elements": [{"kind": "爽点|反转|情绪钩子|名场面", "text": "手法", "anchor": "原文片段"}]}]}
```

[硬性规则]
1. chapters 恰为正文标出的每一章一个对象（chapter 为整数章号），顺序与正文一致。
2. 每个对象的五个列表字段必须存在，无内容给空数组。
3. quote 必须是该章正文的逐字子串；锚不上则该条无效。不要臆造未出场人名或未出现的设定。
4. 伏笔钩子：新埋伏笔设 action="plant" 并给 local_id（如 H001）；推进/回收[活跃名册]中已有伏笔时，填写对应 target_hook_id 并选 advance/reinforce/resolve/drop。"""

_PROMPT_TAIL = "[开始抽取]"
_PROMPT_HASH = hashlib.sha256((_PROMPT_HEAD + _PROMPT_TAIL).encode("utf-8")).hexdigest()[:16]


def bible_dir(root: str | Path, book_hash: str) -> Path:
    """跨 run 共享的按书设定集目录 ``<root>/_deconstruct/books/<book_hash>/bible/``（§4.1 / C10）。"""
    token = str(book_hash or "").strip()
    if not token or token in (".", "..") or "/" in token or "\\" in token:
        raise ValueError(f"非法 book_hash（须单一路径段）: {book_hash!r}")
    return Path(root) / DECONSTRUCT_DIR / BOOKS_SUBDIR / token / BIBLE_SUBDIR


def ledger_dir(root: str | Path, book_hash: str) -> Path:
    """Phase 1 单章账本目录 ``.../bible/ledger/``。"""
    return bible_dir(root, book_hash) / LEDGER_SUBDIR


def _sha256(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _classify_error(exc: BaseException) -> tuple[str, str]:
    """区分致命鉴权错误（401/403）、瞬时网络/限流错误（429/5xx/超时）与普通异常。"""
    detail = str(exc or exc.__class__.__name__)[:200]
    low = detail.lower()
    status = getattr(exc, "status_code", None)
    if status is None and getattr(exc, "response", None) is not None:
        status = getattr(exc.response, "status_code", None)
    if status in (401, 403) or any(k in low for k in (
            "401", "403", "unauthorized", "invalid_api_key", "invalid api key", "authentication", "forbidden")):
        return "auth_error", detail
    if status == 429 or any(k in low for k in ("429", "rate limit", "rate_limit", "too many requests")):
        return "rate_limit", detail
    if (status in (500, 502, 503, 504)
            or isinstance(exc, (TimeoutError, ConnectionError))
            or any(k in low for k in ("timeout", "timed out", "connection", "500", "502", "503", "504", "temporarily"))):
        return "transient_error", detail
    return "transport_error", detail


def _degraded(idx: int, sha: str, *, error_code: str = "parse_error", error_detail: str = "") -> dict[str, Any]:
    """极端坏章占位（``degraded: true``）：显式记账与错误归因，绝不伪造内容。"""
    return {"chapter": int(idx), "schema_version": LEDGER_SCHEMA_VERSION, "source_sha256": sha,
            "prompt_hash": _PROMPT_HASH, "degraded": True,
            "error_code": str(error_code or "parse_error"),
            "error_detail": str(error_detail or "")[:200],
            **{f: [] for f in LEDGER_LIST_FIELDS},
            "note": "多次抽取仍无法解析为合法账本，占位保留（可在正文/提示词变更后重跑）"}


def _finalize(ledger: Mapping[str, Any], idx: int, sha: str) -> dict[str, Any]:
    """补全落盘元字段并归一章号（模型给的章号不可信，以窗口章号为准）。"""
    out: dict[str, Any] = {**ledger, "chapter": int(idx), "schema_version": LEDGER_SCHEMA_VERSION,
                           "source_sha256": sha, "prompt_hash": _PROMPT_HASH, "degraded": False}
    for field in LEDGER_LIST_FIELDS:
        if not isinstance(out.get(field), list):
            out[field] = []
    return out


def _cached_ledger(root: str | Path, book_hash: str, idx: int, sha: str) -> dict[str, Any] | None:
    """命中判据：文件在 + ``source_sha256`` 与当前正文同 + ``prompt_hash`` 同 + 非降级 + 五字段齐。"""
    try:
        data = json.loads((ledger_dir(root, book_hash) / f"{int(idx):04d}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (isinstance(data, dict) and data.get("source_sha256") == sha
            and data.get("prompt_hash") == _PROMPT_HASH and data.get("degraded") is not True
            and all(isinstance(data.get(f), list) for f in LEDGER_LIST_FIELDS)):
        return data
    return None


def load_ledgers(root: str | Path, book_hash: str) -> list[dict[str, Any]]:
    # 读全部单章账本（章号升序，坏文件跳过）——Phase 2/3 的消费入口
    directory = ledger_dir(root, book_hash)
    out: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("chapter"), int):
            out.append(data)
    out.sort(key=lambda d: int(d["chapter"]))
    return out


def _messages(ids: Sequence[int], texts: Mapping[int, str], roster_text: str) -> list[dict[str, str]]:
    body = "\n".join(f"=== 第 {i} 章 ===\n{texts[i]}" for i in ids)
    return [{"role": "user", "content":
             f"{_PROMPT_HEAD}\n\n[活跃名册]\n{roster_text or '（空）'}\n\n[正文]\n{body}\n\n{_PROMPT_TAIL}"}]


def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any, run_id: str | None = None) -> dict[str, Any]:
    # 唯一 LLM 出口（治理层：预算 → 记账；Phase 1 生成类恒 cache=False）
    kwargs: dict[str, Any] = {"task": TASK, "temperature": temperature, "cache": False, "chat_fn": chat_fn}
    if run_id:
        kwargs["run_id"] = run_id
    return gateway.chat_policed(messages, **kwargs)


def _parse_window(raw: str, expected: Sequence[int]) -> list[dict[str, Any]] | None:
    """栅栏剥离 + ``json.loads`` + 逐章校验 → 账本列表（任一不合规即 None，含截断）。

    判例（2026-12-14，46 章误降级）：模型常把**同一章**拆成多个对象返回（实测第 11 章
    ``chapters:[11,11]``，内容均合法）；原 ``len(items)==len(expected)`` 整窗判失败 →
    切半重试仍失败 → 误记 degraded。现按章号归组，同章多对象经 L2 合并。
    """
    try:
        data = json.loads(strip_json_fence(raw))
    except (json.JSONDecodeError, ValueError):
        return None
    items = (data["chapters"] if isinstance(data.get("chapters"), list) else [data]) \
        if isinstance(data, dict) else data
    return group_ledgers_by_chapter(items, expected)


def _record_error(stats: dict[str, Any], ids: Sequence[int], code: str, detail: str) -> None:
    with stats["lock"]:
        errors = stats.setdefault("chapter_errors", {})
        for idx in ids:
            errors[int(idx)] = (code, detail)


def _call_window(ids: Sequence[int], texts: Mapping[int, str], roster_text: str, chat_fn: Any,
                 stats: dict[str, Any], *, temperature: float, sleep_fn: Any = time.sleep) -> list[dict[str, Any]] | None:
    """一次窗口 LLM 调用 → 合法账本列表（401/403 熔断；429/5xx/超时指数退避 4 次；解析失败交阶梯降级）。"""
    messages = _messages(ids, texts, roster_text)
    out: dict[str, Any] | None = None
    for attempt in range(len(TRANSIENT_BACKOFF_SECONDS) + 1):
        with stats["lock"]:
            stats["calls"] += 1
        try:
            out = _chat(messages, temperature=temperature, chat_fn=chat_fn, run_id=stats.get("run_id"))
            if stats.get("tracker") is not None:
                stats["tracker"].record_call(out)
            break
        except BudgetExceeded:
            raise  # 预算态不因重试改变：整批终态，绝不静默降级为坏章占位
        except Exception as exc:  # noqa: BLE001
            code, detail = _classify_error(exc)
            _record_error(stats, ids, code, detail)
            if code == "auth_error":
                raise FatalAuthError(detail) from exc
            if code in ("rate_limit", "transient_error") and attempt < len(TRANSIENT_BACKOFF_SECONDS):
                with stats["lock"]:
                    stats["transient_retries"] = stats.get("transient_retries", 0) + 1
                sleep_fn(TRANSIENT_BACKOFF_SECONDS[attempt])
                continue
            return None
    if out is None:
        return None
    ledgers = _parse_window(str(out.get("text") or ""), ids)
    if ledgers is None:
        _record_error(stats, ids, "parse_error", "JSON 解析或必填字段校验失败")
        return None
    for idx, ledger in zip(ids, ledgers):
        if len(texts[idx]) > EMPTY_EVENTS_MIN_CHARS and not (
                ledger.get("events") or ledger.get("character_signals") or ledger.get("world_lore")):
            _record_error(stats, [idx], "empty_output", "长正文抽取结果为空")
            return None  # 长正文却零事件零信号 → 判截断/空产出
    return ledgers


def _drop_cached(ids: Sequence[int], texts: Mapping[int, str], roster_text: str) -> bool:
    # 清「这次调用」的坏缓存条目（gateway 五元组口径；cache=False 下为防御性删除）
    return gateway.drop_cached(_messages(ids, texts, roster_text), task=TASK, temperature=DEFAULT_TEMPERATURE)


def _extract_text(idx: int, text: str, roster_text: str, chat_fn: Any,
                  stats: dict[str, Any], *, sleep_fn: Any = time.sleep) -> dict[str, Any] | None:
    """单片文本抽取阶梯：默认温度 → ``drop_cached`` + 降温重试 1 次（§3.1.3②）；两次均败 → None。"""
    ledgers = _call_window([idx], {idx: text}, roster_text, chat_fn, stats,
                           temperature=DEFAULT_TEMPERATURE, sleep_fn=sleep_fn)
    if ledgers is None:
        _drop_cached([idx], {idx: text}, roster_text)
        ledgers = _call_window([idx], {idx: text}, roster_text, chat_fn, stats,
                               temperature=RETRY_TEMPERATURE, sleep_fn=sleep_fn)
    return ledgers[0] if ledgers else None


def _extract_merged(idx: int, text: str, roster_text: str, chat_fn: Any, stats: dict[str, Any],
                    *, max_chars: int, sleep_fn: Any = time.sleep) -> dict[str, Any] | None:
    """切片抽取 + L2 ``merge_chapter_ledger_parts`` 去重合并（§3.1.1）：逐片走单片阶梯；任一片两次均败
    → None（不落半份账本——缺片=内容丢失，交 ``_extract_chapter`` 显式记账为 degraded，绝不半真半假）。
    片宽 ``max_chars``、重叠 ``min(CHAPTER_OVERLAP_CHARS, max_chars//2)``——保证 overlap<max_chars 且每片推进
    ≥ 片宽一半，重叠不会吃满窗口而把正文碎成上百片。"""
    cap = max(1, int(max_chars))
    parts = split_oversized_chapter(text, max_chars=cap, overlap=min(CHAPTER_OVERLAP_CHARS, cap // 2))
    sha, got = _sha256(text), []
    for part in parts:
        ledger = _extract_text(idx, part, roster_text, chat_fn, stats, sleep_fn=sleep_fn)
        if ledger is None:
            return None
        got.append(ledger)
    if len(got) > 1:
        with stats["lock"]:
            stats["sliced"] += 1
            stats["merged_parts"] += len(got)
    return _finalize(merge_chapter_ledger_parts(idx, got, source_sha256=sha, prompt_hash=_PROMPT_HASH), idx, sha)


def _fallback_cap(text: str) -> int:
    """切半档位（§3.1.3③）：常规章取正文一半；超大章（一半仍 ≥ 整窗）取半窗——两档严格递减，
    第二档绝不与首档重复同一刀。"""
    half = len(text) // 2
    return half if 0 < half < WINDOW_MAX_CHARS else WINDOW_MAX_CHARS // 2


def _extract_chapter(idx: int, texts: Mapping[int, str], roster_text: str, chat_fn: Any,
                     stats: dict[str, Any], *, sleep_fn: Any = time.sleep) -> dict[str, Any]:
    """单章抽取阶梯（§3.1.1/§3.1.3③）：常规章整章一片、超大章（>12,000 字）按段重叠切片逐片抽取合并；
    仍失败 → 单章切半（更小片）再合并 1 轮；仍失败 → degraded 占位。"""
    text, sha = texts[idx], _sha256(texts[idx])
    for cap in (WINDOW_MAX_CHARS, _fallback_cap(text)):
        merged = _extract_merged(idx, text, roster_text, chat_fn, stats, max_chars=cap, sleep_fn=sleep_fn)
        if merged is not None:
            return merged
    with stats["lock"]:
        stats["degraded"] += 1
        code, detail = stats.get("chapter_errors", {}).get(int(idx), ("parse_error", ""))
    return _degraded(idx, sha, error_code=code, error_detail=detail)


def _process_window(window: Mapping[str, Any], texts: Mapping[int, str], roster_text: str, chat_fn: Any,
                    stats: dict[str, Any], *, sleep_fn: Any = time.sleep) -> list[dict[str, Any]]:
    """一个窗口 → 其各章账本；多章窗截断/失败 → 自动二分为逐章重试（§3.1.3①）。"""
    ids = list(window["chapters"])
    if len(ids) == 1:
        return [_extract_chapter(ids[0], texts, roster_text, chat_fn, stats, sleep_fn=sleep_fn)]
    ledgers = _call_window(ids, texts, roster_text, chat_fn, stats, temperature=DEFAULT_TEMPERATURE, sleep_fn=sleep_fn)
    if ledgers is None:
        with stats["lock"]:
            stats["bisect"] += 1
        return [_extract_chapter(i, texts, roster_text, chat_fn, stats, sleep_fn=sleep_fn) for i in ids]
    return [_finalize(ledger, i, _sha256(texts[i])) for i, ledger in zip(ids, ledgers)]


def _normalize(chapters: Iterable[Any]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for item in chapters:
        if isinstance(item, Mapping):
            idx = item.get("chapter", item.get("index", item.get("idx")))
            text = item.get("text", item.get("body", ""))
        else:
            idx, text = item[0], item[1]
        out.append((int(idx), str(text or "")))
    return out


def _accepts_kw(fn: Any, kw: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    return kw in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())


def report_progress(runner: Any, job_id: str | None, *, done: int, total: int, phase: str, stage: str,
                    on_progress: Any = None, meta: Mapping[str, Any] | None = None) -> None:
    """每波次上报进度（``set_phase`` + ``set_progress`` + 可选 ``on_progress`` 回调）。"""
    if on_progress is not None:
        if meta is not None and _accepts_kw(on_progress, "meta"):
            on_progress(phase=phase, done=done, total=total, stage=stage, meta=meta)
        else:
            on_progress(phase=phase, done=done, total=total, stage=stage)
    if runner is None or not job_id:
        return
    if hasattr(runner, "set_phase"):
        runner.set_phase(job_id, phase)
    if hasattr(runner, "set_progress"):
        if meta is not None and _accepts_kw(runner.set_progress, "meta"):
            runner.set_progress(job_id, done=done, total=total, stage=stage, meta=meta)
        else:
            runner.set_progress(job_id, done=done, total=total, stage=stage)


def _summary(book_hash: str, total: int, stats: Mapping[str, Any], ledgers: Mapping[int, dict[str, Any]],
             *, cancelled: bool, incremental: bool = True, delta_chapters: int = 0) -> dict[str, Any]:
    return {"book_hash": str(book_hash), "phase": "phase1", "chapters": int(total),
            "ledgers": sorted(int(i) for i in ledgers), "calls": stats["calls"],
            "cache_hits": stats["cache_hits"], "skipped_chapters": stats["cache_hits"],
            "delta_chapters": int(delta_chapters), "incremental": bool(incremental),
            "degraded": stats["degraded"], "bisect": stats["bisect"],
            "sliced": stats["sliced"], "merged_parts": stats["merged_parts"], "cancelled": bool(cancelled)}


def run_phase1(root: str | Path, book_hash: str, chapters: Iterable[Any], *,
               concurrency: int = DEFAULT_CONCURRENCY, chapter_start: int | None = None,
               chapter_end: int | None = None, incremental: bool = True, chat_fn: Any = None,
               runner: Any = None, job_id: str | None = None, on_progress: Any = None,
               sleep_fn: Any = time.sleep, usage_tracker: Any = None) -> dict[str, Any]:
    """Phase 1 主入口：章节 → 单章账本（波次并发 + 增量断点缓存 + 每波部分落盘 + 取消检查）。"""
    concurrency = max(1, min(int(concurrency), MAX_CONCURRENCY))
    items = _normalize(chapters)
    if chapter_start is not None:
        items = [x for x in items if x[0] >= int(chapter_start)]
    if chapter_end is not None:
        items = [x for x in items if x[0] <= int(chapter_end)]
    texts = dict(items)
    stats: dict[str, Any] = {"calls": 0, "cache_hits": 0, "degraded": 0, "bisect": 0, "sliced": 0,
                             "merged_parts": 0, "transient_retries": 0, "chapter_errors": {},
                             "lock": threading.Lock(), "run_id": f"bible:{book_hash}", "tracker": usage_tracker}
    roster, ledgers, pending = RollingRoster(), {}, []
    for idx, text in items:
        cached = _cached_ledger(root, book_hash, idx, _sha256(text)) if incremental else None
        if cached is not None:
            with stats["lock"]:
                stats["cache_hits"] += 1
            roster.update(cached)
            ledgers[idx] = cached
        else:
            pending.append((idx, text))
    delta_chapters = len(pending)
    # 全书运行（未指定区间）时清理已删除章节的残留账本，防止幽灵旧章混入 Phase 2/3
    if chapter_start is None and chapter_end is None:
        ldir = ledger_dir(root, book_hash)
        if ldir.is_dir():
            valid_chapters = set(texts.keys())
            for stale in ldir.glob("*.json"):
                if stale.stem.isdigit() and int(stale.stem) not in valid_chapters:
                    stale.unlink(missing_ok=True)
    if usage_tracker is not None and stats["cache_hits"]:
        usage_tracker.add_cache_hits(stats["cache_hits"])
    windows = pack_chapter_windows(pending)
    total, done = len(items), len(ledgers)
    _meta = lambda: (usage_tracker.snapshot(phase_key="phase1") if usage_tracker is not None else {"phase_key": "phase1"})
    report_progress(runner, job_id, done=done, total=total, phase="phase1:extract",
                    stage=f"Phase 1 抽取 {done}/{total}", on_progress=on_progress, meta=_meta())
    for start in range(0, len(windows), concurrency):
        if runner is not None and job_id and hasattr(runner, "is_cancelled") and runner.is_cancelled(job_id):
            return _summary(book_hash, total, stats, ledgers, cancelled=True,
                            incremental=incremental, delta_chapters=delta_chapters)
        wave = windows[start:start + concurrency]
        roster_text = roster.render()
        results: dict[int, list[dict[str, Any]]] = {}
        first_error: BaseException | None = None
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(_process_window, window, texts, roster_text, chat_fn, stats,
                                   sleep_fn=sleep_fn): i
                       for i, window in enumerate(wave)}
            for future in as_completed(futures):
                try:
                    results[futures[future]] = future.result()
                except (BudgetExceeded, FatalAuthError) as exc:
                    if first_error is None:
                        first_error = exc
        # 波内部分落盘：即使某窗触发预算/鉴权熔断，已完成窗口的账本仍落盘保存（避免重复烧 token）
        for i, window in enumerate(wave):
            if i not in results:
                continue
            for idx, ledger in zip(window["chapters"], results[i]):
                _write_json(ledger_dir(root, book_hash) / f"{int(idx):04d}.json", ledger)
                roster.update(ledger)
                ledgers[idx] = ledger
            done += len(window["chapters"])
        if first_error is not None:
            raise first_error
        report_progress(runner, job_id, done=done, total=total, phase="phase1:extract",
                        stage=f"Phase 1 抽取 {done}/{total}", on_progress=on_progress, meta=_meta())
    if usage_tracker is not None:
        usage_tracker.add_diag(bisect=stats["bisect"], degraded=stats["degraded"])
    return _summary(book_hash, total, stats, ledgers, cancelled=False,
                    incremental=incremental, delta_chapters=delta_chapters)
