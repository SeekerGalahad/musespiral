"""文章 → 双人对话播客纯领域模型（Wave 2 · Phase 2A，L1 Domain）。

纯 stdlib，零 I/O / 零网络：负责双人对谈脚本校验、AI 输出解析、零 LLM 确定性
兜底对谈生成、时长估算与 Markdown 逐字稿格式化。
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

SCHEMA_VERSION = 1
SPEAKERS: tuple[str, ...] = ("host", "guest")
DEFAULT_HOST_VOICE = "zh-CN-YunxiNeural"
DEFAULT_GUEST_VOICE = "zh-CN-XiaoxiaoNeural"
DEFAULT_PAUSE_MS = 350
MAX_PAUSE_MS = 2000
MAX_TURNS = 60
MAX_TURN_CHARS = 320
CHARS_PER_SECOND = 4.5

_SPEAKER_ALIASES: dict[str, str] = {
    "host": "host",
    "a": "host",
    "主讲": "host",
    "主讲人": "host",
    "主播": "host",
    "guest": "guest",
    "b": "guest",
    "嘉宾": "guest",
    "追问": "guest",
    "追问者": "guest",
}

_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")
_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


def normalize_speaker(raw: Any) -> str | None:
    """将说话人标签归一到白名单 (`host` | `guest`)；非法返回 None。"""
    key = str(raw or "").strip().lower()
    return _SPEAKER_ALIASES.get(key)


def normalize_turns(raw: Any) -> list[dict[str, Any]]:
    """校验并归一双人对话轮次列表，过滤空轮次与非法说话人。"""
    if isinstance(raw, Mapping) and isinstance(raw.get("turns"), list):
        items: Sequence[Any] = raw["turns"]
    elif isinstance(raw, list):
        items = raw
    else:
        return []

    turns: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        speaker = normalize_speaker(item.get("speaker"))
        if speaker is None:
            continue
        text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        if not text:
            continue
        if len(text) > MAX_TURN_CHARS:
            text = text[:MAX_TURN_CHARS].rstrip()
        try:
            pause_ms = int(item.get("pause_ms", DEFAULT_PAUSE_MS))
        except (TypeError, ValueError):
            pause_ms = DEFAULT_PAUSE_MS
        pause_ms = max(0, min(MAX_PAUSE_MS, pause_ms))
        turns.append(
            {
                "index": len(turns) + 1,
                "speaker": speaker,
                "text": text,
                "pause_ms": pause_ms,
            }
        )
        if len(turns) >= MAX_TURNS:
            break
    return turns


def parse_ai_podcast_script(text: str) -> list[dict[str, Any]] | None:
    """从 AI 回复中解析双人对谈 JSON 轮次；解析失败或为空返回 None。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    candidates: list[str] = []
    m_arr = _JSON_ARRAY_RE.search(cleaned)
    if m_arr:
        candidates.append(m_arr.group(0))
    m_obj = _JSON_OBJ_RE.search(cleaned)
    if m_obj:
        candidates.append(m_obj.group(0))
    for cand in candidates:
        try:
            parsed = json.loads(cand)
        except json.JSONDecodeError:
            continue
        turns = normalize_turns(parsed)
        if turns:
            return turns
    return None


def _clip(text: str, limit: int = 220) -> str:
    body = re.sub(r"\s+", " ", (text or "")).strip()
    if len(body) <= limit:
        return body
    return body[: limit - 1].rstrip("，,；;：:") + "…"


def build_deterministic_turns(
    title: str,
    sections: Sequence[tuple[str, Sequence[str]]],
) -> list[dict[str, Any]]:
    """无 LLM 确定性兜底：将文章标题与章节拆为自然的主讲/追问双人播客对谈。"""
    clean_title = _clip(title or "本期专栏", 80)
    raw_turns: list[dict[str, Any]] = [
        {
            "speaker": "host",
            "text": f"欢迎收听本期播客，今天我们来聊聊《{clean_title}》。",
            "pause_ms": 400,
        },
        {
            "speaker": "guest",
            "text": "这个主题很有意思，我们先从最核心的几个问题拆开看吧。",
            "pause_ms": 350,
        },
    ]

    usable = [(sec_t.strip(), [p.strip() for p in paras if p.strip()]) for sec_t, paras in sections]
    usable = [(t, ps) for t, ps in usable if t or ps]

    for idx, (sec_title, paras) in enumerate(usable[:12], start=1):
        lead = _clip(" ".join(paras[:2]), 240) if paras else f"这一节主要围绕「{sec_title}」展开。"
        if sec_title:
            raw_turns.append(
                {
                    "speaker": "guest",
                    "text": f"第 {idx} 个部分提到「{_clip(sec_title, 48)}」，这里最关键的观察是什么？",
                    "pause_ms": 300,
                }
            )
        raw_turns.append(
            {
                "speaker": "host",
                "text": lead,
                "pause_ms": 400,
            }
        )
        if len(paras) > 2:
            raw_turns.append(
                {
                    "speaker": "guest",
                    "text": f"补充一点细节：{_clip(paras[2], 180)}",
                    "pause_ms": 350,
                }
            )

    raw_turns.append(
        {
            "speaker": "host",
            "text": f"以上就是《{clean_title}》的核心梳理，感谢收听，我们下期再见。",
            "pause_ms": 200,
        }
    )
    return normalize_turns(raw_turns)


def estimate_duration_s(turns: Sequence[Mapping[str, Any]]) -> float:
    """按语速与轮次停顿保守估算播客总时长（秒）。"""
    total = 0.0
    for t in turns:
        text = str(t.get("text") or "").strip()
        pause_s = max(0.0, float(t.get("pause_ms", DEFAULT_PAUSE_MS))) / 1000.0
        total += max(0.6, len(text) / CHARS_PER_SECOND) + pause_s
    return round(total, 2)


def _fmt_ts(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def render_transcript_md(
    title: str,
    turns: Sequence[Mapping[str, Any]],
    *,
    host_name: str = "主讲人",
    guest_name: str = "追问者",
) -> str:
    """生成带角色名与可选时间戳的 Markdown 播客逐字稿。"""
    lines: list[str] = [f"# {title or '双人播客逐字稿'}", ""]
    for t in turns:
        speaker = host_name if t.get("speaker") == "host" else guest_name
        start_s = t.get("start_s")
        ts = f"[{_fmt_ts(float(start_s))}] " if isinstance(start_s, (int, float)) else ""
        lines.append(f"- {ts}**{speaker}**：{str(t.get('text') or '').strip()}")
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "CHARS_PER_SECOND",
    "DEFAULT_GUEST_VOICE",
    "DEFAULT_HOST_VOICE",
    "DEFAULT_PAUSE_MS",
    "MAX_PAUSE_MS",
    "MAX_TURNS",
    "MAX_TURN_CHARS",
    "SCHEMA_VERSION",
    "SPEAKERS",
    "build_deterministic_turns",
    "estimate_duration_s",
    "normalize_speaker",
    "normalize_turns",
    "parse_ai_podcast_script",
    "render_transcript_md",
]
