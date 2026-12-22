r"""AI 起草 copilot 的两侧校验（W3，L2 纯）：入参归一 + LLM 返回的 JSON 结构。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§五（core/prompts/
copilot_schema.py：校验 LLM 返回的 JSON 结构）、§6.1（`prompt_copilot` 的入参与出参
`{ok, candidates:[{title?, body, negative?}], critique?:[]}`）、§八（「LLM 返回先过
结构校验再用，坏结构按业务失败处理（200 + ok:false），不 5xx」「所有长度上限在
core/prompts/model.py 一处定义」）。

校验的是**已解析**的 Python 对象：core/prompts 不许 import json（
`tests/test_media_prompt_core.py::test_core_prompts_layer_is_pure`——整层不碰文件系统、
时钟、序列化面）。LLM 原文 → 对象这一步（剥代码围栏、`json.loads`）在服务层
`services/media_prompt_copilot.extract_json`，之后才交给这里的 `validate_reply`。

两侧纪律不同：

  - **入参**（`normalize_request`）：形状错一律拒绝，不截断、不改写（静默截断=丢用户
    内容）。返回 `CopilotRequest`（归一后的定值），服务层只消费它。
  - **返回**（`validate_reply`）：整体形状从严，**逐条候选从宽**。不是对象、缺
    `candidates`、过滤后一条不剩 → 整次失败；单条候选坏了（缺正文、正文为空或超限）
    → 跳过这一条。AI 偶尔少给、错给一条时，不至于把整次调用连同预算一起浪费掉；
    全部坏掉才算失败（标签建议 `tag_service.parse_suggestions`、论点提炼
    `materials.feedback._parse_points` 是同一容错口径）。

`title` 是给人看的概括，超限时截到上限（它不承载用户内容）；`body` / `negative` 是
草稿正文，超限不截——跳过该条，因为超限的正文保存时本来就会被
`model.validate_record` 拒掉。

零 I/O、零时钟、零三方依赖。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import model

# 两种方式 → 任务键（与 profiles.TASKS 的两个新键一一对应；服务层据此路由）
MODES: tuple[str, ...] = ("compose", "refine")
TASKS: dict[str, str] = {"compose": "prompt_compose", "refine": "prompt_refine"}

# 起草只做图像提示词（设计 §4.1：video 是库里的预留类型，分镜归 v2）
KIND = "image"

# 候选数 1–3（§6.1 `count?`）；起草缺省给满 3 条，打磨缺省只给 1 条改写版
COUNT_MIN = 1
COUNT_MAX = 3
DEFAULT_COUNT: dict[str, int] = {"compose": COUNT_MAX, "refine": 1}

# 输出语言（裁决 D5：默认中文，界面可切英文）
LANGS: tuple[str, ...] = ("zh", "en")

# 改进点条数上限（设计写「3 条改进点」；多给时取前 5 条，同论点提炼的 ≤5 口径）
CRITIQUE_MAX = 5

# 封面类目标护栏（OPT-09，L2 纯规则）：命中封面类词时附加防样机/防文字指引
COVER_KEYWORDS: tuple[str, ...] = ("封面", "书封", "头图", "cover", "banner")
COVER_GUARD_NOTE = (
    "【封面构图护栏】满幅无边框纯画面构图，不要立体书封样机/书脊/桌面摆拍，不要任何文字、书名或水印。"
)


def cover_guidance(text: str) -> str:
    """文本涉及封面类目标时返回防样机/防文字构图指引，否则返回空串。"""
    low = (text or "").lower()
    return COVER_GUARD_NOTE if any(kw in low for kw in COVER_KEYWORDS) else ""


class CopilotSchemaError(ValueError):
    """入参形状错，或 LLM 返回的结构不可用（可读中文）。

    服务层按抛出点分流：入参归一抛的 → `MediaPromptInputError`（400）；解析返回
    抛的 → `MediaPromptError`（200 + `ok:false`，§八「坏结构按业务失败处理」）。
    """


@dataclass(frozen=True)
class CopilotRequest:
    """一次起草 / 打磨请求的归一形态（服务层只读它，不再碰原始入参）。"""

    mode: str
    task: str
    kind: str
    idea: str  # compose 必填；refine 恒为空串
    prompt: str  # refine 必填；compose 恒为空串
    feedback: str
    reroll: bool
    count: int
    lang: str


# ── 入参 ────────────────────────────────────────────────────────────


def _required_text(value: Any, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CopilotSchemaError(f"{name} 不能为空")
    text = value.strip()
    if len(text) > limit:
        raise CopilotSchemaError(f"{name} 过长（{len(text)} 字符，上限 {limit}）")
    return text


def _optional_text(value: Any, name: str, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise CopilotSchemaError(f"{name} 必须是字符串（可省略）")
    text = value.strip()
    if len(text) > limit:
        raise CopilotSchemaError(f"{name} 过长（{len(text)} 字符，上限 {limit}）")
    return text


def normalize_request(
    *,
    mode: Any,
    kind: Any = None,
    idea: Any = None,
    prompt: Any = None,
    feedback: Any = None,
    reroll: Any = False,
    count: Any = None,
    lang: Any = None,
) -> CopilotRequest:
    """原始入参 → `CopilotRequest`；任一形状错 → `CopilotSchemaError`（一句可读中文）。

    `idea` / `prompt` 只有本方式用到的那一个必填，另一个忽略（归一成空串）——
    前端切换方式时不为零散的旧值再发一次 400。长度上限取 `model` 的既有常量：
    想法与不满各按备注上限（2,000），当前提示词按正文上限（8,000）。
    """
    if mode not in MODES:
        raise CopilotSchemaError(f"mode 必须是 compose（起草）或 refine（打磨）之一: {mode!r}")
    if kind is None:
        kind = KIND
    kind = kind.strip() if isinstance(kind, str) else kind
    if kind not in model.KINDS:
        raise CopilotSchemaError(f"kind 必须是 {'/'.join(model.KINDS)} 之一: {kind!r}")
    if kind != KIND:
        raise CopilotSchemaError("AI 起草暂只支持图像提示词（kind=image）")
    if not isinstance(reroll, bool):
        raise CopilotSchemaError("reroll 必须是布尔值（可省略）")

    if mode == "compose":
        idea = _required_text(idea, "idea（一句话想法）", model.NOTES_MAX_CHARS)
        prompt = ""
    else:
        prompt = _required_text(prompt, "prompt（当前提示词）", model.BODY_MAX_CHARS)
        idea = ""
    feedback = _optional_text(feedback, "feedback", model.NOTES_MAX_CHARS)

    if count is None:
        count = DEFAULT_COUNT[mode]
    elif isinstance(count, bool) or not isinstance(count, int) or not COUNT_MIN <= count <= COUNT_MAX:
        raise CopilotSchemaError(f"count 必须是 {COUNT_MIN}–{COUNT_MAX} 的整数: {count!r}")

    if lang is None:
        lang = "zh"
    if lang not in LANGS:
        raise CopilotSchemaError(f"lang 必须是 zh（中文）或 en（英文）之一: {lang!r}")
    return CopilotRequest(
        mode=mode,
        task=TASKS[mode],
        kind=KIND,
        idea=idea,
        prompt=prompt,
        feedback=feedback,
        reroll=reroll,
        count=count,
        lang=lang,
    )


# ── 返回 ────────────────────────────────────────────────────────────


def _candidate(item: Any) -> dict[str, str] | None:
    """单条候选归一；不可用 → None（跳过这一条，见模块头）。"""
    if not isinstance(item, dict):
        return None
    body = item.get("body")
    if not isinstance(body, str) or not body.strip():
        return None
    body = body.strip()
    if len(body) > model.BODY_MAX_CHARS:
        return None
    negative = item.get("negative")
    negative = negative.strip() if isinstance(negative, str) else ""
    if len(negative) > model.NEGATIVE_MAX_CHARS:
        return None
    title = item.get("title")
    title = title.strip() if isinstance(title, str) else ""
    return {"title": title[: model.TITLE_MAX_CHARS], "body": body, "negative": negative}


def _critique(value: Any) -> list[str]:
    """改进点清单：只要非空字符串，去空保序，最多 `CRITIQUE_MAX` 条。"""
    if not isinstance(value, list):
        raise CopilotSchemaError("AI 返回的结构不对：打磨结果缺少 critique 改进点列表")
    points = [point.strip() for point in value if isinstance(point, str) and point.strip()]
    if not points:
        raise CopilotSchemaError("AI 没有给出改进点（critique 为空）")
    return points[:CRITIQUE_MAX]


def validate_reply(payload: Any, *, mode: str, count: int) -> dict[str, Any]:
    """已解析的 JSON 对象 → `{candidates, critique?}`；结构不可用 → `CopilotSchemaError`。

    候选多于 `count` 取前 `count` 条，少于 `count` 但至少一条照收；正文相同的候选
    只留第一条。未知键一律不带出去（回给前端的只有 title / body / negative 三键，
    之后要落盘的也正是这三键）。`mode=refine` 多带 `critique`，且改进点必得有。
    """
    if not isinstance(payload, dict):
        raise CopilotSchemaError("AI 返回的结构不对：应是一个 JSON 对象")
    items = payload.get("candidates")
    if not isinstance(items, list):
        raise CopilotSchemaError("AI 返回的结构不对：缺少 candidates 候选列表")
    candidates: list[dict[str, str]] = []
    for item in items:
        candidate = _candidate(item)
        if candidate is None or any(c["body"] == candidate["body"] for c in candidates):
            continue
        candidates.append(candidate)
        if len(candidates) >= count:
            break
    if not candidates:
        raise CopilotSchemaError("AI 没有给出可用的候选：candidates 为空，或每条都缺正文")
    out: dict[str, Any] = {"candidates": candidates}
    if mode == "refine":
        out["critique"] = _critique(payload.get("critique"))
    return out
