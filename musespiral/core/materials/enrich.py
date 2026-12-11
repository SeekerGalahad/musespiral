"""素材预加工纯函数（P1-2）——L2 零 I/O：输入提取 + 已解析候选归一化。

候选隔离红线：本模块只产「待人工采纳」的摘要/标签/要点，不碰
materials.jsonl、triage 任何键；落盘与采纳由 L3/L4 完成。
标签规范化唯一权威＝core/materials/tags.py（F77 同表），本模块只消费。

LLM 原始响应（```json 围栏 / 散文包裹）的 JSON 解析归 L3
`services/materials/enrich_service.py::parse_enrich_output`——core/materials
import 白名单（设计契约，tests/test_materials_model.py）禁 `json`，本模块只
接收**已解析对象**做校验与归一化。
"""
from __future__ import annotations

from typing import Any, Mapping

from .tags import MAX_TAG_CHARS, normalize_tag

DEFAULT_INPUT_MAX_CHARS = 3_000
MIN_EFFECTIVE_CHARS = 20
SUMMARY_MAX_CHARS = 120
KEY_POINT_MAX_CHARS = 80
MAX_SUGGESTED_TAGS = 5
MAX_KEY_POINTS = 3


def build_enrich_input(material: Mapping[str, Any], *, max_chars: int = DEFAULT_INPUT_MAX_CHARS) -> str:
    """素材 → 预加工输入文本；无有效正文（总有效字数 <20）返回 ""。

    取 origin.title + payload.text（优先）或 payload.meta.ocr_text /
    transcript，前 max_chars 字。标题只是前缀：正文不足 20 字时整体跳过
    （纯 link/video 无转写即在此被滤掉，零 LLM 调用）。
    """
    payload = material.get("payload") or {}
    meta = payload.get("meta") or {}
    body = str(payload.get("text") or "").strip()
    if not body and isinstance(meta, dict):
        body = str(meta.get("ocr_text") or meta.get("transcript") or "").strip()
    if len(body) < MIN_EFFECTIVE_CHARS:
        return ""
    title = str((material.get("origin") or {}).get("title") or "").strip()
    head = f"【标题】{title}\n\n【正文】\n" if title else ""
    return (head + body)[:max_chars]


def normalize_enrich_output(data: Any) -> dict[str, Any]:
    """已解析 AI 输出对象 → {ai_summary, suggested_tags, key_points}；缺非空摘要抛 ValueError。

    suggested_tags 逐个经 normalize_tag 规范化（丢弃非法/超 24 字项，
    去重保序最多 5）；key_points 去空、每条 ≤80 字、最多 3 条。
    非 dict 输入（含围栏原串未解析形态）一律 ValueError。
    """
    if not isinstance(data, dict):
        raise ValueError("预加工输出必须是 JSON 对象")
    summary = str(data.get("ai_summary") or "").strip()[:SUMMARY_MAX_CHARS]
    if not summary:
        raise ValueError("预加工输出缺少非空 ai_summary")
    tags: list[str] = []
    raw_tags = data.get("suggested_tags")
    if isinstance(raw_tags, list):
        for item in raw_tags:
            if not isinstance(item, str) or len(tags) >= MAX_SUGGESTED_TAGS:
                continue
            try:
                tag = normalize_tag(item)
            except ValueError:
                continue
            if len(tag) <= MAX_TAG_CHARS and tag not in tags:
                tags.append(tag)
    points: list[str] = []
    raw_points = data.get("key_points")
    if isinstance(raw_points, list):
        for item in raw_points:
            text = str(item or "").strip()[:KEY_POINT_MAX_CHARS] if isinstance(item, str) else ""
            if text and text not in points and len(points) < MAX_KEY_POINTS:
                points.append(text)
    return {"ai_summary": summary, "suggested_tags": tags, "key_points": points}
