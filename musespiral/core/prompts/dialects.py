"""图像模型方言表（W1，L2 纯）：模型名 → 方言（负向提示支持三态）。

设计正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§4.3（表原文）、
§6.4（**与方言守门的关系**）、§7.1（服务端「方言判定是否带负向」）。

⚠ **本模块刻意不在方言守门的扫描面内**（`tests/test_architecture.py` 的
`DIALECT_SCAN_DIRS` / `DIALECT_SCAN_FILES`）：守门禁的是 `gpt / glm / qwen /
claude / deepseek / gemini` 六个子串，而「Qwen-Image」这类**图像模型名**天然
命中 `qwen`。红线不是「把这些名字从代码里删掉」，而是：

  - 它们**只**出现在本表（数据），不进任何提示词模板；
  - 提示词记录只存档案键（`model.py` 的 `PARAM_KEYS` 不含 `model`）；
  - 模型差异以「方言说明」的形式作为**数据**拼进用户消息（§6.4）。

所以本表是「供应商可切换且输出一致」的落点而不是破例——任何模板文件若要引用
模型名，仍会被守门拦下。**不要把本模块或 `core/prompts/` 加进扫描清单。**

三态语义（§4.3 表末段）：`supported` 支持 / `unsupported` 官方明确不支持 /
`unknown` 未核实。v1 的请求侧纪律：**只有 `supported` 才发负向提示**（§4.3
「v1 按『不支持』处理」）；记录里的负向文本一律照存（换模型可复用）。

零 I/O、零三方依赖：本模块只做字符串前缀判定。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# 负向提示三态（与 §4.3 表的「负向提示」列一一对应）
SUPPORTED = "supported"
UNSUPPORTED = "unsupported"
UNKNOWN = "unknown"

# 方言键（配置/前端按此取值；generic 是兜底，恒存在）
GENERIC_KEY = "generic"


@dataclass(frozen=True)
class Dialect:
    """一个方言：键 + 展示名 + 模型名前缀（小写，空=兜底）+ 负向三态 + 说明。

    `hint` 是给人看的一句话（§4.3「界面给出一句说明」的数据面，前端直接显示，
    不自行拼文案——免得六处各写一份模型相关文案）。
    """

    key: str
    label: str
    model_prefix: str
    negative: str
    hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "model_prefix": self.model_prefix,
            "negative": self.negative,
            "hint": self.hint,
        }


# 方言表（§4.3 逐行；顺序即匹配优先级，最长前缀在先）
DIALECTS: tuple[Dialect, ...] = (
    # 闭环收口 P1-1（2026-12-01，正典=《musespiral-闭环收口-功能与后端设计-2026-12-01》§7.1）：
    # 指令修图的 Kontext 两条**必须排在 flux 之前**——dialect_for 按表序做前缀匹配，
    # flux 的前缀会吃掉 flux.1-kontext*。两条负向都不支持（官方 schema 无
    # negative_prompt）。图片字段名（pro/max=input_image / dev=image）是传输层的事
    # （infra/media_gen.edit_image），本表只管负向取舍；dev 前缀更长，排在 kontext 之前。
    Dialect(
        key="kontext-dev",
        label="FLUX.1 Kontext Dev",
        model_prefix="flux.1-kontext-dev",
        negative=UNSUPPORTED,
        hint="Kontext 不支持负向，改写进指令：负向内容会保存，但不会随请求发送。",
    ),
    Dialect(
        key="kontext",
        label="FLUX.1 Kontext 系",
        model_prefix="flux.1-kontext",
        negative=UNSUPPORTED,
        hint="Kontext 不支持负向，改写进指令：负向内容会保存，但不会随请求发送。",
    ),
    Dialect(
        key="flux",
        label="FLUX 系",
        model_prefix="flux",
        negative=UNSUPPORTED,
        hint="当前模型不支持负向提示：负向内容会保存，但不会随请求发送。"
             "请把不想要的东西改写成正向描述。",
    ),
    Dialect(
        key="qwen-image",
        label="Qwen-Image 系",
        model_prefix="qwen-image",
        # 2026-12-01 核实：硅基流动官方 OpenAPI 的 Qwen-Image 请求体列出 negative_prompt
        negative=SUPPORTED,
        hint="",
    ),
    Dialect(
        key="z-image",
        label="Z-Image 系",
        model_prefix="z-image",
        # 2026-12-01 核实：同上，Z-Image 请求体列出 negative_prompt
        negative=SUPPORTED,
        hint="",
    ),
)

# 兜底方言（未匹配任何前缀）
GENERIC = Dialect(
    key=GENERIC_KEY,
    label="通用",
    model_prefix="",
    negative=UNKNOWN,
    hint="当前模型是否接受负向提示尚未核实，先按不支持处理："
         "负向内容会保存，但不会随请求发送。",
)


def dialect_for(model_name: Any) -> Dialect:
    """模型名 → 方言（前缀匹配，不分大小写）；非字符串/空串 → 兜底方言。"""
    name = model_name.strip().lower() if isinstance(model_name, str) else ""
    if name:
        # 真实档案里的模型 ID 多带厂商前缀（black-forest-labs/FLUX.1-schnell、
        # Qwen/Qwen-Image、Tongyi-MAI/Z-Image-Turbo）：整串与最后一段各匹配一次。
        # 2026-12-01 修：此前只比整串，带前缀的 FLUX 全落到「未核实」。
        tail = name.rsplit("/", 1)[-1]
        for dialect in DIALECTS:
            if not dialect.model_prefix:
                continue
            if name.startswith(dialect.model_prefix) or tail.startswith(dialect.model_prefix):
                return dialect
    return GENERIC


def negative_policy(model_name: Any) -> dict[str, Any]:
    """请求侧的负向取舍：`{send, dialect, negative, hint}`。

    `send` 只在方言判定 `supported` 时为真——其余两态（官方不支持 / 未核实）
    都不发，界面用 `hint` 解释原因。`negative` 是原始三态（数据面），`send`
    是 v1 的**策略**（两者分开，将来某个方言核实为支持时只改表不改调用方）。
    """
    dialect = dialect_for(model_name)
    return {
        "send": dialect.negative == SUPPORTED,
        "dialect": dialect.key,
        "negative": dialect.negative,
        "hint": dialect.hint if dialect.negative != SUPPORTED else "",
    }
