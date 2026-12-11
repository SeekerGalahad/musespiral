"""素材库整书折叠聚合投影（L3，纯读零 LLM）。

按书籍身份聚合 ``materials.jsonl`` 中所有书籍相关素材：
  - 网络书分章（``payload.meta.book``，``book_fetch``）
  - 网络书整书聚合包（``payload.meta.sub_type == "book_bundle"``）
  - 本地书分章（``payload.meta.local_book``，``localbook_fetch``）

同时扫描 ``<root>/_deconstruct/*/manifest.json`` 关联拆书运行 ``deconstruct_run_id``。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .crud import list_materials

_DECONSTRUCT_DIR = "_deconstruct"
_MANIFEST_FILE = "manifest.json"


def _scan_deconstruct_runs(root: Path | None) -> list[dict[str, Any]]:
    """扫描 `<root>/_deconstruct/*/manifest.json`，按 created_at 降序返回有效拆书记录。"""
    if root is None:
        return []
    base = Path(root) / _DECONSTRUCT_DIR
    if not base.is_dir():
        return []
    runs: list[dict[str, Any]] = []
    for entry in base.iterdir():
        if not entry.is_dir() or entry.name == "templates":
            continue
        mf = entry / _MANIFEST_FILE
        if not mf.is_file():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("status") == "discarded":
            continue
        run_id = str(data.get("run_id") or entry.name).strip()
        if not run_id:
            continue
        source = data.get("source") if isinstance(data.get("source"), dict) else {}
        runs.append(
            {
                "run_id": run_id,
                "created_at": str(data.get("created_at") or ""),
                "source": source,
            }
        )
    runs.sort(key=lambda r: r["created_at"], reverse=True)
    return runs


def _match_deconstruct_run(
    runs: list[dict[str, Any]],
    *,
    name: str,
    localbook_id: str,
    source_url: str,
    book_url: str,
) -> str:
    """按 localbook_id > (source_url, book_url) > 书名 匹配最新拆书 run_id。"""
    if not runs:
        return ""
    low_name = name.strip().lower()
    if localbook_id:
        for r in runs:
            src = r["source"]
            if str(src.get("local_book_id") or src.get("localBookId") or src.get("id") or "") == localbook_id:
                return r["run_id"]
    if source_url and book_url:
        for r in runs:
            src = r["source"]
            su = str(src.get("source_url") or src.get("sourceUrl") or "")
            bu = str(src.get("book_url") or src.get("bookUrl") or "")
            if su == source_url and bu == book_url:
                return r["run_id"]
    if low_name:
        for r in runs:
            src = r["source"]
            for key in ("book_name", "name", "title", "label"):
                cand = str(src.get(key) or "").strip().lower()
                if cand and cand == low_name:
                    return r["run_id"]
    return ""


def _extract_book_entry(row: dict[str, Any]) -> dict[str, Any] | None:
    """将单条素材归一为书籍归属描述；非书籍素材返回 None。"""
    payload = row.get("payload")
    if not isinstance(payload, dict):
        return None
    meta = payload.get("meta")
    if not isinstance(meta, dict):
        return None

    mid = str(row.get("id") or "")
    fetched_at = str(row.get("fetched_at") or "")
    title = str((row.get("origin") or {}).get("title") or row.get("title") or "")
    triage = row.get("triage") if isinstance(row.get("triage"), dict) else {}
    starred = bool(triage.get("starred"))
    read = bool(triage.get("read"))

    book_meta = meta.get("book")
    if isinstance(book_meta, dict):
        name = str(book_meta.get("name") or "").strip()
        if not name:
            return None
        author = str(book_meta.get("author") or "").strip()
        source_name = str(book_meta.get("source_name") or "").strip()
        source_url = str(book_meta.get("source_url") or "").strip()
        if not source_url:
            chain = (row.get("provenance") or {}).get("chain") or []
            if chain and isinstance(chain[0], dict) and chain[0].get("op") == "book_fetch":
                source_url = str(chain[0].get("from_id") or "").strip()
        book_url = str(book_meta.get("book_url") or "").strip()
        is_bundle = meta.get("sub_type") == "book_bundle" or bool(meta.get("is_book_root"))
        is_synthesis = bool(book_meta.get("synthesis"))
        orig_ref_obj = meta.get("original_ref")
        original_ref = (
            str(orig_ref_obj.get("path") or "")
            if isinstance(orig_ref_obj, dict)
            else str(orig_ref_obj or "")
        )
        raw_text = str(payload.get("text") or "")
        excerpt = raw_text[:300].strip()
        return {
            "book_key": f"{name}::{author}",
            "name": name,
            "author": author,
            "source_name": source_name,
            "source_kind": "bookengine",
            "source_url": source_url,
            "book_url": book_url,
            "localbook_id": "",
            "material_id": mid,
            "fetched_at": fetched_at,
            "is_bundle": is_bundle,
            "is_synthesis": is_synthesis,
            "bundle_chapters": meta.get("bundle_chapters") if is_bundle else None,
            "chapter": None if (is_bundle or is_synthesis) else {
                "material_id": mid,
                "chapter_index": int(book_meta.get("chapter_index") or 0),
                "chapter_title": str(book_meta.get("chapter_title") or ""),
                "distilled": bool(book_meta.get("distilled")),
                "original_chars": int(book_meta.get("original_chars") or len(raw_text)),
                "original_ref": original_ref,
                "title": title,
                "excerpt": excerpt,
                "starred": starred,
                "read": read,
            },
        }

    local_meta = meta.get("local_book")
    if isinstance(local_meta, dict):
        name = str(local_meta.get("title") or "").strip()
        if not name:
            return None
        author = str(local_meta.get("author") or "").strip()
        lb_id = str(local_meta.get("id") or payload.get("local_book_id") or "").strip()
        chapter_n = int(local_meta.get("chapter_n") or payload.get("chapter_n") or 0)
        excerpt = str(payload.get("excerpt") or "")[:300].strip()
        return {
            "book_key": f"{name}::{author}",
            "name": name,
            "author": author,
            "source_name": "本地书架",
            "source_kind": "local",
            "source_url": "",
            "book_url": "",
            "localbook_id": lb_id,
            "material_id": mid,
            "fetched_at": fetched_at,
            "is_bundle": False,
            "is_synthesis": False,
            "bundle_chapters": None,
            "chapter": {
                "material_id": mid,
                "chapter_index": chapter_n,
                "chapter_title": str(local_meta.get("chapter_title") or ""),
                "distilled": False,
                "original_chars": int(local_meta.get("chars") or payload.get("chars") or 0),
                "original_ref": "",
                "title": title,
                "excerpt": excerpt,
                "starred": starred,
                "read": read,
            },
        }

    return None


def _build_book_groups(root: Path | None = None) -> tuple[list[dict[str, Any]], int]:
    """扫描全部活跃素材，按 book_key 归并为书籍聚合组。"""
    groups: dict[str, dict[str, Any]] = {}
    total_book_materials = 0

    for row in list_materials():
        entry = _extract_book_entry(row)
        if entry is None:
            continue
        total_book_materials += 1
        key = entry["book_key"]
        g = groups.get(key)
        if g is None:
            g = {
                "book_key": key,
                "name": entry["name"],
                "author": entry["author"],
                "source_name": entry["source_name"],
                "source_kind": entry["source_kind"],
                "source_url": entry["source_url"],
                "book_url": entry["book_url"],
                "localbook_id": entry["localbook_id"],
                "chapter_count": 0,
                "distilled_count": 0,
                "bundle_id": "",
                "bundle_chapters_count": 0,
                "material_ids": [],
                "updated_at": entry["fetched_at"],
                "deconstruct_run_id": "",
                "_chapters": [],
                "_bundle_chapters": [],
                "_bundle_updated_at": "",
            }
            groups[key] = g
        else:
            if not g["source_name"] and entry["source_name"]:
                g["source_name"] = entry["source_name"]
            if not g["source_url"] and entry["source_url"]:
                g["source_url"] = entry["source_url"]
            if not g["book_url"] and entry["book_url"]:
                g["book_url"] = entry["book_url"]
            if not g["localbook_id"] and entry["localbook_id"]:
                g["localbook_id"] = entry["localbook_id"]
            if entry["fetched_at"] > g["updated_at"]:
                g["updated_at"] = entry["fetched_at"]

        if entry["material_id"] and entry["material_id"] not in g["material_ids"]:
            g["material_ids"].append(entry["material_id"])

        if entry["is_bundle"]:
            b_chs = entry["bundle_chapters"] if isinstance(entry["bundle_chapters"], list) else []
            if (
                not g["bundle_id"]
                or entry["fetched_at"] >= g["_bundle_updated_at"]
                and len(b_chs) >= g["bundle_chapters_count"]
            ):
                g["bundle_id"] = entry["material_id"]
                g["bundle_chapters_count"] = len(b_chs)
                g["_bundle_chapters"] = b_chs
                g["_bundle_updated_at"] = entry["fetched_at"]
        elif entry["chapter"] is not None:
            g["_chapters"].append(entry["chapter"])
            if entry["chapter"]["distilled"]:
                g["distilled_count"] += 1

    runs = _scan_deconstruct_runs(root)
    result: list[dict[str, Any]] = []
    for g in groups.values():
        g["chapter_count"] = max(len(g["_chapters"]), g["bundle_chapters_count"])
        g["deconstruct_run_id"] = _match_deconstruct_run(
            runs,
            name=g["name"],
            localbook_id=g["localbook_id"],
            source_url=g["source_url"],
            book_url=g["book_url"],
        )
        result.append(g)

    result.sort(key=lambda item: (item["updated_at"], item["name"]), reverse=True)
    return result, total_book_materials


def _public_book_summary(g: dict[str, Any]) -> dict[str, Any]:
    return {
        "book_key": g["book_key"],
        "name": g["name"],
        "author": g["author"],
        "source_name": g["source_name"],
        "source_kind": g["source_kind"],
        "source_url": g["source_url"],
        "book_url": g["book_url"],
        "localbook_id": g["localbook_id"],
        "chapter_count": g["chapter_count"],
        "distilled_count": g["distilled_count"],
        "bundle_id": g["bundle_id"],
        "bundle_chapters_count": g["bundle_chapters_count"],
        "material_ids": list(g["material_ids"]),
        "updated_at": g["updated_at"],
        "deconstruct_run_id": g["deconstruct_run_id"],
    }


def _merged_chapters(g: dict[str, Any]) -> list[dict[str, Any]]:
    """合并分章素材与聚合包章节清单，按 chapter_index 升序返回。"""
    by_idx: dict[int, dict[str, Any]] = {}
    for ch in g["_chapters"]:
        by_idx[int(ch["chapter_index"])] = ch
    for bch in g["_bundle_chapters"]:
        if not isinstance(bch, dict):
            continue
        idx = int(bch.get("index") or 0)
        if idx in by_idx:
            continue
        ctitle = str(bch.get("title") or "")
        by_idx[idx] = {
            "material_id": g["bundle_id"],
            "chapter_index": idx,
            "chapter_title": ctitle,
            "distilled": False,
            "original_chars": int(bch.get("chars") or 0),
            "original_ref": str(bch.get("ref") or ""),
            "title": f"《{g['name']}》第 {idx} 章 {ctitle}".strip(),
            "excerpt": "",
            "starred": False,
            "read": False,
            "from_bundle": True,
        }
    return [by_idx[k] for k in sorted(by_idx)]


def get_material_book_chapters(
    book_key: str,
    *,
    page: int = 1,
    page_size: int = 50,
    root: Path | None = None,
) -> dict[str, Any]:
    """按 book_key 查询单书分页章节明细。"""
    p = max(1, int(page))
    ps = max(1, min(200, int(page_size)))
    groups, _ = _build_book_groups(root=root)
    target = next((g for g in groups if g["book_key"] == book_key), None)
    if target is None:
        target = next((g for g in groups if g["name"] == book_key), None)
    if target is None:
        return {
            "ok": True,
            "book": None,
            "chapters": [],
            "pagination": {"page": p, "page_size": ps, "total": 0, "pages": 0},
        }
    all_chapters = _merged_chapters(target)
    total = len(all_chapters)
    pages = math.ceil(total / ps) if total else 0
    start = (p - 1) * ps
    sliced = all_chapters[start : start + ps]
    return {
        "ok": True,
        "book": _public_book_summary(target),
        "chapters": sliced,
        "pagination": {"page": p, "page_size": ps, "total": total, "pages": pages},
    }


def list_material_books(
    *,
    q: str = "",
    book: str = "",
    page: int = 1,
    page_size: int = 50,
    root: Path | None = None,
) -> dict[str, Any]:
    """素材库整书聚合读面：无 book 返回书目列表，带 book 返回单书分页章节。"""
    book_key = (book or "").strip()
    if book_key:
        return get_material_book_chapters(book_key, page=page, page_size=page_size, root=root)
    groups, total_book_materials = _build_book_groups(root=root)
    needle = (q or "").strip().lower()
    if needle:
        groups = [
            g
            for g in groups
            if needle in g["name"].lower()
            or needle in g["author"].lower()
            or needle in g["source_name"].lower()
        ]
    books = [_public_book_summary(g) for g in groups]
    return {
        "ok": True,
        "total_books": len(books),
        "total_book_materials": total_book_materials,
        "books": books,
    }


__all__ = ["get_material_book_chapters", "list_material_books"]
