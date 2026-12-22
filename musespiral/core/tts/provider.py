"""TTS 后端配置与字幕时间轴（L2，纯计算，零 I/O）。

配置文件的读取在服务层。本模块只校验已经读入的字典。
"""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Literal

BackendName = Literal["edge", "local_http", "external_audio"]
_BACKENDS = ("edge", "local_http", "external_audio")
_LOOPBACK_HOST = "127.0.0.1"
_TIME_LINE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2}),(\d{3})\s+-->\s+(\d{2}):(\d{2}):(\d{2}),(\d{3})$"
)

# Phase 5B (HR-04)：5 种主流本地开源 TTS 预设模板（全部严格锚定 127.0.0.1 loopback）
_PRESET_SPECS: dict[str, tuple[str, int, str, str, str]] = {
    "kokoro": ("Kokoro-FastAPI (本地 8880)", 8880, "/v1/audio/speech", "kokoro", "zf_xiaobei"),
    "fish_speech": ("Fish Speech (本地 8080)", 8080, "/v1/tts", "fish-speech", "default"),
    "cosyvoice": ("CosyVoice (本地 50000)", 50000, "/v1/audio/speech", "cosyvoice", "中文女"),
    "gpt_sovits": ("GPT-SoVITS (本地 9880)", 9880, "/tts", "gpt-sovits", "default"),
    "openai_compat": ("OpenAI 兼容本地 TTS (8000)", 8000, "/v1/audio/speech", "tts-1", "alloy"),
}

LOCAL_TTS_PRESETS: dict[str, dict[str, str]] = {
    key: {
        "label": label,
        "base_url": f"http://{_LOOPBACK_HOST}:{port}{path}",
        "model": model,
        "voice": voice,
    }
    for key, (label, port, path, model, voice) in _PRESET_SPECS.items()
}


@dataclass(frozen=True)
class TTSProviderConfig:
    backend: BackendName
    fallback_order: tuple[str, ...]
    local_base_url: str
    local_model: str
    local_voice: str
    timeout_s: int


def default_tts_config() -> TTSProviderConfig:
    """缺省文件时的配置：只走现有朗读路径，不连本机端口。"""
    return TTSProviderConfig("edge", ("edge",), "", "", "", 120)


def validate_tts_config(raw: dict[str, Any]) -> TTSProviderConfig:
    """把配置字典收成不可变对象。非法地址在这里拒绝。"""
    if not isinstance(raw, dict):
        raise ValueError("TTS 配置必须是对象")
    backend = raw.get("backend", "edge")
    if backend not in _BACKENDS:
        raise ValueError("backend 必须是 edge、local_http 或 external_audio")
    order = raw.get("fallback_order", ["edge"])
    if isinstance(order, str) or not isinstance(order, (list, tuple)) or not order:
        raise ValueError("fallback_order 必须是非空列表")
    if any(not isinstance(item, str) or item not in _BACKENDS for item in order):
        raise ValueError("fallback_order 含未知后端")
    if len(set(order)) != len(order):
        raise ValueError("fallback_order 含重复项")
    if backend not in order:
        raise ValueError("backend 必须出现在 fallback_order 里")
    local = raw.get("local_http") or {}
    if not isinstance(local, dict):
        raise ValueError("local_http 必须是对象")
    timeout = local.get("timeout_s", 120)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 300:
        raise ValueError("timeout_s 必须是 1 到 300 的整数")
    preset_name = str(local.get("preset") or "").strip()
    preset_defaults: dict[str, str] = {}
    if preset_name:
        if preset_name not in LOCAL_TTS_PRESETS:
            raise ValueError(
                f"未知 local_http.preset: {preset_name!r}（可选: {', '.join(LOCAL_TTS_PRESETS)}）"
            )
        preset_defaults = LOCAL_TTS_PRESETS[preset_name]
    base = str(local.get("base_url") or preset_defaults.get("base_url") or "")
    model = str(local.get("model") or preset_defaults.get("model") or "kokoro")
    voice = str(local.get("voice") or preset_defaults.get("voice") or "zf_xiaobei")
    if "local_http" in order and not base:
        raise ValueError("使用 local_http 时必须填写 base_url")
    if base:
        base = require_loopback_http_url(base)
    return TTSProviderConfig(backend, tuple(order), base, model, voice, timeout)


def require_loopback_http_url(url: str) -> str:
    """只放行 http 且主机名恰好为 127.0.0.1 的地址。"""
    if not isinstance(url, str) or not url or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise ValueError("local_http.base_url 只允许 http://127.0.0.1")
    parts = urllib.parse.urlparse(url)
    if (
        parts.scheme != "http"
        or parts.hostname != "127.0.0.1"
        or "@" in parts.netloc
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("local_http.base_url 只允许 http://127.0.0.1")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("local_http.base_url 端口无效") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("local_http.base_url 端口无效")
    return url


def parse_srt_cues(srt_text: str) -> list[dict[str, Any]]:
    """解析标准 SRT。时间轴形态不对时抛 ValueError，不猜。"""
    text = (srt_text or "").lstrip("\ufeff").strip().replace("\r\n", "\n")
    if not text:
        raise ValueError("字幕为空")
    cues: list[dict[str, Any]] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if "-->" in lines[0]:
            index, time_line, body = len(cues) + 1, lines[0], lines[1:]
        elif len(lines) >= 2 and lines[0].isdigit():
            index, time_line, body = int(lines[0]), lines[1], lines[2:]
        else:
            raise ValueError("字幕块缺少时间轴或正文")
        if _TIME_LINE.match(time_line) is None or not body:
            raise ValueError("字幕时间轴无法解析")
        start, end = [part.strip() for part in time_line.split("-->", 1)]
        cues.append({"index": index, "start": start, "end": end, "text": "\n".join(body)})
    if not cues:
        raise ValueError("字幕为空")
    return cues
