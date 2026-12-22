"""StoryBible 出口 B/C 只读读面（SB-M3；正典=《musespiral-百万级长篇逆向设定集详细设计-2026-12-12》§4.2/§5.1）。

把「设定集目录树」读成 L4 两个消费者共用的形状，消除 HTTP 与 MCP 各写一份读面的漂移：

- ``library``  六栏设定集浏览器与 MCP ``bible_overview`` 的总览（``manifest`` 状态 + Phase 4 体检卡 +
  每栏卡片索引行；**不回传卡片正文**，正文经 ``card`` 单读，百万字长篇的伏笔/技法卡可达数十 KB）
- ``card``     单卡精确读（含落盘 YAML 全文，供 YAML 查看与 MCP ``bible_query(item_id=…)``）
- ``column_of`` 卡片 → 六栏归属（主线 ``kind="main"`` / id=main 与支线分栏）

纪律：本层**纯读零 LLM 零写**（不建 job、不碰 ``materials.jsonl``、不改任何设定集文件）；读面宽容
（缺 manifest / 缺体检卡 / 坏卡文件都不抛，只如实标 ``status="missing"`` 与 ``unmatched`` 计数）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import bible_synthesize
from .bible_extract import BIBLE_SUBDIR, BOOKS_SUBDIR, DECONSTRUCT_DIR, bible_dir

__all__ = ["COLUMNS", "card", "column_of", "library", "list_bibles"]

MANIFEST_FILE = "manifest.json"
# 六栏设定集浏览器（设计 §4.2 出口 B/C）：栏位 id ↔ 中文标签（顺序即 UI 列序）
COLUMNS: tuple[tuple[str, str], ...] = (
    ("characters", "人物"), ("main", "主线"), ("subplots", "支线"),
    ("world", "世界观"), ("hooks", "伏笔"), ("craft", "技法"),
)
_SUB_TYPE_COLUMN = {"character": "characters", "world_lore": "world",
                    "hook_ledger": "hooks", "craft_element": "craft"}


def _load_json(path: Path) -> dict[str, Any]:
    """宽容读 JSON 对象（缺失/损坏 → 空字典）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _card_of(pack: Mapping[str, Any]) -> Mapping[str, Any]:
    """条目里的卡片对象（非映射/缺失 → 空映射：读面不因坏卡抛错）。"""
    card_data = pack.get("card")
    return card_data if isinstance(card_data, Mapping) else {}


def column_of(pack: Mapping[str, Any]) -> str:
    """设定卡 → 六栏归属 id（``""``=不入栏）：主线按卡 ``kind="main"`` 或 id=main 与支线分栏。"""
    sub_type = str(pack.get("sub_type") or "")
    if sub_type == "plotline":
        card_data = _card_of(pack)
        main = str(card_data.get("kind") or "").strip().lower() == "main" or str(pack.get("item_id")) == "main"
        return "main" if main else "subplots"
    return _SUB_TYPE_COLUMN.get(sub_type, "")


def _card_row(
    pack: Mapping[str, Any],
    base: Path,
    adopt_info: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """设定卡 → 索引行（六栏列表项；``path`` 为 bible 目录内相对路径，正文另行单读）。"""
    card_data = _card_of(pack)
    path = Path(str(pack.get("path") or ""))
    try:
        rel = path.resolve().relative_to(base.resolve()).as_posix()
    except (OSError, ValueError):
        rel = path.name
    row: dict[str, Any] = {
        "id": str(card_data.get("id") or pack.get("item_id") or ""),
        "item_id": str(pack.get("item_id") or ""),
        "sub_type": str(pack.get("sub_type") or ""),
        "path": rel,
        "label": str(card_data.get("canonical") or card_data.get("name") or pack.get("item_id") or ""),
        "role": str(card_data.get("role") or card_data.get("category") or card_data.get("kind") or ""),
        "summary": str(card_data.get("summary") or card_data.get("formula") or card_data.get("role") or ""),
        "evidence_chapters": [c for c in (card_data.get("evidence_chapters") or []) if isinstance(c, int)],
        "adopt_status": str((adopt_info or {}).get("status") or "none"),
    }
    if adopt_info and adopt_info.get("material_id"):
        row["material_id"] = str(adopt_info["material_id"])
    return row


def library(root: str | Path, book_hash: str) -> dict[str, Any]:
    """设定集总览（出口 B/C）：``manifest`` + 体检卡 + 六栏卡片索引（含三态采纳状态）+ 合计；纯读零 LLM。"""
    from . import bible_service  # 延迟导入破环

    base = bible_dir(root, book_hash)
    manifest = _load_json(base / MANIFEST_FILE)
    scorecard = _load_json(base / bible_synthesize.SCORECARD_FILE) or None
    title = str(manifest.get("label") or book_hash)
    ratio = float((scorecard or {}).get("quote_grounding_ratio") or 0.0)
    columns: list[dict[str, Any]] = [{"id": cid, "label": label, "items": []} for cid, label in COLUMNS]
    by_id = {str(col["id"]): col for col in columns}
    existing_index = bible_service.existing_materials_index()
    unmatched = adopted_synced = adopted_changed = 0
    for pack in bible_synthesize.load_cards(root, book_hash):
        col = by_id.get(column_of(pack))
        if col is None:
            unmatched += 1
            continue
        info = bible_service.card_adopt_status(pack, book_hash, title, ratio, existing_index=existing_index)
        if info["status"] == "synced":
            adopted_synced += 1
        elif info["status"] == "changed":
            adopted_changed += 1
        col["items"].append(_card_row(pack, base, info))
    counts = {str(col["id"]): len(col["items"]) for col in columns}
    return {"book_hash": str(book_hash), "book_title": str(manifest.get("label") or ""),
            "status": str(manifest.get("status") or "missing"), "manifest": manifest,
            "usage": manifest.get("usage") if isinstance(manifest.get("usage"), dict) else None,
            "quota_plan": manifest.get("quota_plan") if isinstance(manifest.get("quota_plan"), dict) else None,
            "scorecard": scorecard, "columns": columns,
            "totals": {"cards": sum(counts.values()), "unmatched": unmatched,
                       "adopted_synced": adopted_synced, "adopted_changed": adopted_changed, **counts}}


def list_bibles(root: str | Path) -> list[dict[str, Any]]:
    """列出本地已存在的设定集清单（纯读零 LLM；按 updated_at 降序）。"""
    books_dir = Path(root) / DECONSTRUCT_DIR / BOOKS_SUBDIR
    if not books_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(books_dir.iterdir()):
        if not child.is_dir():
            continue
        manifest = _load_json(child / BIBLE_SUBDIR / MANIFEST_FILE)
        if not manifest:
            continue
        book_hash = str(manifest.get("book_hash") or child.name)
        cards_count = len(bible_synthesize.load_cards(root, book_hash))
        out.append({
            "book_hash": book_hash,
            "book_title": str(manifest.get("label") or child.name),
            "status": str(manifest.get("status") or "unknown"),
            "chapters_total": int(manifest.get("chapters_total") or 0),
            "cards_count": cards_count,
            "updated_at": str(manifest.get("updated_at") or manifest.get("created_at") or ""),
        })
    out.sort(key=lambda r: (r["updated_at"], r["book_hash"]), reverse=True)
    return out


def card(root: str | Path, book_hash: str, sub_type: str, item_id: str) -> dict[str, Any] | None:
    """按 ``sub_type`` + ``item_id`` 单读一张设定卡（含落盘 YAML 全文）；不存在 → ``None``。"""
    for pack in bible_synthesize.load_cards(root, book_hash):
        if str(pack["sub_type"]) != str(sub_type) or str(pack["item_id"]) != str(item_id):
            continue
        path = Path(str(pack.get("path") or ""))
        try:
            text = path.read_text(encoding="utf-8") if path.is_file() else ""
        except OSError:
            text = ""
        return {"sub_type": str(pack["sub_type"]), "item_id": str(pack["item_id"]),
                "card": pack["card"], "yaml": text}
    return None
