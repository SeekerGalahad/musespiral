"""风格块注入件（第十七期 F44 语义扩展，正典 §2.3 infra/ai/habits_inject.py）。

v1（habits_prompt）：改稿习惯 → 系统提示词段，鸭子签名、零 I/O——本函数
逐字节保留。F44 扩展为 style 块：habits 摘要（≤12 条）+ style_samples.md
范文选段（≤3 段），恒定边界标记 <!--style-->…<!--/style--> 包裹，作为
「写作风格要求（个人风格档案）」一节注入六个生成任务的 system prompt。

组装纪律（设计 §三 Q1/Q2）：注入件本身零 I/O 纯文本拼装；两资产由调用方
每次组装现读（core.habits.load_habits + load_style_samples）——infra 不
import 上层模块（正典规则 4），config 仅在 load_style_samples 内懒加载
（profiles.py 同款先例）。两资产全无 → 空串，调用方据此跳过注入不报错。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

# 风格资产文件名（~/.musespiral/ 下，纯本地：永不入 git、永不上云）
STYLE_SAMPLES_FILE = "style_samples.md"

# style 块恒定边界标记（不可见于输出；测试断言与未来按任务开关的锚点）
STYLE_OPEN = "<!--style-->"
STYLE_CLOSE = "<!--/style-->"

# style 块节标题（设计 §一：「写作风格要求（个人风格档案）」一节）
STYLE_HEADER = "写作风格要求（个人风格档案）"

# habits 摘要条数上限（超限截断，取前 12 条）
HABITS_MAX = 12

# 范文选段注入上限（设计 §〇：≤3 段，控 token）
SAMPLES_MAX = 3

# 段落切分：空行分段（与 core.habits._paragraphs 同源语义，本地复用不 import）
_PARA_SPLIT_RE = re.compile(r"\n\s*\n")


def habits_prompt(habits: Iterable[object]) -> str:
    """拼为「用户改稿习惯」提示词段；空列表返回空串（调用方据此跳过注入）。"""
    habits = list(habits)
    if not habits:
        return ""
    lines = ["用户改稿习惯（从历史改稿 diff 中学习，改写时请遵循）："]
    lines.extend(f"- {h.rule}：{h.example}" for h in habits)
    return "\n".join(lines)


def load_style_samples(path: str | Path | None = None) -> str:
    """读取范文资产全文（~/.musespiral/style_samples.md）；缺失/读失败返回空串。

    只读不写；宽容解析与 load_habits 同语义（文件人工可编辑）。
    """
    if path is None:
        from ... import config  # 懒加载（本模块纯函数保持零内部依赖）

        path = config.home_dir() / STYLE_SAMPLES_FILE
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def sample_paragraphs(samples: str, limit: int = SAMPLES_MAX) -> list[str]:
    """范文选段：空行分段后取前 limit 个非注释段。

    整段 HTML 注释（<!-- … -->）跳过——模板说明/维护注释不进提示词，
    未填写的模板因此零注入。
    """
    paras: list[str] = []
    for para in _PARA_SPLIT_RE.split(samples.strip()):
        p = para.strip()
        if not p or (p.startswith("<!--") and p.endswith("-->")):
            continue
        paras.append(p)
    return paras[:limit]


def _samples_section(samples: str) -> str:
    """范文选段子节；无有效段返回空串。"""
    paras = sample_paragraphs(samples)
    if not paras:
        return ""
    head = "范文选段（用户定稿样例，模仿其语气与节奏，不要照抄其中的具体内容）："
    body = "\n\n".join(f"【范文 {i}】{p}" for i, p in enumerate(paras, 1))
    return head + "\n" + body


# compact 模式字符上限（专供 ghost_write：≤150 tokens ≈ ≤220 中英文混合字符）
_COMPACT_MAX_CHARS = 220


def _voice_compact_section(voice_directives: dict[str, Any]) -> str:
    """精简文风块（ghost_write 专用）：tone + Top 2 修辞规则 + 禁用词红线（严格控长）。"""
    parts: list[str] = []
    tone = str(voice_directives.get("tone") or "").strip()
    if tone:
        parts.append(f"语气：{tone[:40]}")
    rules = [str(r).strip() for r in (voice_directives.get("rhetoric_rules") or []) if str(r).strip()]
    if rules:
        top_rules = "；".join(r[:36] for r in rules[:2])
        parts.append(f"规则：{top_rules}")
    blacklist = [str(w).strip() for w in (voice_directives.get("blacklist") or []) if str(w).strip()]
    if blacklist:
        bl_text = "、".join(blacklist[:12])
        parts.append(f"禁用词：{bl_text}")
    if not parts:
        return ""
    body = "\n".join(parts)
    if len(body) > _COMPACT_MAX_CHARS:
        body = body[: _COMPACT_MAX_CHARS - 1] + "…"
    return body


def _voice_full_section(voice_directives: dict[str, Any]) -> str:
    """完整 VOICE.md 结构化指令节（零上探，仅消费纯 dict）。"""
    lines: list[str] = []
    label = str(voice_directives.get("label") or "").strip()
    tone = str(voice_directives.get("tone") or "").strip()
    if label or tone:
        head = f"文风人设（{label}）：" if label else "文风人设："
        lines.append(f"{head}{tone}" if tone else head.rstrip("："))

    len_target = voice_directives.get("sentence_len_target")
    burstiness = voice_directives.get("burstiness_min")
    para_max = voice_directives.get("para_len_max")
    rhythm_bits: list[str] = []
    if isinstance(len_target, (list, tuple)) and len(len_target) >= 2:
        rhythm_bits.append(f"推荐句长 {len_target[0]}–{len_target[1]} 字")
    if isinstance(burstiness, (int, float)) and burstiness > 0:
        rhythm_bits.append(f"长短句交替（CV ≥ {burstiness:.2f}）")
    if isinstance(para_max, int) and para_max > 0:
        rhythm_bits.append(f"单段 ≤ {para_max} 字")
    if rhythm_bits:
        lines.append("节奏目标：" + "；".join(rhythm_bits))

    rules = [str(r).strip() for r in (voice_directives.get("rhetoric_rules") or []) if str(r).strip()]
    if rules:
        lines.append("修辞规则：")
        lines.extend(f"- {r}" for r in rules[:8])

    blacklist = [str(w).strip() for w in (voice_directives.get("blacklist") or []) if str(w).strip()]
    if blacklist:
        lines.append("禁用词红线（严禁出现）：" + "、".join(blacklist[:30]))

    samples = [str(s).strip() for s in (voice_directives.get("samples") or []) if str(s).strip()]
    if samples:
        lines.append("代表范文（模仿节奏与体感，勿照抄内容）：")
        lines.extend(f"【范文 {i}】{s}" for i, s in enumerate(samples[:2], 1))

    return "\n".join(lines)


def style_block(
    habits: Iterable[object],
    samples: str = "",
    *,
    voice_directives: dict[str, Any] | None = None,
    compact: bool = False,
) -> str:
    """组装 style 块：优先渲染 VOICE.md 结构化指令，否则回退 habits（≤12）+ 范文（≤3）。

    恒定边界标记包裹；全部资产为空时返回空串，调用方据此不注入不报错。
    """
    if voice_directives:
        if compact:
            compact_part = _voice_compact_section(voice_directives)
            if not compact_part:
                return ""
            return f"{STYLE_OPEN}\n{compact_part}\n{STYLE_CLOSE}"
        voice_part = _voice_full_section(voice_directives)
        habit_part = habits_prompt(list(habits)[:HABITS_MAX])
        if not voice_part and not habit_part:
            return ""
        lines = [STYLE_OPEN, STYLE_HEADER]
        if voice_part:
            lines += ["", voice_part]
        if habit_part:
            lines += ["", habit_part]
        lines.append(STYLE_CLOSE)
        return "\n".join(lines)

    if compact:
        # 无 VOICE.md 时 compact 模式只做轻量回退（取前 2 条习惯，控长）
        habit_list = list(habits)[:2]
        if not habit_list:
            return ""
        compact_habits = "；".join(f"{h.rule}" for h in habit_list)[:_COMPACT_MAX_CHARS]
        return f"{STYLE_OPEN}\n写作习惯：{compact_habits}\n{STYLE_CLOSE}"

    habit_part = habits_prompt(list(habits)[:HABITS_MAX])
    sample_part = _samples_section(samples)
    if not habit_part and not sample_part:
        return ""
    lines = [STYLE_OPEN, STYLE_HEADER]
    if habit_part:
        lines += ["", habit_part]
    if sample_part:
        lines += ["", sample_part]
    lines.append(STYLE_CLOSE)
    return "\n".join(lines)
