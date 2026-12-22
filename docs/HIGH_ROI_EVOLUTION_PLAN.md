# musespiral 高 ROI 演进与未实现功能可执行计划

> **文档路径**：`docs/HIGH_ROI_EVOLUTION_PLAN.md`  
> **创建日期**：2026-12-17  
> **代码基线**：`musespiral` commit `68e3281d8`（已完成 Tier A/B/C 主干、StoryBible R1–R3、Wave D-1/E、v0.12.1 OPT-01~12 与全站 14 视图 UI 现代化）  
> **前置依据**：2026-12-02 多视角深度评审、12-10 六大领域竞品索引、12-12 真书实测、12-15 拆书重构留档、12-17 剩余视图重构收官

---

## 一、基线快照与不可违背的工程红线

### 1.1 当前实测基线（2026-12-17）
- **后端契约与注册表**：`jobs.store.KINDS = 41` · `infra.ai.profiles.TASKS = 50` · `MCP TOOL_DEFINITIONS = 20`
- **前端字节门禁**：
  - `musespiral/studio/assets/core.js`：`90,964 B / 91,063 B`（**冻结，严禁增加字节**）
  - `musespiral/studio/assets/core.css`：`40,167 B / 40,960 B`
  - `musespiral/studio/assets/dist/app.js` gzip：`11,739 B / 11,878 B`（余量 `139 B`——**所有新前端入口只走 `d1_panels.ts` 或视图内部懒加载，严格 `+0 B`**）
  - 遗留旧壳：`musespiral/studio/ui_src/views/` 滞留 14 个文件，导致总交付面 `970,005 B > 600,000 B` 红档告警。

### 1.2 每 Phase 准出硬门禁
1. **四层单向依赖（`tests/test_architecture.py`）**：`Presentation (commands/studio) → Service (services) → Domain (core/platforms) → Infrastructure (infra/jobs)`；`core/` 严禁 `requests`/`urllib`/`sqlite3`/`subprocess`；`services/` 严禁 `import studio`。
2. **F45 方言门禁（`tests/test_dialect_gate.py`）**：所有新增 AI Prompt 组装文件必须同步登记进 `DIALECT_SCAN_FILES`，且代码/注释/docstring 中严禁出现厂商或模型名硬编码。
3. **单文件行数与零外链**：新增生产 Python/TS 源码严格 `<= 400` 行；前端构建产物及静态导出页面严禁出现 `http://` / `https://` 外链 CDN；运行期 100% 零 Node 依赖。
4. **单出口与安全护栏**：
   - 全仓唯一 `import edge_tts` 保持在 `services/publish/tts_service.py`；
   - 外部抓取统一走 `infra/fetcher.py` 网关（带超时、SSRF 拦截与离线降级）；
   - 所有带外部副作用或 AI 计费的 MCP/HTTP 写操作强制支持 `confirm` 确认与 `--read-only` 拦截。
5. **收官必跑验证命令**：
   ```bash
   export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
   cd /Users/wagic/IdeaProjects/researchEverything/modules/musespiral
   cd frontend && npx tsc --noEmit && npx vitest run && npm run build && cd ..
   .venv312/bin/python scripts/build_ui.py
   .venv312/bin/python -m pytest tests/test_architecture.py tests/test_dialect_gate.py tests/test_book_ui.py tests/test_build_ui.py -q
   ls musespiral/studio/assets/zz-* 2>/dev/null || echo "NO_ZZ_RESIDUE"
   ```

---

## 二、4 波次 8 项高 ROI 功能总览

| 波次 | 阶段 | 功能项 | 核心价值 | 成本 | ROI | 状态 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Wave 1** | **Phase 1A** | MCP 高阶能力补全 | 向 Cursor / Claude Code / Obsidian 暴露 Highlight、证据矩阵、小红书 Deck、视频能力 | 极低 | **极高** | `[x] 已完成` |
| **Wave 1** | **Phase 1B** | 持久化 Brand Kit 视觉资产包 | 跨 `#design` / `#article` / 小红书 Deck 共享色板、字体、角标与风格参考图 | 低 | **高** | `[x] 已完成` |
| **Wave 2** | **Phase 2A** | 文章 → 双人对话播客引擎 | 复用现成多声线 TTS 与 FFmpeg 拼接，把长文一键转为可听的双人播客综述 | 低 | **极高** | `[x] 已完成` |
| **Wave 2** | **Phase 2B** | 受众反馈只读自动采集源 | 打破 `feedback_service` 手动粘贴墙，接通 B 站弹幕/评论与公开评论流反哺 `#insight` | 低–中 | **极高** | `[x] 已完成` |
| **Wave 2** | **Phase 2C** | 连载小说增量追更拆书 | 基于 `source_sha256` 跳过已拆章节，仅增量抽取新章并合并 StoryBible，省 80%–95% Token | 低–中 | **极高** | `[x] 已完成` |
| **Wave 3** | **Phase 3A** | 可交互长文单文件导出 | 基于 `citations.py` 导出零外链自包含 HTML（悬停原文引证侧栏 + 折叠推导 + 目录） | 低–中 | **高** | `[x] 已完成` |
| **Wave 3** | **Phase 3B** | 讲解视频 V2（HTML 动效舞台） | 复用 `storyboard.py` 时间戳与 Playwright，3 套声明式 HTML/CSS 进场动效替代纯静态底图 | 中 | **中高** | `[x] 已完成` |
| **Wave 4** | **Phase 4** | 遗留 `ui_src/views/*.js` 物理退役 | 物理清理 10 个纯 TS 退役旧壳文件（保留 4 个混合视图守住 `core.js +0 B`），消除 `970 KB > 600 KB` 总交付面红档告警 | 低–中 | **高（工程）** | `[x] 已完成` |

---

## 三、分阶段可执行明细

### Wave 1：低成本高杠杆（补齐生态接口与视觉复用）

#### Phase 1A：MCP 高阶能力补全
- **目标**：将 Wave D-1 / P2 已落地的 4 项高价值服务以薄转发层接入 `musespiral mcp serve`，不改动底层服务逻辑。
- **涉及文件**：
  - 新增 `musespiral/commands/mcp/tools_media.py`（`<= 250` 行）：封装 `material_highlights`（只读查/列出素材高光）、`evidence_matrix_run`（受 `confirm` 与 `--read-only` 保护）、`xhs_deck_build`（受 `confirm` 保护）、`video_status`（只读查询讲解视频状态）。
  - 更新 `musespiral/commands/mcp/tools.py`：聚合注册新工具定义与分派。
  - 新增 `tests/test_mcp_media_tools.py`：覆盖 schema 校验、`--read-only` 拒绝写工具、`confirm=false` 预演零计费外调与真实服务调用路径。
- **实施清单**：
  - [x] 1A.1 定义 4 个 MCP 工具 Schema 与只读/写权限标记（`READ_ONLY_TOOLS` 同步对齐）。
  - [x] 1A.2 实现 `tools_media.py` 转发到 `highlight_service`、`agent_service`（`evidence_matrix_v1`）、`xhs_deck_service`、`video_service`。
  - [x] 1A.3 更新 `tests/test_b3_mcp.py` / `tests/test_mcp_candidates.py` / `tests/test_story_bible_mcp.py` 工具计数锁并跑通 `test_mcp_media_tools.py`。
- **验收标准**：`MCP_TOOLS` 20 → 24；`stdio` 协议零 stdout 污染；`--read-only` 下写工具明确返回权限拒绝错误。

#### Phase 1B：持久化 Brand Kit 视觉资产包
- **目标**：建立专栏/IP 级持久化视觉配置（色板、主副字体、角标文案、1–3 张参考素材 ID 锚点），在 `#design`、小红书 Deck 与生图抽屉中一键选用，替代每次手动重配。
- **涉及文件**：
  - 新增 `musespiral/core/visual/brand_kit.py`（纯模型、校验、色板规范化与默认暖纸 Kit）。
  - 新增 `musespiral/services/brand_kit_service.py`（原子读写 `~/.musespiral/brand_kits.json`，支持 CRUD 与设为默认）。
  - 新增 `musespiral/studio/brand_kit_actions.py` + 注册 `GET /api/brand_kits`、`POST /api/brand_kits`（动作：`save` / `delete` / `set_default`）。
  - 轻量接入：`services/xhs_deck_service.py`（支持 `brand_kit_id` 覆写配色/字体）、`services/media_gen_service.py`（透传默认风格参考锚点）、`frontend/src/views/design_workbench.ts`（顶栏/面板新增轻量 Brand Kit 下拉，**`app.js +0 B`**）。
  - 新增 `tests/test_brand_kit.py`。
- **实施清单**：
  - [x] 1B.1 实现 L1 `brand_kit.py` schema（`id`、`name`、`palette:{bg,surface,ink,accent}`、`fonts`、`watermark`、`style_ref_material_ids`、`is_default`）。
  - [x] 1B.2 实现 L2 `brand_kit_service.py` 原子持久化与回退默认 Kit。
  - [x] 1B.3 接入 Studio 路由并在 `xhs_deck_service` + `design_style_lock.ts` 增加选择器与一键应用。
  - [x] 1B.4 更新 `tests/test_architecture.py` 路由契约集并跑绿全套单测与前端构建。
- **验收标准**：新建/切换 Brand Kit 后重启 Studio 仍持久保留；小红书 Deck 渲染与 `#design` 画布可一键套用同一套色板与参考锚点。

---

### Wave 2：核心多模态与自动化闭环

#### Phase 2A：文章 → 双人对话播客引擎（Podcastfy / Audio Overview 范式）
- **目标**：把任意已写文章转为「主讲人 + 追问/质疑者」双人对谈脚本，复用既有 `tts_service` / `tts_provider_service`（含 `local_http`）与 FFmpeg 拼接生成带片头停顿与响度均衡的 MP3 + 逐句时间轴脚本。
- **涉及文件**：
  - 新增 `musespiral/core/tts/podcast.py`（纯函数：对话轮次解析 `[{speaker:"host"|"guest", text, pause_ms}]`、字数/时长预算、脚本校验与降级分段）。
  - 新增 `musespiral/services/publish/podcast_service.py`（调用 `chat_policed(task="podcast_script")` 生成对谈脚本 → 逐轮调用既有 `tts_service` 双声线合成 → FFmpeg 拼接与 `loudnorm` 响度均衡 → 输出 `<stem>.podcast/{script.json, podcast.mp3, transcript.md}`；**必须登记 `DIALECT_SCAN_FILES`**）。
  - 新增 `musespiral/studio/podcast_actions.py` + 注册 `GET /api/podcast/status`、`POST /api/action/podcast_render`。
  - 扩展 `musespiral/infra/ai/profiles.py`（`TASKS` +`podcast_script`）、`musespiral/jobs/store.py`（`KINDS` +`podcast_render`）、`musespiral/studio/scan.py` & `.gitignore`（排除 `*.podcast/`）。
  - 前端接入：`frontend/src/views/publish_view_v2.ts` 或 `article_workbench.ts` 音频导出区新增「生成双人播客」按钮与内联试听器（懒加载，`app.js +0 B`）。
  - 新增 `tests/test_podcast_pipeline.py`。
- **实施清单**：
  - [x] 2A.1 实现 `core/tts/podcast.py` 脚本解析器、说话人白名单与无 LLM 兜底分段。
  - [x] 2A.2 实现 `services/publish/podcast_service.py`，严格复用 `services/publish/tts_service.py`（守住全仓唯一 `import edge_tts` 铁律）与 `infra/video_encode.py` 的 FFmpeg 拼接封装。
  - [x] 2A.3 注册 `podcast_script` / `podcast_render`、Studio 路由与 SSE 进度事件，同步更新 `len(TASKS)` / `len(KINDS)` 测试锁与 `DIALECT_SCAN_FILES`。
  - [x] 2A.4 接入 `#publish` 快览抽屉播客试听/下载弹窗（`app.js +0 B`），补齐 Mock TTS + 真实 FFmpeg 拼接单测。
- **验收标准**：单篇 3,000 字文章可生成双声线对话脚本与可播放 MP3，支持自定义双声线并在离线/无云端 TTS 时优雅降级到 `local_http`。

#### Phase 2B：受众反馈只读自动采集源（打通 `#insight` 选题飞轮）
- **目标**：在既有 `feedback_service.py` 的导入聚类引擎上游增加 2 个零认证/公开只读采集器（B 站视频弹幕 XML / 公开评论 + YouTube 公开评论/RSS 评论流），让创作者贴入视频/文章链接即可一键拉取、去噪聚类并反哺 `#insight` 选题雷达。
- **涉及文件**：
  - 新增 `musespiral/core/discovery/feedback_sources.py`（纯解析器：B 站 `cid` 弹幕 XML 解析 `<d p="...">` 提取时间戳+文本、公开评论 JSON 清洗、URL 平台识别与规范化）。
  - 新增 `musespiral/infra/feedback_fetch.py`（复用 `infra/fetcher.py` 单出口网关与限速/超时策略，仅支持显式用户触发的只读拉取）。
  - 扩展 `musespiral/services/feedback_service.py`（新增 `fetch_and_import_feedback(url, max_items=200)`，拉取后直接喂给既有 `import_feedback` 水军过滤 + 聚类 + 幂等落库链路）。
  - 扩展 `musespiral/studio/feedback_actions.py`（复用现有 `POST /api/feedback/import`，当传入 `source_url` 时走自动拉取分支，**新增 0 条路由**）。
  - 前端接入：`frontend/src/views/insight_view_v2.ts` / `feedback_panel.ts` 增加「粘贴 B 站 / 公开链接一键拉取」输入框与条数预览。
  - 新增 `tests/test_feedback_sources.py`（纯离线 fixture 测试，不联网）。
- **实施清单**：
  - [x] 2B.1 实现 L1 `feedback_sources.py`（URL 识别、B 站弹幕 XML 与时间戳解析、XXE/DOCTYPE 防护、HN 嵌套评论与 RSS/Atom 解析）。
  - [x] 2B.2 实现 L0 `infra/feedback_fetch.py`（严格经 `infra/fetcher.py` 五段闸门单出口、raw-deflate 自动解压、零向上依赖）。
  - [x] 2B.3 串联 `feedback_service.py` 与 `feedback_actions.py`（复用 `POST /api/feedback/import` 零新增路由，失败返回清晰人工粘贴降级提示）。
  - [x] 2B.4 接入 `feedback_panel.ts` 链接一键拉取入口并补齐纯离线 fixture 单测（`tests/test_feedback_sources.py`）。
- **验收标准**：贴入 B 站链接（离线 fixture / 实网）可自动抽取弹幕与时间戳痛点、去噪聚类入素材库并出现在 `#insight` 选题雷达；无新增路由且遵守单出口网关红线。

#### Phase 2C：连载小说增量追更拆书（StoryBible Incremental Update）
- **目标**：利用既有单章 `source_sha256` 账本与单卡 `input_slice_sha256` 缓存，为 StoryBible 增加 `incremental=true` 追更模式：跳过已抽取且内容未变的旧章，仅对新增/变更章节运行 Phase 1，增量合并人物/伏笔账本并只重算受影响的 Phase 3 卡片。
- **涉及文件**：
  - 扩展 `musespiral/core/fiction/story_bible.py`（新增纯函数 `diff_chapter_ledger(existing_ledger, current_chapters) -> {unchanged, added, modified}` 与增量合并规则）。
  - 扩展 `musespiral/services/fiction/bible_extract.py`（按 `added + modified` 子集调度 Phase 1，保留 `unchanged` 缓存产物）。
  - 扩展 `musespiral/services/fiction/bible_resolve.py` & `bible_synthesize.py`（仅对命中新增实体/新伏笔的卡片失效缓存并局部重算，其余卡片复用既有 `input_slice_sha256`）。
  - 扩展 `musespiral/services/fiction/bible_service.py` & `studio/bible_actions.py`（`plan()` 展示「跳过 N 章 / 增量 M 章」与节省估算；`run_bible` 支持 `incremental: bool = True`）。
  - 前端接入：`frontend/src/views/deconstruct_panel.ts` 在检测到该书已有历史 StoryBible 时默认勾选「增量追更模式」并展示预估节省比例。
  - 新增 `tests/test_story_bible_incremental.py`。
- **实施清单**：
  - [x] 2C.1 实现 L1 `core/fiction/bible_incremental.py`（127 行）章节账本 SHA-256 差异计算与 `RollingRoster` 旧章热启动。
  - [x] 2C.2 打通 Phase 1 `incremental` 增量抽取开关与 Phase 3 `input_slice_sha256` 局部卡片缓存复用/强制重算。
  - [x] 2C.3 在 `bible_service.plan()` 输出 `skipped_chapters` / `added_chapters` / `modified_chapters` / `delta_chapters` / `estimated_saved_ratio` 并在 `deconstruct_panel.ts` 呈现。
  - [x] 2C.4 补齐 `tests/test_story_bible_incremental.py` 20→25 章端到端追更测试，验证旧章 0 次 LLM 调用、名册热启动与 Phase 4 覆盖率 100%。
- **验收标准**：20 章基线追加 5 章时，Phase 1 仅调用 5 章对应窗口，旧未受影响卡片 100% 命中缓存，不破坏既有全量重拆路径。

---

### Wave 3：高辨识度分发形态跃迁

#### Phase 3A：Living / Interactive Essays 单文件可交互长文导出
- **目标**：在静态微信 HTML 与基础静态站之外，新增「可交互长文（Single-File Interactive Essay）」导出目标：生成单个自包含 `.html` 文件（零外链 CDN、暖纸浅/深双主题自适应），把 `[@src_id]` 引文编译为可点击/悬停展开的原文溯源侧栏，支持折叠推导块与阅读进度目录。
- **涉及文件**：
  - 新增 `musespiral/core/content/interactive_essay.py`（纯渲染器：将 Markdown + `citations` 列表编译为带内联精简 CSS/JS 的自包含 HTML，严格零 `http(s)://` 外部资源依赖，所有引文内容严格 HTML 转义防 XSS）。
  - 扩展 `musespiral/services/publish/site_service.py`（新增 `export_interactive_essay(article_path, out_path=None)`，调用 `citation_service` 收集原文引证快照）。
  - 扩展 `musespiral/studio/publish_actions.py`（复用现有导出动作增加 `target="interactive_essay"`）及 `frontend/src/views/publish_view_v2.ts`（导出面板新增「可交互长文 HTML」卡片与一键下载/预览）。
  - 新增 `tests/test_interactive_essay.py`。
- **实施清单**：
  - [x] 3A.1 实现 L1 `core/content/interactive_essay.py`（340 行）暖纸/暗墨自适应单文件交互模板（桌面双栏引证侧栏 + 窄屏底部抽屉、`:::details` 折叠推导块、H2/H3 悬浮目录与阅读进度条）。
  - [x] 3A.2 在 `services/publish/site_service.py` 新增 `export_interactive_essay()` 接入 `citation_service` 打包原文摘录，内联 JS `< 4 KB` 且严格零外部资源。
  - [x] 3A.3 复用 `/api/action/pack` 与 `/api/action/batch_pack`（`platform=interactive_essay`，新增路由 0），接入 `#publish` 快览抽屉与批量打包弹窗，补齐 XSS/零外链单测（`tests/test_interactive_essay.py`）。
- **验收标准**：导出的 `.html` 断网双击直接在浏览器打开即可正常交互，悬停/点击引文徽标弹出原文摘录，不含任何外链资源。

#### Phase 3B：讲解视频 V2（HyperFrames 声明式 HTML 动效舞台）
- **目标**：基于 `core/video/storyboard.py` 已预留的 `start_s / duration_s / words / cues` 字段，为讲解视频新增可选的 `engine="html_motion"` 模式（默认保留 `pillow_fast` 兜底）：提供 3 套暖纸/暗墨风格声明式 HTML/CSS 进场动效模板（标题冲击卡、数据要点渐进卡、金句高亮卡），通过本机 Playwright 逐帧光栅化 + FFmpeg 合成 MP4，继续保持零 `libass` / 零 Node 运行时依赖。
- **涉及文件**：
  - 新增 `musespiral/core/video/html_stage.py`（纯模板编译器：将 `storyboard` 卡片 + `Brand Kit` 色板编译为按 `t` 秒确定性推进的 HTML/CSS 舞台页，支持 `16:9` 与 `9:16`）。
  - 新增 `musespiral/infra/video_stage_render.py`（复用本机 Playwright 捕获关键动效帧，未安装 Playwright 时自动回落 `frame_burn.py` 的 Pillow 通道并给出提示）。
  - 扩展 `musespiral/services/video_service.py`（新增 `render_mode: "pillow" | "html_motion"` 参数，并保留原有字幕烙帧与音画对齐校验 `<= 0.2s`）。
  - 前端接入：`frontend/src/views/design_video_panel.ts` 新增「静态快渲 / HTML 动效（Beta）」切换项。
  - 新增 `tests/test_video_html_stage.py`。
- **实施清单**：
  - [x] 3B.1 实现 L1 `core/video/html_stage.py`（391 行）3 套暖纸/深墨声明式 CSS 关键帧模板（`title_impact` / `progressive_points` / `highlight_quote`，支持 `16:9` / `9:16` 与 Brand Kit 配色覆盖，通过 `animation-delay: calc(var(--d, 0s) - var(--t, 0s)); animation-play-state: paused` 实现确定性时间点冻结采样，严格 XSS 转义与零外链门禁）。
  - [x] 3B.2 实现 L0 `infra/video_stage_render.py`（144 行，零向上依赖）Playwright 离线截帧器与自动降级逻辑，单卡采样入场 0.6s（15fps = 9 帧）+ 稳态复用末帧。
  - [x] 3B.3 接入 `video_service.py`、`video_actions.py`（新增路由 0）与 `design_video_model.ts` / `design_video_panel.ts`（懒 chunk，新增「静态快渲 / HTML 动效（Beta）」选择器），补齐 `tests/test_video_html_stage.py` 离线编译与自动降级单测。
- **验收标准**：`html_motion` 模式下生成的 MP4 音画误差 `<= 0.2s`、无 `libass` 依赖；无 Playwright 环境自动无缝回落 `pillow` 渲染不报错。

---

### Wave 4：工程减债收官

#### Phase 4：遗留 `ui_src/views/*.js` 物理退役与总交付面瘦身
- **目标**：在完成真浏览器全视图回归验证后，分批物理移除已被 TS 现代壳完全接管的旧视图源码与对应构建产物，消除 `test_build_ui.py` 的 `970,005 B > 600,000 B` 红档告警与双轨维护成本。
- **前置条件**：用户已完成本机真浏览器全 14 视图主链路手工回归，确认不再需要 `?legacy_<view>=1` 紧急回退。
- **分批清理策略（严禁一次性盲删）**：
  - **Batch 4-1（纯独立 TS 视图）**：`insight.js`、`prompts.js`、`plugins.js`、`plugin-run.js`、`reader.js`、`publish.js`、`sources.js`。
  - **Batch 4-2（重交互 TS 视图）**：`books.js`、`material.js`、`compose.js`、`settings.js`、`article.js`。
  - **Batch 4-3（剩余外围与门禁收紧）**：评估 `design.js` / `book.js` 残余共享逻辑（可拆入 TS 懒 chunk 后移除旧壳），同步清理 `scripts/build_ui.py` 旧打包清单与 `tests/test_build_ui.py` 冻结体积断言，将总交付面压回绿档 `<= 600,000 B`。
- **实施清单**：
  - [x] 4.1 核查 `core.js` `MV` 路由拦截表与 `d1_panels.ts` 现代壳注册表：确认 10 个纯 TS 视图（`sources`、`material`、`books`、`compose`、`publish`、`insight`、`plugins`、`plugin-run`、`reader`、`prompts`）已完全绕过 `ensureView`，其余 4 个混合视图（`article`、`book`、`design`、`settings`）保留以确保 `core.js` `+0 B` 且零运行期 404。
  - [x] 4.2 物理删除 10 个纯 TS 退役旧壳 `ui_src/views/*.js` 及 `ui_src/core.js` 中对应 `@include` 指令；更新 `scripts/build_ui.py` 新增 `RETIRED_LEGACY_VIEWS` / `ACTIVE_LEGACY_VIEWS`、防回流校验与自动清理逻辑，同步清理 32 个旧版 `assets/views/` 产物（`45 → 13` 个文件），保留全部 14 个 `ui.views/*.html` 挂载容器。
  - [x] 4.3 更新 `tests/test_build_ui.py`、`tests/test_arch1_css_split.py`、`tests/test_book_ui.py` 并跑绿全套门禁：手写总交付面由 `970,005 B` 降至 **`565,894 B`**（**`-404,111 B` / `-41.7%`**，彻底消除 `> 600,000 B` 红档告警并落入 `<= 570,000 B` 区间）；待用户本机真浏览器全视图回归后统一提交。

---

## 四、跨波次契约增量预算表（零冲突锁）

| 阶段 | `GET_EXACT` | `POST_EXACT` | `KINDS` | `TASKS` | `MCP_TOOLS` | `DIALECT_SCAN_FILES` | `app.js` gzip 增量 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **当前基线 (`68e3281d8`)** | 现有基线 | 现有基线 | **41** | **50** | **20** | 现有基线 | `11,739 B`（限 `11,878 B`） |
| **+ Phase 1A (MCP 补全)** | +0 | +0 | +0 | +0 | **+4 → 24** | +0 | **+0 B** |
| **+ Phase 1B (Brand Kit)** | **+1** (`/api/brand_kits`) | **+1** (`/api/brand_kits`) | +0 | +0 | +0 | +0 | **+0 B** |
| **+ Phase 2A (双人播客)** | **+1** (`/api/podcast/status`) | **+1** (`/api/action/podcast_render`) | **+1 → 42** | **+1 → 51** | +0 | **+1** (`podcast_service.py`) | **+0 B** |
| **+ Phase 2B (受众自动采集)** | +0 | +0（复用 `/api/feedback/import`） | +0 | +0 | +0 | +0 | **+0 B** |
| **+ Phase 2C (增量追更拆书)** | +0 | +0（扩展 `/api/deconstruct/*`） | +0 | +0 | +0 | +0 | **+0 B** |
| **+ Phase 3A (可交互长文)** | +0 | +0（复用导出动作） | +0 | +0 | +0 | +0 | **+0 B** |
| **+ Phase 3B (HTML 动效视频)** | +0 | +0（扩展 `/api/action/video_render`） | +0 | +0 | +0 | +0 | **+0 B** |
| **+ Phase 4 (旧壳物理退役)** | +0 | +0 | +0 | +0 | +0 | +0 | **≤ +0 B（总交付面大幅下降）** |

---

## 五、执行状态登记表

> 每完成一个 Phase，立即在此登记实测门禁指标、Commit Hash 与遗留说明。

| 阶段 | 完成日期 | 关键实测门禁（`tsc` / `vitest` / `pytest` / 体积） | Commit | 状态 |
| :--- | :--- | :--- | :--- | :--- |
| 基线快照 | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 非 socket 296/0 · `app.js` gz `11,739 B` | `68e3281d8` | `已完成` |
| Phase 1A (MCP 补全) | 2026-12-17 | Pytest MCP+架构+方言 84/0 · `MCP_TOOLS=24` · `tools_media.py` 293 行 · 前端 +0 B | 待提交 | `已完成` |
| Phase 1B (Brand Kit) | 2026-12-17 | `tsc` 0 err · Vitest 全绿 · Pytest 94/0 · `app.js` gz `11,753 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 2A (双人播客) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 94/0 · `TASKS=51` / `KINDS=42` · `app.js` gz `11,738 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 2B (受众自动采集) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 98/0 · 新增路由 0 · `app.js` gz `11,739 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 2C (增量追更拆书) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 143/0 · `bible_incremental.py` 127 行 · 新增路由 0 · `app.js` gz `11,753 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 3A (可交互长文) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 95/0 · `interactive_essay.py` 340 行 · 新增路由 0 · `app.js` gz `11,755 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 3B (HTML 动效视频) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 126/0 · `html_stage.py` 391 行 / `video_stage_render.py` 144 行 · 新增路由 0 · `app.js` gz `11,741 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) | 待提交 | `已完成` |
| Phase 4 (旧壳物理退役) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 139/0（离线）· `app.js` gz `11,748 B` (`<=11,878 B`) · `core.js` `90,964 B` (+0 B) · `core.css` `40,167 B` · 手写总交付面 `970,005 B → 565,894 B` (`-41.7%`) · `ui_src/views` `14→4` / `assets/views` `45→13` | 待提交 | `已完成` |
