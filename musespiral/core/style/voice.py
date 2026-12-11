"""VOICE.md 结构化文风指纹解析、格式化与提示词指令构建（B4，L1 Domain 纯层）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §2.1。

- 单一事实源：`~/.musespiral/VOICE.md`（随 `MUSESPIRAL_HOME` 漂移，永不入 git）。
- 向后兼容：缺失 `VOICE.md` 而存在 `style_samples.md` 时，构造隐式 `default` 人设并将旧范文
  作为 `samples`；`load_voice_directives()` 在 `VOICE.md` 缺失时返回 `None`，让既有
  `style_block(habits, samples)` 保持 100% 原样行为。
- 宽容解析：用户手改损坏部分 YAML 或小节时，降级合并内置默认人设与黑名单，不抛未捕获异常，
  同时通过 `parse_warnings` 给出可读提示。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ... import config
from ...infra.ai.habits_inject import STYLE_SAMPLES_FILE, sample_paragraphs

VOICE_FILE = "VOICE.md"
DEFAULT_PERSONA_ID = "default"
DEFAULT_SLOP_THRESHOLD = 35

# 内置去 AI 味黑名单（三类起步词表；用户可在 VOICE.md 扩展）
BUILTIN_BLACKLIST: dict[str, tuple[str, ...]] = {
    "buzzwords": (
        "赋能",
        "抓手",
        "闭环",
        "赛道",
        "颗粒度",
        "底层逻辑",
        "颠覆性",
        "降维打击",
        "生态位",
        "深度融合",
    ),
    "ai_fillers": (
        "值得注意的是",
        "不可否认",
        "总而言之",
        "综上所述",
        "由此可见",
        "显而易见",
        "换句话说",
        "归根结底",
        "毫无疑问",
    ),
    "translationese": (
        "让我们深入探讨",
        "在这个快速变化的时代",
        "不仅如此",
        "与此同时",
        "扮演着至关重要的角色",
        "是一把双刃剑",
    ),
}

DEFAULT_CADENCE: dict[str, Any] = {
    "max_consecutive_bold_bullets": 3,
    "forbid_three_part_parallel_ending": True,
    "exclamation_per_1k_max": 2.0,
}

_DEFAULT_PERSONA_TONE = "克制、实证导向、结论先行、长短句自然交替"
_DEFAULT_RHETORIC_RULES: tuple[str, ...] = (
    "开篇直接给出核心判断或具体事实，不用空泛背景铺垫",
    "长短句交替：技术原理用准确中长句，结论用短句收束",
    "用具体数字、路径或实测现象代替空泛形容词",
    "结尾落在可执行判断或留白，避免总结腔升华",
)

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_H3_RE = re.compile(r"^###\s+(.+?)\s*$")
_KV_BULLET_RE = re.compile(r"^- ([A-Za-z0-9_]+)\s*:\s*(.*)$")
_NESTED_BULLET_RE = re.compile(r"^\s{2,}-\s+(.*)$")
_WORD_SPLIT_RE = re.compile(r"[,，、;\n]+")


@dataclass(frozen=True)
class VoicePersona:
    id: str
    label: str
    tone: str
    sentence_len_target: tuple[int, int]  # (min_chars, max_chars)
    burstiness_min: float                 # CV = std / mean 下限
    para_len_max: int
    rhetoric_rules: tuple[str, ...]
    samples: tuple[str, ...]


@dataclass(frozen=True)
class VoiceProfile:
    version: int
    active_persona: str
    slop_threshold: int                   # 0..100，超过此值标为 SLOP
    personas: dict[str, VoicePersona]
    blacklist: dict[str, tuple[str, ...]]  # category -> words
    cadence: dict[str, Any]
    source_articles: tuple[str, ...] = ()
    updated_at: str = ""


def list_personas(profile: VoiceProfile) -> list[dict[str, Any]]:
    """按声明顺序返回全部人设摘要。"""
    return [
        {
            "id": persona.id,
            "label": persona.label,
            "tone": persona.tone,
            "is_active": persona.id == profile.active_persona,
        }
        for persona in profile.personas.values()
    ]


def _default_persona(
    persona_id: str = DEFAULT_PERSONA_ID,
    *,
    label: str = "默认文风",
    samples: tuple[str, ...] = (),
) -> VoicePersona:
    return VoicePersona(
        id=persona_id,
        label=label,
        tone=_DEFAULT_PERSONA_TONE,
        sentence_len_target=(14, 28),
        burstiness_min=0.36,
        para_len_max=160,
        rhetoric_rules=_DEFAULT_RHETORIC_RULES,
        samples=samples,
    )


def default_voice_profile(
    *,
    samples: tuple[str, ...] = (),
    active_persona: str = DEFAULT_PERSONA_ID,
) -> VoiceProfile:
    """构造内置默认文风档案（含内置黑名单与全局节奏基线）。"""
    persona = _default_persona(active_persona, samples=samples)
    return VoiceProfile(
        version=1,
        active_persona=active_persona,
        slop_threshold=DEFAULT_SLOP_THRESHOLD,
        personas={active_persona: persona},
        blacklist={k: tuple(v) for k, v in BUILTIN_BLACKLIST.items()},
        cadence=dict(DEFAULT_CADENCE),
        source_articles=(),
        updated_at="",
    )


def _unquote(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _parse_int(val: Any, default: int, *, low: int | None = None, high: int | None = None) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    if low is not None:
        n = max(low, n)
    if high is not None:
        n = min(high, n)
    return n


def _parse_float(
    val: Any, default: float, *, low: float | None = None, high: float | None = None
) -> float:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return default
    if low is not None:
        n = max(low, n)
    if high is not None:
        n = min(high, n)
    return n


def _parse_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("true", "yes", "1", "on"):
        return True
    if s in ("false", "no", "0", "off"):
        return False
    return default


def _parse_len_target(raw: str, warnings: list[str], persona_id: str) -> tuple[int, int]:
    cleaned = raw.strip().strip("[]()")
    parts = [p.strip() for p in re.split(r"[,，\s]+", cleaned) if p.strip()]
    if len(parts) >= 2:
        try:
            lo, hi = int(parts[0]), int(parts[1])
            if 1 <= lo <= hi <= 200:
                return (lo, hi)
        except ValueError:
            pass
    warnings.append(f"人设 {persona_id} 的 sentence_len_target 格式无效，已回退 [14, 28]")
    return (14, 28)


def _classify_h2(heading: str) -> str | None:
    low = heading.lower()
    if "persona" in low or "人设" in heading:
        return "personas"
    if "blacklist" in low or "禁用词" in heading or "黑名单" in heading:
        return "blacklist"
    if "cadence" in low or "节奏" in heading:
        return "cadence"
    return None


def _parse_persona_block(
    persona_id: str, lines: list[str], warnings: list[str]
) -> VoicePersona:
    label = persona_id
    tone = _DEFAULT_PERSONA_TONE
    sentence_len_target = (14, 28)
    burstiness_min = 0.36
    para_len_max = 160
    rhetoric_rules: list[str] = []
    samples: list[str] = []

    current_list: str | None = None
    for raw_line in lines:
        if not raw_line.strip():
            continue
        nested = _NESTED_BULLET_RE.match(raw_line)
        if nested and current_list in ("rhetoric_rules", "samples"):
            item = _unquote(nested.group(1))
            if item:
                if current_list == "rhetoric_rules":
                    rhetoric_rules.append(item)
                else:
                    samples.append(item)
            continue

        kv = _KV_BULLET_RE.match(raw_line.strip())
        if not kv:
            continue
        key, val = kv.group(1).strip(), kv.group(2).strip()
        current_list = None
        if key == "label":
            label = _unquote(val) or persona_id
        elif key == "tone":
            tone = _unquote(val) or _DEFAULT_PERSONA_TONE
        elif key == "sentence_len_target":
            sentence_len_target = _parse_len_target(val, warnings, persona_id)
        elif key == "burstiness_min":
            parsed = _parse_float(val, -1.0, low=0.05, high=1.5)
            if parsed < 0:
                warnings.append(f"人设 {persona_id} 的 burstiness_min 无效，已回退 0.36")
            else:
                burstiness_min = parsed
        elif key == "para_len_max":
            parsed_int = _parse_int(val, -1, low=20, high=2000)
            if parsed_int < 0:
                warnings.append(f"人设 {persona_id} 的 para_len_max 无效，已回退 160")
            else:
                para_len_max = parsed_int
        elif key in ("rhetoric_rules", "samples"):
            current_list = key
            if val:
                item = _unquote(val)
                if item:
                    if key == "rhetoric_rules":
                        rhetoric_rules.append(item)
                    else:
                        samples.append(item)

    return VoicePersona(
        id=persona_id,
        label=label,
        tone=tone,
        sentence_len_target=sentence_len_target,
        burstiness_min=burstiness_min,
        para_len_max=para_len_max,
        rhetoric_rules=tuple(rhetoric_rules) if rhetoric_rules else _DEFAULT_RHETORIC_RULES,
        samples=tuple(samples),
    )


def parse_voice_markdown(text: str) -> tuple[VoiceProfile, list[str]]:
    """宽容解析 VOICE.md 文本 → `(VoiceProfile, parse_warnings)`。

    绝不因用户手改损坏 YAML 或局部小节而抛出未捕获异常；损坏部分自动回退默认并记录警告。
    """
    warnings: list[str] = []
    if not isinstance(text, str) or not text.strip():
        warnings.append("VOICE.md 内容为空，已回退内置默认文风档案")
        return default_voice_profile(), warnings

    meta: dict[str, Any] = {}
    body = text
    fm_match = _FRONTMATTER_RE.match(text)
    if fm_match:
        raw_fm = fm_match.group(1)
        body = text[fm_match.end():]
        try:
            loaded = yaml.safe_load(raw_fm)
            if isinstance(loaded, dict):
                meta = loaded
            elif loaded is not None:
                warnings.append("VOICE.md frontmatter 非键值对象，已回退默认元信息")
        except yaml.YAMLError as exc:
            warnings.append(f"VOICE.md frontmatter YAML 解析失败，已回退默认元信息: {exc}")
    elif text.lstrip().startswith("---"):
        warnings.append("VOICE.md frontmatter 缺少闭合 ---，已按正文宽容解析")

    version = _parse_int(meta.get("version"), 1, low=1, high=99)
    slop_threshold = _parse_int(
        meta.get("slop_threshold"), DEFAULT_SLOP_THRESHOLD, low=5, high=100
    )
    active_persona_meta = str(meta.get("active_persona") or "").strip()
    updated_at = str(meta.get("updated_at") or "").strip()
    raw_sources = meta.get("source_articles")
    source_articles: tuple[str, ...] = ()
    if isinstance(raw_sources, list):
        source_articles = tuple(str(s).strip() for s in raw_sources if str(s).strip())
    elif isinstance(raw_sources, str) and raw_sources.strip():
        source_articles = (raw_sources.strip(),)

    # 按 H2 / H3 分段收集
    section: str | None = None
    persona_blocks: dict[str, list[str]] = {}
    current_persona_id: str | None = None
    blacklist_raw: dict[str, list[str]] = {}
    current_bl_cat: str | None = None
    cadence_lines: list[str] = []

    for line in body.splitlines():
        h2 = _H2_RE.match(line.strip())
        if h2:
            section = _classify_h2(h2.group(1))
            current_persona_id = None
            current_bl_cat = None
            continue

        h3 = _H3_RE.match(line.strip())
        if h3:
            sub = h3.group(1).strip()
            if section == "personas":
                if sub.startswith("persona:"):
                    pid = sub[len("persona:"):].strip()
                else:
                    pid = sub.strip()
                if pid:
                    current_persona_id = pid
                    persona_blocks.setdefault(pid, [])
            elif section == "blacklist":
                cat = sub.strip()
                if cat:
                    current_bl_cat = cat
                    blacklist_raw.setdefault(cat, [])
            continue

        if section == "personas" and current_persona_id:
            persona_blocks[current_persona_id].append(line)
        elif section == "blacklist" and current_bl_cat:
            s = line.strip()
            if s and not s.startswith("<!--"):
                blacklist_raw[current_bl_cat].append(s)
        elif section == "cadence":
            if line.strip():
                cadence_lines.append(line.strip())

    # 1. Personas
    personas: dict[str, VoicePersona] = {}
    for pid, plines in persona_blocks.items():
        personas[pid] = _parse_persona_block(pid, plines, warnings)
    if not personas:
        warnings.append("VOICE.md 未解析到有效人设，已注入内置 default 人设")
        personas[DEFAULT_PERSONA_ID] = _default_persona()

    # 2. Active persona
    if active_persona_meta and active_persona_meta in personas:
        active_persona = active_persona_meta
    else:
        first_pid = next(iter(personas))
        if active_persona_meta:
            warnings.append(
                f"active_persona={active_persona_meta!r} 未在人设列表中找到，已回退 {first_pid!r}"
            )
        active_persona = first_pid

    # 3. Blacklist (merge built-in + user categories, preserving order and deduping)
    merged_bl: dict[str, list[str]] = {k: list(v) for k, v in BUILTIN_BLACKLIST.items()}
    for cat, bl_lines in blacklist_raw.items():
        words: list[str] = []
        for bl_line in bl_lines:
            cleaned = bl_line.lstrip("- ").strip()
            for token in _WORD_SPLIT_RE.split(cleaned):
                w = token.strip()
                if w:
                    words.append(w)
        if cat in merged_bl:
            seen = set(merged_bl[cat])
            for w in words:
                if w not in seen:
                    merged_bl[cat].append(w)
                    seen.add(w)
        elif words:
            merged_bl[cat] = list(dict.fromkeys(words))
    blacklist = {k: tuple(v) for k, v in merged_bl.items()}

    # 4. Cadence
    cadence: dict[str, Any] = dict(DEFAULT_CADENCE)
    for cl in cadence_lines:
        kv = _KV_BULLET_RE.match(cl)
        if not kv:
            continue
        k, v = kv.group(1).strip(), kv.group(2).strip()
        if k == "max_consecutive_bold_bullets":
            cadence[k] = _parse_int(v, DEFAULT_CADENCE[k], low=1, high=20)
        elif k == "forbid_three_part_parallel_ending":
            cadence[k] = _parse_bool(v, DEFAULT_CADENCE[k])
        elif k == "exclamation_per_1k_max":
            cadence[k] = _parse_float(v, DEFAULT_CADENCE[k], low=0.0, high=50.0)
        else:
            cadence[k] = _unquote(v)

    profile = VoiceProfile(
        version=version,
        active_persona=active_persona,
        slop_threshold=slop_threshold,
        personas=personas,
        blacklist=blacklist,
        cadence=cadence,
        source_articles=source_articles,
        updated_at=updated_at,
    )
    return profile, warnings


def format_voice_markdown(profile: VoiceProfile) -> str:
    """将 VoiceProfile 渲染为人类可直接编辑的 VOICE.md（Markdown + YAML Frontmatter）。"""
    fm_lines = [
        "---",
        f"version: {profile.version}",
        f"active_persona: {profile.active_persona}",
        f"slop_threshold: {profile.slop_threshold}",
    ]
    if profile.updated_at:
        fm_lines.append(f'updated_at: "{profile.updated_at}"')
    if profile.source_articles:
        fm_lines.append("source_articles:")
        for src in profile.source_articles:
            escaped = src.replace('"', '\\"')
            fm_lines.append(f'  - "{escaped}"')
    fm_lines.append("---")

    lines: list[str] = ["\n".join(fm_lines), "", "## 人设档位 (Personas)"]
    for pid, p in profile.personas.items():
        lines.append("")
        lines.append(f"### persona:{pid}")
        lines.append(f"- label: {p.label}")
        lines.append(f"- tone: {p.tone}")
        lines.append(f"- sentence_len_target: [{p.sentence_len_target[0]}, {p.sentence_len_target[1]}]")
        lines.append(f"- burstiness_min: {p.burstiness_min:.2f}")
        lines.append(f"- para_len_max: {p.para_len_max}")
        if p.rhetoric_rules:
            lines.append("- rhetoric_rules:")
            for r in p.rhetoric_rules:
                lines.append(f"  - {r}")
        if p.samples:
            lines.append("- samples:")
            for s in p.samples:
                escaped = s.replace('"', '\\"')
                lines.append(f'  - "{escaped}"')

    lines.append("")
    lines.append("## 禁用词与 AI 腔黑名单 (Blacklist)")
    for cat, words in profile.blacklist.items():
        if not words:
            continue
        lines.append("")
        lines.append(f"### {cat}")
        lines.append(", ".join(words))

    lines.append("")
    lines.append("## 全局节奏规则 (Cadence)")
    for k, v in profile.cadence.items():
        if isinstance(v, bool):
            val_str = "true" if v else "false"
        else:
            val_str = str(v)
        lines.append(f"- {k}: {val_str}")
    lines.append("")
    return "\n".join(lines)


def resolve_persona(profile: VoiceProfile, persona: str | None = None) -> VoicePersona:
    """按优先级解析生效人设：显式 persona > active_persona > 首个可用人设。"""
    if persona and persona in profile.personas:
        return profile.personas[persona]
    if profile.active_persona in profile.personas:
        return profile.personas[profile.active_persona]
    return next(iter(profile.personas.values()))


def voice_to_directives(profile: VoiceProfile, persona: str | None = None) -> dict[str, Any]:
    """将 VoiceProfile 转为纯 dict 指令供 infra/ai/habits_inject.py:style_block() 消费。

    保持 Infra 层零上探（规则 4）：Infra 只接收基础 dict，不 import VoiceProfile。
    """
    p = resolve_persona(profile, persona)
    flat_blacklist: list[str] = []
    seen: set[str] = set()
    for words in profile.blacklist.values():
        for w in words:
            if w and w not in seen:
                flat_blacklist.append(w)
                seen.add(w)
    return {
        "persona_id": p.id,
        "label": p.label,
        "tone": p.tone,
        "sentence_len_target": list(p.sentence_len_target),
        "burstiness_min": p.burstiness_min,
        "para_len_max": p.para_len_max,
        "rhetoric_rules": list(p.rhetoric_rules),
        "samples": list(p.samples[:2]),
        "blacklist": flat_blacklist,
        "cadence": dict(profile.cadence),
    }


def profile_to_dict(profile: VoiceProfile, persona: str | None = None) -> dict[str, Any]:
    """将 VoiceProfile 转为 JSON 可序列化 dict（供 Service / Studio / MCP 共用）。"""
    resolved = resolve_persona(profile, persona)
    return {
        "version": profile.version,
        "active_persona": profile.active_persona,
        "resolved_persona": resolved.id,
        "slop_threshold": profile.slop_threshold,
        "updated_at": profile.updated_at,
        "source_articles": list(profile.source_articles),
        "personas": {
            pid: {
                "id": p.id,
                "label": p.label,
                "tone": p.tone,
                "sentence_len_target": list(p.sentence_len_target),
                "burstiness_min": p.burstiness_min,
                "para_len_max": p.para_len_max,
                "rhetoric_rules": list(p.rhetoric_rules),
                "samples": list(p.samples),
            }
            for pid, p in profile.personas.items()
        },
        "blacklist": {cat: list(words) for cat, words in profile.blacklist.items()},
        "cadence": dict(profile.cadence),
    }


def load_voice_profile_from_home(
    home_dir: Path | None = None,
) -> tuple[VoiceProfile, str, list[str]]:
    """从 home 目录加载文风档案 → `(VoiceProfile, source, warnings)`。

    - 存在 `VOICE.md`：`source="voice_md"`
    - 不存在 `VOICE.md` 但存在非空 `style_samples.md`：向后兼容构造隐式 `default` 人设，
      `source="style_samples_fallback"`
    - 两者皆无：返回内置默认档案，`source="default"`
    """
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    voice_path = home / VOICE_FILE
    if voice_path.is_file():
        try:
            raw = voice_path.read_text(encoding="utf-8")
            profile, warnings = parse_voice_markdown(raw)
            return profile, "voice_md", warnings
        except OSError as exc:
            return default_voice_profile(), "default", [f"读取 VOICE.md 失败，已回退默认: {exc}"]

    samples_path = home / STYLE_SAMPLES_FILE
    if samples_path.is_file():
        try:
            raw_samples = samples_path.read_text(encoding="utf-8").strip()
        except OSError:
            raw_samples = ""
        paras = tuple(sample_paragraphs(raw_samples))
        if paras:
            return default_voice_profile(samples=paras), "style_samples_fallback", []

    return default_voice_profile(), "default", []


def load_voice_directives(
    persona: str | None = None,
    *,
    home_dir: Path | None = None,
) -> dict[str, Any] | None:
    """加载 `VOICE.md` 指令 dict；当 `VOICE.md` 不存在时返回 `None` 以保持 100% 向后兼容。"""
    home = Path(home_dir) if home_dir is not None else config.home_dir()
    voice_path = home / VOICE_FILE
    if not voice_path.is_file():
        return None
    profile, source, _ = load_voice_profile_from_home(home)
    if source != "voice_md":
        return None
    return voice_to_directives(profile, persona)
