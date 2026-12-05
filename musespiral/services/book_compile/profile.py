"""编译配置（01 §3.1 Build Profile）。

`book.yaml::compile_profiles` 可复制改写内置四套；缺省落 `reader_txt`。每个
profile 是「格式 + 版式参数 + 管线步骤」的组合——格式写出器只认 `format`，
管线步骤决定送进写出器的稿件长什么样。`format` 与 step 名都在白名单内，
非法值 ValueError（表现层 400）。
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any, Mapping

__all__ = ["FORMATS", "PROFILE_NAMES", "PROFILES", "Profile", "resolve_profile"]

FORMATS: tuple[str, ...] = ("txt", "epub", "docx", "pdf")
INDENTS: tuple[str, ...] = ("none", "fullwidth")
SPACINGS: tuple[str, ...] = ("single", "blank")
ENCODINGS: tuple[str, ...] = ("utf-8", "gbk")
NUMERALS: tuple[str, ...] = ("cjk", "arabic")  # 章卷序号：中文 `第三章` / 阿拉伯 `第3章`
VOLUME_BREAKS: tuple[str, ...] = ("\n\n", "---")


@dataclass(frozen=True)
class Profile:
    """编译配置：格式 + 版式参数 + 管线步骤名序列（白名单见 pipeline.STEPS）。"""

    format: str  # txt | epub | docx | pdf
    steps: tuple[str, ...]
    ext: str
    indent: str = "none"  # none | fullwidth
    spacing: str = "single"  # single | blank
    encoding: str = "utf-8"  # utf-8（无 BOM）| gbk（老脚本投稿）
    chapter_title: str = "$1 $2"  # $1=编号 $2=标题 $3=节点级数（卷 # / 章 ##）
    volume_title: str = "$1 $2"
    numerals: str = "cjk"  # cjk → `第三章`；arabic → `第3章`（验收 #11「按配置取」）
    keep_synopsis: bool = False  # 审稿版：章前提要以注释形式保留
    front_matter: bool = True  # 书名页 / 简介
    toc: bool = False  # EPUB / DOCX / PDF 生成目录
    volume_break: str = "\n\n"  # "\n\n" | "---"
    scene_break: str = "\n\n"  # 分场分隔："" | "\n\n" | "* * *"


PROFILES: dict[str, Profile] = {
    # 起点 / 番茄投稿：UTF-8 无 BOM；段间单换行、零缩进；剥离一切标记与注释
    "qidian_txt": Profile(
        format="txt",
        ext="txt",
        steps=("strip_comments", "title_template", "renumber"),
        spacing="single",
        numerals="arabic",  # 投稿平台惯例：第3章 夜雨
    ),
    # 通用阅读 / 分发：段间空一行、全角两格缩进
    "reader_txt": Profile(
        format="txt",
        ext="txt",
        steps=("strip_comments", "title_template", "renumber", "normalize_paragraphs"),
        indent="fullwidth",
        spacing="blank",
    ),
    "epub3": Profile(
        format="epub",
        ext="epub",
        steps=("strip_comments", "title_template", "renumber"),
        toc=True,
    ),
    # 给编辑审稿：保留章前提要与作者批注（HTML 注释）
    "docx_review": Profile(
        format="docx",
        ext="docx",
        steps=("keep_synopsis", "title_template", "renumber", "normalize_paragraphs"),
        keep_synopsis=True,
        toc=True,
        spacing="blank",
    ),
    "pdf": Profile(
        format="pdf",
        ext="pdf",
        steps=("strip_comments", "title_template", "renumber"),
        toc=True,
    ),
}

PROFILE_NAMES: tuple[str, ...] = tuple(PROFILES)


def resolve_profile(name: str, overrides: Mapping[str, Any] | None = None) -> Profile:
    """profile 名 + book.yaml::compile_profiles 覆盖 → Profile（未知名 / 非法值 ValueError）。

    overrides 以 profile 名为键：`{"qidian_txt": {"encoding": "gbk"}}`。只接受
    Profile 的具名字段；`steps` 须为已注册步骤名序列。
    """
    key = str(name or "").strip()
    if key not in PROFILES:
        raise ValueError(f"未知编译配置: {key!r}（可选 {'/'.join(PROFILE_NAMES)}）")
    base = PROFILES[key]
    patch = (overrides or {}).get(key)
    if not isinstance(patch, Mapping):
        return base
    from .pipeline import STEPS  # 延迟导入：pipeline 不反向依赖 profile 的实例

    allowed = {f.name for f in fields(Profile)}
    bad = sorted(k for k in patch if k not in allowed)
    if bad:
        raise ValueError(f"编译配置 {key!r} 含未知字段: {bad}")
    values = dict(patch)
    steps = values.get("steps")
    if steps is not None:
        if not isinstance(steps, (list, tuple)) or not steps:
            raise ValueError(f"编译配置 {key!r} 的 steps 必须是非空步骤名数组")
        unknown = sorted(s for s in steps if s not in STEPS)
        if unknown:
            raise ValueError(f"编译配置 {key!r} 含未注册步骤: {unknown}")
        values["steps"] = tuple(str(s) for s in steps)
    new = replace(base, **values)
    checks = (
        ("format", FORMATS),
        ("indent", INDENTS),
        ("spacing", SPACINGS),
        ("encoding", ENCODINGS),
        ("volume_break", VOLUME_BREAKS),
        ("numerals", NUMERALS),
    )
    for field_name, valid in checks:
        value = getattr(new, field_name)
        if value not in valid:
            raise ValueError(
                f"编译配置 {key!r} 的 {field_name} 非法: {value!r}（可选 {'/'.join(valid)}）"
            )
    return new
