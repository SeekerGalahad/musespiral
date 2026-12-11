"""改稿差分采集与文风提案。不直接写 VOICE.md。"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Sequence

from .. import config
from ..core.habits import load_habits
from ..core.style.diff_habits import EditDiffSample, apply_proposal_to_profile, extract_diff_signals
from ..core.style.voice import format_voice_markdown, load_voice_profile_from_home
from ..infra.ai import ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.ai.prompts import load_override
from ..infra.storage.filesystem import atomic_write_bytes, list_backups
from ..infra.storage.jsonl import read_rows
from ..jobs.store import now_iso
from . import voice_service

PROPOSAL_DIR = "voice_proposals"
_PROPOSAL_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_KEEP = 20
_CAP = 8000
DIFF_DISTILL_PROMPT = (
    "你是资深中文专栏主编。根据改稿差分给出可勾选建议。\n"
    "删掉的说法：{{phrases}}\n"
    "高频替换：{{replacements}}\n"
    "弃稿方向：{{discards}}\n"
    "已有写作习惯：{{habits}}\n"
    "句长低={{p25}} 高={{p75}} 变异={{cv}}\n"
    '只输出 JSON：{"rhetoric":["规则"],"extra_blacklist":["套话"]}'
)
ChatFn = Callable[..., Any]


class ProposalPathError(ValueError):
    """提案编号含路径字符。"""


def _home(home_dir: Path | None) -> Path:
    return Path(home_dir) if home_dir is not None else config.home_dir()


def _read_list(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def _compose_samples(root: Path) -> tuple[list[EditDiffSample], list[tuple[str, str]]]:
    samples: list[EditDiffSample] = []
    notes: list[tuple[str, str]] = []
    if not root.is_dir():
        return samples, notes
    folders = sorted(path for path in root.iterdir() if path.is_dir() and path.name.endswith(".compose"))
    for folder in folders:
        slug = folder.name[: -len(".compose")]
        try:
            meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict):
            continue
        texts: dict[str, str] = {}
        for rnd in meta.get("rounds") or []:
            if not isinstance(rnd, dict):
                continue
            for block in rnd.get("blocks") or []:
                if isinstance(block, dict) and block.get("id"):
                    texts[str(block["id"])] = str(block.get("text") or "")
            for row in _read_list(folder / "rounds" / f"{rnd.get('n')}.decisions.json"):
                action = str(row.get("action") or "")
                block_id = str(row.get("block") or "")
                if action == "adopt_edited" and block_id in texts:
                    before_text = texts[block_id][:_CAP]
                    after_text = str(row.get("text") or "")[:_CAP]
                    if before_text != after_text:
                        samples.append(EditDiffSample(
                            f"{slug}:{rnd.get('n')}:{block_id}", slug,
                            before_text, after_text, "adopt_edited",
                        ))
                elif action == "discard" and str(row.get("direction") or "").strip():
                    notes.append((slug, str(row["direction"]).strip()[:500]))
        for row in read_rows(folder / "feedback.jsonl"):
            direction = str(row.get("direction") or "").strip()
            if direction:
                notes.append((slug, direction[:500]))
    return samples, notes


def _backup_samples(root: Path) -> list[EditDiffSample]:
    if not root.is_dir():
        return []
    files = sorted(
        (
            path
            for path in root.rglob("*.md")
            if path.is_file()
            and not any(
                part.startswith(".") or part.endswith((".compose", ".book"))
                for part in path.relative_to(root).parts[:-1]
            )
        ),
        key=lambda path: path.stat().st_mtime, reverse=True,
    )
    out: list[EditDiffSample] = []
    for path in files[:20]:
        backups = list_backups(path)
        if not backups:
            continue
        try:
            current = path.read_text(encoding="utf-8")
            previous = backups[0].path.read_text(encoding="utf-8")
        except OSError:
            continue
        if current != previous:
            rel = path.relative_to(root).as_posix()
            out.append(EditDiffSample(f"bak:{rel}", rel, previous[:_CAP], current[:_CAP], "backup"))
    return out


def collect_diff_signals(root: Path, *, home_dir: Path | None = None, min_samples: int = 5) -> dict[str, Any]:
    """纯读。样本不足时不写提案、不调用模型。"""
    home = _home(home_dir)
    samples, notes = _compose_samples(Path(root))
    samples.extend(_backup_samples(Path(root)))
    profile, _, _ = load_voice_profile_from_home(home)
    blacklist = {word for words in profile.blacklist.values() for word in words}
    habits = tuple(habit.rule for habit in load_habits(home / "habits.json") if habit.rule)
    summary = extract_diff_signals(
        samples, notes, existing_blacklist=blacklist, habits_rules=habits, min_samples=min_samples,
    )
    return {
        "ok": True,
        "sample_count": summary.sample_count,
        "unique_articles": summary.unique_articles,
        "sufficient": summary.sufficient,
        "min_samples": min_samples,
        "deleted_phrases": summary.deleted_phrases[:12],
        "replacement_pairs": summary.replacement_pairs[:12],
        "discard_directions": summary.discard_directions[:8],
        "cadence_metrics": summary.cadence_metrics,
    }


def _items_from_signals(signals: dict[str, Any], persona_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for index, row in enumerate(signals.get("deleted_phrases") or [], start=1):
        phrase = str(row.get("phrase") or "").strip()
        if phrase:
            items.append({
                "id": f"bl{index}", "kind": "blacklist", "value": phrase,
                "examples": list(row.get("examples") or []), "persona_id": persona_id,
            })
    cadence = signals.get("cadence_metrics") or {}
    low, high = cadence.get("sent_len_p25"), cadence.get("sent_len_p75")
    if isinstance(low, (int, float)) and isinstance(high, (int, float)) and high >= low > 0:
        items.append({
            "id": "cadence", "kind": "cadence", "value": "句长区间", "persona_id": persona_id,
            "sentence_len_target": [int(low), int(high)],
            "burstiness_min": float(cadence.get("burstiness_cv") or 0),
        })
    return items


def _add_values(items: list[dict[str, Any]], values: Any, kind: str, prefix: str, persona_id: str) -> None:
    seen = {str(item.get("value") or "") for item in items}
    if not isinstance(values, list):
        return
    for index, raw in enumerate(values, start=1):
        value = str(raw).strip()
        if value and value not in seen:
            items.append({"id": f"{prefix}{index}", "kind": kind, "value": value, "persona_id": persona_id})
            seen.add(value)


def _model_payload(
    signals: dict[str, Any],
    chat_fn: ChatFn | None,
    *,
    habits: Sequence[str] = (),
) -> dict[str, Any] | None:
    phrases = "、".join(str(row.get("phrase") or "") for row in (signals.get("deleted_phrases") or [])[:8]) or "（无）"
    replacements = "；".join(
        f"{row.get('from', '')}->{row.get('to', '')}"
        for row in (signals.get("replacement_pairs") or [])[:8]
    ) or "（无）"
    discards = "；".join(str(item) for item in (signals.get("discard_directions") or [])[:8]) or "（无）"
    habits_text = "；".join(str(rule) for rule in habits[:12]) or "（无）"
    cadence = signals.get("cadence_metrics") or {}
    template = load_override("voice_distill") or DIFF_DISTILL_PROMPT
    filled = (
        template.replace("{{phrases}}", phrases)
        .replace("{{replacements}}", replacements)
        .replace("{{discards}}", discards)
        .replace("{{habits}}", habits_text)
        .replace("{{p25}}", str(cadence.get("sent_len_p25") or 0))
        .replace("{{p75}}", str(cadence.get("sent_len_p75") or 0))
        .replace("{{cv}}", str(cadence.get("burstiness_cv") or 0))
    )
    try:
        if chat_fn is not None:
            raw = chat_fn(filled)
            text = raw if isinstance(raw, str) else str((raw or {}).get("text") or "")
        elif ai_configured("voice_distill"):
            text = str(chat_policed(
                [{"role": "user", "content": filled}], task="voice_distill", cache=False, template=template,
            ).get("text") or "")
        else:
            return None
    except Exception:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        parsed = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _write_proposal(home: Path, proposal: dict[str, Any]) -> None:
    folder = home / PROPOSAL_DIR
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(folder / f"{proposal['id']}.json", json.dumps(proposal, ensure_ascii=False).encode("utf-8"))
    files = sorted(folder.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    for old in files[_KEEP:]:
        old.unlink(missing_ok=True)


def generate_distill_proposal(
    root: Path, *, persona_id: str | None = None, use_ai: bool = True,
    chat_fn: ChatFn | None = None, home_dir: Path | None = None,
) -> dict[str, Any]:
    """样本不足只返回预览。够了才落提案，仍不改 VOICE.md。"""
    home = _home(home_dir)
    profile, _, _ = load_voice_profile_from_home(home)
    persona = persona_id or profile.active_persona
    if persona not in profile.personas:
        raise ValueError(f"persona_id 不存在: {persona}")
    signals = collect_diff_signals(root, home_dir=home)
    if not signals["sufficient"]:
        return {"ok": True, "mode": "insufficient_samples", "sufficient": False, "signals": signals, "proposal": None}
    items = _items_from_signals(signals, persona)
    mode = "statistical_only"
    if use_ai:
        habits = tuple(habit.rule for habit in load_habits(home / "habits.json") if habit.rule)
        parsed = _model_payload(signals, chat_fn, habits=habits)
        if parsed:
            _add_values(items, parsed.get("rhetoric"), "rhetoric", "rh", persona)
            _add_values(items, parsed.get("extra_blacklist"), "blacklist", "xbl", persona)
            mode = "ai"
    proposal = {
        "id": f"{re.sub(r'[^A-Za-z0-9_-]', '', now_iso())}_{uuid.uuid4().hex[:8]}",
        "status": "open", "mode": mode, "created_at": now_iso(), "persona_id": persona,
        "items": items, "signals": signals,
    }
    _write_proposal(home, proposal)
    return {"ok": True, "sufficient": True, "mode": mode, "proposal_id": proposal["id"], "proposal": proposal, "signals": signals}


def list_proposals(*, home_dir: Path | None = None, limit: int = 10) -> list[dict[str, Any]]:
    folder = _home(home_dir) / PROPOSAL_DIR
    if not folder.is_dir():
        return []
    out: list[dict[str, Any]] = []
    files = sorted(folder.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    for path in files[:limit]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out.append({
                "id": data.get("id") or path.stem, "status": data.get("status") or "open",
                "mode": data.get("mode") or "", "created_at": data.get("created_at") or "",
                "item_count": len(data.get("items") or []),
            })
    return out


def apply_proposal(proposal_id: str, accepted_ids: Sequence[str], *, home_dir: Path | None = None) -> dict[str, Any]:
    """只把勾选条目交给 save_voice_profile。空勾选不写盘。"""
    if not _PROPOSAL_ID.fullmatch(proposal_id or ""):
        raise ProposalPathError("proposal_id 只允许字母、数字、下划线和连字符")
    home = _home(home_dir)
    path = home / PROPOSAL_DIR / f"{proposal_id}.json"
    with voice_service.VOICE_WRITE_LOCK:
        if not path.is_file():
            return {"ok": False, "error": "提案不存在"}
        try:
            proposal = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"ok": False, "error": "提案不存在"}
        if not isinstance(proposal, dict):
            return {"ok": False, "error": "提案不存在"}
        if proposal.get("status") == "applied":
            return {"ok": False, "error": "提案已应用"}
        chosen = {item for item in accepted_ids if item}
        if not chosen:
            return {"ok": False, "error": "没有勾选任何条目"}
        valid_ids = {
            str(item.get("id") or "")
            for item in (proposal.get("items") or [])
            if isinstance(item, dict) and item.get("id")
        }
        matched = chosen & valid_ids
        if not matched:
            raise ValueError("accepted_ids 不包含任何有效提案条目")
        profile, _, _ = load_voice_profile_from_home(home)
        updated = replace(apply_proposal_to_profile(profile, proposal, matched), updated_at=now_iso())
        saved = voice_service.save_voice_profile(format_voice_markdown(updated), home_dir=home)
        proposal.update(status="applied", applied_at=now_iso(), accepted_ids=sorted(matched))
        atomic_write_bytes(path, json.dumps(proposal, ensure_ascii=False).encode("utf-8"))
        saved["proposal_id"] = proposal_id
        return saved
