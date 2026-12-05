"""第一方小说能力包 · Service 半边（Tier C：services/fiction）。

C2 落 `codex_service`（实体卡读写与索引缓存）、`recall_service`（语义召回
条件层）、`context_service`（九层上下文装配）。依赖方向：允许向下 import
`core/fiction`、`core/entities`、`services/book`；`services/book` 与
`core/tree|entities` 不得反向 import 本包（总控 D1 依赖硬规则）。

LLM 调用只出现在 service 层且一律走 `chat_policed`（C4 的抽取 / POV 审计
落位时生效）；C2 的两条读面纯读、零 LLM。
"""
