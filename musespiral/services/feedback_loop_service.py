"""读者反馈 → 选题与写作约束自动回流闭环服务（轨道 C2，L2 Service）。

严格遵循红线：
  1. 预览先行：`distill_actions()` 绝不静默改写 `writing_constraints.json` 或 `VOICE.md`；
  2. 显式确认：`promote_constraints()` / `promote_topics()` 仅落盘用户勾选的条目；
  3. 独立文件持久化：`~/.musespiral/writing_constraints.json`，零侵入旧工作区与 `VOICE.md`；
  4. Prompt 注入限额：最多注入 Top 8 条启用中的高权重规则，防 Prompt 膨胀，并返回 `applied_constraint_ids`。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

from .. import config
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import chat_policed
from ..infra.storage.filesystem import atomic_write_bytes
from ..jobs.store import now_iso as _now_iso

CONSTRAINTS_FILENAME = "writing_constraints.json"
SCHEMA_VERSION = 1
MAX_CONSTRAINTS = 128
MAX_INJECT_CONSTRAINTS = 8
_CATEGORIES = frozenset({"avoid", "emphasize", "structure"})
_LOCK = threading.RLock()

# F45 方言守门纳管（零模型/厂商名）
DISTILL_PROMPT_TEMPLATE = (
    "你是一名资深内容主编。请分析以下经过清洗的读者评论，提炼两类可执行产出：\n"
    "1. writing_constraints：下一轮写作应遵守的具体约束（category 仅限 avoid|emphasize|structure，"
    "含 rule_text、evidence_quotes、confidence 0-1）；\n"
    "2. next_topics：读者明确想看或追问的新选题（含 title、angle、target_audience）。\n"
    "仅输出合法 JSON 对象：{{\"writing_constraints\": [...], \"next_topics\": [...]}}。\n\n"
    "读者评论：\n{comments}\n"
)

_SPAM_RE = re.compile(
    r"(加\s*[vV微]|vx[:：\s]|暴富|日入过万|刷单|兼职日结|扫码领|领资料|秘籍\d{4,}|http[s]?://)",
    re.I,
)
_TOPIC_QUOTE_RE = re.compile(r"《([^《》]{3,48})》")
_TOPIC_ASK_RE = re.compile(r"(?:能不能|可以|希望|求|想看|专门)(?:再)?(?:写|出|讲|聊)(?:一期|一篇|个|下)?([^，。？！\n]{4,36})")
_JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


class FeedbackLoopError(ValueError):
    """反馈回流闭环业务校验错误。"""


def constraints_path(*, home_dir: Path | None = None) -> Path:
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    return base / CONSTRAINTS_FILENAME


def _make_constraint_id(rule_text: str) -> str:
    digest = hashlib.sha1(rule_text.strip().encode("utf-8")).hexdigest()[:10]
    return f"wc_{digest}"


def _is_spam(text: str) -> bool:
    s = (text or "").strip()
    if len(s) < 4:
        return True
    return bool(_SPAM_RE.search(s))


def _normalize_constraint(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise FeedbackLoopError("constraint 必须是对象")
    rule_text = str(raw.get("rule_text") or "").strip()
    if not rule_text or len(rule_text) > 240:
        raise FeedbackLoopError("rule_text 必须为 1–240 字非空字符串")
    cid = str(raw.get("id") or "").strip() or _make_constraint_id(rule_text)
    category = str(raw.get("category") or "emphasize").strip().lower()
    if category not in _CATEGORIES:
        category = "emphasize"
    quotes_raw = raw.get("evidence_quotes") or []
    quotes = [str(q).strip()[:160] for q in quotes_raw if str(q).strip()][:5] if isinstance(quotes_raw, list) else []
    try:
        conf = float(raw.get("confidence", 0.8))
    except (TypeError, ValueError):
        conf = 0.8
    conf = round(max(0.0, min(1.0, conf)), 2)
    scope = str(raw.get("scope") or "global").strip() or "global"
    src_raw = raw.get("source_feedback_ids") or []
    src_ids = [str(x).strip() for x in src_raw if str(x).strip()][:20] if isinstance(src_raw, list) else []
    now = _now_iso()
    return {
        "id": cid,
        "rule_text": rule_text,
        "category": category,
        "evidence_quotes": quotes,
        "confidence": conf,
        "enabled": bool(raw.get("enabled", True)),
        "scope": scope,
        "source_feedback_ids": src_ids,
        "created_at": str(raw.get("created_at") or now),
        "updated_at": now,
    }


def _load_constraints(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    raw_items = data.get("items") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_items:
        try:
            norm = _normalize_constraint(row)
        except FeedbackLoopError:
            continue
        if norm["id"] in seen:
            continue
        seen.add(norm["id"])
        out.append(norm)
    return out


def _save_constraints(path: Path, items: list[dict[str, Any]]) -> None:
    payload = {"schema_version": SCHEMA_VERSION, "items": items}
    raw_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, raw_bytes)


def list_constraints(
    *, enabled_only: bool = False, scope: str | None = None, home_dir: Path | None = None
) -> dict[str, Any]:
    items = _load_constraints(constraints_path(home_dir=home_dir))
    if enabled_only:
        items = [it for it in items if it.get("enabled", True)]
    if scope:
        target = scope.strip()
        items = [it for it in items if it.get("scope") in ("global", target)]
    return {"ok": True, "items": items, "total": len(items)}


def _parse_raw_comments(raw_text: str) -> list[dict[str, str]]:
    """宽容解析 CSV / JSON / 纯文本评论为 `[{platform, author, comment}]`。"""
    text = (raw_text or "").strip()
    if not text:
        return []
    if text.startswith("[") or text.startswith("{"):
        try:
            parsed = json.loads(text)
            rows = parsed if isinstance(parsed, list) else parsed.get("comments", [])
            out = []
            for r in rows:
                if isinstance(r, str) and r.strip():
                    out.append({"platform": "generic", "author": "", "comment": r.strip()})
                elif isinstance(r, dict):
                    c = str(r.get("comment") or r.get("text") or r.get("content") or "").strip()
                    if c:
                        out.append({
                            "platform": str(r.get("platform") or "generic"),
                            "author": str(r.get("author") or ""),
                            "comment": c,
                        })
            if out:
                return out
        except json.JSONDecodeError:
            pass
    first_line = text.splitlines()[0].lower()
    if "," in first_line and ("comment" in first_line or "内容" in first_line or "评论" in first_line):
        reader = csv.DictReader(io.StringIO(text))
        out = []
        for row in reader:
            c = str(row.get("comment") or row.get("评论") or row.get("内容") or "").strip()
            if c:
                out.append({
                    "platform": str(row.get("platform") or row.get("平台") or "generic").strip(),
                    "author": str(row.get("author") or row.get("作者") or "").strip(),
                    "comment": c,
                })
        if out:
            return out
    return [
        {"platform": "generic", "author": "", "comment": line.strip()}
        for line in text.splitlines()
        if line.strip()
    ]


def _collect_feedback_comments(
    *,
    feedback_ids: list[str] | None = None,
    raw_text: str = "",
) -> tuple[list[dict[str, str]], list[str], int]:
    """收集并过滤水军，返回 `(clean_comments, source_ids, spam_filtered_count)`。"""
    collected: list[dict[str, str]] = []
    used_ids: list[str] = []

    if raw_text and raw_text.strip():
        collected.extend(_parse_raw_comments(raw_text))

    from . import materials_service

    if feedback_ids:
        for mid in feedback_ids:
            row = materials_service.get_material(str(mid).strip())
            if not row:
                continue
            used_ids.append(row["id"])
            payload = row.get("payload") or {}
            txt = str(payload.get("text") or payload.get("summary") or "").strip()
            if txt:
                for line in txt.splitlines():
                    if line.strip():
                        collected.append({"platform": "material", "author": "", "comment": line.strip()})
            for sample in payload.get("samples") or payload.get("quotes") or []:
                s = str(sample).strip()
                if s:
                    collected.append({"platform": "material", "author": "", "comment": s})
    elif not collected:
        # 自动拉取素材库里最近的 audience_feedback 素材
        for row in materials_service.list_materials(limit=50):
            meta = (row.get("payload") or {}).get("meta") or {}
            if meta.get("sub_type") != "audience_feedback":
                continue
            used_ids.append(row["id"])
            payload = row.get("payload") or {}
            txt = str(payload.get("text") or payload.get("summary") or "").strip()
            if txt:
                collected.append({"platform": "material", "author": "", "comment": txt})

    clean: list[dict[str, str]] = []
    spam_n = 0
    for item in collected:
        if _is_spam(item["comment"]):
            spam_n += 1
        else:
            clean.append(item)
    return clean, used_ids, spam_n


def _deterministic_distill(
    comments: list[dict[str, str]], source_ids: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """确定性关键词/模式提炼（无 LLM 或 AI 失败时的可靠兜底）。"""
    constraints: list[dict[str, Any]] = []
    topics: list[dict[str, Any]] = []
    seen_rules: set[str] = set()
    seen_topics: set[str] = set()

    # 规则模板匹配
    rule_patterns = [
        (
            r"(耗时|实测|数据|表格|Token|多少秒|对比)",
            "emphasize",
            "技术评测与方法论文章必须附带真实实测耗时与 Token/成本对比表格，避免只讲原理。",
        ),
        (
            r"(太长|啰嗦|废话|精简|直奔主题)",
            "avoid",
            "避免冗长铺垫与重复表述，开篇直接给出核心结论与可验证数据。",
        ),
        (
            r"(步骤|实操|代码|截图|案例|复现)",
            "structure",
            "每个核心观点后补充可复现的实操步骤或具体案例。",
        ),
    ]
    for pat, cat, rule_text in rule_patterns:
        regex = re.compile(pat, re.I)
        hits = [c["comment"] for c in comments if regex.search(c["comment"])]
        if hits and rule_text not in seen_rules:
            seen_rules.add(rule_text)
            constraints.append({
                "id": _make_constraint_id(rule_text),
                "rule_text": rule_text,
                "category": cat,
                "evidence_quotes": hits[:3],
                "confidence": round(min(0.95, 0.72 + 0.08 * len(hits)), 2),
                "source_feedback_ids": list(source_ids),
            })

    # 选题抽取
    for c in comments:
        txt = c["comment"]
        m_q = _TOPIC_QUOTE_RE.search(txt)
        if m_q:
            title = m_q.group(1).strip()
            if title and title not in seen_topics:
                seen_topics.add(title)
                topics.append({
                    "title": title,
                    "angle": f"回应读者直接点题：{txt[:80]}",
                    "target_audience": "关注实战落地的创作者与开发者",
                    "source_feedback_ids": list(source_ids),
                })
                continue
        m_a = _TOPIC_ASK_RE.search(txt)
        if m_a:
            title = m_a.group(1).strip("《》：: ")
            if len(title) >= 4 and title not in seen_topics:
                seen_topics.add(title)
                topics.append({
                    "title": title,
                    "angle": f"来自读者追问：{txt[:80]}",
                    "target_audience": "订阅读者",
                    "source_feedback_ids": list(source_ids),
                })

    if not constraints and comments:
        rule = f"针对读者高频反馈（{comments[0]['comment'][:32]}），在下篇成稿中显式回应并给出实证细节。"
        constraints.append({
            "id": _make_constraint_id(rule),
            "rule_text": rule,
            "category": "emphasize",
            "evidence_quotes": [c["comment"][:120] for c in comments[:2]],
            "confidence": 0.7,
            "source_feedback_ids": list(source_ids),
        })
    return constraints, topics


def distill_actions(
    *,
    feedback_ids: list[str] | None = None,
    raw_text: str = "",
    use_ai: bool = True,
    chat_fn: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """将读者评论提炼为候选写作约束与候选选题（纯预览，零写盘）。"""
    comments, source_ids, spam_n = _collect_feedback_comments(
        feedback_ids=feedback_ids, raw_text=raw_text
    )
    if not comments:
        raise FeedbackLoopError("没有可用于提炼的有效读者评论（可能全部为空或已被水军过滤）")

    mode = "deterministic"
    constraints: list[dict[str, Any]] = []
    topics: list[dict[str, Any]] = []

    if use_ai and (chat_fn is not None or ai_configured("feedback_distill")):
        joined = "\n".join(f"- [{c['platform']}] {c['comment']}" for c in comments[:60])
        try:
            prompt = DISTILL_PROMPT_TEMPLATE.format(comments=joined)
            res = chat_policed(
                [{"role": "user", "content": prompt}],
                task="feedback_distill",
                cache=True,
                template=DISTILL_PROMPT_TEMPLATE,
                chat_fn=chat_fn,
            )
            m = _JSON_OBJ_RE.search(str(res.get("text") or ""))
            if m:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict):
                    for r in parsed.get("writing_constraints") or []:
                        if isinstance(r, dict) and str(r.get("rule_text") or "").strip():
                            rt = str(r["rule_text"]).strip()
                            constraints.append({
                                "id": str(r.get("id") or _make_constraint_id(rt)),
                                "rule_text": rt,
                                "category": str(r.get("category") or "emphasize").lower(),
                                "evidence_quotes": list(r.get("evidence_quotes") or [])[:3],
                                "confidence": float(r.get("confidence", 0.8)),
                                "source_feedback_ids": list(source_ids),
                            })
                    for t in parsed.get("next_topics") or []:
                        if isinstance(t, dict) and str(t.get("title") or "").strip():
                            topics.append({
                                "title": str(t["title"]).strip(),
                                "angle": str(t.get("angle") or "").strip(),
                                "target_audience": str(t.get("target_audience") or "读者").strip(),
                                "source_feedback_ids": list(source_ids),
                            })
                    if constraints or topics:
                        mode = "ai"
        except (AIError, json.JSONDecodeError, ValueError, TypeError, KeyError):
            pass

    if not constraints and not topics:
        constraints, topics = _deterministic_distill(comments, source_ids)

    return {
        "ok": True,
        "mode": mode,
        "comments_used": len(comments),
        "spam_filtered": spam_n,
        "writing_constraints": constraints,
        "next_topics": topics,
    }


def promote_constraints(
    constraints: list[dict[str, Any]],
    *,
    sync_voice_md: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """显式采纳用户勾选的写作约束并原子写入 `writing_constraints.json`。"""
    if not isinstance(constraints, list) or not constraints:
        raise FeedbackLoopError("constraints 必须为非空数组")
    path = constraints_path(home_dir=home_dir)
    normalized = [_normalize_constraint(c) for c in constraints]
    with _LOCK:
        existing = _load_constraints(path)
        by_id = {it["id"]: it for it in existing}
        added_ids: list[str] = []
        updated_ids: list[str] = []
        for item in normalized:
            if item["id"] in by_id:
                by_id[item["id"]] = item
                updated_ids.append(item["id"])
            else:
                if len(by_id) >= MAX_CONSTRAINTS:
                    raise FeedbackLoopError(f"写作约束数量已达上限 ({MAX_CONSTRAINTS})")
                by_id[item["id"]] = item
                added_ids.append(item["id"])
        merged = list(by_id.values())
        _save_constraints(path, merged)

    voice_synced = False
    if sync_voice_md:
        from . import voice_service

        profile = voice_service.load_voice_profile()
        rules = list(profile.get("rhetoric_rules") or [])
        for it in normalized:
            if it["rule_text"] not in rules:
                rules.append(it["rule_text"])
        profile["rhetoric_rules"] = rules
        voice_service.save_voice_profile(profile)
        voice_synced = True

    return {
        "ok": True,
        "added_ids": added_ids,
        "updated_ids": updated_ids,
        "total": len(merged),
        "items": merged,
        "voice_synced": voice_synced,
    }


def promote_topics(topics: list[dict[str, Any]]) -> dict[str, Any]:
    """将用户勾选的候选选题写入素材库选题池（sub_type=topic_idea）。"""
    if not isinstance(topics, list) or not topics:
        raise FeedbackLoopError("topics 必须为非空数组")
    from ..core.materials import model as mat_model
    from . import materials_service

    created: list[dict[str, Any]] = []
    now = _now_iso()
    for t in topics:
        if not isinstance(t, dict):
            continue
        title = str(t.get("title") or "").strip()
        if not title:
            continue
        angle = str(t.get("angle") or "").strip()
        audience = str(t.get("target_audience") or "").strip()
        src_ids = list(t.get("source_feedback_ids") or [])
        slug_hash = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
        row = mat_model.make_material(
            mtype="text",
            source_id="feedback_loop",
            uri=f"topic://feedback/{slug_hash}",
            title=title,
            payload={
                "text": f"# {title}\n\n切入角度：{angle}\n目标读者：{audience}".strip(),
                "meta": {
                    "sub_type": "topic_idea",
                    "angle": angle,
                    "target_audience": audience,
                    "source_feedback_ids": src_ids,
                },
            },
            fetched_at=now,
        )
        saved = materials_service.add_material(row)
        created.append({"id": saved["id"], "title": title, "angle": angle})

    if not created:
        raise FeedbackLoopError("没有有效的选题标题可采纳")
    return {"ok": True, "promoted": created, "total": len(created)}


def update_constraint(
    constraint_id: str,
    *,
    enabled: bool | None = None,
    rule_text: str | None = None,
    scope: str | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """更新单条读者反馈写作约束（启用/暂停、修订规则文本或作用域），原子落盘。"""
    cid = str(constraint_id or "").strip()
    if not cid:
        raise FeedbackLoopError("缺少必填字段 id")
    if enabled is None and rule_text is None and scope is None:
        raise FeedbackLoopError("至少提供 enabled / rule_text / scope 之一")
    path = constraints_path(home_dir=home_dir)
    with _LOCK:
        existing = _load_constraints(path)
        target: dict[str, Any] | None = None
        for item in existing:
            if item["id"] == cid:
                target = item
                break
        if target is None:
            raise FeedbackLoopError(f"未找到指定写作约束: {cid}")
        if enabled is not None:
            target["enabled"] = bool(enabled)
        if rule_text is not None:
            clean_rule = str(rule_text).strip()
            if not clean_rule or len(clean_rule) > 240:
                raise FeedbackLoopError("rule_text 必须为 1–240 字非空字符串")
            target["rule_text"] = clean_rule
        if scope is not None:
            clean_scope = str(scope).strip()
            if not clean_scope:
                raise FeedbackLoopError("scope 不能为空")
            target["scope"] = clean_scope
        target["updated_at"] = _now_iso()
        _save_constraints(path, existing)
        enabled_count = sum(1 for it in existing if it.get("enabled", True))
    return {
        "ok": True,
        "item": target,
        "enabled_total": enabled_count,
        "total": len(existing),
    }


def delete_constraint(
    constraint_id: str, *, home_dir: Path | None = None
) -> dict[str, Any]:
    """删除指定读者反馈写作约束并原子落盘。"""
    cid = str(constraint_id or "").strip()
    if not cid:
        raise FeedbackLoopError("缺少必填字段 id")
    path = constraints_path(home_dir=home_dir)
    with _LOCK:
        existing = _load_constraints(path)
        kept = [it for it in existing if it["id"] != cid]
        if len(kept) == len(existing):
            raise FeedbackLoopError(f"未找到指定写作约束: {cid}")
        _save_constraints(path, kept)
    return {
        "ok": True,
        "deleted_id": cid,
        "remaining": len(kept),
    }


def active_constraints_for_prompt(
    *, limit: int = MAX_INJECT_CONSTRAINTS, scope: str | None = None, home_dir: Path | None = None
) -> tuple[str, list[str]]:
    """读取启用中的写作约束（最多 Top 8 条），返回 `(prompt_section, applied_ids)`。"""
    res = list_constraints(enabled_only=True, scope=scope, home_dir=home_dir)
    items = sorted(
        res["items"],
        key=lambda x: (float(x.get("confidence", 0.0)), str(x.get("updated_at", ""))),
        reverse=True,
    )[: max(1, min(limit, MAX_INJECT_CONSTRAINTS))]
    if not items:
        return "", []
    lines = ["【读者反馈写作约束（必须遵守以下已确认的读者改进要求）】"]
    ids: list[str] = []
    for it in items:
        ids.append(it["id"])
        cat = it.get("category", "emphasize")
        lines.append(f"- [{cat}] {it['rule_text']}")
    return "\n".join(lines), ids


__all__ = [
    "CONSTRAINTS_FILENAME",
    "DISTILL_PROMPT_TEMPLATE",
    "FeedbackLoopError",
    "MAX_CONSTRAINTS",
    "MAX_INJECT_CONSTRAINTS",
    "active_constraints_for_prompt",
    "constraints_path",
    "delete_constraint",
    "distill_actions",
    "list_constraints",
    "promote_constraints",
    "promote_topics",
    "update_constraint",
]
