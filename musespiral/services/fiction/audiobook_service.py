"""多声线有声书：逐行合成（行级缓存）→ 拼章 → 封装 M4B（Tier C C5，job `fiction_audiobook`）。

TierC-03 §4.3 流程：章节解析 → 切分与归属（`speaker_service`）→ `cast.json`
→ 逐行合成（缓存键 = sha1(voice, rate, pitch, volume, 归一化文本)）→ 按章拼接
（行/段/章停顿可调）→ 写章节表（ffprobe 量时长 → 累加偏移）→ 封装 M4B。

**出口纪律**：合成只经 `services/publish/tts_service.synthesize_line`（唯一
`import edge_tts` 点）；音频 subprocess 只经 `infra/video_encode`。

**限流处理（裁决 #4 追认）**：并发 2、请求间隔 ≥0.35 s；`NoAudioReceived` →
指数退避 1/2/4 s，连续 3 次仍失败 → job 置 `rate_limited`（暂停而非失败，
界面给「继续」）。**绝不加大并发去撞**。

**缺 ffmpeg**：`MissingToolError` → job failed 带 `error_code=MISSING_TOOL` 与
可读指引；**行合成与缓存不受影响**（先逐行合成缓存，再拼章封装）。
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ...core.fiction.audiobook_plan import (
    ChapterMark,
    M4B_DISCLOSURE,
    cast_entry_from_data,
    line_cache_key,
    plan_pauses,
    render_ffmetadata,
)
from ...core.tree import ops
from ...infra.storage.tree_fs import BookFs
from ...infra.video_encode import (
    MissingToolError,
    concat_audio_with_gaps,
    mux_m4b,
    probe_duration,
)
from ...jobs.runner import JobFailure, JobPaused
from ..book.store import load_book
from ..publish import tts_service
from . import derive_gate, speaker_service

__all__ = [
    "JOB_KIND",
    "CONCURRENCY",
    "MIN_INTERVAL_S",
    "BACKOFF_S",
    "AudiobookError",
    "render_audiobook_now",
    "submit_audiobook",
]

JOB_KIND = "fiction_audiobook"
AUDIOBOOK_DIR = "derive/audiobook"
CACHE_DIR = f"{AUDIOBOOK_DIR}/cache"
CHAPTERS_DIR = f"{AUDIOBOOK_DIR}/chapters"
FFMETA_REL = f"{AUDIOBOOK_DIR}/chapters.ffmeta"
MANIFEST_REL = f"{AUDIOBOOK_DIR}/manifest.json"

CONCURRENCY = 2  # 并发上限（TierC-03 §八 #4）
MIN_INTERVAL_S = 0.35  # 相邻请求最小间隔
BACKOFF_S = (1.0, 2.0, 4.0)  # 指数退避；连续 3 次失败 → rate_limited
MAX_ATTEMPTS = 3
DEFAULT_VOLUME = "+0%"


class AudiobookError(ValueError):
    """有声书请求不合法（表现层 400）。"""


class _RateLimited(Exception):
    """内部信号：某行连续限流失败 → 冒泡为 JobPaused（rate_limited）。"""

    def __init__(self, message: str, result: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.result = result or {}


# ---- 限速闸 ----


class _Throttle:
    """请求间隔闸：每次请求前确保距上次请求 ≥ interval 秒（跨线程共享）。"""

    def __init__(self, interval: float, sleep_fn: Callable[[float], None]) -> None:
        self._interval = interval
        self._sleep = sleep_fn
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            if delay > 0:
                self._sleep(delay)
            self._next = time.monotonic() + self._interval


# ---- 音色选取 ----


def _voice_for(cast: Mapping[str, Any], speaker: str) -> dict[str, str]:
    """说话人 → {voice, rate, pitch, volume}（缺省回落 narrator）。"""
    entry = cast.get(speaker) if speaker else None
    if not isinstance(entry, Mapping):
        entry = cast.get(speaker_service.DEFAULT_NARRATOR)
    if not isinstance(entry, Mapping):
        entry = {}
    parsed = cast_entry_from_data({"voice": entry.get("voice") or "zh-CN-YunxiNeural",
                                   "rate": entry.get("rate") or "+0%",
                                   "pitch": entry.get("pitch") or "+0Hz"})
    return {
        "voice": parsed.voice or "zh-CN-YunxiNeural",
        "rate": parsed.rate,
        "pitch": parsed.pitch,
        "volume": str(entry.get("volume") or DEFAULT_VOLUME),
    }


def _default_synth(text: str, *, voice: str, rate: str, pitch: str, volume: str, out_path: Path) -> dict[str, Any]:
    return tts_service.synthesize_line(
        text, voice=voice, rate=rate, pitch=pitch, volume=volume, out_path=out_path
    )


# ---- 行级合成（缓存 + 退避）----


def _synth_one_line(
    text: str,
    *,
    params: Mapping[str, str],
    cache_dir: Path,
    synth: Callable[..., Mapping[str, Any]],
    throttle: _Throttle,
    sleep_fn: Callable[[float], None],
) -> tuple[Path, float, bool]:
    """合成长文本行（按句分片）→ 缓存 mp3；命中缓存零出网。返回 (path, duration_s, synthesized)。"""
    key = line_cache_key(params["voice"], params["rate"], params["pitch"], params["volume"], text)
    cache_mp3 = cache_dir / f"{key[5:]}.mp3"
    meta_path = cache_dir / f"{key[5:]}.json"
    if cache_mp3.is_file():
        dur = _read_cached_duration(meta_path)
        if dur is not None:
            return cache_mp3, dur, False
    pieces = _split_for_tts(text)
    if not pieces:
        raise AudiobookError("空行不合成")
    tmp_dir = cache_dir / f".{key[5:]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    piece_files: list[Path] = []
    duration = 0.0
    try:
        for i, piece in enumerate(pieces):
            out = tmp_dir / f"p{i}.mp3"
            info = _synth_with_backoff(
                piece, params=params, out_path=out, synth=synth, throttle=throttle, sleep_fn=sleep_fn
            )
            duration += float(info.get("duration_s") or 0.0)
            piece_files.append(out)
        if len(piece_files) == 1:
            os.replace(piece_files[0], cache_mp3)
        else:
            from ...infra.video_encode import concat_audio_mp3

            try:
                concat_audio_mp3(piece_files, cache_mp3)
            except MissingToolError as exc:
                # 分段合成产出的 p*.mp3 仍在 tmp_dir；缺 ffmpeg 无法拼接——上抛可读原因，
                # 由 render 层转成带 MISSING_TOOL 的终态（2026-12-07 CI ubuntu 复现的真缺陷：
                # 此处曾直接漏出 MissingToolError，job 落 failed 却没有 result 与 error_code）。
                raise AudiobookError(f"缺 ffmpeg，无法拼接分段音频: {exc}") from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    if duration <= 0:
        duration = max(1.0, len(text) / 4.5)
    meta_path.write_text(
        json.dumps({"duration_s": round(duration, 3), "hash": key, "text": text}, ensure_ascii=False),
        encoding="utf-8",
    )
    return cache_mp3, round(duration, 3), True


def _split_for_tts(text: str) -> list[str]:
    from ...core.tts.script import split_for_tts

    return split_for_tts(text)


def _read_cached_duration(meta_path: Path) -> float | None:
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    dur = data.get("duration_s") if isinstance(data, dict) else None
    return float(dur) if isinstance(dur, (int, float)) else None


def _synth_with_backoff(
    text: str,
    *,
    params: Mapping[str, str],
    out_path: Path,
    synth: Callable[..., Mapping[str, Any]],
    throttle: _Throttle,
    sleep_fn: Callable[[float], None],
) -> Mapping[str, Any]:
    """合成一段文本（含限流退避）：连续 3 次限流失败 → _RateLimited（不狂重试）。"""
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        throttle.wait()
        try:
            return synth(
                text,
                voice=params["voice"],
                rate=params["rate"],
                pitch=params["pitch"],
                volume=params["volume"],
                out_path=out_path,
            )
        except tts_service.TTSRateLimitError as exc:
            last = exc
            if attempt < MAX_ATTEMPTS - 1:
                sleep_fn(BACKOFF_S[attempt])
            continue
        except tts_service.TTSServiceError as exc:
            raise AudiobookError(str(exc)) from exc
        except tts_service.TTSSynthesisError as exc:
            raise AudiobookError(str(exc)) from exc
    raise _RateLimited(f"语音服务连续 {MAX_ATTEMPTS} 次限流：{last}")


# ---- 渲染主体 ----


def render_audiobook_now(
    root: str | Any,
    slug: str,
    *,
    nodes: Sequence[str] | None = None,
    synth_fn: Callable[..., Mapping[str, Any]] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """逐行合成 → 拼章 → 封装 M4B（job body / 测试直调）。返回 job.result 形状。"""
    synth = synth_fn or _default_synth
    sleeper = sleep_fn or time.sleep
    throttle = _Throttle(MIN_INTERVAL_S, sleeper)
    fs = BookFs(root, slug)
    cast = speaker_service.load_cast(root, slug)
    view = load_book(root, slug)
    chapters_meta = [m for m in ops.flatten(view.doc) if m.kind == "chapter"]
    targets = _select_nodes(chapters_meta, nodes)
    cache_dir = fs.resolve(CACHE_DIR)
    cache_dir.mkdir(parents=True, exist_ok=True)
    chapters_dir = fs.resolve(CHAPTERS_DIR)
    chapters_dir.mkdir(parents=True, exist_ok=True)

    chapter_marks: list[ChapterMark] = []
    manifest: dict[str, Any] = {"schema_version": 1, "nodes": {}, "disclosure": M4B_DISCLOSURE}
    offset_ms = 0
    total_lines = 0
    done_lines = 0
    synthesized_lines = 0
    for meta in targets:
        speaker_service.build_script(root, slug, meta.id)  # 确定性归属（无 LLM）
        rows = [
            r
            for r in speaker_service.load_script(root, slug)
            if str(r.get("node") or "") == meta.id and str(r.get("text") or "").strip()
        ]
        try:
            items, node_info, n_synth = _synth_node_lines(
                rows, cast=cast, cache_dir=cache_dir, synth=synth, throttle=throttle, sleep_fn=sleeper
            )
        except _RateLimited as exc:
            _write_manifest(fs, manifest, done_lines, total_lines or len(rows))
            raise JobPaused(str(exc), result={"slug": slug, "rate_limited": True, **exc.result})
        except AudiobookError as exc:
            # 合成阶段就撞上缺工具（如单行多段拼接需要 ffmpeg）：转成带 MISSING_TOOL
            # 的可读终态，而不是让裸异常落 failed 且无 result（2026-12-07 判例）。
            msg = str(exc)
            if "ffmpeg" in msg or "ffprobe" in msg:
                _write_manifest(fs, manifest, done_lines, total_lines or len(rows))
                raise JobFailure(
                    msg,
                    result={
                        "slug": slug,
                        "error_code": "MISSING_TOOL",
                        "hint": "安装 ffmpeg 后可继续（行级 MP3 缓存已保留，重跑命中缓存零重合成）",
                        "synthesized_lines": synthesized_lines,
                    },
                ) from None
            raise
        synthesized_lines += n_synth
        total_lines += len(rows)
        done_lines += len(rows)
        pauses = plan_pauses([r.get("para", 0) for r in rows], defaults=_cast_defaults(cast)).after_line_s
        chapter_items = [(path, pauses[i] if i < len(pauses) else 0.0) for i, (path, _dur) in enumerate(items)]
        chapter_m4a = chapters_dir / f"{meta.id}.m4a"
        try:
            concat_audio_with_gaps(chapter_items, chapter_m4a)
            dur = probe_duration(chapter_m4a)
        except MissingToolError as exc:
            # 行合成与缓存已完成可用；只拼章/封装不可用——如实上报
            _write_manifest(fs, manifest, done_lines, total_lines)
            raise JobFailure(
                f"缺 ffmpeg，无法拼章与封装（行合成与缓存已完成）: {exc}",
                result={
                    "slug": slug,
                    "error_code": "MISSING_TOOL",
                    "hint": "安装 ffmpeg 后可继续（行级 MP3 缓存已保留，重跑命中缓存零重合成）",
                    "synthesized_lines": synthesized_lines,
                },
            ) from None
        chapter_marks.append(
            ChapterMark(title=meta.title or meta.id, start_ms=offset_ms, end_ms=offset_ms + int(round(dur * 1000)))
        )
        offset_ms += int(round(dur * 1000))
        manifest["nodes"][meta.id] = {"status": "done", "lines": len(rows), "duration_s": round(dur, 3)}
        _publish("fiction.audiobook_progress", {"slug": slug, "done": done_lines, "total": total_lines})

    ffmeta_text = render_ffmetadata(
        chapter_marks, title=str(view.book.get("title") or slug), author=str(view.book.get("author") or "")
    )
    fs.write_text_atomic(FFMETA_REL, ffmeta_text)
    m4b_rel = f"{AUDIOBOOK_DIR}/{slug}.m4b"
    cover = _cover_path(fs, view)
    # 全书面稿 → 单章 M4B：章节音频按序拼为整书音轨再封装
    whole = chapters_dir / f"{slug}.whole.m4a"
    try:
        if len(targets) == 1:
            src = chapters_dir / f"{targets[0].id}.m4a"
            shutil.copyfile(src, whole)
        else:
            _concat_chapters(chapters_dir, targets, whole)
        mux_m4b(whole, fs.resolve(FFMETA_REL), fs.resolve(m4b_rel), cover=cover)
    except MissingToolError as exc:
        _write_manifest(fs, manifest, done_lines, total_lines)
        raise JobFailure(
            f"缺 ffmpeg，无法封装 M4B（行合成与缓存已完成）: {exc}",
            result={"slug": slug, "error_code": "MISSING_TOOL", "hint": "安装 ffmpeg 后可继续"},
        ) from None
    manifest["output"] = m4b_rel
    manifest["chapters"] = [{"title": c.title, "start_ms": c.start_ms, "end_ms": c.end_ms} for c in chapter_marks]
    _write_manifest(fs, manifest, done_lines, total_lines)
    return {
        "slug": slug,
        "output": m4b_rel,
        "chapters": len(chapter_marks),
        "lines": total_lines,
        "synthesized": synthesized_lines,
        "disclosure": M4B_DISCLOSURE,
    }


def _synth_node_lines(
    rows: Sequence[Mapping[str, Any]],
    *,
    cast: Mapping[str, Any],
    cache_dir: Path,
    synth: Callable[..., Mapping[str, Any]],
    throttle: _Throttle,
    sleep_fn: Callable[[float], None],
) -> tuple[list[tuple[Path, float]], dict[str, Any], int]:
    """并发 2 合成一章的行（限流信号从任一 worker 冒泡）。"""
    results: dict[int, tuple[Path, float, bool]] = {}

    def _work(idx: int, row: Mapping[str, Any]) -> None:
        params = _voice_for(cast, str(row.get("speaker") or ""))
        path, dur, synthesized = _synth_one_line(
            str(row.get("text") or ""),
            params=params,
            cache_dir=cache_dir,
            synth=synth,
            throttle=throttle,
            sleep_fn=sleep_fn,
        )
        results[idx] = (path, dur, synthesized)

    error: list[Exception] = []
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futures = [pool.submit(_work, i, row) for i, row in enumerate(rows)]
        for fut in futures:
            exc = fut.exception()
            if exc is not None:
                error.append(exc)
                break
    if error:
        raise error[0]
    ordered = [results[i] for i in range(len(rows))]
    items = [(path, dur) for path, dur, _s in ordered]
    n_synth = sum(1 for _p, _d, s in ordered if s)
    return items, {"lines": len(rows)}, n_synth


def _concat_chapters(chapters_dir: Path, targets: Sequence[Any], out: Path) -> None:
    parts = [(chapters_dir / f"{m.id}.m4a", 0.0) for m in targets]
    concat_audio_with_gaps(parts, out)


def _cast_defaults(cast: Mapping[str, Any]) -> Mapping[str, float]:
    defaults = cast.get("defaults") if isinstance(cast, Mapping) else None
    return defaults if isinstance(defaults, Mapping) else {}


def _cover_path(fs: BookFs, view: Any) -> Path | None:
    """M4B 封面：取 book.yaml::cover（相对书目录），无则 None（裁决 #7）。"""
    cover = view.book.get("cover") if isinstance(getattr(view, "book", None), Mapping) else None
    if not cover:
        return None
    path = fs.resolve(str(cover))
    return path if path.is_file() else None


def _select_nodes(chapters: Sequence[Any], nodes: Sequence[str] | None) -> list[Any]:
    if nodes:
        wanted = [n for n in nodes]
        by_id = {m.id: m for m in chapters}
        missing = [n for n in wanted if n not in by_id]
        if missing:
            raise AudiobookError(f"节点不存在: {missing}")
        return [by_id[n] for n in wanted]
    locked = [m for m in chapters if getattr(m, "status", "") == "locked"]
    if not locked:
        raise AudiobookError("没有已定稿的章（有声书只吃定稿章）")
    return locked


def _write_manifest(fs: BookFs, manifest: dict[str, Any], done: int, total: int) -> None:
    manifest["progress"] = {"done": done, "total": total}
    fs.write_text_atomic(MANIFEST_REL, json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")


def _publish(topic: str, payload: dict[str, Any]) -> None:
    try:
        from ...infra.events import default_bus

        default_bus().publish(topic, payload)
    except Exception:  # noqa: BLE001 — 观测面不阻断主事务
        pass


# ---- 提交 ----


def submit_audiobook(runner: Any, root: str | Any, payload: dict[str, Any]) -> dict[str, Any]:
    """提交有声书合成 job（kind=fiction_audiobook）→ {job_id}。"""
    slug = str(payload.get("slug") or "").strip()
    nodes = payload.get("nodes")
    if nodes is not None and not (isinstance(nodes, list) and all(isinstance(n, str) for n in nodes)):
        raise AudiobookError("nodes 必须是节点 id 数组（可省略=全部定稿章）")
    load_book(root, slug)  # 404
    derive_gate.acquire(slug, JOB_KIND)

    def _run(job_id: str) -> dict[str, Any]:
        try:
            return render_audiobook_now(root, slug, nodes=nodes)
        finally:
            derive_gate.release(slug)

    try:
        job_id = runner.submit(JOB_KIND, {"slug": slug, "nodes": nodes or []}, _run)
    except BaseException:
        derive_gate.release(slug)
        raise
    return {"job_id": job_id}
