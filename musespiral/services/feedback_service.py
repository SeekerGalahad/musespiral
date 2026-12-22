"""B6-3 受众反馈导入与聚类落库服务（L2 Service，零 studio 依赖）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.3

职责：
  - import_feedback / import_feedback_file：多格式解析 → 水军过滤 → 确定性聚类
    → 可选 AI 深度聚类（task="feedback_cluster", cache=True，失败静默降级确定性）
    → 以 type="text" + payload.meta.sub_type="audience_feedback" 落入既有 materials 库
      （严格遵守不扩 MATERIAL_TYPES 7 元枚举的仓库铁律），按内容哈希幂等去重。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

from ..core.discovery import feedback as fb_core
from ..core.discovery import feedback_sources as fb_src
from ..core.materials import model as mat_model
from ..infra import feedback_fetch as fb_fetch
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..jobs.store import now_iso
from . import materials_service

ChatFn = Callable[..., str]

AUDIENCE_FEEDBACK_SUB_TYPE = "audience_feedback"

# F45 方言守门纳管模板（零供应商/模型名）
CLUSTER_PROMPT_TEMPLATE = (
    "你是一名内容选题分析师。以下是来自 {platform} 受众评论/弹幕的去噪代表条目。\n"
    "请将它们归纳为最多 6 个高价值选题洞察（高频追问或痛点）。\n"
    "仅输出 JSON 数组，每项包含：topic（简明选题标题，≤36字）、kind（question|pain_point）、"
    "count（估算提及条数，整数）、high_intent（布尔）、sample_quotes（1-3 条原话数组）。\n\n"
    "评论清单：\n{comments}\n"
)

_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")


def _parse_ai_clusters(text: str, platform: str) -> list[fb_core.FeedbackInsight] | None:
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    m = _JSON_ARRAY_RE.search(cleaned)
    if not m:
        return None
    try:
        rows = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(rows, list) or not rows:
        return None
    out: list[fb_core.FeedbackInsight] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        if not topic:
            continue
        kind = str(item.get("kind") or "question").strip()
        if kind not in ("question", "pain_point", "danmaku_peak"):
            kind = "question"
        try:
            count = max(1, int(item.get("count") or 1))
        except (TypeError, ValueError):
            count = 1
        high_intent = bool(item.get("high_intent", True))
        quotes_raw = item.get("sample_quotes")
        quotes = tuple(
            str(q).strip() for q in (quotes_raw if isinstance(quotes_raw, list) else []) if str(q).strip()
        )[:3]
        score = min(95, 45 + count * 5 + (10 if high_intent else 0))
        chash = hashlib.sha1(f"{platform}|{topic}".encode("utf-8")).hexdigest()[:12]
        out.append(
            fb_core.FeedbackInsight(
                topic=topic,
                kind=kind,
                count=count,
                score=score,
                platform=platform,
                sample_quotes=quotes,
                high_intent=high_intent,
                content_hash=chash,
            )
        )
    return out or None


def _persist_insights(
    insights: list[fb_core.FeedbackInsight],
    *,
    platform: str,
    source_label: str = "",
) -> dict[str, Any]:
    """将洞察幂等写入既有 materials 库（type=text + meta.sub_type=audience_feedback）。"""
    added = 0
    skipped = 0
    material_ids: list[str] = []
    stamp = now_iso()
    source_id = f"feedback:{platform}"

    for ins in insights:
        uri = f"feedback://{platform}/{ins.content_hash}"
        mid = mat_model.make_material_id(source_id, "text", uri)
        existing = materials_service.get_material(mid)
        if existing is not None:
            skipped += 1
            material_ids.append(mid)
            continue
        body_lines = [ins.topic]
        if ins.sample_quotes:
            body_lines.append("")
            body_lines.extend(f"- {q}" for q in ins.sample_quotes)
        row = mat_model.make_material(
            mtype="text",
            source_id=source_id,
            uri=uri,
            title=ins.topic,
            license="UNKNOWN",
            payload={
                "text": "\n".join(body_lines),
                "meta": {
                    "sub_type": AUDIENCE_FEEDBACK_SUB_TYPE,
                    "platform": ins.platform,
                    "source_label": source_label,
                    "kind": ins.kind,
                    "count": ins.count,
                    "score": ins.score,
                    "high_intent": ins.high_intent,
                    "timestamp_s": ins.timestamp_s,
                    "sample_quotes": list(ins.sample_quotes),
                    "content_hash": ins.content_hash,
                },
            },
            triage={
                "read": False,
                "starred": False,
                "enabled": True,
                "tags": [AUDIENCE_FEEDBACK_SUB_TYPE, ins.platform],
                "verified": False,
                "confidence": None,
            },
            material_id=mid,
            fetched_at=stamp,
        )
        try:
            materials_service.add_material(row)
            added += 1
        except ValueError:
            skipped += 1
        material_ids.append(mid)

    return {"added": added, "skipped": skipped, "material_ids": material_ids}


def import_feedback(
    raw_text: str,
    *,
    fmt: str = "auto",
    platform: str = "generic",
    source_label: str = "",
    use_ai: bool = False,
    persist: bool = True,
    max_insights: int = 12,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """导入评论/弹幕文本 → 过滤 → 聚类 → 幂等落库（反哺 #insight 选题雷达）。"""
    plat = (platform or "generic").strip().lower() or "generic"
    comments = fb_core.parse_feedback(raw_text, fmt=fmt, platform=plat)
    deduped, filtered_noise = fb_core.filter_comments(comments)
    insights = fb_core.extract_insights(comments, platform=plat, max_insights=max_insights)
    mode = "deterministic"

    if use_ai and deduped and (chat_fn is not None or ai_configured("feedback_cluster")):
        sample_lines = "\n".join(
            f"- ({cnt}x) {c.text}" for c, cnt in deduped[:60]
        )
        prompt = CLUSTER_PROMPT_TEMPLATE.format(platform=plat, comments=sample_lines)
        try:
            res = chat_policed(
                [{"role": "user", "content": prompt}],
                task="feedback_cluster",
                cache=True,
                template=CLUSTER_PROMPT_TEMPLATE,
                chat_fn=chat_fn,
            )
            ai_insights = _parse_ai_clusters(str(res.get("text") or ""), plat)
            if ai_insights:
                insights = ai_insights[:max_insights]
                mode = "ai"
        except AIError:
            pass

    persisted = (
        _persist_insights(insights, platform=plat, source_label=source_label)
        if persist and insights
        else {"added": 0, "skipped": 0, "material_ids": []}
    )

    return {
        "ok": True,
        "mode": mode,
        "platform": plat,
        "total_raw": len(comments),
        "filtered_noise": filtered_noise,
        "kept_comments": len(deduped),
        "insights": [ins.to_dict() for ins in insights],
        "persisted": persisted,
    }


def import_feedback_file(
    path: str | Path,
    *,
    fmt: str = "auto",
    platform: str = "generic",
    use_ai: bool = False,
    persist: bool = True,
    max_insights: int = 12,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """从本地文件（.txt/.csv/.json）导入受众反馈。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"反馈文件不存在: {file_path}")
    inferred_fmt = fmt
    if inferred_fmt == "auto":
        suf = file_path.suffix.lower()
        if suf == ".json":
            inferred_fmt = "json"
        elif suf == ".csv":
            inferred_fmt = "csv"
    raw_text = file_path.read_text(encoding="utf-8", errors="replace")
    return import_feedback(
        raw_text,
        fmt=inferred_fmt,
        platform=platform,
        source_label=file_path.name,
        use_ai=use_ai,
        persist=persist,
        max_insights=max_insights,
        chat_fn=chat_fn,
    )


_FALLBACK_HINT = "可改用人工粘贴评论/弹幕文本或上传 .txt/.csv/.json 文件"


def fetch_and_import_feedback(
    source_url: str,
    *,
    platform: str = "",
    max_items: int = fb_src.DEFAULT_MAX_ITEMS,
    use_ai: bool = False,
    persist: bool = True,
    max_insights: int = 12,
    fetch_fn: fb_fetch.FetchFn | None = None,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """只读拉取公开受众反馈源（B 站弹幕/HN/公开 RSS 或 JSON）并接入导入聚类管线。"""
    src = fb_src.detect_feedback_source(source_url)
    limit = max(1, min(int(max_items or fb_src.DEFAULT_MAX_ITEMS), fb_src.MAX_ITEMS_CEILING))
    resolved_plat = (platform or src.platform or "generic").strip().lower() or "generic"

    try:
        if src.kind == "bilibili_video":
            meta = fb_fetch.fetch_bilibili_pagelist(src.identifier, fetch_fn=fetch_fn)
            cid = fb_src.extract_bilibili_cid_from_pagelist(meta["text"])
            dm = fb_fetch.fetch_bilibili_danmaku_xml(cid, fetch_fn=fetch_fn)
            comments = fb_src.parse_bilibili_danmaku_xml(dm["text"], max_items=limit)
        elif src.kind == "bilibili_danmaku_xml":
            dm = fb_fetch.fetch_bilibili_danmaku_xml(src.cid, fetch_fn=fetch_fn)
            comments = fb_src.parse_bilibili_danmaku_xml(dm["text"], max_items=limit)
        elif src.kind == "hn_item":
            doc = fb_fetch.fetch_hn_item(src.identifier, fetch_fn=fetch_fn)
            comments = fb_src.parse_hn_item_json(doc["text"], max_items=limit)
        elif src.kind == "youtube_video":
            raise ValueError(
                "YouTube 单视频评论接口需 API 密钥，零认证模式请提供频道公开 Feed 链接"
                f"（youtube.com/feeds/videos.xml?channel_id=...），或{_FALLBACK_HINT}"
            )
        else:
            doc = fb_fetch.fetch_public_document(src.normalized_url, fetch_fn=fetch_fn)
            comments = fb_src.parse_public_document(
                doc["text"],
                content_type=str(doc.get("content_type") or ""),
                platform=resolved_plat,
                max_items=limit,
            )
    except fb_fetch.FeedbackFetchError as exc:
        raise ValueError(f"自动采集受众反馈失败（{exc}）；{_FALLBACK_HINT}") from None
    except ValueError as exc:
        # 解析期拒绝（如 DOCTYPE/XXE 防护、响应非公开 Feed 结构）同样降级为可读失败提示，
        # 引导人工粘贴，而非把底层安全策略原文直接抛给用户。
        raise ValueError(f"自动采集受众反馈失败（{exc}）；{_FALLBACK_HINT}") from None

    if not comments:
        raise ValueError(f"未能从该公开链接提取到有效评论或弹幕；{_FALLBACK_HINT}")

    payload_json = fb_src.comments_to_json_payload(comments)
    res = import_feedback(
        payload_json,
        fmt="json",
        platform=resolved_plat,
        source_label=src.normalized_url,
        use_ai=use_ai,
        persist=persist,
        max_insights=max_insights,
        chat_fn=chat_fn,
    )
    res["source_url"] = src.normalized_url
    res["source_kind"] = src.kind
    res["fetched_count"] = len(comments)
    return res


__all__ = [
    "AUDIENCE_FEEDBACK_SUB_TYPE",
    "CLUSTER_PROMPT_TEMPLATE",
    "fetch_and_import_feedback",
    "import_feedback",
    "import_feedback_file",
]
