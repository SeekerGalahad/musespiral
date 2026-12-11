"""文风指纹与 Anti-Slop 服务门面（B4，L2 Service 层）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §2。

公共读/写/蒸馏/检测门面（供 Studio API、CLI、B3 MCP 与 B5 编审委员会共用，零 studio 依赖）：
  - load_voice_profile(persona=None) -> dict
  - save_voice_profile(markdown) -> dict
  - distill_voice_from_articles(article_paths, ...) -> dict
  - check_slop(text, persona=None) -> dict
  - init_voice_from_samples(...) -> dict

红线：
  - 蒸馏只产预览，绝不自动覆盖现有 VOICE.md；
  - 覆盖落盘前必写 VOICE.md.bak，再经 atomic_write_bytes 原子替换；
  - 提示词模板零模型/供应商字样（F45 方言守门合规）。
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

import yaml

from .. import config
from ..core.quality.slop import score_slop
from ..core.style.voice import (
    VOICE_FILE,
    VoicePersona,
    VoiceProfile,
    default_voice_profile,
    format_voice_markdown,
    load_voice_profile_from_home,
    parse_voice_markdown,
    profile_to_dict,
    resolve_persona,
)
from ..core.style.voice_distill import (
    MAX_DISTILL_ARTICLES,
    MIN_DISTILL_ARTICLES,
    distill_voice_stats,
)
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.ai.habits_inject import STYLE_SAMPLES_FILE, sample_paragraphs
from ..infra.ai.prompts import load_override
from ..infra.storage.filesystem import atomic_write_bytes

VOICE_DISTILL_TASK = "voice_distill"
VOICE_WRITE_LOCK = threading.RLock()
_EXCERPT_PER_ARTICLE = 600
# 书级 style.md 的头部（与 core/style/voice.py 的 _FRONTMATTER_RE 同形）
_SCOPE_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)

# F45 方言守门：内置模板零模型/供应商名
DEFAULT_DISTILL_PROMPT = """你是资深中文专栏主编。请根据下面的历史定稿统计画像与选段，提炼作者的稳定文风指纹。

【统计画像】
- 推荐句长区间：{{len_lo}}–{{len_hi}} 字
- 句长变异系数下限（burstiness_min）：{{burstiness_min}}
- 单段字数上限（para_len_max）：{{para_len_max}} 字
- 感叹号密度上限：{{excl_max}}/千字

【历史定稿选段】
{{excerpts}}

请严格只输出一个 JSON 对象，不要附加任何解释或 Markdown 围栏，字段如下：
{
  "tone": "一句话概括作者语气特征（15-35字）",
  "rhetoric_rules": ["5到8条可执行的修辞与句式规则"],
  "extra_blacklist": ["可选：建议额外禁用的空泛套话或高频腔调词，最多8个"]
}"""


class VoiceError(ValueError):
    """文风配置/蒸馏业务校验错误（Studio/CLI 转为 400 可读提示）。"""


ChatFn = Callable[..., str]


def _resolve_home(home_dir: Path | None) -> Path:
    return Path(home_dir) if home_dir is not None else config.home_dir()


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def load_voice_profile(
    persona: str | None = None,
    *,
    home_dir: Path | None = None,
    scope_path: Path | None = None,
) -> dict[str, Any]:
    """读取当前文风档案 → JSON 可序列化 dict（向后兼容 style_samples.md 回退）。

    `scope_path`（Tier C 02 §1.5）指向书级 `style.md`：全局档案 → 书级**覆盖
    合并**（书级优先）。头部的 `persona` / `slop_threshold` 覆写全局取值；
    正文作为本书的补充风格指令放进 `scope_directives`。唯一注入口仍是
    `infra/ai/habits_inject.py::style_block(voice_directives=…)`——不新增第二条
    风格注入路径；文件缺失或损坏时原样返回全局档案（带 warning）。
    """
    home = _resolve_home(home_dir)
    voice_path = home / VOICE_FILE
    profile, source, warnings = load_voice_profile_from_home(home)
    scope_directives = ""
    if scope_path is not None:
        profile, scope_directives, scope_warnings = _apply_scope(profile, scope_path)
        warnings = [*warnings, *scope_warnings]
    if voice_path.is_file():
        try:
            markdown = voice_path.read_text(encoding="utf-8")
        except OSError:
            markdown = format_voice_markdown(profile)
    else:
        markdown = format_voice_markdown(profile)

    resolved = resolve_persona(profile, persona)
    p_dict = profile_to_dict(profile, persona)
    return {
        "ok": True,
        "source": source,
        "exists": voice_path.is_file(),
        "path": str(voice_path),
        "markdown": markdown,
        "active_persona": profile.active_persona,
        "resolved_persona": resolved.id,
        "slop_threshold": profile.slop_threshold,
        "personas": p_dict["personas"],
        "blacklist": p_dict["blacklist"],
        "cadence": p_dict["cadence"],
        "profile": p_dict,
        "scope_directives": scope_directives,
        "warnings": list(warnings),
    }


def _apply_scope(
    profile: VoiceProfile, scope_path: Path
) -> tuple[VoiceProfile, str, list[str]]:
    """书级 style.md 覆盖合并：头部的 persona / slop_threshold 覆写，正文为补充指令。"""
    warnings: list[str] = []
    try:
        text = scope_path.read_text(encoding="utf-8")
    except OSError:
        return profile, "", [f"读取书级风格覆盖失败，已回退全局档案: {scope_path.name}"]
    if not text.strip():
        return profile, "", []
    fm_match = _SCOPE_FRONTMATTER_RE.match(text)
    meta: dict[str, Any] = {}
    body = text
    if fm_match:
        body = text[fm_match.end():]
        try:
            loaded = yaml.safe_load(fm_match.group(1))
        except yaml.YAMLError as exc:
            warnings.append(f"style.md frontmatter YAML 解析失败，头部已忽略: {exc}")
            loaded = None
        if isinstance(loaded, dict):
            meta = loaded
        elif loaded is not None:
            warnings.append("style.md frontmatter 非键值对象，头部已忽略")
    patch: dict[str, Any] = {}
    if "slop_threshold" in meta:
        raw = meta.get("slop_threshold")
        value = None if isinstance(raw, bool) else _to_int(raw)
        if value is not None and 5 <= value <= 100:
            patch["slop_threshold"] = value
        else:
            warnings.append("style.md 的 slop_threshold 无效（须为 5–100 的整数），已忽略")
    persona_id = str(meta.get("persona") or "").strip()
    if persona_id:
        if persona_id in profile.personas:
            patch["active_persona"] = persona_id
        else:
            warnings.append(f"style.md 的 persona {persona_id!r} 不存在，已忽略")
    merged = replace(profile, **patch) if patch else profile
    return merged, body.strip(), warnings


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def save_voice_profile(
    markdown: str,
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """校验、备份并原子保存 `~/.musespiral/VOICE.md`（覆盖前先写 `VOICE.md.bak`）。"""
    if not isinstance(markdown, str) or not markdown.strip():
        raise VoiceError("VOICE.md 内容不能为空")

    profile, warnings = parse_voice_markdown(markdown)
    home = _resolve_home(home_dir)
    home.mkdir(parents=True, exist_ok=True)
    voice_path = home / VOICE_FILE
    backup_path: Path | None = None
    ts_backup: Path | None = None

    with VOICE_WRITE_LOCK:
        if voice_path.is_file():
            old_bytes = voice_path.read_bytes()
            backup_path = home / f"{VOICE_FILE}.bak"
            atomic_write_bytes(backup_path, old_bytes)
            ts_backup = home / f"{VOICE_FILE}.bak.{datetime.now().strftime('%Y%m%dT%H%M%S')}"
            atomic_write_bytes(ts_backup, old_bytes)

        atomic_write_bytes(voice_path, markdown.encode("utf-8"))
    return {
        "ok": True,
        "path": str(voice_path),
        "backup_path": str(backup_path) if backup_path is not None else None,
        "timestamped_backup_path": str(ts_backup) if ts_backup is not None else None,
        "profile": profile_to_dict(profile),
        "warnings": list(warnings),
    }


def init_voice_from_samples(
    *,
    home_dir: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """从旧 `style_samples.md` 一键初始化 `VOICE.md`（默认不覆盖已有文件）。"""
    home = _resolve_home(home_dir)
    voice_path = home / VOICE_FILE
    if voice_path.is_file() and not overwrite:
        raise VoiceError(f"VOICE.md 已存在: {voice_path}（传入 overwrite=True 才会覆盖）")

    samples_path = home / STYLE_SAMPLES_FILE
    paras: tuple[str, ...] = ()
    if samples_path.is_file():
        try:
            raw = samples_path.read_text(encoding="utf-8").strip()
            paras = tuple(sample_paragraphs(raw))
        except OSError:
            paras = ()

    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    base = default_voice_profile(samples=paras)
    profile = VoiceProfile(
        version=base.version,
        active_persona=base.active_persona,
        slop_threshold=base.slop_threshold,
        personas=base.personas,
        blacklist=base.blacklist,
        cadence=base.cadence,
        source_articles=(STYLE_SAMPLES_FILE,) if paras else (),
        updated_at=now_iso,
    )
    markdown = format_voice_markdown(profile)
    saved = save_voice_profile(markdown, home_dir=home)
    saved["markdown"] = markdown
    saved["samples_imported"] = len(paras)
    return saved


def _merge_llm_distill(
    base: VoiceProfile,
    persona_id: str,
    payload: dict[str, Any],
) -> VoiceProfile:
    p = base.personas[persona_id]
    tone = str(payload.get("tone") or "").strip() or p.tone

    raw_rules = payload.get("rhetoric_rules")
    rules: list[str] = []
    if isinstance(raw_rules, list):
        for item in raw_rules:
            s = str(item).strip()
            if s:
                rules.append(s)
    final_rules = tuple(rules[:8]) if rules else p.rhetoric_rules

    merged_bl = {k: list(v) for k, v in base.blacklist.items()}
    raw_extra = payload.get("extra_blacklist")
    if isinstance(raw_extra, list):
        extras = [str(w).strip() for w in raw_extra if str(w).strip()]
        if extras:
            existing = {w for words in merged_bl.values() for w in words}
            custom = [w for w in dict.fromkeys(extras) if w not in existing][:8]
            if custom:
                merged_bl.setdefault("custom", []).extend(custom)

    new_persona = VoicePersona(
        id=p.id,
        label=p.label,
        tone=tone,
        sentence_len_target=p.sentence_len_target,
        burstiness_min=p.burstiness_min,
        para_len_max=p.para_len_max,
        rhetoric_rules=final_rules,
        samples=p.samples,
    )
    personas = dict(base.personas)
    personas[persona_id] = new_persona
    return VoiceProfile(
        version=base.version,
        active_persona=base.active_persona,
        slop_threshold=base.slop_threshold,
        personas=personas,
        blacklist={k: tuple(v) for k, v in merged_bl.items()},
        cadence=dict(base.cadence),
        source_articles=base.source_articles,
        updated_at=base.updated_at,
    )


def distill_voice_from_articles(
    article_paths: Sequence[str | Path],
    *,
    persona_id: str = "custom",
    label: str = "个人专栏风格",
    use_ai: bool = True,
    chat_fn: ChatFn | None = None,
    home_dir: Path | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """从 3–10 篇本地 Markdown 文章蒸馏 VOICE.md 预览（绝不自动覆盖现有 VOICE.md）。

    Track 1（纯统计）必跑；Track 2（可选 LLM 修辞提炼）在 AI 未配置或失败时优雅降级
    为 `mode="statistical_only"`。
    """
    _ = home_dir  # 预留参数，蒸馏不落盘
    paths = [Path(p) for p in article_paths]
    if len(paths) < MIN_DISTILL_ARTICLES or len(paths) > MAX_DISTILL_ARTICLES:
        raise VoiceError(
            f"文风蒸馏需要 {MIN_DISTILL_ARTICLES}–{MAX_DISTILL_ARTICLES} 篇文章，当前传入 {len(paths)} 篇"
        )

    articles: list[tuple[str, str]] = []
    for p in paths:
        if not p.is_file():
            raise VoiceError(f"文章不存在: {p}")
        try:
            text = p.read_text(encoding="utf-8")
        except OSError as exc:
            raise VoiceError(f"读取文章失败 {p}: {exc}") from exc
        articles.append((p.name, text))

    ts = updated_at if updated_at is not None else datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    try:
        profile = distill_voice_stats(
            articles,
            persona_id=persona_id,
            label=label,
            updated_at=ts,
        )
    except ValueError as exc:
        raise VoiceError(str(exc)) from exc

    mode = "statistical_only"
    warnings: list[str] = []

    if use_ai and (chat_fn is not None or ai_configured(VOICE_DISTILL_TASK)):
        p_obj = profile.personas[persona_id]
        excerpts = "\n\n".join(
            f"### {name}\n{body.strip()[:_EXCERPT_PER_ARTICLE]}"
            for name, body in articles
        )
        tpl = load_override(VOICE_DISTILL_TASK) or DEFAULT_DISTILL_PROMPT
        prompt = (
            tpl.replace("{{len_lo}}", str(p_obj.sentence_len_target[0]))
            .replace("{{len_hi}}", str(p_obj.sentence_len_target[1]))
            .replace("{{burstiness_min}}", f"{p_obj.burstiness_min:.2f}")
            .replace("{{para_len_max}}", str(p_obj.para_len_max))
            .replace("{{excl_max}}", str(profile.cadence.get("exclamation_per_1k_max", 2.0)))
            .replace("{{excerpts}}", excerpts)
        )
        try:
            res = chat_policed(
                [{"role": "user", "content": prompt}],
                task=VOICE_DISTILL_TASK,
                temperature=0.3,
                cache=False,
                template=tpl,
                chat_fn=chat_fn,
            )
            payload = _extract_json_object(str(res.get("text") or ""))
            if payload is not None:
                profile = _merge_llm_distill(profile, persona_id, payload)
                mode = "hybrid_ai"
            else:
                warnings.append("AI 修辞提炼返回非 JSON，已自动降级为纯统计模式")
        except AIError as exc:
            warnings.append(f"AI 修辞提炼失败，已降级为纯统计模式: {exc}")

    markdown = format_voice_markdown(profile)
    return {
        "ok": True,
        "mode": mode,
        "markdown": markdown,
        "profile": profile_to_dict(profile),
        "warnings": warnings,
    }


def check_slop(
    text: str,
    *,
    persona: str | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """对正文执行确定性 Slop Score 检测（自动加载当前 VOICE.md 黑名单与节奏阈值）。"""
    profile, source, warnings = load_voice_profile_from_home(_resolve_home(home_dir))
    report = score_slop(text, profile, persona=persona)
    resolved = resolve_persona(profile, persona)
    data = report.to_dict()
    data["ok"] = True
    data["voice_source"] = source
    data["persona"] = resolved.id
    if warnings:
        data["warnings"] = list(warnings)
    return data
