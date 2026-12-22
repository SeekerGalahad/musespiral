"""TTS 朗读服务（G-T5，L3）——edge-tts 合成 → MP3 落文章目录。

**出口性质（与 LLM 出网的分别，读代码前先分清）**：`edge_tts` 打的是
Microsoft Edge 的**语音合成服务端点**（`speech.platform.bing.com` 一族，
由 edge-tts 包内部持有，musespiral 侧无可配 base_url）。它是**外部第三方服务、
不是 LLM**——因此：
  - **不经 `infra/ai/gateway.chat_policed`**（那条链路是 chat 任务的缓存→
    预算→调用→记账→缓存五段序，TTS 无 token、无 chat TASKS 键、无路由）；
  - **不进 `TASKS`/`routing`/`ai.json` 档案**（评审判例同 G1 media 域：
    非 chat 键混进白名单会被 `ai check` 用 chat 端点误探测）；
  - 无需任何 API key（用户已授权的免费档），失败只有一种可读形态：网络/
    服务端不可达或文本被拒 → TTSSynthesisError（脱敏由上层做）。

**产物纪律**：`<文章 stem>.mp3` 落在**文章所在目录**（设计 §6.2 原文），
临时文件 + `os.replace` 原子落盘——中断不留半截 MP3（半截文件会被
`<audio>` 当成完好音频播到末尾，比报错更难察觉）。

**依赖与出口单一性**：`edge-tts` 已在 pyproject 主 dependencies（设计 §6.2 的
`pip install edge-tts` 收编进依赖表），但**本模块是全仓唯一 `import edge_tts`
的地方**（tests/test_tts.py 的 `test_edge_tts_single_egress` 断言面），且导入
发生在**调用期**——源码目录未 pip install -e 时抛 TTSUnavailableError 给可读
引导，不让整个包因缺一个能力而 import 失败。
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from ...core.content.parser import parse_article
from ...core.tts.script import speech_text
from ...core.tts.voice import looks_like_mp3, normalize_pitch, normalize_rate, validate_voice

# 字幕 Cue 聚合中文/英文断句标点（B6-2：每条字幕 ≤22 字）
_CUE_BREAK_PUNCT = frozenset("。！？!?；;，,、：:")
_TICKS_PER_SECOND = 10_000_000.0

# 合成超时（秒）：TTS 是逐字流式返回，长文（万字级）实测分钟级；给 300s
# 足够覆盖且不让 UI 无限等待。edge_tts.Communicate 的 receive_timeout 是
# **单次分片**的接收超时，与整体时长无关，故本常量只作文档性预算说明。
SYNTHESIS_BUDGET_SECONDS = 300


class TTSServiceError(ValueError):
    """业务校验错误（可读中文；Studio 转 400 / CLI 退 1）。"""


class TTSUnavailableError(RuntimeError):
    """edge-tts 未安装（可选依赖缺席；给可读安装引导）。"""


class TTSSynthesisError(RuntimeError):
    """合成失败（网络/远端拒绝/产物异常——文本可读，敏感值由上层脱敏）。"""


class TTSRateLimitError(TTSSynthesisError):
    """被端点限流（edge-tts `NoAudioReceived`）——有声书据此退避而非狂重试。

    TierC-03 §4.3：`NoAudioReceived` / 连接被丢 → 指数退避 1/2/4 s；连续 3 次
    仍失败 → job 置 `rate_limited`（暂停而非失败）。本类是「可退避」与
    「其余合成失败」的判别位（止于 tts_service；上层无需 import edge_tts）。
    """

    code = "RATE_LIMITED"


def _import_edge_tts() -> Any:
    """调用期导入 edge-tts（本模块是全仓唯一导入点；缺席给安装引导）。"""
    try:
        import edge_tts  # noqa: PLC0415 - 调用期导入：缺席时给可读引导而非 import 失败
    except ImportError as exc:  # pragma: no cover - 依赖已入 pyproject；此路兜源码目录
        raise TTSUnavailableError(
            "edge-tts 未安装：pip install edge-tts（微软免费 TTS，零 API key）"
        ) from exc
    return edge_tts


def mp3_path_for(article_path: str | Path) -> Path:
    """朗读产物路径：与文章同目录的 `<stem>.mp3`（设计 §6.2）。"""
    path = Path(article_path)
    return path.with_suffix(".mp3")


def synthesize(
    article_text: str,
    voice: str | None = None,
    rate: str | None = None,
    *,
    out_path: str | Path,
) -> dict[str, Any]:
    """朗读一段纯文本 → MP3 落 `out_path`（原子替换），返回产物摘要。

    - voice/rate 经 core.tts.voice 白名单与形态校验（越界零网络即拒）；
    - 空白文本 → TTSServiceError（远端对空文本会给零字节音频，那比报错难查）；
    - 合成异常 → TTSSynthesisError（保留原文以便定位，脱敏归上层）；
    - 产物不以 MP3 帧同步字开头 → TTSSynthesisError（防错误页存成 .mp3）。
    """
    text = (article_text or "").strip()
    if not text:
        raise TTSServiceError("朗读文本为空（整篇只有代码块/表格/图片时无话可读）")
    voice_name = validate_voice(voice)
    rate_str = normalize_rate(rate)

    edge_tts = _import_edge_tts()
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    try:
        communicate = edge_tts.Communicate(text, voice_name, rate=rate_str)
        communicate.save_sync(str(tmp))
        _assert_mp3(tmp)
        os.replace(tmp, target)
    except TTSSynthesisError:
        tmp.unlink(missing_ok=True)
        raise
    except BaseException as exc:
        tmp.unlink(missing_ok=True)
        raise TTSSynthesisError(
            f"语音合成失败（voice={voice_name} rate={rate_str}）：{exc}"
        ) from exc
    return {
        "output": str(target),
        "voice": voice_name,
        "rate": rate_str,
        "bytes": target.stat().st_size,
        "chars": len(text),
    }


def _assert_mp3(path: Path) -> None:
    """产物魔数复核：必须是 MP3 帧同步字或 ID3 头（零字节也拒）。"""
    try:
        head = path.read_bytes()[:4]
    except OSError as exc:
        raise TTSSynthesisError(f"合成产物不可读：{exc}") from exc
    if not looks_like_mp3(head):
        if not head:
            raise TTSSynthesisError("合成产物为空（远端未返回音频数据）")
        raise TTSSynthesisError(
            f"合成产物不是 MP3（头部字节 {head.hex()}）——远端可能返回了错误页"
        )


def _collect_stream_chunks(communicate: Any) -> list[dict[str, Any]]:
    """收集 edge_tts.Communicate 流式分片（优先 stream_sync，兼容仅实现 async stream 的假件）。"""
    if hasattr(communicate, "stream_sync"):
        return list(communicate.stream_sync())

    async def _drain() -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        async for chunk in communicate.stream():
            items.append(chunk)
        return items

    return asyncio.run(_drain())


def _reattach_punctuation(
    words: list[dict[str, Any]],
    source_text: str,
) -> list[dict[str, Any]]:
    """edge-tts WordBoundary 会丢弃中文/英文标点；按原文游标补回紧随词后的标点，避免去标点粘连。"""
    if not words or not source_text:
        return words
    out: list[dict[str, Any]] = []
    pos = 0
    n = len(source_text)
    for w in words:
        piece = str(w.get("text") or "").strip()
        if not piece:
            continue
        idx = source_text.find(piece, pos)
        if idx >= 0:
            end = idx + len(piece)
            punct = ""
            while end < n and source_text[end] in _CUE_BREAK_PUNCT:
                punct += source_text[end]
                end += 1
            pos = end
            if punct and not piece.endswith(punct):
                piece = piece + punct
        out.append({**w, "text": piece})
    return out


def _split_text_cues(text: str, duration_s: float, max_cue_chars: int = 22) -> list[dict[str, Any]]:
    """无 Boundary 事件时的兜底分句字幕：按标点与 18–22 字上限均匀切分，避免单行截断。"""
    limit = max(6, int(max_cue_chars))
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    parts: list[str] = []
    buf = ""
    for ch in cleaned:
        buf += ch
        if ch in _CUE_BREAK_PUNCT and len(buf) >= max(4, limit // 2):
            parts.append(buf.strip())
            buf = ""
        elif len(buf) >= limit:
            parts.append(buf.strip())
            buf = ""
    if buf.strip():
        parts.append(buf.strip())
    total_chars = sum(len(p) for p in parts) or 1
    cues: list[dict[str, Any]] = []
    cursor = 0.0
    for i, p in enumerate(parts, start=1):
        seg = max(0.2, duration_s * len(p) / total_chars)
        end_s = duration_s if i == len(parts) else min(duration_s, cursor + seg)
        cues.append({
            "index": i,
            "start_s": round(cursor, 3),
            "end_s": round(max(end_s, cursor + 0.05), 3),
            "text": p,
        })
        cursor = end_s
    return cues


def _aggregate_word_cues(
    words: list[dict[str, Any]],
    *,
    max_cue_chars: int = 22,
    source_text: str = "",
) -> list[dict[str, Any]]:
    """将 WordBoundary 词级时间戳按中文/英文标点与字数上限聚合成字幕 Cue 列表。"""
    if source_text:
        words = _reattach_punctuation(words, source_text)
    cues: list[dict[str, Any]] = []
    buf_text = ""
    buf_start: float | None = None
    buf_end: float = 0.0

    def _flush() -> None:
        nonlocal buf_text, buf_start, buf_end
        cleaned = buf_text.strip()
        if cleaned and buf_start is not None:
            cues.append(
                {
                    "index": len(cues) + 1,
                    "start_s": round(buf_start, 3),
                    "end_s": round(max(buf_end, buf_start + 0.05), 3),
                    "text": cleaned,
                }
            )
        buf_text = ""
        buf_start = None
        buf_end = 0.0

    limit = max(6, int(max_cue_chars))
    for w in words:
        piece = str(w.get("text") or "").strip()
        if not piece:
            continue
        start_s = float(w.get("start_s", 0.0))
        end_s = float(w.get("end_s", start_s))

        # 两个英文词之间补空格；中文直接拼接
        sep = " " if (buf_text and buf_text[-1].isascii() and piece[0].isascii() and buf_text[-1].isalnum() and piece[0].isalnum()) else ""
        if buf_text and len(buf_text) + len(sep) + len(piece) > limit:
            _flush()
            sep = ""
        if buf_start is None:
            buf_start = start_s
        buf_text += sep + piece
        buf_end = max(buf_end, end_s)

        if piece[-1] in _CUE_BREAK_PUNCT and len(buf_text) >= max(4, limit // 3):
            _flush()

    _flush()
    return cues


def synthesize_timed(
    article_text: str,
    voice: str | None = None,
    rate: str | None = None,
    *,
    out_path: str | Path,
    max_cue_chars: int = 22,
) -> dict[str, Any]:
    """B6-2 带时间戳 TTS 合成（全仓唯一 `import edge_tts` 出口）。

    使用 `Communicate(text, voice, rate=rate, boundary="WordBoundary")` 流式采集
    音频帧与词级时间戳，按中文标点聚合为每条 ≤22 字的字幕 `cues`，原子写盘
    `out_path` 并复核 MP3 魔数。
    """
    text = (article_text or "").strip()
    if not text:
        raise TTSServiceError("朗读文本为空（整篇只有代码块/表格/图片时无话可读）")
    voice_name = validate_voice(voice)
    rate_str = normalize_rate(rate)

    edge_tts = _import_edge_tts()
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")

    audio_buf = bytearray()
    words: list[dict[str, Any]] = []
    sentences: list[dict[str, Any]] = []

    try:
        try:
            communicate = edge_tts.Communicate(
                text, voice_name, rate=rate_str, boundary="WordBoundary"
            )
        except TypeError:
            # 兼容不接受 boundary 参数的旧假件/老版本
            communicate = edge_tts.Communicate(text, voice_name, rate=rate_str)

        if hasattr(communicate, "stream_sync") or hasattr(communicate, "stream"):
            for chunk in _collect_stream_chunks(communicate):
                ctype = chunk.get("type")
                if ctype == "audio":
                    data = chunk.get("data") or b""
                    if isinstance(data, (bytes, bytearray)):
                        audio_buf.extend(data)
                elif ctype in ("WordBoundary", "SentenceBoundary"):
                    offset_s = float(chunk.get("offset", 0)) / _TICKS_PER_SECOND
                    dur_s = float(chunk.get("duration", 0)) / _TICKS_PER_SECOND
                    entry = {
                        "text": str(chunk.get("text") or ""),
                        "start_s": round(offset_s, 3),
                        "end_s": round(offset_s + max(0.0, dur_s), 3),
                    }
                    if ctype == "WordBoundary":
                        words.append(entry)
                    else:
                        sentences.append(entry)
            tmp.write_bytes(bytes(audio_buf))
        else:
            communicate.save_sync(str(tmp))

        _assert_mp3(tmp)
        os.replace(tmp, target)
    except TTSSynthesisError:
        tmp.unlink(missing_ok=True)
        raise
    except BaseException as exc:
        tmp.unlink(missing_ok=True)
        raise TTSSynthesisError(
            f"带时间戳语音合成失败（voice={voice_name} rate={rate_str}）：{exc}"
        ) from exc

    timing_source = words if words else sentences
    cues = _aggregate_word_cues(timing_source, max_cue_chars=max_cue_chars, source_text=text)
    if cues:
        duration_s = round(max(c["end_s"] for c in cues), 3)
    else:
        # 若远端或测试假件未产出任何 Boundary 事件，按语速保守估时并按标点/字数切分多条字幕
        duration_s = round(max(1.0, len(text) / 4.5), 3)
        cues = _split_text_cues(text, duration_s, max_cue_chars=max_cue_chars)

    return {
        "output": str(target),
        "voice": voice_name,
        "rate": rate_str,
        "bytes": target.stat().st_size,
        "chars": len(text),
        "duration_s": duration_s,
        "words": words,
        "cues": cues,
    }


def synthesize_article(
    article_path: str | Path,
    voice: str | None = None,
    rate: str | None = None,
) -> dict[str, Any]:
    """文章 → 朗读脚本 → MP3（CLI `musespiral tts` 与 Studio job 共用入口）。

    解析走 `core.content.parser.parse_article`（与发布链同一解析器），脚本
    抽取走 `core.tts.script.speech_text`（代码/表格/图片不读）。
    """
    path = Path(article_path)
    if not path.is_file():
        raise TTSServiceError(f"文章不存在: {path}")
    from ...config import home_dir
    if (home_dir() / "tts.json").is_file():
        from .tts_provider_service import synthesize_with_fallback
        return synthesize_with_fallback(path, voice, rate)
    script = speech_text(parse_article(path))
    return synthesize(script, voice, rate, out_path=mp3_path_for(path))


def synthesize_line(
    text: str,
    *,
    voice: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
    volume: str = "+0%",
    out_path: str | Path,
) -> dict[str, Any]:
    """按**行**合成一段文本 → MP3 落 `out_path`，返回 `{duration_s, ...}`。

    TierC-03 §4.3：有声书以行为合成与缓存粒度，本函数是**唯一**行级合成
    出口（`import edge_tts` 仍只在本模块；audiobook_service 只调它）。带
    `pitch` 与 `volume`（同音色加 `+15Hz` 派生年轻角色的落点）。

    - voice/rate/pitch 经 `core.tts.voice` 白名单与形态校验（越界零网络即拒）；
    - 空白文本 → TTSServiceError（远端对空文本返回零字节音频）；
    - 合成异常 → TTSSynthesisError（保留可读形态）；
    - 产物不以 MP3 帧同步字开头 → TTSSynthesisError（防错误页存成 .mp3）。

    `duration_s` 取流式 `SentenceBoundary` 实长；无边界事件时按字数保守估时。
    """
    body = (text or "").strip()
    if not body:
        raise TTSServiceError("朗读文本为空（空行不合成）")
    voice_name = validate_voice(voice)
    rate_str = normalize_rate(rate)
    pitch_str = normalize_pitch(pitch)
    volume_str = normalize_rate(volume) if volume != "+0%" else "+0%"

    edge_tts = _import_edge_tts()
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")

    audio_buf = bytearray()
    last_end_s = 0.0
    try:
        try:
            communicate = edge_tts.Communicate(
                body, voice_name, rate=rate_str, volume=volume_str, pitch=pitch_str,
                boundary="SentenceBoundary",
            )
        except TypeError:
            communicate = edge_tts.Communicate(
                body, voice_name, rate=rate_str, volume=volume_str, pitch=pitch_str,
            )
        if hasattr(communicate, "stream_sync") or hasattr(communicate, "stream"):
            for chunk in _collect_stream_chunks(communicate):
                ctype = chunk.get("type")
                if ctype == "audio":
                    data = chunk.get("data") or b""
                    if isinstance(data, (bytes, bytearray)):
                        audio_buf.extend(data)
                elif ctype in ("WordBoundary", "SentenceBoundary"):
                    offset_s = float(chunk.get("offset", 0)) / _TICKS_PER_SECOND
                    dur_s = float(chunk.get("duration", 0)) / _TICKS_PER_SECOND
                    last_end_s = max(last_end_s, offset_s + max(0.0, dur_s))
            tmp.write_bytes(bytes(audio_buf))
        else:
            communicate.save_sync(str(tmp))
        _assert_mp3(tmp)
        os.replace(tmp, target)
    except TTSSynthesisError:
        tmp.unlink(missing_ok=True)
        raise
    except BaseException as exc:
        tmp.unlink(missing_ok=True)
        if exc.__class__.__name__ == "NoAudioReceived":
            raise TTSRateLimitError(
                f"行级语音合成被限流（voice={voice_name}）：{exc}"
            ) from exc
        raise TTSSynthesisError(
            f"行级语音合成失败（voice={voice_name} rate={rate_str} pitch={pitch_str}）：{exc}"
        ) from exc

    duration_s = round(last_end_s, 3) if last_end_s > 0 else round(max(1.0, len(body) / 4.5), 3)
    return {
        "output": str(target),
        "voice": voice_name,
        "rate": rate_str,
        "pitch": pitch_str,
        "volume": volume_str,
        "bytes": target.stat().st_size,
        "chars": len(body),
        "duration_s": duration_s,
    }


__all__ = [
    "SYNTHESIS_BUDGET_SECONDS",
    "TTSRateLimitError",
    "TTSServiceError",
    "TTSSynthesisError",
    "TTSUnavailableError",
    "mp3_path_for",
    "synthesize",
    "synthesize_article",
    "synthesize_line",
    "synthesize_timed",
]
