"""文内 Highlight 子实体定义与防漂移锚定（P2-1）——L2 纯函数，零 I/O。

正典=《musespiral-素材架构P2-Highlight与证据矩阵-详细设计-2026-12-10》§1.1-1.2。
坐标口径：归一化 ``\\n`` 后字符串的 Unicode 码点索引（Python ``str`` 索引）。
``id`` 钉 ``hl_<12hex>``（15 字符，``hl:<id>``=18 ≤ CITATION_RE span 32 上限）；
本模块只持有 ID 形态契约（``HIGHLIGHT_ID_RE``）——uuid 随机铸号归服务层
（services/materials/highlights_service.make_highlight_id）。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Mapping

HIGHLIGHT_COLORS: tuple[str, ...] = ("vermilion", "indigo", "jade", "amber", "slate")
HIGHLIGHT_ID_RE = re.compile(r"^hl_[0-9a-f]{12}$")
MAX_QUOTE_CHARS = 2000
MAX_NOTE_CHARS = 1000
MAX_CONTEXT_CHARS = 64
MAX_HIGHLIGHTS_PER_MATERIAL = 200
_MAX_CANDIDATES = 200
_MAX_WS_TOKENS = 200


def normalize_source_text(text: str) -> str:
    """统一换行符 CRLF/CR -> LF，保证前后端与跨平台偏移口径一致。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalize_quote(quote: Any) -> str:
    """归一化摘录：换行折叠 + 去首尾空白；非 str 返回空串。"""
    if not isinstance(quote, str):
        return ""
    return normalize_source_text(quote).strip()


def _ctx(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return normalize_source_text(value)[:MAX_CONTEXT_CHARS]


def _valid_offsets(hl: Mapping[str, Any]) -> tuple[int | None, int | None]:
    start, end = hl.get("start"), hl.get("end")
    if (
        isinstance(start, bool) or isinstance(end, bool)
        or not isinstance(start, int) or not isinstance(end, int)
        or not (0 <= start < end)
    ):
        return None, None
    return start, end


def quote_sha256(quote: str) -> str:
    return "sha256:" + hashlib.sha256(quote.encode("utf-8")).hexdigest()


def validate_highlight_fields(
    *,
    quote: Any,
    note: Any = "",
    color: Any = "amber",
    start: Any = None,
    end: Any = None,
) -> dict[str, Any]:
    """校验并归一字段（不含 id/时间戳——归服务层）；违规抛 ValueError 可读。"""
    q = normalize_quote(quote)
    if not q:
        raise ValueError("quote 不能为空（高亮摘录必需）")
    if len(q) > MAX_QUOTE_CHARS:
        raise ValueError(f"quote 超过 {MAX_QUOTE_CHARS} 字符上限")
    note_s = str(note or "")
    if len(note_s) > MAX_NOTE_CHARS:
        raise ValueError(f"note 超过 {MAX_NOTE_CHARS} 字符上限")
    color_s = str(color or "amber")
    if color_s not in HIGHLIGHT_COLORS:
        raise ValueError(f"color 必须是 {HIGHLIGHT_COLORS} 之一: {color_s!r}")
    if (start is None) != (end is None):
        raise ValueError("start/end 必须同时提供或同时缺省")
    if start is not None:
        if (
            isinstance(start, bool) or isinstance(end, bool)
            or not isinstance(start, int) or not isinstance(end, int)
            or not (0 <= start < end)
        ):
            raise ValueError("start/end 必须是满足 0 <= start < end 的整数")
    return {"quote": q, "note": note_s, "color": color_s, "start": start, "end": end}


def _lcs_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _all_positions(hay: str, needle: str, limit: int = _MAX_CANDIDATES) -> list[int]:
    out: list[int] = []
    if not needle:
        return out
    pos = hay.find(needle)
    while pos != -1 and len(out) < limit:
        out.append(pos)
        pos = hay.find(needle, pos + 1)
    return out


def _pick_best(
    norm: str,
    positions: list[int],
    *,
    quote_len: int,
    prefix: str,
    suffix: str,
    orig_start: int | None,
) -> tuple[int, int, bool]:
    """候选打分：(-(前缀+后缀公共长), 距原偏移, 位置) 取最优；返回 (pos, ctx_score, drifted)。"""
    best: tuple[tuple[int, int, int], int, int] | None = None
    ref = orig_start if orig_start is not None else 0
    for pos in positions:
        pre = _lcs_len(prefix[::-1], norm[max(0, pos - len(prefix)) : pos][::-1]) if prefix else 0
        seg = norm[pos + quote_len : pos + quote_len + len(suffix)] if suffix else ""
        suf = _lcs_len(suffix, seg) if suffix else 0
        score = pre + suf
        key = (-score, abs(pos - ref), pos)
        if best is None or key < best[0]:
            best = (key, pos, score)
    assert best is not None
    _, pos, score = best
    return pos, score, orig_start is None or pos != orig_start


def _ws_folded_match(norm: str, quote: str) -> tuple[int, int] | None:
    """空白折叠兜底：quote 按空白拆 token 以 \\s+ 连接搜索（token 数 ≤200）。"""
    tokens = [t for t in re.split(r"\s+", quote.strip()) if t]
    if not tokens or len(tokens) > _MAX_WS_TOKENS:
        return None
    pattern = r"\s+".join(re.escape(t) for t in tokens)
    m = re.search(pattern, norm)
    if m is None:
        return None
    return m.start(), m.end()


def anchor_highlight(text: str, hl: Mapping[str, Any]) -> dict[str, Any]:
    """四步防漂移锚定 → {anchored, start, end, drifted, match_kind}。

    match_kind ∈ exact_offset / context_disambiguated / whitespace_folded /
    first_occurrence / unanchored。原文已删诚实 anchored=False 不乱标。
    """
    norm = normalize_source_text(text or "")
    quote = normalize_quote(hl.get("quote"))
    unanchored = {"anchored": False, "start": None, "end": None,
                  "drifted": True, "match_kind": "unanchored"}
    if not quote:
        return unanchored
    orig_start, orig_end = _valid_offsets(hl)
    if (
        orig_start is not None and orig_end is not None
        and orig_end <= len(norm) and norm[orig_start:orig_end] == quote
    ):
        return {"anchored": True, "start": orig_start, "end": orig_end,
                "drifted": False, "match_kind": "exact_offset"}
    prefix, suffix = _ctx(hl.get("context_prefix")), _ctx(hl.get("context_suffix"))
    positions = _all_positions(norm, quote)
    if positions:
        pos, score, drifted = _pick_best(norm, positions, quote_len=len(quote),
                                         prefix=prefix, suffix=suffix, orig_start=orig_start)
        kind = "context_disambiguated" if score > 0 else "first_occurrence"
        return {"anchored": True, "start": pos, "end": pos + len(quote),
                "drifted": drifted, "match_kind": kind}
    # 空白折叠兜底同样走上下文消歧：多候选时以折叠命中跨度逐个打分取最优，
    # 单命中退化为首现（设计 §1.2 Step3）。
    tokens = [tok for tok in re.split(r"\s+", quote.strip()) if tok]
    if tokens and len(tokens) <= _MAX_WS_TOKENS:
        pattern = r"\s+".join(re.escape(tok) for tok in tokens)
        spans = [(m.start(), m.end()) for m in re.finditer(pattern, norm)][: _MAX_CANDIDATES]
        if spans:
            if len(spans) == 1:
                s, e = spans[0]
                return {"anchored": True, "start": s, "end": e,
                        "drifted": True, "match_kind": "whitespace_folded"}
            scored = []
            for s, e in spans:
                pre = _lcs_len(prefix[::-1], norm[max(0, s - len(prefix)) : s][::-1]) if prefix else 0
                seg = norm[e : e + len(suffix)] if suffix else ""
                suf = _lcs_len(suffix, seg) if suffix else 0
                scored.append((-(pre + suf), abs(s - (orig_start or 0)), s, e, pre + suf))
            scored.sort()
            _, _, s, e, score = scored[0]
            kind = "whitespace_folded" if score > 0 else "first_occurrence"
            return {"anchored": True, "start": s, "end": e,
                    "drifted": True, "match_kind": kind}
    return unanchored


__all__ = [
    "HIGHLIGHT_COLORS", "HIGHLIGHT_ID_RE", "MAX_HIGHLIGHTS_PER_MATERIAL",
    "MAX_QUOTE_CHARS", "anchor_highlight", "normalize_quote",
    "normalize_source_text", "quote_sha256", "validate_highlight_fields",
]
