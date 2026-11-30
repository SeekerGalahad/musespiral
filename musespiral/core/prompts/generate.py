"""生成请求编排（W2，L2 纯）：画幅换算 + 记录参数合并 + 填值渲染。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§6.2（`generate_image`
扩展：记录的 `params` 作默认值、请求里的 `size / seed / profile` 可覆盖）、§7.1
（服务端读记录 → render → 生成）、§4.1（`params.size` 允许「比例」或「像素」两种
口径，「两种口径的换算归 W2 的生成路径」）。

零 I/O：本模块只回答「用哪条正文、填了什么值、用哪个画幅与档案」，不碰网络、
不读档案表、也不判方言。负向取舍只发生在真正发出请求的那一层——表现层
`studio/media_actions._negative_by_dialect` 读生效档案的模型名后查 `core/prompts/
dialects` 的表；判定点唯一，模型名因此既不落进记录也不进请求体（§6.4）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import slots as slots_mod
from . import versions as versions_mod

# 画幅比例 → 生成接口的像素口径（§4.1「两种口径的换算归 W2 的生成路径」）。
# 四个比例与前端画幅芯片一致（编辑器 1:1 / 16:9 / 9:16，素材库生成面板的
# 既有档位 1:1 / 3:2 同值——两侧 chip 的 data-size 就是这里的像素串）。
RATIO_SIZES: dict[str, str] = {
    "1:1": "1024x1024",
    "3:2": "1536x1024",
    "16:9": "1536x864",
    "9:16": "864x1536",
}

# 缺省画幅（与 infra/media_gen.generate_image 的缺省同值；两处必须一致，否则
# 「没给画幅」在两层各自取默认会分裂成两个请求体）
DEFAULT_SIZE = "1024x1024"


# 像素画幅形状（与 `core/prompts/model.py` 的 `_SIZE_RE` 后半段同形）：表外取值
# 只有符合这个形状才原样发出（记录层写侧已按同一形状放行；这里防的是手改文件）
_PIXEL_RE = re.compile(r"^\d{2,5}x\d{2,5}$")


def resolve_size(value: Any, *, fallback: str = DEFAULT_SIZE) -> str:
    """记录里的画幅 → 生成接口像素串：表内比例查表、像素串原样、其余 → fallback。

    像素串（`768x768`）原样返回，因为记录层写侧只放行「比例」或「WxH」
    （`model._SIZE_RE`），到这里像素串已是合法形状。**表外比例**（`4:3` 这类
    手改文件里才可能的取值）回退缺省而不是原样发出去——生成接口只认它自己的
    尺寸档，发一个 `4:3` 只会换来一条难懂的服务端报错；前端画幅芯片就是表里
    这四个比例，正常路径不会走到这条兜底。
    """
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        return fallback
    if text in RATIO_SIZES:
        return RATIO_SIZES[text]
    if _PIXEL_RE.match(text):
        return text
    return fallback


@dataclass(frozen=True)
class GenerationPlan:
    """一条提示词记录的生成计划（服务层据此调用唯一出网口）。"""

    prompt: str  # 最终发给模型的文本（`{{变量}}` 已替换，绝不留花括号）
    body: str  # 记录正文原文（含变量）
    prompt_id: str
    prompt_version: int
    values: dict[str, str]  # 实际参与渲染的填值（旁车 / 素材 meta 的数据面）
    size: str
    profile: str  # 生效档案名（空串=由 media_default 决定，服务层解析）
    negative: str  # 要尝试随请求发送的负向（记录里的，或请求显式覆盖的）


def plan_from_record(
    record: dict[str, Any],
    *,
    values: Any = None,
    size: str | None = None,
    profile: str | None = None,
    negative_prompt: str | None = None,
) -> GenerationPlan:
    """记录 × 请求 → 生成计划（缺值抛 `slots.SlotError`，由服务层转 400）。

    覆盖优先级（§6.2「记录的 `params` 作默认值，请求里的 `size / seed / profile`
    可覆盖」）：请求显式给的 → 记录当前版的 `params` → 缺省。负向同理：请求里
    的 `negative_prompt` 显式给出即覆盖记录里的负向（「显式给了才覆盖」与保存
    路径同一口径）；是否真的发出去由发出请求的那一层按方言判定（§4.3）。
    """
    version = versions_mod.current_version(record) or {}
    body = str(version.get("body") or "")
    rendered = slots_mod.render(body, values)  # 缺值 → SlotError（服务层 400）
    record_params = version.get("params") or record.get("params") or {}
    stored_negative = str(version.get("negative") or "")
    wanted_negative = negative_prompt if negative_prompt is not None else stored_negative
    return GenerationPlan(
        prompt=rendered,
        body=body,
        prompt_id=str(record.get("id") or ""),
        prompt_version=int(record.get("active") or 0),
        values=slots_mod.filled_values(body, values),
        size=size or resolve_size(record_params.get("size")),
        profile=profile or str(record_params.get("profile") or ""),
        negative=wanted_negative,
    )
