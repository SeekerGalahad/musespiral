"""文章 → 双人对话播客合成服务（Wave 2 · Phase 2A，L2 Service）。

流程：解析文章 → 生成双人对谈脚本（`chat_policed(task="podcast_script")` 或无 AI 确定性兜底）
→ 逐轮双声线合成（严格复用 `tts_service.synthesize_line` 守住全仓唯一 TTS 出口，支持
`local_http` 降级）→ 经 `infra.video_encode.concat_audio_with_gaps` 拼接为单一 MP3
→ 原子落盘 `<stem>.podcast/{script.json, podcast.mp3, transcript.md}`。
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping

from ...config import home_dir
from ...core.content.parser import article_body_sha256, parse_article
from ...core.tts import podcast as pod_core
from ...core.tts.voice import looks_like_mp3, normalize_rate, validate_voice
from ...infra.ai import AIError, ai_configured
from ...infra.ai.gateway import chat_policed
from ...infra.storage.filesystem import atomic_write_bytes
from ...infra.tts_local import LocalTTSError, synthesize_local_http
from ...infra.video_encode import MissingToolError, VideoEncodeError, concat_audio_with_gaps
from . import tts_provider_service, tts_service

ChatFn = Callable[..., str]
TTSLineFn = Callable[..., Mapping[str, Any]]
ConcatFn = Callable[[list[tuple[Path, float]], Path], Path]
ProgressCb = Callable[[int, int, str], None]

PODCAST_DIR_SUFFIX = ".podcast"
SCRIPT_JSON_NAME = "script.json"
AUDIO_MP3_NAME = "podcast.mp3"
TRANSCRIPT_MD_NAME = "transcript.md"

# F45 方言守门纳管模板（严禁出现任何厂商或模型名）
PODCAST_SCRIPT_PROMPT_TEMPLATE = (
    "将以下文章改写为一期自然流畅的双人播客对谈脚本，由主讲人（host）和追问者（guest）交替对话。\n"
    "要求：\n"
    "1. 保留文章核心论点、案例与反常识洞见，口语化表达，避免书面腔；\n"
    "2. 追问者负责提出读者常见疑问、反例或追问细节，主讲人负责拆解与总结；\n"
    "3. 控制在 8 到 24 轮对话之间，每轮 40 到 220 字；\n"
    "4. 仅输出 JSON 数组，每项包含 speaker (\"host\" 或 \"guest\")、text、pause_ms (200-800)。\n\n"
    "标题：{title}\n"
    "正文：\n{body}\n"
)


class PodcastError(ValueError):
    """播客生成业务校验或前置依赖错误。"""


def podcast_dir(article_path: str | Path) -> Path:
    p = Path(article_path)
    return p.parent / f"{p.stem}{PODCAST_DIR_SUFFIX}"


def script_json_path(article_path: str | Path) -> Path:
    return podcast_dir(article_path) / SCRIPT_JSON_NAME


def podcast_mp3_path(article_path: str | Path) -> Path:
    return podcast_dir(article_path) / AUDIO_MP3_NAME


def transcript_md_path(article_path: str | Path) -> Path:
    return podcast_dir(article_path) / TRANSCRIPT_MD_NAME


def _extract_sections(article_path: Path) -> tuple[str, list[tuple[str, list[str]]]]:
    parsed = parse_article(article_path)
    title = str(parsed.metadata.get("title") or article_path.stem)
    sections: list[tuple[str, list[str]]] = []
    cur_title = ""
    cur_paras: list[str] = []
    for block in parsed.blocks:
        btype = block.get("type")
        if btype == "heading" and int(block.get("level", 2)) <= 2:
            if cur_title or cur_paras:
                sections.append((cur_title, cur_paras))
            cur_title = str(block.get("text") or "").strip()
            cur_paras = []
        elif btype == "paragraph":
            txt = str(block.get("text") or "").strip()
            if txt:
                cur_paras.append(txt)
        elif btype == "list":
            items = [str(it).strip() for it in block.get("items", []) if str(it).strip()]
            if items:
                cur_paras.append("；".join(items[:4]))
        elif btype == "quote":
            txt = str(block.get("text") or "").strip()
            if txt:
                cur_paras.append(txt)
    if cur_title or cur_paras:
        sections.append((cur_title, cur_paras))
    return title, sections


def build_podcast_script(
    article_path: str | Path,
    *,
    mode: str = "ai",
    chat_fn: ChatFn | None = None,
) -> dict[str, Any]:
    """根据文章生成双人播客对谈脚本（AI 优先，不可用时自动降级确定性对谈）。"""
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")
    title, sections = _extract_sections(art)
    used_mode = "deterministic"
    fallback_reason = ""
    turns: list[dict[str, Any]] | None = None

    if mode == "ai":
        if chat_fn is not None or ai_configured("podcast_script"):
            raw_body = art.read_text(encoding="utf-8")[:12000]
            prompt = PODCAST_SCRIPT_PROMPT_TEMPLATE.format(title=title, body=raw_body)
            try:
                res = chat_policed(
                    [{"role": "user", "content": prompt}],
                    task="podcast_script",
                    cache=False,
                    template=PODCAST_SCRIPT_PROMPT_TEMPLATE,
                    chat_fn=chat_fn,
                )
                turns = pod_core.parse_ai_podcast_script(str(res.get("text") or ""))
                if turns:
                    used_mode = "ai"
                else:
                    fallback_reason = "AI 返回格式不可解析，已自动降级为确定性双人对谈"
            except AIError as exc:
                fallback_reason = f"AI 不可用，已自动降级为确定性双人对谈: {exc}"
        else:
            fallback_reason = "AI 未配置，已自动降级为确定性双人对谈"

    if not turns:
        turns = pod_core.build_deterministic_turns(title, sections)

    return {
        "schema_version": pod_core.SCHEMA_VERSION,
        "title": title,
        "mode": used_mode,
        "fallback_reason": fallback_reason,
        "turns": turns,
        "estimated_duration_s": pod_core.estimate_duration_s(turns),
    }


def _synth_turn_default(
    text: str,
    *,
    voice: str,
    rate: str,
    out_path: Path,
) -> Mapping[str, Any]:
    """单轮语音合成：优先 `tts_service.synthesize_line`，若配置了 `local_http` 则失败自动降级。"""
    try:
        return tts_service.synthesize_line(text, voice=voice, rate=rate, out_path=out_path)
    except (tts_service.TTSUnavailableError, tts_service.TTSSynthesisError) as primary_err:
        if not (home_dir() / "tts.json").is_file():
            raise
        cfg = tts_provider_service.load_tts_config()
        if "local_http" not in (cfg.backend, *cfg.fallback_order):
            raise
        try:
            raw = synthesize_local_http(
                text, cfg.local_base_url, cfg.local_model, cfg.local_voice, cfg.timeout_s
            )
            if not looks_like_mp3(raw):
                raise tts_service.TTSSynthesisError("本地语音返回的不是合法 MP3")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(out_path, raw)
            return {
                "output": str(out_path),
                "voice": cfg.local_voice,
                "rate": "+0%",
                "bytes": out_path.stat().st_size,
                "chars": len(text),
                "duration_s": round(max(1.0, len(text) / pod_core.CHARS_PER_SECOND), 3),
                "degraded": True,
            }
        except LocalTTSError as local_err:
            raise tts_service.TTSSynthesisError(
                f"主语音与本地语音均合成失败：{primary_err}；{local_err}"
            ) from local_err


def podcast_status(article_path: str | Path, *, root: Path | None = None) -> dict[str, Any]:
    """只读查询文章对应的双人播客生成状态与产物路径。"""
    art = Path(article_path)
    s_path = script_json_path(art)
    a_path = podcast_mp3_path(art)
    t_path = transcript_md_path(art)
    meta: dict[str, Any] = {}
    if s_path.is_file():
        try:
            meta = json.loads(s_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    turns = meta.get("turns") if isinstance(meta.get("turns"), list) else []

    def _rel_str(p: Path) -> str:
        if not p.is_file():
            return ""
        if root is not None:
            try:
                return p.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                pass
        return p.name

    return {
        "ok": True,
        "has_script": s_path.is_file(),
        "has_audio": a_path.is_file(),
        "turns_count": len(turns),
        "turns": turns,
        "duration_s": float(meta.get("duration_s") or meta.get("estimated_duration_s") or 0.0),
        "bytes": a_path.stat().st_size if a_path.is_file() else 0,
        "mode": str(meta.get("mode") or ""),
        "host_voice": str(meta.get("host_voice") or pod_core.DEFAULT_HOST_VOICE),
        "guest_voice": str(meta.get("guest_voice") or pod_core.DEFAULT_GUEST_VOICE),
        "audio_rel": _rel_str(a_path),
        "transcript_rel": _rel_str(t_path),
    }


def _normalize_custom_turns(raw_turns: list[Any]) -> list[dict[str, Any]]:
    """校验并归一化用户编辑后的双人播客对话轮次。"""
    out: list[dict[str, Any]] = []
    for item in raw_turns:
        if not isinstance(item, Mapping):
            continue
        speaker = str(item.get("speaker") or "host").strip().lower()
        if speaker not in ("host", "guest"):
            speaker = "host"
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        try:
            pause_ms = int(item.get("pause_ms", pod_core.DEFAULT_PAUSE_MS))
        except (TypeError, ValueError):
            pause_ms = pod_core.DEFAULT_PAUSE_MS
        pause_ms = max(100, min(3000, pause_ms))
        out.append({"speaker": speaker, "text": text, "pause_ms": pause_ms})
    return out


def render_podcast(
    article_path: str | Path,
    *,
    host_voice: str | None = None,
    guest_voice: str | None = None,
    rate: str | None = None,
    mode: str = "ai",
    stage: str = "full",
    turns: list[dict[str, Any]] | None = None,
    chat_fn: ChatFn | None = None,
    tts_fn: TTSLineFn | None = None,
    concat_fn: ConcatFn | None = None,
    progress_cb: ProgressCb | None = None,
) -> dict[str, Any]:
    """生成双人播客脚本、逐轮合成双声线并拼接落盘 MP3 + 逐字稿。

    Phase 5B (HR-04) 支持两阶段脚本先审后合：
      - `stage="script"`：仅生成（或保存传入的 `turns`）并落盘 `script.json` + `transcript.md`，不调用 TTS/FFmpeg；
      - `stage="audio"`：读取传入 `turns` 或既有 `script.json`，执行双声线合成与拼接；
      - `stage="full"`（默认）：端到端一次完成（若传入 `turns` 则跳过脚本生成直接合成）。
    """
    art = Path(article_path)
    if not art.is_file():
        raise FileNotFoundError(f"文章不存在: {art}")
    stage_norm = str(stage or "full").strip().lower()
    if stage_norm not in ("full", "script", "audio"):
        raise PodcastError(f"不支持的播客阶段 stage: {stage!r}（可选: full / script / audio）")
    from .. import style_dna_service

    resolved_dna = style_dna_service.resolve_style_dna_for_article(art)
    p_defaults = (resolved_dna.get("podcast_defaults") or {}) if isinstance(resolved_dna, dict) else {}
    resolved_dna_id = str(resolved_dna.get("id") or "") if isinstance(resolved_dna, dict) else ""
    eff_host = host_voice or str(p_defaults.get("host_voice") or "").strip() or pod_core.DEFAULT_HOST_VOICE
    eff_guest = guest_voice or str(p_defaults.get("guest_voice") or "").strip() or pod_core.DEFAULT_GUEST_VOICE
    eff_rate = rate if rate is not None else (str(p_defaults.get("rate") or "").strip() or None)
    h_voice = validate_voice(eff_host)
    g_voice = validate_voice(eff_guest)
    rate_str = normalize_rate(eff_rate)

    parsed_art = parse_article(art)
    art_title = str(parsed_art.metadata.get("title") or art.stem)
    source_sha = article_body_sha256(parsed_art.raw_body)

    script_mode = mode
    fallback_reason = ""
    effective_turns: list[dict[str, Any]]

    if turns is not None:
        effective_turns = _normalize_custom_turns(turns)
        script_mode = "edited"
    elif stage_norm == "audio":
        s_path = script_json_path(art)
        if not s_path.is_file():
            raise PodcastError("尚未生成播客脚本（请先生成脚本或传入 turns）")
        try:
            saved = json.loads(s_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PodcastError(f"读取既有播客脚本失败: {exc}") from exc
        raw_saved = saved.get("turns") if isinstance(saved, dict) else None
        effective_turns = _normalize_custom_turns(raw_saved if isinstance(raw_saved, list) else [])
        script_mode = str(saved.get("mode") or mode) if isinstance(saved, dict) else mode
        fallback_reason = str(saved.get("fallback_reason") or "") if isinstance(saved, dict) else ""
    else:
        script_data = build_podcast_script(art, mode=mode, chat_fn=chat_fn)
        art_title = script_data["title"]
        script_mode = script_data["mode"]
        fallback_reason = script_data["fallback_reason"]
        effective_turns = script_data["turns"]

    if not effective_turns:
        raise PodcastError("文章内容过短，未能生成有效播客对谈轮次")

    out_dir = podcast_dir(art)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 阶段 1：仅生成/保存可编辑脚本，零 TTS 消耗
    if stage_norm == "script":
        est_dur = pod_core.estimate_duration_s(effective_turns)
        payload = {
            "schema_version": pod_core.SCHEMA_VERSION,
            "title": art_title,
            "mode": script_mode,
            "fallback_reason": fallback_reason,
            "host_voice": h_voice,
            "guest_voice": g_voice,
            "rate": rate_str,
            "estimated_duration_s": est_dur,
            "source_sha256": source_sha,
            "turns": effective_turns,
        }
        atomic_write_bytes(
            script_json_path(art),
            (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        transcript = pod_core.render_transcript_md(art_title, effective_turns)
        atomic_write_bytes(transcript_md_path(art), transcript.encode("utf-8"))
        return {
            "ok": True,
            "stage": "script",
            "mode": script_mode,
            "fallback_reason": fallback_reason,
            "turns_count": len(effective_turns),
            "turns": effective_turns,
            "duration_s": est_dur,
            "bytes": 0,
            "host_voice": h_voice,
            "guest_voice": g_voice,
            "rate": rate_str,
            "style_dna_id": resolved_dna_id or None,
            "audio_path": "",
            "script_path": str(script_json_path(art)),
            "transcript_path": str(transcript_md_path(art)),
        }

    synth = tts_fn or _synth_turn_default
    concat = concat_fn or concat_audio_with_gaps

    tmp_dir = Path(tempfile.mkdtemp(prefix=".podcast_turns_", dir=str(out_dir)))
    items: list[tuple[Path, float]] = []
    cursor_s = 0.0
    try:
        for idx, turn in enumerate(effective_turns, start=1):
            voice = h_voice if turn["speaker"] == "host" else g_voice
            turn_mp3 = tmp_dir / f"t{idx:03d}.mp3"
            info = synth(turn["text"], voice=voice, rate=rate_str, out_path=turn_mp3)
            dur = float(info.get("duration_s") or max(1.0, len(turn["text"]) / pod_core.CHARS_PER_SECOND))
            pause_s = round(float(turn.get("pause_ms", pod_core.DEFAULT_PAUSE_MS)) / 1000.0, 3)
            turn["start_s"] = round(cursor_s, 3)
            turn["end_s"] = round(cursor_s + dur, 3)
            cursor_s += dur + pause_s
            items.append((turn_mp3, pause_s))
            if progress_cb is not None:
                progress_cb(idx, len(effective_turns), turn["speaker"])

        final_mp3 = podcast_mp3_path(art)
        try:
            concat(items, final_mp3)
        except MissingToolError as exc:
            raise PodcastError(f"缺 ffmpeg，无法拼接双人播客音频: {exc}") from exc
        except VideoEncodeError as exc:
            raise PodcastError(f"播客音频拼接失败: {exc}") from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    payload = {
        "schema_version": pod_core.SCHEMA_VERSION,
        "title": art_title,
        "mode": script_mode,
        "fallback_reason": fallback_reason,
        "host_voice": h_voice,
        "guest_voice": g_voice,
        "rate": rate_str,
        "duration_s": round(cursor_s, 2),
        "source_sha256": source_sha,
        "turns": effective_turns,
    }
    atomic_write_bytes(
        script_json_path(art),
        (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    transcript = pod_core.render_transcript_md(art_title, effective_turns)
    atomic_write_bytes(transcript_md_path(art), transcript.encode("utf-8"))

    return {
        "ok": True,
        "stage": stage_norm,
        "mode": script_mode,
        "fallback_reason": fallback_reason,
        "turns_count": len(effective_turns),
        "turns": effective_turns,
        "duration_s": payload["duration_s"],
        "bytes": podcast_mp3_path(art).stat().st_size,
        "host_voice": h_voice,
        "guest_voice": g_voice,
        "rate": rate_str,
        "style_dna_id": resolved_dna_id or None,
        "audio_path": str(podcast_mp3_path(art)),
        "script_path": str(script_json_path(art)),
        "transcript_path": str(transcript_md_path(art)),
    }


__all__ = [
    "AUDIO_MP3_NAME",
    "PODCAST_DIR_SUFFIX",
    "PODCAST_SCRIPT_PROMPT_TEMPLATE",
    "PodcastError",
    "SCRIPT_JSON_NAME",
    "TRANSCRIPT_MD_NAME",
    "build_podcast_script",
    "podcast_dir",
    "podcast_mp3_path",
    "podcast_status",
    "render_podcast",
    "script_json_path",
    "transcript_md_path",
]
