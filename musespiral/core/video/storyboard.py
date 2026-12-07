"""B6-2 确定性文章→讲解视频分镜切卡（L1 Domain 纯层，零 I/O 库）。

设计正典：docs/项目方案/musespiral/musespiral-AB演进-03-TierB2多Agent编审与多模态扇出设计-2026-12-03.md §4.2

核心纪律：
  - 复用 `core/content/parser.py:parse_article` 与 `core/tts/script.py:strip_markup`；
  - 按 H2 切节、废弃 `_merge_sections`，按画幅字数/要点容量分页，保证每张卡不溢出；
  - 代码块/无朗读文本卡片走估时停留 `silent_duration_s = clamp(chars / 4.0, 3.0, 30.0)`，
    纯代码块文章绝不因空朗读文本崩溃；
  - 未进片元素（表格、外图、嵌入视频块等）显式写入 `unmapped`，不静默丢弃；
  - `storyboard.json` 预留 `start_s` / `duration_s` / `words` / `cues` 字段对齐未来 `hyperframes` 升级。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from ..content.parser import ParsedArticle
from ..tts.script import strip_markup
from ..visual.cards.templates import RATIOS

# Track B V1 支持的视频画幅（与 templates.RATIOS 同源）
VIDEO_RATIOS: dict[str, tuple[int, int]] = {
    "16:9": RATIOS["16:9"],
    "9:16": RATIOS["9:16"],
}

# 卡间默认静音间隙（秒，设计 §4.2.2）
DEFAULT_INTER_SLIDE_GAP_S = 0.4

# 不同画幅下的单卡视觉文本容量上限（汉字/等效字符数与要点条数）
_SLIDE_CHAR_BUDGET: dict[str, int] = {
    "16:9": 180,
    "9:16": 150,
}
_SLIDE_BULLET_BUDGET: dict[str, int] = {
    "16:9": 4,
    "9:16": 4,
}
_MAX_CODE_LINES = 14
_MAX_CODE_CHARS = 520

# SRT 时间轴解析（与 plugins_builtin/subtitle 同口径，L1 纯层独立可用）
_SRT_TIME_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
    r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_IMG_ALT_RE = re.compile(r'alt="([^"]*)"', re.IGNORECASE)
_IMG_SRC_RE = re.compile(r'src="([^"]*)"', re.IGNORECASE)


@dataclass
class SubtitleCue:
    """单条字幕 Cue（时间单位：秒）。"""

    index: int
    start_s: float
    end_s: float
    text: str
    slide_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start_s": round(self.start_s, 3),
            "end_s": round(self.end_s, 3),
            "text": self.text,
            "slide_id": self.slide_id,
        }


@dataclass
class StoryboardSlide:
    """单张讲解视频幻灯片分镜。"""

    slide_id: str
    index: int
    kind: str  # "cover" | "content" | "code" | "ending"
    title: str
    subtitle: str = ""
    paragraphs: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    code: str = ""
    code_lang: str = ""
    tags: list[str] = field(default_factory=list)
    speech_text: str = ""
    silent_duration_s: float = 0.0
    section_title: str = ""
    start_s: float = 0.0
    duration_s: float = 0.0
    words: list[dict[str, Any]] = field(default_factory=list)
    cues: list[dict[str, Any]] = field(default_factory=list)
    base_image: str = ""
    audio_file: str = ""
    overflow_warn: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "slide_id": self.slide_id,
            "index": self.index,
            "kind": self.kind,
            "title": self.title,
            "subtitle": self.subtitle,
            "paragraphs": list(self.paragraphs),
            "bullets": list(self.bullets),
            "code": self.code,
            "code_lang": self.code_lang,
            "tags": list(self.tags),
            "speech_text": self.speech_text,
            "silent_duration_s": round(self.silent_duration_s, 3),
            "section_title": self.section_title,
            "start_s": round(self.start_s, 3),
            "duration_s": round(self.duration_s, 3),
            "words": list(self.words),
            "cues": list(self.cues),
            "base_image": self.base_image,
            "audio_file": self.audio_file,
            "overflow_warn": self.overflow_warn,
        }


@dataclass
class Storyboard:
    """整篇文章的确定性讲解视频分镜清单。"""

    schema_version: int = 1
    article: str = ""
    title: str = ""
    ratio: str = "16:9"
    size: tuple[int, int] = (1920, 1080)
    theme: str = "lapis"
    inter_slide_gap_s: float = DEFAULT_INTER_SLIDE_GAP_S
    total_duration_s: float = 0.0
    renderer: str = ""
    slides: list[StoryboardSlide] = field(default_factory=list)
    unmapped: list[dict[str, Any]] = field(default_factory=list)
    chapters: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "article": self.article,
            "title": self.title,
            "ratio": self.ratio,
            "size": [self.size[0], self.size[1]],
            "theme": self.theme,
            "inter_slide_gap_s": round(self.inter_slide_gap_s, 3),
            "total_duration_s": round(self.total_duration_s, 3),
            "renderer": self.renderer,
            "slides": [s.to_dict() for s in self.slides],
            "unmapped": list(self.unmapped),
            "chapters": list(self.chapters),
        }


def estimate_silent_duration(chars: int) -> float:
    """无朗读文本卡片（如纯代码块）的确定性停留时长：clamp(chars / 4.0, 3.0, 30.0)。"""
    raw = max(0, int(chars)) / 4.0
    return round(max(3.0, min(30.0, raw)), 2)


def _clamp_code(code: str) -> str:
    """截断过长代码块以适配单屏显示，保留可读行数。"""
    lines = code.rstrip().splitlines()
    if len(lines) > _MAX_CODE_LINES:
        lines = lines[:_MAX_CODE_LINES] + ["# ..."]
    joined = "\n".join(lines)
    if len(joined) > _MAX_CODE_CHARS:
        joined = joined[: _MAX_CODE_CHARS - 4].rstrip() + "\n..."
    return joined


def _normalize_tags(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(t).strip().lstrip("#") for t in raw if str(t).strip()][:6]
    if isinstance(raw, str) and raw.strip():
        return [p.strip().lstrip("#") for p in re.split(r"[,，\s]+", raw) if p.strip()][:6]
    return []


def _split_long_paragraph(text: str, max_chars: int) -> list[str]:
    """超长段落按句号/分号拆分为不超过 max_chars 的若干片段，防单卡溢出。"""
    if len(text) <= max_chars:
        return [text]
    sentences = [s for s in re.split(r"(?<=[。！？!?；;])", text) if s.strip()]
    if len(sentences) <= 1:
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        if cur and len(cur) + len(sent) > max_chars:
            chunks.append(cur.strip())
            cur = sent
        else:
            cur += sent
    if cur.strip():
        chunks.append(cur.strip())
    return chunks or [text]


def _flush_content_slide(
    slides: list[StoryboardSlide],
    *,
    section_title: str,
    paragraphs: list[str],
    bullets: list[str],
    code: str = "",
    code_lang: str = "",
    is_first_in_section: bool = False,
    part_no: int = 1,
) -> None:
    if not paragraphs and not bullets and not code:
        return
    is_pure_code = bool(code and not paragraphs and not bullets)
    spoken_parts: list[str] = []
    if not is_pure_code:
        if is_first_in_section and section_title:
            spoken_parts.append(section_title)
        spoken_parts.extend(paragraphs)
        spoken_parts.extend(bullets)
    spoken = "\n".join(p for p in spoken_parts if p.strip()).strip()

    kind = "code" if (code and not spoken) else "content"
    silent_s = 0.0 if spoken else estimate_silent_duration(len(code))
    title = section_title if part_no == 1 else f"{section_title}（{part_no}）"
    slides.append(
        StoryboardSlide(
            slide_id="",
            index=0,
            kind=kind,
            title=title or "正文要点",
            paragraphs=list(paragraphs),
            bullets=list(bullets),
            code=code,
            code_lang=code_lang,
            speech_text=spoken,
            silent_duration_s=silent_s,
            section_title=section_title,
        )
    )


def build_storyboard(
    article: ParsedArticle,
    *,
    article_rel: str = "",
    ratio: str = "16:9",
    theme: str = "lapis",
) -> Storyboard:
    """将 ParsedArticle 确定性切分为讲解视频分镜 Storyboard（零 LLM、零 I/O）。"""
    if ratio not in VIDEO_RATIOS:
        raise ValueError(f"不支持的视频画幅: {ratio!r}（可选: {', '.join(VIDEO_RATIOS)}）")
    size = VIDEO_RATIOS[ratio]
    char_budget = _SLIDE_CHAR_BUDGET[ratio]
    bullet_budget = _SLIDE_BULLET_BUDGET[ratio]

    meta = article.metadata if isinstance(getattr(article, "metadata", None), dict) else {}
    raw_title = str(meta.get("title") or "").strip()
    digest = strip_markup(str(meta.get("digest") or meta.get("subtitle") or ""))
    tags = _normalize_tags(meta.get("tags"))

    # 若 frontmatter 无 title，回退到首个 H1
    blocks = list(getattr(article, "blocks", []) or [])
    if not raw_title:
        for blk in blocks:
            if blk.get("type") == "heading" and int(blk.get("level", 2)) == 1:
                raw_title = strip_markup(str(blk.get("text") or ""))
                break
    title = strip_markup(raw_title) or "知识讲解"

    slides: list[StoryboardSlide] = []
    unmapped: list[dict[str, Any]] = []

    # 1. 封面卡
    cover_speech = "\n".join(p for p in (title, digest) if p).strip()
    slides.append(
        StoryboardSlide(
            slide_id="",
            index=0,
            kind="cover",
            title=title,
            subtitle=digest,
            speech_text=cover_speech,
            silent_duration_s=0.0 if cover_speech else estimate_silent_duration(len(title)),
            section_title=title,
        )
    )

    # 2. 按 H2 分节并按容量分页（不走 _merge_sections）
    current_section = title
    sec_paras: list[str] = []
    sec_bullets: list[str] = []
    sec_chars = 0
    sec_part = 1
    first_slide_in_sec = True

    def _emit_buffer(code_text: str = "", code_lang: str = "") -> None:
        nonlocal sec_paras, sec_bullets, sec_chars, sec_part, first_slide_in_sec
        if not sec_paras and not sec_bullets and not code_text:
            return
        _flush_content_slide(
            slides,
            section_title=current_section,
            paragraphs=sec_paras,
            bullets=sec_bullets,
            code=code_text,
            code_lang=code_lang,
            is_first_in_section=first_slide_in_sec,
            part_no=sec_part,
        )
        sec_paras = []
        sec_bullets = []
        sec_chars = 0
        sec_part += 1
        first_slide_in_sec = False

    for blk_idx, blk in enumerate(blocks):
        btype = blk.get("type")
        if btype == "heading":
            level = int(blk.get("level", 2))
            htext = strip_markup(str(blk.get("text") or ""))
            if not htext:
                continue
            if level == 1 and htext == title:
                continue  # 已在封面卡呈现
            if level <= 2:
                _emit_buffer()
                current_section = htext
                sec_part = 1
                first_slide_in_sec = True
            else:
                # H3+ 作为小标题段融入当前节
                if sec_chars + len(htext) > char_budget and (sec_paras or sec_bullets):
                    _emit_buffer()
                sec_paras.append(htext)
                sec_chars += len(htext)
            continue

        if btype in ("paragraph", "quote"):
            raw_para = str(blk.get("text") or "")
            # mistune 将独立图片语法 `![alt](src)` 落在 paragraph 的 `<img ...>` 标签内，显式登记 unmapped
            for img_m in _IMG_TAG_RE.finditer(raw_para):
                tag_html = img_m.group(0)
                alt_m = _IMG_ALT_RE.search(tag_html)
                src_m = _IMG_SRC_RE.search(tag_html)
                summary = (alt_m.group(1) if alt_m and alt_m.group(1) else "") or (
                    src_m.group(1) if src_m and src_m.group(1) else "图片"
                )
                unmapped.append(
                    {
                        "block_index": blk_idx,
                        "type": "image",
                        "section": current_section,
                        "summary": summary,
                        "reason": "image 元素不直接转朗读幻灯片，建议在剪映中手动补入",
                    }
                )
            ptext = strip_markup(raw_para)
            if not ptext:
                continue
            for piece in _split_long_paragraph(ptext, char_budget):
                if sec_chars + len(piece) > char_budget and (sec_paras or sec_bullets):
                    _emit_buffer()
                sec_paras.append(piece)
                sec_chars += len(piece)
            continue

        if btype == "list":
            items = [strip_markup(str(it)) for it in (blk.get("items") or [])]
            items = [it for it in items if it]
            for it in items:
                if (
                    len(sec_bullets) >= bullet_budget
                    or (sec_chars + len(it) > char_budget and (sec_paras or sec_bullets))
                ):
                    _emit_buffer()
                sec_bullets.append(it)
                sec_chars += len(it)
            continue

        if btype == "code":
            raw_code = str(blk.get("code") or "").strip()
            lang = str(blk.get("lang") or "").strip()
            if not raw_code:
                continue
            display_code = _clamp_code(raw_code)
            # 若当前已有较多文字，先结算再出代码卡；若文字很少，可同屏呈现
            if sec_chars > char_budget // 2 or len(sec_bullets) >= 2:
                _emit_buffer()
            _emit_buffer(code_text=display_code, code_lang=lang)
            continue

        if btype in ("table", "image", "video"):
            # 未进片元素显式登记 unmapped，绝不静默丢弃
            summary = ""
            if btype == "table":
                headers = blk.get("headers") or []
                rows = blk.get("rows") or []
                summary = f"表格({len(headers)}列×{len(rows)}行)"
            elif btype == "image":
                summary = str(blk.get("alt") or blk.get("src") or "图片")
            elif btype == "video":
                summary = str(blk.get("caption") or blk.get("src") or "视频块")
            unmapped.append(
                {
                    "block_index": blk_idx,
                    "type": btype,
                    "section": current_section,
                    "summary": summary,
                    "reason": f"{btype} 元素不直接转朗读幻灯片，建议在剪映中手动补入",
                }
            )
            continue

    _emit_buffer()

    # 3. 结尾卡（若有正文内容，追加简洁收尾卡）
    if len(slides) > 1 or tags:
        ending_guide = "感谢观看，欢迎点赞收藏并留言讨论"
        slides.append(
            StoryboardSlide(
                slide_id="",
                index=0,
                kind="ending",
                title="小结与互动",
                subtitle=ending_guide,
                tags=tags,
                speech_text=ending_guide,
                silent_duration_s=0.0,
                section_title="小结与互动",
            )
        )

    # 统一分配 slide_id 与 1-based index
    for idx, slide in enumerate(slides, start=1):
        slide.index = idx
        slide.slide_id = f"s{idx:02d}"

    return Storyboard(
        schema_version=1,
        article=article_rel,
        title=title,
        ratio=ratio,
        size=size,
        theme=theme,
        inter_slide_gap_s=DEFAULT_INTER_SLIDE_GAP_S,
        slides=slides,
        unmapped=unmapped,
    )


def build_chapters(storyboard: Storyboard) -> list[dict[str, Any]]:
    """从已定时的 Storyboard 提取章节时间点列表（按首次出现的 section_title 去重）。"""
    chapters: list[dict[str, Any]] = []
    seen: set[str] = set()
    for slide in storyboard.slides:
        if slide.kind == "ending":
            continue
        label = (slide.section_title or slide.title).strip()
        if not label or label in seen:
            continue
        seen.add(label)
        t_sec = max(0, int(round(slide.start_s)))
        chapters.append(
            {
                "t": t_sec,
                "ts": format_timestamp_anchor(t_sec),
                "label": label,
                "slide_id": slide.slide_id,
            }
        )
    return chapters


def format_timestamp_anchor(seconds: float) -> str:
    """秒 → mm:ss 或 hh:mm:ss（对齐 pack_service._TS_ANCHOR_RE）。"""
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms_total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def render_srt(cues: Sequence[dict[str, Any] | SubtitleCue]) -> str:
    """字幕 Cue 列表 → 标准 UTF-8 SubRip (.srt) 文本。"""
    blocks: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        if isinstance(cue, SubtitleCue):
            start_s, end_s, text = cue.start_s, cue.end_s, cue.text
        else:
            start_s = float(cue.get("start_s", 0.0))
            end_s = float(cue.get("end_s", start_s))
            text = str(cue.get("text", "")).strip()
        if not text:
            continue
        blocks.append(
            f"{idx}\n{_format_srt_time(start_s)} --> {_format_srt_time(end_s)}\n{text}"
        )
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def parse_srt(srt_text: str) -> list[dict[str, Any]]:
    """解析外部 .srt 字幕文本 → [{index, start_s, end_s, text}]（external_srt 退路用）。"""
    body = srt_text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    cues: list[dict[str, Any]] = []
    for raw_block in re.split(r"\n\s*\n", body):
        lines = [ln for ln in raw_block.split("\n") if ln.strip()]
        if not lines:
            continue
        time_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if time_idx is None:
            continue
        m = _SRT_TIME_RE.search(lines[time_idx])
        if not m:
            continue
        g = m.groups()
        start_s = (
            (int(g[0]) if g[0] else 0) * 3600
            + int(g[1]) * 60
            + int(g[2])
            + int(g[3]) / (10 ** len(g[3]))
        )
        end_s = (
            (int(g[4]) if g[4] else 0) * 3600
            + int(g[5]) * 60
            + int(g[6])
            + int(g[7]) / (10 ** len(g[7]))
        )
        raw_text = " ".join(ln.strip() for ln in lines[time_idx + 1 :])
        clean = re.sub(r"\s+", " ", _HTML_TAG_RE.sub("", raw_text)).strip()
        if not clean:
            continue
        cues.append(
            {
                "index": len(cues) + 1,
                "start_s": round(start_s, 3),
                "end_s": round(max(end_s, start_s + 0.05), 3),
                "text": clean,
            }
        )
    return cues


def render_storyboard_markdown(storyboard: Storyboard) -> str:
    """导出人类可读/可导入剪映的 `分镜脚本.md`。"""
    lines: list[str] = [
        f"# 分镜脚本：{storyboard.title}",
        "",
        f"- 画幅：`{storyboard.ratio}` ({storyboard.size[0]}×{storyboard.size[1]})",
        f"- 主题：`{storyboard.theme}`",
        f"- 总时长：`{storyboard.total_duration_s:.2f}s`（共 {len(storyboard.slides)} 卡）",
        "",
    ]
    for slide in storyboard.slides:
        ts = format_timestamp_anchor(slide.start_s)
        lines.append(
            f"## {slide.slide_id} [{ts}] {slide.title}（{slide.kind} · {slide.duration_s:.2f}s）"
        )
        lines.append("")
        if slide.speech_text:
            lines.append("**口播稿**：")
            lines.append("")
            lines.append(slide.speech_text)
            lines.append("")
        else:
            lines.append(f"**静默展示**：停留 `{slide.duration_s:.2f}s`（无口播文本）")
            lines.append("")
        if slide.code:
            lines.append(f"```{slide.code_lang}")
            lines.append(slide.code)
            lines.append("```")
            lines.append("")
    if storyboard.unmapped:
        lines.append("## 未进片元素（需人工决定是否补入剪辑）")
        lines.append("")
        for item in storyboard.unmapped:
            lines.append(
                f"- `{item['type']}`（所属小节：{item['section']}）：{item['summary']} — {item['reason']}"
            )
        lines.append("")
    return "\n".join(lines)
