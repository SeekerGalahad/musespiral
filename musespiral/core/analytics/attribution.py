"""确定性异常值与标题风格归因。样本不足时不编造结论。"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Sequence

_QUESTION = re.compile(r"[?？]|为什么|如何|凭什么|怎么")
_NUMBER = re.compile(r"\d+\s*[个条步种点]|[一二三四五六七八九十百]+\s*[个条步种点]")
_EMOTION = re.compile(r"[!！]|彻底|警惕|真相|血泪|千万别")
_DIMS = (
    "title_style",
    "word_bucket",
    "slop_bucket",
    "style_lock",
    "beat_template",
    "radar_trending",
)


def classify_title_style(title: str, explicit_style: str | None = None) -> str:
    allowed = {
        "问题式": "question",
        "数字式": "number",
        "情感式": "emotion",
        "question": "question",
        "number": "number",
        "emotion": "emotion",
        "plain": "plain",
    }
    if explicit_style and explicit_style in allowed:
        return allowed[explicit_style]
    text = title or ""
    if _QUESTION.search(text):
        return "question"
    if _NUMBER.search(text):
        return "number"
    if _EMOTION.search(text):
        return "emotion"
    return "plain"


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if num == num else None


def _has_metric(row: dict[str, Any]) -> bool:
    return (
        _to_float(row.get("metric_value")) is not None
        or _to_float(row.get("reads")) is not None
        or _to_float(row.get("shares")) is not None
    )


def _metric(row: dict[str, Any]) -> float:
    explicit = _to_float(row.get("metric_value"))
    if explicit is not None:
        return explicit
    reads = _to_float(row.get("reads")) or 0.0
    shares = _to_float(row.get("shares")) or 0.0
    return reads + shares * 5


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def _band(ratio: float) -> str:
    if ratio >= 3.0:
        return "breakout"
    if ratio >= 1.5:
        return "above_baseline"
    if ratio >= 0.6:
        return "normal"
    return "underperforming"


def compute_outlier_attribution(
    records: Sequence[dict[str, Any]],
    *,
    min_samples: int = 5,
) -> dict[str, Any]:
    rows = [dict(r) for r in records if _has_metric(r)]
    if len(rows) < min_samples:
        return {
            "sufficient": False,
            "reason": f"近窗口内带阅读/互动数据的已发布样本仅 {len(rows)} 篇（需 ≥ {min_samples} 篇），暂不生成归因结论",
            "sample_count": len(rows),
            "outliers": [],
            "features": {},
        }
    by_platform: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        by_platform[str(row.get("platform") or "unknown")].append(_metric(row))
    baselines = {name: _median(vals) for name, vals in by_platform.items()}
    ranked: list[dict[str, Any]] = []
    for row in rows:
        platform = str(row.get("platform") or "unknown")
        metric = _metric(row)
        ratio = metric / max(baselines[platform], 1.0)
        style = classify_title_style(str(row.get("title") or ""), row.get("title_style"))
        dims = {"title_style": style}
        for dim in _DIMS:
            if dim == "title_style":
                continue
            raw = row.get(dim)
            dims[dim] = str(raw) if raw not in (None, "") else "unknown"
        title = str(row.get("title") or "").strip()
        ranked.append({
            "article": row.get("article") or title or "",
            "title": title or str(row.get("article") or ""),
            "platform": platform,
            "metric_value": metric,
            "baseline": baselines[platform],
            "outlier_ratio": round(ratio, 3),
            "band": _band(ratio),
            "title_style": style,
            "_dims": dims,
        })
    ranked.sort(key=lambda item: item["outlier_ratio"], reverse=True)
    features: dict[str, list[dict[str, Any]]] = {}
    for dim in _DIMS:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for scored in ranked:
            groups[str(scored["_dims"][dim])].append(scored)
        features[dim] = [
            {
                "value": key,
                "count": len(items),
                "avg_ratio": round(sum(i["outlier_ratio"] for i in items) / len(items), 3),
                "median_metric": _median([i["metric_value"] for i in items]),
                "breakout_count": sum(1 for i in items if i["band"] == "breakout"),
            }
            for key, items in sorted(groups.items())
        ]
    for item in ranked:
        item.pop("_dims", None)
    return {
        "sufficient": True,
        "reason": "",
        "sample_count": len(rows),
        "baselines": baselines,
        "outliers": ranked,
        "features": features,
    }
