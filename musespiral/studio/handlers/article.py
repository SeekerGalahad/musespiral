"""article 域动作：/api/article/* + /api/editor/* + /api/annotations/* + /api/visual/* + /api/action/{quality_loop,title_ab}（17 条）。

R-2 按域登记（行为零变更）：执行体在前批已下沉的既有模块——edit_actions
（R7 保存/批注增删/按批注 AI 改写 + 闭环收口 C3 应用改写稿）、editor_actions（E-3 微操作 + G-T1
Ghost Text）、visual_actions（Phase C F70-F74 四动作）、version_actions
（E-6 版本恢复）、quality_actions（P1 双件 2026-11-23），本模块按域 re-export
并登记 ROUTES 片段（执行体模块原位不动：测试按文件路径/模块属性锚定）。

Wave B-2 B2-S1（2026-12-08，正典=《musespiral-WaveB2-专栏与深度长文工作台-详细设计-
2026-12-07》§3.4.2）：本域新增两条 POST——`/api/article/slop-check`（零 LLM 实时
AI 味检测）与 `/api/article/bind-sources`（素材绑定写入 frontmatter.sources）。
"""
from __future__ import annotations

from typing import Any, Callable

from ..edit_actions import (  # R7：编辑保存/批注增删/按批注 AI 改写 + C3 应用改写稿 + v1.0.1 本地导入
    _action_annotate_rewrite,
    _action_annotation_add,
    _action_annotation_delete,
    _action_article_apply,
    _action_article_import_local,
    _action_save,
)
from ..editor_actions import (  # E-3 编辑器 AI 微操作（§3.11）+ G-T1 Ghost Text 续写 + B3 插入媒体
    _action_editor_ai,
    _action_editor_ghost,
    _action_insert_media,
)
from ..feedback_actions import _action_feedback_import  # Wave 5 B6-3：受众反馈导入反哺 #insight
from ..quality_actions import (  # P1 双件（契约 §3.26）+ B5 编审委员会（2026-12-03）+ B2-S1 双轻接口
    _action_article_bind_sources,
    _action_article_slop_check,
    _action_editorial_resolve,
    _action_editorial_review,
    _action_quality_loop,
    _action_title_ab,
)
from ..version_actions import _action_article_restore  # E-6 版本恢复（2026-11-19，契约 §3.17）
from ..video_actions import (  # Wave 5 B6-2 + C3：讲解视频合成、分镜微调与显式绑定
    _action_video_attach,
    _action_video_render,
    _action_video_storyboard_override,
)
from ..visual_actions import (  # Phase C F70-F74：/api/visual 族四动作
    _action_visual_export,
    _action_visual_preset,
    _action_visual_render,
    _action_visual_save,
)
from ..xhs_deck_actions import (  # Wave 5 B6-1：小红书 3:4 多页图卡批产与单卡重绘
    _action_xhs_deck_build,
    _action_xhs_deck_render,
    _action_xhs_deck_render_slide,
)
from ..security import _StudioContext

# ---- 域内路由片段（actions._ACTION_ROUTES 合并面之一）----

ROUTES: dict[str, Callable[[_StudioContext, dict[str, Any]], dict[str, Any]]] = {
    "/api/article/save": _action_save,  # R7：编辑保存（frontmatter 不动；edit_actions）
    "/api/article/import_local": _action_article_import_local,  # v1.0.1：导入本地 .md 文件（支持新建/409 冲突）
    "/api/article/apply": _action_article_apply,  # 闭环收口 C3 §6.1：应用 AI 改写/修复稿（同步，不建 job）
    "/api/article/restore": _action_article_restore,  # E-6 2026-11-19：版本池恢复（§3.17；当前版先入池）
    # Wave B-2 B2-S1（2026-12-08，正典=WaveB2 详细设计 §3.4.2）：零 LLM 实时 AI 味
    # 检测（纯本地确定性，永不因 AI 未配置报错）
    "/api/article/slop-check": _action_article_slop_check,
    # Wave B-2 B2-S1：素材绑定写入 frontmatter.sources（正文零改动；写前 .md.bak）
    "/api/article/bind-sources": _action_article_bind_sources,
    "/api/annotations/add": _action_annotation_add,  # R7：批注追加（GET 读端点在 routing）
    "/api/annotations/delete": _action_annotation_delete,  # R7：批注删除（裁决：POST 承载）
    "/api/action/annotate_rewrite": _action_annotate_rewrite,  # R7：按批注 AI 改写预览
    "/api/editor/ai-action": _action_editor_ai,  # E-3 2026-11-19：编辑器微操作五动作（§3.11-1）
    "/api/editor/ghost-write": _action_editor_ghost,  # G-T1 2026-11-19：Ghost Text 行内续写（调研吸收 §二）
    "/api/visual/render": _action_visual_render,  # Phase C F71/F73：真 SVG 预览（纯计算零落盘）
    "/api/visual/save": _action_visual_save,  # Phase C F71/F72：设计稿落盘（版本池先行）
    "/api/visual/export": _action_visual_export,  # Phase C F71-F73：导出 job visual_export
    "/api/visual/preset": _action_visual_preset,  # Phase C F74：预设保存（纯 JSON）
    # B3 2026-11-26：编辑器插入媒体（素材文件 → 文章 media/，durable 副本）
    "/api/action/insert_media": _action_insert_media,
    "/api/action/quality_loop": _action_quality_loop,  # P1-A 2026-11-23：质量循环（check→AI 修复→再 check，job）
    "/api/action/title_ab": _action_title_ab,  # P1-B 2026-11-23：标题 A/B 三风格（generate 同步 / apply 写回）
    "/api/action/editorial_review": _action_editorial_review,  # Wave 4 B5：三角色并行对抗式编审（job editorial_review）
    "/api/editorial/resolve": _action_editorial_resolve,  # Wave 4 B5：单条批注人工裁决落盘（同步）
    "/api/xhs_deck/build": _action_xhs_deck_build,  # Wave 5 B6-1：小红书 3:4 图卡大纲生成/保存
    "/api/xhs_deck/render": _action_xhs_deck_render,  # Wave 5 B6-1：小红书 3:4 全套图卡批量渲染（job xhs_deck_render）
    "/api/xhs_deck/render_slide": _action_xhs_deck_render_slide,  # Wave 5 B6-1：小红书单卡重绘（同步）
    "/api/action/video_render": _action_video_render,  # Wave 5 B6-2 + C3：确定性讲解视频合成（job video_render）
    "/api/video/storyboard/override": _action_video_storyboard_override,  # v1.1 Wave 4 C3：分镜前置逐卡微调落盘
    "/api/video/attach": _action_video_attach,  # Wave 5 B6-2：显式确认绑定文章视频（frontmatter.media）
    "/api/feedback/import": _action_feedback_import,  # Wave 5 B6-3：受众评论/弹幕导入反哺 #insight
}
