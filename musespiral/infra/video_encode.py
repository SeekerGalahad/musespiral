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


class VideoEncodeError(RuntimeError):
    """FFmpeg/ffprobe 合成或校验失败（可读中文消息）。"""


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
        raise VideoEncodeError(f"未找到 {name} 可执行文件（请先安装 ffmpeg）")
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


def encode_video(
    frame_entries: list[tuple[Path, float]],
    audio_path: str | Path,
    out_path: str | Path,
    *,
    concat_path: Path | None = None,
    fps: int = 30,
    tolerance_s: float = _DEFAULT_SYNC_TOLERANCE_S,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """将已烙字幕 PNG 帧序列 + 合并音轨封装为 H.264+AAC+faststart MP4 并经 ffprobe 验收。"""
    ffmpeg = _require_binary("ffmpeg")
    audio = Path(audio_path)
    if not audio.is_file():
        raise VideoEncodeError(f"音轨文件不存在: {audio}")

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    manifest = concat_path or (target.parent / "concat.txt")
    write_concat_manifest(frame_entries, manifest)
    expected_video_dur = sum(max(0.04, float(d)) for _, d in frame_entries)

    tmp = target.parent / f".{target.stem}.{os.getpid()}.{uuid4().hex[:8]}.tmp.mp4"
    try:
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
                f"fps={max(1, int(fps))},trim=duration={expected_video_dur:.4f}",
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
    return probe


__all__ = [
    "VideoCancelledError",
    "VideoEncodeError",
    "concat_audio_mp3",
    "encode_video",
    "find_binary",
    "generate_silence_mp3",
    "probe_media",
    "write_concat_manifest",
]
