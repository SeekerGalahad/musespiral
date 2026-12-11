"""章后状态抽取：提案 → 采纳（Tier C 02 §三，job `fiction_extract`）。

**裁决 ③：模型只产提案，采纳是作者动作**——模型侧没有任何写入 Codex /
知识账本 / 伏笔的通道：抽取 job 只写 `state/patches/`（提案）与
`state/summaries/`（章末摘要，只作记忆层）；采纳（`adopt_patch`）是唯一
真值路径，且采纳前重算 `base_state_hash` 与来源章节 `text_hash` 做**双陈旧
检查**，任一不符即判 `stale`，零覆盖（Novel Studio「第三章入账事件」的教训）。

采纳 = 单事务（02 §3.5）：① 复核 → ② 快照 → ③ 应用（卡字段+progression /
建卡 / 知识事件 / 伏笔事件 / 时间线）→ ④ 标记 applied → ⑤ 同一把书锁内
原子落盘 → ⑥ 先落盘后 `fiction.patch_applied`。任一步失败 → 已写文件按
快照回退（写回旧内容），已标记的中间版本标 `superseded`——**回滚不删行**。

并发（五问 Q5）：同书同时只允许一个 `fiction_extract`（409）；LLM 走
`chat_policed(task="fiction_extract", cache=False)`；严格模式
（`book.yaml::fiction.extraction_samples: 3`）采样 3 次取 ≥2 次一致。
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from ...core.entities import (
    CardField,
    EntityCard,
    Progression,
    fold_fields,
)
from ...core.entities.knowledge import Fact, KnowledgeEvent
from ...core.fiction.extraction import (
    ExtractionSnapshot,
    StateProposal,
    majority_consensus,
    validate_extraction,
)
from ...core.fiction.hooks import HookEvent
from ...core.fiction.scenes import scene_present
from ...core.tree import ops
from ...infra.ai import gateway
from ...infra.events import default_bus
from ...infra.storage.tree_fs import BookFs
from ..article_apply import body_sha256
from ..book.store import BookNotFoundError, _slug_lock, load_book, load_node, split_node_text
from . import hooks_service
from .codex_service import load_cards, mentions_for_node
from .context_service import KNOWLEDGE_FILE, _read_ledger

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
PATCHES_DIR = "state/patches"
SUMMARIES_DIR = "state/summaries"
TIMELINE_FILE = "state/timeline.jsonl"
KNOWLEDGE_PREFIX = "state/knowledge"
DEFAULT_SAMPLES = 1
STRICT_SAMPLES = 3
MAX_STAGED_PROPOSALS = 20  # B 档写入量上限（D3 裁决 §3.3 #2）：单次候选落盘条目数
_RAW_CAP = 20_000  # 失败留存的原始输出上限（jobs result 纪律：截断防撑爆）

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


class ExtractError(ValueError):
    """抽取请求不合法（表现层 400）。"""


class ExtractBusyError(RuntimeError):
    """同书已有抽取 job 在跑（表现层 409）。"""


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
    """宽容解析：取首个代码围栏体；无围栏时按原文整体尝试（与节拍服务同思路）。"""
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


# ---- 状态快照 ----


def read_ledger(fs: BookFs) -> tuple[dict[str, Fact], list[KnowledgeEvent]]:
    """state/knowledge.jsonl → (事实表, 事件表)（context_service 同一读法）。"""
    facts, events = _read_ledger(fs)
    return facts, events


def state_hash(root: str | Path, slug: str) -> str:
    """Codex + 知识 + 伏笔的状态哈希（`base_state_hash`）：任一卡片修订号、
    账本事件数、伏笔事件数变化 → 哈希变化（采纳前的双陈旧检查① 用）。"""
    fs = BookFs(root, slug)
    cards = {c.id: c.revision for c in load_cards(root, slug)}
    facts, events = read_ledger(fs)
    ledger = {"facts": sorted(facts), "events": len(events), "last": events[-1].id if events else ""}
    hooks = [
        {"id": r.id, "status": r.status, "events": len(r.events)} for r in hooks_service.load_hooks(root, slug)
    ]
    payload = json.dumps(
        {"cards": cards, "ledger": ledger, "hooks": hooks}, ensure_ascii=False, sort_keys=True
    )
    return "sha256:" + body_sha256(payload)[:24]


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
    """重开后再抽取的差量提示：本章已采纳的事实要点（防重复提案——02 §3.1）。"""
    notes = []
    for p in list_patches(root, slug, node_id=node_id, status="applied"):
        if p.kind == "knowledge_event":
            notes.append(str(p.payload.get("fact") or ""))
    return "；".join(notes[:20]) if notes else "（无）"


def _scene_ref(node_id: str, sid: str) -> str:
    return f"{node_id}/{sid}"


def _build_snapshot(root: str | Path, slug: str, node_id: str, cursor: tuple[int, int]) -> tuple[ExtractionSnapshot, str]:
    """抽取输入的确定性快照 + 当前状态哈希。"""
    fs = BookFs(root, slug)
    cards = load_cards(root, slug)
    nv = load_node(root, slug, node_id)
    present: set[str] = set()
    scene_refs: set[str] = set()
    for span in nv.scene_map.values():
        present.update(scene_present(span))
        scene_refs.add(_scene_ref(node_id, span.sid))
    mentions = set(mentions_for_node(root, slug, node_id))
    field_values = {c.id: fold_fields(c, cursor)[0] for c in cards}
    snapshot = ExtractionSnapshot(
        node=node_id,
        present=frozenset(present),
        mentioned=frozenset(mentions),
        entity_ids=frozenset(c.id for c in cards),
        scene_refs=frozenset(scene_refs),
        known_hooks=frozenset(r.id for r in hooks_service.load_hooks(root, slug)),
        field_values=field_values,
        current_values=field_values,
    )
    return snapshot, state_hash(root, slug)


# ---- 抽取（job body / 测试直调）----


def extract_chapter_now(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """同步抽取（测试直调 / job body 调用）。返回 job.result 形状。

    抛：BookNotFoundError · ExtractError（YAML 两次均不可解析 → JobFailure
    由 job 层转 failed 并保留原始输出）。
    """
    nv = load_node(root, slug, node_id)  # 先 404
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
    raw = ""
    raws: list[str] = []
    summary = ""
    for i in range(samples):
        temperature = 0.6 if i == 0 else 0.3  # 首轮之后降温（重试一次的纪律延伸到采样）
        out = _chat(messages, temperature=temperature, chat_fn=chat_fn)
        raw = str(out.get("text") or "")
        raws.append(raw)
        try:
            data = yaml.safe_load(_extract_yaml_block(raw))
        except yaml.YAMLError:
            continue  # 不可解析 → 下一次采样（严格模式）即重试
        if not isinstance(data, dict):
            continue
        if not summary:
            summary = str(data.get("chapter_summary") or "").strip()
        proposals, issues = validate_extraction(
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
        "body_sha256": text_hash,  # 供调用方对拍「正文文件 sha 不变」
    }


def submit_extract(runner: Any, root: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """提交抽取 job（kind=fiction_extract）→ {job_id}。

    提交期校验：书 / 章节点存在、节点为章（终检在 body）；**同书同时只允许
    一个 fiction_extract**（02 §0.2 Q5）→ ExtractBusyError（表现层 409）。
    finalize 第④步经 lifecycle 的 enqueue 注入调用本函数。
    """
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    view = load_book(root, slug)  # BookNotFoundError 直接上抛（表现层 404）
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


# ---- MCP 候选写入（D3 裁决 2026-12-06 §3.1 A/B 档）----


def propose_patches(
    root: str | Path,
    slug: str,
    node_id: str,
    raw: dict[str, Any],
    *,
    origin: str = "mcp:unknown",
    dry_run: bool = False,
) -> dict[str, Any]:
    """外部（MCP A/B 档）候选提案落 `state/patches/` 的唯一落点。

    与章后抽取是**同一目录、同一 `StateProposal` 状态机、同一确定性校验**
    （`validate_extraction`：quote 必须逐字锚定本章正文 / `at` 场景存在 /
    实体在本章在场或命中——任一条不符即**整批拒绝、零落盘**并回问题码）。
    只写候选区，绝不触碰真值（Codex / 知识账本 / 伏笔 / 时间线 / 正文）——
    采纳仍是作者在 Studio 的动作，`adopt_patch` 是唯一真值路径（D3）。

    `origin` 审计标记既写进提案文件头（`origin`）也写进每条提案记录
    （`created_by`，读回经 `StateProposal.from_dict` 保留）。`dry_run=True`
    只校验不落盘（`written=False`）。单次条目数上限 `MAX_STAGED_PROPOSALS`。
    """
    nv = load_node(root, slug, node_id)  # 先 404
    if nv.meta.kind != "chapter":
        raise ExtractError("只有章节点可以提交状态提案")
    chapters = [m for m in ops.flatten(load_book(root, slug).doc) if m.kind == "chapter"]
    chapter_idx = next((i for i, m in enumerate(chapters) if m.id == node_id), 0)
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        snapshot, base_hash = _build_snapshot(root, slug, node_id, (chapter_idx, 0))
        proposals, issues = validate_extraction(
            raw,
            nv.text,
            snapshot,
            base_state_hash=base_hash,
            text_hash=nv.sha256,
            created_by=origin,
        )
        counts = {
            kind: sum(1 for p in proposals if p.kind == kind)
            for kind in ("entity_change", "new_entity", "knowledge_event", "hook_event", "timeline")
        }
        if not proposals:
            return {
                "ok": False,
                "written": False,
                "origin": origin,
                "issues": issues,
                "counts": counts,
            }
        if len(proposals) > MAX_STAGED_PROPOSALS:
            raise ExtractError(
                f"单次候选提案最多 {MAX_STAGED_PROPOSALS} 条（收到 {len(proposals)} 条）"
            )
        rows: list[dict[str, Any]] = []
        for p in proposals:
            row = p.to_dict()
            row["origin"] = origin  # 审计标记（读回时经 created_by 保留）
            rows.append(row)
        if dry_run:
            return {
                "ok": True,
                "written": False,
                "dry_run": True,
                "origin": origin,
                "proposals": [
                    {"id": r["id"], "kind": r["kind"], "status": r["status"]} for r in rows
                ],
                "issues": issues,
                "counts": counts,
            }
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        rel = f"{PATCHES_DIR}/{node_id}-{ts}.json"
        seq = 0
        while fs.exists(rel):
            seq += 1
            rel = f"{PATCHES_DIR}/{node_id}-{ts}-{seq}.json"
        payload = {
            "schema_version": 1,
            "node": node_id,
            "base_state_hash": base_hash,
            "text_hash": nv.sha256,
            "created": datetime.now().isoformat(timespec="seconds"),
            "samples": 0,
            "chapter_summary": "",
            "origin": origin,
            "channel": "mcp",
            "proposals": rows,
            "counts": counts,
        }
        fs.write_text_atomic(rel, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return {
        "ok": True,
        "written": True,
        "patch_file": rel,
        "origin": origin,
        "proposals": [
            {"id": r["id"], "kind": r["kind"], "status": r["status"]} for r in rows
        ],
        "issues": issues,
        "counts": counts,
    }


# ---- 提案读面 ----


def list_patches(
    root: str | Path,
    slug: str,
    *,
    node_id: str | None = None,
    status: str | None = None,
) -> list[StateProposal]:
    """提案清单（跨提案文件平铺；按 node / status 过滤，文件名旧→新、文件内按 id）。"""
    fs = BookFs(root, slug)
    out: list[StateProposal] = []
    for path in fs.list_dir(PATCHES_DIR):
        if not path.name.endswith(".json"):
            continue
        try:
            data = json.loads(fs.read_text(f"{PATCHES_DIR}/{path.name}"))
        except (json.JSONDecodeError, FileNotFoundError):
            continue
        if not isinstance(data, dict):
            continue
        for row in data.get("proposals") or ():
            if not isinstance(row, dict):
                continue
            try:
                p = StateProposal.from_dict(row)
            except (TypeError, ValueError):
                continue
            if node_id is not None and p.node != node_id:
                continue
            if status is not None and p.status != status:
                continue
            out.append(p)
    out.sort(key=lambda p: (p.node, p.id))
    return out


def enrich_proposals(
    root: str | Path,
    slug: str,
    proposals: list[StateProposal],
    *,
    node_id: str | None = None,
) -> list[dict[str, Any]]:
    """提案读面增强（纯读）：每条追加 `line_no` / `diff` / `stale_reason`。

    `diff` 用 `build_proposal_diff` 现算对照预览；`line_no` 以来源 `start`
    偏移定位，失效时退回到正文里 `quote` 的首次出现；`stale_reason` 仅在
    `status == "pending"` 时实时预判（正文哈希变 → `text_changed`；状态哈希
    变 → `state_changed`），**只读不写盘**（不改分批的陈旧检查契约）。
    """
    from ...core.fiction.surfacing import build_proposal_diff, char_offset_to_line_no

    cards = {c.id: c for c in load_cards(root, slug)}
    want_state = any(p.status == "pending" for p in proposals)
    cur_state_hash = state_hash(root, slug) if want_state else ""
    node_texts: dict[str, str] = {}
    node_hashes: dict[str, str] = {}

    def _node(nid: str) -> tuple[str, str]:
        if nid not in node_texts:
            try:
                nv = load_node(root, slug, nid)
                node_texts[nid] = nv.text
                node_hashes[nid] = nv.sha256
            except BookNotFoundError:
                node_texts[nid] = ""
                node_hashes[nid] = ""
        return node_texts[nid], node_hashes[nid]

    def _line_no(text: str, p: StateProposal) -> int | None:
        line = char_offset_to_line_no(text, p.source.start)
        if line is not None:
            return line
        idx = text.find(p.source.quote) if p.source.quote else -1
        return char_offset_to_line_no(text, idx) if idx >= 0 else None

    def _stale(p: StateProposal) -> str | None:
        if p.status != "pending":
            return None
        text = node_texts.get(p.node, "")
        if p.source.text_hash and node_hashes.get(p.node, "") != p.source.text_hash:
            return "text_changed"
        if p.base_state_hash and p.base_state_hash != cur_state_hash:
            return "state_changed"
        return None

    out: list[dict[str, Any]] = []
    for p in proposals:
        text, _hash = _node(p.node) if p.node else ("", "")
        row = p.to_dict()
        row["line_no"] = _line_no(text, p)
        row["diff"] = build_proposal_diff(p, cards=cards, cursor=p.cursor)
        row["stale_reason"] = _stale(p)
        out.append(row)
    return out


def _patch_file_of(fs: BookFs, proposal_id: str) -> tuple[str, StateProposal] | None:
    for path in fs.list_dir(PATCHES_DIR):
        if not path.name.endswith(".json"):
            continue
        rel = f"{PATCHES_DIR}/{path.name}"
        try:
            data = json.loads(fs.read_text(rel))
        except (json.JSONDecodeError, FileNotFoundError):
            continue
        for row in data.get("proposals") or ():
            if isinstance(row, dict) and str(row.get("id")) == proposal_id:
                return rel, StateProposal.from_dict(row)
    return None


def _rewrite_proposal(fs: BookFs, rel: str, updated: StateProposal) -> None:
    data = json.loads(fs.read_text(rel))
    rows = data.get("proposals") or []
    for i, row in enumerate(rows):
        if isinstance(row, dict) and str(row.get("id")) == updated.id:
            rows[i] = updated.to_dict()
            break
    data["proposals"] = rows
    fs.write_text_atomic(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


# ---- 采纳 / 丢弃 ----


def discard_patch(root: str | Path, slug: str, ids: list[str]) -> dict[str, Any]:
    """丢弃提案条目：只改提案状态（pending → rejected），不动任何设定。"""
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        rejected: list[str] = []
        missing: list[str] = []
        for pid in ids:
            got = _patch_file_of(fs, pid)
            if got is None:
                missing.append(pid)
                continue
            rel, p = got
            if p.status != "pending":
                missing.append(pid)
                continue
            _rewrite_proposal(fs, rel, StateProposal(**{**p.__dict__, "status": "rejected"}))
            rejected.append(pid)
    return {"ok": not missing, "rejected": rejected, "skipped": missing}


def adopt_patch(
    root: str | Path,
    slug: str,
    ids: list[str],
    *,
    after_each: Callable[[StateProposal], None] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """采纳提案条目（单事务，02 §3.5）：双陈旧检查 → 快照 → 应用 → 标记。

    - 双陈旧：重算 `state_hash` 对照 `base_state_hash`；重算来源章节正文
      `body_sha256` 对照 `source.text_hash`——任一不符 → **整批标 stale**，
      零覆盖，请作者重跑抽取。
    - 单事务：全部写入在同一把书锁内完成；`after_each`（测试注入的探针）
      抛异常 → 已写文件按内存副本回退（写回旧内容，逐字节一致），已标记
      applied 的条目改标 `superseded`——**回滚不删行**。
    """
    applied_ids: list[str] = []
    stale_ids: list[str] = []
    usable: list[tuple[str, StateProposal]] = []
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        located: list[tuple[str, StateProposal]] = []
        missing: list[str] = []
        for pid in ids:
            got = _patch_file_of(fs, pid)
            if got is None:
                missing.append(pid)
                continue
            located.append(got)
        pending = [(rel, p) for rel, p in located if p.status == "pending"]
        # ① 复核：双陈旧检查（任一不符 → 该条标 stale；全部失效即整批零覆盖）
        state_now = state_hash(root, slug)
        for rel, p in pending:
            text_ok = True
            if p.source.text_hash and p.node:
                try:
                    body = split_node_text(fs.read_text(f"nodes/{p.node}.md"))[1]
                    text_ok = body_sha256(body) == p.source.text_hash
                except (FileNotFoundError, ValueError):
                    text_ok = False
            state_ok = (not p.base_state_hash) or p.base_state_hash == state_now
            if state_ok and text_ok:
                usable.append((rel, p))
            else:
                marked = StateProposal(**{**p.__dict__, "status": "stale"})
                _rewrite_proposal(fs, rel, marked)
                stale_ids.append(p.id)
        if not usable:
            return {
                "ok": not missing,
                "adopted": [],
                "stale": stale_ids,
                "skipped": missing,
            }
        # ②③④⑤ 单事务：内存副本先行（逐字节回退），应用 → 标记
        undo: list[tuple[str, str | None]] = []  # (rel, 旧文本)；None = 原先不存在
        try:
            for rel, p in usable:
                undo.extend(_capture_undo(fs, p))
                _apply_one(fs, root, slug, p)
                applied_ids.append(p.id)
                marked = StateProposal(
                    **{
                        **p.__dict__,
                        "status": "applied",
                        "applied_at": now or datetime.now().isoformat(timespec="seconds"),
                    }
                )
                _rewrite_proposal(fs, rel, marked)
                if after_each is not None:
                    after_each(marked)
        except Exception:
            for snap_rel, old_text in reversed(undo):
                if old_text is None:
                    fs.remove_file(snap_rel)
                else:
                    fs.write_text_atomic(snap_rel, old_text)
            for rel, p in usable:
                if p.id in applied_ids:
                    _rewrite_proposal(
                        fs, rel, StateProposal(**{**p.__dict__, "status": "superseded"})
                    )
            raise
        node = usable[0][1].node
    # ⑥ 广播（先落盘后发布；通知失败绝不阻断采纳结果）
    try:
        default_bus().publish(
            "fiction.patch_applied", {"slug": slug, "node": node, "ids": applied_ids}
        )
    except Exception:  # noqa: BLE001
        pass
    return {"ok": not missing, "adopted": applied_ids, "stale": stale_ids, "skipped": missing}


# ---- 事务的落盘原语 ----


def _capture_undo(fs: BookFs, p: StateProposal) -> list[tuple[str, str | None]]:
    """③ 前置：记录该提案将触碰的真值文件旧内容（内存副本，逐字节回退）。"""
    from .codex_service import _card_path, _find

    undo: list[tuple[str, str | None]] = []
    rels = list(_targets_of(p))
    if p.kind == "entity_change":
        card = _find(fs, str(p.payload.get("entity") or ""))
        if card is not None:
            rels.append(_card_path(card.type, card.id))
        else:
            raise BookNotFoundError(f"实体卡不存在: {p.payload.get('entity')!r}")
    if p.kind == "new_entity":
        entity_id = _new_entity_id(p)
        rels.append(f"codex/{p.payload.get('type')}/{entity_id}.md")
    for rel in rels:
        try:
            undo.append((rel, fs.read_text(rel)))
        except FileNotFoundError:
            undo.append((rel, None))
    return undo


def _new_entity_id(p: StateProposal) -> str:
    from ..article_apply import body_sha256 as _sha

    proposed = str(p.payload.get("id") or "").strip()
    from ...core.entities import ENTITY_ID_RE

    if proposed and ENTITY_ID_RE.fullmatch(proposed):
        return proposed
    return "ent_" + _sha(str(p.payload.get("name") or p.id))[:8]


def _apply_one(fs: BookFs, root: str | Path, slug: str, p: StateProposal) -> None:
    """③ 应用一条提案（调用方持书锁；卡快照池入池在此完成——02 §3.5②）。"""
    from .codex_service import _find

    if p.kind == "entity_change":
        card = _find(fs, str(p.payload.get("entity") or ""))
        if card is None:
            raise BookNotFoundError(f"实体卡不存在: {p.payload.get('entity')!r}")
        # ② 快照由 save_card 内部的「写前入池」完成（单一权威，不重复入池）
        fields = dict(card.fields)
        fid = str(p.payload.get("field") or "")
        if fid not in fields:
            fields[fid] = CardField(type="text", ai="always", value="")
        progression = Progression(
            at=f"{p.cursor[0]}/{p.cursor[1]}",
            scene=p.source.scene,
            field=fid,
            mode=str(p.payload.get("mode") or "addition"),
            value=str(p.payload.get("value") or ""),
        )
        new_card = EntityCard(
            **{
                **card.__dict__,
                "fields": fields,
                "progressions": card.progressions + (progression,),
            }
        )
        _write_card(root, slug, new_card)
    elif p.kind == "new_entity":
        entity_id = _new_entity_id(p)
        identity = str(p.payload.get("identity") or "")
        card = EntityCard(
            id=entity_id,
            type=str(p.payload.get("type") or "other"),
            name=str(p.payload.get("name") or entity_id),
            aliases=tuple(str(a) for a in p.payload.get("aliases") or ()),
            include="detect",  # 02 §3.5③：抽取新建卡默认 detect
            fields={"identity": CardField(type="line", ai="always", value=identity)}
            if identity
            else {},
        )
        _write_card(root, slug, card)
    elif p.kind == "knowledge_event":
        _apply_knowledge_event(fs, p)
    elif p.kind == "hook_event":
        _apply_hook_event(root, slug, fs, p)
    else:
        row = {
            "node": p.node,
            "at": [p.cursor[0], p.cursor[1]],
            "scene_ref": p.source.scene,
            "story_time": str(p.payload.get("story_time") or ""),
            "patch": p.id,
        }
        path = fs.resolve(TIMELINE_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _write_card(root: str | Path, slug: str, card: EntityCard) -> None:
    """卡写入走 codex_service.save_card（乐观锁 + 池快照 + 索引刷新的同一权威）。"""
    from ..article_apply import ConflictError
    from .codex_service import _find, save_card

    current = _find(BookFs(root, slug), card.id)
    try:
        save_card(root, slug, card, base_revision=current.revision if current else None)
    except ConflictError as exc:  # pragma: no cover — 事务内持锁，正常不触发
        raise ExtractError(f"采纳冲突：{exc}") from None


def _apply_knowledge_event(fs: BookFs, p: StateProposal) -> None:
    """知识事件入账：新事实声明行（scope/holder 按持有人推导）+ 事件行。"""
    kind = str(p.payload.get("kind") or "learn")
    fact_text = str(p.payload.get("fact") or "")
    subject = str(p.payload.get("subject") or "")
    holders = [str(h) for h in p.payload.get("holders") or ()]
    holders = holders or [""]
    facts, _events = read_ledger(fs)
    rows: list[dict[str, Any]] = []
    for holder in holders:
        base = "f_" + body_sha256(f"{subject}|{fact_text}")[:10]
        fact_id = f"{base}_{holder}" if holder else base
        if fact_id not in facts:
            rows.append(
                {
                    "kind": "fact",
                    "fact": {
                        "id": fact_id,
                        "subject": subject,
                        "predicate": "",
                        "value": fact_text,
                        "scope": "character" if holder else "canon",
                        **({"holder": holder} if holder else {}),
                        "effective_from": [p.cursor[0], p.cursor[1]],
                    },
                }
            )
        rows.append(
            {
                "id": f"{p.id}_{holder}" if holder else p.id,
                "kind": kind,
                "fact_id": fact_id,
                "holder": holder or None,
                "at": [p.cursor[0], p.cursor[1]],
                "scene_ref": p.source.scene,
                "quote": p.source.quote,
                "text_hash": p.source.text_hash,
                "created_by": "llm",
            }
        )
    path = fs.resolve(KNOWLEDGE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _apply_hook_event(root: str | Path, slug: str, fs: BookFs, p: StateProposal) -> None:
    """伏笔事件落点：新伏笔建宿主记录（plant）；既有伏笔追加事件
    （payoff → 宿主态置 resolved，02 §3.5「宿主态由事件推导」）。"""
    event = HookEvent(
        action=str(p.payload.get("action") or "advance"),
        cursor=p.cursor,
        scene=p.source.scene,
        quote=p.source.quote,
        by="llm",
        patch=p.id,
    )
    if p.payload.get("new"):
        existing = hooks_service.load_hooks(root, slug)
        record = hooks_service.hook_from_data(
            {
                "id": hooks_service.next_hook_id(existing),
                "title": str(p.payload.get("title") or "未命名伏笔"),
                "summary": str(p.payload.get("summary") or p.source.quote),
                "priority": int(p.payload.get("priority") or 2),
                "status": "open",
                "planted": {"cursor": f"{p.cursor[0]}/{p.cursor[1]}", "scene": p.source.scene},
                "linked_entities": list(p.payload.get("linked_entities") or ()),
                "events": [event.to_dict()],
            }
        )
        rows = [r.to_dict() for r in existing]
        rows.append(record.to_dict())
        fs.write_text_atomic(
            hooks_service.HOOKS_FILE,
            json.dumps({"schema_version": 1, "hooks": rows}, ensure_ascii=False, indent=1) + "\n",
        )
    else:
        hooks_service.append_event(root, slug, str(p.payload.get("hook") or ""), event)


def _targets_of(p: StateProposal) -> list[str]:
    """该提案会触碰的真值文件（书内相对路径；卡路径由 _capture_undo 解析）。"""
    if p.kind == "knowledge_event":
        return [KNOWLEDGE_FILE]
    if p.kind == "hook_event":
        return [hooks_service.HOOKS_FILE]
    if p.kind == "timeline":
        return [TIMELINE_FILE]
    return []


# ---- 重开联动与影响分析读函数 ----


def reopen_mark_stale(root: str | Path, slug: str, node_id: str) -> list[str]:
    """重开联动：来源为本章的 pending 提案标 `stale` 待复核（02 §3.4 流转）。

    已 applied / rejected / stale 的条目不动——重开不撤销已采纳的设定，
    影响清单由 reopen_impact 呈现给作者。"""
    touched: list[str] = []
    with _slug_lock(slug):
        fs = BookFs(root, slug)
        for path in fs.list_dir(PATCHES_DIR):
            if not path.name.endswith(".json"):
                continue
            rel = f"{PATCHES_DIR}/{path.name}"
            try:
                data = json.loads(fs.read_text(rel))
            except (json.JSONDecodeError, FileNotFoundError):
                continue
            changed = False
            for i, row in enumerate(data.get("proposals") or ()):
                if (
                    isinstance(row, dict)
                    and str(row.get("node")) == node_id
                    and str(row.get("status")) == "pending"
                ):
                    row["status"] = "stale"
                    (data["proposals"])[i] = row
                    touched.append(str(row.get("id")))
                    changed = True
            if changed:
                fs.write_text_atomic(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return touched


def impact_patches(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：由本章产生的提案（按状态分组）。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in list_patches(root, slug, node_id=node_id):
        groups.setdefault(p.status, []).append(
            {"id": p.id, "kind": p.kind, "quote": p.source.quote[:60]}
        )
    return {"patches": {k: v for k, v in sorted(groups.items())}}


def impact_knowledge(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：本章登记过的知识事件（谁在本章知道了什么）。"""
    _facts, events = read_ledger(BookFs(root, slug))
    rows = [
        {
            "id": e.id,
            "kind": e.kind,
            "fact_id": e.fact_id,
            "holder": e.holder,
            "scene_ref": e.scene_ref,
        }
        for e in events
        if e.scene_ref.split("/")[0] == node_id
    ]
    return {"knowledge_events": rows}


def impact_timeline(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """重开影响分析：本章登记过的故事内时间点。"""
    fs = BookFs(root, slug)
    rows: list[dict[str, Any]] = []
    try:
        raw = fs.read_text(TIMELINE_FILE)
    except FileNotFoundError:
        raw = ""
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and str(row.get("node")) == node_id:
            rows.append(row)
    return {"timeline": rows}
