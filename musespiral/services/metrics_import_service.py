"""平台表现数据导入与标题风格加权服务（HR-05，L3 Service）。

将公众号/小红书/知乎导出的 CSV/Excel 表现报表匹配回填至 `publish_log.jsonl`
（按 `(title, platform)` 幂等原地更新，避免重复导入导致样本数翻倍），
并从归因矩阵计算确定性标题风格权重（0.8x–1.4x）反哺 `#insight`。
"""
from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core.analytics.metrics_import import parse_metrics_csv, parse_metrics_xlsx
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso
from . import attribution_service
from .publish.publish_log_service import merge_logs, root_log_path

MAX_XLSX_BYTES = 4 * 1024 * 1024


def _norm_title(title: object) -> str:
    return "".join(str(title or "").strip().lower().split())


def _norm_plat(platform: object, default: str = "mp") -> str:
    return str(platform or "").strip().lower() or default


def _normalize_ts(raw: object) -> str:
    text = str(raw or "").strip()
    if not text:
        return now_iso()
    candidate = text.replace(" ", "T")
    if len(candidate) == 10 and candidate[4] == "-" and candidate[7] == "-":
        candidate += "T12:00:00"
    try:
        datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        return candidate
    except ValueError:
        return now_iso()


def compute_title_style_weights(report: dict[str, Any]) -> dict[str, float]:
    """从归因报告计算标题风格加权系数（样本不足返回空字典）。"""
    if not report.get("sufficient"):
        return {}
    buckets = (report.get("features") or {}).get("title_style") or []
    weights: dict[str, float] = {}
    for b in buckets:
        style = str(b.get("value") or "").strip()
        if not style or style == "unknown":
            continue
        ratio = float(b.get("avg_ratio") or 1.0)
        weights[style] = round(max(0.8, min(1.4, ratio)), 2)
    return weights


def import_platform_metrics(
    root: Path,
    *,
    csv_text: str | None = None,
    xlsx_b64: str | None = None,
    platform: str = "mp",
    days: int = 90,
) -> dict[str, Any]:
    """导入平台表现报表并幂等回填至 `root/publish_log.jsonl`，返回导入与归因摘要。"""
    default_plat = _norm_plat(platform, "mp")
    if xlsx_b64 and xlsx_b64.strip():
        try:
            raw = base64.b64decode(xlsx_b64.strip(), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("xlsx_b64 不是合法的 Base64 编码") from exc
        if len(raw) > MAX_XLSX_BYTES:
            raise ValueError("Excel 文件超过 4 MB 上限")
        rows = parse_metrics_xlsx(raw, default_platform=default_plat)
    elif csv_text and csv_text.strip():
        rows = parse_metrics_csv(csv_text, default_platform=default_plat)
    else:
        raise ValueError("csv_text 与 xlsx_b64 至少提供一项")

    existing = merge_logs(root)
    by_title: dict[str, dict[str, Any]] = {}
    for item in existing:
        nt = _norm_title(item.get("title"))
        if nt:
            by_title[nt] = item

    log_path = root_log_path(root)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    # 读取 root/publish_log.jsonl 原行并建立 (norm_title, platform) 索引实现幂等原地更新
    raw_lines: list[bytes] = (
        log_path.read_bytes().splitlines() if log_path.is_file() else []
    )
    index_by_key: dict[tuple[str, str], int] = {}
    parsed_by_idx: dict[int, dict[str, Any]] = {}
    for idx, line in enumerate(raw_lines):
        try:
            obj = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict):
            continue
        parsed_by_idx[idx] = obj
        nt = _norm_title(obj.get("title"))
        if nt:
            index_by_key[(nt, _norm_plat(obj.get("platform"), default_plat))] = idx

    imported = 0
    matched = 0
    for row in rows:
        nt = _norm_title(row.get("title"))
        hit = by_title.get(nt)
        if hit is not None:
            matched += 1
        plat = _norm_plat(row.get("platform") or (hit.get("platform") if hit else ""), default_plat)
        key = (nt, plat)
        if key in index_by_key:
            idx = index_by_key[key]
            base_obj = dict(parsed_by_idx[idx])
            base_obj.setdefault("action", "publish")
            base_obj.setdefault("platform", plat)
            base_obj.setdefault("title", row["title"])
            if not base_obj.get("article"):
                base_obj["article"] = (hit.get("article") if hit else None) or row["title"]
            if row.get("ts"):
                base_obj["ts"] = _normalize_ts(row["ts"])
            elif not base_obj.get("ts"):
                base_obj["ts"] = now_iso()
            for metric_key in ("reads", "shares", "likes", "completion_rate"):
                if metric_key in row:
                    base_obj[metric_key] = row[metric_key]
            parsed_by_idx[idx] = base_obj
            raw_lines[idx] = json.dumps(base_obj, ensure_ascii=False).encode("utf-8")
        else:
            entry: dict[str, Any] = {
                "ts": _normalize_ts(row.get("ts") or (hit.get("ts") if hit else "")),
                "action": "publish",
                "source": "metrics_import",
                "platform": plat,
                "title": row["title"],
                "article": (hit.get("article") if hit else None) or row["title"],
            }
            for metric_key in ("reads", "shares", "likes", "completion_rate"):
                if metric_key in row:
                    entry[metric_key] = row[metric_key]
            new_idx = len(raw_lines)
            raw_lines.append(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
            parsed_by_idx[new_idx] = entry
            if nt:
                index_by_key[key] = new_idx
        imported += 1

    if imported:
        atomic_write_bytes(log_path, b"\n".join(raw_lines) + b"\n")

    report = attribution_service.build_attribution_report(root, days=days)
    return {
        "ok": True,
        "parsed": len(rows),
        "imported": imported,
        "matched_existing": matched,
        "skipped": max(0, len(rows) - imported),
        "attribution_sample_count": report.get("sample_count", 0),
        "sufficient": bool(report.get("sufficient")),
        "title_style_weights": compute_title_style_weights(report),
    }
