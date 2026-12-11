"""多源证据对比矩阵（P2-2）领域逻辑——L2 纯函数，零 I/O、零时钟。

正典=《musespiral-素材架构P2-Highlight与证据矩阵-详细设计-2026-12-10》§2.3/§2.4。
反幻觉核验唯一权威：把模型给的 `claim`/`quote` 与源素材原文做确定性归一匹配，输出
三态 `verified/paraphrased/not_mentioned` 并回算 `match_start`（零额外 LLM）；列
校验、扁平 YAML 宽容解析、全表统计与 Markdown 渲染同在此。归一化不做 NFKC（白名单
无 `unicodedata`）：全角 ASCII 折半角 + CJK 标点/弯引号映射 + `casefold()` + 去空白，
逐字符记 `index_map`（归一串第 i 字符 → 原串下标）回算 `match_start`。
"""

from __future__ import annotations

import re
from typing import Any, Sequence

VERIFICATION_STATES: tuple[str, ...] = ("verified", "paraphrased", "not_mentioned")
CELL_FOUND, CELL_NOT_MENTIONED = "found", "not_mentioned"
ROW_STATUS_OK, ROW_STATUS_PARSE_ERROR = "ok", "parse_error"
MIN_VERIFIED_QUOTE_CHARS = 6
MIN_COLUMNS, MAX_COLUMNS, MAX_COLUMN_CHARS, MAX_TOPIC_CHARS = 2, 4, 24, 120

# CJK 标点 / 弯引号 → ASCII 规范形（同行等长两串，str.maketrans 成对映射）
_PUNCT_MAP = str.maketrans(
    "“”„‟「」『』‘’‚‛。、：；！？（）【】《》",
    '""""""""\'\'\'\'.,:;!?()[]<>',
)
_ELLIPSIS_RE = re.compile(r"\.{3,}|…+|⋯+")  # 半角三点 / 全角省略号 / 数学省略号
_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*:\s*(.*)$")  # 扁平 YAML: `键: 值`
_FENCE_RE = re.compile(r"```[A-Za-z0-9_-]*\s*(.*?)\s*```", re.DOTALL)  # 剥模型代码围栏


def normalize_for_quote_match(text: Any) -> tuple[str, list[int]]:
    """归一化 → `(归一串, index_map)`（index_map[i]=归一串第 i 字符的原下标）。"""
    if not isinstance(text, str):
        return "", []
    chars: list[str] = []
    index_map: list[int] = []
    for i, ch in enumerate(text):
        cp = ord(ch)
        if 0xFF01 <= cp <= 0xFF5E:
            ch = chr(cp - 0xFEE0)
        for folded in ch.translate(_PUNCT_MAP).casefold():
            if not folded.isspace():
                chars.append(folded)
                index_map.append(i)
    return "".join(chars), index_map


def verify_cell_quote(source_text: Any, quote: Any, *, status: str) -> dict[str, Any]:
    """确定性核验单条引句 → `{verification, match_start}`（零 LLM）。

    not_mentioned 直返；归一串 <6 字 → paraphrased；主匹配 → verified；省略号分段
    （2-3 段、各 ≥6 字、按序、跨度 ≤ 片段长和 ×3）→ verified；其余 → paraphrased。
    """
    if status == CELL_NOT_MENTIONED:
        return {"verification": "not_mentioned", "match_start": None}
    norm_source, index_map = normalize_for_quote_match(source_text)
    norm_quote, _ = normalize_for_quote_match(quote)
    if len(norm_quote) < MIN_VERIFIED_QUOTE_CHARS:
        return {"verification": "paraphrased", "match_start": None}
    pos = norm_source.find(norm_quote)
    if pos != -1:
        return {"verification": "verified", "match_start": index_map[pos]}
    # 省略号分段容忍：各片段按序出现且首尾跨度受限 → 视作同一句的省略摘录
    frags = [f for f in _ELLIPSIS_RE.split(quote or "") if f.strip()]
    norm_frags = [normalize_for_quote_match(f)[0] for f in frags]
    if 2 <= len(norm_frags) <= 3 and all(len(nf) >= MIN_VERIFIED_QUOTE_CHARS for nf in norm_frags):
        cursor, first = 0, None
        for nf in norm_frags:
            idx = norm_source.find(nf, cursor)
            if idx == -1:
                first = None
                break
            first = idx if first is None else first
            cursor = idx + len(nf)
        span = sum(len(nf) for nf in norm_frags) * 3
        if first is not None and first < len(index_map) and cursor - first <= span:
            return {"verification": "verified", "match_start": index_map[first]}
    return {"verification": "paraphrased", "match_start": None}


def parse_columns(raw: Any) -> list[dict[str, str]]:
    """`"a|b|c"` 或 [str] → `[{key:"c1",label:"a"},…]`；列数∈[2,4]、非空、≤24、无重名。"""
    if isinstance(raw, str):
        parts = raw.split("|")
    elif isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    else:
        raise ValueError("columns 必须是 '|' 分隔的字符串或字符串列表")
    parts = [p.strip() for p in parts]
    if not (MIN_COLUMNS <= len(parts) <= MAX_COLUMNS):
        raise ValueError(f"列数须为 {MIN_COLUMNS}-{MAX_COLUMNS}，实际 {len(parts)}")
    seen: set[str] = set()
    for i, label in enumerate(parts):
        if not label or len(label) > MAX_COLUMN_CHARS:
            raise ValueError(f"第 {i + 1} 列须非空且 ≤{MAX_COLUMN_CHARS} 字")
        if label in seen:
            raise ValueError(f"列名重复: {label!r}")
        seen.add(label)
    return [{"key": f"c{i + 1}", "label": label} for i, label in enumerate(parts)]


def validate_topic(topic: Any) -> str:
    """主题校验：非空且 ≤120 字 → 去空白主题；违规 ValueError。"""
    text = str(topic or "").strip()
    if not text:
        raise ValueError("topic 不能为空")
    if len(text) > MAX_TOPIC_CHARS:
        raise ValueError(f"topic 超过 {MAX_TOPIC_CHARS} 字")
    return text


def parse_matrix_row_yaml(text: Any, columns: Sequence[Any]) -> dict[str, dict[str, str]] | None:
    """宽容解析一行的扁平 YAML → `{col_key:{status,claim,quote}}`；坏行 None。

    宽容：剥代码围栏、跳空行/`#` 注释、值可加引号；任一列缺合法 status（found/
    not_mentioned）即判坏行 → None（驱动上层 drop_cached 降温重试 / 单行隔离）。
    """
    if not isinstance(text, str) or not text.strip():
        return None
    m = _FENCE_RE.search(text)
    pairs: dict[str, str] = {}
    for line in (m.group(1) if m else text).splitlines():
        line = line.strip()
        km = _LINE_RE.match(line)
        if not line or line.startswith("#") or not km:
            continue
        val = km.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        pairs[km.group(1).lower()] = val.strip()
    cells: dict[str, dict[str, str]] = {}
    for col in columns:
        key = str(col.get("key") if isinstance(col, dict) else col)
        status = pairs.get(f"{key}_status", "").strip().lower()
        if status not in (CELL_FOUND, CELL_NOT_MENTIONED):
            return None
        cells[key] = {
            "status": status,
            "claim": pairs.get(f"{key}_claim", "").strip(),
            "quote": pairs.get(f"{key}_quote", "").strip(),
        }
    return cells


def compute_stats(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """rows_ok / rows_failed / found_cells / verified_cells / verified_ratio（found=0→0.0）。"""
    rows_ok = sum(1 for r in rows if r.get("row_status") == ROW_STATUS_OK)
    found = verified = 0
    for row in rows:
        if row.get("row_status") != ROW_STATUS_OK:
            continue
        for cell in (row.get("cells") or {}).values():
            if cell.get("verification") == "not_mentioned":
                continue
            found += 1
            verified += 1 if cell.get("verification") == "verified" else 0
    return {
        "rows_ok": rows_ok,
        "rows_failed": len(rows) - rows_ok,
        "found_cells": found,
        "verified_cells": verified,
        "verified_ratio": round(verified / found, 4) if found else 0.0,
    }


def assemble_and_verify_matrix(
    *,
    topic: str,
    columns: Sequence[dict[str, str]],
    entries: Sequence[dict[str, Any]],
    include_summary: bool = False,
) -> dict[str, Any]:
    """装配已核验 matrix 对象（含 stats，不含 summary 正文）。

    `entries[i]`=`{material_id, material_title, source_text, cells|None}`；cells=None
    记 parse_error 且不计分母；found 单元格走 `verify_cell_quote` 回算 match_start。
    """
    rows: list[dict[str, Any]] = []
    for entry in entries:
        mid = str(entry.get("material_id") or "")
        title = str(entry.get("material_title") or "")
        cells_in = entry.get("cells")
        if not isinstance(cells_in, dict):
            rows.append(
                {
                    "material_id": mid,
                    "material_title": title,
                    "row_status": ROW_STATUS_PARSE_ERROR,
                    "cells": {},
                }
            )
            continue
        cells: dict[str, Any] = {}
        for col in columns:
            key = str(col["key"])
            cell = cells_in.get(key) or {}
            v = verify_cell_quote(
                entry.get("source_text", ""),
                cell.get("quote", ""),
                status=str(cell.get("status") or CELL_NOT_MENTIONED),
            )
            if v["verification"] == "not_mentioned":
                cells[key] = {
                    "status": CELL_NOT_MENTIONED,
                    "claim": "",
                    "quote": "",
                    "verification": "not_mentioned",
                    "match_start": None,
                }
            else:
                cells[key] = {
                    "status": cell.get("status"),
                    "claim": cell.get("claim", ""),
                    "quote": cell.get("quote", ""),
                    "verification": v["verification"],
                    "match_start": v["match_start"],
                }
        rows.append(
            {
                "material_id": mid,
                "material_title": title,
                "row_status": ROW_STATUS_OK,
                "cells": cells,
            }
        )
    matrix: dict[str, Any] = {
        "schema_version": 1,
        "topic": str(topic or ""),
        "include_summary": bool(include_summary),
        "columns": [{"key": str(c["key"]), "label": str(c["label"])} for c in columns],
        "rows": rows,
        "summary_md": "",
    }
    matrix["stats"] = compute_stats(rows)
    return matrix


_RENDER_BADGE = {"verified": "🟢", "paraphrased": "🟡"}


def _render_cell(cell: dict[str, Any], footnotes: list[tuple[str, str]], mid: str) -> str:
    v = str(cell.get("verification") or "")
    if v == "not_mentioned" or cell.get("status") == CELL_NOT_MENTIONED:
        return "⚪ 未提及"
    claim = str(cell.get("claim") or "").strip() or str(cell.get("quote") or "").strip()
    quote = str(cell.get("quote") or "").strip().replace("\n", " ").replace("|", "\\|")
    badge = _RENDER_BADGE.get(v, "")
    if not quote:
        return f"{claim} {badge}".strip()
    footnotes.append((mid, quote))
    return f"{claim} {badge}[^{len(footnotes)}]"


def render_matrix_markdown(matrix: dict[str, Any]) -> str:
    """matrix 对象 → Markdown 矩阵表 + 引文脚注（采纳为 derived 素材的正文）。"""
    cols = matrix.get("columns") or []
    labels = [str(c.get("label") or c.get("key")) for c in cols]
    topic = str(matrix.get("topic") or "").strip()
    lines = [
        f"# {topic} · 证据对比矩阵" if topic else "# 证据对比矩阵",
        "",
        "| 素材 | " + " | ".join(labels) + " |",
        "| " + " | ".join(["---"] * (len(labels) + 1)) + " |",
    ]
    footnotes: list[tuple[str, str]] = []
    for row in matrix.get("rows") or []:
        mid = str(row.get("material_id") or "")
        title = str(row.get("material_title") or mid).replace("|", "\\|")
        if row.get("row_status") != ROW_STATUS_OK:
            cells = ["⚠ 解析失败"] * len(cols)
        else:
            cells = [
                _render_cell((row.get("cells") or {}).get(str(c.get("key"))) or {}, footnotes, mid)
                for c in cols
            ]
        lines.append("| " + title + " | " + " | ".join(cells) + " |")
    stats = matrix.get("stats") or {}
    lines += [
        "",
        f"> 核验率 {float(stats.get('verified_ratio') or 0):.0%}"
        f"（原文确认 {stats.get('verified_cells', 0)} / 声称 {stats.get('found_cells', 0)}；"
        f"成功行 {stats.get('rows_ok', 0)}，解析失败 {stats.get('rows_failed', 0)}）",
    ]
    if str(matrix.get("summary_md") or "").strip():
        lines += ["", str(matrix["summary_md"]).strip()]
    if footnotes:
        lines.append("")
        lines += [f"[^{i}]: {quote}（{mid}）" for i, (mid, quote) in enumerate(footnotes, start=1)]
    return "\n".join(lines) + "\n"
