"""跨作品风格基因库与一致性资产锁服务（轨道 C1，L2 Service）。

原子持久化到 `~/.musespiral/style_dna.json`，无文件时只读返回内置暖纸默认基因
（零副作用读面）。支持：
  - list_style_dna / get_style_dna / save_style_dna / delete_style_dna
  - bind_style_dna（文章 frontmatter `style_dna_id` 或书稿 `book.json` `style_dna_id`）
  - resolve_style_dna_for_article / resolve_style_dna_for_book
  - apply_visual_lock_to_prompt（纯函数，拼装风格前缀/负向词/seed/参考资产与降级标记）
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from .. import config
from ..infra.storage.filesystem import atomic_write_bytes, backup_article
from ..jobs.store import now_iso as _now_iso

STYLE_DNA_FILENAME = "style_dna.json"
SCHEMA_VERSION = 1
MAX_DNA_ITEMS = 64
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
_SCOPES = frozenset({"global", "article", "book"})
_RENDERERS = frozenset({"html_motion", "playwright", "pillow"})
_TRANSITIONS = frozenset({"none", "fade", "crossfade"})
_LOCK = threading.Lock()

DEFAULT_DNA_ID = "dna_warm_paper_default"


class StyleDNAError(ValueError):
    """Style DNA 业务校验或不存在错误。"""


def style_dna_path(*, home_dir: Path | None = None) -> Path:
    base = Path(home_dir) if home_dir is not None else config.home_dir()
    return base / STYLE_DNA_FILENAME


def default_style_dna() -> dict[str, Any]:
    return {
        "id": DEFAULT_DNA_ID,
        "name": "暖纸极客专栏风",
        "scope": "global",
        "brand_kit_id": "default_warm_paper",
        "voice_persona": "",
        "visual_lock": {
            "style_prompt_prefix": "editorial warm paper illustration, clean ink linework, high clarity",
            "negative_prompt": "neon, cluttered text, watermark, blurry",
            "aspect_ratio_default": "3:4",
            "seed": None,
            "reference_asset_ids": [],
        },
        "video_defaults": {
            "renderer": "html_motion",
            "transition": "fade",
            "bgm_asset_id": "",
            "bgm_volume_db": -18.0,
        },
        "podcast_defaults": {
            "host_voice": "",
            "guest_voice": "",
            "rate": "+0%",
        },
        "builtin": True,
        "updated_at": "2026-12-20T00:00:00Z",
    }


def normalize_style_dna(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise StyleDNAError("Style DNA 必须是对象")
    dna_id = str(raw.get("id") or "").strip().lower()
    if not _ID_RE.match(dna_id):
        raise StyleDNAError(
            f"id 须为 2–48 位小写字母/数字/下划线/连字符，且以字母或数字开头: {dna_id!r}"
        )
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > 80:
        raise StyleDNAError("name 必须为 1–80 字非空字符串")

    scope = str(raw.get("scope") or "global").strip().lower()
    if scope not in _SCOPES:
        raise StyleDNAError(f"scope 必须为 global|article|book，收到: {scope!r}")

    brand_kit_id = str(raw.get("brand_kit_id") or "").strip().lower()
    voice_persona = str(raw.get("voice_persona") or "").strip()

    vlock_in = raw.get("visual_lock")
    if vlock_in is None:
        vlock_in = {}
    if not isinstance(vlock_in, dict):
        raise StyleDNAError("visual_lock 必须是对象")
    prefix = str(vlock_in.get("style_prompt_prefix") or "").strip()[:500]
    neg = str(vlock_in.get("negative_prompt") or "").strip()[:400]
    aspect = str(vlock_in.get("aspect_ratio_default") or "3:4").strip() or "3:4"
    seed_raw = vlock_in.get("seed")
    seed: int | None = None
    if seed_raw is not None and seed_raw != "":
        try:
            seed = int(seed_raw)
            if seed < 0:
                raise ValueError
        except (TypeError, ValueError):
            raise StyleDNAError("visual_lock.seed 必须为非负整数") from None
    refs_raw = vlock_in.get("reference_asset_ids") or []
    if not isinstance(refs_raw, list):
        raise StyleDNAError("visual_lock.reference_asset_ids 必须是字符串数组")
    refs = [str(r).strip() for r in refs_raw if str(r).strip()][:8]
    for r in refs:
        if ".." in r or "/" in r or "\\" in r:
            raise StyleDNAError(f"非法 reference_asset_id: {r!r}")

    vdef_in = raw.get("video_defaults")
    if vdef_in is None:
        vdef_in = {}
    if not isinstance(vdef_in, dict):
        raise StyleDNAError("video_defaults 必须是对象")
    renderer = str(vdef_in.get("renderer") or "html_motion").strip().lower()
    if renderer not in _RENDERERS:
        raise StyleDNAError(f"video_defaults.renderer 必须为 html_motion|playwright|pillow: {renderer!r}")
    transition = str(vdef_in.get("transition") or "fade").strip().lower()
    if transition not in _TRANSITIONS:
        raise StyleDNAError(f"video_defaults.transition 必须为 none|fade|crossfade: {transition!r}")
    bgm_asset_id = str(vdef_in.get("bgm_asset_id") or "").strip()
    if ".." in bgm_asset_id or "/" in bgm_asset_id or "\\" in bgm_asset_id:
        raise StyleDNAError(f"非法 bgm_asset_id: {bgm_asset_id!r}")
    try:
        bgm_vol = float(vdef_in.get("bgm_volume_db", -18.0))
    except (TypeError, ValueError):
        raise StyleDNAError("video_defaults.bgm_volume_db 必须是数字") from None
    bgm_vol = max(-40.0, min(0.0, bgm_vol))

    pdef_in = raw.get("podcast_defaults")
    if pdef_in is None:
        pdef_in = {}
    if not isinstance(pdef_in, dict):
        raise StyleDNAError("podcast_defaults 必须是对象")
    p_host = str(pdef_in.get("host_voice") or "").strip()[:80]
    p_guest = str(pdef_in.get("guest_voice") or "").strip()[:80]
    p_rate = str(pdef_in.get("rate") or "+0%").strip()[:16] or "+0%"

    return {
        "id": dna_id,
        "name": name,
        "scope": scope,
        "brand_kit_id": brand_kit_id,
        "voice_persona": voice_persona,
        "visual_lock": {
            "style_prompt_prefix": prefix,
            "negative_prompt": neg,
            "aspect_ratio_default": aspect,
            "seed": seed,
            "reference_asset_ids": refs,
        },
        "video_defaults": {
            "renderer": renderer,
            "transition": transition,
            "bgm_asset_id": bgm_asset_id,
            "bgm_volume_db": bgm_vol,
        },
        "podcast_defaults": {
            "host_voice": p_host,
            "guest_voice": p_guest,
            "rate": p_rate,
        },
        "builtin": bool(raw.get("builtin", dna_id == DEFAULT_DNA_ID)),
        "updated_at": str(raw.get("updated_at") or _now_iso()),
    }


def _load_raw(path: Path) -> tuple[list[dict[str, Any]], str]:
    default_item = default_style_dna()
    if not path.is_file():
        return [default_item], default_item["id"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [default_item], default_item["id"]
    raw_items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw_items, list) or not raw_items:
        return [default_item], default_item["id"]
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_items:
        try:
            norm = normalize_style_dna(row)
        except StyleDNAError:
            continue
        if norm["id"] in seen:
            continue
        seen.add(norm["id"])
        items.append(norm)
    if DEFAULT_DNA_ID not in seen:
        items.insert(0, default_item)
        seen.add(DEFAULT_DNA_ID)
    default_id = str(data.get("default_id") or "").strip().lower()
    if default_id not in seen:
        default_id = DEFAULT_DNA_ID
    return items, default_id


def _save_raw(path: Path, items: list[dict[str, Any]], default_id: str) -> None:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "default_id": default_id,
        "items": items,
    }
    raw_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, raw_bytes)


def list_style_dna(*, home_dir: Path | None = None) -> dict[str, Any]:
    path = style_dna_path(home_dir=home_dir)
    items, default_id = _load_raw(path)
    return {"ok": True, "default_id": default_id, "items": items, "total": len(items)}


def get_style_dna(dna_id: str | None = None, *, home_dir: Path | None = None) -> dict[str, Any] | None:
    path = style_dna_path(home_dir=home_dir)
    items, default_id = _load_raw(path)
    target = str(dna_id or "").strip().lower() or default_id
    for item in items:
        if item["id"] == target:
            return dict(item)
    return None


def save_style_dna(
    raw: dict[str, Any], *, set_default: bool = False, home_dir: Path | None = None
) -> dict[str, Any]:
    norm = normalize_style_dna({**raw, "updated_at": _now_iso()})
    path = style_dna_path(home_dir=home_dir)
    with _LOCK:
        items, default_id = _load_raw(path)
        idx = next((i for i, it in enumerate(items) if it["id"] == norm["id"]), None)
        if idx is None:
            if len(items) >= MAX_DNA_ITEMS:
                raise StyleDNAError(f"风格基因数量已达上限 ({MAX_DNA_ITEMS})")
            items.append(norm)
        else:
            norm["builtin"] = bool(items[idx].get("builtin"))
            items[idx] = norm
        if set_default:
            default_id = norm["id"]
        _save_raw(path, items, default_id)
    return {"ok": True, "item": norm, "default_id": default_id, "items": items}


def delete_style_dna(dna_id: str, *, home_dir: Path | None = None) -> dict[str, Any]:
    target = str(dna_id or "").strip().lower()
    if not target:
        raise StyleDNAError("缺少必填字段 id")
    path = style_dna_path(home_dir=home_dir)
    with _LOCK:
        items, default_id = _load_raw(path)
        found = next((it for it in items if it["id"] == target), None)
        if found is None:
            raise StyleDNAError(f"风格基因不存在: {dna_id}")
        if found.get("builtin") or target == DEFAULT_DNA_ID:
            raise StyleDNAError("内置默认风格基因受保护，不能删除")
        remaining = [it for it in items if it["id"] != target]
        if default_id == target:
            default_id = DEFAULT_DNA_ID
        _save_raw(path, remaining, default_id)
    return {"ok": True, "deleted": target, "default_id": default_id, "items": remaining}


def bind_style_dna(
    dna_id: str | None,
    *,
    article_path: Path | None = None,
    book_dir: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """将 Style DNA 绑定到文章 frontmatter (`style_dna_id`) 或书稿 `book.json`。

    传入空串或 None 时解绑；非空时校验目标 DNA 存在。
    """
    if article_path is None and book_dir is None:
        raise StyleDNAError("article 与 book_slug 至少提供一项")
    clean_id = str(dna_id or "").strip().lower()
    if clean_id:
        if get_style_dna(clean_id, home_dir=home_dir) is None:
            raise StyleDNAError(f"风格基因不存在: {dna_id}")

    bound: dict[str, Any] = {"ok": True, "style_dna_id": clean_id or None}

    if article_path is not None:
        import frontmatter

        art = Path(article_path)
        if not art.is_file():
            raise StyleDNAError(f"文章不存在: {art.name}")
        backup_article(art)
        post = frontmatter.loads(art.read_text(encoding="utf-8"))
        if clean_id:
            post.metadata["style_dna_id"] = clean_id
        else:
            post.metadata.pop("style_dna_id", None)
        raw_out = frontmatter.dumps(post, allow_unicode=True, sort_keys=False)
        atomic_write_bytes(art, (raw_out.rstrip("\n") + "\n").encode("utf-8"))
        bound["article"] = art.name

    if book_dir is not None:
        bdir = Path(book_dir)
        book_yaml = bdir / "book.yaml"
        book_json = bdir / "book.json"
        if book_yaml.is_file():
            import yaml

            try:
                meta = yaml.safe_load(book_yaml.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError) as exc:
                raise StyleDNAError(f"读取 book.yaml 失败: {exc}") from None
            if not isinstance(meta, dict):
                raise StyleDNAError(f"book.yaml 格式非法: {bdir.name}")
            if clean_id:
                meta["style_dna_id"] = clean_id
            else:
                meta.pop("style_dna_id", None)
            dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
            atomic_write_bytes(book_yaml, dumped.encode("utf-8"))
        elif book_json.is_file():
            try:
                meta = json.loads(book_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StyleDNAError(f"读取 book.json 失败: {exc}") from None
            if clean_id:
                meta["style_dna_id"] = clean_id
            else:
                meta.pop("style_dna_id", None)
            atomic_write_bytes(
                book_json,
                (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
        else:
            raise StyleDNAError(f"书稿元数据不存在: {bdir.name}")
        bound["book"] = bdir.name

    return bound


def resolve_style_dna_for_article(
    article_path: str | Path, *, home_dir: Path | None = None
) -> dict[str, Any] | None:
    """读取文章 frontmatter `style_dna_id` 并解析完整 Style DNA（无绑定返 None）。"""
    import frontmatter

    art = Path(article_path)
    if not art.is_file():
        return None
    try:
        post = frontmatter.loads(art.read_text(encoding="utf-8"))
    except Exception:
        return None
    dna_id = str(post.metadata.get("style_dna_id") or "").strip().lower()
    if not dna_id:
        return None
    return get_style_dna(dna_id, home_dir=home_dir)


def resolve_style_dna_for_book(
    book_dir: str | Path, *, home_dir: Path | None = None
) -> dict[str, Any] | None:
    """读取书稿 `book.yaml`（兼容 `book.json`）中的 `style_dna_id` 并解析完整 Style DNA（无绑定返 None）。"""
    bdir = Path(book_dir)
    byaml = bdir / "book.yaml"
    bjson = bdir / "book.json"
    meta: Any = None
    if byaml.is_file():
        import yaml

        try:
            meta = yaml.safe_load(byaml.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None
    elif bjson.is_file():
        try:
            meta = json.loads(bjson.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    else:
        return None
    if not isinstance(meta, dict):
        return None
    dna_id = str(meta.get("style_dna_id") or "").strip().lower()
    if not dna_id:
        return None
    return get_style_dna(dna_id, home_dir=home_dir)


def apply_visual_lock_to_prompt(
    prompt: str,
    dna: dict[str, Any] | None,
    *,
    supports_reference_images: bool = False,
) -> tuple[str, dict[str, Any]]:
    """纯函数：将 Style DNA 的 visual_lock 注入生图提示词并返回审计元数据。"""
    base = (prompt or "").strip()
    if not dna:
        return base, {}
    vlock = dna.get("visual_lock") or {}
    prefix = str(vlock.get("style_prompt_prefix") or "").strip()
    neg = str(vlock.get("negative_prompt") or "").strip()
    refs = list(vlock.get("reference_asset_ids") or [])
    seed = vlock.get("seed")

    parts: list[str] = []
    if prefix and prefix.lower() not in base.lower():
        parts.append(prefix)
    if base:
        parts.append(base)
    merged = ", ".join(parts)
    if neg and "avoid:" not in merged.lower():
        merged = f"{merged}. Avoid: {neg}"

    lock_mode = "reference_pass" if (refs and supports_reference_images) else "prompt_fallback"
    meta: dict[str, Any] = {
        "style_dna_id": dna.get("id", ""),
        "style_dna_name": dna.get("name", ""),
        "lock_mode": lock_mode,
        "negative_prompt": neg,
        "reference_asset_ids": refs,
    }
    if seed is not None:
        meta["seed"] = seed
    return merged, meta


__all__ = [
    "DEFAULT_DNA_ID",
    "MAX_DNA_ITEMS",
    "SCHEMA_VERSION",
    "STYLE_DNA_FILENAME",
    "StyleDNAError",
    "apply_visual_lock_to_prompt",
    "bind_style_dna",
    "default_style_dna",
    "delete_style_dna",
    "get_style_dna",
    "list_style_dna",
    "normalize_style_dna",
    "resolve_style_dna_for_article",
    "resolve_style_dna_for_book",
    "save_style_dna",
    "style_dna_path",
]
