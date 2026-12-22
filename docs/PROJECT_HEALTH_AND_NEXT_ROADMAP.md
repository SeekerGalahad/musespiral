# musespiral 项目全景健康度审视与后续高 ROI 演进总控台账

> **文档路径**：`docs/PROJECT_HEALTH_AND_NEXT_ROADMAP.md`  
> **最新重评基线**：`2026-12-20`（Phase 5A–5C 全部完结 + **v1.0 真模型全链路精修 22/22 与 Mira 三轮复测 GO**；Python `535 文件 / 122,155 行` + TypeScript `174 文件 / 56,645 行` + CSS `40 文件 / 9,964 行`；测试 `286 Py 文件 105,903 行` + `55 TS 文件 682 用例`；契约零漂移 `GET=97 / POST=168 / KINDS=42 / TASKS=51 / MCP=24`；`dist/app.js` gzip `11,798 B / 11,878 B`）  
> **评审视角**：局外资深全栈架构师 + 资深内容/IP 创作工具从业者 + 资深产品经理  
> **维护约定**：本文档作为 Wave 4 → v1.0 → v1.1/v2.0 的**长期演进与治理总控台账**。每完成任意一项，须同步勾选状态、填写对应设计文档路径、提交哈希与验收结论。

## 一、总体定性

`musespiral` 在功能广度与本地优先工程纪律（零外联、零 Node 运行时依赖、四层 AST 单向依赖、F45 零厂商方言门禁、580 章真书 0 degraded）上已显著超越绝大多数开源创作工具。但项目当前正处于关键拐点：**功能面已铺得极宽，而高频使用的“最后一公里闭环”与底层工程健康度（全仓测试破窗、20+ 个超千行巨石文件、剩余 4 个混合旧壳视图）正在被快速扩张拉开差距。**

下一阶段不应继续盲目横向堆新模块，而应按 **「P0 工程止血 → P1 创作者体验跃迁 → P2 架构瘦身」** 的节奏推进，把已有能力拧成高频可用的闭环。

## 二、高 ROI 未实现功能清单（结合历史调研与行业标杆）

对照仓内历史调研（`国内外AI小说创作工具综合对比分析报告`、`Wave D/E 评估`、`Tier C-02/03 设计`）筛选出 5 项最高投入产出比（ROI）的未实现能力：

| 编号 | 优先级 | 功能名称 | 解决的核心痛点 | 高 ROI 落地方案 | 状态 | 关联设计 / 提交 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **HR-01** | **P1 · 最高** | 多平台发布“最后一公里”半自动填表 + 富文本一键复制 | 除公众号草稿箱外，知乎/小红书/掘金/B 站/视频号仍停留在导出文件夹/ZIP，创作者每次发文仍需手工开 4 个网页、逐张传图、粘贴排版。 | 复用 Wave 3B 已引入的 Playwright + 本地持久化浏览器 Profile（人工登录一次、零密码落盘）实现“自动填标题/正文/传图 → **停在草稿箱等人工点发布**”；并在 `#publish` 增加一键 HTML 富文本复制（自动配图床）。 | `[x] 已完成` | `docs/PHASE5B_CREATOR_LOOP_DESIGN.md` (B4) |
| **HR-02** | **P1** | 文章级「多模态衍生总控条」（轻量 Campaign 视图） | Wave E 延后了 Campaign 总控台；当前文章、XHS 图卡、双人播客、讲解视频 V2、交互长文分散在 3 个视图里，改完正文后无法一眼识别哪些衍生品已过时（stale）。 | 复用 `source_sha256` 原语，在 `#publish` 文章卡内嵌 5 载体状态矩阵（`未生成 / 已同步 / 正文已改·待更新`），支持多选一键排队批量扇出，不新造重视图。 | `[x] 已完成` | `docs/PHASE5B_CREATOR_LOOP_DESIGN.md` (B1) |
| **HR-03** | **P1** | 长篇写作台「设定与伏笔实时体检」（一致性守卫） | 行业标杆（Novelcrafter/Sudowrite）与普通续写工具的分水岭在于防吃书；当前 Story Bible 拆别人书很强，反向赋能 `#book` 写自己书的写前/写后守卫偏弱。 | 复用 `bible_incremental` 单章增量哈希与 Codex 实体卡，在 `#book` 定稿前增加 3 秒级「设定体检」：标出未建卡新人物、可回收伏笔提示、角色称谓/在场冲突告警。 | `[x] 已完成` | `docs/PHASE5B_CREATOR_LOOP_DESIGN.md` (B3) |
| **HR-04** | **P2** | 播客/视频「脚本先审后合」+ 商业/克隆音色 + BGM 混音 | `edge_tts` 播音腔与纯干声在 B 站/小宇宙完播率吃亏；播客 20 轮台词若 AI 念错 1 个专有名词无法局部改稿重合成，只能整篇重跑。 | 复用 `tts_service.py` 唯一出口与 `local_http` 扩展位补齐 FishSpeech/CosyVoice/OpenAI-TTS 预设；播客拆分为「先生成可编辑逐字稿 → 再合成 MP3」两步；`video_encode.py` 增加 FFmpeg `sidechaincompress` 轻 BGM 自动压低混音。 | `[x] 已完成` | `docs/PHASE5B_CREATOR_LOOP_DESIGN.md` (B2) |
| **HR-05** | **P2** | 平台表现数据回流（CSV/Excel 导入）→ 爆款归因 → 选题加权 | Wave D-1 归因框架、Wave 2B 评论采集与创作者自己发文的阅读/点赞/完读数据之间仍是断链。 | 支持一键导入公众号/小红书/知乎后台导出的 CSV/Excel 表现报表（零反爬风险），自动关联 `publish_log.jsonl`，反向给 `#insight` 选题雷达与标题风格打分。 | `[x] 已完成` | `848249ed0` |

## 三、尚未修复的功能缺陷与“半成品”断点

| 编号 | 级别 | 缺陷 / 断点描述 | 根因与影响 | 拟定修复方案 | 状态 | 关联设计 / 提交 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **DEF-01** | **P1** | 异步任务重启孤儿恢复与视频并发 409 防死锁端到端保障 | `JobRunner.startup()` 虽已实现孤儿恢复，但需核实所有 Studio 启动/热重建路径均调用 `startup()`，且缺少“崩溃残留 `running` 行 → 重启恢复 → 同文章不再永久 409”的回归锁定。 | 核验所有入口调用链，补齐 `startup()` 孤儿回收 + `video_actions` 409 解除端到端回归测试。 | `[x] 已完成` | `docs/PHASE5A_STABILIZATION_DESIGN.md` (S2) |
| **DEF-02** | **P1** | Brand Kit 全链路断点：`media_gen_service.py` 未透传参考锚点 + `#design` UI 缺「设为默认 / 删除 / 主题选择」 | `media_gen_service.py::preview()` 未读取默认 Brand Kit 的 `style_ref_material_ids`；`design_style_lock.ts` 新建表单硬编码 `theme: 'lapis'` 且无默认切换/删除按钮，导致生图风格割裂、品牌包管理不闭环。 | 贯通 `media_gen_service.py::preview()` 默认 Brand Kit 锚点透传（显式参数优先）；拆出 `design_brand_kit.ts` 补齐新建/设默认/删除完整 UI 并让 `design_style_lock.ts` 回落 `<=400` 行。 | `[x] 已完成` | `docs/PHASE5A_STABILIZATION_DESIGN.md` (S3) |
| **DEF-03** | **P1** | Story Bible Phase 3 单卡失败缺少“定向重试”入口（OBS-04） | 轻量模型在 Phase 3 偶发 1–2 张卡 `synth_status=failed`，当前用户只能整阶段重跑，费时费钱。 | `bible_synthesize.py` 已自带 `synth_status != "failed"` 缓存过滤；在 `bible_service.py` / `deconstruct_actions.py` 暴露 `retry_failed_cards` 选项（零新路由），前端 `story_bible_view.ts` 增加「🔁 重试失败卡（N）」按钮。 | `[x] 已完成` | `docs/PHASE5A_STABILIZATION_DESIGN.md` (S4) |
| **DEF-04** | **P2** | 国内受限站点（B 站/知乎/小红书）受众采集缺代理与浏览器 DOM 旁路（OBS-03） | 直连易受 SSL/登录态阻塞，失败只能退回手工复制粘贴。 | 为 `infra/fetcher.py` 补可选代理配置，并复用 Wave E 浏览器扩展/Bookmarklet 将已登录页面评论 DOM 一键投递给 `POST /api/feedback/import`。 | `[x] 已完成` | `5a850b05e` / `91f9a701c` |
| **DEF-05** | **P2** | `#design` 无设计稿 404 探测红字 & `#reader` 直访空屏（OBS-01） | 进入 `#design` 时 `/api/visual/design` 必出 404 控制台红字；直接访问 `#reader` 呈空白容器，观感像故障。 | 为 `/api/visual/design` 增加可选 `?optional=1`（不破坏默认 404 契约）；`design.js` / `design_style_lock.ts` 切换 `?optional=1`；`reader/index.ts` 补齐无目标书目空态引导页（一键跳回 `#books` / `#sources`）。 | `[x] 已完成` | `docs/PHASE5A_STABILIZATION_DESIGN.md` (S2) |

## 四、系统性工程隐患与治理清单

| 编号 | 级别 | 工程隐患（实测数据） | 长期风险 | 治理方案 | 状态 | 关联设计 / 提交 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **ENG-01** | **P0 · 头号红旗** | 全仓测试处于“破窗态”：`375 failed, 16 errors`（主要为 Wave 4 退役 10 个旧壳遗留的 ~15 个历史静态断言测试 + 少量历史漂移测试 `test_ai.py` / `test_studio_materials.py`） | 只要 `pytest tests/` 不能一键 0 failed，任何新引入的真实业务回归都会被淹没在红灯噪音中。 | 删除 5 个纯已退役旧壳静态测试文件，清理 12 个混合测试中的旧壳断言（保留全部后端/API/活跃视图测试），修复 3 个漂移单测与 4 个收尾契约/时钟漂移用例，更新 `test_anchor_budget.py`。 | `[x] 已完成` | `docs/PHASE5A_STABILIZATION_DESIGN.md` (S1) |
| **ENG-02** | **P1** | 20+ 个老核心文件严重巨石阵化（400 行红线仅覆盖新文件）：`deconstruct_service.py` 2,511 行、`book_desk.ts` 2,427 行、`book_panels.ts` 1,484 行、`media_gen_service.py` 1,388 行、`book_fetch_service.py` 1,363 行、`mcp/tools.py` 1,259 行、`prompts/index.ts` 1,212 行、`compose/sidebars.ts` 1,193 行、`material/index.ts` 1,164 行、`publish/index.ts` 1,149 行 | 人类与 AI 修改时上下文容易遗漏、单测难写、高发漏透传类回归（如 E2E-09）。 | 推行“触碰即拆”纪律 + 两批专项拆分 Top-6 巨无霸文件（`media_gen_service.py`、`deconstruct_service.py`、`book_desk.ts`、`mcp/tools.py`、`book_fetch_service.py`、`book_panels.ts`），剩余 12 个轻度超千行低频文件转按需顺手拆。 | `[x] 已完成（两批 Top-6）` | `504f636db` / `13236fd9a` |
| **ENG-03** | **P1** | 前端停在“半退役混合双轨”中停态：剩余 4 个最重视图（`article` 39 KB、`design` 37 KB、`book` 31 KB、`settings` 9.3 KB）与 `90,964 B` 冻结 `core.js` 仍挂旧轨 | 双套路由/样式长期摩擦（如 E2E-06 旧壳 CSS 误杀新横幅），维护者不敢碰 `core.js`。 | 规划 Phase 5B/5C 按难度递增迁出剩余 4 视图（`settings` → `design` → `article` → `book`），清理 `core.js` 死代码并将 `ui_src/core.js` 拆分为 4 个 `<=400` 行子模块。 | `[x] 已完成` | `6c555a32e`..`0610d7dad` |
| **ENG-04** | **P2** | 运行时存储与安全/环境治理：JSONL + SQLite 混用、重依赖（FFmpeg/Playwright/edge_tts/LLM）缺 UI 体检页、`ai.json` 明文密钥、本机 POST 路由 Origin/Host 防护 | 万级数据下 JSONL 全量扫描性能下降；换机排障成本高；本地浏览器跨站/DNS Rebinding 潜在风险。 | `#settings` 接入重依赖体检面板；`ai.json` 支持 `${ENV_VAR}` 运行时展开；统一核验本地 POST 的 `Origin`/`Host` 守卫；`JobStore` 迁移至 SQLite WAL（自动幂等导入旧 `jobs.jsonl`，支持 `MUSESPIRAL_JOBS_BACKEND=jsonl` 回退）。 | `[x] 已完成` | `7329e9598` / `e67a438fa` / `794af4639` |

## 五、分阶段推荐实施路线

1. **Phase 5A · 工程止血与核心闭环收口（当前立即展开，见 `docs/PHASE5A_STABILIZATION_DESIGN.md`）**
   - 覆盖：`ENG-01`（全仓测试 0 failed）、`DEF-01`（僵尸任务回收防永久 409 锁定）、`DEF-02`（Brand Kit 生图透传 + `#design` 完整 CRUD UI）、`DEF-03`（Story Bible Phase 3 失败单卡一键重试）、`DEF-05`（`#reader` 空态引导与 `#design` 404 噪声消除）。
2. **Phase 5B · 创作者体验跃迁（1 周）**
   - 覆盖：`HR-01`（Playwright 半自动填草稿箱 + 富文本一键复制）、`HR-02`（`#publish` 5 载体衍生状态条）、`HR-04`（播客先审后合 + 商业/克隆 TTS + BGM 混音）、`HR-03`（`#book` 单章设定与伏笔体检）。
3. **Phase 5C · 架构瘦身与彻底去旧壳（持续滚动）**
   - 覆盖：`ENG-02`（Top 巨无霸文件拆分）、`ENG-03`（`settings`/`design`/`article`/`book` 迁出旧壳并退役 `core.js`）、`HR-05` / `DEF-04` / `ENG-04`。

## 六、进度回填记录

| 日期 | 阶段 / 编号 | 状态变更 | 提交哈希 | 关键验收证据 |
| :--- | :--- | :--- | :--- | :--- |
| 2026-12-17 | 基线建档 | 建立全景健康度与高 ROI 总控台账，启动 Phase 5A 详细设计 | `145a1e81f` | Wave 1–4 + 审计 + E2E 全部归档，进入 Phase 5A 设计 |
| 2026-12-17 | Phase 5A (`ENG-01`, `DEF-01/02/03/05`) | S1–S4 全部完成并本地提交 | `f6c696867` | 全仓 pytest 0 failed（5,070+ passed）；`tsc` 0 错误；Vitest `52 files / 671 passed`；`dist/app.js` gzip `11,770 B`（≤11,878）；`core.js` `90,964 B`（+0）；`core.css` `40,167 B`；`design_brand_kit.ts` 246 行、`design_style_lock.ts` 387 行；`NO_ZZ_RESIDUE` |
| 2026-12-17 | Phase 5B (`HR-01/02/03/04`) | B1–B4 全部完成并通过本地回归验收，已本地提交 | `3a2d9ecbc` | 本地回环+核心回归全绿；`tsc` 0 错误；Vitest `53 files / 675 passed`；`dist/app.js` gzip `11,755 B`（≤11,878）；`book_desk` gzip `24,293 B`（≤24,576）；`core.js` `90,964 B`（+0）；8 个新增生产文件均 `≤ 222` 行 |
| 2026-12-17 | Phase 5C-1 (`ENG-02` Top-3) | Slice 1–3 拆分与本地回环复测通过，已本地提交 | `504f636db` | `media_gen_service.py` 1,404→340 行（4 文件 ≤399 行）；`deconstruct_service.py` 2,511→296 行（9 文件 ≤348 行）；`book_desk.ts` 2,440→959 行（9 文件，8 个新子模块 ≤328 行）；Vitest `53 files / 675 passed`；`dist/app.js` gzip `11,760 B`（≤11,878）；`book_desk` gzip `20,872 B`（≤24,576）；`core.js` `90,964 B`（+0） |
| 2026-12-17 | Phase 5C-2 (`ENG-03`) | Slice 1–5B 全部完成并本地提交 | `6c555a32e`..`0610d7dad` | 14 个旧视图全量退役（`ACTIVE_LEGACY_VIEWS=()`，`assets/views/` 仅留 `article-apply.js`）；`core.js` 清理 14 个死函数（`-6,033 B`，产物 `85,015 B`）；`ui_src/core.js` 拆为 4 个 `<=400` 行子模块且构建产物 SHA-256 100% 一致；`dist/app.js` gzip `11,772 B` |
| 2026-12-17 | Phase 5C-3 (`ENG-04` / `DEF-04` / `HR-05`) | 全量落地并通过本地回归验收 | `7329e9598`..`848249ed0` | `ai.json` `${ENV_VAR}` 运行时展开 + 本地 POST `Origin`/`Host` 守卫 + `#settings` 重依赖体检灯（`ffmpeg/playwright/edge_tts/pillow`）；`fetcher.py` 可选代理 + 受限站点评论 DOM 书签脚本 & 严格 CORS 白名单；平台 CSV/Excel 表现导入回填 `publish_log.jsonl` + `#insight` 标题风格加权；零路由契约漂移（`GET=97 / POST=168`）；`dist/app.js` gzip `11,764 B`（≤11,878） |
| 2026-12-18 | `ENG-04` Slice 3 (`jobs.jsonl` → SQLite WAL) | 已完成并通过本地全套回归验收 | `794af4639` | 新增 `musespiral/jobs/sqlite_store.py`（264 行，WAL + `busy_timeout=5000` + 一次性幂等导入旧 `jobs.jsonl` 且保留原文件）；`JobStore` 默认切 SQLite 并保留 `JsonlJobStore` 与 `MUSESPIRAL_JOBS_BACKEND=jsonl` 回退；10 个测试文件含回环服务全绿；零契约漂移 |
| 2026-12-18 | 六场景真机验收与 Doctor 面板补齐 | 6/6 真机通过，补齐 `#settings` 系统健康面板与 `jobs_backend` 暴露 | `bfab386b4` | 全仓 pytest **5,076 passed, 5 skipped**；Vitest 55 files / 682 passed；6/6 隔离环境真机验收通过（含 Doctor、浅深主题、CSV 幂等、CORS、SQLite 孤儿恢复、伪造 Host 403） |
| 2026-12-18 | Phase 5C-4 (`ENG-02` 第二批 Top-3) & **Phase 5C 正式收口** | 3 处巨无霸拆分 + browser-use 真机复测零回归 + 2 项既有细节修复 | `13236fd9a` / `8e38d35f4` | `mcp/tools.py` 1,259→146L（5 子模块 ≤310L）、`book_fetch_service.py` 1,363→274L（5 子模块 ≤302L）、`book_panels.ts` 1,484→66L（6 子模块 ≤370L）；browser-use 4 场景零回归；顺手修复 `#book` 书架 `list_books` 缺 `chapters` 与 `renderBookPanel` 重绘丢焦点；Phase 5C 完结 |
| 2026-12-20 | **v1.0 真模型全链路精修收口（Batch 1–3，22/22）** | 22/22 全部落地 + Mira 三轮真机复测 **GO（6/6 PASS）** | 待本地里程碑提交 | 修复空白书稿建章 400、编审应用建议失灵、编译非法枚举、双大纲挤压/iframe 报错、锚点误报、图卡 `&quot;` 与 26 字视觉宽度封面拆分、拆书 0 字卷标过滤与中文约束、协作式视频真取消（`platform._submit` 透传 `JobPaused`）、POV 未设防警示、重开节拍同步与零 LLM 3 拍模板、创作工坊反馈/区间字数控制、角色立绘/场景母图与素材发布、有声书空 cast 自动预填、衍生面板横向滚动与暗色对比度、反哺角标即时刷新；`dist/app.js` gzip `11,798 B`（余量 `80 B`）；`vitest` 55/682；`test_v1_polish_regressions.py` 13/13 |

## 七、v1.0 收口后全景重评（2026-12-20 现状诊断）

Phase 5A–5C 与 v1.0 真模型全链路精修（22/22 项 + Mira 三轮复测 **GO**）完成后，项目已经跨过 **「工程止血 + 端到端真模型可用」** 的生死线。但站在 18.8 万行源码（不含测试）与两轮真机实测体感的客观事实之上，瓶颈已从“功能断链/测试破窗”转移到了四个更深层的问题：

### 1. 代码与契约健康度快照

| 维度 | 2026-12-17 基线 | 2026-12-20 现状 | 诊断结论 |
| :--- | :--- | :--- | :--- |
| 后端规模 (`musespiral/`) | 119,877 行 | **535 文件 / 122,155 行**（`>400L`: 76，`>1000L`: 5） | 巨石阵 Top-6 已拆完，剩余 5 个超千行集中在 `localbook_service`(1,156L)、`visual_service`(1,073L)、`extract_service`(1,040L)、`deconstruct`(1,015L)、`media_prompt_service`(1,001L) |
| 前端规模 (`frontend/src/`) | 56,091 行 | **174 TS 文件 / 56,645 行** + 40 CSS / 9,964 行（`>1000L`: 7） | 旧壳已 100% 退役，但 `prompts/index.ts`(1,212L)、`publish/index.ts`(1,206L)、`compose/sidebars.ts`(1,204L)、`material/index.ts`(1,164L)、`plugin_run/index.ts`(1,149L)、`deconstruct_panel.ts`(1,108L)、`book_beats.ts`(1,046L) 仍偏厚 |
| 测试资产 | 375 failed 破窗 | **286 Py 测试文件 (105,903 行) + 55 TS 文件 (682 用例)**，全绿 | 单元测试覆盖厚实，但真机复测两次暴露“单测桩绕过真实入口层（如 `video_actions` / `platform._submit`）”的盲区 |
| 壳层体积预算 (`dist/app.js`) | 11,770 B (≤11,878) | **11,798 B（仅余 80 B）** | **高危红线**：壳层已几乎没有新增空间，后续改动极易触线，需要专项壳层瘦身 |
| 接口与工具契约 | 97 GET / 168 POST / 24 MCP | **零漂移**（`GET=97 / POST=168 / KINDS=42 / TASKS=51 / MCP=24`） | 契约纪律极强，但也开始出现局部历史契约掣肘体验（如 `/api/article/save` 仅替换不支持导入新建） |

### 2. 真机实测暴露的新一代瓶颈

1. **信息架构过重、两条主线心智打架**：12 个侧栏导航项中「书籍（拆书）」「书稿（写小说）」「创作工坊（文章/小说）」「视觉编辑」「发布中心」职责边界对新用户偏重，同一套“定稿/编译/素材/衍生”能力散落多处。
2. **“能跑通”与“可直接发布”的质感落差**：小红书图卡、讲解视频与小说按拍扩写已全部打通，但讲解视频仍偏静态排版卡、缺少 AI 分镜插图混剪与视觉节奏；创作工坊靠提示词软控字数仍有波动；小说跨章人物状态、伏笔回收与围栏防误删仍偏依赖人工操作。
3. **任务与成本黑盒**：SQLite WAL 后台任务与协作式取消已跑通，但创作者仍缺乏统一的「任务进度条（阶段/百分比）+ 模型 Token/生图费用账单 + 一键重试」中控体验。
4. **入口门槛与外部 Agent 协同深度不足**：当前仍以 CLI 启动浏览器为主，MCP 虽有 24 个原子工具但缺少“编排级工作流 + 人类审裁收件箱”，外部 Agent（Claude/Gemini/Mira）与 Studio 之间的协同还没发挥最大杠杆。

## 八、下一阶段开发改造方向探索（v1.1 / v2.0 候选路线图）

建议先用 1 个极小补丁收掉 **v1.0.1 尾巴**，再从以下 **4 条高杠杆演进方向**中按你的实际使用重心选 1–2 条作为下一阶段主攻：

### 0. v1.0.1 立即小修清单（0.5–1 天，顺手清零已知小瑕疵）

- **发布中心「导入本地 `.md`」新建 404**：复用既有创建/导入逻辑（或补齐新建分支），修复首次导入新 Markdown 文件调 `/api/article/save` 报 404。
- **打包弹窗真多选批量扇出**：目前仅标清了单选 radio 语义；补齐一次勾选多个平台排队生成多个物料包。
- **友好错误翻译层**：把后端字段原文（`缺少合法字段 node_id`、`缺少章节蓝图 brief`）统一映射为带「一键跳转去填写/修复」的中文行动指引。
- **壳层体积解耦（`dist/app.js` 减负）**：将非首屏必需的工具/配置逻辑下沉到懒加载 chunk，把 `dist/app.js` gzip 从 `11,798 B` 压回 `<= 10,000 B`，为后续演进留出 `1.8 KB+` 空间。

### 方向 A · 产品减法与双工作台模式（信息架构收敛 — 最高产品体验 ROI）

- **核心目标**：解决 12 导航项过载与「媒体自媒体 vs 长篇小说」两条业务线互相干扰的问题。
- **改造方案**：
  1. **双模式切换（媒体创作模式 / 长篇小说模式，默认全开可折叠）**：媒体模式只聚焦 `素材 → 创作 → 视觉/视频 → 发布 → 洞察`（5 项）；长篇模式聚焦 `拆书 → 书稿 → 设定/伏笔 → 衍生 → 成书`（5 项），大幅降低日常界面噪音。
  2. **统一「项目/作品首页」**：把零散的草稿、图卡、视频、书稿统一收进“最近作品”卡片，点进去直接进入对应心流，不再先想“我该点创作工坊还是书稿”。
  3. **首次启动 60 秒引导（Onboarding）**：接入已有 Doctor 体检结果，缺 Key/缺 FFmpeg/缺模型时给出一步到位配置向导。
- **适合场景**：如果你打算把 `musespiral` 真正作为自己每日高频主力工具，或准备对外开源/展示给其他创作者使用。

### 方向 B · 从“能产出”到“爆款级可直发”的内容质感引擎（最高创作价值 ROI）

- **核心目标**：把真模型实测中“能产出但还不够惊艳”的 3 个高频产物拉到准商业发布水准。
- **改造方案**：
  1. **讲解视频 V3（图卡+AI 配图混剪 + 动态高亮）**：在现有 `html_motion` 基础上允许关键分镜自动配入 AI 概念图/素材库截图，加入关键词动态高亮与章节进度条，告别 70% 纯文字留白。
  2. **写作篇幅与结构硬控制**：`#compose` 将“单次盲写”升级为「先定分段字数预算表 → 逐段并行/流式生成 → 超标自动精简」，把字数贴合度稳定在 `±10%` 内。
  3. **长篇防吃书 V2（围栏自愈 + 语义召回）**：为场景围栏提供只读保护/编辑器可视化块组件（彻底杜绝手误删掉闭合注释）；引入本地轻量向量/BM25 混合召回（前 50 章伏笔、人物关系与口癖自动注入扩写上下文）。
- **适合场景**：如果你重度使用 `musespiral` 产出公众号/小红书/B 站视频或连载长篇小说，最看重“少返工、直接能发”。

### 方向 C · Agent-First 创作中枢（MCP 工作流化 + 人类审裁收件箱 — 最高前沿杠杆）

- **核心目标**：顺应本地 AI Agent 生态（Claude Code / Gemini / Mira），把 `musespiral` 从“人点按钮调 AI 的工具”升级为 **“Agent 负责重体力生产、Studio 负责人类审裁与签发”** 的中枢。
- **改造方案**：
  1. **MCP 组合技能 / 工作流工具**：在现有 24 个原子工具之上，封装高阶组合动作（如 `pipeline_article_to_pack`、`chapter_draft_and_audit`），支持外部 Agent 一条指令跑完“查素材→起草→对抗编审→生封面→进草稿箱”，全部产出自动落入 Studio 待审队列。
  2. **「人类审裁收件箱（Review Inbox）」**：所有由外部 Agent、定时选题雷达或后台长任务生成的提案/初稿/图卡/分镜，统一汇聚在一个收件箱，创作者只需键盘 `J/K` 浏览、`A` 采纳、`R` 打回重写。
  3. **统一任务中心与成本账本**：在 SQLite WAL 任务表上补齐阶段进度（% / ETA）、每次调用的 Token / 生图张数估算与日/月成本统计，支持失败一键断点续跑。
- **适合场景**：你已经习惯用 Mira/外部 AI 协同干活，想把内容生产彻底半自动化、自己只做“总编审”。

### 方向 D · 工程纵深与零命令行桌面分发（长期底座与对外发布）

- **核心目标**：消除 CLI 启动门槛、彻底消除残留巨石文件与回归盲区。
- **改造方案**：
  1. **轻桌面壳 / macOS 菜单栏常驻**：用 `pywebview` 或极简 Tauri/macOS 菜单栏启动器包装本地 Studio，一键启动、自动打开、后台静默保活、自动检测更新。
  2. **剩余 12 个超千行文件按域治理**：优先拆最常改动的 `publish/index.ts`(1,206L)、`compose/sidebars.ts`(1,204L)、`material/index.ts`(1,164L)、`visual_service.py`(1,073L)。
  3. **HTTP 真实入口层集成测试（封死单测桩盲区）**：针对所有长任务（`video_render` / `compose_generate` / `book_compile` / `deconstruct`），建立一套不 mock `_submit`/路由层的轻量本地回环测试集，彻底杜绝类似 `VideoCancelledError` 导入错或 `JobPaused` 被吞的回归。
- **适合场景**：准备对外公开发布（GitHub/PyPI/独立产品化）或长期多人维护。

### 推荐组合策略

- **若以“自己高频实战产出”为主**：优先 **v1.0.1 小修 + 方向 B（内容质感引擎）+ 方向 C（Agent 审裁收件箱与成本账本）**。
- **若以“产品打磨与对外开源/商用”为主**：优先 **v1.0.1 小修 + 方向 A（双模式信息架构收敛）+ 方向 D（桌面轻壳与入口层回归网）**。
