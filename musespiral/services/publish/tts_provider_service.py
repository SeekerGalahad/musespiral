"""TTS 退路编排（L3）。edge 失败后才试本机；外部音频只由导入命令落盘。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...config import home_dir
from ...core.content.parser import parse_article
from ...core.tts.provider import default_tts_config, parse_srt_cues, validate_tts_config
from ...core.tts.script import speech_text
from ...core.tts.voice import looks_like_mp3
from ...infra.storage.filesystem import atomic_write_bytes
from ...infra.tts_local import LocalTTSError, synthesize_local_http
from .tts_service import (
    TTSServiceError,
    TTSSynthesisError,
    TTSUnavailableError,
    mp3_path_for,
    synthesize,
)

_MAX_CONFIG_BYTES = 64 * 1024
_MAX_AUDIO_BYTES = 20 * 1024 * 1024
_FALLBACK_ERRORS = (TTSUnavailableError, TTSSynthesisError, LocalTTSError)


def config_path() -> Path:
    """配置路径随 MUSESPIRAL_HOME 漂移，测试隔离即时生效。"""
    return home_dir() / "tts.json"


def load_tts_config():
    """缺文件返回只含 edge 的默认配置。文件存在但非法则拒绝，不悄悄退回。"""
    path = config_path()
    if not path.is_file():
        return default_tts_config()
    if path.stat().st_size > _MAX_CONFIG_BYTES:
        raise TTSServiceError("tts.json 超过 64KiB")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TTSServiceError(f"tts.json 无法解析：{exc}") from exc
    try:
        return validate_tts_config(raw)
    except ValueError as exc:
        raise TTSServiceError(str(exc)) from exc


def synthesize_with_fallback(
    article_path: str | Path,
    voice: str | None = None,
    rate: str | None = None,
) -> dict[str, Any]:
    """按 fallback_order 串行尝试。顺序只有 edge 时，失败原样抛出。"""
    path = Path(article_path)
    if not path.is_file():
        raise TTSServiceError(f"文章不存在: {path}")
    cfg = load_tts_config()
    script = speech_text(parse_article(path))
    attempt_order = (cfg.backend,) + tuple(name for name in cfg.fallback_order if name != cfg.backend)
    errors: list[BaseException] = []
    for index, name in enumerate(attempt_order):
        try:
            if name == "edge":
                result = synthesize(script, voice, rate, out_path=mp3_path_for(path))
            elif name == "local_http":
                result = _write_local(script, cfg, path)
            else:
                raise TTSSynthesisError("外部音频需用 musespiral tts import 挂接，不会自动出网")
        except _FALLBACK_ERRORS as exc:
            errors.append(exc)
            continue
        result = dict(result)
        result["backend"] = name
        result["degraded"] = index > 0
        return result
    if len(errors) == 1 and attempt_order == ("edge",):
        raise errors[0]
    detail = "；".join(str(item) for item in errors)
    raise TTSSynthesisError(f"语音合成全部失败：{detail}。可用 musespiral tts import 导入外部音频")


def import_external_audio(
    article_path: str | Path,
    audio_path: str | Path,
    srt_path: str | Path | None = None,
) -> dict[str, Any]:
    """校验通过后才覆盖 `<stem>.mp3`。不访问网络。"""
    article = Path(article_path)
    audio = Path(audio_path)
    if not article.is_file():
        raise TTSServiceError(f"文章不存在: {article}")
    if not audio.is_file():
        raise TTSServiceError(f"音频不存在: {audio}")
    if audio.stat().st_size > _MAX_AUDIO_BYTES:
        raise TTSServiceError("音频超过 20MiB")
    body = audio.read_bytes()
    if not looks_like_mp3(body):
        raise TTSServiceError("音频不是 MP3")
    cues: list[dict[str, Any]] | None = None
    srt_text: str | None = None
    if srt_path is not None:
        srt = Path(srt_path)
        if not srt.is_file():
            raise TTSServiceError(f"字幕不存在: {srt}")
        try:
            srt_text = srt.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise TTSServiceError("字幕文件不是合法 UTF-8") from exc
        try:
            cues = parse_srt_cues(srt_text)
        except ValueError as exc:
            raise TTSServiceError(str(exc)) from exc
    target = mp3_path_for(article)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(target, body)
    srt_out = ""
    if srt_text is not None:
        written = article.with_suffix(".srt")
        written.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(written, srt_text.encode("utf-8"))
        srt_out = str(written)
    return {
        "output": str(target),
        "srt": srt_out,
        "cues": len(cues or []),
        "bytes": target.stat().st_size,
        "backend": "external_audio",
    }


def _write_local(script: str, cfg, article: Path) -> dict[str, Any]:
    raw = synthesize_local_http(
        script, cfg.local_base_url, cfg.local_model, cfg.local_voice, cfg.timeout_s
    )
    if not looks_like_mp3(raw):
        raise TTSSynthesisError("本地语音返回的不是 MP3")
    target = mp3_path_for(article)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(target, raw)
    return {
        "output": str(target),
        "voice": cfg.local_voice,
        "rate": "+0%",
        "bytes": target.stat().st_size,
        "chars": len(script),
    }
