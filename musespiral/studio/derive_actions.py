"""Studio IP 衍生端点 · C5（Tier C 03 §0.4，契约 §3.31）。

  GET  /api/book/derive                 {slug} → 衍生物清单（按章：分镜状态 /
                                        关键帧进度 / 有声书进度 / stale）
  POST /api/book/storyboard/build        {confirm, slug, node_id} → job fiction_storyboard
  POST /api/book/storyboard/save         {confirm, slug, node_id, board} → 手工分镜表落盘
  POST /api/book/storyboard/render       {confirm?, dry_run?, slug, node_id, shot_ids?, max_calls?}
                                        → dry_run 出计划 / job fiction_keyframe
  POST /api/book/storyboard/approve      {confirm, slug, node_id, shot_id, action} → 确认/跳过/重抽
  POST /api/book/audiobook/speakers      {confirm, slug, node_id} → job fiction_speaker
  POST /api/book/audiobook/script/save   {confirm, slug, lines[]} → 人工指认写回
  POST /api/book/audiobook/cast          {confirm, slug, cast} → 保存角色音色表
  POST /api/book/audiobook/render        {confirm, slug, nodes?} → job fiction_audiobook

handler 全部薄壳：confirm 闸 / 形状校验 / 调 services/fiction / 包响应。
错误映射：*Error（StoryboardError / KeyframeError / SpeakerError / AudiobookError）
/ ValueError → 400 · BookNotFoundError → 404 · DeriveBusyError（同书已有衍生
job 在跑）→ 409（00 §3.5 状态口径）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from ..core.tree import ops
from ..infra.storage.tree_fs import SLUG_RE, BookFs
from ..services.book.store import BookNotFoundError, load_book, load_node
from ..services.fiction import (
    animatic_service,
    audiobook_service,
    derive_gate,
    keyframe_service,
    speaker_service,
    storyboard_service,
)
from .security import _HttpError, _require_confirm, _StudioContext

__all__ = ["ROUTES", "derive_payload", "derive_file_response"]

_GET_DERIVE = "/api/book/derive"
_GET_DERIVE_FILE = "/api/book/derive/file"

# 关键帧图片文件名安全：镜头 id 只允许字母/数字/下划线/连字符（SHOT-n000001-001 同款）。
_SHOT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _slug_of(data: dict[str, Any]) -> str:
    slug = data.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug.strip()):
        raise _HttpError(400, f"缺少合法字段 slug（^[a-z0-9][a-z0-9_-]{{0,63}}$）: {slug!r}")
    return slug.strip()


def _node_of(data: dict[str, Any]) -> str:
    node_id = data.get("node_id")
    if not isinstance(node_id, str) or not node_id.startswith("n") or not node_id[1:].isdigit():
        raise _HttpError(400, f"缺少合法字段 node_id（n + 6 位十进制）: {node_id!r}")
    return node_id


def _runner() -> Any:
    from .actions import _runner as studio_runner

    return studio_runner()


def _q(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key) or []
    value = values[-1].strip() if values else ""
    return value or None


# ---- GET 读面 ----


def derive_payload(ctx: _StudioContext, query: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/book/derive：衍生物清单（只读；按章列状态与进度 + 书级有声书面）。

    数据面（2026-12-05 F3 集成收口补，04 §十四偏离 #8/#9）：除既有按章摘要
    （storyboard.exists/shots/stale、keyframes 计数）外，逐章附整张分镜表
    （`storyboard.board`，逐镜含 media 状态/calls，绝对路径已脱敏为 preview/asset
    可用性布尔），并给书级 `audiobook`（cast 表 / script 逐行 / 章节进度 / 产物路径）。
    全部只增字段，既有字段逐字节保留，不新增路由。
    """
    slug = _slug_of({"slug": _q(query, "slug")})
    try:
        view = load_book(ctx.root, slug)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    nodes: list[dict[str, Any]] = []
    chapter_shas: dict[str, str] = {}
    for meta in ops.flatten(view.doc):
        if meta.kind != "chapter":
            continue
        try:
            sha = load_node(ctx.root, slug, meta.id).sha256
        except BookNotFoundError:
            sha = ""
        chapter_shas[meta.id] = sha
        nodes.append(_derive_node(ctx, slug, meta, sha))
    return {
        "ok": True,
        "slug": slug,
        "nodes": nodes,
        "audiobook": _audiobook_payload(ctx, slug, len(nodes)),
        "disclosure": audiobook_service.M4B_DISCLOSURE,
    }


def _board_view(board: Mapping[str, Any]) -> dict[str, Any]:
    """分镜表 → 前端可消费视图：逐镜脱敏 media（绝对 keyframe_path → preview 布尔）。"""
    view: dict[str, Any] = {k: v for k, v in board.items() if k != "shots"}
    shots: list[dict[str, Any]] = []
    for shot in board.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        row = dict(shot)
        media = dict(row.get("media") or {})
        preview_path = str(media.pop("keyframe_path", "") or "")
        media["preview"] = bool(preview_path)
        media["asset"] = str(media.get("status") or "") == "approved" and bool(media.get("asset_path"))
        row["media"] = media
        shots.append(row)
    view["shots"] = shots
    return view


def _derive_node(ctx: _StudioContext, slug: str, meta: Any, chapter_sha: str) -> dict[str, Any]:
    manifest = storyboard_service.load_manifest(ctx.root, slug, meta.id) or {}
    board = storyboard_service.load_storyboard(ctx.root, slug, meta.id)
    locked = getattr(meta, "status", "") == "locked"
    # 裁决 ③-1：衍生物只吃定稿章；章被重开（不再 locked）即 stale
    stale = bool(manifest) and (
        not locked
        or bool(manifest.get("stale"))
        or (bool(chapter_sha) and manifest.get("source_sha256") not in (None, "", chapter_sha))
    )
    keyframes = {"empty": 0, "pending_review": 0, "approved": 0, "skipped": 0, "failed": 0}
    if board:
        for shot in board.get("shots") or []:
            status = str((shot.get("media") or {}).get("status") or "empty")
            keyframes[status] = keyframes.get(status, 0) + 1
    return {
        "node_id": meta.id,
        "title": meta.title,
        "status": meta.status,
        "locked": locked,
        "derive": {
            "storyboard": {
                "exists": board is not None,
                "shots": len(board.get("shots") or []) if board else 0,
                "stale": stale,
                # F3：整张分镜表（逐镜含 media 状态/calls；绝对路径已脱敏）
                "board": _board_view(board) if board else None,
            },
            "keyframes": keyframes,
        },
    }


def _load_audiobook_manifest(root: str | Any, slug: str) -> dict[str, Any]:
    try:
        data = json.loads(
            BookFs(root, slug).read_text(f"{audiobook_service.AUDIOBOOK_DIR}/manifest.json")
        )
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _audiobook_payload(ctx: _StudioContext, slug: str, chapter_total: int) -> dict[str, Any]:
    """书级有声书面：cast 表 / script 逐行 / 章节进度 / 产物路径（F3 集成收口补）。"""
    cast_raw = speaker_service.load_cast(ctx.root, slug)
    cast_rows: list[dict[str, str]] = []
    if isinstance(cast_raw, Mapping):
        for cid, entry in cast_raw.items():
            if cid == "defaults" or not isinstance(entry, Mapping):
                continue
            cast_rows.append(
                {
                    "id": str(cid),
                    "voice": str(entry.get("voice") or ""),
                    "rate": str(entry.get("rate") or "+0%"),
                    "pitch": str(entry.get("pitch") or "+0Hz"),
                }
            )
    script_rows: list[dict[str, str]] = []
    for row in speaker_service.load_script(ctx.root, slug):
        if not isinstance(row, Mapping):
            continue
        script_rows.append(
            {
                "node": str(row.get("node") or ""),
                "line_id": str(row.get("line_id") or ""),
                "kind": str(row.get("kind") or ""),
                "text": str(row.get("text") or ""),
                "speaker": str(row.get("speaker") or ""),
                "speaker_source": str(row.get("speaker_source") or ""),
                "confidence": str(row.get("confidence") or ""),
            }
        )
    manifest = _load_audiobook_manifest(ctx.root, slug)
    manifest_nodes = manifest.get("nodes") if isinstance(manifest, Mapping) else {}
    done = sum(
        1
        for v in (manifest_nodes or {}).values()
        if isinstance(v, Mapping) and v.get("status") == "done"
    )
    return {
        "cast": cast_rows,
        "cast_defaults": cast_raw.get("defaults") if isinstance(cast_raw, Mapping) else None,
        "script": script_rows,
        "progress": {"chapters_done": done, "total": chapter_total},
        "output": str(manifest.get("output") or "") if isinstance(manifest, Mapping) else "",
    }


def derive_file_response(
    ctx: _StudioContext, query: dict[str, list[str]]
) -> tuple[int, str, bytes]:
    """GET /api/book/derive/file?slug=&node=&shot=&kind=preview|asset：关键帧图片字节流。

    F3（2026-12-05）：`kind=preview` 读预览区 `~/.musespiral/media_preview/keyframes/<node>/`
    （24h TTL 内），`kind=asset` 读已确认帧 `derive/<node>/assets/<shot>.png`。三道门沿既有
    纪律（参数形状 → 路径穿越防护 → 扩展名/魔数复核）；不发 immutable 缓存头（同 id 不复用）。
    """
    slug = _slug_of({"slug": _q(query, "slug")})
    node_id = _node_of({"node_id": _q(query, "node") or _q(query, "node_id")})
    shot = _q(query, "shot") or ""
    if not _SHOT_RE.fullmatch(shot):
        raise _HttpError(400, f"缺少合法参数 shot（字母/数字/下划线/连字符）: {shot!r}")
    kind = _q(query, "kind") or "preview"
    if kind not in ("preview", "asset"):
        raise _HttpError(400, f"kind 只能是 preview | asset: {kind!r}")
    fs = BookFs(ctx.root, slug)
    if kind == "preview":
        path = keyframe_service.preview_dir_for(node_id) / f"{shot}.png"
    else:
        path = fs.resolve(keyframe_service.assets_rel(node_id, shot))
    try:
        body = path.read_bytes()
    except OSError:
        raise _HttpError(404, "关键帧不存在或预览已过期（24 小时 GC）") from None
    if not body.startswith(_PNG_MAGIC):
        raise _HttpError(400, "不是 PNG 文件")
    return 200, "image/png", body


# ---- POST 写面 ----


def _action_storyboard_build(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/storyboard/build：LLM 拆镜（纯文本，零图像费用）→ job。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    try:
        out = storyboard_service.submit_storyboard(_runner(), ctx.root, {"slug": slug, "node_id": node_id})
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (storyboard_service.StoryboardError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_storyboard_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/storyboard/save：保存手工修改的分镜表（校验零 error）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    board = data.get("board")
    if not isinstance(board, dict):
        raise _HttpError(400, "缺少必填字段 board（分镜表对象）")
    try:
        out = storyboard_service.save_storyboard(ctx.root, slug, node_id, board)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (storyboard_service.StoryboardError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, **out}


def _action_storyboard_render(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/storyboard/render：dry_run 出计划 / 真跑 → job fiction_keyframe（计费）。"""
    slug = _slug_of(data)
    node_id = _node_of(data)
    shot_ids = data.get("shot_ids")
    if shot_ids is not None and not (
        isinstance(shot_ids, list) and all(isinstance(s, str) and s for s in shot_ids)
    ):
        raise _HttpError(400, "shot_ids 必须是非空镜头 id 数组（可省略=全部）")
    payload = {
        "slug": slug,
        "node_id": node_id,
        "shot_ids": shot_ids,
        "dry_run": bool(data.get("dry_run")),
        "confirm": bool(data.get("confirm")),
        "max_calls": data.get("max_calls"),
    }
    if payload["max_calls"] is None:
        payload.pop("max_calls")
    try:
        out = keyframe_service.submit_keyframe(_runner(), ctx.root, payload)
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (keyframe_service.KeyframeError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    if out.get("dry_run"):
        return {"ok": True, "dry_run": True, **{k: v for k, v in out.items() if k != "dry_run"}}
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_storyboard_approve(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/storyboard/approve：确认（拷入 assets）/ 跳过 / 重抽（+1 计数）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    shot_id = data.get("shot_id")
    if not isinstance(shot_id, str) or not shot_id:
        raise _HttpError(400, "缺少必填字段 shot_id")
    action = data.get("action", "approve")
    if action not in ("approve", "skip", "rescan"):
        raise _HttpError(400, f"未知动作: {action!r}（可选 approve / skip / rescan）")
    try:
        if action == "rescan":
            # 重抽：显式动作，单镜 job（+1 计数由 render 服务落盘）
            out = keyframe_service.submit_keyframe(
                _runner(), ctx.root,
                {"slug": slug, "node_id": node_id, "shot_ids": [shot_id], "confirm": True, "max_calls": 1},
            )
            return {"ok": True, "slug": slug, "node_id": node_id, "shot_id": shot_id, "job_id": out["job_id"]}
        out = keyframe_service.approve_keyframe(ctx.root, slug, node_id, shot_id, action)
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (keyframe_service.KeyframeError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "shot_id": shot_id, "status": out["status"]}


def _action_storyboard_animatic(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/storyboard/animatic：动态分镜预览（03 §2.4）。

    `dry_run` 出零费用计划；真跑须 `confirm` → job `fiction_animatic`。
    """
    slug = _slug_of(data)
    node_id = _node_of({"node_id": data.get("node_id") or data.get("node")})
    durations = data.get("durations")
    if durations is not None and not (
        isinstance(durations, Mapping)
        and all(
            isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
            for k, v in durations.items()
        )
    ):
        raise _HttpError(400, "durations 必须是 {shot_id: 正数秒} 的映射")
    with_voice = bool(data.get("with_voice", True))
    if data.get("dry_run"):
        try:
            plan = animatic_service.build_animatic_plan(
                ctx.root, slug, node_id, durations=durations, with_voice=with_voice
            )
        except BookNotFoundError as exc:
            raise _HttpError(404, str(exc)) from None
        except (animatic_service.AnimaticError, ValueError) as exc:
            raise _HttpError(400, str(exc)) from None
        return {"ok": True, "dry_run": True, **plan}
    _require_confirm(data)
    try:
        out = animatic_service.submit_animatic(
            _runner(), ctx.root,
            {"slug": slug, "node_id": node_id, "durations": durations, "with_voice": with_voice},
        )
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (animatic_service.AnimaticError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_audiobook_speakers(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/audiobook/speakers：台词归属（只送 unknown 与低置信行）→ job。"""
    _require_confirm(data)
    slug = _slug_of(data)
    node_id = _node_of(data)
    try:
        out = speaker_service.submit_speakers(_runner(), ctx.root, {"slug": slug, "node_id": node_id})
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (speaker_service.SpeakerError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "node_id": node_id, "job_id": out["job_id"]}


def _action_audiobook_script_save(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/audiobook/script/save：人工指认写回（speaker_source: human）。"""
    _require_confirm(data)
    slug = _slug_of(data)
    lines = data.get("lines")
    if not isinstance(lines, list) or not lines:
        raise _HttpError(400, "缺少必填字段 lines（非空指认数组）")
    try:
        out = speaker_service.save_lines(ctx.root, slug, lines)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (speaker_service.SpeakerError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_audiobook_cast(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/audiobook/cast：保存角色音色表。"""
    _require_confirm(data)
    slug = _slug_of(data)
    cast = data.get("cast")
    if not isinstance(cast, dict):
        raise _HttpError(400, "缺少必填字段 cast（音色表对象）")
    try:
        out = speaker_service.save_cast(ctx.root, slug, cast)
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (speaker_service.SpeakerError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, **out}


def _action_audiobook_render(ctx: _StudioContext, data: dict[str, Any]) -> dict[str, Any]:
    """POST /api/book/audiobook/render：按行合成 → 拼章 → 封装 M4B → job。"""
    _require_confirm(data)
    slug = _slug_of(data)
    nodes = data.get("nodes")
    if nodes is not None and not (isinstance(nodes, list) and all(isinstance(n, str) for n in nodes)):
        raise _HttpError(400, "nodes 必须是节点 id 数组（可省略=全部定稿章）")
    try:
        out = audiobook_service.submit_audiobook(_runner(), ctx.root, {"slug": slug, "nodes": nodes})
    except derive_gate.DeriveBusyError as exc:
        raise _HttpError(409, str(exc)) from None
    except BookNotFoundError as exc:
        raise _HttpError(404, str(exc)) from None
    except (audiobook_service.AudiobookError, ValueError) as exc:
        raise _HttpError(400, str(exc)) from None
    return {"ok": True, "slug": slug, "job_id": out["job_id"]}


# POST 动作注册片段（actions.py::_ACTION_ROUTES 合并）：C5 八条 + F3 animatic 一条
ROUTES: dict[str, Any] = {
    "/api/book/storyboard/build": _action_storyboard_build,
    "/api/book/storyboard/save": _action_storyboard_save,
    "/api/book/storyboard/render": _action_storyboard_render,
    "/api/book/storyboard/approve": _action_storyboard_approve,
    "/api/book/storyboard/animatic": _action_storyboard_animatic,
    "/api/book/audiobook/speakers": _action_audiobook_speakers,
    "/api/book/audiobook/script/save": _action_audiobook_script_save,
    "/api/book/audiobook/cast": _action_audiobook_cast,
    "/api/book/audiobook/render": _action_audiobook_render,
}
