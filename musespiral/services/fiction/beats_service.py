"""AI 起节拍（01 §4.2，job `fiction_beats`）。

输入：章节蓝图 `brief`、卷提要、上一章 `handoff`（若有）、经 POV 过滤的
上下文（C2 装配器 `assemble_context` 的输出整体）。走
`gateway.chat_policed(task="fiction_beats", cache=False)`（治理层：预算 →
记账 → 缓存）。网关没有 JSON mode——结构化输出靠 prompt 约定 + 宽容解析：
要求模型输出 YAML 代码围栏；解析失败或校验 error 时**重试一次**（温度下调），
再失败则 job failed 并带原始输出供人工取用。

产物只写 `beats/<node_id>.yaml`，**不碰正文**；已有节拍表时结果进
`state/candidates/` 供对比替换，不覆盖作者手写的表。

并发：同章同时只允许一个起节拍 job（表现层 409，与扩写同一纪律）。
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Any

from ...core.fiction.beats import (
    BeatSheet,
    BeatsError,
    sheet_from_yaml,
    sheet_to_yaml,
    validate_beats,
)
from ...core.tree import ops
from ...infra.ai import gateway
from ...infra.storage.tree_fs import NODE_ID_RE, BookFs
from ...jobs.runner import JobFailure
from ..book.store import BookNotFoundError, load_book, load_node
from .context_service import SceneRequest, assemble_context

__all__ = [
    "JOB_KIND",
    "hook_ids",
    "BeatsBusyError",
    "BeatsError",
    "beats_file_rel",
    "generate_beats_now",
    "load_sheet",
    "resolve_brief",
    "save_sheet",
    "submit_beats_generate",
]

JOB_KIND = "fiction_beats"
BEATS_DIR = "beats"
CANDIDATES_DIR = "state/candidates"
TASK = "fiction_beats"
DEFAULT_TEMPERATURE = 0.6
RETRY_TEMPERATURE = 0.3
_RAW_CAP = 20_000  # 失败时留存的原始输出上限（jobs result 纪律：截断防撑爆）

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: set[tuple[str, str]] = set()


class BeatsBusyError(RuntimeError):
    """同章已有起节拍 job 在跑（表现层 409）。"""


def beats_file_rel(node_id: str) -> str:
    """节拍表落盘相对路径：`beats/<node_id>.yaml`。"""
    return f"{BEATS_DIR}/{node_id}.yaml"


# ---- 读写 ----


def load_sheet(root: str | Any, slug: str, node_id: str) -> BeatSheet | None:
    """读节拍表；文件缺失 → None，存在但解析失败 → BeatsError（读面自行兜）。"""
    fs = BookFs(root, slug)
    try:
        raw = fs.read_text(beats_file_rel(node_id))
    except FileNotFoundError:
        return None
    return sheet_from_yaml(raw)


def hook_ids(fs: BookFs) -> set[str]:
    """state/hooks.json 的伏笔 id 集（C4 才建注册表；缺文件 → 空集）。"""
    try:
        data = json.loads(fs.read_text("state/hooks.json"))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()
    rows = data.get("hooks") if isinstance(data, dict) else data
    return {str(h.get("id")) for h in (rows or []) if isinstance(h, dict) and h.get("id")}


def save_sheet(root: str | Any, slug: str, node_id: str, sheet: BeatSheet) -> dict[str, Any]:
    """保存节拍表：校验零 error → 原子写 `beats/<node_id>.yaml`（正文零触碰）。"""
    load_node(root, slug, node_id)  # 节点不存在 → BookNotFoundError（先于任何写）
    fs = BookFs(root, slug)
    issues = validate_beats(sheet, hook_exists=hook_ids(fs))
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise BeatsError(
            "节拍表校验未过（落盘前必须零 error）: " + "; ".join(i.message for i in errors)
        )
    rel = beats_file_rel(node_id)
    fs.write_text_atomic(rel, sheet_to_yaml(sheet))
    return {"file": rel, "beats": len(sheet.beats), "issues": [i.message for i in issues]}


def resolve_brief(root: str | Any, slug: str, node_id: str, explicit: str | None = None) -> str:
    """章节蓝图取值序：请求显式 brief > 既有节拍表 brief > 节点提要。"""
    if explicit and explicit.strip():
        return explicit.strip()
    sheet = load_sheet(root, slug, node_id)
    if sheet is not None and sheet.brief.strip():
        return sheet.brief.strip()
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is not None and meta.synopsis.strip():
        return meta.synopsis.strip()
    return ""


# ---- 提示词与解析（组装点在 DIALECT_SCAN_FILES；零模型/供应商方言）----


_PROMPT_TEMPLATE = """[任务]
根据给定信息为章节拟一份节拍表。只输出一个 ```yaml 代码围栏，围栏内严格
遵循[输出格式]，不要输出围栏以外的任何文字。

[输出格式]
```yaml
schema_version: 1
chapter: <章节节点id>
brief: <章节蓝图一句话>
beats:
  - id: b01
    title: <本拍短标题>
    purpose: <hook|setup|turn|escalate|reveal|climax|cool_down|transition|payoff>
    summary: <本拍发生什么，一句话到两句>
    target_chars: <正整数，本拍正文目标字数>
    goal: <视角人物在本拍想要什么>
    conflict: <阻碍是什么>
    outcome: <本拍结束时的结果>
    delta: <本拍结束时的状态变化>
    handoff_to_next: <交给下一拍的钩子；最后一拍留空>
    hook_refs: [<触达的伏笔id，无则空列表>]
    cast_refs: [<本拍出场实体id>]
    status: todo
```

[章节蓝图]
{brief}

[卷提要]
{volume}

[上一章收束]
{handoff}

[场景上下文（已按视角过滤与预算装配，仅供取材，不要照抄）]
{context}"""

_EXTRACT_LEAD = "```"


def _extract_yaml_block(text: str) -> str:
    """宽容解析：取首个代码围栏体；无围栏时从 schema_version:/beats:/{ 起截取。"""
    lines = text.splitlines()
    inside = False
    body: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not inside and stripped.startswith(_EXTRACT_LEAD):
            inside = True
            continue
        if inside and stripped.startswith(_EXTRACT_LEAD):
            break
        if inside:
            body.append(line)
    if inside and body:
        return "\n".join(body).strip()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(("schema_version:", "beats:", "{", "[")):
            return "\n".join(lines[i:]).strip()
    return text.strip()


def _parse_sheet(raw: str, node_id: str, known_hooks: set[str] | None = None) -> BeatSheet:
    """模型输出 → BeatSheet（宽容规范化：补缺省 id/字数、清末拍悬空 handoff、过滤未知伏笔）。"""
    import re
    import yaml

    extracted = _extract_yaml_block(raw)
    try:
        data = yaml.safe_load(extracted)
    except yaml.YAMLError as exc:
        raise BeatsError(f"节拍表 YAML 解析失败: {exc}") from None
    if isinstance(data, list):
        data = {"schema_version": 1, "chapter": node_id, "beats": data}
    if not isinstance(data, dict) or not isinstance(data.get("beats"), list):
        raise BeatsError("模型输出缺少 beats 列表")
    norm_beats: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    raw_beats = [b for b in data["beats"] if isinstance(b, dict)]
    for i, row in enumerate(raw_beats, 1):
        item = dict(row)
        bid = str(item.get("id") or "").strip()
        if not bid or bid in seen_ids:
            bid = f"b{i:02d}"
            while bid in seen_ids:
                bid = f"{bid}x"
        seen_ids.add(bid)
        item["id"] = bid
        raw_tc = item.get("target_chars")
        tc = 0
        if isinstance(raw_tc, int) and not isinstance(raw_tc, bool):
            tc = raw_tc
        elif raw_tc is not None:
            m = re.search(r"\d+", str(raw_tc))
            if m:
                tc = int(m.group(0))
        item["target_chars"] = tc if tc > 0 else 400
        if i == len(raw_beats):
            item["handoff_to_next"] = ""
        if known_hooks is not None and isinstance(item.get("hook_refs"), list):
            item["hook_refs"] = [str(h) for h in item["hook_refs"] if str(h) in known_hooks]
        norm_beats.append(item)
    from ...core.fiction.beats import sheet_from_data

    sheet = sheet_from_data(
        {
            "schema_version": data.get("schema_version") or 1,
            "chapter": str(data.get("chapter") or node_id).strip() or node_id,
            "brief": str(data.get("brief") or "").strip(),
            "beats": norm_beats,
        }
    )
    if not sheet.beats:
        raise BeatsError("模型输出里没有任何节拍")
    return sheet


def _volume_synopsis(root: str | Any, slug: str, node_id: str) -> str:
    view = load_book(root, slug)
    for ancestor in ops.ancestors(view.doc, node_id):
        if ancestor.kind == "volume" and ancestor.synopsis.strip():
            return ancestor.synopsis.strip()
    return ""


def _prev_handoff(root: str | Any, slug: str, node_id: str) -> str:
    """上一章末拍的 handoff_to_next（无上一章/无节拍表 → 空串）。"""
    view = load_book(root, slug)
    chapters = [m for m in ops.flatten(view.doc) if m.kind == "chapter"]
    idx = next((i for i, m in enumerate(chapters) if m.id == node_id), -1)
    if idx <= 0:
        return ""
    sheet = load_sheet(root, slug, chapters[idx - 1].id)
    if sheet is None or not sheet.beats:
        return ""
    return sheet.beats[-1].handoff_to_next.strip()


def _layers_text(layers: dict[str, str]) -> str:
    parts = [f"### {key}\n{text.strip()}" for key, text in layers.items() if text.strip()]
    return "\n\n".join(parts) if parts else "（本章尚无场景上下文）"


def _chat(messages: list[dict[str, str]], *, temperature: float, chat_fn: Any) -> dict[str, Any]:
    """唯一 LLM 出口（治理层：预算 → 记账；cache=False 生成类纪律）。

    模块级包一层是为了测试桩可整体替换（submit 路径的注入点）。"""
    return gateway.chat_policed(
        messages, task=TASK, temperature=temperature, cache=False, chat_fn=chat_fn
    )


def generate_beats_now(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    brief: str | None = None,
    chat_fn: Any = None,
    style_text: str = "",
    embed_fn: Any = None,
    available: Any = None,
) -> dict[str, Any]:
    """同步起节拍（测试直调 / job body 调用）。返回 job.result 形状。

    抛：BookNotFoundError（书/节点不存在）· BeatsError（brief 缺失 /
    上下文装配失败）· JobFailure（两次解析/校验均失败，result 带原始输出）。
    """
    node_view = load_node(root, slug, node_id)  # 先 404
    resolved_brief = resolve_brief(root, slug, node_id, brief)
    if not resolved_brief:
        raise BeatsError(
            "缺少章节蓝图 brief（请求给 brief，或先在节点提要/节拍表里写好蓝图）"
        )
    bundle = assemble_context(
        root,
        SceneRequest(slug=slug, node_id=node_id),
        embed_fn=embed_fn,
        available=available,
        style_text=style_text,
    )
    messages = [
        {
            "role": "user",
            "content": _PROMPT_TEMPLATE.format(
                brief=resolved_brief,
                volume=_volume_synopsis(root, slug, node_id) or "（无）",
                handoff=_prev_handoff(root, slug, node_id) or "（无）",
                context=_layers_text(bundle["layers"]),
            ),
        }
    ]

    sheet: BeatSheet | None = None
    raw = ""
    known_hooks = hook_ids(BookFs(root, slug))
    for temperature in (DEFAULT_TEMPERATURE, RETRY_TEMPERATURE):
        out = _chat(messages, temperature=temperature, chat_fn=chat_fn)
        raw = str(out.get("text") or "")
        try:
            candidate = _parse_sheet(raw, node_id, known_hooks=known_hooks)
            issues = validate_beats(candidate, hook_exists=known_hooks)
            errors = [i for i in issues if i.severity == "error"]
            if errors:
                raise BeatsError("; ".join(i.message for i in errors))
            sheet = candidate
            break
        except BeatsError:
            continue  # 解析/校验失败 → 重试一次（温度下调）
    if sheet is None:
        raise JobFailure(
            "起节拍失败：两次输出的节拍表都无法通过解析或校验（原始输出已留存供人工取用）",
            result={"slug": slug, "node_id": node_id, "raw_output": raw[:_RAW_CAP]},
        )

    fs = BookFs(root, slug)
    existing = fs.exists(beats_file_rel(node_id))
    if existing:
        # 已有节拍表 → 结果进候选区对比替换，不覆盖作者手写的表（01 §4.2）
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        rel = f"{CANDIDATES_DIR}/{node_id}-beats-{ts}.yaml"
        seq = 0
        while fs.exists(rel):
            seq += 1
            rel = f"{CANDIDATES_DIR}/{node_id}-beats-{ts}-{seq}.yaml"
        fs.write_text_atomic(rel, sheet_to_yaml(sheet))
    else:
        rel = beats_file_rel(node_id)
        fs.write_text_atomic(rel, sheet_to_yaml(sheet))
    return {
        "slug": slug,
        "node_id": node_id,
        "file": rel,
        "candidate": existing,
        "beats": len(sheet.beats),
        "brief": resolved_brief,
        "body_sha256": node_view.sha256,  # 供调用方对拍「正文文件 sha 不变」
    }


def submit_beats_generate(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交起节拍 job（kind=fiction_beats）→ {job_id}。

    提交期校验：书/章节点存在、brief 可解析——不通过零 job 零落盘；
    同章已有起节拍 job 在跑 → BeatsBusyError（表现层 409）。
    """
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    brief = payload.get("brief")
    if brief is not None and not isinstance(brief, str):
        raise BeatsError("brief 必须是字符串")
    if not NODE_ID_RE.fullmatch(node_id):
        raise BeatsError(f"缺少合法字段 node_id（n + 6 位十进制）: {node_id!r}")
    view = load_book(root, slug)  # BookNotFoundError 直接上抛（表现层 404）
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise BeatsError("只有章节点可以起节拍（卷没有节拍表）")
    if not resolve_brief(root, slug, node_id, brief):
        raise BeatsError("缺少章节蓝图 brief（请求给 brief，或先写好节点提要）")
    key = (slug, node_id)
    with _ACTIVE_LOCK:
        if key in _ACTIVE:
            raise BeatsBusyError("该章已有正在执行的起节拍任务，请稍后再试")
        _ACTIVE.add(key)
    style_text = str(payload.get("style_text") or "")  # 风格唯一注入口（style_block 产物）

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return generate_beats_now(
                root, slug, node_id, brief=brief or None, style_text=style_text
            )
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE.discard(key)

    return {"job_id": runner.submit(JOB_KIND, {"slug": slug, "node_id": node_id}, _run)}
