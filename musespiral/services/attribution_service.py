"""发布归因。只读现算，不写文章，也不写文风。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .. import config
from ..core.analytics.attribution import compute_outlier_attribution
from ..core.discovery.scanner import split_frontmatter
from ..core.quality.slop import score_slop
from ..infra.ai import ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.ai.prompts import load_override
from ..jobs.store import now_iso
from .publish.publish_log_service import merge_logs

_SLOP_CACHE_MAX = 512
_SLOP_CACHE: dict[tuple[str, int], str] = {}

ChatFn = Callable[[str], Any]
BRIEF_PROMPT = (
    "根据确定性归因矩阵写 3 条下周创作建议。"
    "只输出 JSON：{\"suggestions\":[{\"title\":\"\",\"rationale\":\"\",\"action_hint\":\"\"}]}。\n"
    "{{matrix}}"
)


class AttributionError(ValueError):
    """天数不在允许范围。"""


def _home(home_dir: Path | None) -> Path:
    return Path(home_dir) if home_dir is not None else config.home_dir()


def _days(value: object, default: int = 90) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not 7 <= value <= 365:
        raise AttributionError("days 必须是 7 到 365 的整数")
    return value


def _parse_ts(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def _article_path(root: Path, article: object) -> Path | None:
    rel = str(article or "").strip().lstrip("/")
    if not rel or ".." in Path(rel).parts:
        return None
    path = (root / rel).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def _word_bucket(count: int) -> str:
    if count < 1500:
        return "<1500"
    if count <= 3500:
        return "1500-3500"
    return ">3500"


def _style_lock(path: Path) -> str:
    side = path.with_name(path.stem + ".visual.json")
    if not side.is_file():
        return "unknown"
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return "unknown"
    lock = data.get("style_lock") if isinstance(data, dict) else None
    if isinstance(lock, dict):
        name = str(lock.get("name") or lock.get("id") or "").strip()
        return name or "locked"
    return "unknown"


def _radar_titles(home: Path) -> set[str] | None:
    path = home / "topic_radar" / "latest.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    titles: set[str] = set()
    for row in data.get("candidates") or []:
        if isinstance(row, dict):
            title = str(row.get("title") or row.get("topic") or "").strip()
            if title:
                titles.add(title)
    return titles


def _record(root: Path, row: dict[str, Any], radar: set[str] | None) -> dict[str, Any]:
    path = _article_path(root, row.get("article"))
    meta: dict[str, str] = {}
    body = ""
    style_lock = "unknown"
    if path is not None:
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = split_frontmatter(text)
        key = (str(path), path.stat().st_mtime_ns)
        style_lock = _style_lock(path)
        if key not in _SLOP_CACHE:
            if len(_SLOP_CACHE) >= _SLOP_CACHE_MAX:
                _SLOP_CACHE.pop(next(iter(_SLOP_CACHE)))
            _SLOP_CACHE[key] = score_slop(body).grade if body.strip() else "unknown"
        slop_bucket = _SLOP_CACHE[key]
        word_bucket = _word_bucket(len("".join(body.split())))
    else:
        slop_bucket = "unknown"
        word_bucket = "unknown"
    title = str(row.get("title") or meta.get("title") or (path.stem if path else "")).strip()
    if radar is None:
        trending = "unknown"
    else:
        trending = "yes" if title and title in radar else "no"
    return {
        "article": row.get("article") or title,
        "title": title,
        "platform": row.get("platform") or "unknown",
        "ts": row.get("ts"),
        "reads": row.get("reads"),
        "shares": row.get("shares"),
        "title_style": meta.get("title_style"),
        "word_bucket": word_bucket,
        "slop_bucket": slop_bucket,
        "style_lock": style_lock,
        "beat_template": meta.get("beat_template") or "unknown",
        "radar_trending": trending,
    }


def build_attribution_report(root: Path, *, days: int = 90, home_dir: Path | None = None) -> dict[str, Any]:
    """近窗口带阅读或分享的发布记录。样本不足时不编造结论。"""
    window = _days(days)
    home = _home(home_dir)
    now = _parse_ts(now_iso()) or datetime.now().replace(microsecond=0)
    radar = _radar_titles(home)
    records = []
    for row in merge_logs(root):
        ts = _parse_ts(row.get("ts"))
        if ts is None or (now - ts).total_seconds() > window * 86400:
            continue
        if row.get("reads") is None and row.get("shares") is None:
            continue
        records.append(_record(Path(root), row, radar))
    report = compute_outlier_attribution(records)
    report["ok"] = True
    report["days"] = window
    return report


def _fallback(report: dict[str, Any]) -> list[dict[str, str]]:
    picks: list[tuple[float, str, dict[str, Any]]] = []
    for name, rows in (report.get("features") or {}).items():
        for row in rows:
            if row.get("value") in (None, "", "unknown"):
                continue
            picks.append((float(row.get("avg_ratio") or 0), str(name), row))
    picks.sort(key=lambda item: item[0], reverse=True)
    out = [
        {
            "title": f"沿用{name}={row['value']}",
            "rationale": f"该取值平均倍率 {ratio}",
            "action_hint": "下一篇继续使用这个取值",
        }
        for ratio, name, row in picks[:3]
    ]
    return out or [{
        "title": "先积累带阅读数的发布",
        "rationale": "样本刚过线，特征还不稳定",
        "action_hint": "回填阅读和分享后再看矩阵",
    }]


def _ask(report: dict[str, Any], chat_fn: ChatFn | None) -> list[dict[str, str]] | None:
    matrix = json.dumps(report.get("features") or {}, ensure_ascii=False)
    template = load_override("attribution_brief") or BRIEF_PROMPT
    filled = template.replace("{{matrix}}", matrix[:6000])
    try:
        if chat_fn is not None:
            raw = chat_fn(filled)
            text = raw if isinstance(raw, str) else str((raw or {}).get("text") or "")
        elif ai_configured("attribution_brief"):
            text = str(chat_policed(
                [{"role": "user", "content": filled}],
                task="attribution_brief",
                cache=False,
                template=template,
            ).get("text") or "")
        else:
            return None
    except Exception:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    rows = parsed.get("suggestions") if isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows[:3]:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        if title:
            out.append({
                "title": title,
                "rationale": str(row.get("rationale") or "").strip(),
                "action_hint": str(row.get("action_hint") or "").strip(),
            })
    return out or None


def generate_attribution_brief(
    root: Path, *, days: int = 90, chat_fn: ChatFn | None = None, home_dir: Path | None = None,
) -> dict[str, Any]:
    """样本不足不调用模型。模型不可用时退回确定性建议。"""
    report = build_attribution_report(root, days=days, home_dir=home_dir)
    if not report.get("sufficient"):
        return {"ok": False, "error": "带效果数据的样本不足 5 篇，暂不消耗 AI 生成复盘建议"}
    suggestions = _ask(report, chat_fn)
    if suggestions:
        return {"ok": True, "mode": "ai", "suggestions": suggestions}
    return {"ok": True, "mode": "deterministic_fallback", "suggestions": _fallback(report)}
