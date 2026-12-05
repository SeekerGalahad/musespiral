"""动态分镜预览（animatic，Tier C C5/F3，TierC-03 §2.4）。

最小实现：按序拼**已确认**关键帧 → Pillow 烧字幕帧（**不用 ffmpeg 滤镜**，
03 §2.4 实测本机 ffmpeg 8.1 无 drawtext/subtitles）→ 时长按每镜 `duration_s`
（有命中行级缓存的台词音则用其实长回填）→ `infra/video_encode.py` 的
`write_concat_manifest` / `encode_video` 拼接封装 + ffprobe 验收（音画差 ≤0.2s）
→ 落 `derive/<node_id>/animatic/<ts>.mp4`，并导出 `storyboard.csv` /
`subtitles.srt` / `chapters.ffmeta`。

**零新合成**：音轨只叠**行级缓存命中**的台词音（03 §八 #6 默认配台词音）；
未命中即该镜静音并在计划里披露（`voice_cached:false`）——绝不触发 edge-tts。

裁决 ③-1：只吃已确认关键帧；含未确认帧的镜不进合成，在计划里列出。
"""
from __future__ import annotations

import csv
import io
import json
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from ...core.fiction.audiobook_plan import ChapterMark, line_cache_key, render_ffmetadata
from ...core.video.frame_burn import burn_subtitle_frame
from ...core.video.storyboard import render_srt
from ...infra.storage.tree_fs import BookFs
from ...infra.video_encode import (
    MissingToolError,
    concat_audio_with_gaps,
    encode_video,
    generate_silence_mp3,
)
from ...jobs.runner import JobFailure
from ..book.store import BookNotFoundError, load_book, load_node
from . import audiobook_service, derive_gate, keyframe_service, speaker_service, storyboard_service

__all__ = [
    "JOB_KIND",
    "AnimaticError",
    "build_animatic_plan",
    "render_animatic_now",
    "submit_animatic",
]

JOB_KIND = "fiction_animatic"
DERIVE_DIR = "derive"

# 画面规范尺寸（按 project.aspect_ratio；关键帧各异，统一缩放到此尺寸再烧字幕）。
_ASPECT_SIZES: Mapping[str, tuple[int, int]] = {"9:16": (720, 1280), "16:9": (1280, 720)}
_DEFAULT_ASPECT = "9:16"
_DEFAULT_FPS = 30


class AnimaticError(ValueError):
    """动态分镜请求不合法（表现层 400）。"""


# ---- 计划（dry_run，零费用） ----


def _load_board(root: str | Any, slug: str, node_id: str) -> dict[str, Any]:
    board = storyboard_service.load_storyboard(root, slug, node_id)
    if not board:
        raise AnimaticError("这一章还没有分镜表（先拆镜）")
    return board


def _dialogue_of(shot: Mapping[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for d in shot.get("dialogue") or []:
        if not isinstance(d, Mapping):
            continue
        text = str(d.get("text") or "").strip()
        if text:
            out.append({"speaker": str(d.get("speaker") or ""), "text": text})
    return out


def _cached_voice(
    root: str | Any, slug: str, lines: Sequence[Mapping[str, str]]
) -> tuple[list[Path], float]:
    """命中行级缓存的台词音（不触发任何合成）；返回 (缓存 mp3 路径列表, 总时长)。"""
    if not lines:
        return [], 0.0
    fs = BookFs(root, slug)
    cast = speaker_service.load_cast(root, slug)
    cache_dir = fs.resolve(f"{audiobook_service.AUDIOBOOK_DIR}/cache")
    paths: list[Path] = []
    total = 0.0
    for line in lines:
        params = audiobook_service._voice_for(cast, line["speaker"])  # noqa: SLF001
        key = line_cache_key(params["voice"], params["rate"], params["pitch"], params["volume"], line["text"])
        mp3 = cache_dir / f"{key[5:]}.mp3"
        meta = cache_dir / f"{key[5:]}.json"
        if not mp3.is_file():
            return [], 0.0
        try:
            dur = float(json.loads(meta.read_text(encoding="utf-8")).get("duration_s") or 0.0)
        except (FileNotFoundError, json.JSONDecodeError, TypeError, ValueError):
            dur = 0.0
        if dur <= 0:
            return [], 0.0
        paths.append(mp3)
        total += dur
    return paths, round(total, 3)


def build_animatic_plan(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    durations: Mapping[str, float] | None = None,
    with_voice: bool = True,
) -> dict[str, Any]:
    """零费用计划（03 §2.4）：只收已确认帧、按 board 镜序。"""
    board = _load_board(root, slug, node_id)
    fs = BookFs(root, slug)
    override = dict(durations or {})
    shots: list[dict[str, Any]] = []
    unconfirmed: list[dict[str, str]] = []
    missing_frames: list[dict[str, str]] = []
    est = 0.0
    for shot in board.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        sid = str(shot.get("id") or "")
        media = shot.get("media") if isinstance(shot.get("media"), Mapping) else {}
        status = str(media.get("status") or "empty")
        if status != "approved":
            unconfirmed.append({"shot_id": sid, "status": status})
            continue
        asset = fs.resolve(keyframe_service.assets_rel(node_id, sid))
        if not asset.is_file():
            missing_frames.append({"shot_id": sid, "reason": "MISSING_FRAME"})
            continue
        lines = _dialogue_of(shot)
        voice_paths, voice_dur = _cached_voice(root, slug, lines) if with_voice else ([], 0.0)
        base_dur = float(override.get(sid, shot.get("duration_s") or 2.0)) or 2.0
        dur = round(voice_dur, 3) if voice_dur > 0 else base_dur
        est += dur
        shots.append(
            {
                "shot_id": sid,
                "duration_s": dur,
                "has_line": bool(lines),
                "voice_cached": bool(voice_paths),
            }
        )
    return {
        "slug": slug,
        "node_id": node_id,
        "shots": shots,
        "calls": 0,
        "est_seconds": round(est, 3),
        "missing_frames": missing_frames,
        "unconfirmed": unconfirmed,
        "with_voice": bool(with_voice),
    }


# ---- 渲染（job body） ----


def _aspect_size(board: Mapping[str, Any]) -> tuple[int, int]:
    project = board.get("project") if isinstance(board.get("project"), Mapping) else {}
    ratio = str(project.get("aspect_ratio") or _DEFAULT_ASPECT)
    return _ASPECT_SIZES.get(ratio, _ASPECT_SIZES[_DEFAULT_ASPECT])


def render_animatic_now(
    root: str | Any,
    slug: str,
    node_id: str,
    *,
    durations: Mapping[str, float] | None = None,
    with_voice: bool = True,
    fps: int = _DEFAULT_FPS,
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """按序拼已确认帧 + 字幕 +（可选）缓存台词音 → MP4（job body / 测试直调）。"""
    board = _load_board(root, slug, node_id)
    nv = load_node(root, slug, node_id)
    if nv.meta.status != "locked":
        raise AnimaticError(f"章状态为 {nv.meta.status}，衍生物只吃定稿章")
    plan = build_animatic_plan(root, slug, node_id, durations=durations, with_voice=with_voice)
    if not plan["shots"]:
        raise AnimaticError("没有可合成的已确认关键帧（先逐镜确认；未确认的镜会被排除）")

    fs = BookFs(root, slug)
    size = _aspect_size(board)
    animatic_dir = fs.resolve(f"{DERIVE_DIR}/{node_id}/animatic")
    animatic_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

    shot_by_id = {str(s.get("id") or ""): s for s in board.get("shots") or [] if isinstance(s, Mapping)}
    frame_entries: list[tuple[Path, float]] = []
    audio_items: list[tuple[Path, float]] = []
    cues: list[dict[str, Any]] = []
    offset = 0.0
    silent = 0
    with tempfile.TemporaryDirectory(prefix=".animatic-", dir=animatic_dir) as tmp:
        tmp_dir = Path(tmp)
        for i, row in enumerate(plan["shots"]):
            if is_cancelled is not None and is_cancelled():
                raise JobFailure("动态分镜合成已取消", result={"slug": slug, "cancelled": True})
            sid = row["shot_id"]
            dur = float(row["duration_s"])
            shot = shot_by_id.get(sid, {})
            lines = _dialogue_of(shot)
            subtitle = " ".join(ln["text"] for ln in lines)
            asset = fs.resolve(keyframe_service.assets_rel(node_id, sid))
            with Image.open(asset) as raw:
                base = raw.convert("RGB").resize(size)
            frame = burn_subtitle_frame(base, subtitle, progress=(i + 1) / max(1, len(plan["shots"])))
            frame_path = tmp_dir / f"frame{i:04d}.png"
            frame.convert("RGB").save(frame_path, format="PNG")
            frame_entries.append((frame_path, dur))
            if subtitle:
                cues.append({"start_s": offset, "end_s": offset + dur, "text": subtitle})
            offset += dur
            # 音轨：命中缓存台词音则用之（实长已回填 dur）；否则该镜静音
            voice_paths, _voice_dur = _cached_voice(root, slug, lines) if with_voice else ([], 0.0)
            if voice_paths:
                audio_items.extend((p, 0.0) for p in voice_paths)
            else:
                silent += 1
                sil = tmp_dir / f"sil{i:04d}.mp3"
                generate_silence_mp3(dur, sil)
                audio_items.append((sil, 0.0))
        audio_out = tmp_dir / "track.mp3"
        concat_audio_with_gaps(audio_items, audio_out)
        out_mp4 = animatic_dir / f"{stamp}.mp4"
        try:
            probe = encode_video(frame_entries, audio_out, out_mp4, fps=fps)
        except MissingToolError as exc:
            raise JobFailure(
                f"缺 ffmpeg，无法合成动态分镜: {exc}",
                result={"slug": slug, "error_code": "MISSING_TOOL", "hint": "安装 ffmpeg 后可继续"},
            ) from None
        duration_s = float(probe.get("duration_s") or offset)

    # 导出（03 §2.4 末条）；storyboard.json 已在 derive/<node>/ 下，原样复用
    csv_rel = f"{DERIVE_DIR}/{node_id}/storyboard.csv"
    srt_rel = f"{DERIVE_DIR}/{node_id}/subtitles.srt"
    ffmeta_rel = f"{DERIVE_DIR}/{node_id}/animatic/chapters.ffmeta"
    fs.write_text_atomic(csv_rel, _render_csv(board))
    fs.write_text_atomic(srt_rel, render_srt(cues))
    fs.write_text_atomic(
        ffmeta_rel,
        render_ffmetadata(
            [ChapterMark(title=nv.meta.title or node_id, start_ms=0, end_ms=int(round(duration_s * 1000)))],
            title=nv.meta.title or node_id,
        ),
    )
    return {
        "slug": slug,
        "node_id": node_id,
        "output": f"{DERIVE_DIR}/{node_id}/animatic/{out_mp4.name}",
        "shots": len(plan["shots"]),
        "duration_s": round(duration_s, 3),
        "voice_shots": len(plan["shots"]) - silent,
        "silent_shots": silent,
        "unconfirmed": [u["shot_id"] for u in plan["unconfirmed"]],
        "exports": {"storyboard_csv": csv_rel, "subtitles_srt": srt_rel, "chapters_ffmeta": ffmeta_rel},
    }


def _render_csv(board: Mapping[str, Any]) -> str:
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["shot_id", "shot_size", "scene", "cast", "action", "dialogue"])
    for shot in board.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        cast = ",".join(str(m.get("id") or "") for m in shot.get("cast") or [] if isinstance(m, Mapping))
        dialogue = " / ".join(ln["text"] for ln in _dialogue_of(shot))
        writer.writerow(
            [
                str(shot.get("id") or ""),
                str(shot.get("shot_size") or ""),
                str(shot.get("scene") or ""),
                cast,
                str(shot.get("action") or shot.get("start") or ""),
                dialogue,
            ]
        )
    return buf.getvalue()


# ---- 提交 ----


def submit_animatic(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交动态分镜 job（kind=fiction_animatic）→ {job_id}。"""
    slug = str(payload.get("slug") or "").strip()
    node_id = str(payload.get("node_id") or "").strip()
    durations = payload.get("durations")
    with_voice = bool(payload.get("with_voice", True))
    view = load_book(root, slug)  # BookNotFoundError 直接上抛
    from ...core.tree import ops

    meta = ops.find(view.doc, node_id)
    if meta is None:
        raise BookNotFoundError(f"节点不存在: {node_id}")
    if meta.kind != "chapter":
        raise AnimaticError("只有章节点可以合成动态分镜")
    if meta.status != "locked":
        raise AnimaticError(f"章状态为 {meta.status}，衍生物只吃定稿章（先定稿）")
    derive_gate.acquire(slug, JOB_KIND)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return render_animatic_now(
                root, slug, node_id,
                durations=durations,
                with_voice=with_voice,
                is_cancelled=lambda: runner.is_cancelled(job_id),
            )
        finally:
            derive_gate.release(slug)

    try:
        job_id = runner.submit(
            JOB_KIND,
            {"slug": slug, "node_id": node_id, "with_voice": with_voice},
            _run,
        )
    except BaseException:
        derive_gate.release(slug)
        raise
    return {"job_id": job_id}
