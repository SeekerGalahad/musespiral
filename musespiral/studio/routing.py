"""Studio GET 路由分发（Phase A 拆分：载荷构造迁 payload、健康面板迁 health、
扫描迁 scan、批注/正文文件操作迁 annotations；本文件只留路由表与分派，
行为零变更）。

  - _GET_ROUTES：精确路由集合 + /api/jobs/<id> 动态段（R4，_RouteSet 承载）
  - _get_response：路径 → handler 分派（载荷来自 payload/health/assets），
    未知路由 404
  - 405（方法不符）由 server.py 的 Handler 方法表负责。
"""

from __future__ import annotations

from typing import Iterator

from .actions import _discover_star_payload
from .agent_payload import _agent_runs_payload  # Phase D F75.4：/api/agent/runs 读面
from .ai_payload import _ai_budget_payload, _ai_usage_payload, _ai_usage_summary_payload  # G1 批 F1 + v1.1 成本托盘
from .home_payload import _home_payload  # v1.1 Wave 2：今日工作台 #home 聚合读面
from .handlers.style_dna import _style_dna_list_payload  # v1.1 Wave 3 C1：风格基因库读面
from .handlers.feedback_loop import _feedback_constraints_payload  # v1.1 Wave 3 C2：读者反馈约束读面
from .handlers.radar import (  # v1.3 E1 + v1.4 F2：资讯雷达可视化预览与历史日期读面
    _radar_dates_payload,
    _radar_preview_payload,
)
from .assets import _asset_response, _meta_payload
from .book_actions import (  # R3 书源接驳+R3.5 提炼（契约 §3.10）：三读面
    _book_chapter_payload,
    _book_info_payload,
    _book_original_payload,
    _book_toc_payload,
)
from .book_actions import (  # Tier C C0 书稿树域（契约 §3.29）：四读面
    _book_node_payload,
    _book_overview_payload,
    _book_snapshots_payload,
    _books_payload,
)
from .capture_actions import (  # Wave E E-S2（2026-12-10）：捕获窄门三读面
    config_payload as _capture_config_payload,
    ping_payload as _capture_ping_payload,
    recent_payload as _capture_recent_payload,
)
from .fiction_actions import (  # Tier C C2/C3/C4 小说能力包（契约 §3.30）：六读面
    beats_payload as _beats_payload,
    codex_payload as _codex_payload,
    context_payload as _context_payload,
    hooks_payload as _hooks_payload,
    patches_payload as _patches_payload,
    pov_audit_payload as _pov_audit_payload,
    reopen_impact_payload as _reopen_impact_payload,
)
from .derive_actions import (  # Tier C C5 IP 衍生（契约 §3.31）+ F3 关键帧图（偏离 #9）
    derive_file_response as _derive_file_response,
    derive_payload as _derive_payload,
)
from .booksource_actions import (  # R0 书源功能（契约 §3.9）：四读面
    _booksource_engine_payload,
    _booksource_one_payload,
    _booksource_payload,
    _booksource_subs_payload,
)
from .deconstruct_actions import (  # 拆书实验室（2026-12-06，契约 §3.32）：一读面
    deconstruct_payload as _deconstruct_payload,
)
from .bible_actions import bible_payload as _bible_payload  # SB-M3：逆向设定集读面
from .enrich_actions import enrich_batch_payload as _materials_enrich_payload  # P1-2：预加工候选批量读
from .highlights_actions import (  # P2-1（素材架构 P2）：文内 Highlight 单素材锚定读面
    highlights_payload as _materials_highlights_payload,
)
from .brand_kit_actions import brand_kits_payload as _brand_kits_payload  # Wave 1-1B：Brand Kit 读面
from .podcast_actions import podcast_status_payload as _podcast_status_payload  # Wave 2-2A：双人播客状态读面
from .voice_actions import voice_payload as _voice_payload  # Wave D-1 M1：文风读面
from .insight_actions import attribution_payload as _attribution_payload  # Wave D-1 M2
from .backup_actions import backup_status_payload as _backup_status_payload  # Wave D-1 M2
from .health import _health_payload, _healthz_payload  # W1-B1：+ /api/healthz 五键探针
from .ingest_actions import _ingest_status_payload  # B 采集扩展：采集面状态（只读）
from .localbook_actions import (  # B1 本地书籍（2026-11-26，契约 §3.27）：四读面 + TXT 导出流
    _localbook_chapter_payload,
    _localbook_export_file_response,
    _localbook_info_payload,
    _localbook_list_payload,
    _localbook_toc_payload,
)
from .media_actions import (  # G1 文生图：预览字节流（A-2）+ 闭环收口 C2 版本树读面
    _media_preview_response,
    _media_preview_tree_payload,
)
from .media_prompt_actions import (  # W1 提示词中心（2026-11-29）：两读面 + W4 导出
    _prompt_payload,
    _prompts_export_payload,
    _prompts_payload,
)
from .payload import (
    _annotations_payload,
    _article_body_payload,
    _article_html,
    _article_pack_payload,
    _article_payload,
    _article_review,
    _articles_payload,
    _compose_session_payload,
    _compose_sessions_payload,
    _discover_payload,
    _job_payload,
    _jobs_payload,
    _material_books_payload,
    _material_collections_payload,
    _material_detail_payload,
    _materials_render_payload,
    _material_file_response,
    _material_iterations_diff_payload,
    _material_iterations_payload,
    _material_search_payload,
    _material_facets_payload,
    _material_tags_payload,
    _materials_payload,
    _plan_payload,
    _platforms_payload,
    _stats_payload,
    _writing_stats_payload,  # FEAT-P1B：写作节奏读面（纯读）
)
from .plugin_actions import _pipeline_run_audio_response  # E-4（PL-6 批）：裁段音频 wav 字节流
from .plugin_actions import (
    _pipeline_run_segments_payload,  # E-4（PL-6 批）：转写段落+ranges（编辑版优先）
)
from .plugin_actions import (
    _pipeline_run_versions_payload,  # AI-3 复核 fix-4：run 域版本链清单+两版 diff
)
from .plugin_actions import (  # PL-3 接驳批（2026-11-20 复核修复）：插件/流水线读面
    _pipeline_detail_payload,
    _pipeline_run_payload,
    _pipelines_payload,
    _plugin_check_payload,
    _plugins_payload,
)
from .plugin_actions.recipes_actions import (  # Studio 2.0 Phase 1（§2.1/§2.2）
    _pipelines_preflight_payload,  # 运行前透明预检（纯读零 LLM 零落盘）
    _pipelines_recipes_payload,  # 官方配方墙（ready 按插件区实时算）
)
from .quality_actions import (  # Wave 4 B5：类型化引用图谱 + 编审批注只读面
    _article_citations_payload,
    _editorial_latest_payload,
    provenance_payload as _provenance_payload,  # Wave D-1 M1
)
from .security import (
    _HTML_CTYPE,
    _JSON_CTYPE,
    _HttpError,
    _json_bytes,
    _StudioContext,
)
from .settings import _settings_payload
from .settings import _sources_domain as _sources_list
from .topic_radar_payload import (
    _topic_radar_payload,  # Phase D F78.4：/api/topic_radar 读面
)
from .tts_actions import _tts_file_response  # G-T5 朗读：MP3 字节流（内嵌 <audio> 播放面）
from .version_actions import _article_diff_payload  # E-6 §3.7：版本池清单 + 两版 diff（纯读）
from .video_actions import (  # Wave 5 B6-2 + C3：讲解视频状态、分镜预览与轻量包导出流
    _video_export_response,
    _video_status_payload,
    _video_storyboard_payload,
)
from .visual_payload import (  # Phase C F70-F74：/api/visual 族 GET 载荷
    _visual_design_payload,
    _visual_presets_payload,
    _visual_templates_payload,
)
from .xhs_deck_actions import _xhs_deck_payload  # Wave 5 B6-1：小红书 3:4 多页图卡 Deck 读面


class _RouteSet:
    """GET 路由集合：精确路由 + 动态前缀段（R4 /api/jobs/<id> 先例；
    PL-3 接驳批 2026-11-20 增 /api/plugins/<id>/check、/api/pipelines/<id>、
    /api/pipelines/runs/<run_id> 三族——多前缀化）。

    server.py 的分派只做 `path in _GET_ROUTES`（R2 拆分边界不动 server.py），
    动态段以本含 __contains__ 的集合对象承载；__iter__ 仅暴露精确路由
    （既有消费方只按精确路由迭代——契约锁不锁动态段形状，动态段形状由
    端点层白名单回验防穿越）。
    """

    __slots__ = ("_exact", "_prefixes")

    def __init__(
        self,
        exact: frozenset[str],
        prefixes: tuple[str, ...] = ("/api/jobs/",),
    ) -> None:
        self._exact = exact
        self._prefixes = prefixes

    def __contains__(self, path: object) -> bool:
        if not isinstance(path, str):
            return False
        if path in self._exact:
            return True
        return any(path.startswith(prefix) and len(path) > len(prefix) for prefix in self._prefixes)

    def __iter__(self) -> Iterator[str]:
        return iter(self._exact)


# 动态 GET 前缀族（_RouteSet prefixes 的唯一权威；对拍锁
# test_frontend_api_literals_covered_by_backend_surface 消费——改这里须同步门）
GET_DYNAMIC_PREFIXES: tuple[str, ...] = (
    "/api/jobs/",  # R4：单任务读面
    "/api/plugins/",  # §3.19：/api/plugins/<id>/check
    "/api/pipelines/",  # §3.19：/api/pipelines/<id> 与 /api/pipelines/runs/<run_id>
)

# B2 SSE 长连接 GET 旁路路由（2026-12-03，正典=musespiral-AB演进-02 §2.4）：
# 流式 text/event-stream 由 server.py 直接分派（不经 _get_response 整包 bytes 返回，
# 严禁 gzip）；与 _BINARY_POST_ROUTES 同构，由 test_architecture 与 _GET_ROUTES 取并集对拍。
_SSE_GET_ROUTES: frozenset[str] = frozenset({"/api/events"})

_GET_ROUTES = _RouteSet(
    frozenset(
        {
            "/api/articles",
            "/api/article",
            "/api/article/html",
            "/api/article/review",
            "/api/article/body",  # R7：编辑 tab 载入正文（frontmatter 不含）
            # §3.17 新增（E-6 版本 diff 2026-11-19，正典=《musespiral-专业创作者视角
            # 深度评审与改进-2026-11-18》§3.7）：版本池清单 + 任意两版对比
            # （纯读——无 v1/v2 只回清单，有则附 hunks 与红删绿增 HTML）
            "/api/article/diff",
            # §3.22 新增（N-5 多平台并排预览 2026-11-21，正典=《mdpub-优化重构
            # 与后续开发总体方案-2026-11-19》§二 N-5）：物料包清单 + 单平台
            # payload/原文/diff（纯读双态——无 platform 只回清单，有则附
            # payload 头部字段与红删绿增 HTML；diff 复用 E-6 core/version/diff
            # 引擎；残包 200 available:false 不 400）。GET 46→47。
            "/api/article/pack",
            "/api/annotations",  # R7：批注 sidecar 读取（增删走 POST 动作）
            "/api/platforms",
            "/api/stats",
            "/api/meta",
            "/api/health",  # §十七 F20：环境健康面板（只读零新安全面）
            # W1-B1 新增（2026-11-23，正典=《musespiral-运维发布改良设计-
            # 2026-11-23》§二 W1-B1）：轻量探针五键（ok/version/uptime_s/
            # jobs_pending/materials_total）——ctl.sh smoke 与外部探针消费；
            # /api/health 九键形状不动（前端四消费方零字节）。GET 49→50。
            "/api/healthz",
            "/api/jobs",  # R4：任务列表（顶栏任务面板数据面）
            "/api/discover",  # 第十二期 F30：知识库选题候选（KB 根内只读扫描；收编过渡期形状不变）
            "/api/discover/star",  # 档A M0：收藏星标 triage.starred（GET 读集合+最近记录）
            "/api/materials",  # 第二十期 F56：素材查询+评分现算（发现页收编后端，M2；UI 归 M3）
            "/api/materials/facets",  # Phase 1（2026-12-15）：左轨全库聚合读面（零截断误差）
            "/api/materials/detail",  # M3：素材详情（血统引用状态）+ 删除连坐预览
            "/api/materials/render",  # 素材查看器批（2026-11-26）：md→HTML 沙箱渲染数据面
            "/api/materials/file",  # 第二十一期 F60：素材文件字节流（三道门；与 /asset 同构不同域）
            "/api/materials/tags",  # 第二十一期 F63：标签频次表（全库现算 count 降序）
            "/api/materials/books",  # 跨菜单工作流（2026-12-07）：素材库整书折叠聚合投影
            "/api/materials/collections",  # 第二十一期 F62：手工集合清单（GET/POST 双态路径）
            # ARCH-5 新增（2026-11-22 语义基础设施，正典=《musespiral-极限架构
            # 与功能扩展总规划-2026-11-21》§ARCH-5）：统一搜索读面
            # （q + mode=keyword|semantic|hybrid；语义缺位自动降级为关键词+
            # 标签——search_service 降级承诺；FEAT-1 的后端数据面，UI 归
            # FEAT-1 批）。GET 47→48。
            "/api/materials/search",
            # §3.20 新增（P2 素材再加工循环 2026-11-20，正典=《musespiral-格式生态
            # 与素材流转能力分析-2026-11-20》§3.3）：derived 素材打磨版本列表
            # + 同链两版对比（纯读；diff 复用 E-6 版本 diff 引擎，红删绿增
            # html 同款产物面）。GET 44→46。
            "/api/materials/iterations",
            "/api/materials/iterations/diff",
            "/api/settings",  # 第十八期 F46/F47：设置面只读（kb+ai 两域，key 恒布尔）
            "/api/sources",  # 第二十期 F53（M4）：源清单+素材计数（设置「源连接」域同源）
            "/api/sources/schema",  # v1.5 Wave 1：连接器自描述 Schema 读面（GET +1）
            "/api/compose",  # 第十八期 F48：创作台会话清单（M2；UI 归 M3）
            "/api/compose/session",  # 第十八期 F48：单会话详情（素材/当前稿/轮次）
            # FEAT-P1B（2026-11-23）：写作节奏读面——近 30 天字数增量/连续天数/
            # 周目标进度，纯读零写（数据源=各 .compose 的 rounds 历史）。
            "/api/writing_stats",
            "/api/plan",  # P4 排期周历（契约 §3.2-2）：plan_service 只读文字周历
            "/api/ingest/status",  # B 采集扩展（第二十一期）：源健康/pending 待决区/锁占用
            "/api/visual/design",  # Phase C F70-F74：设计稿详情（SVG 载入重过白名单）
            "/api/visual/templates",  # Phase C F74：模板注册表元数据
            "/api/visual/presets",  # Phase C F74：预设清单
            "/api/agent/runs",  # Phase D F75.4：编排运行清单/详情（只读，?id= 双模式）
            "/api/topic_radar",  # Phase D F78.4：选题雷达快照读面（只读 latest；空态 snapshot:null）
            "/api/ai/usage",  # G1 批 F1：AI 用量日汇总（ai_usage.jsonl 现算；与 CLI ai usage 同数）
            "/api/ai/usage/summary",  # v1.1 Wave 2：全局任务与 AI 成本托盘汇总读面
            "/api/ai/budget",  # G1 批 F1：三层预算读（全局两键+per_task 覆盖）
            "/api/studio/home",  # v1.1 Wave 2：今日工作台 #home 聚合读面
            "/api/style-dna",  # v1.1 Wave 3 C1：跨作品风格基因库读面
            "/api/feedback/constraints",  # v1.1 Wave 3 C2：已确认读者反馈约束读面
            "/api/radar/dates",  # v1.4 Wave 2 F2：资讯雷达历史日报日期清单读面
            "/api/radar/preview",  # v1.3 Wave 1 E1：资讯雷达日报可视化预览读面
            "/api/media/preview",  # G1 文生图：预览字节流（A-2 服务端临时文件的消费面）
    # 闭环收口 C2（2026-12-01，正典=《musespiral-闭环收口-功能与后端设计-2026-12-01》
    # §7.3/§10.1）：预览版本树——按根汇总未过期节点（纯读；版本树随预览 24h GC 消失）。
    # 精确路由（id 走 query，与 /api/media/preview 精确匹配互不遮蔽）。GET 59→60。
    "/api/media/preview/tree",
            # §3.9 新增（R0 书源功能 2026-11-18：四读面——索引/单源详情/订阅清单/引擎状态）
            "/api/booksource",
            "/api/booksource/one",
            "/api/booksource/subs",
            "/api/booksource/engine",
            # §3.10 新增（R3 书源接驳+R3.5 提炼 2026-11-18：三读面——详情/目录/
            # 章节原文（素材详情「查看原始章节」按需加载面））
            "/api/book/info",
            "/api/book/toc",
            "/api/book/original",
            # 2026-11-24 源中枢重设计批：阅读面板「未入库先读章」（零落盘）
            "/api/book/chapter",
            # 跨菜单工作流（2026-12-07）：已注册本地书 UTF-8 TXT 下载流（GET 79→81）
            "/api/book/export/file",
            # Tier C C0 书稿树域（2026-12-04，契约 §3.29，正典=《musespiral-TierC-01-
            # 书稿树与写作台-功能与后端设计-2026-12-04》§0.5/§二）：书架 / 总览 /
            # 节点读面 / 快照清单（纯读）。/api/book 的既有 /api/book/{info,toc,
            # original,chapter}（书源域）互不相交——精确路由匹配。GET 65→69。
            # （beats / reopen/impact 两读面随 C3/C4 落位再登记。）
            "/api/books",
            "/api/book",
            "/api/book/node",
            "/api/book/snapshots",
            # Tier C C2 小说能力包（2026-12-04，契约 §3.30，正典=TierC-02 §0.4）：
            # Codex 实体卡列表 / 场景上下文预览（两读面，纯读、零 LLM）。
            # GET 69→71。
            "/api/book/codex",
            "/api/book/context",
            # Tier C C3 节拍与按拍扩写（2026-12-04，契约 §3.29.2，正典=TierC-01
            # §四）：章节节拍表读面（绑定状态 + 校验 issues + 候选节拍表清单，
            # 纯读零 LLM）。GET 71→72。
            "/api/book/beats",
            # Tier C C4 账本·抽取·伏笔·POV·定稿重开（2026-12-04，契约 §3.30，
            # 正典=TierC-02 §0.4 / TierC-01 §2.5）：伏笔注册表（宿主态+派生态+
            # 告警）/ 抽取提案清单 / 确定性 POV 审计（零 LLM 纯读）/ 重开影响
            # 分析（纯读零写入，先于 reopen 呈现六类影响）。GET 72→76。
            "/api/book/hooks",
            "/api/book/patches",
            "/api/book/pov/audit",
            "/api/book/reopen/impact",
            # Tier C C5 IP 衍生（2026-12-04，契约 §3.31，正典=TierC-03 §0.4）：
            # 衍生物清单（按章：分镜状态 / 关键帧进度 / 有声书进度 / stale，
            # 纯读零 LLM）。GET 76→77。
            "/api/book/derive",
            # Tier C F3 衍生页签（2026-12-05，04 §十四偏离 #9）：关键帧图片字节流
            # （kind=preview 读媒体预览区 24h TTL / kind=asset 读已确认帧 assets/；
            # 三道门同 /api/media/preview）。GET 77→78。
            "/api/book/derive/file",
            # B1 本地书籍（2026-11-26，契约 §3.27，正典=《musespiral-三线扩展设计
            # -本地TXT书籍-视觉编辑2-多媒体-2026-11-26》§1.2）：书架清单 / 详情 /
            # 目录（bookengine 同形）/ 单章正文（引用型现取、cap 200k）。四读面
            # 全走精确路由（id/n 是 query 参数不是路径段——本地书 id 恒定 12 位
            # 十六进制，无动态段必要）。GET 51→55。
            "/api/localbook/list",
            "/api/localbook/info",
            "/api/localbook/toc",
            "/api/localbook/chapter",
            # §3.16 新增（G-T5 TTS 朗读 2026-11-19，调研吸收 §六）：朗读产物
            # MP3 字节流（内嵌 <audio src> 直指，仅 .mp3 + 魔数复核）
            "/api/tts/file",
            # §3.19 新增（PL-3 插件系统接驳批 2026-11-20 复核修复，插件系统设计
            # §十二 as-built）：插件清单 + 流水线清单（精确面）；动态段
            # /api/plugins/<id>/check、/api/pipelines/<id>、/api/pipelines/runs/
            # <run_id> 由 _RouteSet 前缀承载 + _get_response 白名单分派。
            # GET 42→44（动态三族另计）。
            "/api/plugins",
            "/api/pipelines",
            # W1 提示词中心（2026-11-29，正典=《musespiral-提示词中心-功能与
            # 后端设计-2026-11-29》§6.1/§6.5）：提示词库两读面——列表（筛选/
            # 搜索/排序）与单条详情（含全部版本）。精确路由（id 走 query，
            # 与 /api/localbook 同形——本地固定 id 面无需动态段）。GET 56→58。
            "/api/prompts",
            "/api/prompt",
            # W4 导入导出与起步模板（2026-11-30，同上 §6.1/§3.1 F7）：导出读面——
            # 全库或 ?ids= 指定的记录 → {schema, exported_at, items}（与导入同一种
            # JSON）。精确路由（ids 走 query）。GET 58→59。
            "/api/prompts/export",
            # Wave 4 B5（2026-12-03，正典=musespiral-AB演进-03 §3/§6.4）：类型化引用解析与
            # 编审批注最新快照读面（纯读，article 走 query）。GET 61→63。
            "/api/article/citations",
            "/api/editorial/latest",
            # Wave 5 B6（2026-12-03，正典=musespiral-AB演进-03 §4/§6.4）：小红书 3:4 多页图卡 Deck
            # 与确定性讲解视频状态读面（纯读，article 走 query）。GET 63→65。
            "/api/xhs_deck",
            "/api/video/status",
            "/api/video/storyboard",  # v1.1 Wave 4 C3：分镜前置切卡预览读面
            # Wave B-3 B3-S1（2026-12-08，正典=musespiral-WaveB3-视觉多页图卡与媒体工作台-
            # 详细设计-2026-12-07 §3.4.1）：讲解视频轻量物料包导出流（剪映/Premiere/
            # DaVinci 通用 ZIP：图卡 PNG + 音频 + SRT + 分镜脚本 + 清单；默认不打包
            # 成品 MP4）。只读字节流，article/include_mp4 走 query。GET 81→82。
            "/api/video/export",
            # 拆书实验室（2026-12-06，契约 §3.32，正典=《musespiral-拆书实验室-功能与后端
            # 设计-2026-12-06》§5.1）：拆解 run 列表 + 模板列表（?run= 时回单 run 详情，
            # 纯读零 LLM；拆解产物在 `<root>/_deconstruct/`，不属于任何书目录）。
            # GET 78→79。
            "/api/deconstruct",
            # SB-M3 百万级长篇逆向设定集读面（2026-12-12，正典=《musespiral-百万级长篇逆向
            # 设定集详细设计-2026-12-12》§4.2/§5.2）：六栏总览 / 消歧表原文 / 单卡 / 2D 情节矩阵
            # （实测同构 ``PlotMatrixInput``），纯读零 LLM。GET 93→94。
            "/api/deconstruct/bible",
            # Wave D-1 M1（2026-12-10）：文风读面与原创度台账。GET 82→84。
            "/api/voice",
            # Wave 1-1B（2026-12-17）：持久化 Brand Kit 视觉资产包读面
            "/api/brand_kits",
            "/api/podcast/status",
            "/api/provenance/report",
            # Wave D-1 M2（2026-12-10）：归因与 Git 灾备状态。GET 84→86。
            "/api/insight/attribution",
            "/api/backup/status",
            # Studio 2.0 Phase 1（2026-12-10，正典=《musespiral-Studio2.0-Phase1-
            # 设置重构与流水线心流-详细设计-2026-12-10》§2.1/§2.2）：官方配方墙
            # （4 条内置配方 + 实时插件就绪度）与运行前透明预检（纯读零 LLM 零
            # 落盘）。两条精确路由 + POST /api/pipelines 保留 id 拒存
            # （_RESERVED_PIPE_IDS）防遮蔽 /api/pipelines/<id> 动态段。GET 86→88。
            "/api/pipelines/recipes",
            "/api/pipelines/preflight",
            # 拆书与素材架构补强 P1-2（2026-12-11）：素材预加工候选批量读面
            # （纯读 sidecar；POST 同路径走 enrich_actions.ROUTES 建 job）。GET 88→89。
            "/api/materials/enrich",
            # 素材架构 P2-1（2026-12-11，正典=《musespiral-素材架构P2-Highlight与
            # 证据矩阵-详细设计-2026-12-10》§1.4）：文内 Highlight 双模式只读面
            # （?id= 单素材锚定 / ?all=1 跨素材精选；POST 同路径走
            # highlights_actions.ROUTES 四动作）。GET 89→90（总控累积值）。
            "/api/materials/highlights",
            # Wave E 移动端传书（2026-12-11，正典=《musespiral-WaveE-移动端传书与碎片
            # 捕获-详细设计-2026-12-10》§3.2）：捕获窄门三读面——连通性探针 / 捕获状态
            # （令牌掩码 + CORS 白名单，**永不回显明文**）/ 最近本地书 + 捕获碎片（纯读，
            # 不含正文与绝对路径）。/api/capture/config 为 GET/POST 双态（POST 写白名单
            # 走 actions.capture_actions 四动作面）。GET 90→93（总控累积值）。
            "/api/capture/ping",
            "/api/capture/config",
            "/api/mobile/recent",
            "/asset",  # 预览图片（§15.1 预览所需；仅图片白名单 + root 内）
        }
    ),
    prefixes=GET_DYNAMIC_PREFIXES,
)


def _get_response(
    ctx: _StudioContext, path: str, query: dict[str, list[str]]
) -> tuple[int, str, bytes]:
    """GET 路由分派 → (状态码, Content-Type, body)。"""
    if path == "/api/articles":
        return 200, _JSON_CTYPE, _json_bytes(_articles_payload(ctx, query))
    if path == "/api/article":
        return 200, _JSON_CTYPE, _json_bytes(_article_payload(ctx, query))
    if path == "/api/article/html":
        return 200, _HTML_CTYPE, _article_html(ctx, query).encode("utf-8")
    if path == "/api/article/review":
        return 200, _HTML_CTYPE, _article_review(ctx, query).encode("utf-8")
    if path == "/api/article/body":
        return 200, _JSON_CTYPE, _json_bytes(_article_body_payload(ctx, query))
    if path == "/api/article/diff":  # E-6 §3.7：版本清单（+ 可选两版 diff，纯读）
        return 200, _JSON_CTYPE, _json_bytes(_article_diff_payload(ctx, query))
    if path == "/api/article/pack":  # N-5 §3.22：物料包清单（+ 单平台 payload/diff，纯读）
        return 200, _JSON_CTYPE, _json_bytes(_article_pack_payload(ctx, query))
    if path == "/api/article/citations":  # Wave 4 B5：类型化引用令牌解析（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_article_citations_payload(ctx, query))
    if path == "/api/editorial/latest":  # Wave 4 B5：最新编审批注与过期校验（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_editorial_latest_payload(ctx, query))
    if path == "/api/xhs_deck":  # Wave 5 B6-1：小红书 3:4 多页图卡 Deck 读面（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_xhs_deck_payload(ctx, query))
    if path == "/api/video/status":  # Wave 5 B6-2：确定性讲解视频状态与分镜读面（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_video_status_payload(ctx, query))
    if path == "/api/video/storyboard":  # v1.1 Wave 4 C3：分镜前置切卡预览读面（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_video_storyboard_payload(ctx, query))
    if path == "/api/video/export":  # Wave B-3 B3-S1：轻量物料包 ZIP 字节流（三道门）
        return _video_export_response(ctx, query)
    if path == "/api/annotations":
        return 200, _JSON_CTYPE, _json_bytes(_annotations_payload(ctx, query))
    if path == "/api/platforms":
        return 200, _JSON_CTYPE, _json_bytes(_platforms_payload())
    if path == "/api/stats":
        return 200, _JSON_CTYPE, _json_bytes(_stats_payload(ctx))
    if path == "/api/meta":
        return 200, _JSON_CTYPE, _json_bytes(_meta_payload(ctx))
    if path == "/api/health":
        include_doctor = (query.get("doctor") or [""])[0] == "1"
        return 200, _JSON_CTYPE, _json_bytes(_health_payload(ctx, include_doctor=include_doctor))
    if path == "/api/healthz":  # W1-B1：轻量探针五键（jobs/materials 同源复用）
        return 200, _JSON_CTYPE, _json_bytes(_healthz_payload())
    if path == "/api/jobs":
        return 200, _JSON_CTYPE, _json_bytes(_jobs_payload())
    if path == "/api/discover":
        return 200, _JSON_CTYPE, _json_bytes(_discover_payload(ctx, query))
    if path == "/api/materials":
        return 200, _JSON_CTYPE, _json_bytes(_materials_payload(ctx, query))
    if path == "/api/materials/facets":
        return 200, _JSON_CTYPE, _json_bytes(_material_facets_payload(ctx))
    if path == "/api/materials/search":  # ARCH-5：统一搜索（关键词/语义/三路合并）
        return 200, _JSON_CTYPE, _json_bytes(_material_search_payload(ctx, query))
    if path == "/api/materials/detail":
        return 200, _JSON_CTYPE, _json_bytes(_material_detail_payload(ctx, query))
    if path == "/api/materials/render":  # 素材查看器批（2026-11-26）
        return 200, _JSON_CTYPE, _json_bytes(_materials_render_payload(ctx, query))
    if path == "/api/materials/file":
        return _material_file_response(ctx, query)
    if path == "/api/materials/tags":
        return 200, _JSON_CTYPE, _json_bytes(_material_tags_payload(ctx))
    if path == "/api/materials/books":
        return 200, _JSON_CTYPE, _json_bytes(_material_books_payload(ctx, query))
    if path == "/api/materials/collections":
        return 200, _JSON_CTYPE, _json_bytes(_material_collections_payload(ctx))
    if path == "/api/materials/enrich":  # P1-2：预加工候选批量读（纯读，ids 走 query）
        return 200, _JSON_CTYPE, _json_bytes(_materials_enrich_payload(ctx, query))
    if path == "/api/materials/highlights":  # P2-1：文内 Highlight 双模式只读（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_materials_highlights_payload(ctx, query))
    # Wave E 移动端传书（2026-12-11，契约 §3.2 作用域矩阵）：捕获窄门三读面
    if path == "/api/capture/ping":  # 连通性探针（窄门带 Bearer）
        return 200, _JSON_CTYPE, _json_bytes(_capture_ping_payload())
    if path == "/api/capture/config":  # 令牌掩码 + CORS 白名单（仅本机回环）
        return 200, _JSON_CTYPE, _json_bytes(_capture_config_payload())
    if path == "/api/mobile/recent":  # 最近本地书 + 捕获碎片（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_capture_recent_payload(query))
    # P2 素材再加工循环（契约 §3.20）：版本列表 + 同链两版 diff（纯读）
    if path == "/api/materials/iterations":
        return 200, _JSON_CTYPE, _json_bytes(_material_iterations_payload(ctx, query))
    if path == "/api/materials/iterations/diff":
        return 200, _JSON_CTYPE, _json_bytes(_material_iterations_diff_payload(ctx, query))
    if path == "/api/discover/star":
        return 200, _JSON_CTYPE, _json_bytes(_discover_star_payload(ctx, query))
    if path == "/api/settings":
        return 200, _JSON_CTYPE, _json_bytes(_settings_payload(ctx))
    if path == "/api/sources":
        return 200, _JSON_CTYPE, _json_bytes(_sources_list())
    if path == "/api/sources/schema":
        from ..services import sources_service as _src_svc

        return 200, _JSON_CTYPE, _json_bytes(_src_svc.sources_schema_payload())
    if path == "/api/compose":
        return 200, _JSON_CTYPE, _json_bytes(_compose_sessions_payload(ctx))
    if path == "/api/compose/session":
        return 200, _JSON_CTYPE, _json_bytes(_compose_session_payload(ctx, query))
    if path == "/api/writing_stats":  # FEAT-P1B：写作节奏读面（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_writing_stats_payload(ctx, query))
    if path == "/api/plan":
        return 200, _JSON_CTYPE, _json_bytes(_plan_payload(ctx, query))
    if path == "/api/ingest/status":
        return 200, _JSON_CTYPE, _json_bytes(_ingest_status_payload(ctx, query))
    if path == "/api/visual/design":
        return 200, _JSON_CTYPE, _json_bytes(_visual_design_payload(ctx, query))
    if path == "/api/visual/templates":
        return 200, _JSON_CTYPE, _json_bytes(_visual_templates_payload())
    if path == "/api/visual/presets":
        return 200, _JSON_CTYPE, _json_bytes(_visual_presets_payload())
    if path == "/api/agent/runs":
        return 200, _JSON_CTYPE, _json_bytes(_agent_runs_payload(ctx, query))
    if path == "/api/topic_radar":
        return 200, _JSON_CTYPE, _json_bytes(_topic_radar_payload(ctx, query))
    if path == "/api/ai/usage":
        return 200, _JSON_CTYPE, _json_bytes(_ai_usage_payload(ctx, query))
    if path == "/api/ai/usage/summary":
        return 200, _JSON_CTYPE, _json_bytes(_ai_usage_summary_payload(ctx, query))
    if path == "/api/ai/budget":
        return 200, _JSON_CTYPE, _json_bytes(_ai_budget_payload(ctx))
    if path == "/api/studio/home":
        return 200, _JSON_CTYPE, _json_bytes(_home_payload(ctx))
    if path == "/api/style-dna":
        return 200, _JSON_CTYPE, _json_bytes(_style_dna_list_payload(ctx, query))
    if path == "/api/feedback/constraints":
        return 200, _JSON_CTYPE, _json_bytes(_feedback_constraints_payload(ctx, query))
    if path == "/api/radar/dates":
        return 200, _JSON_CTYPE, _json_bytes(_radar_dates_payload(ctx, query))
    if path == "/api/radar/preview":
        return 200, _JSON_CTYPE, _json_bytes(_radar_preview_payload(ctx, query))
    if path == "/api/media/preview":
        return _media_preview_response(ctx, query)
    if path == "/api/media/preview/tree":  # 闭环收口 C2 §7.3：预览版本树（纯读）
        return 200, _JSON_CTYPE, _json_bytes(_media_preview_tree_payload(ctx, query))
    # W1 提示词中心（2026-11-29，契约 §6.1）：库清单 + 单条详情
    if path == "/api/prompts":
        return 200, _JSON_CTYPE, _json_bytes(_prompts_payload(ctx, query))
    if path == "/api/prompts/export":  # W4：导出（全库或 ?ids=）
        return 200, _JSON_CTYPE, _json_bytes(_prompts_export_payload(ctx, query))
    if path == "/api/prompt":
        return 200, _JSON_CTYPE, _json_bytes(_prompt_payload(ctx, query))
    # R0 书源功能（契约 §3.9）：四读面
    if path == "/api/booksource":
        return 200, _JSON_CTYPE, _json_bytes(_booksource_payload(ctx, query))
    if path == "/api/booksource/one":
        return 200, _JSON_CTYPE, _json_bytes(_booksource_one_payload(ctx, query))
    if path == "/api/booksource/subs":
        return 200, _JSON_CTYPE, _json_bytes(_booksource_subs_payload(ctx, query))
    if path == "/api/booksource/engine":
        return 200, _JSON_CTYPE, _json_bytes(_booksource_engine_payload(ctx, query))
    # 拆书实验室（契约 §3.32）：run 列表 + 模板列表（?run= 回单 run 详情，纯读）
    if path == "/api/deconstruct":
        return 200, _JSON_CTYPE, _json_bytes(_deconstruct_payload(ctx, query))
    # SB-M3 逆向设定集读面：?section=overview|resolution|card|matrix（纯读零 LLM）
    if path == "/api/deconstruct/bible":
        return 200, _JSON_CTYPE, _json_bytes(_bible_payload(ctx, query))
    if path == "/api/voice":
        return 200, _JSON_CTYPE, _json_bytes(_voice_payload(ctx, query))
    if path == "/api/brand_kits":
        return 200, _JSON_CTYPE, _json_bytes(_brand_kits_payload(ctx, query))
    if path == "/api/podcast/status":
        return 200, _JSON_CTYPE, _json_bytes(_podcast_status_payload(ctx, query))
    if path == "/api/provenance/report":
        return 200, _JSON_CTYPE, _json_bytes(_provenance_payload(ctx, query))
    if path == "/api/insight/attribution":
        return 200, _JSON_CTYPE, _json_bytes(_attribution_payload(ctx, query))
    if path == "/api/backup/status":
        return 200, _JSON_CTYPE, _json_bytes(_backup_status_payload(ctx, query))
    # R3 书源接驳+R3.5 提炼（契约 §3.10）：三读面
    if path == "/api/book/info":
        return 200, _JSON_CTYPE, _json_bytes(_book_info_payload(ctx, query))
    if path == "/api/book/toc":
        return 200, _JSON_CTYPE, _json_bytes(_book_toc_payload(ctx, query))
    if path == "/api/book/original":
        return 200, _JSON_CTYPE, _json_bytes(_book_original_payload(ctx, query))
    if path == "/api/book/chapter":
        return 200, _JSON_CTYPE, _json_bytes(_book_chapter_payload(ctx, query))
    if path == "/api/book/export/file":
        return _localbook_export_file_response(ctx, query)
    # Tier C C0 书稿树域（契约 §3.29）：四读面（书架/总览/节点/快照清单）
    if path == "/api/books":
        return 200, _JSON_CTYPE, _json_bytes(_books_payload(ctx, query))
    if path == "/api/book":
        return 200, _JSON_CTYPE, _json_bytes(_book_overview_payload(ctx, query))
    if path == "/api/book/node":
        return 200, _JSON_CTYPE, _json_bytes(_book_node_payload(ctx, query))
    if path == "/api/book/snapshots":
        return 200, _JSON_CTYPE, _json_bytes(_book_snapshots_payload(ctx, query))
    if path == "/api/book/codex":
        return 200, _JSON_CTYPE, _json_bytes(_codex_payload(ctx, query))
    if path == "/api/book/context":
        return 200, _JSON_CTYPE, _json_bytes(_context_payload(ctx, query))
    # Tier C C3 节拍读面（契约 §3.29.2）：章节节拍表
    if path == "/api/book/beats":
        return 200, _JSON_CTYPE, _json_bytes(_beats_payload(ctx, query))
    # Tier C C4 读面（契约 §3.30）：伏笔注册表 / 抽取提案 / 确定性 POV 审计 / 重开影响分析
    if path == "/api/book/hooks":
        return 200, _JSON_CTYPE, _json_bytes(_hooks_payload(ctx, query))
    if path == "/api/book/patches":
        return 200, _JSON_CTYPE, _json_bytes(_patches_payload(ctx, query))
    if path == "/api/book/pov/audit":
        return 200, _JSON_CTYPE, _json_bytes(_pov_audit_payload(ctx, query))
    if path == "/api/book/reopen/impact":
        return 200, _JSON_CTYPE, _json_bytes(_reopen_impact_payload(ctx, query))
    # Tier C C5 IP 衍生（契约 §3.31）：衍生物清单（读）
    if path == "/api/book/derive":
        return 200, _JSON_CTYPE, _json_bytes(_derive_payload(ctx, query))
    # Tier C F3 衍生页签（04 §十四偏离 #9）：关键帧图片字节流（读）
    if path == "/api/book/derive/file":
        return _derive_file_response(ctx, query)
    # B1 本地书籍（契约 §3.27）：四读面（书架/详情/目录/单章正文）
    if path == "/api/localbook/list":
        return 200, _JSON_CTYPE, _json_bytes(_localbook_list_payload(ctx, query))
    if path == "/api/localbook/info":
        return 200, _JSON_CTYPE, _json_bytes(_localbook_info_payload(ctx, query))
    if path == "/api/localbook/toc":
        return 200, _JSON_CTYPE, _json_bytes(_localbook_toc_payload(ctx, query))
    if path == "/api/localbook/chapter":
        return 200, _JSON_CTYPE, _json_bytes(_localbook_chapter_payload(ctx, query))
    # G-T5 TTS 朗读（契约 §3.16）：MP3 字节流（三道门在 tts_actions）
    if path == "/api/tts/file":
        return _tts_file_response(ctx, query)
    # PL-3 插件系统接驳批（契约 §3.18）：清单两精确面 + 三族动态段
    # （顺序敏感：runs/ 前缀先于通用 /api/pipelines/<id> 分支）
    if path == "/api/plugins":
        return 200, _JSON_CTYPE, _json_bytes(_plugins_payload())
    if path.startswith("/api/plugins/") and path.endswith("/check"):
        plugin_id = path[len("/api/plugins/") : -len("/check")]
        if not plugin_id or "/" in plugin_id:
            raise _HttpError(404, f"未知路由: {path}")
        return 200, _JSON_CTYPE, _json_bytes(_plugin_check_payload(ctx, plugin_id))
    if path == "/api/pipelines":
        return 200, _JSON_CTYPE, _json_bytes(_pipelines_payload())
    # Studio 2.0 Phase 1（§2.1/§2.2）：两条精确 GET 必须先于下方
    # `/api/pipelines/` 动态前缀分支（否则 "recipes"/"preflight" 会被当成
    # 流水线 id 走进 _pipeline_detail_payload → 404）。
    if path == "/api/pipelines/recipes":
        return 200, _JSON_CTYPE, _json_bytes(_pipelines_recipes_payload(ctx))
    if path == "/api/pipelines/preflight":
        return 200, _JSON_CTYPE, _json_bytes(_pipelines_preflight_payload(ctx, query))
    # E-4 转写编辑接驳（PL-6 批，契约 §3.19）：runs/<run_id> 下两动态读面
    # ——segments（编辑版优先）/ audio（裁段 wav 字节流，tts 文件流同先例）。
    # 须先于通用 runs/<run_id> 分支；run_id 拒斜杠（白名单正则在载荷侧复检）。
    if path.startswith("/api/pipelines/runs/") and path.endswith("/segments"):
        run_id = path[len("/api/pipelines/runs/") : -len("/segments")]
        if not run_id or "/" in run_id:
            raise _HttpError(404, f"未知路由: {path}")
        return 200, _JSON_CTYPE, _json_bytes(_pipeline_run_segments_payload(ctx, run_id))
    if path.startswith("/api/pipelines/runs/") and path.endswith("/audio"):
        run_id = path[len("/api/pipelines/runs/") : -len("/audio")]
        if not run_id or "/" in run_id:
            raise _HttpError(404, f"未知路由: {path}")
        return _pipeline_run_audio_response(ctx, run_id, query)
    # AI-3 复核 fix-4：run 域版本链读面（归档 outputs.vN 的清单+两版 diff）——
    # 动态段 runs/<id>/versions，须先于通用 runs/<id> 分支（同 segments/audio）。
    if path.startswith("/api/pipelines/runs/") and path.endswith("/versions"):
        run_id = path[len("/api/pipelines/runs/") : -len("/versions")]
        if not run_id or "/" in run_id:
            raise _HttpError(404, f"未知路由: {path}")
        return 200, _JSON_CTYPE, _json_bytes(_pipeline_run_versions_payload(ctx, run_id, query))
    if path.startswith("/api/pipelines/runs/"):
        run_id = path[len("/api/pipelines/runs/") :]
        return 200, _JSON_CTYPE, _json_bytes(_pipeline_run_payload(ctx, run_id))
    if path.startswith("/api/pipelines/"):
        pid = path[len("/api/pipelines/") :]
        if not pid or "/" in pid:
            raise _HttpError(404, f"未知路由: {path}")
        return 200, _JSON_CTYPE, _json_bytes(_pipeline_detail_payload(ctx, pid))
    if path.startswith("/api/jobs/"):
        return 200, _JSON_CTYPE, _json_bytes(_job_payload(path[len("/api/jobs/") :]))
    if path == "/asset":
        return _asset_response(ctx, query)
    raise _HttpError(404, f"未知路由: {path}")  # pragma: no cover - 上层已拦
