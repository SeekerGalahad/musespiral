r"""模板变量：找变量 / 渲染 / 缺值报告 + 变量声明校验（W1，L2 纯）。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§3.1 F3（「正文里的
`{{变量}}` 在使用时弹出填值；变量可声明标签、提示与选项；缺值时报出缺哪几个，
**不把 `{{}}` 漏给模型**」）、§4.1（`slots` 三条声明键）、§6.2（缺值即 400，
文案「缺少变量：主题、风格」）。

文法只有一条：`{{名字}}`——花括号内不含花括号的连续片段，名字去首尾空白后
非空才算变量（`{{}}` / `{{ }}` 是字面文本，不是变量——与原型
`原型/提示词中心.html:367-368` 的 `/\{\{([^{}]+)\}\}/g` 同口径）。花括号内可
含中文、数字、下划线与空格（「文章 主题」是一个合法变量名）。

零 I/O、零时钟、零三方依赖（架构门规则 3 的域层纪律）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# 变量记号（唯一文法；`find_slots` / `render` / 前端 chips 共用这一条口径）
SLOT_RE = re.compile(r"\{\{([^{}]+)\}\}")

# 声明键白名单（§4.1：label / hint / choices 三键；写严读宽）
DECL_KEYS: tuple[str, ...] = ("label", "hint", "choices")


class SlotError(ValueError):
    """渲染失败（缺值）。`missing` 保序去重，服务层据此拼 400 文案。"""

    def __init__(self, missing: list[str]) -> None:
        self.missing = list(missing)
        super().__init__(missing_message(self.missing))


class SlotValueError(ValueError):
    """渲染失败（填值超长）：单个值超 `model.VALUE_MAX_CHARS`，或渲染后的最终
    文本超 `model.RENDERED_MAX_CHARS`（评审 2026-11-30：上限全在 model.py 一处定义，
    渲染文本不能任意长出网）。形参面错误——服务层转 400。"""


def missing_message(missing: list[str]) -> str:
    """缺值可读文案：「缺少变量：主题、风格」（§6.2 的原文句式）。"""
    return f"缺少变量：{'、'.join(missing)}"


def find_slots(body: Any) -> list[str]:
    """正文里出现的变量名（出现序、去重）；非字符串 → 空列表。"""
    if not isinstance(body, str):
        return []
    out: list[str] = []
    for raw in SLOT_RE.findall(body):
        name = raw.strip()
        if name and name not in out:
            out.append(name)
    return out


def _value_text(value: Any) -> str:
    """填值归一：str 去首尾空白；整数/小数转文本（`8` 而不是 `8.0`）。

    bool / dict / list / None 一律视为未填（复选框与结构化值不是文本填值）。
    """
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    return ""


def _value_map(values: Any) -> dict[str, str]:
    """values 归一：非 dict → 空表；键按变量名口径（str 且去空白）取文本。"""
    if not isinstance(values, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in values.items():
        if not isinstance(key, str):
            continue
        name = key.strip()
        text = _value_text(value)
        if name and text:
            out[name] = text
    return out


def missing_slots(body: Any, values: Any) -> list[str]:
    """缺值报告：正文里出现、但 values 里没有非空文本的变量（出现序）。"""
    provided = _value_map(values)
    return [name for name in find_slots(body) if name not in provided]


def render(body: Any, values: Any) -> str:
    """渲染：把 `{{变量}}` 换成填值；任一变量缺值 → `SlotError`（绝不留 `{{}}`）。

    非字符串正文 → ValueError（调用方的形状错误，不是业务缺值）。
    填值超长 → `SlotValueError`（单值上限 / 渲染后最终文本上限，见 model.py）。
    """
    if not isinstance(body, str):
        raise ValueError(f"正文必须是字符串: {type(body).__name__}")
    from .model import RENDERED_MAX_CHARS, VALUE_MAX_CHARS  # model 顶层 import 本模块：延迟取常量

    provided = _value_map(values)
    missing = [name for name in find_slots(body) if name not in provided]
    if missing:
        raise SlotError(missing)
    for name in find_slots(body):
        if len(provided[name]) > VALUE_MAX_CHARS:
            raise SlotValueError(
                f"变量「{name}」的填值过长（{len(provided[name])} 字符，上限 {VALUE_MAX_CHARS}）"
            )
    # 空白名（`{{ }}`）在 find_slots 里已被滤掉、不进 missing，也不会出现在 provided 里。
    # 这里必须用同一个判据：name 为空就原样保留该占位符，否则 provided[""] 抛 KeyError，
    # 一路漏到 studio/server.py 的兜底 → 500（实测：body 含 `{{ }}` 时 generate_image 直接 500）。
    def _sub(match: re.Match[str]) -> str:
        name = match.group(1).strip()
        if not name:
            return match.group(0)
        return provided[name]

    rendered = SLOT_RE.sub(_sub, body)
    if len(rendered) > RENDERED_MAX_CHARS:
        raise SlotValueError(
            f"渲染后的提示词过长（{len(rendered)} 字符，上限 {RENDERED_MAX_CHARS}）"
        )
    return rendered


def filled_values(body: Any, values: Any) -> dict[str, str]:
    """正文里出现的变量 → 归一后的填值（只含有非空文本的；与 render 同口径）。

    W2 预览旁车/素材 meta 的 `values` 用这个投影而不是原始入参：渲染没用上的
    键、空值、结构化值都不进旁车——旁车记的是「这次真正发给模型的东西」，
    不是请求体的副本。
    """
    provided = _value_map(values)
    return {name: provided[name] for name in find_slots(body) if name in provided}


# ── 声明校验（写严）──────────────────────────────────────────────────


def validate_slots(slots: Any) -> list[str]:
    """`slots` 声明表校验（返回错误清单，空列表=合法）。

    形状：`{"变量名": {"label": str, "hint"?: str, "choices"?: [str, …]}}`。
    - 变量名去空白后非空、不重复（记录层 normalize 会去空白，这里只判写侧）；
    - `label` 必填且为非空字符串（§4.1：每个变量都有给人看的标签）；
    - `hint` 可缺；给了就必须是字符串（允许空串）；
    - `choices` 可缺；给了就必须是 ≥1 个非空字符串的列表（下拉选项）；
    - 未知键拒收（与 params 白名单同纪律：声明面没有第三种语义）。
    """
    if not isinstance(slots, dict):
        return ["slots 必须是对象（变量名 → {label, hint?, choices?}）"]
    errors: list[str] = []
    seen: set[str] = set()
    for raw_name, decl in slots.items():
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name:
            errors.append(f"变量名必须是非空字符串: {raw_name!r}")
            continue
        if name in seen:
            errors.append(f"变量名重复: {name!r}")
        seen.add(name)
        where = f"slots[{name}]"
        if not isinstance(decl, dict):
            errors.append(f"{where} 必须是对象")
            continue
        unknown = sorted(str(key) for key in decl if key not in DECL_KEYS)
        if unknown:
            errors.append(
                f"{where} 不接受键 {'、'.join(unknown)}（只允许 {'/'.join(DECL_KEYS)}）"
            )
        label = decl.get("label")
        if not isinstance(label, str) or not label.strip():
            errors.append(f"{where}.label 必须是非空字符串")
        if "hint" in decl and not isinstance(decl.get("hint"), str):
            errors.append(f"{where}.hint 必须是字符串")
        if "choices" in decl:
            choices = decl.get("choices")
            if not isinstance(choices, list) or not choices:
                errors.append(f"{where}.choices 必须是非空字符串列表")
            else:
                for index, choice in enumerate(choices):
                    if not isinstance(choice, str) or not choice.strip():
                        errors.append(f"{where}.choices[{index}] 必须是非空字符串: {choice!r}")
    return errors


# ── 表单视图（找变量 × 声明的合并投影）──────────────────────────────


@dataclass(frozen=True)
class SlotView:
    """一个变量的展示面：名字 + 声明的标签/提示/选项（未声明时 label 回退名字）。"""

    name: str
    label: str
    hint: str
    choices: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label,
                "hint": self.hint, "choices": list(self.choices)}


def slot_views(body: Any, slots: Any = None) -> list[SlotView]:
    """正文变量 × 声明表 → 填值表单的展示投影（出现序）。

    未声明的变量照样列出（label 回退变量名、无提示无选项）——「正文里有变量
    就一定要求填值」，声明只影响展示，不决定存在。
    """
    declared = slots if isinstance(slots, dict) else {}
    views: list[SlotView] = []
    for name in find_slots(body):
        decl = declared.get(name)
        decl = decl if isinstance(decl, dict) else {}
        label = decl.get("label")
        hint = decl.get("hint")
        raw_choices = decl.get("choices")
        choices: tuple[str, ...] = ()
        if isinstance(raw_choices, list):
            texts = (c.strip() if isinstance(c, str) else "" for c in raw_choices)
            choices = tuple(text for text in texts if text)
        views.append(SlotView(
            name=name,
            label=label.strip() if isinstance(label, str) and label.strip() else name,
            hint=hint.strip() if isinstance(hint, str) else "",
            choices=choices,
        ))
    return views
