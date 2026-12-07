"""拆书实验室 · 服务编排（拆书设计 §二 用户流 / §三 存储 / §5.1 API / §六 降级，job `fiction_deconstruct`）。

交付函数：

  plan           零费用计划：选章 + 预计调用数 + 结构可靠性；**零 LLM**
  run_now        逐章拆解（确定性特征 → 每章一次结构抽取），写
                 `<root>/_deconstruct/<run_id>/chapters/<idx>.json`
  summarize      汇总（节奏曲线 / 钩子分布 / 对话描写占比；纯函数、可复算）
  save_template  把某次拆解存为 Beat 模板（与 `beats/<node>.yaml` 同 schema）
  discard        标记不认可（留档不删）
  submit_run     plan → confirm → job `fiction_deconstruct` 的提交面

存储契约（§3.1）：`<root>/_deconstruct/` 是应用级工作区，**独立于任何
`<slug>.book/`**——拆书只读外部书、只写这个目录（§7.2 #9 零污染）。`_`
前缀让文章扫描器整目录跳过（§3.1 推荐方案 (b)；studio/scan.py 与
services/plan_service.py 两份副本同步）。

  _deconstruct/
  ├── <run_id>/manifest.json   # 来源/章节/模型/耗时/调用/校验
  ├── <run_id>/source.md       # 来源指针（不复制原文）
  ├── <run_id>/chapters/001.json
  ├── templates/<name>.yaml    # 与 beats/<node>.yaml 完全同 schema（零转换）
  ├── templates/<name>.meta.json
  └── index.json               # 派生缓存（读面一律从磁盘现算，可重建）

LLM 纪律（§5.1）：**只经 `gateway.chat_policed(task="chapter_digest",
cache=True)`**——复用该任务键的 `cache=true`（重跑同章零成本）、ai.json
按任务路由、prompts.d 覆盖级联、F45 方言守门与 F79 `per_task` 预算；
**不新建 `TASKS` 键**（新建等于放弃这一整套、还要同步五处锁）。

输入来源二选一（§1.2「书源 / 本地 TXT」）：

  - `bookengine`：`{sourceUrl, bookUrl}` → 引擎目录 + 逐章正文（mock 开关见
    `infra/bookengine.py`），正文经 `clean_chapter` 清洗（广告行/乱码行）；
  - `local`：本地书架 `book_id`（B1 已导入的 TXT）→ 整书读一次 + 四族正则
    切章（`core/localbook/chapters.py`）；切不出 ≥3 章时如实回退 5000 字
    切块并标 `fallback_chunks`（§六：节拍边界不可靠，自己判断模板质量）。

降级（§六）：单章解析/校验失败降温重试一次，再失败 → 该章 `failed` 且
**不阻塞其余章**（§7.2 #7）；预算超限 → job `failed` 并如实写明本次已用
次数，**不产出部分模板**（§7.2 #10——模板只能经 save_template 的人工闸
产生）；书源不可达在 plan 阶段就失败（可读原因，不进 job）。

裁决落点：张力曲线纯确定性四特征（#3，`tension_basis=deterministic`）；
钩子只留行号 + sha256 + 字数、**不存原句**（#4，版权界线——章节 JSON 的
`hooks` 直接吃 `core/fiction/deconstruct.classify_hooks` 的输出）；模板与
`beats/<node>.yaml` 同 schema（#6）。
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ...core.booksource.clean import clean_chapter
from ...core.fiction.beats import (
    BEATS_SCHEMA_VERSION,
    PURPOSES,
    Beat,
    BeatSheet,
    sheet_from_data,
    sheet_to_yaml,
    validate_beats,
)
from ...core.fiction.deconstruct import (
    HOOK_TYPES,
    TENSION_BASIS,
    classify_hooks,
    compute_tension,
    extract_structure,
    normalize_beats,
)
from ...core.localbook import chapters as lb_chapters
from ...core.localbook.reader import slice_chapter
from ...core.tree.count import count_chars
from ...infra.ai import gateway
from ...infra.ai.gateway import BudgetExceeded
from ...infra.ai.profiles import AIError, load_ai_config
from ...infra.bookengine import BookEngineUnavailable
from ...infra.engine_select import get_engine_client
from ...infra.storage.filesystem import atomic_write_bytes as _atomic_write
from ...infra.storage.tree_fs import SLUG_RE
from ...jobs.runner import JobFailure
from ...jobs.store import now_iso as _now_iso
from .. import localbook_service
from .beats_service import _extract_yaml_block  # §六：宽容解析复用 beats_service 同一实现

__all__ = [
    "JOB_KIND",
    "TASK",
    "DECONSTRUCT_DIR",
    "DEFAULT_MAX_CHAPTERS",
    "HARD_MAX_CHAPTERS",
    "MIN_CHAPTER_CHARS",
    "DeconstructError",
    "DeconstructBusyError",
    "TemplateExistsError",
    "RunNotFoundError",
    "deconstruct_root",
    "discard",
    "new_run_id",
    "overview",
    "plan",
    "run_detail",
    "run_now",
    "save_template",
    "submit_run",
    "summarize",
    "templates_dir",
]

JOB_KIND = "fiction_deconstruct"
# 复用的任务键（§5.1：不新建 TASKS 键——cache=true + ai.json 路由 + prompts.d
# 覆盖 + F45 守门 + F79 预算整套自动继承）
TASK = "chapter_digest"
# 应用级工作区（§3.1；与书目录同根，`_` 前缀让扫描器整目录跳过）
DECONSTRUCT_DIR = "_deconstruct"
TEMPLATES_SUBDIR = "templates"
CHAPTERS_SUBDIR = "chapters"
MANIFEST_FILE = "manifest.json"
SOURCE_FILE = "source.md"
INDEX_FILE = "index.json"

# 拆解章数（裁决 #1：10–30 章；缺省 10 = 黄金三章 + 首卷起手）
DEFAULT_MAX_CHAPTERS = 10
HARD_MAX_CHAPTERS = 30
# 过短章不送模型（§2.2 `skipped` = 该章无正文/过短）。100 字符以下不是一章
# 正文，是目录残片或分页碎片——送模型只会得到编造的拍。
MIN_CHAPTER_CHARS = 100
# 单章送模型的正文上限（整章 20 万字会撑爆上下文；确定性特征仍用全文）
MAX_PROMPT_CHARS = 30_000
# 与 beats_service 同策略：首轮正常温度、校验失败降温重试一次
DEFAULT_TEMPERATURE = 0.4
RETRY_TEMPERATURE = 0.2
_RAW_CAP = 20_000

# run id = 26 字符 ULID（48bit 毫秒 + 80bit 随机，Crockford Base32——与
# core/fiction/extraction.new_proposal_id 同一编码；这里不带业务前缀，因为
# run 是应用级对象）。字典序即时间序，目录列表天然按时间排。
_ENCODING = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
RUN_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


class DeconstructError(ValueError):
    """拆书请求不合法（表现层 400）。"""


class TemplateExistsError(DeconstructError):
    """模板重名（模板只增不改；要改就换新名）。"""


class DeconstructBusyError(RuntimeError):
    """同一次拆解已有 job 在跑（表现层 409）。"""


class RunNotFoundError(LookupError):
    """拆解 run 不存在（表现层 404）。"""


class ChapterBeatsError(RuntimeError):
    """单章两次输出都无法解析成合法节拍表（该章 failed，原始输出随异常带回）。"""

    def __init__(self, message: str, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw


# ── 路径 ──────────────────────────────────────────────────────────


def deconstruct_root(root: str | Path) -> Path:
    """应用级拆书工作区 `<root>/_deconstruct/`（不挂在任何书目录下）。"""
    return Path(root) / DECONSTRUCT_DIR


def templates_dir(root: str | Path) -> Path:
    """跨书共享的 Beat 模板目录 `<root>/_deconstruct/templates/`（裁决 #2/#6）。"""
    return deconstruct_root(root) / TEMPLATES_SUBDIR


def _run_dir(root: str | Path, run_id: str) -> Path:
    """run 目录；run_id 先过 ULID 形状门（拒绝任何路径段穿越）。"""
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise DeconstructError(f"缺少合法字段 run_id（26 位 ULID）: {run_id!r}")
    return deconstruct_root(root) / run_id


def new_run_id(root: str | Path | None = None) -> str:
    """新 run id（26 字符 ULID）；给出 root 时重试到目录不冲突（同毫秒碰撞）。"""
    while True:
        ts = int(time.time() * 1000) & ((1 << 48) - 1)
        raw = (ts << 80) | secrets.randbits(80)
        run_id = "".join(_ENCODING[(raw >> shift) & 0x1F] for shift in range(130 - 5, -1, -5))
        if root is None or not _run_dir(root, run_id).exists():
            return run_id


def _write_json(path: Path, data: Any) -> None:
    """原子写 JSON（indent=1：人可读、体积可控）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def _read_json(path: Path) -> Any:
    """读 JSON；坏文件/缺失 → None（读面宽容）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _str(value: Any) -> str:
    """可选文本字段 → 去空白 str（非字符串一律当缺省）。"""
    return value.strip() if isinstance(value, str) else ""


# ── 来源（bookengine 书源 / 本地书架 TXT）────────────────────────────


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
        book_id = _str(payload.get("book_id"))
        if not book_id:
            raise DeconstructError("本地拆解需要 book_id（先经书架导入 TXT）")
        meta = _local_meta(book_id)
        return {
            "kind": "local",
            "book_id": book_id,
            "path": str(meta.get("path") or ""),
            "label": str(meta.get("title") or book_id),
        }
    raise DeconstructError(f"未知来源类型: {kind!r}（可选 bookengine / local）")


def _local_meta(book_id: str) -> dict[str, Any]:
    """本地书架单书 meta（缺失/原文件被移走 → DeconstructError）。"""
    try:
        info = localbook_service.book_info(book_id)
    except localbook_service.LocalBookError as exc:
        raise DeconstructError(str(exc)) from None
    if not info.get("file_ok"):
        raise DeconstructError(
            f"本地书原文件已不可读（被移动/删除）: {info['book'].get('path')}"
            "——拆解需要真实文件，不给陈旧快照"
        )
    return dict(info["book"])


def _local_rule(meta: Mapping[str, Any]) -> dict[str, Any]:
    """书架 meta 的切章规则（自定义规则已覆盖内置同 id；未知 id → 内置首档）。"""
    rules = localbook_service.all_rules().get("rules") or []
    wanted = str(meta.get("rule") or "")
    for row in rules:
        if isinstance(row, dict) and row.get("id") == wanted:
            return dict(row)
    return dict(rules[0]) if rules else {}


def _max_chapters(payload_value: Any) -> int:
    """章数上限（缺省 10；1..30——裁决 #1 的上限是「首卷」，不是整本）。"""
    if payload_value is None:
        return DEFAULT_MAX_CHAPTERS
    if isinstance(payload_value, bool) or not isinstance(payload_value, int) or payload_value <= 0:
        raise DeconstructError("max_chapters 必须是正整数")
    if payload_value > HARD_MAX_CHAPTERS:
        raise DeconstructError(
            f"max_chapters 超过硬上限 {HARD_MAX_CHAPTERS}（先拆首卷就够看出配方）"
        )
    return payload_value


def _describe_local(meta: Mapping[str, Any], max_chapters: int) -> tuple[str, str, list[dict[str, Any]]]:
    """本地 TXT → (structure, notes, 章节描述行)；整书只读一次。"""
    path = Path(str(meta.get("path") or ""))
    try:
        text, _info = localbook_service.read_book_text(path)
    except OSError as exc:
        raise DeconstructError(f"本地书读取失败: {exc}") from None
    chapters, structure, hits = lb_chapters.parse_with_rule(text, _local_rule(meta))
    rows: list[dict[str, Any]] = []
    for ch in chapters[:max_chapters]:
        sliced = slice_chapter(text, int(ch["start"]), int(ch["end"]))
        rows.append(
            {
                "index": int(ch["n"]),
                "title": str(ch["title"]),
                "start": int(ch["start"]),
                "end": int(ch["end"]),
                "chars": count_chars(sliced["content"]),
            }
        )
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
    client = get_engine_client()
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
                "index": i,  # 出现序而非目录里的 index（跳号/重号不会再乱序）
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


def _describe(root: str | Path, source: Mapping[str, Any], max_chapters: int) -> tuple[str, str, list[dict[str, Any]]]:
    """来源 → 章节描述（零 LLM；I/O 只在引擎与本地文件）。"""
    if source["kind"] == "local":
        return _describe_local(_local_meta(str(source["book_id"])), max_chapters)
    return _describe_engine(source, max_chapters)


# ── plan（零费用计划；零 LLM）─────────────────────────────────────


def _source_pointer(source: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], created_at: str) -> str:
    """`source.md`：来源指针——只记地址与计划，**不复制原文**（§3.1）。"""
    lines = [
        "# 拆书来源（指针，不含原文）",
        "",
        f"- 来源类型：{'书源' if source.get('kind') == 'bookengine' else '本地书籍'}",
    ]
    if source.get("kind") == "bookengine":
        lines.append(f"- 源地址（sourceUrl）：{source.get('sourceUrl')}")
        lines.append(f"- 书籍地址（bookUrl）：{source.get('bookUrl')}")
    else:
        lines.append(f"- 本地书 id：{source.get('book_id')}")
        lines.append(f"- 本地文件：{source.get('path')}")
    lines += [
        f"- 计划章节数：{len(rows)}",
        f"- 创建于：{created_at}",
        "",
    ]
    return "\n".join(lines)


def plan(root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """零费用计划（§2.1 第一个自动步；**零 LLM**）。

    识别章节结构 → 给出「将拆哪 N 章 / 预计 N 次调用 / 每章字数」→ 落
    `_deconstruct/<run_id>/`（manifest + source.md），供人工确认后 run。
    结构切不出时如实标 `fallback_chunks` 并写明「节拍边界不可靠」。
    """
    source = _source_of(payload)
    max_chapters = _max_chapters(payload.get("max_chapters"))
    structure, notes, rows = _describe(root, source, max_chapters)
    run_id = new_run_id(root)
    created_at = _now_iso()
    planned_calls = sum(1 for row in rows if int(row.get("chars") or 0) >= MIN_CHAPTER_CHARS)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "status": "planned",
        "created_at": created_at,
        "source": source,
        "structure": structure,
        "notes": notes,
        "max_chapters": max_chapters,
        "chapters": [dict(row) for row in rows],
        "planned_calls": planned_calls,
        "chars_total": sum(int(row.get("chars") or 0) for row in rows),
        "calls": 0,
        "cache_hits": 0,
        "counts": {"done": 0, "failed": 0, "skipped": 0},
        "model": _model_name(),
        "adopted_templates": [],
    }
    run_path = _run_dir(root, run_id)
    (run_path / CHAPTERS_SUBDIR).mkdir(parents=True, exist_ok=True)
    _write_json(run_path / MANIFEST_FILE, manifest)
    (run_path / SOURCE_FILE).write_text(
        _source_pointer(source, rows, created_at), encoding="utf-8"
    )
    _write_index(root)
    return {
        "ok": True,
        "run_id": run_id,
        "structure": structure,
        "notes": notes,
        "chapters": len(rows),
        "calls": planned_calls,
        "chars_total": manifest["chars_total"],
        "chapter_rows": rows,
        "status": "planned",
    }


# ── 单章拆解（确定性特征 → 一次 LLM 结构抽取）──────────────────────


_PROMPT_TEMPLATE = """[任务]
把下面这一章小说拆成节拍（结构功能位）。只输出一个 ```yaml 代码围栏，围栏内
严格遵循[输出格式]，不要输出围栏以外的任何文字。

[输出格式]
```yaml
beats:
  - purpose: <hook|setup|turn|escalate|reveal|climax|cool_down|transition|payoff>
    summary: <这一拍在结构上起什么作用，一句话，用你自己的话>
    target_chars: <正整数，这一拍在原文里大致占多少字>
    goal: <这一拍里视角人物想要什么>
    conflict: <阻碍是什么>
    outcome: <这一拍结束时结果如何>
```

[要求]
- 拍数按原文结构自定（通常 3–8 拍），按原文出现顺序排列；
- 只描述结构功能，**不复制原文句子**、不输出原文段落；
- 无法判断时少给拍，不要编造。

[章节正文]
{text}"""


def _chat(
    messages: list[dict[str, str]], *, temperature: float, chat_fn: Any = None
) -> dict[str, Any]:
    """唯一 LLM 出口（§5.1：复用 chapter_digest 的治理全套——cache=True）。

    模块级包一层是为了测试桩可整体替换（与 beats_service 同一形态）。"""
    return gateway.chat_policed(
        messages, task=TASK, temperature=temperature, cache=True, chat_fn=chat_fn
    )


def _model_name() -> str:
    """生效档案的模型名（manifest 记账用；未配置 → 空串，不编造）。"""
    return str((load_ai_config(TASK) or {}).get("model") or "")


def _llm_beats(
    text: str, *, chat_fn: Any, stats: dict[str, int]
) -> tuple[BeatSheet, list[list[int]], bool]:
    """单章 → (BeatSheet, evidence_spans, prompt_truncated)（解析/校验失败降温重试一次；§六）。

    `evidence_spans[i]` 是第 i 拍在原文里的 `[start, end]` 偏移——**只当模型给了
    才记**（`normalize_beats` 已把 `evidence_span` 从 `Beat` 剥离，这里按同一
    行序补齐）；没给就是空列表，不编造偏移（§3.2：偏移是事实，不是估计）。
    两次都失败抛 `ChapterBeatsError`（原始输出随异常带回）。`stats` 就地累计
    calls / cache_hits（job 成本记账面）。
    """
    prompt_text = text
    truncated = len(prompt_text) > MAX_PROMPT_CHARS
    if truncated:
        prompt_text = prompt_text[:MAX_PROMPT_CHARS]
    messages = [{"role": "user", "content": _PROMPT_TEMPLATE.format(text=prompt_text)}]
    raw = ""
    last_error = ""
    for temperature in (DEFAULT_TEMPERATURE, RETRY_TEMPERATURE):
        out = _chat(messages, temperature=temperature, chat_fn=chat_fn)
        stats["calls"] += 1
        if out.get("cache_hit"):
            stats["cache_hits"] += 1
        raw = str(out.get("text") or "")
        try:
            parsed = yaml.safe_load(_extract_yaml_block(raw))
            sheet = normalize_beats(parsed)
            if not sheet.beats:
                raise ValueError("模型输出里没有任何节拍")
            errors = [i for i in validate_beats(sheet) if i.severity == "error"]
            if errors:
                raise ValueError("; ".join(i.message for i in errors))
            return sheet, _evidence_spans(parsed), truncated
        except (yaml.YAMLError, ValueError) as exc:
            last_error = str(exc) or exc.__class__.__name__
            continue
    raise ChapterBeatsError(
        f"两次输出都无法解析成合法节拍表（{last_error}；原始输出已留存供人工查看）", raw
    )


def _raw_rows(raw: object) -> list[object]:
    """模型原始输出 → 节拍行列表（与 `normalize_beats` 的宽容口径同一形态）。"""
    if not isinstance(raw, dict):
        return list(raw) if isinstance(raw, (list, tuple)) else []
    rows = raw.get("beats")
    return list(rows) if isinstance(rows, (list, tuple)) else []


def _evidence_spans(raw: object) -> list[list[int]]:
    """原始拍行 → 合法偏移对（缺失/非法 → 空表；绝不编造）。"""
    spans: list[list[int]] = []
    for row in _raw_rows(raw):
        if not isinstance(row, dict):
            continue
        span = row.get("evidence_span")
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            continue
        try:
            start, end = int(span[0]), int(span[1])
        except (TypeError, ValueError):
            continue
        if end > start >= 0:
            spans.append([start, end])
    return spans


def _beat_row(beat: Beat, evidence_span: list[int] | None = None) -> dict[str, Any]:
    """`Beat` → 章节 JSON 的 beat 行（模板存盘直接吃这份形状）。

    `evidence_span` 只记偏移对（§3.2/裁决 #4：不存原句）；模型没给就没有这个键。
    """
    row: dict[str, Any] = {
        "id": beat.id,
        "purpose": beat.purpose,
        "title": beat.title,
        "summary": beat.summary,
        "target_chars": beat.target_chars,
        "goal": beat.goal,
        "conflict": beat.conflict,
        "outcome": beat.outcome,
        "delta": beat.delta,
        "handoff_to_next": beat.handoff_to_next,
        "status": beat.status,
    }
    if evidence_span is not None:
        row["evidence_span"] = list(evidence_span)
    return row


def _chapter_text(
    source: Mapping[str, Any], row: Mapping[str, Any], local_text: str | None
) -> str:
    """取单章正文（本地按偏移现切；书源现取 + 清洗）。失败 = 该章 failed。"""
    if source.get("kind") == "local":
        if local_text is None:
            raise DeconstructError("本地书正文未载入")
        sliced = slice_chapter(local_text, int(row.get("start") or 0), int(row.get("end") or 0))
        return str(sliced["content"])
    client = get_engine_client()
    try:
        payload = client.content(
            str(source["sourceUrl"]), str(source["bookUrl"]), str(row.get("url") or "")
        )
    except BookEngineUnavailable as exc:
        raise DeconstructError(f"书源不可达（该章取文失败）: {exc}") from None
    return clean_chapter(str(payload.get("content") or ""))


def _run_chapter(
    root: str | Path,
    run_id: str,
    source: Mapping[str, Any],
    row: Mapping[str, Any],
    *,
    local_text: str | None,
    chat_fn: Any,
    stats: dict[str, int],
) -> dict[str, Any]:
    """跑一章（永不抛业务错——任何失败都落成该章的 `failed`/`skipped`）。

    `BudgetExceeded` 是唯一上抛的异常：预算态不因重试改变，必须整批终态
    （§六：不静默降级成部分结果）。"""
    base: dict[str, Any] = {
        "schema_version": 1,
        "index": int(row.get("index") or 0),
        "title": str(row.get("title") or ""),
        "chars": int(row.get("chars") or 0),
        "beats": [],
        "hooks": [],
        "rhythm": {"tension": [], "tension_basis": TENSION_BASIS},
        "structure": {},
        "model": _model_name(),
        "calls": 0,
        "cache_hit": False,
    }
    try:
        text = _chapter_text(source, row, local_text)
    except DeconstructError as exc:
        chapter = {**base, "status": "failed", "error": str(exc)}
        _write_chapter(root, run_id, chapter)
        return chapter
    chars = count_chars(text)
    if chars < MIN_CHAPTER_CHARS:
        chapter = {
            **base,
            "chars": chars,
            "status": "skipped",
            "note": f"正文过短（{chars} 字 < {MIN_CHAPTER_CHARS}），不送模型",
        }
        _write_chapter(root, run_id, chapter)
        return chapter
    chapter = {
        **base,
        "chars": chars,
        "structure": extract_structure(text),
        "rhythm": compute_tension(text),
        "hooks": classify_hooks(text),
    }
    before_calls, before_hits = stats["calls"], stats["cache_hits"]
    try:
        sheet, spans, truncated = _llm_beats(text, chat_fn=chat_fn, stats=stats)
    except BudgetExceeded:
        raise
    except ChapterBeatsError as exc:
        chapter.update(
            status="failed",
            error=str(exc),
            raw_output=exc.raw[:_RAW_CAP],
            calls=stats["calls"] - before_calls,
        )
        _write_chapter(root, run_id, chapter)
        return chapter
    except AIError as exc:
        # 传输层失败（未配置/网络/鉴权）：本章 failed，不阻塞其余章（§六）
        chapter.update(
            status="failed",
            error=str(exc),
            calls=stats["calls"] - before_calls,
        )
        _write_chapter(root, run_id, chapter)
        return chapter
    made = stats["calls"] - before_calls
    chapter.update(
        beats=[
            # 偏移按拍序对位：模型少给就少对位（不把第 i 个偏移硬贴到不对的拍）
            _beat_row(beat, spans[i] if i < len(spans) else None)
            for i, beat in enumerate(sheet.beats)
        ],
        status="done",
        calls=made,
        cache_hit=made > 0 and (stats["cache_hits"] - before_hits) == made,
        prompt_truncated=truncated,
    )
    _write_chapter(root, run_id, chapter)
    return chapter


def _write_chapter(root: str | Path, run_id: str, chapter: Mapping[str, Any]) -> None:
    """落 `chapters/<idx>.json`（3 位零填充；§3.1）。"""
    rel = f"{int(chapter.get('index') or 0):03d}.json"
    _write_json(_run_dir(root, run_id) / CHAPTERS_SUBDIR / rel, dict(chapter))


# ── 汇总（纯函数、可复算）─────────────────────────────────────────


def summarize(chapters: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """逐章产物 → 汇总（节奏曲线 / 钩子分布 / 对话描写占比；§2.1 汇总步）。

    纯函数：同一批章节 JSON 任意次调用逐字段相等（与 §3.3 的确定性判据
    同一纪律）。只统计 `status=done` 的章——失败/跳过的章没有节拍可汇总。
    """
    done = [c for c in chapters if c.get("status") == "done"]
    purposes: dict[str, int] = {p: 0 for p in PURPOSES}
    hook_counts: dict[str, int] = {h: 0 for h in HOOK_TYPES}
    per_chapter: list[dict[str, Any]] = []
    dialogue_sum = 0.0
    for ch in done:
        for beat in ch.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            purpose = str(beat.get("purpose") or "")
            purposes[purpose] = purposes.get(purpose, 0) + 1
        for hook in ch.get("hooks") or []:
            if not isinstance(hook, dict):
                continue
            kind = str(hook.get("type") or "")
            hook_counts[kind] = hook_counts.get(kind, 0) + 1
        tension = [float(x) for x in ((ch.get("rhythm") or {}).get("tension") or [])]
        per_chapter.append(
            {
                "index": int(ch.get("index") or 0),
                "mean": round(sum(tension) / len(tension), 4) if tension else 0.0,
                "paragraphs": len(tension),
            }
        )
        dialogue_sum += float((ch.get("structure") or {}).get("dialogue_ratio") or 0.0)
    # 章序排序：同一批章节 JSON 无论以何顺序传入，汇总逐字段相等（可复算判据）
    per_chapter.sort(key=lambda row: row["index"])
    means = [row["mean"] for row in per_chapter]
    return {
        "chapters_done": len(done),
        "chars_total": sum(int(ch.get("chars") or 0) for ch in done),
        "beats_total": sum(purposes.values()),
        "beat_purposes": purposes,
        "hook_counts": hook_counts,
        "hooks_total": sum(hook_counts.values()),
        "dialogue_ratio": round(dialogue_sum / len(done), 4) if done else 0.0,
        "tension": {
            "basis": TENSION_BASIS,
            "per_chapter_mean": per_chapter,
            "overall_mean": round(sum(means) / len(means), 4) if means else 0.0,
        },
    }


# ── run（job 体）────────────────────────────────────────────────


def _load_manifest(root: str | Path, run_id: str) -> dict[str, Any]:
    """读 manifest；缺失/坏文件 → RunNotFoundError（表现层 404）。"""
    data = _read_json(_run_dir(root, run_id) / MANIFEST_FILE)
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        raise RunNotFoundError(f"拆解任务不存在（先 plan）: {run_id}")
    return data


def _read_local_text(source: Mapping[str, Any]) -> str:
    """整书读一次（本地来源；原文件被移走 → DeconstructError）。"""
    meta = _local_meta(str(source["book_id"]))
    try:
        text, _info = localbook_service.read_book_text(Path(str(meta.get("path") or "")))
    except OSError as exc:
        raise DeconstructError(f"本地书读取失败: {exc}") from None
    return text


def _counts(chapters: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """done/failed/skipped 三计数（manifest 与 job result 共用）。"""
    counts = {"done": 0, "failed": 0, "skipped": 0}
    for ch in chapters:
        status = str(ch.get("status") or "")
        if status in counts:
            counts[status] += 1
    return counts


def run_now(root: str | Path, run_id: str, *, chat_fn: Any = None) -> dict[str, Any]:
    """执行一次拆解（job body / 测试直调）→ job.result 形状。

    抛：RunNotFoundError（run 不存在）· DeconstructError（已 discarded /
    本地来源不可读，表现层 400）· JobFailure（预算超限 / 全章失败——
    result 带 run_id、计数与 notes）。
    """
    manifest = _load_manifest(root, run_id)
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不再执行（重新 plan 一次）")
    source = manifest["source"]
    local_text: str | None = None
    if source.get("kind") == "local":
        try:
            local_text = _read_local_text(source)
        except DeconstructError as exc:
            notes = f"本地来源不可读，本次未执行任何章节: {exc}"
            manifest.update(status="failed", finished_at=_now_iso(), last_error=notes)
            _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
            _write_index(root)
            raise JobFailure(notes, result={"run_id": run_id, "status": "failed", "notes": notes}) from None
    manifest.update(status="running", started_at=_now_iso())
    manifest.pop("last_error", None)
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)

    stats = {"calls": 0, "cache_hits": 0}
    started = time.monotonic()
    chapters: list[dict[str, Any]] = []
    try:
        for row in manifest.get("chapters") or []:
            chapters.append(
                _run_chapter(
                    root,
                    run_id,
                    source,
                    row,
                    local_text=local_text,
                    chat_fn=chat_fn,
                    stats=stats,
                )
            )
    except BudgetExceeded as exc:
        used = stats["calls"] - stats["cache_hits"]
        notes = (
            f"预算不足，本次已用 {used} 次 LLM 调用（{exc}）；"
            "拆书未完成，不产出任何模板（已跑章节留作诊断件）"
        )
        manifest.update(
            status="failed",
            finished_at=_now_iso(),
            calls=stats["calls"],
            cache_hits=stats["cache_hits"],
            counts=_counts(chapters),
            last_error=notes,
            elapsed_s=round(time.monotonic() - started, 3),
        )
        _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
        _write_index(root)
        raise JobFailure(
            notes,
            result={
                "run_id": run_id,
                "status": "failed",
                "notes": notes,
                "used_calls": used,
                "calls": stats["calls"],
                "cache_hits": stats["cache_hits"],
                "counts": dict(manifest["counts"]),
                "templates_written": [],
                "run_dir": _rel_run_dir(run_id),
            },
        ) from None

    summary = summarize(chapters)
    counts = _counts(chapters)
    manifest.update(
        status="ready",
        finished_at=_now_iso(),
        calls=stats["calls"],
        cache_hits=stats["cache_hits"],
        counts=counts,
        summary=summary,
        elapsed_s=round(time.monotonic() - started, 3),
    )
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    _write_index(root)
    result: dict[str, Any] = {
        "run_id": run_id,
        "status": "ready",
        "chapters": len(chapters),
        "counts": counts,
        "calls": stats["calls"],
        "cache_hits": stats["cache_hits"],
        "summary": summary,
        "run_dir": _rel_run_dir(run_id),
        "templates_written": [],
    }
    if counts["done"] == 0:
        notes = (
            f"全部 {len(chapters)} 章拆解失败（done=0）——"
            "诊断件已留 _deconstruct/ 下，不产出模板"
        )
        manifest.update(status="failed", last_error=notes)
        _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
        raise JobFailure(notes, result={**result, "status": "failed", "notes": notes})
    return result


def _rel_run_dir(run_id: str) -> str:
    """run 目录的 root 相对路径（result 里不放绝对路径）。"""
    return f"{DECONSTRUCT_DIR}/{run_id}"


def submit_run(runner: Any, root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """提交拆解 job（kind=`fiction_deconstruct`）→ `{job_id, run_id}`。

    提交期校验：run 存在且未 discarded；同 run 已有 job 在跑 → 409
    （DeconstructBusyError）。run 的章节数据在 job 运行期现取，故提交期
    不读正文（本地文件/书源在跑到时才见分晓——单章失败不阻塞整批）。
    """
    run_id = _str(payload.get("run_id"))
    manifest = _load_manifest(root, run_id)  # 404 先于任何占用
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不再执行")
    with _ACTIVE_LOCK:
        if run_id in _ACTIVE:
            raise DeconstructBusyError("这次拆解已有正在执行的任务，请稍后再试")
        _ACTIVE.add(run_id)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return run_now(root, run_id)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(run_id)

    try:
        job_id = runner.submit(JOB_KIND, {"run_id": run_id}, _run)
    except BaseException:
        with _ACTIVE_LOCK:
            _ACTIVE.discard(run_id)
        raise
    return {"job_id": job_id, "run_id": run_id}


# ── 模板（第二个人工闸：存为模板）──────────────────────────────────


def _load_chapter_json(root: str | Path, run_id: str, index: int) -> dict[str, Any]:
    """读单章 JSON（缺失 → DeconstructError：模板只能从已拆产物来）。"""
    data = _read_json(_run_dir(root, run_id) / CHAPTERS_SUBDIR / f"{index:03d}.json")
    if not isinstance(data, dict):
        raise DeconstructError(f"该章还没有拆解产物: 第 {index} 章")
    return data


def _done_indexes(root: str | Path, run_id: str) -> list[int]:
    """本次拆解里已 `done` 的章号（按章序；模板缺省合并面）。"""
    manifest = _load_manifest(root, run_id)
    done: list[int] = []
    for row in manifest.get("chapters") or []:
        index = int(row.get("index") or 0)
        chapter = _read_json(_run_dir(root, run_id) / CHAPTERS_SUBDIR / f"{index:03d}.json")
        if isinstance(chapter, dict) and chapter.get("status") == "done":
            done.append(index)
    return done


def _template_rows(
    root: str | Path, run_id: str, payload: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[int]]:
    """模板拍行：作者显式 `beats` 优先（可删拍/改字数），否则取章节产物按序拼接。"""
    explicit = payload.get("beats")
    if explicit is not None:
        if not isinstance(explicit, list) or not all(isinstance(b, dict) for b in explicit):
            raise DeconstructError("beats 必须是节拍对象数组（每项至少 purpose/target_chars）")
        return [dict(b) for b in explicit], []

    raw_indexes = payload.get("chapters")
    if raw_indexes is None:
        # 缺省 = 本次拆解所有 done 章（按章序）——作者可在预览里删掉不认同的拍
        indexes = _done_indexes(root, run_id)
    elif isinstance(raw_indexes, list) and raw_indexes and all(
        isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in raw_indexes
    ):
        indexes = list(raw_indexes)
    else:
        raise DeconstructError("chapters 必须是正整数数组（要合并哪几章）")
    rows: list[dict[str, Any]] = []
    for index in indexes:
        chapter = _load_chapter_json(root, run_id, index)
        if chapter.get("status") != "done":
            continue
        for beat in chapter.get("beats") or []:
            if isinstance(beat, dict):
                rows.append(dict(beat))
    return rows, indexes


def _template_name(raw: Any) -> str:
    """模板名（与书稿 slug 同形态：小写字母数字 + `_-`，≤64）。"""
    name = _str(raw)
    if not SLUG_RE.fullmatch(name):
        raise DeconstructError(
            f"缺少合法字段 name（^[a-z0-9][a-z0-9_-]{{0,63}}$，模板只增不改）: {raw!r}"
        )
    return name


def _renumber(beats: Sequence[Beat], *, brief: str) -> BeatSheet:
    """模板拍 id 重编 `b01..`（跨章拼接后 id 会重复）+ 末拍 handoff 清空。"""
    rows = tuple(replace(beat, id=f"b{i:02d}") for i, beat in enumerate(beats, 1))
    if rows:
        rows = rows[:-1] + (replace(rows[-1], handoff_to_next=""),)
    return BeatSheet(schema_version=BEATS_SCHEMA_VERSION, chapter="", brief=brief, beats=rows)


def save_template(root: str | Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    """把某次拆解存为 Beat 模板（§2.1 第二个必须人点的闸）。

    产物：`_deconstruct/templates/<name>.yaml`（与 `beats/<node>.yaml` 同
    schema——`beats.sheet_from_yaml` 直接读回、零转换）+ `<name>.meta.json`
    来源指针。重名拒绝（只增不改）；校验零 error 才落盘。
    """
    run_id = _str(payload.get("run_id"))
    name = _template_name(payload.get("name"))
    manifest = _load_manifest(root, run_id)  # 404 先于重名判定
    if manifest.get("status") == "discarded":
        raise DeconstructError("这次拆解已被标记 discarded，不能存为模板")
    target = templates_dir(root) / f"{name}.yaml"
    if target.exists():
        raise TemplateExistsError(f"模板已存在（模板只增不改，要改请换新名）: {name}")
    rows, indexes = _template_rows(root, run_id, payload)
    if not rows:
        raise DeconstructError("这次拆解没有可用的节拍（先 run 且至少一章 done，或在 beats 里给拍）")
    brief = _str(payload.get("brief")) or f"拆自 {manifest['source'].get('label') or run_id}"
    sheet = _renumber(sheet_from_data({"schema_version": 1, "brief": brief, "beats": rows}).beats, brief=brief)
    errors = [issue for issue in validate_beats(sheet) if issue.severity == "error"]
    if errors:
        raise DeconstructError(
            "模板校验未过（落盘前必须零 error）: " + "; ".join(i.message for i in errors)
        )
    rel = f"{DECONSTRUCT_DIR}/{TEMPLATES_SUBDIR}/{name}.yaml"
    templates_dir(root).mkdir(parents=True, exist_ok=True)
    _atomic_write(target, sheet_to_yaml(sheet).encode("utf-8"))
    meta = {
        "schema_version": 1,
        "name": name,
        "run_id": run_id,
        "chapters": indexes,
        "beats": len(sheet.beats),
        "brief": brief,
        "source": {
            "kind": manifest["source"].get("kind"),
            "label": manifest["source"].get("label"),
        },
        "created_at": _now_iso(),
    }
    _write_json(templates_dir(root) / f"{name}.meta.json", meta)
    manifest["status"] = "adopted"
    adopted = [str(x) for x in manifest.get("adopted_templates") or []]
    if name not in adopted:
        adopted.append(name)
    manifest["adopted_templates"] = adopted
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    _write_index(root)
    return {
        "ok": True,
        "name": name,
        "file": rel,
        "beats": len(sheet.beats),
        "run_id": run_id,
        "chapters": indexes,
        "meta": meta,
        "preview": [_beat_row(beat) for beat in sheet.beats],
    }


def discard(root: str | Path, run_id: str) -> dict[str, Any]:
    """标记 discarded（作者不认可；留档不删，已存模板是独立文件不受影响）。"""
    with _ACTIVE_LOCK:
        if run_id in _ACTIVE:
            raise DeconstructBusyError("这次拆解正在执行，不能 discard（先等 job 结束）")
    manifest = _load_manifest(root, run_id)
    manifest["status"] = "discarded"
    manifest["discarded_at"] = _now_iso()
    _write_json(_run_dir(root, run_id) / MANIFEST_FILE, manifest)
    _write_index(root)
    return {"ok": True, "run_id": run_id, "status": "discarded"}


# ── 读面（GET /api/deconstruct）─────────────────────────────────


def _run_row(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """manifest → 列表行（轻投影：不带逐章张力曲线，列表不撑大）。"""
    summary = manifest.get("summary") or {}
    tension = summary.get("tension") or {}
    chapters = manifest.get("chapters") or []
    source = manifest.get("source") or {}
    return {
        "run_id": manifest.get("run_id"),
        "status": manifest.get("status"),
        "created_at": manifest.get("created_at"),
        "finished_at": manifest.get("finished_at"),
        "structure": manifest.get("structure"),
        "notes": manifest.get("notes"),
        "source": {"kind": source.get("kind"), "label": source.get("label")},
        "chapters": len(chapters),
        "planned_calls": manifest.get("planned_calls", 0),
        "calls": manifest.get("calls", 0),
        "cache_hits": manifest.get("cache_hits", 0),
        "chars_total": manifest.get("chars_total", 0),
        "counts": manifest.get("counts") or {"done": 0, "failed": 0, "skipped": 0},
        "templates": list(manifest.get("adopted_templates") or []),
        "error": manifest.get("last_error") or "",
        "summary": {
            "dialogue_ratio": summary.get("dialogue_ratio", 0.0),
            "hooks_total": summary.get("hooks_total", 0),
            "hook_counts": summary.get("hook_counts") or {},
            "beats_total": summary.get("beats_total", 0),
            "tension_overall_mean": tension.get("overall_mean", 0.0),
        },
    }


def overview(root: str | Path, *, limit: int = 50) -> dict[str, Any]:
    """run 列表 + 模板列表（从磁盘现算；index.json 只是可重建的派生缓存）。"""
    root_dir = deconstruct_root(root)
    runs: list[dict[str, Any]] = []
    if root_dir.is_dir():
        for entry in sorted(p for p in root_dir.iterdir() if p.is_dir()):
            if not RUN_ID_RE.fullmatch(entry.name):
                continue
            data = _read_json(entry / MANIFEST_FILE)
            if isinstance(data, dict) and data.get("run_id") == entry.name:
                runs.append(_run_row(data))
    runs.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    templates: list[dict[str, Any]] = []
    tdir = templates_dir(root)
    if tdir.is_dir():
        for meta_path in sorted(tdir.glob("*.meta.json")):
            meta = _read_json(meta_path)
            if isinstance(meta, dict):
                templates.append(meta)
    return {
        "ok": True,
        "runs": runs[: max(1, int(limit))],
        "runs_total": len(runs),
        "templates": templates,
        "templates_total": len(templates),
    }


def run_detail(root: str | Path, run_id: str) -> dict[str, Any]:
    """单 run 详情（manifest + 全部章节 JSON；M2 预览面板的数据面）。"""
    manifest = _load_manifest(root, run_id)
    chapters: list[dict[str, Any]] = []
    ch_dir = _run_dir(root, run_id) / CHAPTERS_SUBDIR
    if ch_dir.is_dir():
        for path in sorted(ch_dir.glob("*.json")):
            data = _read_json(path)
            if isinstance(data, dict):
                chapters.append(data)
    return {"ok": True, "run": _run_row(manifest), "manifest": manifest, "chapters": chapters}


def _write_index(root: str | Path) -> None:
    """派生缓存 `_deconstruct/index.json`（run id + 模板名；读面不用它，删了可重建）。"""
    root_dir = deconstruct_root(root)
    root_dir.mkdir(parents=True, exist_ok=True)
    runs = (
        sorted(p.name for p in root_dir.iterdir() if p.is_dir() and RUN_ID_RE.fullmatch(p.name))
        if root_dir.is_dir()
        else []
    )
    tdir = templates_dir(root)
    templates = sorted(p.stem for p in tdir.glob("*.yaml")) if tdir.is_dir() else []
    _write_json(
        root_dir / INDEX_FILE,
        {"runs": runs, "templates": templates, "updated_at": _now_iso()},
    )
