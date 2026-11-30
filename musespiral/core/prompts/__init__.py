"""提示词中心领域层（W1 提示词库，L2 纯；正典=《musespiral-提示词中心-功能与后端设计-2026-11-29》§五）。

四模块零 I/O、零时钟、零三方依赖：
  - `model`    记录校验（写严读宽）、kebab id、全部长度上限单一事实源
  - `slots`    找变量 / 渲染 / 缺值报告 + 变量声明校验
  - `versions` 追加版本、恢复为新一版、两版文本差异（复用 `core/version/diff`）
  - `dialects` 方言表 + `dialect_for(model_name)`（负向提示三态）

W2 增一模块（2026-11-30）：
  - `generate` 生成计划：记录 × 请求 → 渲染文本 / 填值投影 / 画幅换算 / 档案

W3 增一模块（2026-11-30，AI 起草）：
  - `copilot_schema` 起草 / 打磨的入参归一 + LLM 返回（已解析）JSON 的结构校验
    （LLM 原文解析、模板与消息组装在 `services/media_prompt_copilot.py`——本包不碰
    序列化面；那个文件在方言守门的扫描面里，「模板里不得出现模型名」由它受机器门）

W4 增一模块（2026-11-30，导入导出与起步模板）：
  - `transfer` 导出信封 / 外部记录 → 可落盘记录（给了严校验、没给补缺省）/
    冲突规划（skip|rename）。包内起步模板的数据在 `seed_data/`（随包分发的
    JSON，不是代码），读取归 `infra/media_prompt_store`

**本包刻意不在方言守门的扫描面内**（`tests/test_architecture.py` 的
`DIALECT_SCAN_DIRS`）：`dialects` 的模型名前缀是**数据**，天然命中禁用子串表；
红线由「记录只存档案键」+「模板里不出现模型名」两条守住（设计 §6.4）。
零 I/O 的目录读写归 `infra/media_prompt_store`，编排归
`services/media_prompt_service` / `services/media_gen_service`。
"""
from __future__ import annotations

from . import copilot_schema, dialects, generate, model, slots, transfer, versions

__all__ = [
    "copilot_schema", "dialects", "generate", "model", "slots", "transfer", "versions",
]
