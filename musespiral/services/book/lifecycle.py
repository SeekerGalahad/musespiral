"""书稿生命周期：定稿事务与重开（Tier C 01 §2.5）。

定稿五步（②③同锁、④异步可重试）：
  ① 预检    validate(tree)=0 error；节点未闭合围栏=0；AI 候选未裁决数（只提示不阻塞）
  ② 快照    当前正文入快照池
  ③ 置锁    tree.yaml: status → locked，并记录 locked_at、locked_sha
  ④ 入队    经 `enqueue` 注入提交 job `fiction_extract`（**只引用 job kind
            字符串，不 import 抽取服务**——00 §2.1 依赖注入表；注入失败只
            报 `extract_error`，正文与状态不受影响）
  ⑤ 广播    落盘成功后 publish("book.node_locked", …)

重开：`confirm` 后状态回 `revising`、自动快照、经 `mark_stale` 注入把受影响
的后续提案标 stale（同样只注入不 import）；落盘后 publish
("book.node_reopened")。影响分析 `reopen_impact` 是纯读、零 LLM（GET 面），
伏笔 / 知识 / 提案 / 时间线四个维度经 `impact_readers` 注入（fiction 侧的
读函数），节拍与衍生物两个维度在本模块通用读取。

依赖方向：本模块**不得** import `services/fiction` 或 `core/fiction`
（00 §2.1 硬规则；机器门在 tests/test_architecture.py）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...core.tree.model import Issue
from ...core.tree import ops
from ...infra.events import default_bus
from ...infra.storage.tree_fs import BookFs
from ..article_apply import body_sha256
from .store import (
    BookError,
    BookNotFoundError,
    _slug_lock,
    load_book,
    load_node,
    save_tree,
    split_node_text,
)

__all__ = ["finalize", "reopen", "reopen_impact"]

_LOCKED = "locked"
_REOPEN_STATUS = "revising"
_CANDIDATES_DIR = "state/candidates"

Enqueue = Callable[[str, dict[str, Any]], str]
ImpactReader = Callable[[str | Path, str, str], dict[str, Any]]


def _publish(topic: str, payload: dict[str, Any]) -> None:
    """先落盘、后广播；通知失败绝不阻断生命周期结果。"""
    try:
        default_bus().publish(topic, payload)
    except Exception:  # noqa: BLE001
        pass


def finalize(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    enqueue: Enqueue | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """定稿（01 §2.5）：①预检 → ②快照 → ③置锁（同锁）→ ④入队 → ⑤广播。

    定稿**不改写正文一个字**；抽取 job 失败只影响「设定集更新」，不影响
    正文已定稿的事实（④ 异步且可重试）。
    """
    from datetime import datetime

    with _slug_lock(slug):
        fs = _require_node(root, slug, node_id)
        view = load_book(root, slug)
        meta = ops.find(view.doc, node_id)
        assert meta is not None  # _require_node 已查
        # ① 预检：树零 error、围栏零未闭合；候选未裁决数只提示不阻塞
        errors = [i for i in view.issues if i.severity == "error"]
        if errors:
            raise BookError(
                "定稿预检未过（树校验必须零 error）: "
                + "; ".join(f"{i.code}:{i.node_id}" for i in errors)
            )
        unclosed = [
            i
            for i in load_node(root, slug, node_id).scenes
            if isinstance(i, Issue) and i.code == "SCENE_UNCLOSED"
        ]
        if unclosed:
            raise BookError("定稿预检未过：本章存在未闭合的场景围栏")
        if meta.status == _LOCKED:
            raise BookError("本章已定稿（locked）；重开请走 /api/book/reopen")
        # ② 快照 + ③ 置锁：同一把书锁内完成，任一失败即回滚状态位
        body = split_node_text(fs.read_text(f"nodes/{node_id}.md"))[1]
        fs.backup_to_pool(node_id, body)
        sha = body_sha256(body)
        stamp = now or datetime.now().isoformat(timespec="seconds")
        new_doc = ops.replace_meta(
            view.doc,
            node_id,
            status=_LOCKED,
            extra={**meta.extra, "locked_at": stamp, "locked_sha": sha},
        )
        save_tree(root, slug, new_doc, op="node_finalize", op_args={"node_id": node_id})
        candidates = _pending_candidates(fs, node_id)
        result: dict[str, Any] = {
            "ok": True,
            "slug": slug,
            "node_id": node_id,
            "status": _LOCKED,
            "sha256": sha,
            "candidates_hint": candidates,
        }
    # ④ 入队（异步可重试；失败不回滚 ②③——抽取失败只影响设定集更新）
    if enqueue is not None:
        try:
            result["job_id"] = enqueue(
                "fiction_extract", {"slug": slug, "node_id": node_id}
            )
        except Exception as exc:  # noqa: BLE001 — 入队失败如实上报，不影响定稿
            result["extract_error"] = str(exc)
    # ⑤ 广播（先落盘后发布）
    _publish("book.node_locked", {"slug": slug, "node_id": node_id, "sha256": result["sha256"]})
    return result


def reopen(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    mark_stale: Callable[[str | Path, str, str], list[str]] | None = None,
) -> dict[str, Any]:
    """重开已定稿章：自动快照 → 状态回 revising → 清 locked_* → 受影响提案
    标 stale（注入）→ 广播。重开是可逆的：重开前已自动快照。"""
    with _slug_lock(slug):
        fs = _require_node(root, slug, node_id)
        view = load_book(root, slug)
        meta = ops.find(view.doc, node_id)
        assert meta is not None
        if meta.status != _LOCKED:
            raise BookError(f"本章未定稿（当前 {meta.status}），无需重开")
        body = split_node_text(fs.read_text(f"nodes/{node_id}.md"))[1]
        fs.backup_to_pool(node_id, body)  # 重开前自动快照（01 §2.5）
        extra = {k: v for k, v in meta.extra.items() if k not in ("locked_at", "locked_sha")}
        new_doc = ops.replace_meta(view.doc, node_id, status=_REOPEN_STATUS, extra=extra)
        save_tree(root, slug, new_doc, op="node_reopen", op_args={"node_id": node_id})
    stale: list[str] = []
    mark_stale_error = ""
    if mark_stale is not None:
        try:
            stale = list(mark_stale(root, slug, node_id))
        except Exception as exc:  # noqa: BLE001 — 标 stale 失败不阻断重开，原因如实上报
            mark_stale_error = str(exc)
    _publish("book.node_reopened", {"slug": slug, "node_id": node_id, "sha256": body_sha256(body)})
    result: dict[str, Any] = {
        "ok": True,
        "slug": slug,
        "node_id": node_id,
        "status": _REOPEN_STATUS,
        "sha256": body_sha256(body),
        "stale_proposals": stale,
    }
    if mark_stale_error:
        result["mark_stale_error"] = mark_stale_error
    return result


def reopen_impact(
    root: str | Path,
    slug: str,
    node_id: str,
    *,
    impact_readers: tuple[ImpactReader, ...] = (),
) -> dict[str, Any]:
    """重开影响分析（纯读、零 LLM、零写入；01 §2.5）。

    六类影响：① 抽取提案（reader）② 伏笔及其后续触达章（reader）
    ③ 知识事件（reader）④ 故事内时间点（reader）⑤ 下游节拍的
    handoff 指向本章 ⑥ 基于本章的衍生物（derive/，标 stale）。
    影响分析是给人看的快照，`reopen` 服务器端不重复做、也不因它拦截。
    """
    _require_node(root, slug, node_id)
    sections: dict[str, Any] = {}
    for reader in impact_readers:
        got = reader(root, slug, node_id)
        if isinstance(got, dict):
            for key, value in got.items():
                if key in sections and isinstance(sections[key], list) and isinstance(value, list):
                    sections[key] = sections[key] + value
                else:
                    sections[key] = value
    sections["beats_downstream"] = _beats_downstream(root, slug, node_id)
    sections["derive_stale"] = _derive_for(root, slug, node_id)
    sections["pure_read"] = True
    return {"slug": slug, "node_id": node_id, **sections}


# ---- 内部 ----


def _require_node(root: str | Path, slug: str, node_id: str) -> BookFs:
    fs = BookFs(root, slug)
    if not fs.dir.is_dir():
        raise BookNotFoundError(f"书不存在: {slug}")
    view = load_book(root, slug)
    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise BookError("只有章节点可以定稿/重开（卷的状态由子章聚合显示）")
    return fs


def _pending_candidates(fs: BookFs, node_id: str) -> int:
    """该章未裁决的扩写候选稿数（只提示不阻塞）。"""
    prefix = f"{node_id}-"
    return sum(
        1 for p in fs.list_dir(_CANDIDATES_DIR) if p.name.startswith(prefix) and p.name.endswith(".md")
    )


def _beats_downstream(root: str | Path, slug: str, node_id: str) -> list[dict[str, str]]:
    """下游节拍中 handoff/正文提及本章 id 的节拍表（通用文本匹配）。"""
    fs = BookFs(root, slug)
    view = load_book(root, slug)
    chapters = [m for m in ops.flatten(view.doc) if m.kind == "chapter"]
    try:
        here = next(i for i, m in enumerate(chapters) if m.id == node_id)
    except StopIteration:
        return []
    hits: list[dict[str, str]] = []
    for meta in chapters[here + 1 :]:
        rel = f"beats/{meta.id}.yaml"
        if not fs.exists(rel):
            continue
        text = fs.read_text(rel)
        if node_id in text:
            hits.append({"node": meta.id, "title": meta.title})
    return hits


def _derive_for(root: str | Path, slug: str, node_id: str) -> list[str]:
    """基于本章的衍生物工作区（C5 落位前通常为空表）。"""
    fs = BookFs(root, slug)
    base = fs.resolve("derive")
    if not base.is_dir():
        return []
    out = []
    for child in sorted(base.iterdir()):
        if child.is_dir() and child.name == node_id:
            out.append(child.name)
    return out
