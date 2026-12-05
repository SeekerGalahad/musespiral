"""按拍扩写（01 §4.3，job `fiction_expand`）。

「拒绝一键整章」的机器化表达：调用方选中的 1–N 个 `todo`/`drafting` 节拍
（`done` 须显式 rewrite），本次请求 `sum(target_chars)` 不得超过
`book.yaml::fiction.expand_max_chars`（默认 1,200，硬上限 3,000）——超限
在**提交期**拒绝（400，零 LLM 调用零 job）。

上下文装配是**固定节序**：① 场景上下文 = C2 装配器输出的 ContextBundle
整体（内含风格 / 世界规则 / POV 卡 / 事实 / 伏笔 / 在场卡 / 命中卡 /
语义召回 / 本章已写尾部——本服务自己不拼任何设定文本）② 节拍契约 ③ 输出
协议。每个节拍一次调用、一份候选；候选先落盘再发 `fiction.candidate_ready`
（00 §3.7），**不直写正文**——采纳走既有 `/api/book/node/apply`（hunk）。

确定性后检（零 LLM）：`must_include` 逐项字面命中、`must_not_include`
零命中（命中即「泄漏风险」红标）、字数在 `target_chars ±30%`、
`score_slop()` 分数与档位、`hook_refs` 关键词是否出现。

取消是**丢弃式**：`chat_policed` 非流式、无 HTTP 取消——检查点在逐拍调用
界；已发出但未落盘的调用**不中断、费用如实入账**（文案写明），未开始的
扩写放弃；已完成落盘的候选保留。同章同时只允许一个扩写 job（409）。
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from typing import Any, Callable

import yaml

from ...core.fiction.beats import Beat, find_beat
from ...core.quality.slop import score_slop
from ...core.tree import ops
from ...core.tree.count import count_chars
from ...infra.ai import gateway
from ...infra.ai.profiles import load_ai_config, resolve_profile_name
from ...infra.events import default_bus
from ...infra.storage.tree_fs import NODE_ID_RE, BookFs
from ..book.store import BookNotFoundError, load_book, load_node
from .beats_service import load_sheet
from .context_service import SceneRequest, assemble_context

__all__ = [
    "JOB_KIND",
    "CandidateNotFoundError",
    "ExpandBusyError",
    "ExpandError",
    "ExpandLimitError",
    "DEFAULT_MAX_CHARS",
    "HARD_MAX_CHARS",
    "discard_candidate",
    "expand_beats_now",
    "expand_limit",
    "list_candidates",
    "submit_expand",
]

JOB_KIND = "fiction_expand"
TASK = "fiction_expand"
CANDIDATES_DIR = "state/candidates"
DISCARDED_DIR = "state/candidates/discarded"
DEFAULT_MAX_CHARS = 1200
HARD_MAX_CHARS = 3000
DISCARD_KEEP = 5  # 丢弃池滚动保 5 份（01 §0.5 expand/discard）
TOLERANCE = 0.3  # 字数后检容差 ±30%
_ALLOWED_STATUS = ("drafting", "revising")
_CANDIDATE_STEM_RE = re.compile(r"^n\d{6}-b\d+(?:-\d+)?-\d{8}-\d{6}(?:-\d+)?$")

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[tuple[str, str]] = set()


class ExpandError(ValueError):
    """扩写请求不合法（表现层 400）。"""


class ExpandLimitError(ExpandError):
    """sum(target_chars) 超过字数闸（表现层 400；零 LLM 调用零 job）。"""


class ExpandBusyError(RuntimeError):
    """同章已有扩写 job 在跑（表现层 409）。"""


class CandidateNotFoundError(LookupError):
    """候选稿不存在（表现层 404）。"""


def expand_limit(root: str | Any, slug: str) -> int:
    """书级字数闸：`book.yaml::fiction.expand_max_chars`（缺省/坏值回落
    1,200；配置高于硬顶时按硬顶 3,000 收口）。"""
    fs = BookFs(root, slug)
    limit = DEFAULT_MAX_CHARS
    try:
        book = yaml.safe_load(fs.read_text("book.yaml"))
    except (FileNotFoundError, yaml.YAMLError):
        book = None
    if isinstance(book, dict):
        fiction = book.get("fiction")
        value = fiction.get("expand_max_chars") if isinstance(fiction, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            limit = value
    return min(limit, HARD_MAX_CHARS)


# ---- 提示词（组装点在 DIALECT_SCAN_FILES；零模型/供应商方言）----


def _context_section(layers: dict[str, str]) -> str:
    """① 场景上下文：装配器 ContextBundle 的各层正文整体（空层跳过）。"""
    parts = [f"### {key}\n{text.strip()}" for key, text in layers.items() if text.strip()]
    return "\n\n".join(parts) if parts else "（本章尚无已写正文与设定）"


def _beat_section(beat: Beat) -> str:
    """② 节拍契约：must / must_not / goal / conflict / outcome / delta / handoff。"""
    lines = [
        f"- 节拍 {beat.id}《{beat.title}》（purpose: {beat.purpose}，目标约 {beat.target_chars} 字）"
    ]
    if beat.summary:
        lines.append(f"- 概要：{beat.summary}")
    if beat.goal:
        lines.append(f"- 目标（Goal）：{beat.goal}")
    if beat.conflict:
        lines.append(f"- 冲突（Conflict）：{beat.conflict}")
    if beat.outcome:
        lines.append(f"- 结果（Outcome）：{beat.outcome}")
    if beat.delta:
        lines.append(f"- 状态变化（Delta）：{beat.delta}")
    if beat.handoff_to_next:
        lines.append(f"- 交给下一拍（Handoff）：{beat.handoff_to_next}")
    if beat.must_include:
        lines.append("- 必须出现：" + "、".join(beat.must_include))
    if beat.must_not_include:
        lines.append("- 禁止出现：" + "、".join(beat.must_not_include))
    return "\n".join(lines)


_PROTOCOL_SECTION = (
    "[输出协议]\n"
    "只输出正文段落：不要标题、不要节拍标记、不要任何解释或前后缀。"
)


def _build_messages(layers: dict[str, str], beat: Beat) -> list[dict[str, str]]:
    """固定节序：① 场景上下文 ② 节拍契约 ③ 输出协议（01 §4.3）。"""
    content = "\n\n".join(
        (
            "[场景上下文]（已按视角过滤与预算装配）\n" + _context_section(layers),
            "[节拍契约]\n" + _beat_section(beat),
            _PROTOCOL_SECTION,
        )
    )
    return [{"role": "user", "content": content}]


# ---- 后检（零 LLM）----


def _read_hooks(fs: BookFs) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(fs.read_text("state/hooks.json"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    rows = data.get("hooks") if isinstance(data, dict) else data
    return {
        str(h.get("id")): h
        for h in (rows or [])
        if isinstance(h, dict) and h.get("id")
    }


def postcheck(text: str, beat: Beat, hooks_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """确定性后检 → checks 徽章数据（01 §4.3）。"""
    missing = [w for w in beat.must_include if w not in text]
    leaks = [w for w in beat.must_not_include if w in text]
    chars = count_chars(text)
    floor = round(beat.target_chars * (1 - TOLERANCE))
    ceiling = round(beat.target_chars * (1 + TOLERANCE))
    report = score_slop(text)
    hook_rows = []
    for hid in beat.hook_refs:
        hook = hooks_by_id.get(hid)
        kws = [str(k) for k in (hook.get("keywords") or []) if str(k)] if hook else []
        if not kws and hook is not None:
            title = str(hook.get("title") or hid).strip()
            kws = [title] if title else []
        hook_rows.append(
            {"id": hid, "keywords": [{"kw": k, "found": k in text} for k in kws]}
        )
    return {
        "must_include": {"missing": missing, "ok": not missing},
        "must_not_include": {"hits": leaks, "ok": not leaks, "risk": "泄漏风险" if leaks else ""},
        "chars": {
            "target": beat.target_chars,
            "actual": chars,
            "tolerance": TOLERANCE,
            "ok": floor <= chars <= ceiling,
        },
        "slop": {"score": report.score, "grade": report.grade},
        "hooks": hook_rows,
    }


# ---- 候选稿落盘 / 读面 / 丢弃 ----


def _candidate_rel(node_id: str, bid: str, ts: str, seq: int = 0) -> str:
    suffix = f"-{seq}" if seq else ""
    return f"{CANDIDATES_DIR}/{node_id}-{bid}-{ts}{suffix}"


def _event(slug: str, node_id: str, bid: str) -> None:
    """候选落盘后发 `fiction.candidate_ready`（先落盘后发布；失败不阻断）。"""
    try:
        default_bus().publish("fiction.candidate_ready", {"slug": slug, "node_id": node_id, "bid": bid})
    except Exception:  # noqa: BLE001 — 通知失败绝不阻断任务执行
        pass


def _model_name() -> str:
    model = load_ai_config(TASK).get("model")
    return str(model or resolve_profile_name(TASK) or "")


def _chat(messages: list[dict[str, str]], *, chat_fn: Any) -> dict[str, Any]:
    """唯一 LLM 出口（治理层：预算 → 记账；cache=False 生成类纪律）。"""
    return gateway.chat_policed(messages, task=TASK, cache=False, chat_fn=chat_fn)


def expand_beats_now(
    root: str | Any,
    slug: str,
    node_id: str,
    bids: list[str],
    *,
    rewrite: bool = False,
    chat_fn: Any = None,
    embed_fn: Any = None,
    available: Any = None,
    style_text: str = "",
    should_stop: Callable[[], bool] | None = None,
    job_id: str = "",
) -> dict[str, Any]:
    """同步按拍扩写（测试直调 / job body 调用）。逐拍一次调用、一份候选。

    抛：BookNotFoundError（书/节点不存在）· ExpandError（节拍表缺失 /
    选中拍不合法）· ExpandLimitError（超字数闸）。取消走 `should_stop`
    检查点（调用界生效；调用不中断、费用如实入账）。
    """
    del rewrite  # rewrite 只影响提交期校验（done 拍放行）；运行期无差别
    sheet = load_sheet(root, slug, node_id)
    if sheet is None:
        raise ExpandError("本章还没有节拍表（先保存或 AI 起节拍）")
    known = {b.id for b in sheet.beats}
    unknown = [b for b in bids if b not in known]
    if unknown:
        raise ExpandError(f"选中的节拍不存在: {', '.join(unknown)}")
    fs = BookFs(root, slug)
    hooks_by_id = _read_hooks(fs)
    limit = expand_limit(root, slug)
    selected = [find_beat(sheet, b) for b in bids]
    total = sum(beat.target_chars for beat in selected if beat is not None)
    if total > limit:
        raise ExpandLimitError(
            f"本次扩写目标字数合计 {total} 超过上限 {limit}（book.yaml::fiction.expand_max_chars，"
            f"硬顶 {HARD_MAX_CHARS}）——请分批或调低单拍目标"
        )
    node_view = load_node(root, slug, node_id)
    base_sha, base_status = node_view.sha256, node_view.meta.status

    stopped = should_stop or (lambda: False)
    landed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    dropped_billed = 0
    for bid in bids:
        if stopped():
            skipped.append({"bid": bid, "reason": "cancelled"})
            continue
        beat = find_beat(sheet, bid)
        assert beat is not None  # 上方已校验 bids ⊆ known
        bundle = assemble_context(
            root,
            SceneRequest(slug=slug, node_id=node_id, scene_id=_scene_for(node_view, bid)),
            embed_fn=embed_fn,
            available=available,
            style_text=style_text,
        )
        out = _chat(_build_messages(bundle["layers"], beat), chat_fn=chat_fn)
        text = str(out.get("text") or "").strip()
        if stopped():
            # 丢弃式取消：调用已发出且完成——不中断、费用如实入账，结果不落候选
            dropped_billed += 1
            skipped.append({"bid": bid, "reason": "cancelled_after_call"})
            continue
        # 回调落盘前校验（五问 Q2）：节点仍 drafting/revising 且 sha 未变
        now_view = load_node(root, slug, node_id)
        if now_view.meta.status not in _ALLOWED_STATUS or now_view.sha256 != base_sha:
            skipped.append(
                {
                    "bid": bid,
                    "reason": (
                        f"节点状态已变为 {now_view.meta.status}"
                        if now_view.meta.status != base_status
                        else "正文在扩写期间被修改（sha 已变）"
                    ),
                }
            )
            continue
        checks = postcheck(text, beat, hooks_by_id)
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        rel = _candidate_rel(node_id, bid, ts)
        seq = 0
        while fs.exists(rel + ".md") or fs.exists(rel + ".json"):
            seq += 1
            rel = _candidate_rel(node_id, bid, ts, seq)
        fs.write_text_atomic(rel + ".md", text)
        meta_row = {
            "node_id": node_id,
            "bid": bid,
            "model": _model_name(),
            "chars": checks["chars"]["actual"],
            "target_chars": beat.target_chars,
            "checks": checks,
            "created": datetime.now().isoformat(timespec="seconds"),
            "job_id": job_id,
        }
        fs.write_text_atomic(
            rel + ".json", json.dumps(meta_row, ensure_ascii=False, indent=1) + "\n"
        )
        _event(slug, node_id, bid)  # Q4：候选先落盘，再发事件
        landed.append(
            {
                "bid": bid,
                "file": rel + ".md",
                "chars": checks["chars"]["actual"],
                "must_include_ok": checks["must_include"]["ok"],
                "leak_risk": bool(checks["must_not_include"]["hits"]),
                "chars_ok": checks["chars"]["ok"],
                "slop_grade": checks["slop"]["grade"],
            }
        )

    result: dict[str, Any] = {
        "slug": slug,
        "node_id": node_id,
        "landed": landed,
        "skipped": skipped,
        "limit": limit,
        "requested_chars": total,
    }
    if any(s["reason"].startswith("cancelled") for s in skipped):
        result["cancelled"] = True
        result["note"] = (
            "已取消，但本次调用已计费；未开始的扩写已放弃，已完成落盘的候选保留"
            if dropped_billed
            else "已取消：未开始的扩写已放弃，已完成落盘的候选保留"
        )
    return result


def _scene_for(node_view: Any, bid: str) -> str | None:
    """节拍所在场景 id（锚落在某场景围栏内 → 该场景；否则章内第一场）。"""
    span = node_view.beats.get(bid)
    anchor_line = span.start_line - 1 if span is not None else None
    for scene in node_view.scene_map.values():
        if anchor_line is not None and scene.start_line <= anchor_line <= scene.end_line:
            return scene.sid
    return None  # assemble_context 缺省取章内第一场


def submit_expand(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交扩写 job（kind=fiction_expand）→ {job_id}。

    提交期校验（全部零 job 零落盘零 LLM）：书/章节点存在、章状态在
    drafting/revising、节拍表存在、选中拍存在且状态合法（done 须显式
    rewrite，dropped 拒绝）、sum(target_chars) ≤ 字数闸。同章已有扩写
    job 在跑 → ExpandBusyError（409）。
    """
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    bids = payload.get("bids")
    rewrite = payload.get("rewrite", False)
    if not isinstance(rewrite, bool):
        raise ExpandError("rewrite 必须是布尔值")
    if not isinstance(bids, list) or not bids or not all(isinstance(b, str) and b.strip() for b in bids):
        raise ExpandError("缺少必填字段 bids（非空节拍 id 数组）")
    bids = [b.strip() for b in bids]
    if not NODE_ID_RE.fullmatch(node_id):
        raise ExpandError(f"缺少合法字段 node_id（n + 6 位十进制）: {node_id!r}")
    view = load_book(root, slug)  # BookNotFoundError 直接上抛（表现层 404）
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise ExpandError("只有章节点可以按拍扩写")
    if meta.status not in _ALLOWED_STATUS:
        raise ExpandError(
            f"章状态为 {meta.status}，只有 drafting/revising 可以扩写（定稿章先重开）"
        )
    sheet = load_sheet(root, slug, node_id)
    if sheet is None:
        raise ExpandError("本章还没有节拍表（先保存或 AI 起节拍）")
    for bid in bids:
        beat = find_beat(sheet, bid)
        if beat is None:
            raise ExpandError(f"选中的节拍不存在: {bid}")
        if beat.status == "dropped":
            raise ExpandError(f"节拍 {bid} 已弃用（dropped），不能扩写")
        if beat.status == "done" and not rewrite:
            raise ExpandError(f"节拍 {bid} 已完成（done）；重写须显式 rewrite=true")
    selected = [find_beat(sheet, b) for b in bids]
    total = sum(
        beat.target_chars for beat in selected if beat is not None
    )  # 上方逐 bid 校验后此处必非 None
    limit = expand_limit(root, slug)
    if total > limit:
        raise ExpandLimitError(
            f"本次扩写目标字数合计 {total} 超过上限 {limit}（book.yaml::fiction.expand_max_chars，"
            f"硬顶 {HARD_MAX_CHARS}）——请分批或调低单拍目标"
        )
    key = (slug, node_id)
    with _ACTIVE_LOCK:
        if key in _ACTIVE:
            raise ExpandBusyError("该章已有正在执行的扩写任务，请稍后再试")
        _ACTIVE.add(key)
    style_text = str(payload.get("style_text") or "")  # 风格唯一注入口（style_block 产物）

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return expand_beats_now(
                root, slug, node_id, bids, rewrite=rewrite, style_text=style_text, job_id=job_id
            )
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(key)

    return {
        "job_id": runner.submit(
            JOB_KIND,
            {"slug": slug, "node_id": node_id, "bids": bids, "rewrite": rewrite},
            _run,
        )
    }


# ---- 候选稿读面与丢弃 ----


def list_candidates(root: str | Any, slug: str, node_id: str) -> list[dict[str, Any]]:
    """某节点未裁决的候选稿（元数据 + 正文；按落盘时间升序）。

    只列 `state/candidates/` 顶层该节点的条目——`discarded/` 不算未裁决。
    """
    fs = BookFs(root, slug)
    out: list[dict[str, Any]] = []
    for path in fs.list_dir(CANDIDATES_DIR):
        if not path.name.endswith(".json"):
            continue
        stem = path.name[: -len(".json")]
        if not _CANDIDATE_STEM_RE.fullmatch(stem):
            continue
        try:
            meta_row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue  # 坏 sidecar 跳过不塌
        if not isinstance(meta_row, dict) or meta_row.get("node_id") != node_id:
            continue
        try:
            text = fs.read_text(f"{CANDIDATES_DIR}/{stem}.md")
        except FileNotFoundError:
            continue
        out.append(
            {
                "name": stem,
                "node_id": node_id,
                "bid": meta_row.get("bid", ""),
                "model": meta_row.get("model", ""),
                "chars": meta_row.get("chars", 0),
                "target_chars": meta_row.get("target_chars", 0),
                "created": meta_row.get("created", ""),
                "checks": meta_row.get("checks", {}),
                "text": text,
            }
        )
    out.sort(key=lambda row: row["name"])
    return out


def discard_candidate(root: str | Any, slug: str, node_id: str, name: str) -> dict[str, Any]:
    """丢弃候选稿：`state/candidates/<name>.{md,json}` → `discarded/`
    （正文与节拍表都不动；丢弃池按节点滚动保 5 份）。不存在 → 404 语义。"""
    if not NODE_ID_RE.fullmatch(node_id):
        raise ExpandError(f"缺少合法字段 node_id（n + 6 位十进制）: {node_id!r}")
    stem = str(name or "").strip()
    if not _CANDIDATE_STEM_RE.fullmatch(stem) or not stem.startswith(f"{node_id}-"):
        raise ExpandError(f"候选稿名非法或不属于该节点: {name!r}")
    fs = BookFs(root, slug)
    moved: list[str] = []
    for ext in (".md", ".json"):
        rel = f"{CANDIDATES_DIR}/{stem}{ext}"
        if not fs.exists(rel):
            continue
        text = fs.read_text(rel)
        fs.write_text_atomic(f"{DISCARDED_DIR}/{stem}{ext}", text)
        fs.remove_file(rel)
        moved.append(f"{stem}{ext}")
    if not moved:
        raise CandidateNotFoundError(f"候选稿不存在: {stem}")
    _prune_discarded(fs, node_id)
    return {"moved": moved[0], "discarded": moved}


def _prune_discarded(fs: BookFs, node_id: str) -> None:
    """丢弃池滚动保 5（按名字里的时间序，字典序即时间序）。"""
    stems = sorted(
        p.name[: -len(".md")]
        for p in fs.list_dir(DISCARDED_DIR)
        if p.name.endswith(".md")
        and p.name.startswith(f"{node_id}-")
        and _CANDIDATE_STEM_RE.fullmatch(p.name[: -len(".md")])
    )
    for old in stems[: max(len(stems) - DISCARD_KEEP, 0)]:
        for ext in (".md", ".json"):
            rel = f"{DISCARDED_DIR}/{old}{ext}"
            if fs.exists(rel):
                fs.remove_file(rel)
