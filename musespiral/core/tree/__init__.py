"""层级文档树原语（Tier C 00 §2.2 / 01 §一：跨场景 Core 最小原语）。

纯 dataclass + 纯函数：零 I/O、零网络、零 sqlite（core/ 纯净门）。类型里
不出现任何小说专属概念——「单节点树即文章、多节点树即专栏/课程/长篇」；
小说域元数据（如默认视角）经 `NodeMeta.extra` 通用字典承载，typed 访问
在 `core/fiction`（依赖方向只有一条硬规则：本包不得 import `core.fiction`，
机器门见 tests/test_architecture.py::test_rule_d1_core_tree_entities_boundary）。
"""
from .model import (
    BlockAnchor,
    Issue,
    NodeKind,
    NodeMeta,
    SceneSpan,
    Span,
    STATUSES,
    TreeDoc,
)
from .validate import (
    rows_to_tree,
    unknown_refs,
    validate,
    validate_rows,
)
from . import count, numbering, ops, scene_parse

__all__ = [
    "STATUSES",
    "BlockAnchor",
    "Issue",
    "NodeKind",
    "NodeMeta",
    "SceneSpan",
    "Span",
    "TreeDoc",
    "count",
    "numbering",
    "ops",
    "rows_to_tree",
    "scene_parse",
    "unknown_refs",
    "validate",
    "validate_rows",
]
