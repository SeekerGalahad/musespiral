"""树模型类型（01 §1.1：冻结的公共面）。

不可变 dataclass + 字符串常量（不用 enum.Enum——YAML 直出直入）；`children`
即顺序。小说域元数据不进具名字段，由通用 `extra` 字典承载。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

# 字符串常量（YAML 直出直入；NodeKind 表 01 §1.1）
VOLUME = "volume"
CHAPTER = "chapter"

# 写作状态机（00 §3.3：可改名不可增删；locked 保留态）
STATUSES: tuple[str, ...] = ("outline", "drafting", "revising", "locked")
# 编号模式：normal 正常计数 / unnumbered 占位不计数（序章、尾声）/ hidden 不计不显
NUMBERINGS: tuple[str, ...] = ("normal", "unnumbered", "hidden")
# 成书开关：inherit 随父（默认）/ include / exclude（卷级 exclude 即整卷不进成书）
COMPILE_MODES: tuple[str, ...] = ("inherit", "include", "exclude")
# 编译期分场方式（01 §0.3 scene_break）
SCENE_BREAKS: tuple[str, ...] = ("auto", "hard", "soft", "append_to_prev")

# 节点 id：n + 6 位十进制（00 §3.2；next_seq 单调分配永不复用）
NODE_ID_PREFIX = "n"
NODE_ID_WIDTH = 6

# 校验严重级
SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"


class NodeKind:
    """节点种类常量集（01 §1.1：kind 只有 volume | chapter）。"""

    VOLUME = VOLUME
    CHAPTER = CHAPTER


@dataclass(frozen=True)
class NodeMeta:
    """节点元数据（不可变；`children` 即顺序）。"""

    id: str
    kind: str = CHAPTER
    title: str = ""
    status: str = "outline"
    numbering: str = "normal"
    compile: str = "inherit"
    labels: tuple[str, ...] = ()
    synopsis: str = ""
    target_chars: int = 0
    scene_break: str = "auto"
    notes: str = ""
    # 小说域等扩展元数据的通用承载（typed 访问在 core/fiction）
    extra: Mapping[str, str] = field(default_factory=dict)
    children: tuple["NodeMeta", ...] = ()


@dataclass(frozen=True)
class TreeDoc:
    """森林：根下可以有卷，也可以直接挂章（01 §1.1）。"""

    schema_version: int = 1
    nodes: tuple[NodeMeta, ...] = ()


@dataclass(frozen=True)
class SceneSpan:
    """场景围栏区间（由章节正文解析得到，不单独存储）。

    Core 不解释属性含义——属性原样收进 `attrs`，语义解释是
    `core/fiction/scenes.py` 的事。行号 1 基、双闭区间。
    """

    sid: str
    start_line: int
    end_line: int
    attrs: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Span:
    """正文行区间（1 基、双闭）——锚绑定区间与通用行段。"""

    start_line: int
    end_line: int


@dataclass(frozen=True)
class BlockAnchor:
    """通用块锚（`<!-- ms:<kind> <id> -->`；绑定区间 = 锚到下一个同 kind
    锚或所在场景结束）。"""

    kind: str
    aid: str
    line_no: int


@dataclass(frozen=True)
class Issue:
    """校验器与预检的统一返回（01 §1.1）。"""

    code: str
    node_id: str
    message: str
    severity: str = SEVERITY_ERROR
