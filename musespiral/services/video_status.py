"""讲解视频产物状态读取、路径工具与显式绑定服务（L3）。"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import frontmatter
from PIL import Image

from ..core.video.storyboard import format_timestamp_anchor
from ..infra.storage.filesystem import atomic_write_bytes, backup_article
from .materials.upload import register_local_video

_CHAPTER_BLOCK_RE = re.compile(
    r"\n*<!--\s*video-chapters:start\s*-->.*?<!--\s*video-chapters:end\s*-->\n*",
    re.DOTALL,
)

class VideoServiceError(ValueError):
    """业务校验错误（可读中文；Studio 转 400）。"""


class VideoBusyError(RuntimeError):
    """同文章已有正在执行的视频渲染任务（Studio 转 409 Conflict）。"""


def video_dir_for(article_path: str | Path) -> Path:
    """讲解视频产物目录：`<文章目录>/<slug>.video/`。"""
    p = Path(article_path)
    return p.parent / f"{p.stem}.video"


def mp4_path_for(article_path: str | Path) -> Path:
    """成品 MP4 路径：`<文章目录>/<slug>.video/<slug>.mp4`。"""
    p = Path(article_path)
    return video_dir_for(p) / f"{p.stem}.mp4"


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(path, raw)


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, text.encode("utf-8"))


def _save_image_atomic(img: Image.Image, path: Path, fmt: str = "PNG", **kwargs: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    atomic_write_bytes(path, buf.getvalue())



def video_status(article_path: str | Path) -> dict[str, Any]:
    """读取 `<slug>.video/storyboard.json` 与产物存在状态（纯只读）。"""
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")

    vdir = video_dir_for(article_file)
    sb_path = vdir / "storyboard.json"
    mp4_path = mp4_path_for(article_file)
    srt_path = vdir / "subtitles.srt"
    script_path = vdir / "分镜脚本.md"
    unmapped_path = vdir / "unmapped.json"

    storyboard_data: dict[str, Any] | None = None
    if sb_path.is_file():
        try:
            storyboard_data = json.loads(sb_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            storyboard_data = None

    attached = False
    media_meta: dict[str, Any] | None = None
    try:
        post = frontmatter.load(article_file)
        m = post.metadata.get("media")
        if isinstance(m, dict) and m.get("kind") == "video":
            media_meta = dict(m)
            attached = str(m.get("src") or "").endswith(mp4_path.name)
    except Exception:
        pass

    return {
        "ok": True,
        "exists": mp4_path.is_file() or sb_path.is_file(),
        "mp4_exists": mp4_path.is_file(),
        "srt_exists": srt_path.is_file(),
        "script_exists": script_path.is_file(),
        "unmapped_exists": unmapped_path.is_file(),
        "attached": attached,
        "media": media_meta,
        "mp4_bytes": mp4_path.stat().st_size if mp4_path.is_file() else 0,
        "storyboard": storyboard_data,
    }


def _build_chapters_section(chapters: list[dict[str, Any]]) -> str:
    """将章节时间点渲染为带 [mm:ss](#t=秒) 锚点的 Markdown 段落（对接 _build_video_pack）。"""
    if not chapters:
        return ""
    lines = ["<!-- video-chapters:start -->", "## 视频章节时间点", ""]
    for ch in chapters:
        t_sec = int(ch.get("t", 0))
        ts = str(ch.get("ts") or format_timestamp_anchor(t_sec))
        label = str(ch.get("label") or "").strip()
        lines.append(f"- [{ts}](#t={t_sec}) {label}".rstrip())
    lines.append("<!-- video-chapters:end -->")
    return "\n".join(lines)


def attach_video(
    article_path: str | Path,
    *,
    add_chapters: bool = True,
) -> dict[str, Any]:
    """显式确认将 `<slug>.video/<slug>.mp4` 绑定为文章视频（零改动对接 `_build_video_pack`）。

    严格遵守四层架构规则 1（零 studio.* 导入）与 cover_service._write_back_cover 同款纪律：
      1. `register_local_video()` 登记 MP4 至素材库；
      2. 复用封面底图生成 `poster.jpg`；
      3. `backup_article()` 落 5 槽滚动版本池备份；
      4. 写回 `frontmatter.media: {kind: "video", src, poster, duration}` 与可选章节时间点锚；
      5. `atomic_write_bytes()` 原子落盘。
    """
    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoServiceError(f"文章不存在: {article_file}")

    vdir = video_dir_for(article_file)
    mp4_path = mp4_path_for(article_file)
    if not mp4_path.is_file():
        raise VideoServiceError(f"尚未生成讲解视频: {mp4_path.name}（请先执行视频合成）")

    # 读取分镜元数据（章节与时长）
    sb_path = vdir / "storyboard.json"
    sb_data: dict[str, Any] = {}
    if sb_path.is_file():
        try:
            sb_data = json.loads(sb_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            sb_data = {}

    # 1. 生成 poster.jpg（复用封面底图 s01_base.png）
    poster_path = vdir / "poster.jpg"
    cover_png = vdir / "slides" / "s01_base.png"
    if cover_png.is_file():
        with Image.open(cover_png) as im:
            _save_image_atomic(im.convert("RGB"), poster_path, fmt="JPEG", quality=90)

    # 2. 登记本地视频至素材库（幂等）
    reg = register_local_video(
        str(mp4_path.resolve()),
        title=str(sb_data.get("title") or article_file.stem),
    )
    material = reg.get("material") or {}
    probed_dur = (material.get("payload") or {}).get("meta", {}).get("duration")
    duration_s = (
        round(float(probed_dur), 3)
        if probed_dur is not None
        else sb_data.get("total_duration_s")
    )

    # 3. 5 槽版本池备份先行
    backup_path = backup_article(article_file)

    # 4. 更新 frontmatter.media 与可选章节锚
    post = frontmatter.load(article_file)
    media_obj: dict[str, Any] = {
        "kind": "video",
        "src": f"{vdir.name}/{mp4_path.name}",
    }
    if poster_path.is_file():
        media_obj["poster"] = f"{vdir.name}/{poster_path.name}"
    if duration_s is not None:
        media_obj["duration"] = duration_s
    post.metadata["media"] = media_obj

    chapters = list(sb_data.get("chapters") or [])
    if add_chapters and chapters:
        cleaned_body = _CHAPTER_BLOCK_RE.sub("\n\n", post.content or "").rstrip()
        chapter_md = _build_chapters_section(chapters)
        post.content = (f"{cleaned_body}\n\n{chapter_md}\n" if cleaned_body else f"{chapter_md}\n")

    # 5. 原子落盘
    rendered = frontmatter.dumps(post, allow_unicode=True, sort_keys=False)
    if not rendered.endswith("\n"):
        rendered += "\n"
    atomic_write_bytes(article_file, rendered.encode("utf-8"))

    return {
        "ok": True,
        "media": media_obj,
        "material_id": material.get("id"),
        "backup": backup_path.name,
        "chapters_count": len(chapters) if add_chapters else 0,
    }


