"""章后状态抽取：提案 → 采纳（Tier C 02 §三，job `fiction_extract`）。

子模块拆分至同目录：
  - ``extract_query.py``：状态快照、哈希、提案读面/MCP 候选落盘与重开影响分析；
  - ``extract_apply.py``：单事务采纳、双陈旧检查、内存快照回退与丢弃；
  - 本文件保留 LLM 提示词组装/采样共识/job 提交入口并向后兼容重导出全部符号。
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ...core.entities import EntityCard, fold_fields
from ...core.fiction.extraction import (
    StateProposal,
    majority_consensus,
    validate_extraction,
)
from ...core.tree import ops
from ...infra.ai import gateway
from ...infra.storage.tree_fs import BookFs
from ..book.store import BookNotFoundError, load_book, load_node
from . import hooks_service
from .codex_service import load_cards
from .extract_apply import (
    _apply_hook_event,
    _apply_knowledge_event,
    _apply_one,
    _capture_undo,
    _new_entity_id,
    _targets_of,
    _write_card,
    adopt_patch,
    discard_patch,
)
from .extract_query import (
    KNOWLEDGE_PREFIX,
    MAX_STAGED_PROPOSALS,
    PATCHES_DIR,
    SUMMARIES_DIR,
    TIMELINE_FILE,
    ExtractBusyError,
    ExtractError,
    _build_snapshot,
    _patch_file_of,
    _rewrite_proposal,
    _scene_ref,
    enrich_proposals,
    impact_knowledge,
    impact_patches,
    impact_timeline,
    list_patches,
    propose_patches,
    read_ledger,
    reopen_mark_stale,
    state_hash,
)

__all__ = [
    "JOB_KIND",
    "MAX_STAGED_PROPOSALS",
    "PATCHES_DIR",
    "SUMMARIES_DIR",
    "ExtractBusyError",
    "ExtractError",
    "adopt_patch",
    "discard_patch",
    "enrich_proposals",
    "extract_chapter_now",
    "impact_knowledge",
    "impact_patches",
    "impact_timeline",
    "list_patches",
    "propose_patches",
    "read_ledger",
    "reopen_mark_stale",
    "state_hash",
    "submit_extract",
]

JOB_KIND = "fiction_extract"
TASK = "fiction_extract"
DEFAULT_SAMPLES = 1
STRICT_SAMPLES = 3
_RAW_CAP = 20_000

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()

# ---- 提示词（组装点在 DIALECT_SCAN_FILES；零模型/供应商方言）----

_PROMPT_TEMPLATE = """[任务]
本章已定稿。请从正文中抽取状态增量，只输出一个 ```yaml 代码围栏，围栏内
严格遵循[输出格式]，不要输出围栏以外的任何文字。

[输出格式]
```yaml
chapter: <章节节点id>
chapter_summary: <本章梗概，不超过200字>
entity_changes:
  - {{entity: <已有或同批新增实体id>, field: <字段名>, mode: replace|addition, value: "<变化后的值>", at: <n……/s..场景引用>, quote: "<本章原文逐字原句>"}}
new_entities:
  - {{type: character|location|object|faction|lore|subplot|other, id: <实体id>, name: <名字>, aliases: [], identity: "<一句话身份>"}}
knowledge_events:
  - {{kind: reveal|learn|forget|belief_change, fact: "<一句话事实>", subject: <实体id>, holders: [<获知者实体id>], at: <场景引用>, quote: "<逐字原句>"}}
hook_events:
  - {{hook: <既有伏笔id>, action: advance|reinforce|payoff, at: <场景引用>, quote: "<逐字原句>"}}
  - {{new: true, title: <新伏笔标题>, priority: 1|2|3, action: plant, at: <场景引用>, quote: "<逐字原句>"}}
timeline:
  - {{at: <场景引用>, story_time: "<故事内时间>"}}
```

[本章正文]
{chapter_text}

[截至上一章的实体状态（对照用：已知状态不要重复提案）]
{state_summary}

[本章已知信息]
在场实体：{present}
命中实体：{mentioned}
既有伏笔：{hooks_summary}
已入账事实（勿重复）：{applied_notes}

[硬性规则]
1. quote 必须是本章正文的逐字子串，锚不上该条无效。
2. entity_changes 的实体必须在本章在场或被命中；未出场的角色不要写进记忆。
3. 只允许本场 present 或被命中的实体；事实、伏笔事件、时间线同样必须锚到真实场景。
"""


def _extract_yaml_block(text: str) -> str:
    """宽容解析：取首个代码围栏体；无围栏时按原文整体尝试。"""
    inside = False
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not inside and stripped.startswith("```"):
            inside = True
            continue
        if inside and stripped.startswith("```"):
            break
        if inside:
            body.append(line)
    return "\n".join(body).strip() if inside else text.strip()


def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any) -> dict[str, Any]:
    """唯一 LLM 出口（治理层：预算 → 记账；cache=False 生成类纪律）。"""
    return gateway.chat_policed(
        messages, task=TASK, temperature=temperature, cache=False, chat_fn=chat_fn
    )


def _book_int(fs: BookFs, key: str, default: int) -> int:
    try:
        book = yaml.safe_load(fs.read_text("book.yaml"))
    except (FileNotFoundError, yaml.YAMLError):
        return default
    fiction = book.get("fiction") if isinstance(book, dict) else None
    value = fiction.get(key) if isinstance(fiction, dict) else None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return default


def _samples_for(fs: BookFs) -> int:
    return min(max(_book_int(fs, "extraction_samples", DEFAULT_SAMPLES), 1), STRICT_SAMPLES)


def _state_summary(cards: list[EntityCard], cursor: tuple[int, int]) -> str:
    lines = []
    for card in cards:
        values, _warns = fold_fields(card, cursor)
        fields = {k: v for k, v in values.items() if v and card.fields.get(k) and card.fields[k].ai == "always"}
        head = f"- {card.id}（{card.type}）{card.name}"
        if fields:
            head += "：" + "；".join(f"{k}={v}" for k, v in sorted(fields.items())[:6])
        lines.append(head)
    return "\n".join(lines) if lines else "（尚无实体卡）"


def _hooks_summary(root: str | Path, slug: str) -> str:
    rows = []
    for record in hooks_service.load_hooks(root, slug):
        rows.append(f"- {record.id}《{record.title}》[{record.status}] {record.summary}")
    return "\n".join(rows) if rows else "（无）"


def _applied_notes(root: str | Path, slug: str, node_id: str) -> str:
    notes = []
    for p in list_patches(root, slug, node_id=node_id, status="applied"):
        if p.kind == "knowledge_event":
            notes.append(str(p.payload.get("fact") or ""))
    return "；".join(notes[:20]) if notes else "（无）"


def extract_chapter_now(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """同步抽取（测试直调 / job body 调用）。返回 job.result 形状。"""
    nv = load_node(root, slug, node_id)
    if nv.meta.kind != "chapter":
        raise ExtractError("只有章节点可以章后抽取")
    fs = BookFs(root, slug)
    doc = load_book(root, slug).doc
    chapters = [m for m in ops.flatten(doc) if m.kind == "chapter"]
    chapter_idx = next((i for i, m in enumerate(chapters) if m.id == node_id), 0)
    cursor = (chapter_idx, 0)
    snapshot, base_hash = _build_snapshot(root, slug, node_id, cursor)
    cards = load_cards(root, slug)
    text_hash = nv.sha256
    chapter_text = nv.text
    present = sorted(snapshot.present)
    mentioned = sorted(snapshot.mentioned - snapshot.present)
    messages = [
        {
            "role": "user",
            "content": _PROMPT_TEMPLATE.format(
                chapter_text=chapter_text,
                state_summary=_state_summary(cards, cursor),
                present="、".join(present) or "（无）",
                mentioned="、".join(mentioned) or "（无）",
                hooks_summary=_hooks_summary(root, slug),
                applied_notes=_applied_notes(root, slug, node_id),
            ),
        }
    ]
    samples = _samples_for(fs)
    rounds: list[list[StateProposal]] = []
    raws: list[str] = []
    summary = ""
    for i in range(samples):
        temperature = 0.6 if i == 0 else 0.3
        out = _chat(messages, temperature=temperature, chat_fn=chat_fn)
        raw = str(out.get("text") or "")
        raws.append(raw)
        try:
            data = yaml.safe_load(_extract_yaml_block(raw))
        except yaml.YAMLError:
            continue
        if not isinstance(data, dict):
            continue
        if not summary:
            summary = str(data.get("chapter_summary") or "").strip()
        proposals, _issues = validate_extraction(
            data,
            chapter_text,
            snapshot,
            base_state_hash=base_hash,
            text_hash=text_hash,
        )
        rounds.append(proposals)
        if samples == 1:
            break
    if not rounds:
        from ...jobs.runner import JobFailure

        raise JobFailure(
            "章后抽取失败：采样的输出都无法通过 YAML 解析（原始输出已留存供人工取用）",
            result={
                "slug": slug,
                "node_id": node_id,
                "raw_output": "\n---\n".join(raws)[:_RAW_CAP],
            },
        )
    if samples >= STRICT_SAMPLES:
        proposals = majority_consensus(rounds, min_votes=2, total=samples)
    else:
        proposals = rounds[0]

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    rel = f"{PATCHES_DIR}/{node_id}-{ts}.json"
    seq = 0
    while fs.exists(rel):
        seq += 1
        rel = f"{PATCHES_DIR}/{node_id}-{ts}-{seq}.json"
    if summary:
        fs.write_text_atomic(f"{SUMMARIES_DIR}/{node_id}.md", summary + "\n")
    payload = {
        "schema_version": 1,
        "node": node_id,
        "base_state_hash": base_hash,
        "text_hash": text_hash,
        "created": datetime.now().isoformat(timespec="seconds"),
        "samples": samples,
        "chapter_summary": summary,
        "proposals": [p.to_dict() for p in proposals],
        "counts": {kind: sum(1 for p in proposals if p.kind == kind) for kind in (
            "entity_change", "new_entity", "knowledge_event", "hook_event", "timeline"
        )},
    }
    fs.write_text_atomic(rel, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return {
        "slug": slug,
        "node_id": node_id,
        "patch_file": rel,
        "proposals": len(proposals),
        "samples": samples,
        "summary": bool(summary),
        "body_sha256": text_hash,
    }


def submit_extract(runner: Any, root: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """提交抽取 job（kind=fiction_extract）→ {job_id}。"""
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    with _ACTIVE_LOCK:
        if slug in _ACTIVE:
            raise ExtractBusyError("该书已有正在执行的章后抽取任务，请稍后再试")
        _ACTIVE.add(slug)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return extract_chapter_now(root, slug, node_id)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(slug)

    return {"job_id": runner.submit(JOB_KIND, {"slug": slug, "node_id": node_id}, _run)}
