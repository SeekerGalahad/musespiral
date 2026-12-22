"""Studio 前端结构测试（前端重构正典 Phase 1~4 + M1 前端多文件化 2026-11-18）。

读 M1 双层产物：壳 ui.html（HTML 骨架+视图内联+assets 引用）、
assets/core.js（全部 JS）、assets/core.css（全部 CSS）——断言按标记类型
分文件读取（比单文件时代的「全在一个产物里找」更准）：
  - _source() → 壳：HTML 结构标识（id/data-*/视图 section/静态文案）
  - _js()     → core.js：函数/状态机/fetch 契约字面量
  - _css()    → core.css：token/组件类选择器/响应式规则
不启动服务器、不访问网络、不读写 ~/.musespiral。改前端请改源文件
（ui.tmpl.html/ui.views/ui.css/ui.js）后重建（conftest 会话级已构建），
勿手改产物。

校验范围（2026-11-14 前端重构 Phase 1 起，Phase 3 详情视图 / Phase 4 扩展）：
  - 零外联硬门（M1 升级）：壳+assets 全扫——无 http(s) 引用、无协议相对
    引用、无 @import/url()、所有 <script src>/<link href> 必须 assets/
    相对路径（防 CDN 化）；体积三锚（壳≤48KiB/总量≤400KiB/单文件≤208KiB
    +触发条款）在 tests/test_build_ui.py
  - 设计系统 token 全量（色彩/状态色/字体/六级字号/间距/圆角/阴影）
  - 暗色模式变量覆写（prefers-color-scheme: dark）
  - 38 个 monoline SVG 图标集（Phase 1 24 个 + Phase 2 docs + P1 shell 5 +
    D2 素材类型 6 + PL-3 插件 2）
  - 全局框架：顶栏 48px / 底栏 32px / 三视图结构与导航
  - 基础组件类：btn 四变体 / badge 三色 / card / modal / toast / input / tabs / chips
  - Phase 2 队列视图：卡片网格（2-4 列响应式）/ 封面区 / 印章徽章 / 产物行 /
    检查摘要 / 筛选 chips 下移（全部/草稿/待审/已审/已发布/有问题）/ 骨架屏 /
    拖放 .md 建稿 / 空状态（插画+说明+行动引导）
  - Phase 3 详情视图：编辑 Tab（默认）分屏（textarea+高亮 overlay+行号 | 677px
    实时预览）/ 双侧同步滚动 / 底部状态栏（字数/保存时间/AI 档案）/ ⌘S 保存 /
    划词批注气泡（替代行号点击，POST /api/annotations/add）/ 批注侧栏（时间/
    按批注修改（全文）→annotate_rewrite/删除）/ 变体 Tab 画廊（平台/标题/字数/本地校验/
    预览全文/重新生成/生成物料包/四平台一键）/ 检查 Tab 三分组（格式/渲染/事实
    自检；FAIL 默认展开；WARN/FAIL 附 CLI 修复命令）
  - Phase 4 仪表盘数据故事（§4.4）：统计瓷砖（已发布/待审/总阅读/平台数）+
    纯 CSS 近 30 天趋势柱图（div height %）+ 按平台水平条形（div width %）+
    环境健康独立卡片（未就绪附 CLI 修复命令）；任务面板升级（§5.4：状态图标
    SVG/进度条 phase i-n/相对时间/查看/重试/清空已完成——清空仅收起 done 行，
    failed 常驻保留重试；面板级过滤，jobs.jsonl 留档）；命令面板（⌘K：文章
    搜索/生成变体/创建草稿/检查/跳转；↑↓/Enter/Esc 键盘导航）；⌘⏎ 主操作 /
    ⌘1-4 切 Tab / 队列 ↑↓/Enter 卡片导航（§6.1）
  - fetch 路径集合与 §15.2 契约逐端点一致，动作请求体含 confirm:true
  - 自定义 confirm 弹层（非 window.confirm）与 toast 结构
  - 第十二期 F30「发现」视图：第三导航 Tab / 候选卡片（分数三档 dc-bar +
    四维分解 pbar）/ 来源筛选 chips / 生成骨架按钮与 drafted 状态 / ⌘K 条目
  - 第十八期 F48-F52「创作」视图（M3）：第四导航 Tab / 三栏工作区（素材池+
    章节勾选树+预算仪表 | 分块三态裁决 | 轮次时间线+N-1↔N 按块对照）/
    再生成走 job 面板 / 采纳入稿 confirm / R2 共享渲染层锚滤除 / SVG 图标
    TAG 公共前缀（M3 体积回收：monoline 属性随包装函数单点持有）
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

STUDIO = Path(__file__).resolve().parent.parent / "musespiral" / "studio"
UI = STUDIO / "ui.html"
CORE_JS = STUDIO / "assets" / "core.js"
CORE_CSS = STUDIO / "assets" / "core.css"
VIEWS_JS = STUDIO / "assets" / "views"
VIEWS_HTML = STUDIO / "ui.views"

# §15.2 API 契约逐端点（路径不含 query string）；/api/meta 为 §16 F19-2 新增；
# /api/action/batch_adapt 为第八期轮次四新增（单引号字面量走本契约，重发路径为模板串不计入）；
# /api/health 与 /api/action/fetch 为第九期 F20/F21 新增（fetch 含重发路径字面量，集合去重）；
# Phase 3 零新增端点（变体取数复用 /api/article/body 模板字面量）；
# /api/discover 与 /api/action/discover_draft 为第十二期 F30 新增（发现视图）；
# /api/action/sync_stats 为第十四期 F39 新增（仪表盘健康卡「数据」行回采按钮）；
# /api/settings 与 /api/settings/kb、/api/settings/ai 为第十八期 F46/F47 新增
# （设置面：GET 两域只读 + kb/ai 域写，M1 Group A）
CONTRACT_PATHS = {
    "/api/articles",
    "/api/article",
    "/api/article/html",
    "/api/article/review",
    # N-5 平台适配并排预览（2026-11-21，契约 §3.22）：views/article.js 消费
    # 的物料包清单/单平台 payload+diff 读面（@view:article 块，进 _js() 语料）
    "/api/article/pack",
    "/api/platforms",
    "/api/stats",
    "/api/meta",
    "/api/action/adapt",
    "/api/action/pack",
    "/api/action/publish",
    "/api/action/batch_adapt",
    # W1-B1（2026-11-23）：/api/healthz（轻量探针五键）**刻意不入本集**——它是
    # ctl.sh smoke / 外部探针的机读面，前端零消费（前端仍用九键 /api/health
    # 面板）。本集=前端字面量集合，加入未消费端点会与 test_fetch_paths_match_api_contract
    # 的等值断言冲突；后端路由锁在 test_architecture.CONTRACT_GET_EXACT 单独立册。
    "/api/health",
    "/api/action/fetch",
    # FEAT-P1B 写作节奏（2026-11-23）：洞察「写作节奏」卡数据面（纯读 GET）
    "/api/writing_stats",
    "/api/discover",
    "/api/action/discover_draft",
    "/api/action/sync_stats",
    "/api/settings",
    "/api/settings/kb",
    "/api/settings/ai",
    # Wave B-1 B1-S3（2026-12-08）：新建书稿对话框的「拆书节拍配方」下拉读
    # GET /api/deconstruct 的 templates 列表（失败静默隐藏、不阻塞建书）；
    # 端点本身早已在册（后端路由锁 test_architecture.CONTRACT_GET_EXACT）。
    "/api/deconstruct",
    # /api/compose* 为第十八期 F48-F52 新增（创作台：两 GET + 五 POST 动作，M3 UI）
    "/api/compose",
    "/api/compose/session",
    "/api/compose/new",
    "/api/compose/add",
    "/api/compose/remove_source",  # F-C 2026-11-18：素材撤池
    "/api/compose/generate",
    "/api/compose/decide",
    "/api/compose/adopt",
    # N-1 小说前端（2026-11-20）：前情提要/人物卡六 action 统一端点（E-5 既有端点，
    # 前端首次消费；N-1 零新增——契约锁数不变，见 test_compose_novel）
    "/api/compose/novel-summary",
    # FEAT-2 智能组稿（2026-11-22）：三步向导统一端点（探测=语义搜候选 /
    # 确认=建会话+素材入池+AI 三段式大纲）+ 向导「进入工坊」前的大纲整表覆写
    # （action=replace——G-T2 既有端点的新 action 形态）
    "/api/compose/smart-start",
    "/api/compose/outline",
    # P20 M3 素材视图收编（发现→素材）：分诊/删除连坐/源连接/ingest 端点；
    # /api/discover/star 后端零触碰保留（收编过渡期），UI 不再调用故出契约
    "/api/materials",
    "/api/materials/detail",
    "/api/materials/render",  # 素材查看器批（2026-11-26）
    "/api/materials/search",  # FEAT-1 语义搜索（关键词/语义/混合三模式统一读面）
    "/api/materials/triage",
    "/api/materials/delete",
    "/api/sources",
    "/api/sources/verify",
    "/api/sources/enabled",
    "/api/action/ingest",
    # P3/P4 前端补完（2026-11-16）：refine 两形态（preview/adopt）；/api/plan 排期周历只读
    "/api/action/refine",
    "/api/plan",
    # M3 多模态+B4a 前端接线批（2026-11-16）：上传二进制旁路/视频登记/集合五动作合并端点/
    # 文件字节流/标签频次表（file GET 与 tags GET 均为新增消费面）；
    # /api/ingest/{clip,crawl}=B4a 剪藏预览→采纳与手动爬取入口
    "/api/materials/upload",
    "/api/materials/register",
    # B3 多媒体与视频发布（2026-11-26）：clip 视频登记弹层双入口——本地文件
    # 路径（/… 或 ~/…）走 register-local（读盘落仓+ffprobe/ffmpeg 元数据）；
    # insert_media 走 editor.js（不进本集——本集=ui.js fetch 字面量锁）。
    "/api/materials/register-local",
    "/api/materials/collections",
    "/api/materials/file",
    "/api/materials/tags",
    # N-2 素材闭环前端批（2026-11-21）：spark ⌘⇧I 浮层保存 + 文章反哺三路径提交
    "/api/materials/spark",
    "/api/materials/from-article",
    "/api/ingest/clip",
    "/api/ingest/crawl",
    # Phase C F71 封面工坊（2026-11-17）：视觉设计面板换调 /api/visual 族真预览
    # （render 两段式/save→export 导出链/preset 保存 + presets 拉取）；
    # /api/action/cover 保留为 CLI 对齐面（后端零触碰，前端无调用方）。
    # Phase C F72 社媒图编辑器（2026-11-17）：+GET /api/visual/design（design.json
    # +白名单复验 SVG 载入面；无稿 404→前端缺省稿走 render）
    "/api/visual/design",
    "/api/visual/templates",  # F-B 2026-11-18：色板 slot_hexes 数据面
    "/api/visual/render",
    "/api/visual/save",
    "/api/visual/export",
    "/api/visual/preset",
    "/api/visual/presets",
    # Phase C/D 入口 C（2026-11-17）：洞察选题雷达卡消费 GET /api/topic_radar
    # （Phase D F78.4 读面，test_architecture.CONTRACT_GET_EXACT 已登记；零新增端点）
    "/api/topic_radar",
    # Phase C/D 入口 B（2026-11-17）：建议标签消费 POST /api/action/tags_suggest
    # （Phase D F77 既有端点，test_architecture.CONTRACT_POST_EXACT 已登记；零新增端点）
    "/api/action/tags_suggest",
    # Phase C/D 入口 A（2026-11-17）：AI 综合消费 agent 族三端点（Phase D F75.4/F76.4
    # 既有，test_architecture.CONTRACT_POST_EXACT + CONTRACT_GET_EXACT 均已登记）
    "/api/agent/run",
    "/api/agent/runs",
    "/api/agent/adopt",
    # G1 组合批（2026-11-17）：文生图三动作 + 预览字节流（A-2 临时文件消费面，
    # 前端 <img src> 直指）+ E1 金路径触发 + F1 两读面
    "/api/action/generate_image",
    "/api/action/adopt_generated",
    "/api/action/media_cancel",
    "/api/action/media_verify",
    # 注：GET /api/media/preview 走 <img src>（不进 fetch 字面量集合）——
    # test_architecture.CONTRACT_GET_EXACT 已锁该 GET 面
    # 闭环收口 C4（2026-12-01）前端共享块（assets/imagegen.js）消费面：修图端点 + 预览版本树
    # 查询（后端路由锁同在 test_architecture.CONTRACT_*_EXACT；预览字节流走 <img src>，
    # 同既有 /api/materials/file 形态，不进 fetch 字面量集）。
    "/api/action/edit_image",
    "/api/media/preview/tree",
    # 闭环收口 C3（2026-12-01）后端先行：POST /api/article/apply 同判例**刻意不入本集**——
    # 前端字面量随 C6 应用改写 UI 批出现时再登记；后端路由锁同在 CONTRACT_POST_EXACT。
    # 闭环收口 C6（2026-12-02）：应用改写 UI 落地——views/article-apply.js 的模态发这条 POST
    #（{confirm,article,source,scope?,selected?}，C3 已锁后端路由面），自本批登记入本集；
    # 同批模态用**单引号字面量**读 GET /api/article/body（原仅 mountEdit 走模板串，不入集），
    # 故同批一并登记（后端路由锁同在 test_architecture.CONTRACT_GET_EXACT）。
    "/api/article/apply",
    "/api/article/body",
    "/api/action/pipeline",
    "/api/ai/usage",
    "/api/ai/budget",
    # R4 #books 书籍视图 + R3.5 提炼触点批（2026-11-18）：引擎灯读面（§3.9
    # 既有 GET）+ §3.10 三 GET（info/toc 代理 / original 原文按需加载）+
    # 选章入素材库 POST（book_fetch job 提交面）；步级明细复用既有
    # /api/agent/runs，job 轮询走 `/api/jobs/${id}` 模板串（不入单引号集合）。
    # POST /api/book/search 本批未接（搜索态占位，结果渲染 R4 批）——不入前端契约。
    "/api/booksource/engine",
    # W17 订阅管理前端（2026-11-24）：5 个 booksource 端点全量入契约
    # （subs 清单 / add+del 订阅 / refresh 单+全 / one 已由 refresh 覆盖）
    "/api/booksource/subs",
    "/api/booksource/subs/add",
    "/api/booksource/subs/del",
    "/api/booksource/refresh",
    "/api/sources/probe",  # W2 源中枢重设计批（2026-11-24）：添加源「测试连接」
    "/api/book/chapter",  # W3 阅读面板（2026-11-24）：未入库先读章（零落盘代理）
    "/api/action/bookengine_demo",
    # W8（2026-11-24）：批量审核/打包——前端从零消费变已消费
    "/api/action/batch_check",
    "/api/action/batch_pack",
    "/api/book/search",
    # R4 导入弹窗批（2026-11-18，书源实弹修复与导入弹窗设计 §三）：解析预览
    # POST /api/booksource/import（零落库）+ 落库 POST /api/booksource/import_apply
    # （selections 按 URL + importKeep 三开关）——订阅态「导入书源」入口两步链。
    "/api/booksource/import",
    "/api/booksource/import_apply",
    # Tier C F0（2026-12-04）：#book 书稿视图壳层消费面（04 §6.2 预估 +12 GET 按
    # 「已落地条目」口径修正为 +2 GET +3 POST——写作台块的 GET /api/book/node 等
    # 数据面在 assets/dist 懒加载块内，不在本语料扫描域；POST /api/book/compile
    # 已随 C1 成书编译落地，F1 补回「开始编译」接线并登记本条（04 §十四偏离
    # 记录 #1 的补回项，2026-12-04）；F1–F3 再按实增长）
    "/api/books",
    "/api/book",
    "/api/book/compile",
    "/api/book/create",
    "/api/book/import",
    "/api/book/info",
    "/api/book/toc",
    "/api/book/original",
    "/api/materials/from-chapters",
    # B1 本地书籍（2026-11-26，契约 §3.27，正典=《musespiral-三线扩展设计-本地
    # TXT书籍-视觉编辑2-多媒体-2026-11-26》§1.2/§1.4）：书架四读面 + 三动作 +
    # 选章入素材库 job 提交（前端全量消费；书卡 → 阅读面板 origin 分派）
    "/api/localbook/list",
    "/api/localbook/info",
    "/api/localbook/toc",
    "/api/localbook/chapter",
    "/api/localbook/add",
    "/api/localbook/remove",
    "/api/localbook/reparse",
    "/api/materials/from-local-chapters",
    # 集成接线轮（2026-11-18）：入库进度条「取消」=POST /api/jobs/cancel
    # （协作式取消，R3.5 正典 §2.2——已完成章保留/未完成章放弃+终态 M/N toast）
    "/api/jobs/cancel",
    # PL-3 插件系统前端批（2026-11-20，插件系统设计 §十二）：插件清单 GET /api/plugins、
    # 重扫 POST /api/plugins/refresh、流水线列表/保存 GET|POST /api/pipelines、运行
    # POST /api/pipelines/run（PL-3 复核修复批接驳：动态段 /{id}/run 改精确路径+
    # body id——见契约 §3.18；后端已接驳，前端消费面与路由面的对拍锁在
    # test_architecture.py::test_frontend_api_literals_covered_by_backend_surface）。
    # PL-6 批 E-4 接驳（2026-11-20）：转写编辑保存 POST /api/pipelines/runs/segments
    # （body run_id——PL-3 先例）；仍走模板串的动态 GET：/api/plugins/${id}/check、
    # /api/pipelines/${id}、/api/pipelines/runs/${...}、/runs/${...}/segments、
    # /runs/${...}/audio（后端动态前缀族承载）。
    "/api/plugins",
    "/api/plugins/refresh",
    "/api/pipelines",
    "/api/pipelines/run",
    "/api/pipelines/runs/segments",
    # P1 AI 辅助创作增强批（2026-11-23，契约 §3.26）：质量循环 job 提交 + 标题
    # A/B 三风格（generate 同步 / apply 写回，mode 分流同一端点）——views/
    # article.js 操作 tab 两动作组消费面
    "/api/action/quality_loop",
    "/api/action/title_ab",
    # W1 提示词中心（2026-11-29，前端设计 §4.1–4.4 / §6.1）：库列表（筛选/搜索）
    # + 单条详情两读面 + 保存/星标/恢复/删除四动作。生成/AI/导入导出的入口本批
    # 不出现，故只登记这六个前端消费点。
    "/api/prompts",
    "/api/prompt",
    # W4 导入导出（2026-11-30，契约 §6.1/§3.1 F7）：views/prompts-io.js 消费——导出信封
    # （GET）与导入（POST 动作，冲突策略由 askConfirm 两段问）+ 载入起步模板
    "/api/prompts/export",
    "/api/action/prompt_import",
    "/api/action/prompt_seed",
    "/api/action/prompt_save",
    "/api/action/prompt_star",
    "/api/action/prompt_restore",  # 版本页「恢复」
    "/api/action/prompt_delete",  # 编辑器「删除」（二次确认）
    # 闭环收口 C5（2026-12-02）五个调用点接入（前端设计 §5）：
    #   /api/action/insert_media——compose 插图（cmIllus）/ article 生成封面链（views/article-apply.js）/
    #   editor 生成图片（editor.js 不进本集）把素材图复制进文章 media/；
    #   /api/action/cover——article 生成封面链 route=from-image+write_back（views/article-apply.js）。
    # W2 §4.7 的 /api/action/prompt_from_preview：C5 曾随旧素材库生成面板（gToLib）退役而出集——
    # 这是既有能力的回退（素材库手写生成的预览原本可存为提示词记录），闭环收口验收（2026-12-02）
    # 在共享块采纳条接回（素材库 / 提示词两个上下文，设计 §四「存为新提示词」；采纳后带 material_id
    # 由服务端按素材 meta 回填）。
    "/api/action/insert_media",
    "/api/action/cover",
    "/api/action/prompt_from_preview",
    # /api/annotations 自 @view:article 的应用模态（views/article-apply.js，验收 ㉓ 批注数自取）起出现单引号字面量
    "/api/annotations",
    # W3 AI 起草（2026-11-30，前端设计 §4.6 / 后端设计 §7.2）：views/prompts-copilot.js
    # 的 aiGo 消费面（POST /api/action/prompt_copilot——起草与打磨同一端点，只回草稿）
    "/api/action/prompt_copilot",
    # 拆书实验室（2026-12-06，契约 §3.32）后端先行：5 条（GET /api/deconstruct +
    # POST plan/run/template/save/discard）**刻意不入本集**——本集=前端单引号
    # 字面量集合（test_fetch_paths_match_api_contract 等值断言），而拆书面板
    # 归 M2 前端批（拆书设计 §7.1），此刻加上会与字面量集合等值断言冲突（同
    # 闭环收口 C3 `article/apply` 判例：后端路由锁在 test_architecture
    # CONTRACT_*_EXACT / 本文件 test_contract_paths_frontend_literals_have_backend_routes
    # 的反向门照常覆盖「登记了但后端没接」）。前端接线批出现字面量时再登记。
}

# 38 个 monoline 图标（Phase 1 正典 §3.4 的 24 个 + Phase 2 追加 docs 空状态插画；
# comment 为批注场景预置。清单即唯一事实源——下方清单项数须等于
# test_svg_icon_set_complete 的 38 断言，改动两边同批）
ICON_NAMES = [
    "file", "edit", "eye", "check", "warning", "error", "refresh", "download",
    "upload", "publish", "star", "clock", "tag", "user", "search", "settings",
    "bell", "close", "comment", "arrow-left", "arrow-right", "plus", "trash", "external-link",
    "docs",
    # P1 shell 集成（2026-11-16）新增 5 枚（重构设计 §1.3 图标纪律 monoline）：
    # sun/moon/monitor=主题三态切换器；command=顶栏 ⌘K 入口；panel-left=rail 折叠钮
    "sun", "moon", "monitor", "command", "panel-left",
    # D2 素材类型图标 6 枚（终评 §三 P1-D2，2026-11-16）：
    # image=矩形+山+日 / video=播放三角 / link=链两环 / radar=同心弧+点 /
    # globe=地球经纬 / derived=菱形+箭头（text 复用 docs）
    "image", "video", "link", "radar", "globe", "derived",
    # PL-3 插件系统 2 枚（2026-11-20）：play=运行按钮/日志行；flow=流水线节点链
    # （rail「工具」组导航 + 画布箭头）
    "play", "flow",
]


def _source() -> str:
    """读壳 ui.html（ARCH-1 起非首屏视图在壳内是**空占位** <section>，真骨架
    由 assets/views/<view>.html.js 进入视图时注入）；缺失即失败（不静默跳过）。

    ARCH-1 等价域（2026-11-21 壳 HTML 外移）：断言语料=「占位替换回源骨架」的
    组装 DOM——每个空占位 section 行替换为 ui.views/<view>.html 的完整源（与
    拆分前壳内联形态逐字节等价；首屏 publish 本就内联，原样保留）。三千余行
    结构断言的等价域由此保持，无需逐条改写；需要验「壳里真的没有骨架」的
    断言读 _shell_bare()。
    """
    assert UI.exists(), f"Studio 壳不存在: {UI}"
    shell = UI.read_text(encoding="utf-8")
    out_lines = []
    for line in shell.split("\n"):
        m = re.fullmatch(r'<section id="view-([a-z0-9-]+)"[^>]*></section>', line)
        if m:
            name = m.group(1)
            path = VIEWS_HTML / f"{name}.html"
            assert path.exists(), f"懒视图源缺失: {path}"
            out_lines.append(path.read_text(encoding="utf-8").rstrip("\n"))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _shell_bare() -> str:
    """裸壳（ARCH-1 专用域）：只读 ui.html 本体——占位/无骨架断言用。"""
    assert UI.exists(), f"Studio 壳不存在: {UI}"
    return UI.read_text(encoding="utf-8")


def _js() -> str:
    """JS 全语料 = core.js + 视图 views/*.js + **共享块 assets/*.js** 合并（M3 拆分）。

    M3 把原单文件 JS 拆成 core（工具/路由/状态/命令面板/toast/jobs）+ 各视图
    （各自的 render* + 专属 helper；PL-3 批起 11 视图）。绝大多数结构断言关心
    「函数/字面量在 JS 语料里存在」而非具体落在哪个文件，合并读保持这些断言的
    等价域（=拆分前单文件）。需要验证视图归属的断言另用 `_view_js(name)` / `_core_js()`。
    ARCH-1（2026-11-21）：assets/views/ 下另有 <view>.html.js（HTML 骨架注入器，
    非行为脚本）——HTML 语料经 `_source()` 的占位替换覆盖，此处排除之。
    闭环收口 C4（2026-12-01）：共享块 assets/imagegen.js（生成面板，**不属于任何视图**）
    也进语料——它是前端消费面的一部分，fetch 契约锁与结构断言必须看得见它。
    """
    assert CORE_JS.exists(), f"core.js 产物不存在: {CORE_JS}"
    files = [CORE_JS] + sorted(
        p for p in VIEWS_JS.glob("*.js") if not p.name.endswith(".html.js"))
    # UIX-3（2026-11-22）：material 三拆；W3（2026-11-24）：+reader 独立视图
    # W1（2026-11-29）：+prompts（提示词库）；提示词中心 W3（2026-11-30）：prompts 两拆
    # 提示词中心 W4（2026-11-30）：+prompts-io（导入 / 导出 / 载入模板入口）
    # C4（2026-12-01）：+imagegen（共享块：生成面板，不属于任何视图）
    # C5（2026-12-02）：+views/article-apply.js（共享产物：文章页两按钮/封面缩略图注入；随 VIEWS_JS.glob 收进）
    # Tier C F0（2026-12-04）：+book（#book 书稿视图壳层；写作台本体在 assets/dist 块，不入本语料）
    # → 20 行为脚本（11 单文件视图 + material 三子段 + prompts 三子段 + article-apply + 共享块）
    shared = sorted((STUDIO / "assets").glob("imagegen*.js"))
    files += shared
    assert len(files) == 21, f"视图产物应为 20 个，实为 {len(files) - 1}: {files}"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _mat_js() -> str:
    """material 三拆产物并集（UIX-3）：core/drawer/media 三子段合并读。

    多数 material 断言关心「标记在素材视图 JS 语料里存在/不存在」而非落在哪个
    子段（与 _js() 的 M3 合并读同构）；归属断言另用 _mat_part("drawer") 形态。
    """
    parts = sorted(VIEWS_JS.glob("material-*.js"))
    assert len(parts) == 3, f"material 三拆产物应为 3 个，实为 {parts}"
    assert not (VIEWS_JS / "material.js").exists(), "单文件 material.js 应已退役"
    return "\n".join(p.read_text(encoding="utf-8") for p in parts)


def _mat_part(name: str) -> str:
    """读单个 material 子段产物（UIX-3 归属断言：core/drawer/media）。"""
    path = VIEWS_JS / f"material-{name}.js"
    assert path.exists(), f"material 子段产物不存在: {path}"
    return path.read_text(encoding="utf-8")


def _core_js() -> str:
    """只读 core.js（core 专属断言：工具/路由/状态/懒加载器/图标）。"""
    assert CORE_JS.exists(), f"core.js 产物不存在: {CORE_JS}"
    return CORE_JS.read_text(encoding="utf-8")


def _view_js(name: str) -> str:
    """读单个 assets/views/<name>.js（视图归属断言：render*/专属 helper/bind）。"""
    path = VIEWS_JS / f"{name}.js"
    assert path.exists(), f"视图产物不存在: {path}"
    return path.read_text(encoding="utf-8")


def _css() -> str:
    """CSS 全语料 = core.css + views/*.css 合并（ARCH-1 ② CSS 按视图拆分）。

    ②拆分把视图专属样式自 core.css 拆到 assets/views/<view>.css（懒加载随视图
    注入；publish 首屏样式留 core.css）。绝大多数结构断言关心「选择器/规则在
    CSS 语料里存在」而非具体落在哪个文件，合并读保持这些断言的等价域（=拆分前
    单文件，与 _js() 的 M3 先例同构）。core.css 专属断言（token/暗色覆写）继续
    直接读 CORE_CSS。
    """
    assert CORE_CSS.exists(), f"core.css 产物不存在: {CORE_CSS}"
    parts = [CORE_CSS.read_text(encoding="utf-8")]
    parts.extend(p.read_text(encoding="utf-8")
                 for p in sorted(VIEWS_JS.glob("*.css")))
    return "\n".join(parts)


def _shell_js() -> str:
    """壳+core.js 合并视图：同函数内 HTML 静态标记与 JS 标记并存的断言域。"""
    return _source() + "\n" + _js()


def _js_css() -> str:
    """core.js+core.css 合并视图：同函数内 JS 与 CSS 标记并存的断言域。"""
    return _js() + "\n" + _css()


def _shell_css() -> str:
    """壳+core.css 合并视图：同函数内 HTML 静态标记与 CSS 标记并存的断言域。"""
    return _source() + "\n" + _css()


def _shell_js_css() -> str:
    """壳+core.js+core.css 合并视图：HTML/JS/CSS 标记全混的断言域（=单文件时代
    产物语料的等价物；标记各归其产物，仅语料形状合并）。"""
    return _source() + "\n" + _js() + "\n" + _css()


def _all() -> str:
    """全产物并集——壳 + core + views/*.js + **所有懒加载 assets**（2026-11-21
    AI-3 复核 fix-6 扩域）。

    **否向断言的专用域**（2026-11-18 集成接线轮修正）：M1 分域读取把 32 条
    `"X" not in src` 的检查域从「全产物」窄化成「单一产物」（如 `'已停止跟踪'
    not in _js()`、`'.nav-tab' not in _shell_css()`）——退役文案/旧类名若以
    JS 字符串形态回流到未被读的产物就抓不到了。而「X 不得出现」这类断言的
    本意与产物归属无关，M1 之前的等价域就是整份语料。故否向断言一律用本域，
    正向断言继续用分域（`_js()`/`_css()`/`_source()`，更精确）。

    **fix-6 假门修复**：此前本域=壳+core+views，漏掉 core.js:685 懒加载的
    assets/{iterations,quickstart,versions,tts,…}.js——窗口提示这类违例落在
    iterations.js 就永远扫不到（AI-3 批真实缺陷）。现补入 assets/ 顶层全部
    手写 .js/.css（排除 editor/ 第三方 CodeMirror 压缩产物——那些非本仓代码，
    且含 `prompt` 等字样会误伤）。负向断言域扩大只会更严，不放松既有约束。
    """
    assets = STUDIO / "assets"
    lazy = sorted(
        p for p in assets.iterdir()
        if p.is_file() and p.suffix in (".js", ".css")
    )
    return _shell_js_css() + "\n" + "\n".join(
        p.read_text(encoding="utf-8") for p in lazy
    )


class _Structure(HTMLParser):
    """收集 id、data-* 属性值与起始标签，供结构断言使用。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.attrs: dict[str, set[str]] = {}
        self.tags: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        pairs = dict(attrs)
        self.tags.append((tag, pairs))
        if pairs.get("id"):
            self.ids.append(str(pairs["id"]))
        for key, value in pairs.items():
            if key.startswith("data-") and value is not None:
                self.attrs.setdefault(key, set()).add(value)


def _structure() -> _Structure:
    parsed = _Structure()
    parsed.feed(_source())
    return parsed


# ── 零外联硬门（M1 升级：壳+assets 全扫）与壳形态 ────────


def test_shell_entry_document_form() -> None:
    """壳形态（M1）：doctype 开头 + 无内联脚本/样式代码体（全部 JS/CSS 在 assets/）
    + 静态 HTML 无 img src（封面走 mountCovers 运行时建 img）。"""
    src = _source()
    assert src.lstrip().lower().startswith("<!doctype html>")
    # 无内联 <script>（无 src 的 script 标签）——代码体全部外置
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", src, re.IGNORECASE) is None
    assert "<style" not in src.lower()
    # 静态 HTML 不带 img src（JS 模板串在 core.js，不进壳）
    assert re.search(r"<img[^>]*\bsrc=", src, re.IGNORECASE) is None




# 壳内引用提取（与 scripts/build_ui.py 的 `_tag_refs` 同口径：标签级扫描 + 属性级
# 提取，引号三态双/单/无 + 属性名大小写全覆盖）。
# 2026-11-18 集成接线轮修正缺陷：原产物面实现只认「双引号 + 小写属性名」，与
# 构建期门同病——`src='https://…'`（单引号）、`src=https://…`（无引号）、
# `SRC="https://…"`（大写）三类违规在**两道门**里都是 PASS，doc 与代码注释里的
# 「双保险」名不副实。两处现共用同一判定口径；构建期版在 build_ui.py，此处
# 内联复刻（避免测试 import 构建脚本造成的路径耦合）。
_TAG_OPEN_RE = re.compile(r"<(?:script|link)\b([^>]*)>", re.IGNORECASE | re.DOTALL)
_ATTR_REF_RE = re.compile(
    r"""(?:^|[\s/])(?:src|href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""",
    re.IGNORECASE,
)


def _tag_refs(shell: str) -> list[str]:
    """壳内全部 <script>/<link> 的 src/href 值（引号三态 + 大小写无关）。"""
    refs: list[str] = []
    for tag in _TAG_OPEN_RE.finditer(shell):
        for attr in _ATTR_REF_RE.finditer(tag.group(1)):
            refs.append(attr.group(1) or attr.group(2) or attr.group(3) or "")
    return refs




# ── 设计系统 token（Phase 1：纸墨视觉语言）────────────────


def test_design_tokens_light_mode_complete() -> None:
    """P1 token v2（重构设计 §1.2/§1.3 表逐值比对）：8 语义色槽+三级墨/三层纸面/
    双边线+可视化序列+7 档字号+8 档间距+圆角四档+阴影四档+动效+层级+布局常量。"""
    src = _css()
    root = re.search(r":root\{[^}]*\}", src)
    assert root is not None, "缺少 :root token 块"
    tokens = root.group(0)
    # 色彩语义槽（一色一语义，亮色值=设计 §1.2 表）
    for pair in (
        "--vermilion:#c0392b",   # 行动·朱砂
        "--indigo:#2c5f8a",      # 信息·青黛
        "--jade:#1a7038",        # 通过·竹绿
        "--amber:#9c5700",       # 注意·琥珀
        "--crimson:#8e2434",     # 危险·绛
    ):
        assert pair in tokens, pair
    # 三级墨 + 三层纸面 + 双边线
    for pair in (
        "--ink-1:#1a1a1a", "--ink-2:#6b6b6b", "--ink-3:#6c6760",
        "--paper-0:#faf9f7", "--paper-1:#ffffff", "--paper-2:#f1efec",
        "--line-1:#e8e6e3", "--line-2:#d5d2ce",
    ):
        assert pair in tokens, pair
    # 可视化序列（§1.2：viz-1..4 引用语义槽自动跟随暗色，viz-5 石板固定值）
    for pair in ("--viz-1:var(--indigo)", "--viz-2:var(--vermilion)",
                 "--viz-3:var(--jade)", "--viz-4:var(--amber)", "--viz-5:#5d6d7e"):
        assert pair in tokens, pair
    # 派生混色收编旧 --t8/--t4
    for pair in (
        "--wash:color-mix(in srgb,var(--ink-1) 8%,transparent)",
        "--tint:color-mix(in srgb,var(--ink-1) 4%,transparent)",
    ):
        assert pair in tokens, pair
    # 旧 --color-* 命名全量退役（P1 体积回收+语义迁移完成）
    for gone in ("--color-accent", "--color-text", "--color-bg", "--color-card",
                 "--color-border", "--color-muted", "--color-error", "--color-success",
                 "--color-warning", "--t8:", "--t4:", "--fs-code"):
        assert gone not in src, gone
    # 字体
    assert '--font-body:-apple-system,"SF Pro Text","PingFang SC"' in tokens
    assert '--font-mono:"SF Mono","JetBrains Mono"' in tokens
    # 7 档字号（§1.3：新增 display 34 与 micro 11）
    for pair in (
        "--fs-display:34px",
        "--fs-h1:28px",
        "--fs-h2:22px",
        "--fs-h3:17px",
        "--fs-body:15px",
        "--fs-caption:13px",
        "--fs-micro:11px",
    ):
        assert pair in tokens, pair
    # 8 档间距（8px 栅格 + 2px 微档 + 64 视图顶留白）
    for pair in (
        "--space-2xs:2px",
        "--space-xs:4px",
        "--space-sm:8px",
        "--space-md:16px",
        "--space-lg:24px",
        "--space-xl:48px",
        "--space-xxl:64px",
    ):
        assert pair in tokens, pair
    # 圆角四档 + 阴影四档（含选中内凹通道）
    for pair in (
        "--radius-btn:6px", "--radius-card:8px", "--radius-modal:12px", "--radius-pill:999px",
        "--shadow-sm:", "--shadow-md:", "--shadow-lg:",
        "--shadow-inset:inset 0 1px 2px rgba(0,0,0,.06)",
    ):
        assert pair in tokens, pair
    # 动效（§1.3：三档时长+缓动）
    for pair in (
        "--dur-fast:120ms", "--dur-base:180ms", "--dur-slow:240ms",
        "--ease-out:cubic-bezier(.2,.7,.3,1)",
    ):
        assert pair in tokens, pair
    # 层级（归一 5/20/30/50/60/70 字面量 + cmdk 最高）
    for pair in (
        "--z-pop:10", "--z-sticky:20", "--z-topbar:30", "--z-menu:50",
        "--z-modal:60", "--z-toast:70", "--z-cmdk:80",
    ):
        assert pair in tokens, pair
    # 布局常量（topbar/statusbar 保留 + rail/aside 新增）
    for pair in (
        "--topbar-h:48px", "--statusbar-h:32px",
        "--rail-w:220px", "--rail-w-min:56px", "--aside-w:320px",
    ):
        assert pair in tokens, pair


def test_dark_mode_variable_overrides() -> None:
    """P1 三态主题 CSS 面（重构设计 §1.2）：data-theme=dark 属性块 + prefers-color-scheme
    auto 块（html:not([data-theme=light])）双路径全量覆写；暗值逐对比对 §1.2 表。

    亮暗切换零依赖：手动切换只写 <html data-theme>；auto 态暗色变量仍由
    @media (prefers-color-scheme:dark) 提供（现状行为保留）。
    """
    src = _css()
    # 手动 dark 覆盖块
    dark = re.search(r'html\[data-theme="dark"\]\{[^}]*\}', src)
    assert dark is not None, "缺少 html[data-theme=dark] 手动暗色覆盖块"
    block = dark.group(0)
    # auto 跟随系统块（light 手动选择时豁免）
    auto = re.search(r'@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*'
                     r'html:not\(\[data-theme="light"\]\)\{[^}]*\}', src)
    assert auto is not None, "缺少 auto 态 prefers-color-scheme 暗色块（html:not([data-theme=light])）"
    ablock = auto.group(0)
    # 两路径暗值一致（同一组暗色 token，逐值=设计 §1.2 表暗列）
    dark_pairs = (
        "--vermilion:#f27564", "--indigo:#7fb3d8", "--jade:#3ecf6f",
        "--amber:#f0a132", "--crimson:#ff7b89",
        "--ink-1:#e6e2dc", "--ink-2:#a09a92", "--ink-3:#9a948c",
        "--paper-0:#211f1e", "--paper-1:#2a2827", "--paper-2:#1a1918",
        "--line-1:#3a3a3a", "--line-2:#4a4845",
    )
    for pair in dark_pairs:
        assert pair in block, f"手动 dark 块缺 {pair}"
        assert pair in ablock, f"auto dark 块缺 {pair}"
    # 原生控件暗色可达：dark 态 color-scheme:dark
    assert "color-scheme:dark" in block
    # 语义分离：暗色 crimson（危险）≠ vermilion（行动）——删除确认与主按钮可区分
    vm = re.search(r"--vermilion:(#[0-9a-fA-F]{6})", block)
    cr = re.search(r"--crimson:(#[0-9a-fA-F]{6})", block)
    assert vm and cr, "暗色块缺少 vermilion/crimson 色值"
    assert vm.group(1).lower() != cr.group(1).lower(), (
        f"暗色 --crimson 与 --vermilion 同值: {vm.group(1)}"
    )


def test_native_controls_follow_color_scheme() -> None:
    """表单原生控件暗色可达：:root 声明 color-scheme + 编辑器透明底方案（token v2 迁移）。"""
    src = _css()
    assert re.search(r":root\{color-scheme:light dark;", src) is not None
    art_css = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "views" / "article" / "article.css").read_text(encoding="utf-8")
    edit = re.search(r"#edit-area\{[^}]*\}", art_css)
    assert edit is not None
    assert "caret-color:var(--ink-1)" in edit.group(0)
    assert "color:transparent" in edit.group(0)
    overlay = re.search(r"#edit-hl\{[^}]*\}", art_css)
    assert overlay is not None, "缺少高亮 overlay #edit-hl"
    assert "color:var(--ink-1)" in overlay.group(0)
    assert "#edit-area::selection" in art_css


# ── SVG 图标集（38 个 monoline）────────────────────────────






# ── 三视图与全局框架 ──────────────────────────────────────


def test_three_views_and_navigation() -> None:
    """P1 六视图（重构设计 §2.2 hash 表）：sources/material/compose/publish/insight
    五主视图 + #article 深链 + settings；旧名 queue/dashboard/discover 经 HALIAS 兼容。"""
    parsed = _structure()
    assert {"view-sources", "view-material", "view-compose", "view-publish",
            "view-insight", "view-article", "view-settings"} <= set(parsed.ids)
    assert {"sources", "material", "compose", "publish", "insight", "article", "settings"} \
        <= parsed.attrs["data-view"]
    # v1.1 轨道 A1：6 域一级导航（home/material/compose/design/publish/insight + 底部 settings）
    assert {"home", "material", "compose", "design", "publish", "insight"} <= parsed.attrs["data-nav"]
    src = _source()
    assert "musespiral Studio" in src
    assert {"root-path", "refresh-btn"} <= set(parsed.ids)
    # 旧视图容器名退役（P1 改名：queue→publish / dashboard→insight）
    assert "view-queue" not in src and "view-dashboard" not in src


def test_shell_topbar_and_statusbar() -> None:
    """全局框架（GB 中间态=顶栏 Tab 方案）：顶栏 48px（品牌/导航/任务铃铛）+
    底栏 32px（版本/服务地址/工作目录）。rail 终态见 P1 集成验收区段。"""
    parsed = _structure()
    src = _shell_css()
    assert {"jobs-wrap", "jobs-btn", "jobs-badge", "jobs-menu", "server-addr"} <= set(parsed.ids)
    # 顶栏/底栏尺寸 token 与类
    assert "--topbar-h:48px" in src and "--statusbar-h:32px" in src
    assert ".topbar{" in src and ".statusbar{" in src
    # 底栏版本号：从 __version__ 动态锚（2026-11-23 实测批——写死版本号每次发版必红，
    # 是「测试锚常量」类腐化；改为断言产物与包版本一致，发版零维护）
    from musespiral import __version__ as _pkg_ver
    assert f"musespiral v{_pkg_ver}" in src, f"底栏版本应随 __version__={_pkg_ver}（实测批根治写死）"
    assert "root: " in src  # 底栏工作目录前缀


def test_ids_are_unique() -> None:
    parsed = _structure()
    assert len(parsed.ids) == len(set(parsed.ids)), "ui.html 存在重复 id"


# ── Phase 2 队列视图 ──────────────────────────────────────






    # 首次装载（含刷新重置 articlesLoaded=false）才显示骨架；后台强刷不闪骨架。
    # [锚预算 2026-11-26 棘轮] 该 if(!state.articlesLoaded) renderSkeleton(); 的锚
    # 已由 test_material_draft_button_and_drafted_state（_js 域）持有，此处删重复。


    # 完成后强制刷新文章并重绘发布中心（A 类专项 2026-11-20：core 经 VAPI.repaint
    # 触达视图渲染函数，不再直呼 renderPublish）
    # 该刷新链已由 test_material_draft_button_and_drafted_state 的 renderMaterials 前缀版覆盖




# ── Phase 3 详情视图（编辑默认 Tab + 变体画廊 + 检查分组）──


























# ── Phase 4 仪表盘（数据故事）/ 任务面板 / 命令面板 / 快捷键 ──












# ── 基础组件类（Phase 1：CSS 类而非 Web Components）────────


def test_base_component_classes_defined() -> None:
    """btn 四变体 / badge 三色胶囊 / card / modal / toast / input / tabs / chips。"""
    src = _css()
    # 按钮：primary/secondary/ghost/danger 四变体 + disabled 态
    assert ".btn{" in src
    for variant in (".btn-primary{", ".btn-secondary{", ".btn-ghost{", ".btn-danger{"):
        assert variant in src, variant
    assert ".btn:disabled{" in src
    # 徽章：success/warning/error 三色胶囊 + 既有语义别名
    for cls in (".badge.pass,.badge.success{", ".badge.warn,.badge.warning{", ".badge.fail,.badge.error{"):
        assert cls in src, cls
    # 卡片：hover 上浮（material 微交互，正典 §4.2）
    assert ".card:hover,.article-card:hover{transform:translateY(-2px)" in src
    # 模态：半透明遮罩 + 圆角 12 内容框
    assert ".modal-overlay{position:fixed" in src
    assert ".modal{width:min(440px,100%)" in src
    assert "var(--radius-modal)" in src
    assert "rgba(0,0,0,0.4)" in src
    # Toast：右下角 + 滑入动画 + 三色左边框
    assert "toast-in" in src and "@keyframes toast-in{" in src
    for cls in (".toast.success{", ".toast.warning{", ".toast.error{"):
        assert cls in src, cls
    assert "border-left-color" in src
    # 输入框：聚焦 accent 边框
    assert ".input,select{" in src
    assert ".input:focus,select:focus{outline:none;border-color:var(--vermilion)" in src
    # Tabs：底部 accent 指示条
    assert ".tabs{" in src and ".tab.is-active{" in src
    assert "border-bottom-color:var(--vermilion)" in src
    # Chips：选中态 accent 底白字
    assert ".chips{" in src
    assert ".chip.is-active{background:var(--vermilion)" in src


# ── fetch 契约（§15.2）────────────────────────────────────








# ── 自定义 confirm 弹层与 toast ───────────────────────────






# ── 视觉规格（纸墨视觉语言，正典 §三）─────────────────────


def test_visual_spec_matches_design() -> None:
    src = _css()
    # 字体栈：正文系统栈 + 等宽栈
    assert '--font-body:-apple-system,"SF Pro Text","PingFang SC"' in src
    assert '--font-mono:"SF Mono","JetBrains Mono"' in src
    # 纸墨工坊色板（token v2 亮值，§1.2 色彩语义表）
    for color in ("#faf9f7", "#1a1a1a", "#c0392b", "#2c5f8a", "#e8e6e3", "#6b6b6b"):
        assert color in src.lower()
    # 语义槽亮值（jade/amber 沿用档A WCAG 暗化值；crimson=危险专色）
    for color in ("#1a7038", "#9c5700", "#8e2434"):
        assert color in src.lower()
    # 圆角体系
    assert "--radius-card:8px" in src
    assert "--radius-btn:6px" in src
    assert "--radius-modal:12px" in src
    # 容器宽度与响应式
    assert "max-width:1200px" in src
    assert re.search(r"@media\s*\(max-width:\s*900px\)", src) is not None
    # 状态徽章药丸样式（浅底 + pill 圆角 token）
    assert ".badge.fail" in src and ".badge.warn" in src and ".badge.pass" in src
    assert "--radius-pill:999px" in src


# ── hash 路由 ─────────────────────────────────────────────






# ── §16 F19 前端收尾：root 底栏 meta 化 + 阅读/分享列 ──────


















# ── 2026-11-15 经验沉淀批：IME 守卫 + 标题 Enter 拆分（沉淀·模式 9/建议1）──




    # [锚预算 2026-11-26 棘轮] 本锚与 test_compose_new_session_flow 同串（其语料域 ⊆ 本测域，删重复不删检查面）。





# ── 第八期轮次四（R9）：batch_adapt 一键入口 ────────────────




# ── 第九期 F20/F21：环境健康面板 + 队列页从 URL 抓取 ────────


    # [锚预算 2026-11-26 棘轮] 本锚与 test_detail_statusbar_and_ai_profile 同串（其语料域 ⊆ 本测域，删重复不删检查面）。




def test_fetch_bar_structure_and_hint() -> None:
    """F21：队列页顶部抓取入口：输入框/按钮/固定低频提示文案。"""
    parsed = _structure()
    assert {"fetch-url", "fetch-btn", "fetch-hint"} <= set(parsed.ids)
    src = _source()
    assert "从 URL 抓取" in src  # 按钮文案
    assert "微信有频控；批量建议浏览器另存 HTML 走 CLI --html" in src  # 固定低频提示
    assert "mp.weixin.qq.com" in src  # 白名单域提示进 placeholder




# ── P20 M3：「素材」视图（发现 Tab 更名收编：第三导航 Tab + 素材卡片 + 四维分解）──








# ── 第十八期 F46/F47：设置视图（P1 shell 后=rail 底部钉住的导航位）──








# ── 第十八期 F48-F52：创作视图（第四导航 Tab + 三栏工作区，M3）──














# ── 第十四期 F39：仪表盘健康卡「数据」行回采按钮（本期 UI 唯一增量） ──




# ── 档A 全局与状态组（建议4/5/6/7 + A2 四维数值化 + 收藏星标三 tab，2026-11-15）──




















# ── P1 集成验收区段（视觉基础组 2026-11-16 交付）────────────────
# 以下断言按重构设计正典（§2.1 左导航轨 / §1.2 三态主题 / §2.2 hash 正典名）
# 编写，是集成阶段的机器验收单——当前构建中间态（GB 顶栏 Tab 方案 + 双名
# 文件）下预期 FAIL，集成工程师按偏差清单修正 shell/命名后转绿。
# 设计正典=docs/项目方案/musespiral-前端深度重构设计-2026-11-16.md。




    # 切换先置 data-theme 再渲染（不闪）——applyTheme 在 init 首行调用
    # applyTheme 的调用点已由上一行 applyTheme(savedTheme||'auto'); 覆盖，裸函数名锚重复






def test_p1_topbar_crumb_and_cp_entry() -> None:
    """§2.1 顶栏：视图标题 breadcrumb（随 showView 更新）+ ⌘K 命令面板入口按钮。"""
    parsed = _structure()
    src = _css()
    assert {"crumb-title", "cp-btn"} <= set(parsed.ids)
    assert ".crumb{" in src and ".crumb-title{" in src


def test_p1_view_file_names_canonical() -> None:
    """§2.2 hash 正典名统一：视图文件名/marker 与 hash 名一致（publish/insight，
    非 publishing/insights 双名）——消除「文件名 publishing ↔ id view-publish」解耦双轨。

    现状（GB 中间态）将双名文档化为解耦设计；集成裁决若保留双名，删除本测试
    并在 test_build_ui.py 的 view_id 映射处登记豁免依据。
    """
    studio = UI.parent / "ui.views"
    names = sorted(p.stem for p in studio.glob("*.html"))
    # R4 #books 批（2026-11-18）+1 视图文件；PL-3 批 +plugins +plugin-run；
    # ARCH-1 批（2026-11-21）+article（原 tmpl 硬编码骨架外移——十一视图源）
    assert names == ["article", "book", "books", "compose", "design", "home", "insight", "material",
                     "plugin-run", "plugins", "prompts", "publish", "reader", "settings",
                     "sources"], names  # v1.1 轨道 A1 +home；Tier C F0 +book；W3 +reader；W1 +prompts




# ── P3/P2/P4 前端补完验收区段（2026-11-16：refine 真流 + 块结构操作 + 源注册/抽屉
#    + 右键菜单三处 + cmdk 前缀 + g 序列 + 排期周历；设计正典 §五/§六）──









# ── Phase C F71 封面工坊（2026-11-17）：/api/visual 族前端接线 ──────────────








# ── Phase C F72 社媒图编辑器（#design 视图，2026-11-17 批）──────────────










# ── B2 视觉编辑 2.0 三栏编辑器（2026-11-26，三线扩展设计 §2.4）──────────




def _design_ts() -> str:
    """读 frontend/src/views/design/ 全部 TS 模块（ENG-03 Slice 2 迁移后）。"""
    d = Path(__file__).resolve().parent.parent / "frontend" / "src" / "views" / "design"
    files = sorted(d.glob("*.ts"))
    assert files, f"缺少 design TS 模块: {d}"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_design_v2_layer_list_controls() -> None:
    """B2 图层列表：行渲染（z 序倒序=顶层在上）+ 眼睛/锁切换 + 上下移按钮 +
    拖拽重排（HTML5 DnD → rowDrop 写 dv.order=z 序）。"""
    src = _design_ts()
    assert "export function paintLayers(" in src
    assert "data-lrow" in src and "draggable" in src
    assert "data-dleye" in src and "data-dlok" in src
    # 拖拽重排三事件 + 落点前后插
    assert "addEventListener('dragstart'" in src
    assert "addEventListener('dragover'" in src
    assert "addEventListener('drop'" in src
    assert "function rowDrop(dv: DesignState, target: number, before: boolean): void {" in src
    # 上下移按钮沿用 F72 moveLayer（语义=图层上移/下移）
    assert "elById('dv-fwd')?.addEventListener('click', () => moveLayer(dv, 1));" in src
    assert "elById('dv-bwd')?.addEventListener('click', () => moveLayer(dv, -1));" in src
    # 锁定元素不可拖（pointerdown 分支拦截）
    assert "图层已锁定" in src
    # 图层状态持久化载荷：order 下标=z 序
    assert "export function buildLayersOut(" in src
    assert "z: pos," in src and "opacity: lp.opacity" in src
    # v2 回放：elements 按 z 稳定序重建 dv.order
    assert ".sort((a, b) => Number(a.z) - Number(b.z))" in src


def test_design_v2_background_kind_switching() -> None:
    """B2 背景类型切换：五类型 chips（纯色/线性/径向/纹样/图片）→ setBgKind
    （模板允许集拦截——不在 meta.backgrounds 的类型 toast 拒）+ 参数面板四态
    （色/双 stop+角度/纹样四选/选图+蒙纱）+ 渲染/存稿载荷带 background。"""
    src = _design_ts()
    assert "export function setBgKind(dv: DesignState, kind: string): void {" in src
    assert "当前模板不允许" in src  # 允许集拦截文案
    assert "export function paintBgParams(" in src
    # 渐变双 stop + 角度；纹样四选；图片蒙纱 range
    assert 'data-dvbg="s0"' in src and 'data-dvbg="s1"' in src
    assert 'data-dvbg="angle"' in src
    assert "data-dvpat" in src and "DPATS = ['dots', 'grid', 'waves', 'paper']" in src
    assert 'data-dvbg="overlay_alpha"' in src
    # 渲染与存稿都带 background
    assert "background: buildBgOut(dv)" in src
    assert "export function buildBgOut(" in src
    # 素材库选图（GET /api/materials?type=image + file 变体 dataURI + 上传旁路）
    assert "/api/materials?type=image&limit=60" in src
    assert "variant=thumb" in src and "variant=full" in src
    assert "readAsDataURL(blob)" in src
    assert "/api/materials/upload?confirm=1&name=${encodeURIComponent" in src


def test_design_v2_templates_strip_and_props_panel() -> None:
    """B2 模板横条（GET /api/visual/templates 10 项→dv-tpls 卡）+ 属性面板按
    元素类型切换（text：内容/颜色+排版 chips；image：素材库选图/fit/mask）+
    混合模式四选 + 透明度 range。"""
    src = _design_ts()
    assert "export function paintTemplates(" in src and "data-dtpl" in src
    assert "先存稿再换模板" in src
    assert "export function paintProps(" in src
    # text 面板：内容 input + 颜色（fill）——字号/对齐用排版 chips（dv-fs/dv-al）
    assert 'id="dv-prop-text"' in src and 'id="dv-prop-fill"' in src
    # image_slot 面板：选图/fit/mask chips
    assert 'data-dvpick="slot"' in src
    assert "DFITS = ['cover', 'contain']" in src
    assert "DMASKS = ['none', 'rounded', 'circle', 'arch']" in src
    assert "data-dvfit=" in src and "data-dvmask=" in src
    # 透明度 + 混合四选
    assert 'id="dv-prop-op"' in src
    assert "DBLENDS = ['normal', 'multiply', 'screen', 'overlay']" in src
    assert "data-dvblend" in src
    # 规格横条随模板 meta.specs 重绘（article-long 长图可渲）
    assert "export function paintSpecs(" in src
    # 渲染请求带 background（v2 预览同底）
    assert "background: buildBgOut(dv)" in src




# ── 评审补批（2026-11-17，《musespiral-界面功能交互整体评审》§五 七项）──────────────




def test_review_batch_p11_hit_area_expansion() -> None:
    """P1-1 触控热区：实测 <28px 的可点目标以 ::after 透明外扩（零视觉改动）。

    实测清单（playwright 逐视图量测，非评审原文的「16px 图标按钮」——该族
    .btn-icon 实测 33px 高本就达标）：set-table 行内按钮 ~24px / dv-colors
    色槽 32×26 / job-ops·cm-block-ops·toast-action 微按钮 ~26px / cf-dot 15px。
    ::after 无背景无边框无位移——像素层不可见，纯热区扩展。
    """
    src = _css()
    assert (
        ".set-table .btn,.dv-colors .chip,.job-ops .btn,.cm-block-ops .btn,"
        "#toast-action,.cf-dot{position:relative}" in src
    )
    assert (
        ".set-table .btn::after,.dv-colors .chip::after,.job-ops .btn::after,"
        ".cm-block-ops .btn::after,#toast-action::after{content:\"\";position:absolute;inset:-4px}" in src
    )
    # inset 自 padding box 起算、边框吃进外扩：2px 边框族补 -5px（色槽净外扩 3px）
    assert ".dv-colors .chip::after{inset:-5px}" in src
    # cf-dot 15px 色点 -6px（2px 边框净外扩 4px；8px 列距两侧恰好相接不重叠，
    # 受集群间距约束达 23px——记录性部分达标，见评审补批报告）
    assert '.cf-dot::after{content:"";position:absolute;inset:-6px}' in src
    # 零视觉红线：两条热区规则为逐字断言（上方 in 检查即规则全文）——
    # 规则体只含 content/position/inset，无 background/border/transform 字节
    hotzone = '.set-table .btn::after,.dv-colors .chip::after,.job-ops .btn::after,.cm-block-ops .btn::after,#toast-action::after{content:"";position:absolute;inset:-4px}'
    for frag in ("background", "border", "transform", "margin", "padding"):
        assert frag not in hotzone








def test_review_batch_p21_insight_subtitle_plain_language() -> None:
    """P2-1 副标题分层：洞察 .view-sub 去除数据源技术路径，只留人话叙事。"""
    src = _source()
    assert "什么在变好：创意漏斗 · 源贡献 · 创作节奏 · AI 用量" in src
    for gone in ("数据源：", "materials / articles", "publish_log / jobs"):
        assert gone not in src, gone


# ── Phase C/D 入口 C：洞察「选题雷达」卡（设计 §五；纯只读，2026-11-17）──


def _view_section(name: str) -> str:
    """取某视图 <section> 整段（结构位置断言用——顺序依赖父容器内的出现序）。"""
    src = _source()
    start = src.index(f'<section id="view-{name}"')
    return src[start:src.index("</section>", start)]


def test_radar_card_structure_and_position() -> None:
    """#radar-card 在洞察视图内，且位于瓷砖行之前（设计 §5.1：顶部第一决策）。

    卡头三件套：标题「选题雷达」+ [重新生成] btn-ghost + body 容器；
    卡容器复用 .action-group（洞察七卡同族，零新视觉语言）。
    """
    parsed = _structure()
    assert {"radar-card", "radar-body", "radar-refresh"} <= set(parsed.ids)
    sec = _view_section("insight")
    i_card, i_tiles = sec.index('id="radar-card"'), sec.index('id="stat-tiles"')
    assert i_card < i_tiles, "#radar-card 必须在瓷砖行之前"
    assert '<div class="action-group" id="radar-card">' in sec
    assert '<h3 class="action-title">选题雷达</h3>' in sec
    assert '<button class="btn btn-ghost" id="radar-refresh"' in sec
    assert sec.index('id="radar-refresh"') < sec.index('id="radar-body"')
















# ── Phase C/D 入口 B：素材详情「建议标签」（设计 §四；AI 只建议不落库，2026-11-17）──


def _paint_src() -> str:
    """paintMatDrawer 函数体本身（到 tsug 家族定义前为止）。"""
    src = _js()
    return src[src.index("function paintMatDrawer(d){"):src.index("var tsug={};")]


def _mat_drawer_src() -> str:
    """paintMatDrawer + tsug 家族源码段（tsug* 定义就插在 closeMatDrawer 之前）。"""
    src = _js()
    return src[src.index("function paintMatDrawer(d){"):src.index("function closeMatDrawer(){")]


def _tsug_src() -> str:
    """建议标签区主体（tsug 状态 + 三个渲染/动作函数）。"""
    body = _mat_drawer_src()
    return body[body.index("var tsug={};"):]






















# ── Phase C/D 入口 A：素材库「AI 综合」（设计 §三；多选→编排采纳，2026-11-17）──


def _sel_src() -> str:
    """入口 A 主体（sel 工具条 + syn 面板状态机 + 绑定）。

    UIX-3（2026-11-22）起 syn 族落 material-media 子段——切片改在该子段内
    （selSync 到 bindMatMedia 之间，覆盖 selSync/selToggle/synSteps/renderSyn/
    synPoll/synRun/synAdopt 全族，与拆分前等价域一致）。
    """
    src = _mat_part("media")
    # M1 分域读取后，否向断言的检查域回到全产物并集（=单文件时代的
    # 等价语料）：退役文案/旧类名从任一产物回流都必须被抓到。
    all_src = _all()
    return src[src.index("function selSync(){"):src.index("function bindMatMedia(){")]


















# ── G1 组合批（2026-11-17/18）：文生图面板 / AI-GENERATED 徽 / F1 用量条 / E1 金路径 ──


def _gen_src() -> str:
    # 闭环收口 C5（2026-12-02）：素材库生成面板交给共享块 assets/imagegen.js（前端设计 §5.1）——
    # 面板要件/状态机/请求形状/档案下拉的真身都在共享块；material-media.js 只留接线（matGenOpen 等）
    return (STUDIO / "assets" / "imagegen.js").read_text(encoding="utf-8")


def _src_of(start: str, end: str) -> str:
    body = _js()
    a = body.index(start)
    return body[a:body.index(end, a)]




def test_g1_state_machine_idle_generating_preview_failed() -> None:
    """G1 状态机（C5 起在共享块）：生成中骨架 / 失败提示条+重试+换模型 / 有结果主图+采纳条；
    生成中禁用生成按钮 + 显示取消。"""
    body = _gen_src()
    assert "s.st==='gen'" in body and "mg-skel" in body
    assert "s.st='fail'" in body and 'data-mg="fail"' in body and "重试" in body and "换一个模型" in body
    assert "mg-img" in body and "存入素材库" in body
    assert "q('cancel').hidden=!(d==='gen'||d==='edit')" in body
    assert "q('gen').disabled=!s.profOK||busy" in body


def test_g1_preview_is_server_temp_url_not_b64() -> None:
    """G1 A-2 UI 断言（C5 起在共享块）：预览 <img> 直指服务端临时文件 URL，前端零 b64 拼接。"""
    body = _gen_src()
    assert "url:d.url" in body
    assert "atob" not in body and "data:image" not in body and "base64" not in body
    # 采纳走 confirm:true（人审闸门）
    assert "postJSON('/api/action/adopt_generated',b)" in body and "preview_id:n.preview_id,confirm:true" in body


def test_g1_generate_request_shape() -> None:
    """G1 请求形状（C5 起在共享块）：size/confirm 恒在；档案名走 profile 字段（D3 2026-11-29：
    模型由档案决定，不再发 params.model——旧芯片值被档案 model 强制覆盖，按钮无效）。"""
    body = _gen_src()
    # C5 复审：prompts 上下文的参数区被视图收起——请求不带 size/profile（不覆盖记录）
    assert "if(s.ctx!=='prompts'){b.size=s.size;if(s.profile)b.profile=s.profile;}b.confirm=true;" in body
    assert "b.params" not in body, "生成请求体不再带 params（模型走档案）"
    assert "data-model" not in body
    assert "run(s,GEN,b,function(d,sec){" in body and "GEN='/api/action/generate_image'" in body
    # 取消=代际推进（s.n++）丢弃迟到响应，同时调用 /api/action/media_cancel 中断在途请求并展示 billing_status
    assert "cancel:function(){" in body and "/api/action/media_cancel" in body and "billing_status" in body


def test_g1_profile_dropdown_from_settings_media_profiles() -> None:
    """D3 档案下拉（C5 起在共享块）：选项来自设置面 ai.media（media_profiles/media_default 掩码面）；
    只有一项也显示下拉；未配置时给出可读空态。"""
    body = _gen_src()
    assert "((state.settings||{}).ai||{}).media" in body  # 数据面=设置面 media 子域
    assert "m.profiles" in body and "m.default" in body
    assert "b.profile=s.profile" in body  # 生成请求携带所选档案
    # 只有一项时仍渲染 <option>（ns.map 无长度门；仅零档案走空态分支）
    assert "q.innerHTML=ns.length?ns.map(function(n)" in body, "零档案才走空态分支；有一项也渲染 <option>"
    assert "（未配置媒体档案）" in body
    # 选中态与切换：下拉 input 事件写 s.profile 并重绘
    assert "else if(k==='profile'){s.profile=t.value;paint(s);}" in body












# ── F-A/B/C 前端体验四项改进批（2026-11-18，Refinement）──────────────










# ── R4 #books 书籍视图 + R3.5 提炼触点（2026-11-18 批）──────────────




    # [锚预算 2026-11-26 棘轮] 本锚与 test_books_fetch_progress_steps_and_partial 同串（其语料域 ⊆ 本测域，删重复不删检查面）。










# ── M3 视图拆分归属断言（2026-11-19；题面第 6 条：视图专属断言改读对应 views/*.js）──






def test_m3_core_owns_shared_boundaries() -> None:
    """共享边界留 core.js：状态/工具/路由/命令面板/toast/jobs/懒加载器/图标。"""
    core = _core_js()
    for token in ("var state={", "function $(id)", "function esc(value)",
                  "function request(method,path,body)", "function postJSON(path,body)",
                  "function getJSON(path)", "function toast(message,kind,action)",
                  "function trackJob(id)", "function waitForJob(id)",
                  "async function renderRoute(){", "function cpBuild(q)",
                  "function ensureView(view)", "var ICONS={"):
        assert token in core, f"共享边界 {token!r} 不在 core.js"
    # 视图事件绑定不属于 core（已拆到各 views/<view>.js 的 bind<View>）
    assert "function bindCore(){" in core
    assert "function bindArticle(){" not in core
    art_ts = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "views" / "article" / "index.ts").read_text(encoding="utf-8")
    assert "function bindArticle(): void {" in art_ts






# ── FEAT-1 语义搜索前端（2026-11-22）：三模式 / 相关度徽章 / 语义相关区 / 降级 ──


def test_feat1_search_modes_in_shell() -> None:
    """搜索框三模式指示器 + 相关度排序项 + 降级提示位进入素材视图骨架。"""
    src = _source()
    seg = src[src.index('<div class="pub-toolbar">'):src.index('<div class="sel-bar"')]
    assert 'id="mat-modes"' in seg
    for m in ("auto", "keyword", "semantic"):
        assert 'data-searchmode="%s"' % m in seg
    assert '<option value="relevance">' in seg  # 相关度排序
    assert 'id="mat-mode-hint"' in seg  # 降级提示






# ── FEAT-3 数据回流：洞察阅读/在看/分享趋势（SVG 自绘，按周/月）────────

def test_feat3_stats_trend_skeleton() -> None:
    """洞察视图含 stats 趋势容器 + 周/月粒度 chips + 说明节点。"""
    src = _source()
    assert 'id="stats-trend-card"' in src
    assert 'id="stats-trend"' in src
    assert 'id="stats-trend-note"' in src
    assert 'data-srange="week"' in src and 'data-srange="month"' in src
    # 位置：紧随发布趋势卡之后、源贡献之前
    i_pt, i_st, i_src = (src.index(x) for x in
                         ('id="trend-chart"', 'id="stats-trend"', 'id="contrib-bars"'))
    assert i_pt < i_st < i_src






# ── FEAT-5 前端交互升级（2026-11-22）：快捷键速查 / 空态引导 / 首访骨架 / 暗色补全 ──

def test_feat5_kbd_help_modal_shell_and_bindings() -> None:
    """? 唤起快捷键速查：壳 modal 结构 + core 键位绑定（?=/）+ Escape 链 + 命令面板底注。"""
    shell = _shell_bare()
    for i in ("kbd-modal", "kbd-title", "kbd-body", "kbd-close"):
        assert f'id="{i}"' in shell, f"壳缺 #{i}"
    assert '<kbd>?</kbd> 全部快捷键' in shell  # 命令面板底注可发现性
    core = _core_js()
    # UIX-3 无障碍批：kbdOpen/kbdClose 走 openDlg/closeDlg（焦点入弹 + 关闭还焦）
    assert "function kbdOpen(){kbdPaint();openDlg('kbd-modal','#kbd-close');}" in core
    assert "function kbdClose(){closeDlg('kbd-modal');}" in core
    assert "function kbdPaint(){" in core
    # ? 唤起（输入框外守卫，与 g 序列同款）；/ 聚焦当前视图搜索框
    assert "if(e.key==='?'){e.preventDefault();kbdOpen();return;}" in core
    assert "var kf=KFOCUS[routeInfo().name];if(kf){var ke=$(kf);if(ke){e.preventDefault();ke.focus();" in core
    assert "var KFOCUS={material:'mat-search',books:'bk-search-box',publish:'fetch-url'};" in core
    # Escape 关闭链：速查弹层与其他浮层同层可关（spark/cp 之后、ctx 之前）
    esc_seg = core[core.index("if(e.key==='Escape'){"):core.index("if(!$('ctx').hidden)")]
    assert "if(!$('kbd-modal').hidden){kbdClose();return;}" in esc_seg
    # 弹层点击遮罩/关闭钮两条关路
    assert "$('kbd-modal').addEventListener('click',function(e){if(e.target===this)kbdClose();});" in core
    assert "$('kbd-close').addEventListener('click',kbdClose);" in core


def test_feat5_shortcuts_data_covers_existing_bindings() -> None:
    """速查数据是既有键位的可发现层（不新增键位）：全局段覆盖 ⌘K/⌘1-7/g 序列/⌘⇧I/Esc，
    视图段按 SHORTCUTS 组名对齐路由名（文章详情/素材库/视觉编辑）。"""
    core = _core_js()
    for lit in ("⌘K / Ctrl+K", "⌘1-7", "g 然后 s/m/c/p/i/,", "⌘⇧I", "Esc",
                "⌘1-4", "⌘S", "⌘⏎", "← →"):
        assert lit in core, f"速查数据缺既有键位: {lit}"
    # 视图专属段仅在当前路由展示（kPaint 里组名!==全局 && 组名!==cur 即跳过）
    assert "if(g[0]!=='全局'&&g[0]!==cur)return;" in core








# ── R1「P0 止血」批（2026-11-25 审查 §3：显示错误/信息欺骗级三修）──────────








# ── R2「交互一致性」批（2026-11-25：P1-1 浮层收口 / P1-4 空库首落地 / 三步走
#    横幅 / P1-2 搜索等待反馈 / P1-3 引擎失败联动 / P1-5 badge 口径 / 空态清理）──




def test_r2_p1_4_first_land_empty_library() -> None:
    """P1-4/G-04 首落地：首载无 hash 走 bootLand——v1.1.x G-04 统一无条件落 #home
    （今日工作台内置空库引导卡），同时静默预热 articles 缓存。"""
    core = _core_js()
    # init 分支：无 hash 延后一拍判路，有 hash 直路由（老用户零变化）
    assert "if(!location.hash)bootLand().then(renderRoute);" in core
    assert "else renderRoute();" in core
    body = core[core.index("async function bootLand(){"):core.index("function init(){")]
    # v1.1.x G-04：无论空库与否统一落地 #home，避免首次访问冷跳 #sources
    assert "history.replaceState(null,'','#home')" in body
    # articles 缓存回填（loadArticles 同口径，进发布中心零重复请求）
    assert "state.articlesLoaded=true" in body
















def test_r3_settings_ai_card_cli_hint() -> None:
    """R3-4 设置 AI 卡指引：卡头加一行 muted 提示，未配置时先跑 CLI。"""
    s = _view_section("settings")
    assert "未配置时先跑 CLI：musespiral ai config --profile" in s
    hint = s[s.index("AI 档案与路由"):s.index("id=\"ai-profiles-body\"")]
    assert 'class="action-hint muted"' in hint




def test_progressive_search_backend_contract() -> None:
    """渐进搜索后端契约：mode 参数链（action→service→engine stream）与 partial 写回。"""
    from musespiral.services import book_fetch_service as bfs
    from musespiral.infra import bookengine
    from musespiral.jobs import runner as runner_mod

    # engine 客户端有 SSE 生成器（mock 降级为单批+done）
    assert hasattr(bookengine.BookEngineClient, "search_stream")
    # service 有流式 job 体 + mode 校验
    assert hasattr(bfs, "run_search_stream")
    import pytest
    with pytest.raises(bfs.BookFetchError):
        bfs.submit_search(object.__new__(runner_mod.JobRunner), "k", mode="fast")
    # runner 有 running 期 partial 通道
    assert hasattr(runner_mod.JobRunner, "update_result")


# ── B1 本地 TXT 书籍前端（2026-11-26，正典=《musespiral-三线扩展设计-本地TXT
# 书籍-视觉编辑2-多媒体-2026-11-26》§1.4）：三 tab / 书架 / origin 分派 / 素材化 ──












def test_localbook_backend_contract_surface() -> None:
    """⑥ 后端契约面：六端点入 lock（GET 四 + POST 三 + 素材化一）、job kind、
    血统动作——前端字面量集的每一项都必须被后端接住（V1 对拍门的本地书视角）。"""
    from musespiral.core.materials import model
    from musespiral.jobs.store import KINDS
    from musespiral.studio.actions import _ACTION_ROUTES
    from musespiral.studio.routing import _GET_ROUTES
    from tests.test_architecture import CONTRACT_GET_EXACT, CONTRACT_POST_EXACT

    gets = {"/api/localbook/list", "/api/localbook/info", "/api/localbook/toc", "/api/localbook/chapter"}
    posts = {"/api/localbook/add", "/api/localbook/remove", "/api/localbook/reparse",
             "/api/materials/from-local-chapters"}
    assert gets <= CONTRACT_GET_EXACT and gets <= set(_GET_ROUTES)
    assert posts <= CONTRACT_POST_EXACT and posts <= set(_ACTION_ROUTES)
    assert "localbook_fetch" in KINDS
    assert "adopt" in model.PROVENANCE_OPS










