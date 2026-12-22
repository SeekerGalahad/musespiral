"""通用简报目录纯领域解析引擎（Digest Dir Engine，L1，零 I/O，纯 stdlib）。

支持三档解析模式：
  - `tiered_cn`：兼容 `docs/资讯雷达/资讯雷达-YYYY-MM-DD.md`（`## 今日综述` + `S/A/B 级`）
  - `generic_md`：通用 Markdown 简报（Obsidian Daily Notes / RSS 每日摘要 / 读书笔记）
  - `auto`（默认）：自动检测 `tiered_cn` 特征，否则回落 `generic_md`

安全红线（不可绕过）：
  - `BASELINE_SENSITIVE_MARKERS` 硬过滤敏感归档路径；
  - `is_excluded_digest_path()` 叠加用户 `exclude_patterns` 与 `.musespiralignore` 规则。
"""
from __future__ import annotations

import fnmatch
import hashlib
import html
import re
from dataclasses import dataclass
from typing import Any, Literal, Sequence

RADAR_SOURCE_ID = "knowledge_hub_radar"
DEFAULT_TIERS: tuple[str, ...] = ("synthesis", "S")
VALID_TIERS: tuple[str, ...] = ("synthesis", "S", "A", "B", "digest")
VALID_PARSERS: tuple[str, ...] = ("auto", "generic_md", "tiered_cn")

BASELINE_SENSITIVE_MARKERS: tuple[str, ...] = (
    "99-敏感",
    "敏感归档",
    "敏感",
    "sensitive",
    "private_archive",
)

DEFAULT_EXCLUDE_PATTERNS: tuple[str, ...] = (
    "99-*",
    "*敏感*",
    "*sensitive*",
    "*private*",
)

_SCHEME = "https?" + "://"
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_FM_LINE_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_TIERED_HEADING_RE = re.compile(r"^##\s+.*(?:今日综述|今日要点|[SAB]\s*级)", re.MULTILINE)
_SYNTHESIS_ITEM_RE = re.compile(r"^(\d+)\.\s+\*\*(.+?)\*\*\s*$")
_SYNTHESIS_PLAIN_RE = re.compile(r"^(\d+)\.\s+(.+?)\s*$")
_BULLET_LINK_RE = re.compile(r"^(?:[-*]|\d+\.)\s+\[([^\]]+)\]\((" + _SCHEME + r"[^)\s]+)\)(.*)$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((" + _SCHEME + r"[^)\s]+)\)")


@dataclass(frozen=True)
class DigestProfile:
    file_glob: str = "*.md"
    date_regex: str = r"(\d{4}-\d{2}-\d{2})"
    exclude_patterns: tuple[str, ...] = DEFAULT_EXCLUDE_PATTERNS
    parser: Literal["auto", "generic_md", "tiered_cn"] = "auto"


def is_sensitive_digest_path(path_str: str) -> bool:
    """不可绕过的第一层基线防敏判定（纯字符串，大小写无关）。"""
    normalized = str(path_str or "").replace("\\", "/").strip()
    if not normalized:
        return False
    low = normalized.lower()
    return any(marker in low for marker in BASELINE_SENSITIVE_MARKERS)


def parse_ignore_lines(text: str) -> tuple[str, ...]:
    """解析 `.musespiralignore` 文本为匹配模式元组（跳过空行与 `#` 注释）。"""
    out: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line)
    return tuple(out)


def is_excluded_digest_path(
    rel_or_name: str,
    *,
    exclude_patterns: Sequence[str] = DEFAULT_EXCLUDE_PATTERNS,
    extra_ignore: Sequence[str] = (),
) -> bool:
    """双层过滤判定：基线防敏（不可关闭）+ 用户 exclude_patterns + .musespiralignore。"""
    normalized = str(rel_or_name or "").replace("\\", "/").strip()
    if not normalized:
        return True
    if is_sensitive_digest_path(normalized):
        return True
    basename = normalized.rsplit("/", 1)[-1]
    low_full = normalized.lower()
    low_base = basename.lower()
    for pat in (*exclude_patterns, *extra_ignore):
        p = str(pat or "").strip()
        if not p:
            continue
        pl = p.lower()
        if fnmatch.fnmatch(low_base, pl) or fnmatch.fnmatch(low_full, pl):
            return True
    return False


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        lm = _FM_LINE_RE.match(line.strip())
        if not lm:
            continue
        meta[lm.group(1).strip()] = lm.group(2).strip().strip('"').strip("'")
    return meta, text[m.end() :]


def _content_hash(tier: str, title: str, url: str) -> str:
    raw = f"{tier}|{title.strip()}|{url.strip()}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def radar_uri(date: str, tier: str, content_hash: str) -> str:
    """兼容旧版稳定内容寻址 URI：`radar://<date>/<tier>/<hash8>`。"""
    day = date.strip() or "undated"
    return f"radar://{day}/{tier}/{content_hash[:8]}"


def digest_uri(source_id: str, date: str, tier: str, content_hash: str) -> str:
    """统一内容寻址 URI：旧资讯雷达保持 `radar://...`，其余简报源用 `digest://<source_id>/...`。"""
    if source_id == RADAR_SOURCE_ID and tier != "digest":
        return radar_uri(date, tier, content_hash)
    day = date.strip() or "undated"
    sid = source_id.strip() or "digest"
    return f"digest://{sid}/{day}/{content_hash[:8]}"


def _detect_section_tier(heading: str) -> str | None:
    h = heading.strip()
    if "今日综述" in h or "综述" in h:
        return "synthesis"
    if "S 级" in h or "S级" in h or "今日要点" in h:
        return "S"
    if "A 级" in h or "A级" in h:
        return "A"
    if "B 级" in h or "B级" in h:
        return "B"
    return None


def _parse_synthesis_block(lines: list[str], date: str, source_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal cur
        if cur is None:
            return
        evidence = cur.pop("_evidence_links")
        url = evidence[0]["url"] if evidence else ""
        chash = _content_hash("synthesis", cur["title"], url)
        summary_parts: list[str] = []
        if cur["why_important"]:
            summary_parts.append(f"为什么重要：{cur['why_important']}")
        if cur["tension"]:
            summary_parts.append(f"关联/张力：{cur['tension']}")
        if evidence:
            ev_text = "；".join(f"{e['title']} ({e['url']})" for e in evidence[:5])
            summary_parts.append(f"依据：{ev_text}")
        cur["url"] = url
        cur["evidence_links"] = evidence
        cur["summary"] = "\n".join(summary_parts).strip()
        cur["content_hash"] = chash
        cur["uri"] = digest_uri(source_id, date, "synthesis", chash)
        items.append(cur)
        cur = None

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        m_bold = _SYNTHESIS_ITEM_RE.match(stripped)
        m_plain = _SYNTHESIS_PLAIN_RE.match(stripped) if not m_bold else None
        if m_bold or m_plain:
            _flush()
            title = html.unescape((m_bold.group(2) if m_bold else m_plain.group(2)).strip())  # type: ignore[union-attr]
            cur = {
                "tier": "synthesis",
                "title": title,
                "date": date,
                "source": "info_radar",
                "category": "今日综述",
                "why_important": "",
                "tension": "",
                "_evidence_links": [],
            }
            continue
        if cur is None:
            continue
        if stripped.startswith("- "):
            body = html.unescape(stripped[2:].strip())
            if body.startswith("为什么重要：") or body.startswith("为什么重要:"):
                cur["why_important"] = body.split("：", 1)[-1].split(":", 1)[-1].strip()
            elif body.startswith("关联/张力：") or body.startswith("关联/张力:"):
                cur["tension"] = body.split("：", 1)[-1].split(":", 1)[-1].strip()
            elif body.startswith("依据：") or body.startswith("依据:"):
                for lt, lu in _MD_LINK_RE.findall(body):
                    cur["_evidence_links"].append({"title": html.unescape(lt.strip()), "url": lu.strip()})
            else:
                cur["why_important"] = (cur["why_important"] + " " + body).strip()
    _flush()
    return items


def _parse_bullet_section(lines: list[str], tier: str, date: str, source_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal cur
        if cur is None:
            return
        cur["summary"] = "\n".join(cur.pop("_summary_lines")).strip()
        chash = _content_hash(tier, cur["title"], cur["url"])
        cur["content_hash"] = chash
        cur["uri"] = digest_uri(source_id, date, tier, chash)
        items.append(cur)
        cur = None

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        m = _BULLET_LINK_RE.match(stripped)
        if m:
            _flush()
            title = html.unescape(m.group(1).strip())
            url = m.group(2).strip()
            tail = html.unescape(m.group(3).strip())
            tail_parts = [p.strip() for p in tail.split("·") if p.strip()]
            source = tail_parts[0] if len(tail_parts) >= 1 else "info_radar"
            category = tail_parts[1] if len(tail_parts) >= 2 else ""
            cur = {
                "tier": tier,
                "title": title,
                "url": url,
                "date": date,
                "source": source,
                "category": category,
                "_summary_lines": [],
            }
            continue
        if cur is not None and (raw.startswith("  ") or raw.startswith("\t")):
            cur["_summary_lines"].append(html.unescape(stripped))
    _flush()
    return items


def _extract_date(fm: dict[str, str], source_name: str, date_regex: str) -> str:
    for key in ("generated_at", "date", "created"):
        raw = fm.get(key, "").strip()
        if raw:
            dm = _DATE_RE.search(raw)
            if dm:
                return dm.group(1)
            return raw
    if source_name:
        try:
            dm = re.search(date_regex, source_name)
        except re.error:
            dm = _DATE_RE.search(source_name)
        if dm:
            return dm.group(1) if dm.groups() else dm.group(0)
    return ""


def _split_h2_sections(body: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    cur_heading = ""
    cur_lines: list[str] = []
    for line in body.splitlines():
        hm = _H2_RE.match(line.strip())
        if hm:
            if cur_heading:
                sections.append((cur_heading, cur_lines))
            else:
                preamble = cur_lines
            cur_heading = hm.group(1).strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_heading:
        sections.append((cur_heading, cur_lines))
    else:
        preamble = cur_lines
    return preamble, sections


def detect_parser_mode(text: str, parser: str = "auto") -> Literal["tiered_cn", "generic_md"]:
    if parser in ("tiered_cn", "generic_md"):
        return parser  # type: ignore[return-value]
    return "tiered_cn" if _TIERED_HEADING_RE.search(text) else "generic_md"


def parse_tiered_cn_markdown(
    text: str,
    *,
    source_name: str = "",
    source_id: str = RADAR_SOURCE_ID,
    date_regex: str = r"(\d{4}-\d{2}-\d{2})",
) -> dict[str, Any]:
    """解析分级中文资讯雷达 Markdown（与 v1.4 `parse_radar_markdown` 输出完全一致）。"""
    if source_name and is_sensitive_digest_path(source_name):
        raise ValueError(f"敏感归档路径已硬拒绝: {source_name}")
    fm, body = _parse_frontmatter(text)
    date = _extract_date(fm, source_name, date_regex)
    _preamble, sections = _split_h2_sections(body)
    all_items: list[dict[str, Any]] = []
    for heading, sec_lines in sections:
        tier = _detect_section_tier(heading)
        if tier is None:
            continue
        if tier == "synthesis":
            all_items.extend(_parse_synthesis_block(sec_lines, date, source_id))
        else:
            all_items.extend(_parse_bullet_section(sec_lines, tier, date, source_id))
    return {
        "title": fm.get("title") or (f"资讯雷达 {date}" if date else "资讯雷达"),
        "date": date,
        "radar": fm.get("radar") or "info_radar",
        "parser_used": "tiered_cn",
        "frontmatter": fm,
        "items": all_items,
    }


def _extract_generic_bullets(
    lines: list[str], *, date: str, source_id: str, category: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw in lines:
        stripped = raw.strip()
        m = _BULLET_LINK_RE.match(stripped)
        if not m:
            continue
        title = html.unescape(m.group(1).strip())
        url = m.group(2).strip()
        tail = html.unescape(m.group(3).strip()).lstrip("—–-·:： ").strip()
        chash = _content_hash("digest", title, url)
        items.append(
            {
                "tier": "digest",
                "title": title,
                "url": url,
                "date": date,
                "source": source_id,
                "category": category,
                "summary": tail,
                "content_hash": chash,
                "uri": digest_uri(source_id, date, "digest", chash),
            }
        )
    return items


def parse_generic_digest_markdown(
    text: str,
    *,
    source_name: str = "",
    source_id: str = "digest",
    date_regex: str = r"(\d{4}-\d{2}-\d{2})",
) -> dict[str, Any]:
    """解析通用 Markdown 简报（Obsidian Daily Notes / 读书摘要 / RSS 日报）。"""
    if source_name and is_sensitive_digest_path(source_name):
        raise ValueError(f"敏感归档路径已硬拒绝: {source_name}")
    fm, body = _parse_frontmatter(text)
    date = _extract_date(fm, source_name, date_regex)
    preamble, sections = _split_h2_sections(body)
    items: list[dict[str, Any]] = []
    items.extend(_extract_generic_bullets(preamble, date=date, source_id=source_id, category=""))

    for heading, sec_lines in sections:
        bullet_items = _extract_generic_bullets(sec_lines, date=date, source_id=source_id, category=heading)
        if bullet_items:
            items.extend(bullet_items)
            continue
        prose = "\n".join(line.rstrip() for line in sec_lines).strip()
        if not prose:
            continue
        links = _MD_LINK_RE.findall(prose)
        url = links[0][1].strip() if links else ""
        title = html.unescape(heading.strip())
        chash = _content_hash("digest", title, url or prose[:80])
        items.append(
            {
                "tier": "digest",
                "title": title,
                "url": url,
                "date": date,
                "source": source_id,
                "category": heading,
                "summary": prose,
                "content_hash": chash,
                "uri": digest_uri(source_id, date, "digest", chash),
            }
        )
    return {
        "title": fm.get("title") or (f"简报 {date}" if date else "简报"),
        "date": date,
        "radar": source_id,
        "parser_used": "generic_md",
        "frontmatter": fm,
        "items": items,
    }


def parse_digest_markdown(
    text: str,
    *,
    source_name: str = "",
    source_id: str = RADAR_SOURCE_ID,
    profile: DigestProfile | None = None,
) -> dict[str, Any]:
    """统一简报解析入口：按 profile.parser（auto/tiered_cn/generic_md）自动分派。"""
    prof = profile or DigestProfile()
    mode = detect_parser_mode(text, prof.parser)
    if mode == "tiered_cn":
        return parse_tiered_cn_markdown(
            text, source_name=source_name, source_id=source_id, date_regex=prof.date_regex
        )
    return parse_generic_digest_markdown(
        text, source_name=source_name, source_id=source_id, date_regex=prof.date_regex
    )


def filter_digest_items(
    items: list[dict[str, Any]],
    *,
    tiers: Sequence[str] = DEFAULT_TIERS,
    limit: int = 15,
    parser_used: str = "tiered_cn",
) -> list[dict[str, Any]]:
    """按层级白名单过滤并截断条目数（generic_md 的 digest 条目在默认过滤下自动透传）。"""
    allowed = {t.strip() for t in tiers if t and t.strip()}
    if parser_used == "generic_md":
        allowed.add("digest")
    selected = [it for it in items if it.get("tier") in allowed]
    cap = max(1, min(int(limit), 100))
    return selected[:cap]
