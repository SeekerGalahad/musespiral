"""资讯雷达 Markdown 解析薄兼容层（re-export 自 `core/digest_engine.py`）。

保持 v1.3/v1.4 全部符号签名与行为 100% 兼容，实际实现统一收敛至 `digest_engine.py`。
"""
from __future__ import annotations

from typing import Any

from .digest_engine import (
    DEFAULT_TIERS,
    RADAR_SOURCE_ID,
    VALID_TIERS,
    filter_digest_items,
    is_sensitive_digest_path as is_sensitive_radar_path,
    parse_tiered_cn_markdown,
    radar_uri,
)


def parse_radar_markdown(text: str, *, source_name: str = "") -> dict[str, Any]:
    """兼容旧签名：解析分级中文资讯雷达 Markdown。"""
    return parse_tiered_cn_markdown(text, source_name=source_name, source_id=RADAR_SOURCE_ID)


def filter_radar_items(
    items: list[dict[str, Any]],
    *,
    tiers: tuple[str, ...] = DEFAULT_TIERS,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """兼容旧签名：按层级白名单过滤并截断条目数。"""
    return filter_digest_items(items, tiers=tiers, limit=limit, parser_used="tiered_cn")


__all__ = [
    "DEFAULT_TIERS",
    "RADAR_SOURCE_ID",
    "VALID_TIERS",
    "filter_radar_items",
    "is_sensitive_radar_path",
    "parse_radar_markdown",
    "radar_uri",
]
