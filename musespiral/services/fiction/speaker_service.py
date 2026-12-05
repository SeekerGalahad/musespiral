"""台词归属：确定性基线 + LLM 兜底（Tier C C5，job `fiction_speaker`）。

TierC-03 §4.2 四层：① 切分（`core/fiction/speaker.split_lines`）② 基线归属
（`attribute_baselines`）——两层零 LLM；③ 只把 `unknown` 与低置信行按场批量送
`chat_policed(task="fiction_speaker", cache=False)`，要求严格 JSON
`{line_id, speaker, confidence, evidence}`，说话人必须在 Codex 别名表内否则回落
`unknown`，`evidence` 必须是本场正文子串否则丢弃；④ 人工指认写回
`script.jsonl`（`speaker_source: human`）——**重跑时人工指认的行永不被覆盖**。

裁决 ③-5：中文语料里约 70% 的台词无显式线索——规则只覆盖三成，LLM 是主力。
调用前把待处理行数显现在界面上（本服务的 `pending` 计数经接口返回）。

产物真值 = `derive/audiobook/script.jsonl`（含人工指认）+ `cast.json`（音色表）。
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Sequence

from ...core.fiction.scenes import scene_present
from ...core.fiction.speaker import (
    HIGH,
    KIND_DIALOGUE,
    LOW,
    SOURCE_HUMAN,
    SOURCE_UNKNOWN,
    attribute_baselines,
    split_lines,
)
from ...infra.ai import gateway
from ...infra.storage.tree_fs import BookFs
from ..book.store import BookNotFoundError, load_book, load_node
from . import derive_gate

__all__ = [
    "JOB_KIND",
    "TASK",
    "DEFAULT_NARRATOR",
    "SpeakerError",
    "build_script",
    "cast_rel",
    "load_cast",
    "load_script",
    "save_cast",
    "save_lines",
    "script_rel",
    "submit_speakers",
]

JOB_KIND = "fiction_speaker"
TASK = "fiction_speaker"
DERIVE_DIR = "derive"
AUDIOBOOK_DIR = f"{DERIVE_DIR}/audiobook"
SCRIPT_FILE = f"{AUDIOBOOK_DIR}/script.jsonl"
CAST_FILE = f"{AUDIOBOOK_DIR}/cast.json"
DEFAULT_NARRATOR = "narrator"
_RAW_CAP = 20_000


class SpeakerError(ValueError):
    """台词归属请求不合法（表现层 400）。"""


def script_rel() -> str:
    return SCRIPT_FILE


def cast_rel() -> str:
    return CAST_FILE


# ---- 脚本读写 ----


def _present_by_para(nv: Any) -> dict[int, tuple[str, ...]]:
    """段落下标 → 该段所在场景的在场实体（场景围栏 present）。"""
    out: dict[int, tuple[str, ...]] = {}
    n_lines = len((nv.text or "").split("\n"))
    for para in range(max(1, n_lines)):
        line_no = para + 1
        for span in nv.scene_map.values():
            if span.start_line <= line_no <= span.end_line:
                out[para] = tuple(scene_present(span))
                break
    return out


def _alias_names(root: str | Any, slug: str) -> tuple[dict[str, tuple[str, ...]], dict[str, str], dict[str, int], frozenset[str]]:
    """Codex 卡 → (entity→具名清单, entity→gender, entity→importance, 合法 speaker 集)。"""
    from .codex_service import load_cards

    names: dict[str, tuple[str, ...]] = {}
    gender: dict[str, str] = {}
    importance: dict[str, int] = {}
    ids: set[str] = set()
    for card in load_cards(root, slug):
        if getattr(card, "type", "") != "character":
            continue
        alts = tuple(a for a in (card.name, *card.aliases) if a)
        names[card.id] = alts
        extra = card.extra if isinstance(card.extra, Mapping) else {}
        g = str(extra.get("gender") or "")
        if g:
            gender[card.id] = g
        importance[card.id] = int(getattr(card, "importance", 3) or 3)
        ids.add(card.id)
    return names, gender, importance, frozenset(ids)


def build_script(root: str | Any, slug: str, node_id: str) -> dict[str, Any]:
    """确定性归属（① + ②）→ `script.jsonl`（保留既有 `speaker_source: human` 行）。

    返回 `{slug, node_id, lines, dialogue, pending, llm_ready}`。
    """
    nv = load_node(root, slug, node_id)
    if nv.meta.kind != "chapter":
        raise SpeakerError("只有章节点可以做台词归属")
    text = nv.text
    names, gender, importance, _ids = _alias_names(root, slug)
    present_by_para = _present_by_para(nv)
    lines = split_lines(text)
    attrs = attribute_baselines(
        lines,
        text,
        alias_names=names,
        gender_of=gender,
        importance=importance,
        present_by_para=present_by_para,
    )
    attr_by_id = {a.line_id: a for a in attrs}
    fs = BookFs(root, slug)
    existing = load_script(root, slug)
    existing_human = _existing_human(fs)
    rows: list[dict[str, Any]] = []
    for line in lines:
        a = attr_by_id[line.line_id]
        speaker, source, confidence = a.speaker, a.speaker_source, a.confidence
        human = existing_human.get(line.text)
        if human is not None:
            speaker, source, confidence = human, SOURCE_HUMAN, HIGH
        rows.append(
            {
                "node": node_id,
                "line_id": line.line_id,
                "kind": line.kind,
                "text": line.text,
                "para": line.para,
                "offsets": list(line.offsets),
                "speaker": speaker,
                "speaker_source": source,
                "confidence": confidence,
            }
        )
    # 合并进书级 script.jsonl：替换本章旧行，保留其余章（其他章的人工指认不动）
    merged = [r for r in existing if str(r.get("node") or "") != node_id] + rows
    fs.write_text_atomic(SCRIPT_FILE, _dump_jsonl(merged))
    dialogue = [r for r in rows if r["kind"] == KIND_DIALOGUE]
    pending = [
        r for r in dialogue if r["speaker_source"] == SOURCE_UNKNOWN or r["confidence"] == LOW
    ]
    return {
        "slug": slug,
        "node_id": node_id,
        "lines": len(rows),
        "dialogue": len(dialogue),
        "pending": len(pending),
        "body_sha256": nv.sha256,
    }


def _existing_human(fs: BookFs) -> dict[str, str]:
    """既有 `speaker_source: human` 行 → {文本: speaker}（人工指认永不被覆盖）。"""
    out: dict[str, str] = {}
    try:
        raw = fs.read_text(SCRIPT_FILE)
    except FileNotFoundError:
        return out
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("speaker_source") == SOURCE_HUMAN:
            out[str(row.get("text") or "")] = str(row.get("speaker") or "")
    return out


def load_script(root: str | Any, slug: str) -> list[dict[str, Any]]:
    fs = BookFs(root, slug)
    rows: list[dict[str, Any]] = []
    try:
        raw = fs.read_text(SCRIPT_FILE)
    except FileNotFoundError:
        return rows
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _dump_jsonl(rows: Sequence[Mapping[str, Any]]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


# ---- LLM 第③层 ----


_PROMPT_TEMPLATE = """[任务]
下面是小说一章里**尚未确定说话人**的台词行。请为每一行判定说话人，只输出一个
JSON 数组（不要输出数组以外的任何文字）。

[可选说话人（实体 id）]
{speakers}

[待判定行]
{lines}

[输出格式]
[{{"line_id": "<行 id>", "speaker": "<实体 id 或 narrator>", "confidence": "high|low", "evidence": "<本章正文里支持该判定的逐字原句>"}}]

[硬性规则]
1. speaker 必须是[可选说话人]里的实体 id，或 narrator（旁白）；否则该行按未定处理。
2. evidence 必须是本章正文的逐字子串；锚不上该条判定作废。
3. 只对给出的行作答，不要新增行。
"""


def _chat(messages: list[dict[str, str]], *, chat_fn: Any) -> dict[str, Any]:
    return gateway.chat_policed(
        messages, task=TASK, temperature=0.2, cache=False, chat_fn=chat_fn
    )


def _json_array(text: str) -> list[Any]:
    raw = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("["), raw.rfind("]")
        if start == -1 or end == -1:
            return []
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return []
    return data if isinstance(data, list) else []


def resolve_speakers_now(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    chat_fn: Any = None,
) -> dict[str, Any]:
    """同步归属（测试直调 / job body）：确定性先行，LLM 只补待定行。

    返回 `{slug, node_id, total, pending, resolved, llm_calls}`。全部行确定性
    解析完（pending=0）→ **不发起 LLM**（`llm_calls=0`，验收 #10）。
    """
    summary = build_script(root, slug, node_id)
    fs = BookFs(root, slug)
    rows = load_script(root, slug)
    node_dialogue = [
        r for r in rows if str(r.get("node") or "") == node_id and r["kind"] == KIND_DIALOGUE
    ]
    pending = [
        r for r in node_dialogue
        if r["speaker_source"] == SOURCE_UNKNOWN or r["confidence"] == LOW
    ]
    if not pending:
        return {
            "slug": slug,
            "node_id": node_id,
            "total": len(rows),
            "pending": 0,
            "resolved": 0,
            "llm_calls": 0,
        }
    nv = load_node(root, slug, node_id)
    text = nv.text
    names, _gender, _imp, _ids = _alias_names(root, slug)
    speakers = sorted(set(names)) + [DEFAULT_NARRATOR]
    prompt = _PROMPT_TEMPLATE.format(
        speakers="、".join(speakers) or "（无）",
        lines="\n".join(f"- {r['line_id']}: {r['text']}" for r in pending),
    )
    out = _chat([{"role": "user", "content": prompt}], chat_fn=chat_fn)
    raw = str(out.get("text") or "")
    decided = _json_array(raw)
    by_id = {r["line_id"]: r for r in node_dialogue}
    resolved = 0
    for item in decided:
        if not isinstance(item, Mapping):
            continue
        lid = str(item.get("line_id") or "")
        row = by_id.get(lid)
        if row is None:
            continue
        if row.get("speaker_source") == SOURCE_HUMAN:
            continue  # 人工指认的行永不被 LLM 覆盖
        evidence = str(item.get("evidence") or "")
        speaker = str(item.get("speaker") or "")
        confidence = str(item.get("confidence") or LOW)
        # evidence 必须是本章正文子串，锚不上该条丢弃
        if evidence and evidence not in text:
            continue
        if speaker not in names and speaker != DEFAULT_NARRATOR:
            continue  # 别名表外 → 该行保持未定
        row["speaker"] = speaker if speaker != DEFAULT_NARRATOR else ""
        row["speaker_source"] = "llm"
        row["confidence"] = confidence if confidence in (HIGH, LOW) else LOW
        row["evidence"] = evidence
        resolved += 1
    fs.write_text_atomic(SCRIPT_FILE, _dump_jsonl(rows))
    return {
        "slug": slug,
        "node_id": node_id,
        "total": len(rows),
        "pending": len(pending),
        "resolved": resolved,
        "llm_calls": 1,
        "body_sha256": summary["body_sha256"],
    }


# ---- 人工指认（第④层）----


def save_lines(root: str | Any, slug: str, assignments: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """人工指认写回（`speaker_source: human`）——重跑永不被覆盖。"""
    fs = BookFs(root, slug)
    rows = load_script(root, slug)
    by_id = {r["line_id"]: r for r in rows}
    names, _g, _i, _ids = _alias_names(root, slug)
    updated: list[str] = []
    rejected: list[str] = []
    for item in assignments:
        if not isinstance(item, Mapping):
            continue
        lid = str(item.get("line_id") or "")
        speaker = str(item.get("speaker") or "")
        row = by_id.get(lid)
        if row is None:
            rejected.append(lid)
            continue
        if speaker and speaker != DEFAULT_NARRATOR and speaker not in names:
            raise SpeakerError(f"speaker 不在别名表内: {speaker!r}")
        row["speaker"] = "" if speaker == DEFAULT_NARRATOR else speaker
        row["speaker_source"] = SOURCE_HUMAN
        row["confidence"] = HIGH
        updated.append(lid)
    fs.write_text_atomic(SCRIPT_FILE, _dump_jsonl(rows))
    return {"ok": not rejected, "updated": updated, "rejected": rejected}


# ---- 音色表 ----


def load_cast(root: str | Any, slug: str) -> dict[str, Any]:
    fs = BookFs(root, slug)
    try:
        data = json.loads(fs.read_text(CAST_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cast(root: str | Any, slug: str, cast: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(cast, Mapping):
        raise SpeakerError("cast 必须是映射")
    fs = BookFs(root, slug)
    payload = dict(cast)
    payload.setdefault("defaults", {"line_gap_s": 0.4, "para_gap_s": 1.2, "chapter_gap_s": 2.0})
    fs.write_text_atomic(CAST_FILE, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return {"ok": True, "slug": slug, "cast": payload}


# ---- 提交 ----


def submit_speakers(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交台词归属 job（kind=fiction_speaker）→ {job_id}。"""
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    view = load_book(root, slug)  # 404
    from ...core.tree import ops

    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise SpeakerError("只有章节点可以做台词归属")
    derive_gate.acquire(slug, JOB_KIND)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return resolve_speakers_now(root, slug, node_id)
        finally:
            derive_gate.release(slug)

    try:
        job_id = runner.submit(JOB_KIND, {"slug": slug, "node_id": node_id}, _run)
    except BaseException:
        derive_gate.release(slug)
        raise
    return {"job_id": job_id}
