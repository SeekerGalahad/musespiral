"""B6-3 受众反馈导入器与确定性痛点/问句聚类（L1 Domain，零 I/O）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.3

支持三种本地导出格式（不内置任何平台爬虫）：
  - 纯文本（含 `[mm:ss]` / `[hh:mm:ss]` B 站弹幕前缀）
  - JSON（通用数组、B 站评论 `data.replies` / 弹幕导出结构）
  - CSV（自动表头映射：内容/评论/弹幕/text/content/comment 等）

全确定性管线（零时钟零随机零网络）：
  parse_feedback → filter_comments（水军/短水评/近重复去重）→ extract_insights（问句/痛点/弹幕时间桶高峰）
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

# 水军/纯情绪短评黑名单（归一化小写后精确匹配）
NOISE_EXACT: frozenset[str] = frozenset({
    "666", "6666", "66666", "支持", "点赞", "赞", "马克", "mark", "收藏",
    "已收藏", "收藏了", "催更", "不错", "很好", "太强了", "强", "牛", "牛逼",
    "nb", "nice", "good", "前排", "第一", "来了", "打卡", "哈哈", "哈哈哈",
    "哈哈哈哈", "三连", "已三连", "一键三连", "感谢分享", "谢谢分享", "学习了",
    "学到了", "up加油", "加油", "顶", "好", "好评", "有用", "干货", "收藏吃灰",
})

# 问句/高意图追问信号
_QUESTION_RE = re.compile(
    r"[？?]|怎么|如何|为什么|为啥|请问|能不能|能否|有没有|区别|对比|推荐|"
    r"哪个|哪款|教程|求教|求分享|怎么办|怎么解决|怎么配|怎么装|怎么用|支持.*吗|可以.*吗"
)

# 痛点/报错信号
_PAIN_RE = re.compile(
    r"报错|失败|踩坑|太难|卡住|很慢|太慢|崩了|崩溃|不兼容|找不到|没用|看不懂|"
    r"痛点|麻烦|翻车|太贵|限流|超时|乱码|丢失|覆盖|冲突|bug|error|fail|crash"
)

# 文本首部弹幕时间戳：[04:15] 或 [01:04:15]
_TS_PREFIX_RE = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(.+)$")

# 纯标点/表情/空白剥离
_PUNCT_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)

# 中文连续字块或英文词提取（用于确定性关键词聚类）
_CN_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_EN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,}")

# 聚类停用词（高频虚词/疑问词不作主题锚）
_STOPWORDS: frozenset[str] = frozenset({
    "怎么", "如何", "什么", "为什么", "为啥", "请问", "能不能", "有没有", "可以",
    "这个", "那个", "一下", "一个", "还是", "就是", "不是", "没有", "已经", "现在",
    "觉得", "感觉", "但是", "因为", "所以", "如果", "虽然", "而且", "或者", "以及",
    "自己", "大家", "老师", "博主", "视频", "文章", "内容", "问题", "办法", "方法",
    "the", "and", "for", "with", "that", "this", "from", "how", "why", "what",
})

# 弹幕时间桶宽度（秒）与高峰阈值
DANMAKU_BUCKET_SECONDS = 30
DANMAKU_PEAK_MIN_COUNT = 3


@dataclass(frozen=True)
class FeedbackComment:
    text: str
    platform: str = "generic"
    timestamp_s: int | None = None
    likes: int = 0
    author: str = ""


@dataclass(frozen=True)
class FeedbackInsight:
    topic: str
    kind: str  # "question" | "pain_point" | "danmaku_peak"
    count: int
    score: int
    platform: str
    sample_quotes: tuple[str, ...]
    timestamp_s: int | None = None
    high_intent: bool = False
    content_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "kind": self.kind,
            "count": self.count,
            "score": self.score,
            "platform": self.platform,
            "sample_quotes": list(self.sample_quotes),
            "timestamp_s": self.timestamp_s,
            "high_intent": self.high_intent,
            "content_hash": self.content_hash,
        }


def parse_timestamp_s(raw: Any) -> int | None:
    """解析 mm:ss / hh:mm:ss / 秒数 / 毫秒数为整数秒；无效返回 None。"""
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = int(raw)
        if val < 0:
            return None
        # B 站弹幕 progress 常见为毫秒（> 86400 视为毫秒）
        return val // 1000 if val > 86400 else val
    s = str(raw).strip()
    if not s:
        return None
    if s.isdigit():
        return parse_timestamp_s(int(s))
    parts = s.split(":")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0]) * 60 + int(parts[1])
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    return None


def _safe_int(raw: Any, default: int = 0) -> int:
    if isinstance(raw, bool):
        return default
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return default


def _extract_json_records(data: Any) -> list[Any]:
    """兼容通用数组与 B 站评论/弹幕嵌套 JSON 结构。"""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        inner = data.get("data")
        if isinstance(inner, dict):
            for key in ("replies", "comments", "danmaku", "items", "list"):
                val = inner.get(key)
                if isinstance(val, list):
                    return val
        for key in ("replies", "comments", "danmaku", "items", "list"):
            val = data.get(key)
            if isinstance(val, list):
                return val
    return []


def _record_to_comment(rec: Any, platform: str) -> FeedbackComment | None:
    if isinstance(rec, str):
        text = rec.strip()
        if not text:
            return None
        m = _TS_PREFIX_RE.match(text)
        if m:
            return FeedbackComment(
                text=m.group(2).strip(),
                platform=platform,
                timestamp_s=parse_timestamp_s(m.group(1)),
            )
        return FeedbackComment(text=text, platform=platform)
    if not isinstance(rec, dict):
        return None
    # B 站 reply: {"content": {"message": "..."}, "like": 12, "member": {"uname": "..."}}
    raw_content = rec.get("content")
    if isinstance(raw_content, dict):
        text = str(raw_content.get("message") or raw_content.get("text") or "").strip()
    else:
        text = str(
            raw_content
            or rec.get("text")
            or rec.get("comment")
            or rec.get("message")
            or rec.get("msg")
            or rec.get("body")
            or ""
        ).strip()
    if not text:
        return None
    ts = parse_timestamp_s(
        rec.get("timestamp_s")
        if rec.get("timestamp_s") is not None
        else (
            rec.get("progress")
            if rec.get("progress") is not None
            else (rec.get("timestamp") if rec.get("timestamp") is not None else rec.get("time"))
        )
    )
    likes = _safe_int(
        rec.get("likes")
        if rec.get("likes") is not None
        else (rec.get("like") if rec.get("like") is not None else rec.get("upvotes"))
    )
    member = rec.get("member")
    if isinstance(member, dict):
        author = str(member.get("uname") or "").strip()
    else:
        author = str(rec.get("author") or rec.get("user") or rec.get("uname") or "").strip()
    plat = str(rec.get("platform") or platform or "generic").strip() or "generic"
    return FeedbackComment(text=text, platform=plat, timestamp_s=ts, likes=likes, author=author)


def _parse_json(raw: str, platform: str) -> list[FeedbackComment]:
    data = json.loads(raw)
    out: list[FeedbackComment] = []
    for rec in _extract_json_records(data):
        c = _record_to_comment(rec, platform)
        if c is not None:
            out.append(c)
    return out


_CSV_TEXT_KEYS = ("content", "text", "comment", "message", "msg", "内容", "评论", "弹幕", "评论内容", "弹幕内容")
_CSV_LIKE_KEYS = ("likes", "like", "upvotes", "点赞", "点赞数")
_CSV_TIME_KEYS = ("timestamp_s", "timestamp", "time", "progress", "时间", "时间点", "弹幕时间")
_CSV_AUTHOR_KEYS = ("author", "user", "uname", "作者", "用户", "昵称")


def _first_col(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    lower_map = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for k in keys:
        if k.lower() in lower_map and str(lower_map[k.lower()] or "").strip():
            return lower_map[k.lower()]
    return None


def _parse_csv(raw: str, platform: str) -> list[FeedbackComment]:
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    if not reader.fieldnames:
        return []
    out: list[FeedbackComment] = []
    for row in reader:
        text = str(_first_col(row, _CSV_TEXT_KEYS) or "").strip()
        if not text:
            continue
        likes = _safe_int(_first_col(row, _CSV_LIKE_KEYS))
        ts = parse_timestamp_s(_first_col(row, _CSV_TIME_KEYS))
        author = str(_first_col(row, _CSV_AUTHOR_KEYS) or "").strip()
        out.append(FeedbackComment(text=text, platform=platform, timestamp_s=ts, likes=likes, author=author))
    return out


def _parse_text(raw: str, platform: str) -> list[FeedbackComment]:
    out: list[FeedbackComment] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        m = _TS_PREFIX_RE.match(s)
        if m:
            body = m.group(2).strip()
            if body:
                out.append(
                    FeedbackComment(
                        text=body,
                        platform=platform,
                        timestamp_s=parse_timestamp_s(m.group(1)),
                    )
                )
        else:
            out.append(FeedbackComment(text=s, platform=platform))
    return out


def _looks_like_csv(raw: str) -> bool:
    first_line = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")
    if "," not in first_line:
        return False
    cols = {c.strip().strip('"').strip("'").lower() for c in first_line.split(",")}
    return bool(cols & {k.lower() for k in _CSV_TEXT_KEYS})


def parse_feedback(
    raw: str,
    *,
    fmt: str = "auto",
    platform: str = "generic",
) -> list[FeedbackComment]:
    """多格式解析受众评论/弹幕 → FeedbackComment 列表。"""
    text = (raw or "").strip()
    if not text:
        return []
    mode = (fmt or "auto").strip().lower()
    if mode not in ("auto", "text", "json", "csv"):
        raise ValueError(f"不支持的反馈格式: {fmt!r}（可选: auto/text/json/csv）")

    if mode == "json" or (mode == "auto" and text[0] in "[{"):
        try:
            return _parse_json(text, platform)
        except json.JSONDecodeError:
            if mode == "json":
                raise ValueError("JSON 反馈内容解析失败") from None
    if mode == "csv" or (mode == "auto" and _looks_like_csv(text)):
        parsed = _parse_csv(text, platform)
        if parsed or mode == "csv":
            return parsed
    return _parse_text(text, platform)


def _norm_key(text: str) -> str:
    return _PUNCT_STRIP_RE.sub("", text).lower()


def is_noise_comment(text: str) -> bool:
    """判断是否为水军/纯表情/无信息短评。"""
    cleaned = _norm_key(text)
    if not cleaned:
        return True
    if cleaned in NOISE_EXACT:
        return True
    # 纯数字或重复单字（如 "666666" / "哈哈哈哈"）
    if cleaned.isdigit() or len(set(cleaned)) == 1:
        return True
    # 少于 4 个有效字符且不含疑问信号
    if len(cleaned) < 4 and not _QUESTION_RE.search(text):
        return True
    return False


def filter_comments(
    comments: list[FeedbackComment],
) -> tuple[list[tuple[FeedbackComment, int]], int]:
    """噪音过滤 + 精确/近重复去重 → ([(代表评论, 重复计数)], 滤除水军数)。"""
    kept: list[tuple[FeedbackComment, str, int]] = []
    noise_count = 0
    for c in comments:
        if is_noise_comment(c.text):
            noise_count += 1
            continue
        nk = _norm_key(c.text)
        merged = False
        for i, (rep, rep_nk, cnt) in enumerate(kept):
            if nk == rep_nk or (
                abs(len(nk) - len(rep_nk)) <= 4
                and difflib.SequenceMatcher(None, nk, rep_nk).ratio() >= 0.85
            ):
                better = c if c.likes > rep.likes else rep
                kept[i] = (better, rep_nk, cnt + 1)
                merged = True
                break
        if not merged:
            kept.append((c, nk, 1))
    return [(rep, cnt) for rep, _, cnt in kept], noise_count


def _extract_terms(text: str) -> list[str]:
    """提取确定性主题词（英文词 + 中文 2-3 字词干），剔除停用词。"""
    terms: list[str] = []
    for w in _EN_WORD_RE.findall(text):
        wl = w.lower()
        if wl not in _STOPWORDS:
            terms.append(wl)
    for run in _CN_RUN_RE.findall(text):
        if len(run) <= 4:
            if run not in _STOPWORDS:
                terms.append(run)
        else:
            for n in (2, 3):
                for i in range(0, len(run) - n + 1):
                    gram = run[i : i + n]
                    if gram not in _STOPWORDS:
                        terms.append(gram)
    return terms


def _classify_comment(text: str) -> tuple[str, bool]:
    """返回 (kind, high_intent)。"""
    is_q = bool(_QUESTION_RE.search(text))
    is_p = bool(_PAIN_RE.search(text))
    if is_q:
        return "question", True
    if is_p:
        return "pain_point", True
    return "pain_point", False


def _content_hash(platform: str, topic: str) -> str:
    return hashlib.sha1(f"{platform}|{topic}".encode("utf-8")).hexdigest()[:12]


def _format_mmss(sec: int) -> str:
    m, s = divmod(max(0, sec), 60)
    return f"{m:02d}:{s:02d}"


def extract_insights(
    comments: list[FeedbackComment],
    *,
    platform: str = "generic",
    max_insights: int = 12,
) -> list[FeedbackInsight]:
    """确定性问句/痛点聚类 + B 站弹幕时间桶高峰检测（同输入逐字节一致）。"""
    deduped, _ = filter_comments(comments)
    if not deduped:
        return []

    # 1. 弹幕时间桶高峰检测（30 秒窗，≥3 条非水评）
    buckets: dict[int, list[tuple[FeedbackComment, int]]] = defaultdict(list)
    for c, cnt in deduped:
        if c.timestamp_s is not None:
            b = (c.timestamp_s // DANMAKU_BUCKET_SECONDS) * DANMAKU_BUCKET_SECONDS
            buckets[b].append((c, cnt))

    insights: list[FeedbackInsight] = []
    for bucket_s in sorted(buckets):
        items = buckets[bucket_s]
        total_cnt = sum(cnt for _, cnt in items)
        if total_cnt < DANMAKU_PEAK_MIN_COUNT:
            continue
        quotes = tuple(c.text for c, _ in sorted(items, key=lambda x: (-x[1], -x[0].likes, x[0].text))[:3])
        has_q = any(_QUESTION_RE.search(c.text) or _PAIN_RE.search(c.text) for c, _ in items)
        topic = f"弹幕高峰 [{_format_mmss(bucket_s)}]：{quotes[0][:32]}"
        score = min(95, 45 + total_cnt * 5 + (10 if has_q else 0))
        insights.append(
            FeedbackInsight(
                topic=topic,
                kind="danmaku_peak",
                count=total_cnt,
                score=score,
                platform=platform,
                sample_quotes=quotes,
                timestamp_s=bucket_s,
                high_intent=has_q,
                content_hash=_content_hash(platform, topic),
            )
        )

    # 2. 基于关键词 TF 的问句/痛点聚类
    term_df: Counter[str] = Counter()
    entry_terms: list[tuple[FeedbackComment, int, set[str]]] = []
    for c, cnt in deduped:
        tset = set(_extract_terms(c.text))
        for t in tset:
            term_df[t] += cnt
        entry_terms.append((c, cnt, tset))

    clusters: dict[str, list[tuple[FeedbackComment, int]]] = defaultdict(list)
    for c, cnt, tset in entry_terms:
        if tset:
            # 选择文档频次最高、次选词长较长、再按字典序（完全确定性）
            anchor = max(tset, key=lambda t: (term_df[t], len(t), t))
        else:
            anchor = c.text[:16]
        clusters[anchor].append((c, cnt))

    for anchor in sorted(clusters):
        members = clusters[anchor]
        total_cnt = sum(cnt for _, cnt in members)
        sorted_members = sorted(members, key=lambda x: (-x[1], -x[0].likes, x[0].text))
        rep = sorted_members[0][0]
        kind, high_intent = _classify_comment(rep.text)
        # 只要簇内任一评论为问句或痛点即标记高意图
        if not high_intent:
            for m, _ in sorted_members[1:]:
                mk, hi = _classify_comment(m.text)
                if hi:
                    kind, high_intent = mk, True
                    break
        # 单条非高意图普通评论不进入选题洞察，避免低价值噪音污染雷达
        if total_cnt == 1 and not high_intent:
            continue
        quotes = tuple(m.text for m, _ in sorted_members[:3])
        topic = rep.text[:48] if total_cnt == 1 else f"围绕「{anchor}」的受众关注：{rep.text[:32]}"
        score = min(95, 45 + total_cnt * 5 + (10 if high_intent else 0))
        insights.append(
            FeedbackInsight(
                topic=topic,
                kind=kind,
                count=total_cnt,
                score=score,
                platform=platform,
                sample_quotes=quotes,
                timestamp_s=rep.timestamp_s,
                high_intent=high_intent,
                content_hash=_content_hash(platform, topic),
            )
        )

    insights.sort(key=lambda it: (-it.score, -it.count, it.kind, it.topic))
    return insights[:max_insights]


__all__ = [
    "DANMAKU_BUCKET_SECONDS",
    "DANMAKU_PEAK_MIN_COUNT",
    "FeedbackComment",
    "FeedbackInsight",
    "NOISE_EXACT",
    "extract_insights",
    "filter_comments",
    "is_noise_comment",
    "parse_feedback",
    "parse_timestamp_s",
]
