"""官方内置配方与插件展示元数据（Studio 2.0 Phase 1 正典 §2.1/§一 C3/C4）——L2 纯常量。

为什么住 core 而不是 manifest.json：Plugin 模型 ``extra="forbid"`` 锁 12 键，
改 ``plugins_builtin/*/manifest.json`` 会改变 manifest_hash 并触发存量用户
流水线的 version_warnings（C3 纠偏）。创作者友好文案（display_title /
plain_desc / accepts_summary / ai_task）与官方配方链统一维护在本只读表，
未命中插件自动回退 manifest.name.zh / manifest.description.zh。

4 条配方均为**实测零错误通过 validate_pipeline_contract** 的合法链（C4 纠偏：
subtitle / doc-extract 直接作首节点——首节点必需输入是运行级参数不由流水线
供给；recipe-doc-extract 不带 material-sink，产物在预览区一键存入素材库）。
"""
from __future__ import annotations

import copy
from typing import Any

# ── 4 条冻结官方配方（§2.1 表逐字段；扩展名与插件运行期白名单自洽） ─────────
BUILTIN_RECIPES: tuple[dict[str, Any], ...] = (
    {
        "id": "recipe-video-to-article",
        "name": "视频/播客 → 带时间戳图文稿",
        "category": "av",
        "summary": "把本地或素材库音视频自动转写、提炼高光切片并起草成文（需人工采纳）",
        "accepts_label": "视频 / 音频文件（MP4, MOV, MP3, WAV, M4A 等）",
        "accepts_material_types": ["video", "audio"],
        "accepts_extensions": [".mp4", ".mov", ".mkv", ".avi", ".webm",
                               ".wav", ".mp3", ".m4a", ".flac"],
        "uses_ai": True,
        "ai_nodes_count": 2,
        "batch_mode": "single_first",
        "nodes": [
            {"id": "src", "plugin": "local-file"},
            {"id": "asr", "plugin": "transcribe"},
            {"id": "ks", "plugin": "key-segment"},
            {"id": "aw", "plugin": "article-writer"},
            {"id": "sink", "plugin": "material-sink"},
        ],
    },
    {
        "id": "recipe-subtitle-to-article",
        "name": "字幕文件 → 重点切片与成稿",
        "category": "text",
        "summary": "解析人工字幕跳过语音识别，提炼重点切片并起草成文（需人工采纳）",
        "accepts_label": "字幕文件（.srt / .vtt）",
        "accepts_material_types": ["text"],
        "accepts_extensions": [".srt", ".vtt"],
        "uses_ai": True,
        "ai_nodes_count": 2,
        "batch_mode": "single_first",
        "nodes": [
            {"id": "sub", "plugin": "subtitle"},
            {"id": "ks", "plugin": "key-segment"},
            {"id": "aw", "plugin": "article-writer"},
        ],
    },
    {
        "id": "recipe-doc-extract",
        "name": "文档（PDF/Word/EPUB）→ 提取文本",
        "category": "text",
        "summary": "把文档提取成纯文本/Markdown，纯本地处理零大模型调用（需手动存入素材库）",
        "accepts_label": "文档（PDF, DOCX, EPUB, MD, TXT）",
        "accepts_material_types": ["text"],
        "accepts_extensions": [".pdf", ".docx", ".epub", ".md", ".markdown", ".txt"],
        "uses_ai": False,
        "ai_nodes_count": 0,
        "batch_mode": "single_first",
        "nodes": [{"id": "doc", "plugin": "doc-extract"}],
    },
    {
        "id": "recipe-video-keyframes",
        "name": "视频高光画面 → 自动抽帧图集",
        "category": "av",
        "summary": "转写并挑出关键片段，从原视频抽取高光帧生成图集（需本地 ffmpeg）",
        "accepts_label": "视频文件（MP4, MOV, MKV, AVI, WEBM）",
        "accepts_material_types": ["video"],
        "accepts_extensions": [".mp4", ".mov", ".mkv", ".avi", ".webm"],
        "uses_ai": True,
        "ai_nodes_count": 1,
        "batch_mode": "single_first",
        "nodes": [
            {"id": "src", "plugin": "local-file"},
            {"id": "asr", "plugin": "transcribe"},
            {"id": "ks", "plugin": "key-segment"},
            {"id": "fg", "plugin": "frame-grab"},
        ],
    },
)

# ── 12 内置插件展示元数据（C3：只读映射，未命中回退 manifest 中文案） ─────────
# ai_task：AI 插件的 chat 任务键（infra.ai.profiles.TASKS 子集），非 AI 插件 None。
PLUGIN_DISPLAY_META: dict[str, dict[str, Any]] = {
    "local-file": {
        "display_title": "接住本地音视频",
        "plain_desc": "校验一个本地视频/音频文件作为流水线输入起点，原文件零改动",
        "accepts_summary": "视频/音频（.mp4 .mov .mkv .avi .webm .wav .mp3 .m4a .flac）",
        "ai_task": None,
    },
    "local-scan": {
        "display_title": "扫描本地媒体目录",
        "plain_desc": "在指定目录里找出全部音视频文件并生成点选清单，只产清单不批量处理",
        "accepts_summary": "任意本地目录（roots 白名单）",
        "ai_task": None,
    },
    "transcribe": {
        "display_title": "语音转写",
        "plain_desc": "把音轨转成带时间戳的文字段落（本地转写引擎，首次运行需就位模型）",
        "accepts_summary": "视频/音频的音轨",
        "ai_task": None,
    },
    "subtitle": {
        "display_title": "解析字幕段落",
        "plain_desc": "把 .srt/.vtt 字幕拆成带时间轴的文字段落，不调用大模型",
        "accepts_summary": "仅支持 .srt / .vtt 字幕",
        "ai_task": None,
    },
    "doc-extract": {
        "display_title": "提取文档文本",
        "plain_desc": "把 PDF/Word/EPUB/Markdown/TXT 提取成文本，纯本地免费处理",
        "accepts_summary": "文档（.pdf .docx .epub .md .txt）",
        "ai_task": None,
    },
    "key-segment": {
        "display_title": "挑出关键片段",
        "plain_desc": "从转写段落里挑出最有信息量的片段；AI 未配置时退回本地规则打分",
        "accepts_summary": "转写段落（segments）",
        "ai_task": "plugin_key_segment",
    },
    "refine-segments": {
        "display_title": "逐段精炼口语",
        "plain_desc": "把口语转写逐段改成书面语（循环节点逐段投喂），AI 不可用时原段透传",
        "accepts_summary": "单个转写段落",
        "ai_task": "plugin_refine_segment",
    },
    "article-writer": {
        "display_title": "起草图文稿",
        "plain_desc": "把转写段落组织成带时间戳锚点的图文稿；AI 未配置时退回模板拼装",
        "accepts_summary": "转写段落（segments）",
        "ai_task": "plugin_article_writer",
    },
    "frame-grab": {
        "display_title": "抽取关键帧",
        "plain_desc": "按关键片段从原视频抽帧生成图集或裁剪片段（需本地 ffmpeg）",
        "accepts_summary": "视频文件 + 切片（ranges）",
        "ai_task": None,
    },
    "duration-switch": {
        "display_title": "按时长分流",
        "plain_desc": "按视频总时长把流水线分成长/短两路（默认 5 分钟为界）",
        "accepts_summary": "转写段落（segments）",
        "ai_task": None,
    },
    "material-sink": {
        "display_title": "落库为预览素材",
        "plain_desc": "把图文稿以待审预览态存进素材库，绝不改动原素材，人工采纳才生效",
        "accepts_summary": "图文稿（article）",
        "ai_task": None,
    },
    "word-count": {
        "display_title": "字数统计",
        "plain_desc": "统计文本的字符/词数/行数（exec 插件协议示例）",
        "accepts_summary": "文本字符串",
        "ai_task": None,
    },
}

# ── 首节点文件兼容表（预检判定用；与各插件运行期后缀白名单同事实） ────────────
# key=首节点插件 id，value=(素材类型集, 后缀集)。未收录的插件视为「无法判定
# 文件兼容」——预检把绑定素材全部记 skipped，不猜测。
FIRST_NODE_ACCEPTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "local-file": (("video", "audio"), (".mp4", ".mov", ".mkv", ".avi", ".webm",
                                        ".wav", ".mp3", ".m4a", ".flac")),
    "subtitle": (("text",), (".srt", ".vtt")),
    "doc-extract": (("text",), (".pdf", ".docx", ".epub", ".md", ".markdown", ".txt")),
}

_RECIPE_INDEX: dict[str, dict[str, Any]] = {r["id"]: r for r in BUILTIN_RECIPES}


def get_builtin_recipe(pid: str) -> dict[str, Any] | None:
    """按 id 取官方配方（深拷贝——调用方可安全改写，常量不被污染）；未命中 None。"""
    recipe = _RECIPE_INDEX.get(pid)
    return copy.deepcopy(recipe) if recipe is not None else None
