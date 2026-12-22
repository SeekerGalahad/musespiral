"""AI 起草 / 打磨（W3，L3）——一句话想法 → 候选提示词；现有提示词 → 改进点 + 改写版。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§6.3（任务键）、§6.4
（与方言守门的关系）、§7.2（AI 起草与裁决）、§八（安全、成本与红线）。

**全程草稿（§7.2）**：本服务只回候选，不写提示词库——采纳 / 换一批 / 弃用都是前端
动作，入库只发生在用户点「保存」（走 `prompt_save`）。所以这里零落盘、零 job
（拒绝即消失不留痕，同 refine / editor_ai 判例）；写盘的只有治理层的缓存与台账
（派生状态，可整体删除重建）。

**治理**：走 `chat_policed`（查缓存 → 预算 → chat → 记账 → 写缓存五段序）。

  - 起草首调 `cache=True`：同一想法重放命中缓存，零网络零预算；
  - 「换一批」（`reroll`）与打磨走 `gateway.bypass_cache()`——带反馈的再生成若命中
    缓存等于没重做（与流水线重生成的既有纪律一致）。这两种调用恒 `cache=False`：
    它们的产物是一次性的（下一次换一批恒再调），写进缓存只会在条目上限里占位、
    挤掉别的任务可复用的条目。外面仍套 `bypass_cache()`，让「不读缓存」不依赖
    `cache` 这个开关。

**方言守门（§6.4）**：本文件登记在 `tests/test_architecture.py` 的
`DIALECT_SCAN_FILES` 里——模板（连注释）不得出现任何模型或厂商名，只说「图像生成
模型」；模型差异以「目标模型说明」的形式作为**数据**拼进用户消息。数据面是
`core/prompts/dialects` 的方言表，由表现层按生效档案算好传进来（`negative_policy`）
——档案 → 方言的判定点唯一在 `studio/media_actions._negative_policy`，本层不读
档案表，也就不碰模型名。

**模板覆盖**：`~/.musespiral/prompts.d/<task>.txt` 整体覆盖内置缺省（F47 级联同纪律）；
`{{input}}` 槽位控制数据块的注入位置，模板不含该槽位时数据块追加在末尾（不静默丢
输入）。生效模板透传 gateway 的 `template` 参（F79.1：内置缺省一改，旧缓存自然失效）。
"""
from __future__ import annotations

import json
from typing import Any, Callable

from ..core.prompts import copilot_schema as schema
from ..infra.ai import AIError, ai_configured
from ..infra.ai.gateway import bypass_cache, chat_policed, drop_cached
from ..infra.ai.prompts import load_override
from .media_prompt_service import MediaPromptError, MediaPromptInputError

# 对话能力未配置时的可读引导。出图档案（media_profiles）与对话档案（profiles）是
# ai.json 里两个独立的命名空间——只配了出图的用户会以为「我配过 AI 了」，所以这里
# 点明两者分开。
NOT_CONFIGURED_MESSAGE = (
    "AI 未配置：起草与打磨用的是对话模型，和出图档案分开配置。"
    "请先运行: musespiral ai config --profile <名> --base-url <URL> --api-key <KEY> --model <MODEL>"
)

# 内置任务底座模板（prompts.d/<task>.txt 存在即整体覆盖）。
# 供应商无关：零模型/供应商字样（本文件在方言守门的扫描面内）。
DEFAULT_PROMPTS: dict[str, str] = {
    "prompt_compose": """你是图像生成提示词专家。用户会给你一句话想法，请把它起草成可以直接交给图像生成模型的提示词。产出只是给用户参考的草稿，采不采纳由用户决定。

要求：
- 每个候选都是一段完整、具体的画面描述：主体、动作、环境、构图、光线、风格都要写到，不堆砌形容词
- 只写画面里要出现的内容；需要排除的东西按「目标模型说明」处理，正文离开负向提示也要成立
- 忠于用户的想法，不添加用户没有提到的人物、品牌或文字
- 若目标是封面/书封/头图，必须满幅无边框、无立体书封样机、无文字水印
- 标题不超过 30 个字，概括画面
- 候选之间在构图或风格上要有明显区别
- 按要求的数量输出，按要求的语言书写

输出协议（严格遵守）：只输出一个 JSON 对象，不加代码围栏，不加任何解释，形如
{"candidates": [{"title": "画面标题", "body": "提示词正文", "negative": "不想要的内容，没有就留空"}]}

{{input}}""",
    "prompt_refine": """你是图像生成提示词专家。用户会给你一条正在使用的图像生成提示词，请先指出它的问题，再给出改写版。产出只是给用户参考的草稿，采不采纳由用户决定。

要求：
- critique 给 3 条改进点，每条一句话：指出一个具体问题并说明怎么改（信息缺失、有歧义、前后矛盾、堆砌词藻、把不想要的内容写成了否定句等）
- 改写版保留原意，只补足缺失的信息、消除歧义，不另起炉灶换成另一个画面
- 用户写了「哪里不满意」时，优先解决它
- 只写画面里要出现的内容；需要排除的东西按「目标模型说明」处理，正文离开负向提示也要成立
- 不添加用户没有提到的人物、品牌或文字
- 标题不超过 30 个字，概括画面
- 按要求的语言书写

输出协议（严格遵守）：只输出一个 JSON 对象，不加代码围栏，不加任何解释，形如
{"critique": ["改进点一", "改进点二", "改进点三"], "candidates": [{"title": "画面标题", "body": "改写后的提示词正文", "negative": "不想要的内容，没有就留空"}]}

{{input}}""",
}

# 数据块注入插槽（覆盖文件可含 {{input}} 控制注入位置；缺省追加在末尾）
_INPUT_SLOT = "{{input}}"

# 温度：起草求发散（候选之间要有区别），打磨求稳（改写忠于原意）
TEMPERATURE: dict[str, float] = {"compose": 0.8, "refine": 0.5}

_LANG_LABEL: dict[str, str] = {"zh": "中文", "en": "English"}
# 负向提示三态（core/prompts/dialects 的 negative 取值）→ 给模型看的中文状态词
_NEGATIVE_LABEL: dict[str, str] = {"supported": "支持", "unsupported": "不支持", "unknown": "未核实"}
# 「换一批」说明：上一批/上一版没被采纳，要求明显不同（两种方式各一句）
_REROLL_NOTE: dict[str, str] = {
    "compose": "【换一批】用户没有采纳上一批候选，请给出在构图或风格上明显不同的新一批。",
    "refine": "【换一批】用户没有采纳上一版改写，请换一种改法再给一版。",
}

# chat_fn 注入点形态（透传 chat_policed；测试脚本化假件用）
ChatFn = Callable[..., str]


# ── 消息组装 ────────────────────────────────────────────────────────


def target_note(negative_policy: Any) -> str:
    """「目标模型说明」正文（§6.4：模型差异以数据形式进消息）→ 一行文字。

    入参是 `core/prompts/dialects.negative_policy()` 的返回值（表现层按生效档案算好
    传进来）：`negative` 三态翻成中文状态词，后面接方言表里的 `hint` 原文——模型差异
    全在这份数据里，本文件不写任何模型名。没给或形状不对 → 空串（该节整个缺席）。
    """
    if not isinstance(negative_policy, dict):
        return ""
    # 键取值可能是任何 JSON 类型：非字符串按「未核实」走（不给 .get() 喂不可哈希的值）
    state = negative_policy.get("negative")
    label = _NEGATIVE_LABEL.get(state if isinstance(state, str) else "", _NEGATIVE_LABEL["unknown"])
    hint = negative_policy.get("hint")
    note = f"负向提示：{label}。"
    return f"{note}{hint.strip()}" if isinstance(hint, str) and hint.strip() else note


def _block(request: schema.CopilotRequest, negative_policy: Any) -> str:
    """数据块：想法或当前提示词、换一批说明、用户反馈、数量、语言、目标模型说明。"""
    composing = request.mode == "compose"
    parts = [f"【一句话想法】\n{request.idea}" if composing else f"【当前提示词】\n{request.prompt}"]
    if request.reroll:
        parts.append(_REROLL_NOTE[request.mode])
    if request.feedback:
        label = "用户反馈" if composing else "哪里不满意"
        parts.append(f"【{label}】\n{request.feedback}")
    parts.append(f"【候选数量】{request.count}")
    parts.append(f"【输出语言】{_LANG_LABEL[request.lang]}")
    note = target_note(negative_policy)
    if note:
        parts.append(f"【目标模型说明】{note}")
    guide = schema.cover_guidance(
        f"{request.idea if composing else request.prompt}\n{request.feedback}"
    )
    if guide:
        parts.append(guide)
    return "\n\n".join(parts)


def build_messages(
    request: schema.CopilotRequest,
    *,
    negative_policy: Any = None,
) -> tuple[list[dict[str, str]], str]:
    """组装一次调用的消息 → `(messages, 生效模板)`。

    覆盖文件（prompts.d/<task>.txt）> 内置缺省。模板含 `{{input}}` → 数据块原位
    注入；不含 → 数据块追加在末尾。生效模板随消息返回，供 gateway `template` 参
    （F79.1 口径）。单条 user 消息，与 tag_service / editor_ai_service 同形。
    """
    base = load_override(request.task) or DEFAULT_PROMPTS[request.task]
    block = _block(request, negative_policy)
    if _INPUT_SLOT in base:
        content = base.replace(_INPUT_SLOT, block)
    else:
        content = f"{base.rstrip()}\n\n{block}"
    return [{"role": "user", "content": content}], base


# ── 起草 / 打磨（零落盘）─────────────────────────────────────────────


def _call(
    request: schema.CopilotRequest,
    messages: list[dict[str, str]],
    template: str,
    chat_fn: ChatFn | None,
) -> dict[str, Any]:
    """经治理层的一次调用。换一批与打磨不读缓存（模块头「治理」）。"""
    kwargs: dict[str, Any] = {
        "task": request.task,
        "temperature": TEMPERATURE[request.mode],
        "template": template,
        "chat_fn": chat_fn,
    }
    if request.reroll or request.mode == "refine":
        with bypass_cache():
            return chat_policed(messages, cache=False, **kwargs)
    return chat_policed(messages, cache=True, **kwargs)


def _drop_bad_reply(
    request: schema.CopilotRequest,
    messages: list[dict[str, str]],
    template: str,
) -> None:
    """把这次调用的坏稿从缓存里删掉（评审 2026-11-30 第 1 条）。

    gateway 只看得见 chat() 的**文本**、不知道消费方是否需要它，所以「回了一段散文而
    不是约定的 JSON」也会进缓存。不删的话：同一想法再点界面上的「重试」（不带 reroll）
    恒命中那条坏稿、真模型一次都不再调，只能靠「换一批」绕开——而失败态只渲染「重试」。
    只对**首调起草**有意义（换一批 / 打磨本来就不读不写缓存）；参数逐项与 `_call`
    一致，否则 key 对不上、删个空。
    """
    if request.reroll or request.mode == "refine":
        return
    drop_cached(
        messages,
        task=request.task,
        temperature=TEMPERATURE[request.mode],
        template=template,
    )


def extract_json(text: Any) -> Any:
    """LLM 原文 → JSON 值；容忍代码围栏与 JSON 前后的说明文字。

    放在服务层而不是 core/prompts：那一层不许 import json（序列化面归上层，
    `test_media_prompt_core.test_core_prompts_layer_is_pure`）。先整段解析；不成再取
    首个 `{` 到末个 `}` 之间的片段。两步都不成才是坏 JSON（截断的输出、把 JSON 写成
    了散文）。解析出来是什么类型由 `copilot_schema.validate_reply` 判。
    """
    if not isinstance(text, str) or not text.strip():
        raise schema.CopilotSchemaError("AI 没有返回内容，无法解析草稿")
    raw = text.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise schema.CopilotSchemaError("AI 返回的不是 JSON，无法解析草稿") from None
    try:
        return json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        raise schema.CopilotSchemaError("AI 返回的 JSON 不完整或格式有误，无法解析草稿") from None


def draft(
    *,
    mode: Any,
    kind: Any = None,
    idea: Any = None,
    prompt: Any = None,
    feedback: Any = None,
    reroll: Any = False,
    count: Any = None,
    lang: Any = None,
    negative_policy: Any = None,
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """一次起草或打磨 → `{ok, candidates:[{title, body, negative}], critique?}`（§6.1）。

    入参见 `copilot_schema.normalize_request`；`negative_policy` 是表现层按生效档案算好
    的负向取舍（拼进消息的「目标模型说明」，可省略）。只回草稿，不写库。

    错误三层：
      - `MediaPromptInputError`：入参形状错（表现层 400）；
      - `MediaPromptError`：LLM 返回的结构不可用——坏 JSON、缺候选、缺改进点
        （表现层 200 + `ok:false`，§八「坏结构按业务失败处理，不 5xx」）；
      - `AIError`：对话能力未配置 / 日预算触顶（`BudgetExceeded`）/ 调用失败
        （表现层 200 + `ok:false` 降级面，同 generate_image 与 editor ai-action）。
    """
    try:
        request = schema.normalize_request(
            mode=mode, kind=kind, idea=idea, prompt=prompt,
            feedback=feedback, reroll=reroll, count=count, lang=lang,
        )
    except schema.CopilotSchemaError as err:
        raise MediaPromptInputError(str(err)) from None
    if not ai_configured(request.task):
        raise AIError(NOT_CONFIGURED_MESSAGE)
    messages, template = build_messages(request, negative_policy=negative_policy)
    res = _call(request, messages, template, chat_fn)
    # 先解析、再过 core 的结构校验（§八「LLM 返回先过结构校验再用」）；两步任一不成
    # 都是业务失败——不是 5xx，也不把半截结构交给前端。**失败先把这条坏稿从缓存里
    # 删掉**：否则重试恒命中它、真模型一次都不再调（见 _drop_bad_reply）
    try:
        parsed = schema.validate_reply(
            extract_json(res.get("text")), mode=request.mode, count=request.count
        )
    except schema.CopilotSchemaError as err:
        _drop_bad_reply(request, messages, template)
        raise MediaPromptError(str(err)) from None
    return {"ok": True, **parsed}
