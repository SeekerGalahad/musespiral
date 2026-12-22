"""轨道 D2：knowledge-hub 资讯雷达 Markdown 纯领域解析器（L2 Domain，零 I/O）。

职责：
  1. `is_sensitive_radar_path()`：硬拒绝 `99-敏感归档.md` 及任何含 `敏感` / `sensitive`
     的路径，构筑敏感域隔离的第一道纯函数防线；
  2. `parse_radar_markdown()`：结构化解析 `docs/资讯雷达/资讯雷达-YYYY-MM-DD.md`
     的 YAML frontmatter、`## 今日综述` 编号综述条目与 `## 今日要点（S 级 ...）`
     要点列表（同时兼容 A 级 / 普通链接列表），零文件/网络 I/O；
  3. `radar_uri()`：按 `(date, tier, content_hash)` 生成稳定内容寻址 URI，
     保证重复导入 `materials.jsonl` 天然幂等去重。
"""
from __future__ import annotations

import hashlib
import html
import re
from typing import Any

RADAR_SOURCE_ID = "knowledge_hub_radar"
DEFAULT_TIERS: tuple[str, ...] = ("synthesis", "S")
VALID_TIERS: tuple[str, ...] = ("synthesis", "S", "A", "B")

_SENSITIVE_MARKERS: tuple[str, ...] = (
    "99-敏感",
    "敏感归档",
    "敏感",
    "sensitive",
    "private_archive",
)

_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_FM_LINE_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")
_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_SYNTHESIS_ITEM_RE = re.compile(r"^(\d+)\.\s+\*\*(.+?)\*\*\s*$")
_SYNTHESIS_PLAIN_RE = re.compile(r"^(\d+)\.\s+(.+?)\s*$")
_BULLET_LINK_RE = re.compile(r"^-\s+\[([^\]]+)\]\((https?://[^)\s]+)\)(.*)$")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def is_sensitive_radar_path(path_str: str) -> bool:
    """判定路径是否命中敏感归档黑名单（纯字符串，大小写无关）。"""
    normalized = str(path_str or "").replace("\\", "/").strip()
    if not normalized:
        return False
    low = normalized.lower()
    for marker in _SENSITIVE_MARKERS:
        if marker in low:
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
        k = lm.group(1).strip()
        v = lm.group(2).strip().strip('"').strip("'")
        meta[k] = v
    return meta, text[m.end() :]


def _content_hash(tier: str, title: str, url: str) -> str:
    raw = f"{tier}|{title.strip()}|{url.strip()}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def radar_uri(date: str, tier: str, content_hash: str) -> str:
    """稳定内容寻址 URI：`radar://<date>/<tier>/<hash8>`。"""
    day = date.strip() or "undated"
    return f"radar://{day}/{tier}/{content_hash[:8]}"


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


def _parse_synthesis_block(lines: list[str], date: str) -> list[dict[str, Any]]:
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
        cur["uri"] = radar_uri(date, "synthesis", chash)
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
                if cur["why_important"]:
                    cur["why_important"] += " " + body
                else:
                    cur["why_important"] = body
    _flush()
    return items


def _parse_bullet_section(lines: list[str], tier: str, date: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal cur
        if cur is None:
            return
        cur["summary"] = "\n".join(cur.pop("_summary_lines")).strip()
        chash = _content_hash(tier, cur["title"], cur["url"])
        cur["content_hash"] = chash
        cur["uri"] = radar_uri(date, tier, chash)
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
            # 形如 `· Source · Category`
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


def parse_radar_markdown(
    text: str,
    *,
    source_name: str = "",
) -> dict[str, Any]:
    """解析资讯雷达 Markdown 文本，返回 frontmatter + 结构化 items（零 I/O）。"""
    if source_name and is_sensitive_radar_path(source_name):
        raise ValueError(f"敏感归档路径已硬拒绝: {source_name}")

    fm, body = _parse_frontmatter(text)
    date = fm.get("generated_at", "").strip()
    if not date and source_name:
        dm = _DATE_RE.search(source_name)
        if dm:
            date = dm.group(1)

    sections: list[tuple[str, list[str]]] = []
    cur_heading = ""
    cur_lines: list[str] = []
    for line in body.splitlines():
        hm = _H2_RE.match(line.strip())
        if hm:
            if cur_heading:
                sections.append((cur_heading, cur_lines))
            cur_heading = hm.group(1).strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_heading:
        sections.append((cur_heading, cur_lines))

    all_items: list[dict[str, Any]] = []
    for heading, sec_lines in sections:
        tier = _detect_section_tier(heading)
        if tier is None:
            continue
        if tier == "synthesis":
            all_items.extend(_parse_synthesis_block(sec_lines, date))
        else:
            all_items.extend(_parse_bullet_section(sec_lines, tier, date))

    return {
        "title": fm.get("title") or (f"资讯雷达 {date}" if date else "资讯雷达"),
        "date": date,
        "radar": fm.get("radar") or "info_radar",
        "frontmatter": fm,
        "items": all_items,
    }


def filter_radar_items(
    items: list[dict[str, Any]],
    *,
    tiers: tuple[str, ...] = DEFAULT_TIERS,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """按层级白名单过滤并截断条目数（纯函数）。"""
    allowed = {t.strip() for t in tiers if t and t.strip()}
    selected = [it for it in items if it.get("tier") in allowed]
    cap = max(1, min(int(limit), 100))
    return selected[:cap]


__all__ = [
    "DEFAULT_TIERS",
    "RADAR_SOURCE_ID",
    "VALID_TIERS",
    "filter_radar_items",
    "is_sensitive_radar_path",
    "parse_radar_markdown",
    "radar_uri",
]
