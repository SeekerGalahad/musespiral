"""POV 防火墙服务（Tier C 02 §五）。

确定性审计（GET /api/book/pov/audit，零 LLM 纯读第一遍）：对已保存正文逐
场景判定 A1–A5 / B1–B3 / C1 + 场景级 `MISSING_POV` / `SCENE_BAD_POV`，并
如实给出「本章账本覆盖 N 条事实」——B1–B3 的覆盖面取决于账本，账本靠
抽取-采纳闭环养出来，界面必须显示覆盖数而不是只给绿灯（02 §5.2）。

LLM 二遍（POST /api/book/pov/audit_llm，job `fiction_pov_audit`，计费）：
只审 A5 确认、A6、B4、C2、D；第一遍的确定性结果作为「已知事实」内联进
提示词；输出带行号与原句锚，**锚不上即丢**。审计只产批注，不改稿。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import yaml

from ...core.entities.knowledge import KnowledgeView
from ...core.entities.knowledge import Cursor
from ...core.fiction import pov as pov_core
from ...core.fiction.scenes import chapter_pov_default, scene_pov, scene_present
from ...core.tree import ops
from ...infra.ai import gateway
from ...infra.storage.tree_fs import BookFs
from ..book.store import BookNotFoundError, load_book, load_node
from .context_service import _read_ledger as read_ledger_rows
from .codex_service import load_cards

__all__ = [
    "JOB_KIND",
    "PovAuditError",
    "audit_node",
    "submit_pov_audit",
    "audit_llm_now",
]

JOB_KIND = "fiction_pov_audit"
TASK = "fiction_pov_audit"
DEFAULT_TEMPERATURE = 0.3
_RAW_CAP = 20_000

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[str] = set()


class PovAuditError(ValueError):
    """POV 审计请求不合法（表现层 400）。"""


def _names_map(cards: Any) -> dict[str, tuple[str, ...]]:
    """entity_id → (name, *aliases)（显式主语识别面）。"""
    return {c.id: (c.name, *c.aliases) for c in cards}


def _acquired_map(
    events: Any,
) -> dict[str, dict[str, tuple[int, int]]]:
    """fact_id → holder → 习得游标（learn/reveal 事件折叠；取最早）。"""
    out: dict[str, dict[str, tuple[int, int]]] = {}
    for ev in events:
        if ev.kind not in ("learn", "reveal") or not ev.holder:
            continue
        per = out.setdefault(ev.fact_id, {})
        cur = per.get(ev.holder)
        if cur is None or ev.at < cur:
            per[ev.holder] = ev.at
    return out


def audit_node(root: str | Path, slug: str, node_id: str) -> dict[str, Any]:
    """确定性 POV 审计（零 LLM 纯读；对已保存的正文）。

    返回 `{annotations, scenes, ledger_coverage}`：批注与编审批注同构
    （role=pov_auditor）；`scenes` 给每场的视角与未设防/违规旗标；
    `ledger_coverage` = 本章相关事实数（如实显示账本覆盖面）。
    """
    nv = load_node(root, slug, node_id)  # 先 404
    doc = load_book(root, slug).doc
    chapters = [m for m in ops.flatten(doc) if m.kind == "chapter"]
    chapter_idx = next((i for i, m in enumerate(chapters) if m.id == node_id), 0)
    meta = ops.find(doc, node_id)
    chapter_default = chapter_pov_default(meta) if meta else None
    cards = load_cards(root, slug)
    names = _names_map(cards)
    fs = BookFs(root, slug)
    facts, events = read_ledger_rows(fs)
    lines = nv.text.split("\n")
    annotations: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    coverage_ids: set[str] = set()
    for order, (sid, span) in enumerate(nv.scene_map.items()):
        cursor: Cursor = (chapter_idx, order)
        pov_id = scene_pov(span, chapter_default)
        present = scene_present(span)
        scene_info: dict[str, Any] = {"sid": sid, "ref": f"{node_id}/{sid}", "pov": pov_id, "present": list(present)}
        if pov_id is None:
            scenes.append({**scene_info, "flag": pov_core.MISSING_POV, "unprotected": True})
            annotations.append(
                {
                    "code": pov_core.MISSING_POV,
                    "severity": "warning",
                    "line": span.start_line,
                    "snippet": f"<!-- ms:scene {sid} … -->",
                    "comment": "本场景未设视角（未设防）：不做知识过滤，界面必须显示「未设防」",
                    "role": "pov_auditor",
                    "source": "deterministic",
                }
            )
            continue
        card = next((c for c in cards if c.id == pov_id), None)
        if card is None or not pov_core.pov_ok_of(card.extra, card.type):
            scenes.append({**scene_info, "flag": pov_core.SCENE_BAD_POV})
            annotations.append(
                {
                    "code": pov_core.SCENE_BAD_POV,
                    "severity": "error",
                    "line": span.start_line,
                    "snippet": f"<!-- ms:scene {sid} pov={pov_id} … -->",
                    "comment": f"视角 {pov_id} 不是可持视角的角色卡（须 type=character 且 pov_ok=true）",
                    "role": "pov_auditor",
                    "source": "deterministic",
                }
            )
            continue
        scenes.append({**scene_info, "flag": "ok", "unprotected": False})
        scene_text = "\n".join(lines[span.start_line : span.end_line - 1])
        view: KnowledgeView = _fold_at(facts, events, cursor)
        for fact_id, fact in view.facts.items():
            if fact.subject in present or fact.subject == pov_id:
                coverage_ids.add(fact_id)
        hits = pov_core.deterministic_audit(
            scene_text,
            pov=pov_id,
            present=present,
            names=names,
            cursor=cursor,
            view=view,
            acquired=_acquired_map(events),
            line_offset=span.start_line,
        )
        annotations.extend(h.to_dict() for h in hits)
    if not nv.scene_map and nv.text.strip():
        annotations.append(
            {
                "code": "MISSING_SCENE_FENCE",
                "severity": "warning",
                "line": 1,
                "snippet": lines[0][:40] if lines else "",
                "comment": "本章尚未标注闭合的场景围栏（<!-- ms:scene s01 pov=角色id --> … <!-- /ms:scene -->），视角防火墙未设防，无法执行越界检查",
                "role": "pov_auditor",
                "source": "deterministic",
            }
        )
    unprotected = (not nv.scene_map) or any(bool(s.get("unprotected")) for s in scenes)
    return {
        "slug": slug,
        "node_id": node_id,
        "unprotected": unprotected,
        "annotations": annotations,
        "scenes": scenes,
        "ledger_coverage": {
            "facts": len(coverage_ids),
            "hint": "账本靠章后抽取→采纳养出来；账本越完整，B1–B3 审计越有用",
        },
    }


def _fold_at(facts: Any, events: Any, cursor: Cursor) -> KnowledgeView:
    from ...core.entities.knowledge import fold as _fold

    return _fold(events, cursor, list(facts.values()))


# ---- LLM 二遍 ----


_PROMPT_TEMPLATE = """[任务]
对下面场景做视角（POV）审计的第二遍：只判定第一遍规则无法确定的问题——
A6（代词/零主语的内心句）、B4（对话信息无来源）、C2（词汇域越界）、
D（无归属台词的读者归属是否合理），以及对 A5 粗筛的确认/排除。
只输出一个 ```yaml 代码围栏，围栏内严格遵循[输出格式]。

[输出格式]
```yaml
findings:
  - code: A6|B4|C2|D|A5
    line: <行号，整数>
    snippet: "<该行原文的逐字片段>"
    comment: "<一句话判定理由>"
    severity: error|warning
```
没有发现就输出空列表 findings: []。

[场景正文（含行号）]
{scenes_text}

[第一遍确定性结果（已知事实，勿重复上报）]
{known}

[视角与在场]
{pov_info}
"""


def _scenes_text(nv: Any) -> str:
    lines = nv.text.split("\n")
    spans = sorted(nv.scene_map.values(), key=lambda s: s.start_line)
    blocks = []
    for span in spans:
        blocks.append(
            "\n".join(
                f"{i + 1}|{lines[i]}" for i in range(span.start_line, min(span.end_line, len(lines)))
            )
        )
    return "\n".join(blocks) if blocks else "(本章无场景围栏)"


def audit_llm_now(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """LLM 二遍（测试直调 / job body）：锚不上的发现即丢（02 §5.2）。"""
    nv = load_node(root, slug, node_id)
    first = audit_node(root, slug, node_id)
    lines = nv.text.split("\n")
    known_rows = [a for a in first["annotations"] if a.get("code") not in ("MISSING_POV", "SCENE_BAD_POV")]
    messages = [
        {
            "role": "user",
            "content": _PROMPT_TEMPLATE.format(
                scenes_text=_scenes_text(nv),
                known=yaml.safe_dump(known_rows, allow_unicode=True, sort_keys=False)
                if known_rows
                else "（无）",
                pov_info=yaml.safe_dump(first["scenes"], allow_unicode=True, sort_keys=False),
            ),
        }
    ]
    out = gateway.chat_policed(messages, task=TASK, temperature=DEFAULT_TEMPERATURE, cache=False, chat_fn=chat_fn)
    raw = str(out.get("text") or "")
    try:
        data = yaml.safe_load(_extract_fence(raw))
    except yaml.YAMLError as exc:
        raise PovAuditError(f"LLM 二遍输出不可解析: {exc}") from None
    findings = data.get("findings") if isinstance(data, dict) else None
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in findings or ():
        if not isinstance(row, dict):
            continue
        line_no = row.get("line")
        snippet = str(row.get("snippet") or "")
        if not isinstance(line_no, int) or not (1 <= line_no <= len(lines)):
            dropped += 1
            continue
        if not snippet or snippet not in lines[line_no - 1]:
            dropped += 1  # 锚不上即丢
            continue
        kept.append(
            {
                "code": str(row.get("code") or "D"),
                "severity": str(row.get("severity") or "warning"),
                "line": line_no,
                "snippet": snippet,
                "comment": str(row.get("comment") or ""),
                "role": "pov_auditor",
                "source": "llm",
            }
        )
    return {
        "slug": slug,
        "node_id": node_id,
        "annotations": kept,
        "dropped_unanchored": dropped,
        "first_pass": len(known_rows),
        "raw_output": raw[:_RAW_CAP] if dropped == len(findings or ()) and findings else "",
    }


def _extract_fence(text: str) -> str:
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


def submit_pov_audit(runner: Any, root: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    """提交 POV 审计 LLM 二遍 job（kind=fiction_pov_audit，计费）。"""
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    view = load_book(root, slug)  # BookNotFoundError 直接上抛（表现层 404）
    if ops.find(view.doc, node_id) is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    with _ACTIVE_LOCK:
        if slug in _ACTIVE:
            raise PovAuditError("该书已有正在执行的 POV 审计任务，请稍后再试")
        _ACTIVE.add(slug)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return audit_llm_now(root, slug, node_id)
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(slug)

    return {"job_id": runner.submit(JOB_KIND, {"slug": slug, "node_id": node_id}, _run)}
