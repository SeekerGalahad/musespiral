"""实体与风格记忆原语（Tier C 00 §2.2 / 02 §一、§二：跨场景 Core 最小原语）。

纯 dataclass + 纯函数：零 I/O、零网络、零 sqlite。类型里不出现任何小说
专属概念——实体卡、别名命中、知识作用域、预算化装配器对「采访对象谁
知道什么」「系列专栏设定卡」「按场景装配有限上下文」同样成立。

小说域的两处耦合都改成注入（00 §2.1 注入表）：装配器要出的领域层内容与
装配期的可见性裁剪由 `core/fiction` + `services/fiction` 声明后注入，本包
只提供通用的分层预算管线。依赖硬规则：本包不得 import `core.fiction`
（机器门见 tests/test_architecture.py::test_rule_d1_core_tree_entities_fiction_boundary）。
"""
from .alias import AMBIGUOUS_ALIAS, AliasIndex, ScanResult, Span, scan
from .context import (
    ContextBundle,
    LayerContent,
    LayerOutput,
    LayerSpec,
    assemble,
    executable_floor,
    shrink_order,
)
from .knowledge import (
    UNDEFINED,
    Fact,
    KnowledgeEvent,
    KnowledgeView,
    actionable_known,
    fold,
    known_by,
    reader_knows,
)
from .model import (
    CardField,
    ENTITY_ID_RE,
    ENTITY_TYPES,
    INCLUDE_STATES,
    EntityCard,
    Progression,
    card_from_yaml,
    card_to_yaml,
    dump_card,
    load_card,
)
from .progressions import ORPHAN_PROGRESSION, fold_fields, parse_cursor
from .salience import MAX_HOPS, Recalled, rank, recall

__all__ = [
    "AMBIGUOUS_ALIAS",
    "ENTITY_ID_RE",
    "ENTITY_TYPES",
    "INCLUDE_STATES",
    "ORPHAN_PROGRESSION",
    "UNDEFINED",
    "AliasIndex",
    "CardField",
    "ContextBundle",
    "EntityCard",
    "Fact",
    "KnowledgeEvent",
    "KnowledgeView",
    "LayerContent",
    "LayerOutput",
    "LayerSpec",
    "MAX_HOPS",
    "Progression",
    "Recalled",
    "ScanResult",
    "Span",
    "actionable_known",
    "assemble",
    "card_from_yaml",
    "card_to_yaml",
    "dump_card",
    "executable_floor",
    "fold",
    "fold_fields",
    "known_by",
    "load_card",
    "parse_cursor",
    "rank",
    "reader_knows",
    "recall",
    "scan",
    "shrink_order",
]
