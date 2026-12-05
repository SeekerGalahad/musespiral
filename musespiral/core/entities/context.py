"""通用分层预算管线（Tier C 02 §2.2 / 00 §2.1 注入表）。

Core 只提供**机制**：层由调用方声明（`LayerSpec{key, provider, cap,
min_chars, shrinkable, never_drop}`），本模块只算预算、定收缩顺序、出
manifest。九层的具体定义、各层内容与可见性过滤全部由调用方注入——本包
不认识任何领域概念（词表门见 tests/test_architecture.py 的 D1 边界锁）。

三条硬约束：
  1. **绝不静默截断**：压到下限仍超预算 → `overflow: true` 并带各层占用；
  2. **收缩顺序固定**：弹性层按 `shrink_order` 升序（调用方用 ①②③ 标注），
     `never_drop` 层不参与收缩；
  3. **凡裁剪必可查回**（不变量 I4）：层在给定上限下装不下的内容，由该层
     provider 以 `trimmed` 标识列表回传，写进 manifest——做不到查回的层
     不允许收缩（即不声明 `shrinkable`）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..tree.count import count_chars

__all__ = [
    "ContextBundle",
    "LayerContent",
    "LayerOutput",
    "LayerSpec",
    "assemble",
    "executable_floor",
    "shrink_order",
]

# 弹性层的取尾档位（02 §2.2 `recent` 层 800/500/300/150；其他层按 cap 与 min_chars 之间取档）
TIERS: tuple[int, ...] = (800, 500, 300, 150)


@dataclass(frozen=True)
class LayerContent:
    """某层在上限 `limit` 下的内容：`text` 字数须 ≤ limit，`trimmed` 为装不下而被裁的条目标识。"""

    text: str
    trimmed: tuple[str, ...] = ()


# provider(limit) → 该层在 limit 字以内的内容
Provider = Callable[[int], LayerContent]


@dataclass(frozen=True)
class LayerSpec:
    """调用方声明的一层。"""

    key: str
    provider: Provider
    cap: int
    min_chars: int = 0
    shrinkable: bool = False
    never_drop: bool = False
    # 收缩顺序：数值越小越先收缩；非收缩层忽略
    shrink_order: int = 0
    # 条件层：provider 给空内容即「显式缺席」（manifest 标 absent），不算错误
    optional: bool = False


@dataclass(frozen=True)
class LayerOutput:
    key: str
    text: str
    cap: int
    used: int
    shrunk_tier: int | None = None  # 取尾档位（TIERS 下标）；None = 未收缩
    trimmed: tuple[str, ...] = ()


@dataclass
class ContextBundle:
    budget: int
    used: int
    overflow: bool
    floor: int
    layers: list[LayerOutput]
    included: list[dict[str, str]] = field(default_factory=list)  # [{id, reason}]
    excluded_secrets: dict[str, Any] = field(default_factory=dict)  # {count, holders}——不记内容
    recalled: str = "ok"  # ok | unavailable | off
    fingerprint: str = ""
    layer_status: dict[str, str] = field(default_factory=dict)  # key → present | absent

    def manifest(self) -> dict[str, Any]:
        """装配清单（落 state/last_context.json 的形状，02 §2.7）。"""
        return {
            "budget": self.budget,
            "used": self.used,
            "overflow": self.overflow,
            "floor": self.floor,
            "layers": [
                {
                    "name": lo.key,
                    "cap": lo.cap,
                    "used": lo.used,
                    "shrunk_tier": lo.shrunk_tier,
                    "trimmed": list(lo.trimmed),
                }
                for lo in self.layers
            ],
            "included": list(self.included),
            "excluded_secrets": dict(self.excluded_secrets),
            "recalled": self.recalled,
            "fingerprint": self.fingerprint,
            "layer_status": dict(self.layer_status),
        }

    def text(self) -> str:
        """装配后的完整上下文文本（各层以标题分隔；供预览与扩写提示词第①节）。"""
        return "\n\n".join(
            f"## {lo.key}\n{lo.text}" for lo in self.layers if lo.text.strip()
        )


def shrink_order(specs: Sequence[LayerSpec]) -> list[LayerSpec]:
    """收缩顺序：可收缩且非 never_drop 的层，按 shrink_order 升序。"""
    return sorted(
        (s for s in specs if s.shrinkable and not s.never_drop),
        key=lambda s: (s.shrink_order, s.key),
    )


def executable_floor(specs: Sequence[LayerSpec]) -> int:
    """可执行下限 = 各层最小值之和。"""
    return sum(max(s.min_chars, 0) for s in specs)


def _limits(spec: LayerSpec) -> list[int]:
    """弹性层可取的上限档位（降序）：cap 与 min_chars 之间的 TIERS 档 + 两端。"""
    caps = {spec.cap, spec.min_chars}
    caps.update(t for t in TIERS if spec.min_chars <= t <= spec.cap)
    return sorted(caps, reverse=True)


def _content(spec: LayerSpec, limit: int) -> LayerContent:
    got = spec.provider(limit)
    if count_chars(got.text) > limit:
        raise ValueError(
            f"层 {spec.key} 的 provider 超出上限 {limit}（实际 {count_chars(got.text)}）"
            "——裁剪必须由 provider 完成，管线不静默截断"
        )
    return got


def assemble(specs: Sequence[LayerSpec], budget: int) -> ContextBundle:
    """按层装配到预算内；返回 bundle（`overflow` 如实反映是否仍未达标）。

    1. 各层按 cap 取内容；条件层给空内容 → 显式缺席；
    2. 总量未超预算即完成；
    3. 超预算 → 按 `shrink_order` 依次把弹性层压到下一档（一层压到底再
       压下一层），直到达标或全部到 `min_chars`；
    4. 仍超 → `overflow: true`，各层占用照常给出，不丢任何一层。
    """
    outputs: dict[str, LayerOutput] = {}
    status: dict[str, str] = {}
    keys = [s.key for s in specs]
    if len(set(keys)) != len(keys):
        raise ValueError("层 key 重复")
    for spec in specs:
        got = _content(spec, spec.cap)
        outputs[spec.key] = LayerOutput(spec.key, got.text, spec.cap, count_chars(got.text), trimmed=got.trimmed)
        status[spec.key] = "absent" if (spec.optional and not got.text.strip()) else "present"

    def _total() -> int:
        return sum(o.used for o in outputs.values())

    overflow = _total() > budget
    for spec in shrink_order(specs):
        if not overflow:
            break
        for limit in _limits(spec)[1:]:
            got = _content(spec, limit)
            tier = TIERS.index(limit) if limit in TIERS else None
            outputs[spec.key] = LayerOutput(
                spec.key, got.text, limit, count_chars(got.text), shrunk_tier=tier, trimmed=got.trimmed
            )
            if _total() <= budget:
                overflow = False
                break
    overflow = _total() > budget
    ordered = [outputs[s.key] for s in specs]
    payload = json.dumps(
        [(lo.key, lo.text) for lo in ordered], ensure_ascii=False, separators=(",", ":")
    )
    return ContextBundle(
        budget=budget,
        used=_total(),
        overflow=overflow,
        floor=executable_floor(specs),
        layers=ordered,
        layer_status=status,
        fingerprint="sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    )
