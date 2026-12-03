"""类型化引用标记与可验证引用图谱（B5，L1 Domain 纯层，零 I/O 库）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §3.1。

行内引用令牌语法（与 Markdown 链接和 :::video 零冲突）：
  - 素材/笔记/书籍引用：`[@src_id]`、`[@src_id#p12]`、`[@src_id#sec3]`
  - 音视频时间戳引用：`[@vid_id#04:15]`、`[@vid_id#04:15-04:42]`、`[@vid_id#01:02:03]`

职责：
  - `extract_citations(text)`：跳过 YAML frontmatter、围栏代码块（```/~~~）与行内反引号，提取全部令牌及 1-based 行列号；
  - `parse_timestamp_seconds(span)`：解析 `mm:ss` / `hh:mm:ss` / 时间区间起始秒数；
  - `parse_frontmatter_sources(metadata)`：规范化 frontmatter `sources` 绑定清单（支持 id + alias 双索引）；
  - `validate_citations(text, resolved_ids)`：返回未解析的死引用令牌列表；
  - `compile_citations_html(html, citation_map, start_index=1)`：将渲染后 HTML 中的已解析令牌按首次出现顺序去重编号为 `<sup>[N]</sup>` 并输出规范脚注条目，未解析令牌保留原文不吞字。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape as html_escape
from typing import Any, Iterable, Mapping

CITATION_RE = re.compile(
    r"\[@([A-Za-z0-9_.-]{1,64})(?:#([A-Za-z0-9_.:-]{1,32}))?\]"
)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_TIMESTAMP_PART_RE = re.compile(r"^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$")
_HTML_SKIP_RE = re.compile(r"(<pre\b[^>]*>.*?</pre>|<code\b[^>]*>.*?</code>)", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class CitationToken:
    """正文中的单处类型化引用令牌（1-based 行列号）。"""

    token: str
    src_id: str
    span: str | None
    line: int
    col: int
    timestamp_s: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "src_id": self.src_id,
            "span": self.span,
            "line": self.line,
            "col": self.col,
            "timestamp_s": self.timestamp_s,
        }


def parse_timestamp_seconds(span: str | None) -> int | None:
    """解析 `mm:ss` / `hh:mm:ss` 或区间 `mm:ss-mm:ss` 的起始秒数；非时间戳返回 None。"""
    if not span or not isinstance(span, str):
        return None
    head = span.strip().split("-", 1)[0].strip()
    m = _TIMESTAMP_PART_RE.match(head)
    if not m:
        return None
    hours_s, mins_s, secs_s = m.group(1), m.group(2), m.group(3)
    hours = int(hours_s) if hours_s is not None else 0
    mins = int(mins_s)
    secs = int(secs_s)
    if secs >= 60 or (hours_s is not None and mins >= 60):
        return None
    return hours * 3600 + mins * 60 + secs


def _mask_inline_code(line: str) -> str:
    """用等长空格遮蔽行内反引号区域，保持字符列号不变。"""
    return _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)


def extract_citations(text: str, *, skip_frontmatter: bool = True) -> list[CitationToken]:
    """从 Markdown 正文提取全部 `[@src_id]` / `[@src_id#span]` / `[@vid_id#mm:ss]` 令牌。

    严格跳过顶部 YAML frontmatter、围栏代码块（``` / ~~~ 同符号开闭）与行内反引号。
    返回 1-based 行号与 1-based 列号。
    """
    if not text:
        return []
    lines = text.replace("\r\n", "\n").splitlines()
    tokens: list[CitationToken] = []

    idx = 0
    n = len(lines)
    # 跳过顶部 YAML frontmatter（仅当首行为 --- 时）
    if skip_frontmatter and n >= 2 and lines[0].strip() == "---":
        close_idx = -1
        for i in range(1, n):
            if lines[i].strip() in ("---", "..."):
                close_idx = i
                break
        if close_idx != -1:
            idx = close_idx + 1

    in_fence = False
    fence_char = ""
    fence_len = 0

    while idx < n:
        raw_line = lines[idx]
        lineno = idx + 1
        idx += 1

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

        masked = _mask_inline_code(raw_line)
        for m in CITATION_RE.finditer(masked):
            src_id = m.group(1)
            span = m.group(2)
            tokens.append(
                CitationToken(
                    token=m.group(0),
                    src_id=src_id,
                    span=span,
                    line=lineno,
                    col=m.start() + 1,
                    timestamp_s=parse_timestamp_seconds(span),
                )
            )
    return tokens


def parse_frontmatter_sources(metadata: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """解析文章 frontmatter `sources` 列表 → `{key: binding}`（同时索引 `id` 与 `alias`）。"""
    if not isinstance(metadata, Mapping):
        return {}
    raw_sources = metadata.get("sources")
    if not isinstance(raw_sources, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for entry in raw_sources:
        if isinstance(entry, str):
            key = entry.strip()
            if key:
                out[key] = {"id": key, "material_id": key, "kind": "material"}
            continue
        if not isinstance(entry, Mapping):
            continue
        sid = str(entry.get("id") or "").strip()
        alias = str(entry.get("alias") or "").strip()
        mat_id = str(entry.get("material_id") or sid).strip()
        kind = str(entry.get("kind") or "material").strip() or "material"
        record = {
            "id": sid or alias or mat_id,
            "alias": alias or None,
            "material_id": mat_id,
            "kind": kind,
            "title": str(entry.get("title") or "").strip(),
            "url": str(entry.get("url") or "").strip(),
            "excerpt": str(entry.get("excerpt") or "").strip(),
        }
        if sid:
            out[sid] = record
        if alias:
            out[alias] = record
        if mat_id and mat_id not in out:
            out[mat_id] = record
    return out


def validate_citations(
    text: str,
    resolved_ids: Iterable[str] | Mapping[str, Any],
    *,
    skip_frontmatter: bool = True,
) -> list[CitationToken]:
    """返回正文中无法在 `resolved_ids` 命中的死引用令牌列表。"""
    known = set(resolved_ids.keys()) if isinstance(resolved_ids, Mapping) else set(resolved_ids)
    return [tok for tok in extract_citations(text, skip_frontmatter=skip_frontmatter) if tok.src_id not in known]


def _format_footnote_entry(info: Mapping[str, Any], src_id: str, span: str | None) -> str:
    """构造单条规范引文脚注文本（标题 — 位置/时间戳 — URL，纯文本供转义渲染）。"""
    title = str(info.get("title") or src_id).strip()
    url = str(info.get("url") or "").strip()
    parts = [title]
    if span:
        parts.append(f"#{span}")
    if url:
        parts.append(url)
    return " — ".join(parts)


def compile_citations_html(
    html: str,
    citation_map: Mapping[str, Mapping[str, Any]] | None,
    *,
    start_index: int = 1,
) -> tuple[str, list[str]]:
    """编译 HTML 正文中的类型化引用令牌为顺序上标脚注 `<sup>[N]</sup>`。

    - 跳过 `<pre>...</pre>` 与 `<code>...</code>` 区域；
    - 按 `(src_id, span)` 首次出现顺序去重编号；
    - 未在 `citation_map` 中解析的令牌保留原文不静默吞字；
    - 返回 `(compiled_html, footnote_entries)`，条目已做安全 HTML 转义。
    """
    if not html or not citation_map:
        return html, []

    assigned: dict[tuple[str, str | None], int] = {}
    footnotes: list[str] = []

    def _replace_segment(segment: str) -> str:
        def _repl(m: re.Match[str]) -> str:
            src_id = m.group(1)
            span = m.group(2)
            info = citation_map.get(src_id)
            if info is None:
                return m.group(0)
            key = (src_id, span)
            num = assigned.get(key)
            if num is None:
                num = start_index + len(footnotes)
                assigned[key] = num
                footnotes.append(html_escape(_format_footnote_entry(info, src_id, span)))
            return f"<sup>[{num}]</sup>"

        return CITATION_RE.sub(_repl, segment)

    parts = _HTML_SKIP_RE.split(html)
    out: list[str] = []
    for i, part in enumerate(parts):
        if i % 2 == 1:
            # <pre> / <code> 块原样保留
            out.append(part)
        else:
            out.append(_replace_segment(part))
    return "".join(out), footnotes


__all__ = [
    "CITATION_RE",
    "CitationToken",
    "compile_citations_html",
    "extract_citations",
    "parse_frontmatter_sources",
    "parse_timestamp_seconds",
    "validate_citations",
]
