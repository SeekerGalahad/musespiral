"""语义召回层（Tier C 02 §2.5：条件层、可选；Service）。

只做「相关记忆」补充层，**不做触发器**（向量作为主触发通道是非确定性的，
00 篇非目标）。走既有 `infra/embedding.py::embed`（Ollama bge-m3 + 自带
缓存）与纯函数 `core/materials/vector.py::top_k`——不新建 sqlite、不引入
numpy 到 core。

**不可用时整层显式缺席**：Ollama 未运行 / 无 lore 卡 / 无向量 → 返回
`RecallResult(status="unavailable" | "empty")`，由装配器写进 manifest
（`recalled: unavailable`），而不是静默消失。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from ...core.entities import EntityCard
from ...core.materials.vector import top_k
from ...infra.embedding import EmbeddingError, embed

__all__ = ["CHUNK_CHARS", "RECALL_DEGRADED", "SIMILARITY_FLOOR", "TOP_K", "RecallResult", "recall"]

CHUNK_CHARS = 300
TOP_K = 8
SIMILARITY_FLOOR = 0.30
RECALL_DEGRADED = "RECALL_DEGRADED"

# 可注入的向量出口（测试用桩；缺省走 infra.embedding.embed——它是 HTTP 接缝单点）
EmbedFn = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class RecallResult:
    status: str  # ok | empty | unavailable
    chunks: tuple[str, ...] = ()
    hits: tuple[dict[str, Any], ...] = ()
    warning: str | None = None


def chunk_lore(cards: Sequence[EntityCard]) -> list[dict[str, str]]:
    """lore 卡的自由正文按段落切块（每块 ≤ CHUNK_CHARS；超长段硬切）。"""
    out: list[dict[str, str]] = []
    for card in cards:
        if card.type != "lore":
            continue
        for para in (p.strip() for p in card.body.split("\n")):
            if not para:
                continue
            for i in range(0, len(para), CHUNK_CHARS):
                piece = para[i : i + CHUNK_CHARS]
                if piece.strip():
                    out.append({"entity_id": card.id, "text": piece})
    return out


def recall(
    query: str,
    cards: Sequence[EntityCard],
    *,
    embed_fn: EmbedFn | None = None,
    available: bool | None = None,
) -> RecallResult:
    """对 query 做语义召回（top-k、相似度阈值、每块 ≤ 300 字）。

    - `available=False`（或探测失败）→ `unavailable`，整层显式缺席；
    - 无 lore 块或 query 为空 → `empty`（层在场但没有内容）；
    - 候选块非零而命中为零 → `ok` 且带 `warning=RECALL_DEGRADED`（索引完整性自检）。
    """
    fn = embed_fn or embed
    if available is False:
        return RecallResult(status="unavailable")
    blocks = chunk_lore(cards)
    if not query.strip() or not blocks:
        return RecallResult(status="empty")
    if available is None and embed_fn is None:
        # 只有走真实出口时才探测 Ollama；注入了向量出口（测试桩）就不触网
        from ...infra.embedding import embed_available

        if not embed_available():
            return RecallResult(status="unavailable")
    try:
        vectors = fn([query, *[b["text"] for b in blocks]])
    except EmbeddingError:
        return RecallResult(status="unavailable")
    query_vec, *block_vecs = vectors
    lib: dict[str, list[float]] = {f"{i}": v for i, v in enumerate(block_vecs)}
    hits: list[dict[str, Any]] = [
        {"entity_id": blocks[int(key)]["entity_id"], "score": round(score, 4), "text": blocks[int(key)]["text"]}
        for key, score in top_k(query_vec, lib, TOP_K)
        if score >= SIMILARITY_FLOOR
    ]
    warning = RECALL_DEGRADED if (blocks and not hits) else None
    return RecallResult(
        status="ok",
        chunks=tuple(h["text"] for h in hits),
        hits=tuple(hits),
        warning=warning,
    )
