"""别名索引与命中（Tier C 02 §1.2：纯函数、零 LLM）。

中文没有词边界——按**最长匹配**切分，不做全词匹配（SillyTavern 明确警示
whole-word 对 CJK 无效）。实现取「候选词按长度降序 + 线性扫描」：对一本书
几百个别名与自动机同属毫秒级，而语义完全由「最长者优先」一条规则确定。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from .model import EntityCard

__all__ = ["AMBIGUOUS_ALIAS", "AliasIndex", "ScanResult", "Span", "scan"]

AMBIGUOUS_ALIAS = "AMBIGUOUS_ALIAS"
_LATIN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


@dataclass(frozen=True)
class Span:
    """一次命中的区间（0 基、双闭）。"""

    start: int
    end: int
    alias: str
    entity_id: str


@dataclass(frozen=True)
class ScanResult:
    mentions: Mapping[str, int] = field(default_factory=dict)
    spans: tuple[Span, ...] = ()
    ambiguous: tuple[str, ...] = ()  # 本次文本里出现、且归属多张卡的别名


@dataclass(frozen=True)
class AliasIndex:
    """别名表：alias → 持有该别名的实体 id 集合 + 命中抑制表 + 大小写敏感表。"""

    owners: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    exclusions: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    case_sensitive_ids: frozenset[str] = frozenset()
    ambiguous: tuple[str, ...] = ()

    @classmethod
    def build(cls, cards: Iterable[EntityCard]) -> "AliasIndex":
        """所有 (name, id) 与 (alias, id) 建表；同一别名属多张卡即记 AMBIGUOUS_ALIAS。"""
        owners: dict[str, set[str]] = {}
        exclusions: dict[str, set[str]] = {}
        sensitive: set[str] = set()
        for card in cards:
            for name in {card.name, *card.aliases} - {""}:
                owners.setdefault(name, set()).add(card.id)
            for word in card.exclusions:
                if word:
                    exclusions.setdefault(word, set()).add(card.id)
            if card.case_sensitive:
                sensitive.add(card.id)
        frozen = {k: tuple(sorted(v)) for k, v in owners.items()}
        return cls(
            owners=frozen,
            exclusions={k: tuple(sorted(v)) for k, v in exclusions.items()},
            case_sensitive_ids=frozenset(sensitive),
            ambiguous=tuple(sorted(k for k, v in frozen.items() if len(v) > 1)),
        )


def _is_word_char(ch: str) -> bool:
    return ch in _LATIN


def _latin_ok(text: str, start: int, end: int) -> bool:
    """拉丁别名须两侧都不是词字符（Will 不命中 willing；中文两侧无此约束）。"""
    before = text[start - 1] if start > 0 else ""
    after = text[end + 1] if end + 1 < len(text) else ""
    return not (_is_word_char(before) or _is_word_char(after))


def _instances(index: AliasIndex, text: str, alias: str, owner: str) -> list[tuple[int, int]]:
    """某实体视角下 `alias` 在 `text` 里的全部未被抑制实例区间（降序表保证互不重叠）。"""
    sensitive = owner in index.case_sensitive_ids
    needle = alias if sensitive else alias.lower()
    hay = text if sensitive else text.lower()
    banned: list[str] = [
        word for word, ids in index.exclusions.items() if owner in ids and alias in word
    ]
    out: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = hay.find(needle, pos)
        if found < 0:
            return out
        end = found + len(alias) - 1
        pos = found + 1
        if alias[0] in _LATIN and not _latin_ok(text, found, end):
            continue
        if any(text.find(word, max(0, end - len(word) + 1)) <= found for word in banned):
            continue
        out.append((found, end))


def scan(index: AliasIndex, text: str) -> ScanResult:
    """扫描文本 → 命中计数与区间（确定性：同输入恒同输出）。

    最长优先：别名按长度降序，已被更长别名覆盖的区间不再参与。
    归属多张卡的别名：各持有者的抑制词都生效后若仍有 ≥2 张卡命中，记入
    `ambiguous` 且不计入 mentions（要求作者拆别名）；只剩 1 张卡命中即归它。
    """
    mentions: dict[str, int] = {}
    spans: list[Span] = []
    taken: list[tuple[int, int]] = []
    ambiguous: set[str] = set()

    def _free(start: int, end: int) -> bool:
        return all(end < s or start > e for s, e in taken)

    for alias in sorted(index.owners, key=lambda a: (-len(a), a)):
        candidates: dict[str, list[tuple[int, int]]] = {}
        for owner in index.owners[alias]:
            hits = [(s, e) for s, e in _instances(index, text, alias, owner) if _free(s, e)]
            if hits:
                candidates[owner] = hits
        if not candidates:
            continue
        if len(candidates) > 1:
            ambiguous.add(alias)
            continue
        owner, hits = next(iter(candidates.items()))
        for start, end in hits:
            taken.append((start, end))
            spans.append(Span(start, end, alias, owner))
        mentions[owner] = mentions.get(owner, 0) + len(hits)
    # 表层面的歧义别名：文本里出现了、且 exclusions 没能把它的每个实例都收敛到
    # 单一归属，就要报（即使被更长的别名盖住——「青莲剑」盖住「青莲」也仍
    # 是作者必须拆掉的歧义，验收 #1）。配置了 exclusions 使之无歧义则不报。
    for alias in index.ambiguous:
        surviving = {
            owner
            for owner in index.owners[alias]
            if _instances(index, text, alias, owner)
        }
        if len(surviving) >= 2:
            ambiguous.add(alias)
    ordered = tuple(sorted(spans, key=lambda s: (s.start, -s.end)))
    return ScanResult(mentions=mentions, spans=ordered, ambiguous=tuple(sorted(ambiguous)))
