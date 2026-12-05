"""出场矩阵（Tier C 02 §5.4：纯函数、零 LLM）。

`presence_matrix(tree, scenes_by_node, mentions)`：行 = 章，列 = 实体，
格 = `pov` | `present` | `mention`。由场景围栏与命中缓存直接折叠，零额外
存储。三态**互斥**，取最重的一档（pov > present > mention）——同一角色在
同一场里既在场又被别名命中时只记 `present`。
"""
from __future__ import annotations

from typing import Iterable, Mapping

from ..tree.model import NodeMeta, SceneSpan, TreeDoc
from .scenes import scene_pov, scene_present

__all__ = ["MENTION", "POV", "PRESENT", "presence_matrix"]

POV = "pov"
PRESENT = "present"
MENTION = "mention"


def presence_matrix(
    tree: TreeDoc,
    scenes_by_node: Mapping[str, Iterable[SceneSpan]],
    mentions: Mapping[str, Mapping[str, int]],
) -> dict[str, dict[str, str]]:
    """出场矩阵：node_id → entity_id → pov | present | mention。

    `scenes_by_node` 给出各章的场景围栏（pov / present 取自围栏属性，pov
    缺省回落由调用方先把章默认并入 `SceneSpan.attrs`）；`mentions` 的键可以是
    章的 node_id，也可以是 `node_id/sid` 场景引用，两种都按章归并。
    """
    matrix: dict[str, dict[str, str]] = {}
    for chapter in _chapters(tree):
        row: dict[str, str] = {}
        for cid in _mentioned(chapter.id, mentions):
            row[cid] = MENTION
        for span in scenes_by_node.get(chapter.id, ()):
            for cid in scene_present(span):
                row[cid] = PRESENT
            pov = scene_pov(span)
            if pov:
                row[pov] = POV
        matrix[chapter.id] = dict(sorted(row.items()))
    return matrix


def _chapters(tree: TreeDoc) -> list[NodeMeta]:
    out: list[NodeMeta] = []

    def _walk(meta: NodeMeta) -> None:
        if meta.kind == "chapter":
            out.append(meta)
        for child in meta.children:
            _walk(child)

    for node in tree.nodes:
        _walk(node)
    return out


def _mentioned(node_id: str, mentions: Mapping[str, Mapping[str, int]]) -> set[str]:
    """该章下的全部被提及实体（node_id 键与 node_id/sid 键都算）。"""
    ids: set[str] = set(mentions.get(node_id, {}))
    prefix = node_id + "/"
    ids.update(cid for ref, hits in mentions.items() if ref.startswith(prefix) for cid in hits)
    return ids
