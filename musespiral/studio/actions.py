"""Studio POST 动作路由注册表（R-2 按域拆分：执行体落 handlers/ 四模块）。

  - 本文件只保留唯一注册表 _ACTION_ROUTES（四域 ROUTES 片段合并）+ 兼容
    re-export 面（行为零变更）。保留原因：studio/__init__（§七 迁移兼容，
    「不删」）与既有测试/兄弟模块的补丁锚点、惰性导入都瞄准
    musespiral.studio.actions 命名空间，逐一保持可用：
      * publish_flow 补丁锚点（test_studio patch studio_actions.publish_flow；
        执行体 handlers/platform._action_publish 经 actions 命名空间晚绑定
        读取，补丁语义不变）
      * adapt / url_fetch 模块锚点（patch 落共享模块属性，锚名必须留此）
      * _runner / _reset_runner / _submit / _assert_fetch_url（兄弟动作模块
        函数体内 `from .actions import …` 的既有惰性导入面）
      * _discover_star_payload（routing.py 顶部导入）
      * _action_adapt/_action_pack/_action_publish/_assert_asset_bounds
        （studio/__init__ 兼容 re-export，§七）
  - 六域拆分（方案 §一 R-2 + 行数门二拆）：handlers/compose（/api/compose/*
    11）/ materials（materials+sources+ingest+verify 17，N-2 批 +3、N-4 verify
    +1、ARCH-5 reindex +1）/ article（article+editor+annotations+visual
    +P1 双件 13，2026-11-23 quality_actions +2）/
    platform（action+jobs+settings+其余 22）/ discover（发现/回采 3）/
    assist（AI 辅助预览 3）；本表另有 4 条内联（pipelines 三条 + plugins/refresh）
  - 长动作契约不变：建 job 返 {ok, job_id}（R4），产物在 job.result；
    二进制旁路 /api/materials/upload 仍在 server._BINARY_POST_ROUTES
    （不占本表，契约锁取并集对拍）
  - 契约锁：CONTRACT_POST_EXACT 96 = 本表 92 ∪ 动态段占位 3（plugin_actions.
    POST_DYNAMIC_SURFACE，AI-1 adopt/discard + AI-3 regenerate）∪ 二进制旁路 1，
    增删路由先改契约文档再改表（test_architecture 红灯兜底）；GET 面注册表
    仍在 routing.py（_GET_ROUTES，58 条，本文件不承载 GET——/media/<rel>
    是 server 层只读旁路不进契约锁，B3 批同 /assets/* 先例）。B1 本地书籍批
    （2026-11-26，契约 §3.27）：本表 +4（/api/localbook/add|remove|reparse +
    /api/materials/from-local-chapters）、GET +4（list/info/toc/chapter）。
    B3 多媒体批（2026-11-26）：本表 +2（/api/materials/register-local +
    /api/action/insert_media）。
    W1 提示词中心（2026-11-29，契约 §6.1）：本表 +4（prompt_save|delete|star|
    restore，执行体在 media_prompt_actions.py，本表经 platform.ROUTES 合并）、
    GET +2（/api/prompts、/api/prompt）。
    W2 接入生成（2026-11-30，契约 §6.1）：本表 +1（prompt_from_preview，执行体
    在 media_actions.py，同经 platform.ROUTES 合并）；POST 95→96。
    W3 AI 起草（2026-11-30，契约 §6.1）：本表 +1（prompt_copilot，执行体在
    media_prompt_actions.py，同经 platform.ROUTES 合并）；POST 96→97。
    W4 导入导出与起步模板（2026-11-30，契约 §6.1）：本表 +2（prompt_import /
    prompt_seed，执行体同在 media_prompt_actions.py）；POST 97→99、GET +1
    （/api/prompts/export，58→59）。
    闭环收口 C2（2026-12-01，正典=《musespiral-闭环收口-功能与后端设计-2026-12-01》
    §10.1）：本表 +1（edit_image，执行体在 media_actions.py，同经 platform.ROUTES
    合并；修图与采纳都是同步动作，**不新增 job kind**）；POST 99→100、GET +1
    （/api/media/preview/tree，59→60）。
    闭环收口 C3（2026-12-01，正典同上 §6.1/§10.1）：本表 +1（article/apply，执行体在
    edit_actions.py，经 article.ROUTES 合并；应用改写稿是同步文件操作，**不新增 job kind**）；
    POST 100→101。
"""
from __future__ import annotations

from typing import Any, Callable

# ---- 补丁锚点保留（正典 studio/__init__ §七：patch 请打在 .actions 上）----
from ..core import adaptation as adapt
from ..infra.sources import url_fetch
from ..platforms.wechat import publish_flow
from .handlers.article import ROUTES as _ARTICLE_ROUTES
from .handlers.assist import ROUTES as _ASSIST_ROUTES
from .handlers.compose import ROUTES as _COMPOSE_ROUTES
from .handlers.discover import (
    ROUTES as _DISCOVER_ROUTES,
    _discover_star_payload,  # routing.py 顶部 from .actions import 的既有导入面（re-export）
)
from .handlers.materials import ROUTES as _MATERIALS_ROUTES
from .handlers.platform import (
    ROUTES as _PLATFORM_ROUTES,
    _action_adapt,
    _action_pack,
    _action_publish,
    _assert_asset_bounds,
    _assert_fetch_url,
    _reset_runner,
    _runner,
    _submit,
)
from .localbook_actions import ROUTES as _LOCALBOOK_ROUTES  # B1 本地书籍（2026-11-26）
from .book_actions import ROUTES as _BOOK_ROUTES  # Tier C C0 书稿树域（2026-12-04，契约 §3.29）
from .book_compile_actions import ROUTES as _BOOK_COMPILE_ROUTES  # Tier C C1 成书编译（契约 §3.29）
from .fiction_actions import ROUTES as _FICTION_ROUTES  # Tier C C2/C3/C4 小说能力包（契约 §3.30）
from .derive_actions import ROUTES as _DERIVE_ROUTES  # Tier C C5 IP 衍生（契约 §3.31）
from .deconstruct_actions import ROUTES as _DECONSTRUCT_ROUTES  # 拆书实验室（契约 §3.32）
from .brand_kit_actions import ROUTES as _BRAND_KIT_ROUTES  # Wave 1-1B：Brand Kit 视觉资产包
from .voice_actions import ROUTES as _VOICE_ROUTES  # Wave D-1 M1：文风蒸馏与保存
from .insight_actions import ROUTES as _INSIGHT_ROUTES  # Wave D-1 M2：归因简报
from .backup_actions import ROUTES as _BACKUP_ROUTES  # Wave D-1 M2：Git 灾备
from .plugin_actions import ROUTES as _PLUGIN_ROUTES  # PL-3 接驳批（复核修复 2026-11-20）
from .enrich_actions import ROUTES as _MATERIALS_ENRICH_ROUTES  # P1-2：预加工批次（job material_enrich）
from .materials_compact_actions import ROUTES as _MATERIALS_COMPACT_ROUTES  # P0-3b：JSONL 压缩（同步零 job）
from .highlights_actions import ROUTES as _HIGHLIGHTS_ROUTES  # P2-1：文内 Highlight 四动作（confirm 闸门）
from .capture_actions import ROUTES as _CAPTURE_ROUTES  # Wave E E-S2：捕获窄门三 JSON 动作
from .bible_actions import ROUTES as _BIBLE_ROUTES  # SB-M3：逆向设定集 resolve/adopt
from .handlers.style_dna import (
    _action_style_dna_bind,
    _action_style_dna_delete,
    _action_style_dna_save,
)
from .handlers.feedback_loop import (
    _action_feedback_constraints_delete,
    _action_feedback_constraints_update,
    _action_feedback_distill_actions,
    _action_feedback_promote_constraints,
    _action_feedback_promote_topics,
)
from .handlers.radar import (
    _action_radar_draft,
    _action_radar_import,
)
from .security import _StudioContext

_ACTION_ROUTES: dict[str, Callable[[_StudioContext, dict[str, Any]], dict[str, Any]]] = {
    **_COMPOSE_ROUTES,  # /api/compose/*（10）
    **_MATERIALS_ROUTES,  # /api/materials/* + /api/sources/* + /api/ingest/*（15，N-2 +3）
    **_ARTICLE_ROUTES,  # /api/article|editor|annotations|visual/*（11）
    **_PLATFORM_ROUTES,  # /api/action|jobs|settings/* + 其余（22）
    **_DISCOVER_ROUTES,  # /api/action/discover_draft|sync_stats + /api/discover/star（3）
    **_ASSIST_ROUTES,  # /api/action/cover|refine|tags_suggest（3）
    **_PLUGIN_ROUTES,  # /api/plugins/refresh + /api/pipelines(±run)（3，契约 §3.18）
    # B1 本地书籍（2026-11-26，契约 §3.27）：书架三动作 + 选章入素材库
    # （/api/localbook/add|remove|reparse + /api/materials/from-local-chapters）
    **_LOCALBOOK_ROUTES,
    # Tier C C0 书稿树域（2026-12-04，契约 §3.29）：create/update/import/
    # node/{create,update,move,delete,save,apply}/snapshot/{create,restore}
    # 共 11 条（finalize/beats/expand/reopen 随 C3/C4 再入表）。
    # 本表 110→121。
    **_BOOK_ROUTES,
    # Tier C C1 成书编译（2026-12-04，契约 §3.29）：POST /api/book/compile → job
    # book_compile。本表 121→122。
    **_BOOK_COMPILE_ROUTES,
    # Tier C C2 小说能力包（2026-12-04，契约 §3.30）+ C3 节拍与按拍扩写
    # （2026-12-04，契约 §3.29.2，正典=TierC-01 §四）+ C4 账本·抽取·伏笔·
    # POV·定稿重开（2026-12-04，正典=TierC-02 §三/§四/§五、TierC-01 §2.5）：
    # Codex 两条（codex/{save,delete}）、节拍四条（beats/{save,generate}、
    # expand、expand/discard）、提案两条（patch/{adopt,discard}，单事务 +
    # 双陈旧检查）、hooks/save、pov/audit_llm（job fiction_pov_audit）、
    # finalize / reopen 同在 fiction_actions.ROUTES 片段。本表 128→134。
    **_FICTION_ROUTES,
    # Tier C C5 IP 衍生（2026-12-04，契约 §3.31，正典=TierC-03 §0.4）：拆镜
    # （job fiction_storyboard）/ 手工分镜表 / 关键帧 render（job fiction_keyframe，
    # dry_run 先出计划）/ 关键帧 approve（确认/跳过/重抽）/ 台词归属（job
    # fiction_speaker）/ 人工指认 / 音色表 / 有声书 render（job fiction_audiobook）
    # 共 8 条，执行体在 derive_actions.py。本表 134→142。
    **_DERIVE_ROUTES,
    # 拆书实验室（2026-12-06，契约 §3.32，正典=《musespiral-拆书实验室-功能与
    # 后端设计-2026-12-06》§5.1）：plan（零费用零 LLM）/ run（job
    # fiction_deconstruct，计费）/ template/save（第二个人工闸，模板与
    # beats/<node>.yaml 同 schema）/ discard 共 4 条，执行体在
    # deconstruct_actions.py。本表 139→143（+ 二进制旁路 1 + 动态段 3 = POST 147）。
    **_DECONSTRUCT_ROUTES,
    # Wave D-1 M1（2026-12-10）：文风蒸馏（样本不足不建 job）与保存。POST 151→153。
    **_BRAND_KIT_ROUTES,
    **_VOICE_ROUTES,
    # Wave D-1 M2（2026-12-10）：归因简报与 Git 灾备。POST 153→155。
    **_INSIGHT_ROUTES,
    **_BACKUP_ROUTES,
    # 拆书与素材架构补强（2026-12-11）：压缩维护（POST /api/materials/compact，
    # 同步零 job）+ 空闲预加工（POST /api/materials/enrich，job material_enrich）。
    # POST 155→157。
    **_MATERIALS_COMPACT_ROUTES,
    **_MATERIALS_ENRICH_ROUTES,
    # 素材架构 P2-1（2026-12-11，正典=《musespiral-素材架构P2-Highlight与证据矩阵-
    # 详细设计-2026-12-10》§1.4）：POST /api/materials/highlights 四动作合一
    # （add/update/delete/promote_spark，confirm 闸门），执行体在 highlights_actions.py。
    # POST 157→158。
    **_HIGHLIGHTS_ROUTES,
    # Wave E 移动端传书（2026-12-11，正典=《musespiral-WaveE-移动端传书与碎片捕获-
    # 详细设计-2026-12-10》§3.2）：捕获窄门三 JSON 动作——一次性配对码换 Token
    # （/api/capture/pair）/ 随手灵感与剪藏（/api/capture/item，512 KiB 体量门）/
    # 写 CORS 白名单（/api/capture/config，仅本机回环）。执行体在 capture_actions.py；
    # 另 2 条二进制 POST（/api/localbook/upload、/api/capture/media）走
    # server._BINARY_POST_ROUTES 旁路。POST 158→163。
    **_CAPTURE_ROUTES,
    # SB-M3 百万级长篇逆向设定集（2026-12-12，契约 §3.33，正典=《musespiral-百万级长篇
    # 逆向设定集-详细设计-2026-12-12》§3.2.3/§4.2/§5.2）：消歧表人工校正+检查点续跑
    # （/api/deconstruct/bible/resolve）与勾选幂等入素材库（/api/deconstruct/bible/adopt）
    # 共 2 条，执行体在 bible_actions.py。POST 163→165。
    **_BIBLE_ROUTES,
    # Wave 3 轨道 C1：跨作品风格基因库与资产锁（+3 POST）
    "/api/style-dna/save": _action_style_dna_save,
    "/api/style-dna/delete": _action_style_dna_delete,
    "/api/style-dna/bind": _action_style_dna_bind,
    # Wave 3 轨道 C2：读者反馈提炼与写作约束/选题回流闭环（+3 POST）
    "/api/feedback/distill_actions": _action_feedback_distill_actions,
    "/api/feedback/promote_constraints": _action_feedback_promote_constraints,
    "/api/feedback/promote_topics": _action_feedback_promote_topics,
    # v1.3 Wave 2 轨道 E2：读者反馈写作约束启用/暂停/修订与删除（+2 POST）
    "/api/feedback/constraints/update": _action_feedback_constraints_update,
    "/api/feedback/constraints/delete": _action_feedback_constraints_delete,
    # v1.3 Wave 1 轨道 E1：资讯雷达可视化导入与一键草稿（+2 POST）
    "/api/radar/import": _action_radar_import,
    "/api/radar/draft": _action_radar_draft,
}
