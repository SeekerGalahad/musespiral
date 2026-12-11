"""讲解视频轻量物料包（剪映 / Premiere / DaVinci 通用）打包服务（B3-S1，L2 Service）。

设计正典：docs/项目方案/musespiral/musespiral-WaveB3-视觉多页图卡与媒体工作台-
详细设计-2026-12-07 §3.3-3 / §3.4.1（GET /api/video/export，GET 81→82）。

纪律：
  - **纯内存 ZIP**：`zipfile.ZipFile` 写 `io.BytesIO`，不落任何临时脏盘；
  - **严禁逆向任何私有剪映草稿 JSON**——本包只是「图卡 + 音频 + SRT + 人工可读
    脚本」的通用物料，导入手工在剪辑软件里完成；
  - **路径边界**：全部条目源自 `<slug>.video/` 内的实际文件，逐条
    `resolve()` 后必须仍在视频目录内（符号链接逃逸 → VideoBundleError），
    且归档条目名是固定相对路径，绝不写入绝对路径/`..`；
  - 默认不打包 MP4（百 MB 级视频撑爆内存）；显式 `include_mp4=True` 且
    ≤ `MAX_INCLUDE_MP4_BYTES` 才收入，超限给可读中文指引。

为什么独立成模块（而非继续堆进 `services/video_service.py`）：Wave B 总览 §四.2
「新业务逻辑拆独立模块，单文件 ≤400 行」；`video_service` 只做一档 re-export，
对外入口名与设计文档一致（`video_service.export_video_bundle_bytes`）。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

# 轻量包内的导入指引（写入 `README-剪映导入指引.txt`）
VIDEO_BUNDLE_README = """musespiral 讲解视频轻量物料包（剪映 / Premiere / DaVinci 通用）
包含清单：
- slides/          逐卡无字幕高清底图 PNG
- audio/           逐卡配音分段 MP3 与合并音轨 merged.mp3
- subtitles.srt    词级对齐句级 SRT 字幕
- 分镜脚本.md      人类可读逐卡时间轴与台词表
- storyboard.json  结构化分镜元数据（含章节时间点与词级时间轴）
- unmapped.json    未自动进片元素清单（表格/外图等，供手动补镜）

导入指引：
1. 新建时间线，先导入 audio/merged.mp3（或按卡逐段导入 audio/<slide_id>.mp3 并对齐）。
2. 按 分镜脚本.md 的时间轴把 slides/ 下的底图铺到对应区间。
3. 把 subtitles.srt 作为字幕轨导入（剪映：文本 → 智能字幕 → 导入字幕）。
4. unmapped.json 列出的表格/外图不在图卡内，需要时手动补镜头。
"""

# 归档内固定相对路径（不依赖宿主绝对路径）
README_NAME = "README-剪映导入指引.txt"
STORYBOARD_NAME = "storyboard.json"
SRT_NAME = "subtitles.srt"
SCRIPT_NAME = "分镜脚本.md"
UNMAPPED_NAME = "unmapped.json"

# MP4 体积上限（默认不打包；显式要求且 ≤150 MB 才收入内存 ZIP）
MAX_INCLUDE_MP4_BYTES = 150 * 1024 * 1024

# 归档内跳过的内部临时件（`_gap.mp3` / `_slides.html` 等）
_SKIP_PREFIX = "_"


class VideoBundleError(ValueError):
    """轻量物料包业务校验错误（可读中文；Studio 映射 400）。

    ``video_service`` 里以同名子类重新声明（继承 ``VideoServiceError``，
    保持「VideoServiceError → 400」的既有语义）；本模块独立可导入、不反向
    依赖 `video_service` 的异常层级，故此处以 ValueError 为基。
    """


def _video_dir(article_path: Path) -> Path:
    from .video_service import video_dir_for

    return video_dir_for(article_path)


def _ensure_contained(path: Path, root_resolved: Path) -> Path:
    """校验路径解析后仍位于视频目录内（符号链接逃逸 → VideoBundleError）。"""
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise VideoBundleError(f"无法解析视频物料路径: {path.name}") from exc
    if not resolved.is_relative_to(root_resolved):
        raise VideoBundleError(f"视频物料路径越界（符号链接逃逸）: {path.name}")
    return resolved


def _optional_contained_file(vdir: Path, name: str, root_resolved: Path) -> Path | None:
    """顶层可选物料文件：存在（含符号链接）则校验边界并返回解析后路径。"""
    path = vdir / name
    if not path.is_file() and not path.is_symlink():
        return None
    resolved = _ensure_contained(path, root_resolved)
    return resolved if resolved.is_file() else None


def _safe_entries(vdir: Path, subdir: str, glob_pat: str, root_resolved: Path) -> list[tuple[str, Path]]:
    """列出 `vdir/<subdir>/<glob>` 内的常规文件（跳过 `_` 前缀内部件；逃逸项抛 VideoBundleError）。"""
    base = vdir / subdir
    if not base.is_dir() and not base.is_symlink():
        return []
    _ensure_contained(base, root_resolved)
    if not base.is_dir():
        return []
    out: list[tuple[str, Path]] = []
    for path in sorted(base.glob(glob_pat)):
        if path.name.startswith(_SKIP_PREFIX):
            continue
        if not path.is_file() and not path.is_symlink():
            continue
        resolved = _ensure_contained(path, root_resolved)
        if not resolved.is_file():
            continue
        out.append((path.name, resolved))
    return out


def _write_text_entry(zf: zipfile.ZipFile, arcname: str, text: str) -> None:
    zf.writestr(arcname, text.encode("utf-8"))


def export_video_bundle_bytes(
    article_path: str | Path,
    *,
    include_mp4: bool = False,
) -> tuple[str, bytes]:
    """将 `<slug>.video/` 下确定性物料打成内存 ZIP 字节流。

    - 若 `<slug>.video/` 不存在或既无 `storyboard.json` 也无 `slides/`，抛
      `VideoBundleError`（Studio 映射 400）；
    - 默认 `include_mp4=False`（避免百 MB 视频撑爆内存，仅含图卡/音频/SRT/
      脚本/清单/导入指引）；`include_mp4=True` 时若 `<slug>.mp4` ≤150 MB 则
      一并收入，超限抛错提示直接取本地 MP4；
    - 全部条目使用固定相对路径，杜绝绝对路径泄漏。

    返回: `(download_filename, zip_bytes)`，如 `("<slug>-video-pack.zip", b"PK...")`。
    """
    from .video_service import mp4_path_for

    article_file = Path(article_path)
    if not article_file.is_file():
        raise VideoBundleError(f"文章不存在: {article_file.name}")

    vdir = _video_dir(article_file)
    if not vdir.is_dir():
        raise VideoBundleError(
            f"尚未生成讲解视频物料（缺少 {vdir.name}/storyboard.json 与 slides/），"
            "请先执行视频合成"
        )
    root_resolved = vdir.resolve()
    storyboard_resolved = _optional_contained_file(vdir, STORYBOARD_NAME, root_resolved)
    slides = _safe_entries(vdir, "slides", "*.png", root_resolved)
    if storyboard_resolved is None and not slides:
        raise VideoBundleError(
            f"尚未生成讲解视频物料（缺少 {vdir.name}/storyboard.json 与 slides/），"
            "请先执行视频合成"
        )

    audios = _safe_entries(vdir, "audio", "*.mp3", root_resolved)
    top_files = [
        (STORYBOARD_NAME, storyboard_resolved),
        (SRT_NAME, _optional_contained_file(vdir, SRT_NAME, root_resolved)),
        (SCRIPT_NAME, _optional_contained_file(vdir, SCRIPT_NAME, root_resolved)),
        (UNMAPPED_NAME, _optional_contained_file(vdir, UNMAPPED_NAME, root_resolved)),
    ]

    mp4_path = mp4_path_for(article_file)
    mp4_bytes: bytes | None = None
    if include_mp4:
        if mp4_path.is_symlink() or mp4_path.is_file():
            mp4_resolved = _ensure_contained(mp4_path, root_resolved)
        else:
            mp4_resolved = None
        if mp4_resolved is None or not mp4_resolved.is_file():
            raise VideoBundleError(f"成品视频不存在: {mp4_path.name}（请先执行视频合成）")
        size = mp4_resolved.stat().st_size
        if size > MAX_INCLUDE_MP4_BYTES:
            raise VideoBundleError(
                f"成品视频 {size / 1024 / 1024:.1f} MB 超过轻量包内嵌上限 "
                f"{MAX_INCLUDE_MP4_BYTES // 1024 // 1024} MB；"
                "请直接取本地 MP4（轻量包仅含图卡/音频/字幕/脚本）"
            )
        mp4_bytes = mp4_resolved.read_bytes()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, png in slides:
            zf.write(png, f"slides/{name}")
        for name, mp3 in audios:
            zf.write(mp3, f"audio/{name}")
        for arcname, resolved in top_files:
            if resolved is not None:
                zf.write(resolved, arcname)
        _write_text_entry(zf, README_NAME, VIDEO_BUNDLE_README)
        if mp4_bytes is not None:
            zf.writestr(f"video/{mp4_path.name}", mp4_bytes)

    return f"{article_file.stem}-video-pack.zip", buf.getvalue()


__all__ = [
    "MAX_INCLUDE_MP4_BYTES",
    "README_NAME",
    "VIDEO_BUNDLE_README",
    "VideoBundleError",
    "export_video_bundle_bytes",
]
