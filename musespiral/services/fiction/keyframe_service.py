"""关键帧生成：dry_run 计划 → 作者确认 → 逐镜计费调用 → 待审 → 确认即拷贝。

Tier C C5，job `fiction_keyframe`（TierC-03 §2.2/§2.3）。**裁决 ③-2 先出表后
花钱**：`dry_run` 只回计划（零费用），真跑须 `confirm` + `max_calls`（默认 12，
单次请求硬上限 40）；计划调用数 > `max_calls` → 400 并附计划。**裁决 ③-3 单
参考图**：逐镜 `edit_image(prompt=编译首帧提示词, image=参考图)`，恰 1 次计费调用；
参考图按 §2.3 规则表确定性选取（`core/fiction/drama_board.pick_reference`）。
**缺资产的镜列为「缺资产」，不生成不降级硬出**。**重抽是显式动作**：每次 +1
计数，**无任何自动重试**（桩返回失败 → 镜标 `failed`，调用数仍为 1）。

裁决 ③-1 & Q2：job 开始与每次落盘前校验章仍 `locked` 且 `source_sha256` 未变，
否则中止并标 `stale`。**确认即拷贝**：没有人工确认的关键帧不进动态分镜预览、
不进导出——`approve` 把预览文件拷进 `derive/<node>/assets/<shot_id>.png`。
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ...core.fiction.drama_board import (
    Board,
    Shot,
    board_from_data,
    compile_keyframe_prompt,
    pick_reference,
)
from ...infra.events import default_bus
from ...infra.storage.tree_fs import BookFs
from ...jobs.runner import JobFailure
from ..book.store import load_book, load_node
from . import derive_gate, storyboard_service

__all__ = [
    "JOB_KIND",
    "DEFAULT_MAX_CALLS",
    "HARD_MAX_CALLS",
    "KeyframeError",
    "approve_keyframe",
    "assets_rel",
    "build_plan",
    "preview_dir_for",
    "render_keyframes_now",
    "submit_keyframe",
]

JOB_KIND = "fiction_keyframe"
DERIVE_DIR = "derive"
DEFAULT_MAX_CALLS = 12  # 单次请求默认上限（TierC-03 §2.2，裁决 #1）
HARD_MAX_CALLS = 40  # 单次请求硬上限


class KeyframeError(ValueError):
    """关键帧请求不合法（表现层 400；超计费闸附计划）。"""


# ---- 路径 ----


def preview_dir_for(node_id: str) -> Path:
    """关键帧预览目录 `~/.musespiral/media_preview/keyframes/<node_id>/`。

    复用既有预览区根（`services/media_gen_service.preview_dir()`）的子目录——该
    目录不在 media_gen 顺带 GC 的遍历面（只遍历顶层文件），关键帧在其确认前
    可一直在；确认后拷入 `assets/` 成为存储。
    """
    from ..media_gen_service import preview_dir

    d = preview_dir() / "keyframes" / node_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def assets_rel(node_id: str, shot_id: str) -> str:
    return f"{DERIVE_DIR}/{node_id}/assets/{shot_id}.png"


def _assets_path(root: str | Any, slug: str, node_id: str, shot_id: str) -> Path:
    return BookFs(root, slug).resolve(assets_rel(node_id, shot_id))


# ---- 载入分镜表 ----


def _load_board(root: str | Any, slug: str, node_id: str) -> Board:
    data = storyboard_service.load_storyboard(root, slug, node_id)
    if data is None:
        raise KeyframeError("本章还没有分镜表（先拆镜或保存手工分镜）")
    return board_from_data(data)


def _select_shots(board: Board, shot_ids: Sequence[str] | None) -> list[Shot]:
    if not shot_ids:
        return list(board.shots)
    wanted = set(shot_ids)
    found = [s for s in board.shots if s.id in wanted]
    missing = wanted - {s.id for s in found}
    if missing:
        raise KeyframeError(f"分镜表里没有这些镜头: {sorted(missing)}")
    return found


# ---- 参考图解析（可注入，测试用固定 PNG 桩）----


def default_asset_resolver(material_id: str) -> bytes | None:
    """素材 id → 图片字节（缺素材返回 None）。缺省实现走素材库 + media_store。"""
    if not material_id:
        return None
    from ... import config
    from ..materials import crud

    row = crud.get_material(material_id)
    if not row:
        return None
    rel = str(row.get("file") or row.get("local_path") or "")
    if not rel:
        return None
    path = config.home_dir() / rel
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def _material_for_ref(board: Board, shot: Shot, ref_kind: str) -> str:
    """确定性取参考图素材 id（按 ref.kind + 镜别规则表）。"""
    if ref_kind in ("face", "sheet"):
        lead = _lead_entity(shot)
        for char in board.characters:
            if char.id == lead:
                for r in char.sheet_refs:
                    if str(r.get("kind") or "") == ref_kind:
                        return str(r.get("material_id") or "")
    if ref_kind in ("location_view", "master_plate"):
        loc = _location_of(board, shot.scene)
        if loc is not None:
            want = "angle" if ref_kind == "location_view" else "master"
            for r in loc.views:
                if str(r.get("kind") or "") == want:
                    return str(r.get("material_id") or "")
    return ""


def _lead_entity(shot: Shot) -> str:
    order = {"左": 0, "中": 1, "右": 2}
    if not shot.cast:
        return ""
    ordered = sorted(shot.cast, key=lambda m: (order.get(m.position, 1), m.id))
    return ordered[0].id


def _location_of(board: Board, scene: str) -> Any:
    for loc in board.locations:
        if loc.id == scene:
            return loc
    return None


def _prev_shot_of(board: Board, shot_id: str) -> Shot | None:
    prev: Shot | None = None
    for s in board.shots:
        if s.id == shot_id:
            return prev
        prev = s
    return None


def _resolve_ref_bytes(
    root: str | Any,
    slug: str,
    node_id: str,
    board: Board,
    shot: Shot,
    asset_resolver: Callable[[str], bytes | None],
) -> tuple[bytes | None, str, str]:
    """按 pick_reference 决策取参考图字节。

    返回 `(bytes|None, ref_kind, source)`；bytes=None 表示缺资产（REF_PREV 指
    上一镜已确认首帧，读取 derive assets）。
    """
    prev_shot = _prev_shot_of(board, shot.id)
    prev_approved = bool(prev_shot is not None and _media_status(prev_shot) == "approved")
    decision = pick_reference(board, shot, prev_shot=prev_shot, prev_approved=prev_approved)
    ref = decision.ref
    if ref.kind == "prev_frame":
        path = _assets_path(root, slug, node_id, ref.entity)
        try:
            return (path.read_bytes() if path.is_file() else None), ref.kind, str(path)
        except OSError:
            return None, ref.kind, str(path)
    mid = _material_for_ref(board, shot, ref.kind)
    if not mid:
        return None, ref.kind, ""
    return asset_resolver(mid), ref.kind, mid


def _media_status(shot: Shot) -> str:
    return str((shot.media or {}).get("status") or "empty")


# ---- dry_run 计划 ----


def build_plan(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    shot_ids: Sequence[str] | None = None,
    asset_resolver: Callable[[str], bytes | None] | None = None,
) -> dict[str, Any]:
    """零费用计划（TierC-03 §2.2）：`{shots, calls, refs, missing_assets}`。

    逐镜确定性定参考图并解析其存在性；缺资产的镜列进 `missing_assets`，
    不计入 `calls`（不生成不降级硬出）。
    """
    board = _load_board(root, slug, node_id)
    resolver = asset_resolver or default_asset_resolver
    shots = _select_shots(board, shot_ids)
    refs: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    calls = 0
    for shot in shots:
        data, ref_kind, source = _resolve_ref_bytes(root, slug, node_id, board, shot, resolver)
        row = {
            "shot_id": shot.id,
            "shot_size": shot.shot_size,
            "ref_kind": ref_kind,
            "ref_source": source,
            "asset_present": data is not None,
        }
        refs.append(row)
        if data is None:
            missing.append({"shot_id": shot.id, "ref_kind": ref_kind, "reason": "MISSING_ASSET"})
        else:
            calls += 1
    return {
        "slug": slug,
        "node_id": node_id,
        "shots": len(shots),
        "calls": calls,
        "refs": refs,
        "missing_assets": missing,
    }


# ---- 渲染（job body）----


def render_keyframes_now(
    root: str | Any,
    slug: str,
    node_id: str,
    shot_ids: Sequence[str] | None = None,
    *,
    image_fn: Callable[..., Mapping[str, Any]] | None = None,
    asset_resolver: Callable[[str], bytes | None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """逐镜生成关键帧 → 预览区（job body / 测试直调）。

    每镜计费调用恰 1 次（失败不重试）；每次调用前 `media.calls` +1（计费如实）；
    产物落预览目录，`media.status=pending_review`，落盘后发
    `fiction.keyframe_ready`。开始与每镜落盘前校验章仍 locked 且 sha 未变。
    """
    src_sha = _locked_source(root, slug, node_id)
    board = _load_board(root, slug, node_id)
    resolver = asset_resolver or default_asset_resolver
    fn = image_fn or _default_edit_image
    shots = _select_shots(board, shot_ids)
    results: list[dict[str, Any]] = []
    new_shots = list(board.shots)
    by_id = {s.id: i for i, s in enumerate(new_shots)}
    calls_total = 0
    for shot in shots:
        if is_cancelled is not None and is_cancelled():
            break
        _assert_fresh(root, slug, node_id, src_sha)
        data, ref_kind, source = _resolve_ref_bytes(root, slug, node_id, board, shot, resolver)
        if data is None:
            results.append({"shot_id": shot.id, "status": "skipped", "reason": "MISSING_ASSET"})
            continue
        media = dict(shot.media or {})
        media["calls"] = int(media.get("calls") or 0) + 1  # 先计数后调用（已计费）
        calls_total += 1
        prompt = compile_keyframe_prompt(board, shot)
        try:
            out = fn(prompt=prompt, image=data)
        except Exception as exc:  # noqa: BLE001 — 失败即失败，不重试
            media["status"] = "failed"
            media["error"] = str(exc)[:200]
            new_shots[by_id[shot.id]] = replace(shot, media=media)
            results.append({"shot_id": shot.id, "status": "failed", "calls": media["calls"]})
            _persist_board(root, slug, node_id, replace(board, shots=tuple(new_shots)))
            continue
        png = bytes(out.get("data") or b"")
        preview = preview_dir_for(node_id) / f"{shot.id}.png"
        preview.write_bytes(png)
        (preview_dir_for(node_id) / f"{shot.id}.json").write_text(
            json.dumps({"shot_id": shot.id, "prompt": prompt, "format": out.get("format")}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        media["status"] = "pending_review"
        media["keyframe_path"] = str(preview)
        media["version"] = int(media.get("version") or 0) + 1
        media.pop("error", None)
        new_shots[by_id[shot.id]] = replace(shot, media=media)
        _persist_board(root, slug, node_id, replace(board, shots=tuple(new_shots)))
        _publish("fiction.keyframe_ready", {"slug": slug, "node_id": node_id, "shot_id": shot.id})
        results.append({"shot_id": shot.id, "status": "pending_review", "calls": media["calls"]})
    return {
        "slug": slug,
        "node_id": node_id,
        "calls": calls_total,
        "shots": results,
    }


def _default_edit_image(**kwargs: Any) -> Mapping[str, Any]:
    from ...infra.media_gen import edit_image

    return edit_image(**kwargs)


# ---- 确认 / 重抽 / 跳过 ----


def approve_keyframe(
    root: str | Any,
    slug: str,
    node_id: str,
    shot_id: str,
    action: str,
) -> dict[str, Any]:
    """确认（approve）→ 拷入 assets；跳过（skip）→ 标 skipped；重抽（rescan）
    由调用方转 submit（本函数不发起图像调用）。"""
    if action not in ("approve", "skip", "rescan"):
        raise KeyframeError(f"未知动作: {action!r}（可选 approve / skip / rescan）")
    src_sha = _locked_source(root, slug, node_id)
    board = _load_board(root, slug, node_id)
    idx = next((i for i, s in enumerate(board.shots) if s.id == shot_id), None)
    if idx is None:
        raise KeyframeError(f"分镜表里没有该镜头: {shot_id}")
    shot = board.shots[idx]
    media = dict(shot.media or {})
    if action == "rescan":
        media["status"] = "empty"
        media["keyframe_path"] = ""
    elif action == "approve":
        preview = Path(str(media.get("keyframe_path") or ""))
        if not preview.is_file():
            raise KeyframeError("该镜还没有可确认的关键帧（先生成）")
        target = _assets_path(root, slug, node_id, shot_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        shutil.copyfile(preview, tmp)
        os.replace(tmp, target)
        media["status"] = "approved"
        media["asset_path"] = assets_rel(node_id, shot_id)
    else:  # skip
        media["status"] = "skipped"
    _assert_fresh(root, slug, node_id, src_sha)
    new_shots = list(board.shots)
    new_shots[idx] = replace(shot, media=media)
    _persist_board(root, slug, node_id, replace(board, shots=tuple(new_shots)))
    return {"ok": True, "slug": slug, "node_id": node_id, "shot_id": shot_id, "status": media["status"]}


# ---- 提交 ----


def submit_keyframe(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交关键帧 job → {job_id}；`dry_run` 时直接返回零费用计划。

    真跑闸：`confirm` 必需；`max_calls` 默认 12、硬顶 40；计划调用数 > `max_calls`
    → KeyframeError（表现层 400，附计划）。同书已有衍生 job 在跑 → 409。
    """
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    shot_ids = payload.get("shot_ids")
    if shot_ids is not None and not (
        isinstance(shot_ids, list) and all(isinstance(s, str) and s for s in shot_ids)
    ):
        raise KeyframeError("shot_ids 必须是非空镜头 id 数组（可省略=全部）")
    load_book(root, slug)  # 404
    load_node(root, slug, node_id)  # 404
    plan = build_plan(root, slug, node_id, shot_ids=shot_ids)
    if payload.get("dry_run"):
        return {"dry_run": True, **plan}
    if not payload.get("confirm"):
        raise KeyframeError("关键帧生成是计费调用，必须 confirm=true（先 dry_run 看计划）")
    max_calls = payload.get("max_calls", DEFAULT_MAX_CALLS)
    if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls <= 0:
        raise KeyframeError("max_calls 必须是正整数")
    if max_calls > HARD_MAX_CALLS:
        raise KeyframeError(f"max_calls 超过硬上限 {HARD_MAX_CALLS}")
    if plan["calls"] > max_calls:
        raise _over_budget(plan, max_calls)

    derive_gate.acquire(slug, JOB_KIND)  # 提交期占用（同书互斥 → 409）

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return render_keyframes_now(
                root,
                slug,
                node_id,
                shot_ids,
                is_cancelled=lambda: runner.is_cancelled(job_id),
            )
        finally:
            derive_gate.release(slug)

    try:
        job_id = runner.submit(
            JOB_KIND, {"slug": slug, "node_id": node_id, "shot_ids": shot_ids or []}, _run
        )
    except BaseException:
        derive_gate.release(slug)
        raise
    return {"job_id": job_id}


def _over_budget(plan: Mapping[str, Any], max_calls: int) -> KeyframeError:
    return KeyframeError(
        f"计划调用数 {plan['calls']} 超过 max_calls={max_calls}；计划："
        f"shots={plan['shots']} calls={plan['calls']} missing={len(plan['missing_assets'])}"
    )


# ---- 落盘与守卫 ----


def _locked_source(root: str | Any, slug: str, node_id: str) -> str:
    nv = load_node(root, slug, node_id)
    if nv.meta.kind != "chapter":
        raise KeyframeError("只有章节点可以生成关键帧")
    if nv.meta.status != "locked":
        raise KeyframeError(f"章状态为 {nv.meta.status}，衍生物只吃定稿章")
    return nv.sha256


def _assert_fresh(root: str | Any, slug: str, node_id: str, src_sha: str) -> None:
    nv = load_node(root, slug, node_id)
    if nv.meta.status != "locked" or nv.sha256 != src_sha:
        raise JobFailure(
            "章在生成过程中被改动或重开——关键帧结果作废（不自动重生成）",
            result={"slug": slug, "node_id": node_id, "stale": True},
        )


def _persist_board(root: str | Any, slug: str, node_id: str, board: Board) -> None:
    """写回当前分镜表（storyboard.json），**保留 keyframe_prompt 派生字段**。"""
    from ...core.fiction.drama_board import board_to_data

    data = board_to_data(board)
    for shot in data["shots"]:
        orig = next((s for s in board.shots if s.id == shot["id"]), None)
        if orig is not None:
            shot["keyframe_prompt"] = compile_keyframe_prompt(board, orig)
    fs = BookFs(root, slug)
    fs.write_text_atomic(
        storyboard_service.storyboard_rel(node_id),
        json.dumps(data, ensure_ascii=False, indent=1) + "\n",
    )
    # manifest 标记时间
    man = storyboard_service.load_manifest(root, slug, node_id) or {}
    man["updated_at"] = datetime.now().isoformat(timespec="seconds")
    fs.write_text_atomic(
        storyboard_service.manifest_rel(node_id),
        json.dumps(man, ensure_ascii=False, indent=1) + "\n",
    )


def _publish(topic: str, payload: dict[str, Any]) -> None:
    try:
        default_bus().publish(topic, payload)
    except Exception:  # noqa: BLE001 — 观测面不阻断主事务
        pass
