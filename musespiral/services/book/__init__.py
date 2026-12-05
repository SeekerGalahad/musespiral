"""书稿存储服务包（Tier C C0：store / snapshots / import_；C4：lifecycle）。

`services/book` 与 `core/tree|entities` 不得 import `services/fiction` 或
`core/fiction`——反向（fiction → book/core）允许（总控 D1 依赖硬规则）。
"""
