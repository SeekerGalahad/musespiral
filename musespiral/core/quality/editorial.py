"""多 Agent 对抗式编审委员会领域模型与纯计算内核（B5，L1 Domain 纯层，零 I/O 库）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §3.2。

核心职责（纯函数 + 不可变数据结构）：
  - `EditorialAnnotation` 结构化批注模型（1-based 闭区间 LF 行号 `[line_start, line_end]`）
  - `reanchor_annotation()`：±3 行窗口精确子串重锚；未命中降为 `anchor_confidence="approx"` 并清空 `suggested_replacement`
  - `slop_report_to_annotations()`：将 B4 确定性 `SlopReport` 转为 `style_editor` 批注（零 LLM 100% 可用）
  - `deterministic_factcheck_annotations()`：零 LLM 事实核查降级（死引用扫描 + 数字/年份/百分比断言子串核验）
  - `deduplicate_and_sort_annotations()`：确定性去重与排序
  - `build_hunk_patch()`：校验 `body_sha256` 乐观锁与区间无重叠，将 1-based 闭区间 `[line_start, line_end]`
    转为 Tier A3 `POST /api/article/apply`（`source="editorial", scope="hunks"`）标准的 0-based 半开区间
    `[line_start - 1, line_end)` 并按 `old_start` 严格升序输出。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..content.citations import CitationToken
from .slop import SlopReport

EDITORIAL_SCHEMA_VERSION = 1

EDITORIAL_ROLES: tuple[str, ...] = (
    "fact_checker",
    "devils_advocate",
    "style_editor",
)

ROLE_VERDICTS: dict[str, tuple[str, ...]] = {
    "fact_checker": ("VERIFIED", "UNSUPPORTED", "CONTRADICTED"),
    "devils_advocate": ("LOGIC_GAP", "COUNTER_ARG", "UNPROVEN_PREMISE"),
    "style_editor": ("SLOP", "VOICE_DRIFT", "WORDY"),
}

SEVERITIES: tuple[str, ...] = ("high", "medium", "low")
RESOLUTIONS: tuple[str, ...] = ("pending", "accepted", "rejected", "dismissed")

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_CLAIM_NUM_RE = re.compile(
    r"(?:(?:19|20)\d{2}\s*年|\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*(?:倍|万|亿|ms|毫秒|秒|GB|MB|KB|TB))"
)


class EditorialConflictError(ValueError):
    """乐观锁 body_sha256 不匹配或同文章并发编审冲突（表现层映射 HTTP 409 Conflict）。"""


class EditorialOverlapError(ValueError):
    """选中批注行区间存在重叠（表现层映射 HTTP 400 Bad Request）。"""


@dataclass(frozen=True)
class EditorialAnnotation:
    """单条行锚定编审批注（与 Doc 03 §3.2.4 Schema 严格对齐）。"""

    id: str
    hunk_id: str
    role: str
    verdict: str
    severity: str
    line_start: int
    line_end: int
    anchor_confidence: str  # "exact" | "approx"
    original_snippet: str
    comment: str
    evidence_refs: tuple[str, ...] = ()
    suggested_replacement: str | None = None
    source: str = "llm"  # "llm" | "deterministic"
    resolution: str = "pending"  # "pending" | "accepted" | "rejected" | "dismissed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "hunk_id": self.hunk_id,
            "role": self.role,
            "verdict": self.verdict,
            "severity": self.severity,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "anchor_confidence": self.anchor_confidence,
            "original_snippet": self.original_snippet,
            "comment": self.comment,
            "evidence_refs": list(self.evidence_refs),
            "suggested_replacement": self.suggested_replacement,
            "source": self.source,
            "resolution": self.resolution,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> EditorialAnnotation:
        refs = raw.get("evidence_refs")
        evidence = tuple(str(x) for x in refs) if isinstance(refs, (list, tuple)) else ()
        repl = raw.get("suggested_replacement")
        return cls(
            id=str(raw.get("id") or ""),
            hunk_id=str(raw.get("hunk_id") or ""),
            role=str(raw.get("role") or ""),
            verdict=str(raw.get("verdict") or ""),
            severity=str(raw.get("severity") or "medium"),
            line_start=int(raw.get("line_start") or 1),
            line_end=int(raw.get("line_end") or raw.get("line_start") or 1),
            anchor_confidence=str(raw.get("anchor_confidence") or "approx"),
            original_snippet=str(raw.get("original_snippet") or ""),
            comment=str(raw.get("comment") or ""),
            evidence_refs=evidence,
            suggested_replacement=str(repl) if isinstance(repl, str) else None,
            source=str(raw.get("source") or "llm"),
            resolution=str(raw.get("resolution") or "pending"),
        )


def normalize_lf(text: str) -> str:
    return (text or "").replace("\r\n", "\n")


def compute_body_sha256(body: str) -> str:
    """计算 LF 归一化正文的 SHA-256 十六进制摘要（与 article_apply.body_sha256 同口径）。"""
    return hashlib.sha256(normalize_lf(body).encode("utf-8")).hexdigest()


def make_annotation_id(role: str, line_start: int, line_end: int, comment: str) -> str:
    digest = hashlib.sha256(f"{role}|{line_start}|{line_end}|{comment}".encode("utf-8")).hexdigest()[:10]
    return f"ed_{digest}"


def make_hunk_id(line_start: int, line_end: int, original_snippet: str) -> str:
    digest = hashlib.sha256(f"{line_start}|{line_end}|{original_snippet}".encode("utf-8")).hexdigest()[:4]
    return f"hunk_{line_start:04d}_{line_end:04d}_{digest}"


def _clamp_line_range(line_start: int, line_end: int, total_lines: int) -> tuple[int, int]:
    if total_lines <= 0:
        return 1, 1
    lo = max(1, min(total_lines, int(line_start)))
    hi = max(lo, min(total_lines, int(line_end)))
    return lo, hi


def reanchor_annotation(
    body_lines: Sequence[str],
    line_start: int,
    line_end: int,
    original_snippet: str,
    suggested_replacement: str | None = None,
    *,
    window: int = 3,
) -> tuple[int, int, str, str | None]:
    """行号重锚算法（±window 行窗口内精确子串对齐）。

    - 命中：返回修正后的 `(new_start, new_end, "exact", suggested_replacement)`；
    - 未命中或 `original_snippet` 为空：返回夹紧后的 `(clamped_start, clamped_end, "approx", None)`，
      显式禁止自动生成 `suggested_replacement`（防止错位替换破坏正文）。
    """
    total = len(body_lines)
    if total == 0:
        return 1, 1, "approx", None

    lo, hi = _clamp_line_range(line_start, line_end, total)
    snippet = normalize_lf(original_snippet).strip("\n")
    if not snippet.strip():
        return lo, hi, "approx", None

    # 1) 先查原声明区间是否已精确命中
    exact_chunk = "\n".join(body_lines[lo - 1 : hi])
    if snippet in exact_chunk:
        return lo, hi, "exact", suggested_replacement

    # 2) 在 [max(1, lo - window), min(total, hi + window)] 窗口内搜索（支持单行与多行片段）
    win_start = max(1, lo - window)
    win_end = min(total, hi + window)
    snip_lines = snippet.splitlines()
    span_len = len(snip_lines)

    # 优先按与原始 lo 距离最近的候选匹配
    candidates: list[tuple[int, int, int]] = []  # (distance, start_1based, end_1based)
    if span_len == 1:
        for line_no in range(win_start, win_end + 1):
            if snippet in body_lines[line_no - 1]:
                candidates.append((abs(line_no - lo), line_no, line_no))
    else:
        for start_no in range(win_start, win_end - span_len + 2):
            chunk = "\n".join(body_lines[start_no - 1 : start_no - 1 + span_len])
            if snippet in chunk:
                candidates.append((abs(start_no - lo), start_no, start_no + span_len - 1))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1]))
        _, matched_start, matched_end = candidates[0]
        return matched_start, matched_end, "exact", suggested_replacement

    # 未命中：降级 approx 并剥离 suggested_replacement
    return lo, hi, "approx", None


def normalize_llm_annotation(
    raw: Mapping[str, Any],
    *,
    role: str,
    body_lines: Sequence[str],
) -> EditorialAnnotation | None:
    """将单条 LLM 原始 JSON 对象校验、重锚并规范化为 `EditorialAnnotation`。"""
    if not isinstance(raw, Mapping):
        return None
    comment = str(raw.get("comment") or "").strip()
    if not comment:
        return None

    allowed_verdicts = ROLE_VERDICTS.get(role, ())
    verdict = str(raw.get("verdict") or "").strip().upper()
    if verdict not in allowed_verdicts:
        verdict = allowed_verdicts[0] if allowed_verdicts else "UNSUPPORTED"

    severity = str(raw.get("severity") or "medium").strip().lower()
    if severity not in SEVERITIES:
        severity = "medium"

    raw_start = raw.get("line_start", 1)
    raw_end = raw.get("line_end", raw_start)
    try:
        ls = int(raw_start)
        le = int(raw_end)
    except (TypeError, ValueError):
        ls, le = 1, 1

    snippet = str(raw.get("original_snippet") or "")
    raw_repl = raw.get("suggested_replacement")
    repl_opt = str(raw_repl) if isinstance(raw_repl, str) and raw_repl != "" else None

    new_lo, new_hi, confidence, final_repl = reanchor_annotation(
        body_lines, ls, le, snippet, repl_opt
    )
    if not snippet and 1 <= new_lo <= len(body_lines):
        snippet = "\n".join(body_lines[new_lo - 1 : new_hi])

    raw_refs = raw.get("evidence_refs")
    refs: tuple[str, ...] = ()
    if isinstance(raw_refs, list):
        refs = tuple(str(x).strip() for x in raw_refs if str(x).strip())

    return EditorialAnnotation(
        id=make_annotation_id(role, new_lo, new_hi, comment),
        hunk_id=make_hunk_id(new_lo, new_hi, snippet),
        role=role,
        verdict=verdict,
        severity=severity,
        line_start=new_lo,
        line_end=new_hi,
        anchor_confidence=confidence,
        original_snippet=snippet,
        comment=comment,
        evidence_refs=refs,
        suggested_replacement=final_repl,
        source="llm",
        resolution="pending",
    )


def slop_report_to_annotations(
    slop_report: SlopReport,
    body_lines: Sequence[str],
) -> list[EditorialAnnotation]:
    """将确定性 `SlopReport` 命中项转换为标准 `style_editor` 批注（零 LLM 100% 可用）。"""
    out: list[EditorialAnnotation] = []
    total = len(body_lines)
    for hit in slop_report.hits:
        lo, hi = _clamp_line_range(hit.line_start, hit.line_end, total)
        snippet = hit.snippet or ("\n".join(body_lines[lo - 1 : hi]) if total > 0 else "")
        severity = "high" if hit.rule_id in ("ai_ending", "blacklist") and hit.severity == "warn" else (
            "medium" if hit.severity == "warn" else "low"
        )
        comment = f"{hit.detail}（建议：{hit.suggestion}）" if hit.suggestion else hit.detail
        out.append(
            EditorialAnnotation(
                id=make_annotation_id("style_editor", lo, hi, comment),
                hunk_id=make_hunk_id(lo, hi, snippet),
                role="style_editor",
                verdict="SLOP",
                severity=severity,
                line_start=lo,
                line_end=hi,
                anchor_confidence="exact" if total > 0 else "approx",
                original_snippet=snippet,
                comment=comment,
                evidence_refs=(),
                suggested_replacement=None,
                source="deterministic",
                resolution="pending",
            )
        )
    return out


def deterministic_factcheck_annotations(
    body: str,
    citations: Sequence[CitationToken],
    bound_sources: Mapping[str, Any],
    material_texts: Mapping[str, str],
) -> list[EditorialAnnotation]:
    """零 LLM 事实核查降级（Doc 03 §3.2.2）：

    ① 扫描所有 `[@src_id]` 是否死链（未在绑定源与素材库命中）；
    ② 若存在绑定素材正文，提取正文中的数字/年份/百分比断言，在绑定素材中做精确子串匹配，
       无命中标 `UNSUPPORTED`（comment 注明 `deterministic`）。
    """
    lines = normalize_lf(body).splitlines()
    total = len(lines)
    known_ids = set(bound_sources.keys()) | set(material_texts.keys())
    out: list[EditorialAnnotation] = []

    # ① 死引用检测
    for tok in citations:
        if tok.src_id not in known_ids:
            lo, hi = _clamp_line_range(tok.line, tok.line, total)
            snippet = lines[lo - 1] if 1 <= lo <= total else tok.token
            comment = f"引用令牌 {tok.token} 未在绑定素材中找到对应来源 (deterministic)"
            out.append(
                EditorialAnnotation(
                    id=make_annotation_id("fact_checker", lo, hi, comment),
                    hunk_id=make_hunk_id(lo, hi, snippet),
                    role="fact_checker",
                    verdict="UNSUPPORTED",
                    severity="high",
                    line_start=lo,
                    line_end=hi,
                    anchor_confidence="exact" if total > 0 else "approx",
                    original_snippet=snippet,
                    comment=comment,
                    evidence_refs=(tok.src_id,),
                    suggested_replacement=None,
                    source="deterministic",
                    resolution="pending",
                )
            )

    # ② 数字/年份/百分比断言精确子串核验（仅当已绑定素材正文非空时执行）
    corpus = "\n".join(text for text in material_texts.values() if text)
    if corpus:
        in_fence = False
        fence_char = ""
        fence_len = 0
        for idx, raw_line in enumerate(lines):
            lineno = idx + 1
            fm = _FENCE_RE.match(raw_line)
            if fm:
                marker = fm.group(1)
                if not in_fence:
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue
                if marker[0] == fence_char and len(marker) >= fence_len and raw_line.strip() == marker:
                    in_fence = False
                    fence_char = ""
                    fence_len = 0
                    continue
            if in_fence:
                continue
            cleaned = _INLINE_CODE_RE.sub(" ", raw_line)
            seen_in_line: set[str] = set()
            for m in _CLAIM_NUM_RE.finditer(cleaned):
                claim = m.group(0).strip()
                norm_claim = re.sub(r"\s+", "", claim)
                if norm_claim in seen_in_line:
                    continue
                seen_in_line.add(norm_claim)
                if claim not in corpus and norm_claim not in corpus:
                    comment = f"数值断言「{claim}」未在已绑定素材正文中找到对应出处 (deterministic)"
                    out.append(
                        EditorialAnnotation(
                            id=make_annotation_id("fact_checker", lineno, lineno, comment),
                            hunk_id=make_hunk_id(lineno, lineno, raw_line),
                            role="fact_checker",
                            verdict="UNSUPPORTED",
                            severity="medium",
                            line_start=lineno,
                            line_end=lineno,
                            anchor_confidence="exact",
                            original_snippet=raw_line,
                            comment=comment,
                            evidence_refs=(),
                            suggested_replacement=None,
                            source="deterministic",
                            resolution="pending",
                        )
                    )
    return out


def deduplicate_and_sort_annotations(
    annotations: Sequence[EditorialAnnotation],
) -> list[EditorialAnnotation]:
    """确定性去重并按 `(line_start, line_end, role, id)` 升序排列。"""
    seen: set[tuple[str, int, int, str, str]] = set()
    unique: list[EditorialAnnotation] = []
    for ann in annotations:
        key = (ann.role, ann.line_start, ann.line_end, ann.verdict, ann.comment[:60])
        if key in seen:
            continue
        seen.add(key)
        unique.append(ann)
    unique.sort(key=lambda a: (a.line_start, a.line_end, a.role, a.id))
    return unique


def build_hunk_patch(
    annotations: Sequence[EditorialAnnotation | Mapping[str, Any]],
    *,
    current_body_sha256: str,
    editorial_body_sha256: str,
    annotation_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """将选中的编审批注转为 Tier A3 `POST /api/article/apply`（`source="editorial", scope="hunks"`）标准 Hunk 列表。

    规则（Doc 00 §二 & Doc 03 §3.2.4）：
      1. 校验 `current_body_sha256 == editorial_body_sha256`（不匹配 → `EditorialConflictError` → 409 Conflict）；
      2. 按 `annotation_ids`（若提供）或 `resolution == "accepted"` 筛选；
      3. 仅允许 `anchor_confidence == "exact"` 且带非空 `suggested_replacement` 的批注；
      4. 校验 1-based 闭区间 `[line_start, line_end]` 无重叠（有重叠 → `EditorialOverlapError` → 400）；
      5. 将 1-based 闭区间 `[line_start, line_end]` 转为 0-based 半开区间 `[line_start - 1, line_end)`，
         按 `old_start` 严格升序输出 `{old_start, old_end, new_lines}`。
    """
    if (current_body_sha256 or "").strip().lower() != (editorial_body_sha256 or "").strip().lower():
        raise EditorialConflictError("正文已被修改，编审批注已过期，请重新运行编审委员会")

    items = [
        ann if isinstance(ann, EditorialAnnotation) else EditorialAnnotation.from_dict(ann)
        for ann in annotations
    ]
    by_id = {ann.id: ann for ann in items}

    selected: list[EditorialAnnotation] = []
    if annotation_ids is not None:
        if not annotation_ids:
            raise ValueError("annotation_ids 不能为空")
        seen_ids: set[str] = set()
        for aid in annotation_ids:
            if aid in seen_ids:
                continue
            seen_ids.add(aid)
            ann = by_id.get(aid)
            if ann is None:
                raise ValueError(f"批注不存在: {aid}")
            if ann.anchor_confidence != "exact":
                raise ValueError(f"批注 {aid} 行号锚定置信度为 approx，禁止自动替换")
            if ann.suggested_replacement is None:
                raise ValueError(f"批注 {aid} 未提供 suggested_replacement，无法生成替换块")
            selected.append(ann)
    else:
        for ann in items:
            if (
                ann.resolution == "accepted"
                and ann.anchor_confidence == "exact"
                and ann.suggested_replacement is not None
            ):
                selected.append(ann)
        if not selected:
            raise ValueError("没有可应用的已接受批注（需 resolution=accepted、anchor_confidence=exact 且含替换文本）")

    # 按 1-based line_start 升序排序并检查闭区间重叠
    selected.sort(key=lambda a: (a.line_start, a.line_end, a.id))
    prev: EditorialAnnotation | None = None
    for ann in selected:
        if ann.line_start < 1 or ann.line_end < ann.line_start:
            raise ValueError(f"批注 {ann.id} 行区间非法: [{ann.line_start}, {ann.line_end}]")
        if prev is not None and ann.line_start <= prev.line_end:
            raise EditorialOverlapError(
                f"批注区间重叠：{prev.id} [{prev.line_start}, {prev.line_end}] 与 "
                f"{ann.id} [{ann.line_start}, {ann.line_end}] 冲突，请人工二选一"
            )
        prev = ann

    # 转为 0-based 半开区间 [line_start - 1, line_end)，按 old_start 严格升序
    hunks: list[dict[str, Any]] = []
    for ann in selected:
        assert ann.suggested_replacement is not None
        new_lines = normalize_lf(ann.suggested_replacement).splitlines()
        hunks.append(
            {
                "old_start": ann.line_start - 1,
                "old_end": ann.line_end,
                "new_lines": new_lines,
            }
        )
    return hunks


__all__ = [
    "EDITORIAL_ROLES",
    "EDITORIAL_SCHEMA_VERSION",
    "EditorialAnnotation",
    "EditorialConflictError",
    "EditorialOverlapError",
    "RESOLUTIONS",
    "ROLE_VERDICTS",
    "SEVERITIES",
    "build_hunk_patch",
    "compute_body_sha256",
    "deduplicate_and_sort_annotations",
    "deterministic_factcheck_annotations",
    "make_annotation_id",
    "make_hunk_id",
    "normalize_lf",
    "normalize_llm_annotation",
    "reanchor_annotation",
    "slop_report_to_annotations",
]
