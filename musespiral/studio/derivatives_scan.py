"""文章级五载体多模态衍生品矩阵扫描（Phase 5B · Slice B1 / HR-02）。

只读零写面：为 `GET /api/articles` 每篇文章附加 `derivatives` 字段，汇总 5 种
衍生载体的存在性与新鲜度状态（`none` / `synced` / `stale`）：
  - `essay`   ：`<stem>.essay.html`（通过 `<meta name="ms-source-sha256">` 比对）
  - `xhs`     ：`<stem>.xhs_deck/deck.json` + `slides/*.png`
  - `podcast` ：`<stem>.podcast/podcast.mp3` + `script.json`
  - `video`   ：`<stem>.video/<stem>.mp4` + `storyboard.json`
  - `pack`    ：`<stem>.<platform>.pack/payload.md`（按 mtime 与文章对比）

性能约束：单篇 O(1) 轻量 stat / 局部读取（HTML 仅读前 4 KiB），不触网、不解码媒体。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.content.parser import article_body_sha256, parse_article
from ..services.publish.pack_service import PACK_PLATFORM_CODES

_ESSAY_META_RE = re.compile(
    r'<meta\s+name=["\']ms-source-sha256["\']\s+content=["\']([0-9a-fA-F]{8,64})["\']',
    re.IGNORECASE,
)


def _iso_mtime(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return ""


def _rel_str(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _status_by_sha_or_mtime(
    *,
    artifact_sha: str,
    current_sha: str,
    artifact_path: Path,
    article_mtime: float,
) -> str:
    """优先按内容指纹判定；历史产物无指纹时退化为 mtime 对比（避免老资产全亮误报）。"""
    if artifact_sha and current_sha:
        return "synced" if artifact_sha == current_sha else "stale"
    try:
        return "stale" if article_mtime > artifact_path.stat().st_mtime + 1.0 else "synced"
    except OSError:
        return "synced"


def _scan_essay(root: Path, article_path: Path, current_sha: str, art_mtime: float) -> dict[str, Any]:
    essay_path = article_path.with_suffix(".essay.html")
    if not essay_path.is_file():
        return {"status": "none"}
    sha = ""
    try:
        with essay_path.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(4096)
        m = _ESSAY_META_RE.search(head)
        if m:
            sha = m.group(1).lower()
    except OSError:
        pass
    status = _status_by_sha_or_mtime(
        artifact_sha=sha,
        current_sha=current_sha,
        artifact_path=essay_path,
        article_mtime=art_mtime,
    )
    return {
        "status": status,
        "rel": _rel_str(root, essay_path),
        "updated_at": _iso_mtime(essay_path),
    }


def _scan_xhs(root: Path, article_path: Path, current_sha: str, art_mtime: float) -> dict[str, Any]:
    deck_dir = article_path.parent / f"{article_path.stem}.xhs_deck"
    deck_json = deck_dir / "deck.json"
    slides_dir = deck_dir / "slides"
    if not deck_json.is_file():
        return {"status": "none"}
    meta = _read_json_safe(deck_json)
    slides_n = len(list(slides_dir.glob("*.png"))) if slides_dir.is_dir() else 0
    if slides_n == 0:
        slides_raw = meta.get("slides")
        slides_n = len(slides_raw) if isinstance(slides_raw, list) else 0
    sha = str(meta.get("source_sha256") or "").strip().lower()
    status = _status_by_sha_or_mtime(
        artifact_sha=sha,
        current_sha=current_sha,
        artifact_path=deck_json,
        article_mtime=art_mtime,
    )
    return {
        "status": status,
        "slides_n": slides_n,
        "rel": _rel_str(root, deck_dir),
        "updated_at": _iso_mtime(deck_json),
    }


def _scan_podcast(root: Path, article_path: Path, current_sha: str, art_mtime: float) -> dict[str, Any]:
    pod_dir = article_path.parent / f"{article_path.stem}.podcast"
    mp3_path = pod_dir / "podcast.mp3"
    script_path = pod_dir / "script.json"
    if not mp3_path.is_file() and not script_path.is_file():
        return {"status": "none"}
    meta = _read_json_safe(script_path)
    sha = str(meta.get("source_sha256") or "").strip().lower()
    ref_file = mp3_path if mp3_path.is_file() else script_path
    status = _status_by_sha_or_mtime(
        artifact_sha=sha,
        current_sha=current_sha,
        artifact_path=ref_file,
        article_mtime=art_mtime,
    )
    return {
        "status": status,
        "has_audio": mp3_path.is_file(),
        "duration_s": float(meta.get("duration_s") or meta.get("estimated_duration_s") or 0.0),
        "rel": _rel_str(root, mp3_path if mp3_path.is_file() else script_path),
        "updated_at": _iso_mtime(ref_file),
    }


def _scan_video(root: Path, article_path: Path, current_sha: str, art_mtime: float) -> dict[str, Any]:
    vdir = article_path.parent / f"{article_path.stem}.video"
    mp4_path = vdir / f"{article_path.stem}.mp4"
    sb_path = vdir / "storyboard.json"
    if not mp4_path.is_file():
        return {"status": "none"}
    meta = _read_json_safe(sb_path)
    sha = str(meta.get("source_sha256") or "").strip().lower()
    status = _status_by_sha_or_mtime(
        artifact_sha=sha,
        current_sha=current_sha,
        artifact_path=mp4_path,
        article_mtime=art_mtime,
    )
    return {
        "status": status,
        "duration_s": float(meta.get("total_duration_s") or 0.0),
        "rel": _rel_str(root, mp4_path),
        "updated_at": _iso_mtime(mp4_path),
    }


def _scan_pack(root: Path, article_path: Path, art_mtime: float) -> dict[str, Any]:
    platforms: list[str] = []
    latest_mtime = 0.0
    latest_payload: Path | None = None
    any_stale = False
    for code in PACK_PLATFORM_CODES:
        payload = article_path.parent / f"{article_path.stem}.{code}.pack" / "payload.md"
        if payload.is_file():
            platforms.append(code)
            try:
                mt = payload.stat().st_mtime
                if mt > latest_mtime:
                    latest_mtime = mt
                    latest_payload = payload
                if art_mtime > mt + 1.0:
                    any_stale = True
            except OSError:
                pass
    if not platforms:
        return {"status": "none", "platforms": []}
    return {
        "status": "stale" if any_stale else "synced",
        "platforms": platforms,
        "updated_at": _iso_mtime(latest_payload) if latest_payload is not None else "",
    }


def scan_derivatives(
    root: Path,
    article_path: Path,
    *,
    body: str | None = None,
) -> dict[str, dict[str, Any]]:
    """扫描单篇文章的 5 载体衍生品存在性与过期状态。"""
    if body is None:
        try:
            body = parse_article(article_path).raw_body
        except Exception:
            body = ""
    current_sha = article_body_sha256(body)
    try:
        art_mtime = article_path.stat().st_mtime
    except OSError:
        art_mtime = 0.0
    return {
        "essay": _scan_essay(root, article_path, current_sha, art_mtime),
        "xhs": _scan_xhs(root, article_path, current_sha, art_mtime),
        "podcast": _scan_podcast(root, article_path, current_sha, art_mtime),
        "video": _scan_video(root, article_path, current_sha, art_mtime),
        "pack": _scan_pack(root, article_path, art_mtime),
    }


__all__ = ["scan_derivatives"]
