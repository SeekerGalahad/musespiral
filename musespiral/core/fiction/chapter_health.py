"""小说章节实时一致性与伏笔体检（Phase 5B · Slice B3 / HR-03，L1 Domain 纯计算零 I/O）。

在作者点击「定稿」前提供零 LLM、毫秒级的三维度确定性体检：
  1. `new_entities`       ：本章高频出现（≥2 次）或以书名/称谓引号标注、尚未登记到 Codex 设定集的候选实体；
  2. `hook_reminders`     ：已超期或长期悬而未决的伏笔清单（提醒作者是否在本章埋/收）；
  3. `consistency_alerts` ：已标注退场/死亡的实体在本章中以非回忆语境再次现身发言或行动。
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable, Mapping

# 称谓/对话主语提取模式（中文 2-4 字人名/实体 + 常见动词/引号）
_SPEAKER_RE = re.compile(
    r"(?<![一-龥])([一-龥]{2,4})(?:说道|问道|冷笑|笑道|开口|转身|低声|微微|皱眉|沉声|叹道|喊道|走来|点头|摇头|盯着|看向|拔出)"
)
_BRACKET_ENTITY_RE = re.compile(r"[「『《]([^」』》\n]{2,10})[」』》]")

# 高频停用词（过滤误报的代词、副词、时间词与常见动作）
_STOP_WORDS: frozenset[str] = frozenset({
    "自己", "他们", "她们", "我们", "你们", "大家", "众人", "所有人", "什么", "怎么",
    "为什么", "这个", "那个", "这里", "那里", "现在", "刚才", "突然", "忽然", "立刻",
    "马上", "已经", "还是", "但是", "可是", "然而", "不过", "只是", "因为", "所以",
    "如果", "虽然", "但是", "时候", "地方", "东西", "事情", "问题", "声音", "眼神",
    "目光", "心里", "心中", "脑海", "身体", "面前", "身后", "旁边", "片刻", "瞬间",
    "男人", "女人", "少年", "少女", "老人", "青年", "男子", "女子", "对方", "来人",
    "系统", "面板", "任务", "世界", "规则",
})

_DECEASED_STATUSES: frozenset[str] = frozenset({
    "dead", "deceased", "killed", "retired", "exited",
    "已故", "死亡", "已死", "身亡", "阵亡", "退场",
})

_DECEASED_BODY_RE = re.compile(r"(?:状态[:：]\s*(?:已故|死亡|已死|身亡|阵亡|退场)|已(?:经)?(?:死亡|身亡|阵亡|故去))")
_FLASHBACK_CUE_RE = re.compile(r"(?:回忆|想起|记得|当年|生前|曾(?:经)?|梦中|梦里|遗言|墓碑|忌日|祭奠|如果.+还在)")


def _known_names(cards: Iterable[Mapping[str, Any]]) -> set[str]:
    names: set[str] = set()
    for c in cards:
        name = str(c.get("name") or c.get("title") or "").strip()
        if name:
            names.add(name)
        aliases = c.get("aliases")
        if isinstance(aliases, (list, tuple)):
            for a in aliases:
                s = str(a).strip()
                if s:
                    names.add(s)
    return names


def _is_deceased_card(card: Mapping[str, Any]) -> bool:
    status = str(card.get("status") or "").strip().lower()
    if status in _DECEASED_STATUSES:
        return True
    tags = card.get("tags")
    if isinstance(tags, (list, tuple)):
        for t in tags:
            if str(t).strip().lower() in _DECEASED_STATUSES:
                return True
    body = str(card.get("body") or card.get("summary") or "")
    return bool(_DECEASED_BODY_RE.search(body))


def _snippet_around(text: str, term: str, radius: int = 24) -> str:
    idx = text.find(term)
    if idx < 0:
        return ""
    start = max(0, idx - radius)
    end = min(len(text), idx + len(term) + radius)
    return text[start:end].replace("\n", " ").strip()


def _detect_new_entities(text: str, known: set[str], *, limit: int = 8) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for m in _SPEAKER_RE.finditer(text):
        cand = m.group(1).strip()
        if cand and cand not in _STOP_WORDS and cand not in known:
            counts[cand] += 1
    for m in _BRACKET_ENTITY_RE.finditer(text):
        cand = m.group(1).strip()
        if 2 <= len(cand) <= 8 and cand not in _STOP_WORDS and cand not in known:
            counts[cand] += 1

    out: list[dict[str, Any]] = []
    for name, cnt in counts.most_common(limit * 2):
        if cnt < 2:
            continue
        # 避免已知长名的子串误报
        if any(name in k for k in known if len(k) > len(name)):
            continue
        out.append({
            "name": name,
            "count": cnt,
            "sample": _snippet_around(text, name),
        })
        if len(out) >= limit:
            break
    return out


def _detect_hook_reminders(
    hooks: Iterable[Mapping[str, Any]],
    *,
    chapter_text: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    reminders: list[dict[str, Any]] = []
    for h in hooks:
        status = str(h.get("derived_status") or h.get("status") or "").strip().lower()
        if status in ("paid", "resolved", "closed", "dropped", "已回收", "已弃用"):
            continue
        title = str(h.get("title") or h.get("summary") or h.get("id") or "").strip()
        if not title:
            continue
        overdue = bool(h.get("overdue") or status == "overdue")
        age = int(h.get("age_chapters") or h.get("since_chapters") or 0)
        mentioned = title in chapter_text or any(
            str(kw).strip() in chapter_text
            for kw in (h.get("keywords") or [])
            if str(kw).strip()
        )
        if overdue or age >= 5:
            reminders.append({
                "id": str(h.get("id") or ""),
                "title": title,
                "status": status or "open",
                "overdue_chapters": age,
                "mentioned_in_chapter": mentioned,
                "severity": "warn" if overdue else "info",
            })
    reminders.sort(key=lambda r: (0 if r["severity"] == "warn" else 1, -r["overdue_chapters"]))
    return reminders[:limit]


def _detect_consistency_alerts(
    text: str,
    cards: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    for card in cards:
        if not _is_deceased_card(card):
            continue
        names = [str(card.get("name") or "").strip()]
        aliases = card.get("aliases")
        if isinstance(aliases, (list, tuple)):
            names.extend(str(a).strip() for a in aliases if str(a).strip())
        names = [n for n in names if len(n) >= 2]
        if not names:
            continue
        for para in paragraphs:
            hit = next((n for n in names if n in para), None)
            if hit is None:
                continue
            if _FLASHBACK_CUE_RE.search(para):
                continue
            alerts.append({
                "entity_id": str(card.get("id") or ""),
                "entity_name": names[0],
                "kind": "deceased_reappear",
                "severity": "warn",
                "message": f"设定为已退场/已故的「{names[0]}」在本章非回忆语境中出现：{para[:48]}",
            })
            break
    return alerts


def check_chapter_health(
    chapter_text: str,
    *,
    cards: Iterable[Mapping[str, Any]] = (),
    hooks: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """零 LLM 章节实时体检：返回新实体、伏笔提醒与设定一致性告警。"""
    text = str(chapter_text or "")
    card_list = list(cards)
    hook_list = list(hooks)
    known = _known_names(card_list)

    new_entities = _detect_new_entities(text, known)
    hook_reminders = _detect_hook_reminders(hook_list, chapter_text=text)
    consistency_alerts = _detect_consistency_alerts(text, card_list)

    return {
        "new_entities": new_entities,
        "hook_reminders": hook_reminders,
        "consistency_alerts": consistency_alerts,
        "summary": {
            "new_entities_count": len(new_entities),
            "hook_reminders_count": len(hook_reminders),
            "consistency_alerts_count": len(consistency_alerts),
            "healthy": (len(consistency_alerts) == 0 and all(r["severity"] != "warn" for r in hook_reminders)),
        },
    }


__all__ = ["check_chapter_health"]
