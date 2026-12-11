"""Codex 读写（Tier C 02 §0.2 / §1.1：第一方小说能力包 · Service）。

真值 = `codex/<type>/<id>.md`（实体卡：YAML 头 + 自由正文）；`codex/
index.json` 是**可重建缓存**（别名表版本、提及矩阵、卡片修订号）。写路径
按 slug 串行；卡片保存用 `base_revision` 乐观锁（不匹配 → 409 语义）。
Codex 卡的快照走与节点快照同一个池（`state/snapshots/<id>/`，→ 01 §2.6）。
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from ...core.entities import (
    ENTITY_ID_RE,
    ENTITY_TYPES,
    AliasIndex,
    EntityCard,
    card_from_yaml,
    card_to_yaml,
    dump_card,
    load_card,
    scan,
)
from ...core.tree.scene_parse import parse_scenes
from ...infra.storage.tree_fs import BookFs, SLUG_RE
from ..article_apply import ConflictError
from ..book.store import BookNotFoundError, load_node, split_node_text

__all__ = [
    "CODEX_DIR",
    "CodexError",
    "delete_card",
    "list_cards",
    "load_cards",
    "mentions_for_node",
    "plot_matrix_data",
    "rebuild_index",
    "save_card",
]

CODEX_DIR = "codex"
INDEX_FILE = "codex/index.json"

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class CodexError(ValueError):
    """Codex 域可读失败（表现层 400 语义）。"""


def _lock(slug: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(slug, threading.RLock())


def _fs(root: str | Path, slug: str) -> BookFs:
    if not SLUG_RE.fullmatch(slug or ""):
        raise BookNotFoundError(f"书不存在: {slug!r}")
    fs = BookFs(root, slug)
    if not fs.dir.is_dir():
        raise BookNotFoundError(f"书不存在: {slug}")
    return fs


def _validate_id(entity_id: str) -> str:
    if not ENTITY_ID_RE.fullmatch(entity_id or ""):
        raise CodexError(f"非法实体 id（^[a-z0-9][a-z0-9_]{{0,39}}$）: {entity_id!r}")
    return entity_id


def _card_path(card_type: str, entity_id: str) -> str:
    return f"{CODEX_DIR}/{card_type}/{entity_id}.md"


# ---- 读面 ----


def load_cards(root: str | Path, slug: str) -> list[EntityCard]:
    """全部实体卡（按 type/id 排序；坏卡跳过不塌——可读性优先于完整性）。"""
    fs = _fs(root, slug)
    out: list[EntityCard] = []
    for card_type in ENTITY_TYPES:
        for path in fs.list_dir(f"{CODEX_DIR}/{card_type}"):
            try:
                card = load_card(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            out.append(card)
    return sorted(out, key=lambda c: (c.type, c.id))


def list_cards(root: str | Path, slug: str, *, node_id: str | None = None) -> list[dict[str, Any]]:
    """卡片清单（给 GET /api/book/codex）：卡片 + 指定章的提及数。"""
    hits = mentions_for_node(root, slug, node_id) if node_id else {}
    return [{**_card_payload(c), "mentions": hits.get(c.id, 0)} for c in load_cards(root, slug)]


def _card_payload(card: EntityCard) -> dict[str, Any]:
    head = card_to_yaml(card)
    return {"path": f"{CODEX_DIR}/{card.type}/{card.id}.md", "body": card.body, **head}


def mentions_for_node(root: str | Path, slug: str, node_id: str | None) -> dict[str, int]:
    """某章的别名命中（正文 + 场景围栏属性）。书/节点不存在返回空。"""
    if not node_id:
        return {}
    try:
        nv = load_node(root, slug, node_id)
    except BookNotFoundError:
        return {}
    index = AliasIndex.build(load_cards(root, slug))
    parts = [nv.text]
    for span in nv.scene_map.values():
        parts.append(" ".join(span.attrs.values()))
    total: dict[str, int] = {}
    for part in parts:
        for cid, n in scan(index, part).mentions.items():
            total[cid] = total.get(cid, 0) + n
    return total


def rebuild_index(root: str | Path, slug: str) -> dict[str, Any]:
    """重建 codex/index.json（可随时删除重建）：别名表版本、提及矩阵、卡片修订号。"""
    fs = _fs(root, slug)
    cards = load_cards(root, slug)
    index = AliasIndex.build(cards)
    by_id = {c.id: c for c in cards}
    mentions: dict[str, dict[str, int]] = {}
    for path in fs.list_dir("nodes"):
        node_id = path.stem
        try:
            _, body = split_node_text(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        hits = _scan_body(index, body)
        if hits:
            mentions[node_id] = hits
    payload = {
        "alias_version": len(index.owners),
        "ambiguous": list(index.ambiguous),
        "mentions": mentions,
        "revisions": {c.id: c.revision for c in cards},
        "types": {c.id: c.type for c in cards},
    }
    fs.write_text_atomic(INDEX_FILE, json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    return payload


def _scan_body(index: AliasIndex, body: str) -> dict[str, int]:
    """正文 + 围栏属性一次扫描（围栏行是 HTML 注释，属性里的实体 id 也参与命中）。"""
    total: dict[str, int] = {}
    scene_attrs = " ".join(
        " ".join(s.attrs.values()) for s in parse_scenes(body) if hasattr(s, "attrs")
    )
    for cid, n in scan(index, body + "\n" + scene_attrs).mentions.items():
        total[cid] = total.get(cid, 0) + n
    return total


def plot_matrix_data(root: str | Path, slug: str) -> dict[str, Any]:
    """全书情节矩阵一次聚合（给 GET /api/book/codex?matrix=1）：每章 pov / present / mentions。"""
    fs = _fs(root, slug)
    cards = load_cards(root, slug)
    index = AliasIndex.build(cards)
    mentions: dict[str, dict[str, int]] = {}
    appearances: list[dict[str, str]] = []
    for path in fs.list_dir("nodes"):
        node_id = path.stem
        try:
            _, body = split_node_text(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sp in parse_scenes(body):
            attrs = getattr(sp, "attrs", None) or {}
            for role in ("pov", "present"):
                for cid in str(attrs.get(role) or "").split():
                    appearances.append({"nodeId": node_id, "cardId": cid, "role": role})
        hits = _scan_body(index, body)
        if hits:
            mentions[node_id] = hits
    return {"mentions": mentions, "appearances": appearances}


# ---- 写面 ----


def save_card(
    root: str | Path,
    slug: str,
    card: EntityCard,
    *,
    base_revision: int | None = None,
) -> dict[str, Any]:
    """新建 / 修改实体卡：base_revision 乐观锁 → 留快照 → 原子写 → 刷新索引。"""
    _validate_id(card.id)
    if card.type not in ENTITY_TYPES:
        raise CodexError(f"未知实体类型: {card.type!r}")
    with _lock(slug):
        fs = _fs(root, slug)
        current = _find(fs, card.id)
        if current is not None and current.type != card.type:
            raise CodexError(f"实体 {card.id} 已存在于 {current.type}/，类型不可改")
        if base_revision is not None and (current.revision if current else None) != base_revision:
            raise ConflictError("卡片已被其他操作修改（base_revision 过期），请刷新后再保存")
        new_rev = (current.revision if current else 0) + 1
        new_card = EntityCard(**{**card.__dict__, "revision": new_rev})
        path = _card_path(card.type, card.id)
        if current is not None:
            _backup_card(fs, card.id, fs.read_text(_card_path(current.type, current.id)))
        fs.write_text_atomic(path, dump_card(new_card))
        _touch_index(fs, new_card)
    return {"card": _card_payload(new_card), "revision": new_rev}


# 实体卡快照池：state/snapshots/codex/<id>/<ts>-<sha8>.md（02 §0.3——与节点快照
# 同池同保数，但在 codex/ 子目录下：实体 id 不是节点 id，不能走节点池的命名校验）
_CARD_POOL_DIR = ("state", "snapshots", "codex")


def _backup_card(fs: BookFs, entity_id: str, text: str) -> str:
    """当前卡片内容入快照池并滚动保留（份数与节点快照同一口径）；返回快照文件名。"""
    from datetime import datetime

    from ...infra.storage.filesystem import atomic_write_bytes, backup_keep_count

    sha8 = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    pool_dir = fs.dir.joinpath(*_CARD_POOL_DIR, entity_id)
    pool_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    seq, name = 0, f"{ts}-{sha8}.md"
    while (pool_dir / name).exists():
        seq += 1
        name = f"{ts}-{seq}-{sha8}.md"
    atomic_write_bytes(pool_dir / name, text.encode("utf-8"))
    entries = sorted(
        (p for p in pool_dir.iterdir() if p.is_file() and p.name.endswith(".md")),
        key=lambda p: p.name,
        reverse=True,
    )
    for old in entries[max(backup_keep_count(), 0):]:
        old.unlink(missing_ok=True)
    return name


def _find(fs: BookFs, entity_id: str) -> EntityCard | None:
    for card_type in ENTITY_TYPES:
        rel = _card_path(card_type, entity_id)
        if fs.exists(rel):
            try:
                return load_card(fs.read_text(rel))
            except ValueError:
                return None
    return None


def _touch_index(fs: BookFs, card: EntityCard) -> None:
    """索引增量刷新（修订号 + 类型；别名表与提及矩阵由 rebuild_index 全量重建）。"""
    try:
        data = json.loads(fs.read_text(INDEX_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("revisions", {})[card.id] = card.revision
    data.setdefault("types", {})[card.id] = card.type
    fs.write_text_atomic(INDEX_FILE, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def delete_card(
    root: str | Path, slug: str, entity_id: str, *, base_revision: int | None = None
) -> dict[str, Any]:
    """删除实体卡：先留快照；仍被引用（围栏/其他卡 ref 字段）则拒绝。"""
    _validate_id(entity_id)
    with _lock(slug):
        fs = _fs(root, slug)
        current = _find(fs, entity_id)
        if current is None:
            raise BookNotFoundError(f"实体卡不存在: {entity_id}")
        if base_revision is not None and current.revision != base_revision:
            raise ConflictError("卡片已被其他操作修改（base_revision 过期），请刷新后再保存")
        refs = _referrers(fs, slug, entity_id)
        if refs:
            raise CodexError(f"实体 {entity_id} 仍被引用，不能删除: {', '.join(sorted(refs))}")
        _backup_card(fs, entity_id, fs.read_text(_card_path(current.type, entity_id)))
        fs.remove_file(_card_path(current.type, entity_id))
        data = _read_index(fs)
        for key in ("revisions", "types"):
            if isinstance(data.get(key), dict):
                data[key].pop(entity_id, None)
        mentions = data.get("mentions")
        if isinstance(mentions, dict):
            for hits in mentions.values():
                if isinstance(hits, dict):
                    hits.pop(entity_id, None)
        fs.write_text_atomic(INDEX_FILE, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    return {"ok": True, "id": entity_id}


def _read_index(fs: BookFs) -> dict[str, Any]:
    try:
        data = json.loads(fs.read_text(INDEX_FILE))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _referrers(fs: BookFs, slug: str, entity_id: str) -> set[str]:
    """引用了该实体的地方：场景围栏的 pov/present/focus/place、其他卡的 ref 字段。"""
    refs: set[str] = set()
    for path in fs.list_dir("nodes"):
        try:
            _, body = split_node_text(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for span in parse_scenes(body):
            if hasattr(span, "attrs") and entity_id in span.attrs.values():
                refs.add(path.stem)
    for other in load_cards(fs.dir.parent, slug):  # fs.dir = <root>/<slug>.book → parent 即工作区根
        for f in other.fields.values():
            if f.type == "ref" and f.value == entity_id:
                refs.add(other.id)
    return refs
