"""B6-2 视频 FFmpeg 封装与 ffprobe 验收（L0 Infra 层，唯一视频 subprocess 出口）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.2.2

架构边界：
  - L0 Infrastructure（rank 0）：绝不 import 上层模块（core/services/studio/commands）；
  - 全部视频相关 `subprocess` 调用收口在本模块；
  - 兼容 launchd 无 `/opt/homebrew/bin` PATH 环境（与 `infra/media_store._bin` 同序探测）；
  - 优雅绕开本机 Homebrew `ffmpeg 8.1` 缺 `libass`/`drawtext`：使用 `concat` demuxer
    将 Pillow 已烙字幕的 PNG 帧序列与合并音轨封装为 H.264 (`libx264`/`yuv420p`) + AAC +
    `+faststart` MP4；
  - 原子落盘（`.tmp.mp4` → `os.replace`）+ `ffprobe` 音画时长差验收（`|v - a| <= 0.2s`）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

_DEFAULT_TIMEOUT_S = 600
_PROBE_TIMEOUT_S = 60
_DEFAULT_SYNC_TOLERANCE_S = 0.2
VIDEO_TRANSITIONS: tuple[str, ...] = ("none", "fade", "crossfade")


def normalize_transition(value: Any) -> str:
    raw = str(value or "none").strip().lower()
    if raw not in VIDEO_TRANSITIONS:
        raise ValueError(f"不支持的转场模式: {raw!r}（可选: {', '.join(VIDEO_TRANSITIONS)}）")
    return raw


class VideoEncodeError(RuntimeError):
    """FFmpeg/ffprobe 合成或校验失败（可读中文消息）。"""


class MissingToolError(VideoEncodeError):
    """缺外部可执行文件（ffmpeg / ffprobe）。`code=MISSING_TOOL`（TierC-03 §4.3）。

    沿 `doc-extract` 判例：缺工具是可读的**前置缺失**，不是编码失败——调用方
    据此给「安装 ffmpeg」指引，且不影响不依赖该工具的能力（如有声书行级合成
    与缓存）。
    """

    code = "MISSING_TOOL"


class VideoCancelledError(RuntimeError):
    """渲染任务被用户协作式取消。"""


def find_binary(name: str) -> str | None:
    """解析可执行文件（兼容 launchd 服务 PATH 缺 /opt/homebrew/bin）。"""
    found = shutil.which(name)
    if found:
        return found
    for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = f"{d}/{name}"
        if os.path.exists(cand):
            return cand
    return None


def _require_binary(name: str) -> str:
    path = find_binary(name)
    if not path:
        raise MissingToolError(f"未找到 {name} 可执行文件（请先安装 ffmpeg）")
    return path


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise VideoCancelledError("视频渲染已取消")


def _run_cmd(
    cmd: list[str],
    *,
    timeout: int = _DEFAULT_TIMEOUT_S,
    cancel_event: threading.Event | None = None,
) -> subprocess.CompletedProcess[str]:
    _check_cancel(cancel_event)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except OSError as exc:
        raise VideoEncodeError(f"无法启动外部命令 {cmd[0]}：{exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise VideoEncodeError(f"外部命令执行超时（>{timeout}s）：{cmd[0]}") from exc
    _check_cancel(cancel_event)
    return proc


def probe_media(path: str | Path) -> dict[str, Any]:
    """调用 ffprobe 解析媒体流格式与音画时长。"""
    ffprobe = _require_binary("ffprobe")
    target = Path(path)
    if not target.is_file():
        raise VideoEncodeError(f"待探测媒体文件不存在: {target}")
    proc = _run_cmd(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(target),
        ],
        timeout=_PROBE_TIMEOUT_S,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-300:]
        raise VideoEncodeError(f"ffprobe 探测失败: {err}")
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VideoEncodeError(f"ffprobe 输出非合法 JSON: {exc}") from exc

    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []

    def _to_float(val: Any) -> float | None:
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    container_dur = _to_float(fmt.get("duration"))
    video_dur: float | None = None
    audio_dur: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    width: int | None = None
    height: int | None = None

    for st in streams:
        ctype = st.get("codec_type")
        if ctype == "video" and video_codec is None:
            video_codec = str(st.get("codec_name") or "") or None
            video_dur = _to_float(st.get("duration"))
            if isinstance(st.get("width"), int):
                width = st["width"]
            if isinstance(st.get("height"), int):
                height = st["height"]
        elif ctype == "audio" and audio_codec is None:
            audio_codec = str(st.get("codec_name") or "") or None
            audio_dur = _to_float(st.get("duration"))

    # 部分容器流级 duration 缺省时回落容器 format.duration
    if video_codec and video_dur is None:
        video_dur = container_dur
    if audio_codec and audio_dur is None:
        audio_dur = container_dur

    return {
        "duration_s": round(container_dur, 3) if container_dur is not None else None,
        "video_duration_s": round(video_dur, 3) if video_dur is not None else None,
        "audio_duration_s": round(audio_dur, 3) if audio_dur is not None else None,
        "video_codec": video_codec,
        "audio_codec": audio_codec,
        "width": width,
        "height": height,
        "bytes": target.stat().st_size,
    }


def generate_silence_mp3(
    duration_s: float,
    out_path: str | Path,
    *,
    cancel_event: threading.Event | None = None,
) -> Path:
    """生成指定时长的静音 MP3（用于无口播代码卡与卡间 0.4s 静音间隔，原子落盘）。"""
    ffmpeg = _require_binary("ffmpeg")
    dur = max(0.05, float(duration_s))
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.mp3"
    try:
        proc = _run_cmd(
            [
                ffmpeg,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono",
                "-t",
                f"{dur:.3f}",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                str(tmp),
            ],
            cancel_event=cancel_event,
        )
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-300:]
            raise VideoEncodeError(f"生成静音 MP3 失败: {err}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def concat_audio_mp3(
    audio_paths: list[Path],
    out_path: str | Path,
    *,
    cancel_event: threading.Event | None = None,
) -> Path:
    """将多段 MP3（口播与静音间隔）按序合并为统一采样率的单一 MP3（原子落盘）。"""
    if not audio_paths:
        raise VideoEncodeError("音频合并列表为空")
    ffmpeg = _require_binary("ffmpeg")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.mp3"
    try:
        cmd: list[str] = [ffmpeg, "-y"]
        for p in audio_paths:
            cmd.extend(["-i", str(p)])
        n = len(audio_paths)
        inputs_spec = "".join(f"[{i}:a]" for i in range(n))
        cmd.extend(
            [
                "-filter_complex",
                f"{inputs_spec}concat=n={n}:v=0:a=1[aout]",
                "-map",
                "[aout]",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "96k",
                str(tmp),
            ]
        )
        proc = _run_cmd(cmd, cancel_event=cancel_event)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-300:]
            raise VideoEncodeError(f"合并音轨失败: {err}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def _escape_concat_path(path: Path) -> str:
    """FFmpeg concat demuxer 单引号路径转义。"""
    return str(path.resolve()).replace("'", "'\\''")


def write_concat_manifest(
    frame_entries: list[tuple[Path, float]],
    manifest_path: Path,
) -> Path:
    """写出 FFmpeg concat demuxer 清单（配合 `-vf fps=<fps>` 精确控制总时长）。"""
    if not frame_entries:
        raise VideoEncodeError("视频帧序列为空")
    normalized = list(frame_entries)
    if len(normalized) == 1:
        # 单帧时拆为两半，确保 FFmpeg 8.1 concat demuxer + fps 滤镜精确保持完整时长
        only_path, only_dur = normalized[0]
        half = max(0.04, float(only_dur) / 2.0)
        normalized = [(only_path, half), (only_path, half)]
    lines: list[str] = []
    for fpath, dur in normalized:
        escaped = _escape_concat_path(Path(fpath))
        lines.append(f"file '{escaped}'")
        lines.append(f"duration {max(0.04, float(dur)):.4f}")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest_path


def _build_fade_vf(
    fps: int,
    expected_video_dur: float,
    transition_sec: float,
    slide_boundaries_s: list[float] | None,
) -> str:
    """构造确定性淡入淡出滤镜链（每段 fade 通过 enable='between(t,...)' 限定窗口，避免后续 fade=in 把前段压黑）。"""
    td = max(0.08, min(1.0, float(transition_sec)))
    half = round(td / 2.0, 3)
    parts = [f"fps={max(1, int(fps))}", f"trim=duration={expected_video_dur:.4f}"]
    if expected_video_dur > td * 2:
        parts.append(f"fade=t=in:st=0:d={half:.3f}:enable='between(t,0,{half:.3f})'")
        for b in (slide_boundaries_s or []):
            bt = float(b)
            if half < bt < expected_video_dur - half:
                out_st = max(0.0, bt - half)
                in_end = min(expected_video_dur, bt + half)
                parts.append(
                    f"fade=t=out:st={out_st:.3f}:d={half:.3f}:enable='between(t,{out_st:.3f},{bt:.3f})'"
                )
                parts.append(
                    f"fade=t=in:st={bt:.3f}:d={half:.3f}:enable='between(t,{bt:.3f},{in_end:.3f})'"
                )
        end_st = max(0.0, expected_video_dur - half)
        parts.append(
            f"fade=t=out:st={end_st:.3f}:d={half:.3f}:enable='between(t,{end_st:.3f},{expected_video_dur:.3f})'"
        )
    return ",".join(parts)


def _encode_crossfade_segments(
    ffmpeg: str,
    frame_entries: list[tuple[Path, float]],
    audio: Path,
    tmp_out: Path,
    *,
    fps: int,
    expected_video_dur: float,
    transition_sec: float,
    slide_boundaries_s: list[float],
    work_dir: Path,
    cancel_event: threading.Event | None,
) -> subprocess.CompletedProcess[str]:
    """按卡边界切分 concat 子流并用 FFmpeg xfade 叠化拼接，严格保持总时长不变。"""
    td = max(0.1, min(1.0, float(transition_sec)))
    cuts = sorted(b for b in slide_boundaries_s if td < b < expected_video_dur - td)
    if not cuts:
        raise VideoEncodeError("无有效跨卡边界可用于 xfade")
    segments: list[list[tuple[Path, float]]] = []
    cur_seg: list[tuple[Path, float]] = []
    cursor = 0.0
    cut_idx = 0
    for fp, dur in frame_entries:
        d = max(0.04, float(dur))
        if cut_idx < len(cuts) and cursor >= cuts[cut_idx] - 0.02 and cur_seg:
            segments.append(cur_seg)
            cur_seg = []
            cut_idx += 1
        cur_seg.append((fp, d))
        cursor += d
    if cur_seg:
        segments.append(cur_seg)
    if len(segments) < 2:
        raise VideoEncodeError("分段数不足 2，跳过 xfade")

    seg_manifests: list[Path] = []
    seg_durs: list[float] = []
    try:
        for idx, seg in enumerate(segments):
            seg_dur = sum(d for _, d in seg)
            if seg_dur <= td * 1.2:
                raise VideoEncodeError(f"第 {idx + 1} 段时长 {seg_dur:.2f}s 过短，无法应用 {td:.2f}s xfade")
            padded = list(seg)
            if idx < len(segments) - 1:
                last_fp, last_d = padded[-1]
                padded[-1] = (last_fp, round(last_d + td, 4))
            mf = work_dir / f".xfade_seg_{idx:02d}.{os.getpid()}.txt"
            write_concat_manifest(padded, mf)
            seg_manifests.append(mf)
            seg_durs.append(seg_dur)

        cmd: list[str] = [ffmpeg, "-y"]
        for mf in seg_manifests:
            cmd.extend(["-f", "concat", "-safe", "0", "-i", str(mf)])
        cmd.extend(["-i", str(audio)])
        audio_in = len(seg_manifests)

        fc_parts: list[str] = []
        for i in range(len(seg_manifests)):
            fc_parts.append(f"[{i}:v]fps={max(1, int(fps))},format=yuv420p,settb=AVTB[v{i}]")
        prev = "v0"
        offset = seg_durs[0]
        for i in range(1, len(seg_manifests)):
            nxt = f"x{i}" if i < len(seg_manifests) - 1 else "vraw"
            fc_parts.append(
                f"[{prev}][v{i}]xfade=transition=fade:duration={td:.3f}:offset={offset:.4f}[{nxt}]"
            )
            prev = nxt
            offset += seg_durs[i]
        fc_parts.append(f"[vraw]trim=duration={expected_video_dur:.4f},setpts=PTS-STARTPTS[vout]")

        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vout]",
            "-map", f"{audio_in}:a",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-movflags", "+faststart",
            str(tmp_out),
        ])
        return _run_cmd(cmd, cancel_event=cancel_event)
    finally:
        for mf in seg_manifests:
            mf.unlink(missing_ok=True)


def encode_video(
    frame_entries: list[tuple[Path, float]],
    audio_path: str | Path,
    out_path: str | Path,
    *,
    concat_path: Path | None = None,
    fps: int = 30,
    tolerance_s: float = _DEFAULT_SYNC_TOLERANCE_S,
    transition: str = "none",
    transition_sec: float = 0.35,
    slide_boundaries_s: list[float] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """将已烙字幕 PNG 帧序列 + 合并音轨封装为 H.264+AAC+faststart MP4 并经 ffprobe 验收。"""
    ffmpeg = _require_binary("ffmpeg")
    audio = Path(audio_path)
    if not audio.is_file():
        raise VideoEncodeError(f"音轨文件不存在: {audio}")
    trans = normalize_transition(transition)

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    manifest = concat_path or (target.parent / "concat.txt")
    write_concat_manifest(frame_entries, manifest)
    expected_video_dur = sum(max(0.04, float(d)) for _, d in frame_entries)

    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.mp4"
    degraded_reason: str | None = None
    applied_transition = trans
    try:
        proc: subprocess.CompletedProcess[str] | None = None
        if trans == "crossfade" and slide_boundaries_s:
            try:
                proc = _encode_crossfade_segments(
                    ffmpeg,
                    frame_entries,
                    audio,
                    tmp,
                    fps=fps,
                    expected_video_dur=expected_video_dur,
                    transition_sec=transition_sec,
                    slide_boundaries_s=slide_boundaries_s,
                    work_dir=target.parent,
                    cancel_event=cancel_event,
                )
                if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                    degraded_reason = f"xfade 滤镜失败，已降级为 fade: {(proc.stderr or '').strip()[-160:]}"
                    tmp.unlink(missing_ok=True)
                    proc = None
                    applied_transition = "fade"
            except VideoEncodeError as exc:
                degraded_reason = f"xfade 不可用，已降级为 fade: {exc}"
                tmp.unlink(missing_ok=True)
                proc = None
                applied_transition = "fade"
        elif trans == "crossfade":
            degraded_reason = "未提供卡间边界，crossfade 已降级为 fade"
            applied_transition = "fade"

        if proc is None:
            if applied_transition == "fade":
                vf = _build_fade_vf(fps, expected_video_dur, transition_sec, slide_boundaries_s)
            else:
                vf = f"fps={max(1, int(fps))},trim=duration={expected_video_dur:.4f}"
            proc = _run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(manifest),
                    "-i",
                    str(audio),
                    "-vf",
                    vf,
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-movflags",
                    "+faststart",
                    str(tmp),
                ],
                cancel_event=cancel_event,
            )
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-400:]
            raise VideoEncodeError(f"FFmpeg 封装 MP4 失败: {err}")

        probe = probe_media(tmp)
        v_dur = probe.get("video_duration_s")
        a_dur = probe.get("audio_duration_s")
        if not probe.get("video_codec") or not probe.get("audio_codec"):
            raise VideoEncodeError(
                f"成品 MP4 缺少音视频流: video={probe.get('video_codec')} audio={probe.get('audio_codec')}"
            )
        if v_dur is not None and a_dur is not None:
            diff = abs(v_dur - a_dur)
            if diff > tolerance_s:
                raise VideoEncodeError(
                    f"音画时长差超标: |video({v_dur:.3f}s) - audio({a_dur:.3f}s)| = {diff:.3f}s > {tolerance_s}s"
                )
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    probe["output"] = str(target)
    probe["concat_manifest"] = str(manifest)
    probe["transition"] = applied_transition
    if degraded_reason:
        probe["degraded_reason"] = degraded_reason
    return probe


# ---- 有声书封装（Tier C C5，TierC-03 §4.3）------------------------------
#
# 裁决 ③-4：M4B 走纯 ffmpeg；不引 `mutagen`（GPL-2.0-or-later）。全部音频
# subprocess 收口仍在本模块（00 §3.8「唯一视频 subprocess 出口」）。


def probe_duration(path: str | Path, *, cancel_event: threading.Event | None = None) -> float:
    """ffprobe 探测媒体总时长（秒）；拿不到时长抛 VideoEncodeError。"""
    info = probe_media(path)
    dur = info.get("duration_s")
    if dur is None:
        dur = info.get("audio_duration_s")
    if dur is None:
        raise VideoEncodeError(f"ffprobe 未回读到时长: {path}")
    return float(dur)


def _transcode_audio(
    src: Path,
    target: Path,
    *,
    codec: str,
    cancel_event: threading.Event | None = None,
) -> None:
    """把中间音频转码为目标编码器并原子落盘（M4B 前的 AAC 转换用）。"""
    ffmpeg = _require_binary("ffmpeg")
    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp{target.suffix}"
    try:
        proc = _run_cmd(
            [
                ffmpeg, "-y", "-i", str(src),
                "-c:a", codec, "-b:a", "96k", "-ar", "24000", "-ac", "1",
                str(tmp),
            ],
            cancel_event=cancel_event,
        )
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-300:]
            raise VideoEncodeError(f"音频转码失败: {err}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def concat_audio_with_gaps(
    items: list[tuple[Path, float]],
    out_path: str | Path,
    *,
    cancel_event: threading.Event | None = None,
) -> Path:
    """按序拼接多段音频，各段后插入指定秒数的静音（有声书章节拼接）。

    `items` 每项为 `(音频路径, 该段之后的静音秒数)`（0 = 不插静音）。产物
    后缀为 `.m4a` 时转 AAC，否则出 MP3。中间文件落临时目录，完成后清理。
    """
    if not items:
        raise VideoEncodeError("拼接列表为空")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = target.parent / f".{target.stem}.gaps.{os.getpid()}.{uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        seq: list[Path] = []
        for i, (path, gap) in enumerate(items):
            seq.append(Path(path))
            if gap and float(gap) > 0:
                sil = tmp_dir / f"gap{i}.mp3"
                generate_silence_mp3(float(gap), sil, cancel_event=cancel_event)
                seq.append(sil)
        merged = tmp_dir / "merged.mp3"
        concat_audio_mp3(seq, merged, cancel_event=cancel_event)
        if target.suffix.lower() == ".mp3":
            os.replace(merged, target)
        else:
            _transcode_audio(merged, target, codec="aac", cancel_event=cancel_event)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return target


def mux_m4b(
    audio: str | Path,
    ffmeta: str | Path,
    out: str | Path,
    *,
    cover: str | Path | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """AAC 章节音频 + FFMETADATA（+ 可选封面）→ M4B（纯 ffmpeg，TierC-03 §4.3）。

    `-c:a copy`（源须为 AAC，如章节 `.m4a`）；`-map_metadata 1` / `-map_chapters 1`
    从 ffmeta 取全局元数据与章节；有封面则 `-map 2:v -c:v png -disposition:v attached_pic`。
    缺 ffmpeg → `MissingToolError`（可读指引）。
    """
    ffmpeg = _require_binary("ffmpeg")
    audio_p = Path(audio)
    meta_p = Path(ffmeta)
    if not audio_p.is_file():
        raise VideoEncodeError(f"章节音频不存在: {audio_p}")
    if not meta_p.is_file():
        raise VideoEncodeError(f"FFMETADATA 文件不存在: {meta_p}")
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.m4b"
    cmd: list[str] = [ffmpeg, "-y", "-i", str(audio_p), "-f", "ffmetadata", "-i", str(meta_p)]
    if cover is not None:
        cmd += ["-i", str(Path(cover))]
    cmd += ["-map", "0:a"]
    if cover is not None:
        cmd += ["-map", "2:v"]
    cmd += ["-map_metadata", "1", "-map_chapters", "1", "-c:a", "copy"]
    if cover is not None:
        cmd += ["-c:v", "png", "-disposition:v", "attached_pic"]
    cmd += ["-f", "ipod", str(tmp)]
    try:
        proc = _run_cmd(cmd, cancel_event=cancel_event)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-400:]
            raise VideoEncodeError(f"FFmpeg 封装 M4B 失败: {err}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "output": str(target),
        "bytes": target.stat().st_size,
        "cover": str(cover) if cover is not None else None,
        "chapters_meta": str(meta_p),
    }


def mix_audio_with_bgm(
    voice_path: str | Path,
    bgm_path: str | Path,
    out_path: str | Path,
    *,
    bgm_volume: float = 0.18,
    bgm_volume_db: float | None = None,
    ducking: bool = True,
    fade_sec: float = 1.5,
    cancel_event: threading.Event | None = None,
) -> Path:
    """将人声主音轨与背景音乐混音（支持 dB 音量、首尾淡入淡出、sidechaincompress 人声闪避与自动降级）。"""
    ffmpeg = _require_binary("ffmpeg")
    voice = Path(voice_path)
    bgm = Path(bgm_path)
    if not voice.is_file():
        raise VideoEncodeError(f"人声音轨不存在: {voice}")
    if not bgm.is_file():
        raise VideoEncodeError(f"背景音乐文件不存在: {bgm}")
    if bgm_volume_db is not None:
        db = max(-40.0, min(0.0, float(bgm_volume_db)))
        vol = max(0.01, min(1.0, 10.0 ** (db / 20.0)))
    else:
        vol = max(0.0, min(1.0, float(bgm_volume)))
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower() or ".mp3"
    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp{suffix}"

    voice_dur = 0.0
    try:
        p = probe_media(voice)
        voice_dur = float(p.get("audio_duration_s") or p.get("duration_s") or 0.0)
    except VideoEncodeError:
        voice_dur = 0.0

    fade_chain = f"volume={vol:.4f}"
    fd = max(0.0, min(3.0, float(fade_sec)))
    if fd > 0.05 and voice_dur > fd * 2.2:
        fade_chain += f",afade=t=in:st=0:d={fd:.2f},afade=t=out:st={max(0.0, voice_dur - fd):.2f}:d={fd:.2f}"
    elif fd > 0.05:
        fade_chain += f",afade=t=in:st=0:d={min(fd, 0.5):.2f}"

    def _run_mix(use_ducking: bool) -> subprocess.CompletedProcess[str]:
        if use_ducking:
            fc = (
                f"[0:a]asplit=2[v_sc][v_mix];"
                f"[1:a]{fade_chain}[bgm_vol];"
                f"[bgm_vol][v_sc]sidechaincompress=threshold=0.04:ratio=6:attack=30:release=300[bgm_duck];"
                f"[v_mix][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
        else:
            fc = (
                f"[1:a]{fade_chain}[bgm_vol];"
                f"[0:a][bgm_vol]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
        codec_args = (
            ["-c:a", "libmp3lame", "-b:a", "128k"]
            if suffix == ".mp3"
            else ["-c:a", "aac", "-b:a", "128k"]
        )
        return _run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(voice),
                "-stream_loop",
                "-1",
                "-i",
                str(bgm),
                "-filter_complex",
                fc,
                "-map",
                "[aout]",
                "-ar",
                "24000",
                *codec_args,
                str(tmp),
            ],
            cancel_event=cancel_event,
        )

    try:
        proc = _run_mix(ducking)
        if ducking and (proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0):
            tmp.unlink(missing_ok=True)
            proc = _run_mix(False)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            err = (proc.stderr or "").strip()[-400:]
            raise VideoEncodeError(f"BGM 混音失败: {err}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


__all__ = [
    "MissingToolError",
    "VIDEO_TRANSITIONS",
    "VideoCancelledError",
    "VideoEncodeError",
    "concat_audio_mp3",
    "concat_audio_with_gaps",
    "encode_video",
    "find_binary",
    "generate_silence_mp3",
    "mix_audio_with_bgm",
    "mux_m4b",
    "probe_duration",
    "probe_media",
    "write_concat_manifest",
]
