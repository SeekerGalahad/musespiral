"""确定性、零 LLM 成本的 Slop Score（AI 味检测器，B4，L1 Domain 纯层）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §2.3。

5 维确定性计分公式（总分 0–100，越高越像 AI）：
  - D1. 黑名单词密度（权重上限 35）
  - D2. 句长单调度 Low Burstiness（权重上限 25）
  - D3. 排比与模板列表泛滥（权重上限 15）
  - D4. AI 总结腔 / 道德升华结尾（权重上限 15）
  - D5. 空洞填充与标点失衡（权重上限 10）

红线：纯 stdlib + VoiceProfile，零 LLM 调用、零网络、零数据库，万字正文实测 <15ms。
质检分级：0–20 CLEAN，21–threshold MILD，>threshold SLOP；接入 checks.py 恒为 PASS/WARN，绝不 FAIL。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Literal

from ..style.voice import (
    BUILTIN_BLACKLIST,
    DEFAULT_CADENCE,
    DEFAULT_SLOP_THRESHOLD,
    VoiceProfile,
    resolve_persona,
)

BUILTIN_SLOP_WORDS: dict[str, tuple[str, ...]] = BUILTIN_BLACKLIST

FILLER_WORDS: tuple[str, ...] = (
    "值得注意的是",
    "不可否认",
    "众所周知",
    "显而易见",
    "换句话说",
)

_AI_ENDING_RE = re.compile(
    r"总而言之|综上所述|归根结底|未来已来|让我们拭目以待|这不仅是.{2,20}更是"
)
_BOLD_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+\*\*[^*\n]{1,30}\*\*\s*[：:]")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
_H2_RE = re.compile(r"^\s*##\s+")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;]+")
_STRIP_MD_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+\.|>+)\s*")
_NON_CONTENT_RE = re.compile(r"[\s*_~#>\[\]()\"'“”‘’《》【】、，,.:：—\-]+")

_TRICOLON_GROUPS: tuple[tuple[str, tuple[str, str, str]], ...] = (
    ("首先/其次/最后", ("首先", "其次", "最后")),
    ("第一/第二/第三", ("第一", "第二", "第三")),
    ("不仅/而且/更", ("不仅", "而且", "更")),
    ("一方面/另一方面/此外", ("一方面", "另一方面", "此外")),
)


@dataclass(frozen=True)
class SlopHit:
    rule_id: str          # "blacklist" | "low_burstiness" | "parallel_list" | "ai_ending" | "filler"
    severity: Literal["info", "warn"]
    line_start: int       # 1-based line number
    line_end: int
    snippet: str
    detail: str
    suggestion: str


@dataclass(frozen=True)
class SlopReport:
    score: int            # 0..100
    grade: Literal["CLEAN", "MILD", "SLOP"]
    threshold: int
    dimensions: dict[str, int]
    metrics: dict[str, float]
    hits: tuple[SlopHit, ...]

    def to_dict(self) -> dict[str, Any]:
        """转为 JSON 可序列化 dict（供 Service / Studio / MCP 共用）。"""
        return {
            "score": self.score,
            "grade": self.grade,
            "threshold": self.threshold,
            "dimensions": dict(self.dimensions),
            "metrics": dict(self.metrics),
            "hits": [
                {
                    "rule_id": h.rule_id,
                    "severity": h.severity,
                    "line_start": h.line_start,
                    "line_end": h.line_end,
                    "snippet": h.snippet,
                    "detail": h.detail,
                    "suggestion": h.suggestion,
                }
                for h in self.hits
            ],
        }


def _strip_inline_artifacts(line: str) -> str:
    """剥离行内反引号、图片 URL、链接 URL（保留链接锚文本）与裸 URL。"""
    s = _INLINE_CODE_RE.sub(" ", line)
    s = _IMAGE_RE.sub(r"\1", s)
    s = _LINK_RE.sub(r"\1", s)
    s = _URL_RE.sub(" ", s)
    return s


def _preprocess_lines(text: str) -> list[tuple[int, str, str]]:
    """预处理全文 → `[(lineno, raw_line, clean_line), ...]`。

    跳过 YAML frontmatter 与围栏代码块（``` / ~~~ 同符号开闭，与 banned_words.py 同口径），
    严格保留原始 1-based 行号。
    """
    raw_lines = text.splitlines()
    start_idx = 0
    # 跳过开头 YAML frontmatter
    if raw_lines and raw_lines[0].strip() == "---":
        for i in range(1, len(raw_lines)):
            if raw_lines[i].strip() == "---":
                start_idx = i + 1
                break

    out: list[tuple[int, str, str]] = []
    fence: str | None = None
    for idx in range(start_idx, len(raw_lines)):
        lineno = idx + 1
        raw = raw_lines[idx]
        stripped = raw.strip()
        if fence is None and (stripped.startswith("```") or stripped.startswith("~~~")):
            fence = "```" if stripped.startswith("```") else "~~~"
            continue
        if fence is not None and stripped.startswith(fence):
            fence = None
            continue
        if fence is not None:
            continue
        out.append((lineno, raw, _strip_inline_artifacts(raw)))
    return out


def _merged_blacklist(profile: VoiceProfile | None) -> list[tuple[str, str]]:
    """合并内置与用户黑名单，返回按词长降序排列的 `(word, category)` 列表。"""
    word_to_cat: dict[str, str] = {}
    for cat, words in BUILTIN_SLOP_WORDS.items():
        for w in words:
            if w and w not in word_to_cat:
                word_to_cat[w] = cat
    if profile is not None:
        for cat, words in profile.blacklist.items():
            for w in words:
                if w:
                    word_to_cat[w] = cat
    items = list(word_to_cat.items())
    items.sort(key=lambda kv: (len(kv[0]), kv[0]), reverse=True)
    return items


def _snippet(text: str, limit: int = 80) -> str:
    s = " ".join(text.strip().split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _extract_sentences(lines: list[tuple[int, str, str]]) -> list[tuple[int, str, int]]:
    """从预处理行提取有效句子 `[(lineno, text, eff_len), ...]`（跳过标题行与 <4 字短句）。"""
    sentences: list[tuple[int, str, int]] = []
    for lineno, raw, clean in lines:
        if not clean.strip() or _HEADING_RE.match(raw):
            continue
        body = _STRIP_MD_PREFIX_RE.sub("", clean).strip()
        if not body:
            continue
        for seg in _SENTENCE_SPLIT_RE.split(body):
            seg_s = seg.strip()
            if not seg_s:
                continue
            eff = len(_NON_CONTENT_RE.sub("", seg_s))
            if eff >= 4:
                sentences.append((lineno, seg_s, eff))
    return sentences


def _extract_paragraphs(
    lines: list[tuple[int, str, str]],
) -> tuple[list[tuple[int, int, str]], list[tuple[int, int, str]]]:
    """按空行/标题分段 → `(all_non_heading_paras, h2_last_paras)`。"""
    paras: list[tuple[int, int, str]] = []
    h2_last: list[tuple[int, int, str]] = []

    buf_start: int | None = None
    buf_end: int = 0
    buf_texts: list[str] = []
    prev_lineno: int | None = None

    def flush() -> None:
        nonlocal buf_start, buf_end, buf_texts
        if buf_start is not None and buf_texts:
            paras.append((buf_start, buf_end, "\n".join(buf_texts)))
        buf_start = None
        buf_end = 0
        buf_texts = []

    for lineno, raw, clean in lines:
        if _HEADING_RE.match(raw):
            flush()
            if _H2_RE.match(raw) and paras:
                h2_last.append(paras[-1])
            prev_lineno = lineno
            continue
        if not clean.strip():
            flush()
            prev_lineno = lineno
            continue
        # 若行号不连续（跨过代码块），先切段
        if prev_lineno is not None and lineno > prev_lineno + 1:
            flush()
        if buf_start is None:
            buf_start = lineno
        buf_end = lineno
        buf_texts.append(clean.strip())
        prev_lineno = lineno

    flush()
    return paras, h2_last


def score_slop(
    text: str,
    profile: VoiceProfile | None = None,
    *,
    persona: str | None = None,
) -> SlopReport:
    """计算正文确定性 Slop Score（0–100，零 LLM 成本）。"""
    threshold = profile.slop_threshold if profile is not None else DEFAULT_SLOP_THRESHOLD
    cadence = profile.cadence if profile is not None else DEFAULT_CADENCE
    if profile is not None:
        active_p = resolve_persona(profile, persona)
        burstiness_min = active_p.burstiness_min
    else:
        burstiness_min = 0.36

    max_bold_bullets = int(cadence.get("max_consecutive_bold_bullets", 3) or 3)
    excl_max = float(cadence.get("exclamation_per_1k_max", 2.0))

    lines = _preprocess_lines(text or "")
    total_chars = sum(len(_NON_CONTENT_RE.sub("", clean)) for _, _, clean in lines)
    hits: list[SlopHit] = []

    # ── D1. 黑名单词密度（上限 35）──────────────────────────────────────
    bl_words = _merged_blacklist(profile)
    bl_hit_count = 0
    for lineno, _raw, clean in lines:
        if not clean.strip():
            continue
        rest = clean
        for word, cat in bl_words:
            if word in rest:
                bl_hit_count += 1
                hits.append(
                    SlopHit(
                        rule_id="blacklist",
                        severity="warn",
                        line_start=lineno,
                        line_end=lineno,
                        snippet=_snippet(clean),
                        detail=f"命中黑名单词「{word}」（分类: {cat}）",
                        suggestion=f"删去「{word}」或改用具体动词/可验证事实描述",
                    )
                )
                rest = rest.replace(word, "\x00" * len(word))

    denom_1k = max(total_chars / 1000.0, 0.5)
    bl_rate = bl_hit_count / denom_1k
    d1 = min(35, round(bl_rate * 7.0))

    # ── D2. 句长单调度 Low Burstiness（上限 25）─────────────────────────
    sentences = _extract_sentences(lines)
    mean_len = 0.0
    cv = 0.0
    d2 = 0
    if len(sentences) >= 8:
        lengths = [s[2] for s in sentences]
        mean_len = sum(lengths) / len(lengths)
        variance = sum((x - mean_len) ** 2 for x in lengths) / len(lengths)
        std_len = math.sqrt(variance)
        cv = (std_len / mean_len) if mean_len > 0 else 0.0
        if burstiness_min > 0 and cv < burstiness_min:
            d2 = min(25, round((burstiness_min - cv) / burstiness_min * 38.0))

        # 扫描连续 >= 5 句长度落在 [mean-4, mean+4] 的机械段落
        run_start = 0
        found_run = False
        n_sent = len(sentences)
        while run_start < n_sent:
            if abs(sentences[run_start][2] - mean_len) <= 4.0:
                run_end = run_start
                while run_end + 1 < n_sent and abs(sentences[run_end + 1][2] - mean_len) <= 4.0:
                    run_end += 1
                if run_end - run_start + 1 >= 5:
                    found_run = True
                    l_start = sentences[run_start][0]
                    l_end = sentences[run_end][0]
                    run_lens = [sentences[k][2] for k in range(run_start, run_end + 1)]
                    run_mean = sum(run_lens) / len(run_lens)
                    run_std = math.sqrt(
                        sum((x - run_mean) ** 2 for x in run_lens) / len(run_lens)
                    )
                    run_cv = (run_std / run_mean) if run_mean > 0 else 0.0
                    hits.append(
                        SlopHit(
                            rule_id="low_burstiness",
                            severity="warn" if d2 >= 10 else "info",
                            line_start=l_start,
                            line_end=l_end,
                            snippet=_snippet(sentences[run_start][1]),
                            detail=(
                                f"连续 {run_end - run_start + 1} 句长度趋同"
                                f"（均长 {run_mean:.1f} 字，CV={run_cv:.2f}）"
                            ),
                            suggestion="打散等长句式：合并相邻过渡句，并用 ≤12 字短句收束关键结论",
                        )
                    )
                run_start = run_end + 1
            else:
                run_start += 1

        if d2 > 0 and not found_run:
            hits.append(
                SlopHit(
                    rule_id="low_burstiness",
                    severity="warn" if d2 >= 10 else "info",
                    line_start=sentences[0][0],
                    line_end=sentences[-1][0],
                    snippet=_snippet(sentences[0][1]),
                    detail=(
                        f"全文句长变异系数偏低（CV={cv:.2f} < 目标 {burstiness_min:.2f}，"
                        f"均长 {mean_len:.1f} 字）"
                    ),
                    suggestion="增加长短句落差：解释原理用中长句，判断与转折用短句定音",
                )
            )
    elif sentences:
        mean_len = sum(s[2] for s in sentences) / len(sentences)

    # ── D3. 排比与模板列表泛滥（上限 15）────────────────────────────────
    d3 = 0
    # ① 连续 >= max_bold_bullets 个 **粗体短语**： 列表项
    i = 0
    while i < len(lines):
        if _BOLD_BULLET_RE.match(lines[i][1]):
            j = i
            while j + 1 < len(lines) and _BOLD_BULLET_RE.match(lines[j + 1][1]):
                j += 1
            count = j - i + 1
            if count >= max_bold_bullets:
                d3 += 4
                hits.append(
                    SlopHit(
                        rule_id="parallel_list",
                        severity="warn",
                        line_start=lines[i][0],
                        line_end=lines[j][0],
                        snippet=_snippet(lines[i][2]),
                        detail=f"连续 {count} 条「**粗体短语**：」模板列表项",
                        suggestion="改写为自然段叙述，或仅保留最关键 1–2 项展开例证",
                    )
                )
            i = j + 1
        else:
            i += 1

    # ② 连续 >= 3 句同构排比前缀（首先/其次/最后、第一/第二/第三、不仅/而且/更 等）
    paras, h2_last_paras = _extract_paragraphs(lines)
    # 同时在连续句子窗口与整段中检测三连排比
    detected_tricolon_lines: set[tuple[int, str]] = set()
    for p_start, p_end, p_text in paras:
        for label, markers in _TRICOLON_GROUPS:
            pos0 = p_text.find(markers[0])
            if pos0 == -1:
                continue
            pos1 = p_text.find(markers[1], pos0 + len(markers[0]))
            if pos1 == -1:
                continue
            pos2 = p_text.find(markers[2], pos1 + len(markers[1]))
            if pos2 == -1:
                continue
            key = (p_start, label)
            if key not in detected_tricolon_lines:
                detected_tricolon_lines.add(key)
                d3 += 5
                hits.append(
                    SlopHit(
                        rule_id="parallel_list",
                        severity="warn",
                        line_start=p_start,
                        line_end=p_end,
                        snippet=_snippet(p_text),
                        detail=f"命中三连同构排比模板「{label}」",
                        suggestion="打破三段式机械衔接，直接按因果或重要度展开论点",
                    )
                )

    # 跨连续段落的三连排比（如连续三段分别以「首先」「其次」「最后」或「第一」「第二」「第三」开头）
    for idx in range(len(paras) - 2):
        p0, p1, p2 = paras[idx], paras[idx + 1], paras[idx + 2]
        t0, t1, t2 = p0[2].lstrip(), p1[2].lstrip(), p2[2].lstrip()
        for label, markers in _TRICOLON_GROUPS:
            if t0.startswith(markers[0]) and t1.startswith(markers[1]) and t2.startswith(markers[2]):
                key = (p0[0], label)
                if key not in detected_tricolon_lines:
                    detected_tricolon_lines.add(key)
                    d3 += 5
                    hits.append(
                        SlopHit(
                            rule_id="parallel_list",
                            severity="warn",
                            line_start=p0[0],
                            line_end=p2[1],
                            snippet=_snippet(t0),
                            detail=f"连续三段命中同构排比前缀「{label}」",
                            suggestion="去掉机械序号过渡，用真实逻辑转折连接段落",
                        )
                    )
    d3 = min(15, d3)

    # ── D4. AI 总结腔 / 道德升华结尾（上限 15）──────────────────────────
    d4 = 0
    final_paras = paras[-2:] if paras else []
    final_starts = {p[0] for p in final_paras}

    for p_start, p_end, p_text in final_paras:
        m = _AI_ENDING_RE.search(p_text)
        if m:
            d4 += 10
            hits.append(
                SlopHit(
                    rule_id="ai_ending",
                    severity="warn",
                    line_start=p_start,
                    line_end=p_end,
                    snippet=_snippet(p_text),
                    detail=f"文末段落命中 AI 总结腔「{m.group(0)}」",
                    suggestion="直接收在具体判断、实测结论或留白，删去总结升华句",
                )
            )
            break  # 末两段计一次 +10

    seen_h2_starts: set[int] = set()
    for p_start, p_end, p_text in h2_last_paras:
        if p_start in final_starts or p_start in seen_h2_starts:
            continue
        m = _AI_ENDING_RE.search(p_text)
        if m:
            seen_h2_starts.add(p_start)
            d4 += 5
            hits.append(
                SlopHit(
                    rule_id="ai_ending",
                    severity="warn",
                    line_start=p_start,
                    line_end=p_end,
                    snippet=_snippet(p_text),
                    detail=f"小节末段命中总结腔「{m.group(0)}」",
                    suggestion="删去小节末机械总结句，让论据本身收尾",
                )
            )
    d4 = min(15, d4)

    # ── D5. 空洞填充与标点失衡（上限 10）────────────────────────────────
    filler_count = 0
    excl_count = 0
    first_excl_line = 1
    for lineno, _raw, clean in lines:
        if not clean.strip():
            continue
        c_excl = clean.count("！") + clean.count("!")
        if c_excl > 0 and excl_count == 0:
            first_excl_line = lineno
        excl_count += c_excl
        for fw in FILLER_WORDS:
            if fw in clean:
                filler_count += 1
                hits.append(
                    SlopHit(
                        rule_id="filler",
                        severity="info",
                        line_start=lineno,
                        line_end=lineno,
                        snippet=_snippet(clean),
                        detail=f"空洞过渡词「{fw}」",
                        suggestion=f"直接删除「{fw}」，从主语和事实起句",
                    )
                )

    filler_rate = filler_count / denom_1k
    excl_rate = excl_count / denom_1k
    d5_filler = min(6, round(filler_rate * 2.5))
    d5_excl = 0
    if excl_rate > excl_max and excl_count >= 2:
        d5_excl = min(4, max(1, round((excl_rate - excl_max) * 1.5)))
        hits.append(
            SlopHit(
                rule_id="filler",
                severity="info",
                line_start=first_excl_line,
                line_end=first_excl_line,
                snippet=f"全文共 {excl_count} 个感叹号",
                detail=f"感叹号密度偏高（{excl_rate:.1f}/千字 > 上限 {excl_max:.1f}）",
                suggestion="将非必要感叹号改为句号，保持叙述克制",
            )
        )
    d5 = min(10, d5_filler + d5_excl)

    # ── 汇总与分级 ──────────────────────────────────────────────────────
    total_score = min(100, d1 + d2 + d3 + d4 + d5)
    grade: Literal["CLEAN", "MILD", "SLOP"]
    if total_score <= 20:
        grade = "CLEAN"
    elif total_score <= threshold:
        grade = "MILD"
    else:
        grade = "SLOP"

    return SlopReport(
        score=total_score,
        grade=grade,
        threshold=threshold,
        dimensions={
            "blacklist": d1,
            "low_burstiness": d2,
            "parallel_list": d3,
            "ai_ending": d4,
            "filler": d5,
        },
        metrics={
            "chars": float(total_chars),
            "sentences": float(len(sentences)),
            "mean_len": round(mean_len, 2),
            "cv": round(cv, 4),
            "blacklist_per_1k": round(bl_rate, 2),
            "exclamation_per_1k": round(excl_rate, 2),
        },
        hits=tuple(hits),
    )
