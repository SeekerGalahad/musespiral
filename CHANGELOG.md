# Changelog

## [1.5.0] - 2026-12-22

### 架构解耦与连接器插件化 · 通用 Digest Dir 引擎 · Schema 驱动前端 · MCP 2.2（v1.5 Wave 1–4，2026-12-22）

设计正典 = `docs/项目方案/musespiral/musespiral-v1.5架构解耦与连接器插件化详细设计-2026-12-22.md`。本版经四层宿主机真机全链路验收通过 **GO**（Python 3.13 `5,182 passed` / Python 3.10 `5,175 passed` / Vitest `59 files / 697 passed` / Playwright 视觉门 `58 checks / 0 fails / 0 warns` / `release.sh --from-head` `EXIT=0`）。**契约终值五元组**：`CONTRACT_GET_EXACT` 104→**105** / `CONTRACT_POST_EXACT` 181→**182** / `KINDS` **42**（+0）/ `TASKS` **52**（+0）/ MCP 工具 35→**37**（+2）；首屏体积硬门全绿（`core.css = 37,672 B ≤ 37,672 B`、`dist/app.js` gzip-9 `= 9,889 B ≤ 9,890 B`）。

- **Wave 1（连接器 SPI v1 + 通用 `http_bus` 协议 + 安全基础设施）**：新增 `infra/connectors/spec.py`（纯 stdlib SPI 协议，由 `core/connectors/spec.py` 向下重导出）、`infra/connectors/http_client.py`（`SafeHttpClient`：loopback / Tailscale `100.64.0.0/10` / 显式允许域白名单、禁 3xx 重定向、禁系统代理、2 MiB 响应上限）、`infra/connectors/secrets.py`（`SecretResolver`：`env:` / `file:` / `keychain:` 凭证解析，拒绝明文落盘）、`infra/connectors/registry.py`（`ConnectorRegistry`）、`infra/connectors/builtin_adapters.py`（5 个内置连接器适配）及 `infra/connectors/http_bus.py`（通用 `musespiral-bus/v1` 协议连接器，以配置预设承接 `favvault_nexus` 历史类型并保持存量磁盘配置零改写）；新增 `GET /api/sources/schema` 与 `POST /api/sources/push`（`confirm: true` 闸门 + `is_sensitive_radar_path` 隔离），保留 `/api/sources/favvault/push` 兼容别名。
- **Wave 2（通用 `Digest Dir` 引擎 + 多源 `#home` 简报后端）**：新增 `infra/connectors/digest_engine.py`（纯 stdlib 通用日期目录扫描/标题提取/HTML 实体还原/敏感路径隔离引擎，`core/digest_engine.py` 与 `core/radar_bridge.py` 保持薄封装兼容）、`infra/connectors/digest_dir.py` 与 `services/brief_resolver.py`；扩展 `/api/radar/{dates,preview,import,draft}` 与 `home_payload.py` 支持可选 `source_id` 多源切换，保持 `MUSESPIRAL_RADAR_DIR` 默认零回归。
- **Wave 3（前端 Schema 驱动 `#sources` + 通用 `#home` 简报卡 + v1.4 P2 根治）**：`frontend/src/views/sources/` 改造为从 `GET /api/sources/schema` 驱动的连接器注册与推送表单（零硬编码特定产品分支，含 `schema_form.ts` 零外链校验与自动 kebab-case 源 ID 生成）；`home_radar_card.ts` 支持多 `digest_dir` 简报源下拉切换及无简报源空态引导卡（`[data-brief-empty-guide]`）；顺带根治 v1.4 遗留三项 P2（**D-05** 雷达卡起稿单飞锁完成后防重窗口、**D-06** 历史日期切换加载期下拉不回弹、**D-07** `#book` 空章进入写作台零 400 红字）。
- **Wave 4（外部连接器插件 + MCP 2.2 + Formal Model 6 + 契约与版本收口）**：`ConnectorRegistry` 支持 Channel A（`entry_points` `musespiral.connectors`）与 Channel B（`~/.musespiral/connectors/<name>/` + `connectors.json` AR-2 白名单）外置插件加载及 `load_errors` 隔离；新增 `commands/mcp/tools_v15.py`（`list_connectors` L0 只读 + `sync_connector` L1 默认 `confirm=false` dry-run 与 `--read-only` 拒绝，MCP 35→37）；新增 `tests/test_formal_connector_spi.py`（Formal Model 6 状态机与 AR-1..AR-7 安全不变量验证）；完成全仓 14 个契约锁测试文件同步与 `1.5.0` 版本收口。

## [1.4.0] - 2026-12-21

### FavVault 知识总线闭环 · 雷达历史日期与防重锁 · 工程可靠性加固 · MCP 35（v1.4 Wave 1–4，2026-12-21）

设计正典 = `docs/项目方案/musespiral/musespiral-v1.4演进详细设计-FavVault知识总线闭环与雷达深化及工程可靠性加固-2026-12-21.md`。**契约终值五元组**：`CONTRACT_GET_EXACT` 103→**104** / `CONTRACT_POST_EXACT` 180→**181** / `KINDS` **42**（+0）/ `TASKS` **52**（+0）/ MCP 工具 33→**35**（+2）；首屏体积硬门全绿（`core.css ≤ 38,000 B`、`dist/app.js` gzip-9 `≤ 10,000 B`）。

- **Wave 1（F1 FavVault-Nexus 知识总线双向闭环）**：加固 `infra/sources/favvault_nexus.py`（loopback / Tailscale `100.64.0.0/10` 白名单、禁 3xx 重定向、禁系统代理、2 MiB 响应上限、3s 灰灯降级）；`sources.json` 注册面新增 `favvault_nexus` 源类型并拒绝明文 token 落盘；`ingest_service._refresh_favvault_nexus` 防环过滤 `producer=musespiral`；新增 `services/favvault_bridge_service.py` 与 `POST /api/sources/favvault/push`（`confirm: true` 闸门 + `is_sensitive_radar_path` 隔离），`#sources` 接入健康态与一键推送。
- **Wave 2（F2 雷达历史日期切换 · 并发锁 · 发版脚本加固）**：新增 `GET /api/radar/dates` 与 `radar_bridge_service.list_radar_dates`；`draft_from_radar` 写盘路径加模块级 `_DRAFT_WRITE_LOCK` 并在 LLM 调用路径启用 `timeout=90`；`#home` 雷达卡新增历史日期下拉切换（`AbortController` 取消在途请求防竞态）与卡片级单飞起稿锁；`scripts/release.sh` 新增 `[0/7]` 脏树/构建前预检及双仓 `--from-head` 模式。
- **Wave 3（F3 工程防腐第 3 轮 ≤ 500L 拆分 + Formal Model 5）**：全仓剩余 6 个超长核心文件全部拆至 `≤ 500L`——后端 `studio/payload.py`（460L）+ `payload_materials.py`（348L）、`services/book/store.py`（91L）+ `store_codec.py`（331L）+ `store_read.py`（219L）+ `store_ops.py`（372L）、`services/search_service.py`（379L）+ `search_index.py`（409L）；前端 `book_beats.ts`（398L）、`deconstruct_panel.ts`（489L）、`book_desk.ts`（500L）及其配套子模块；`tests/formal/test_state_machines.py` 增补 Formal Model 5（`FavVaultNexusBridge` BFS 5 条不变量全覆盖）。
- **Wave 4（F4 MCP 2.1 + 1.4.0 版本收口）**：新增 `commands/mcp/tools_v14.py`（`list_radar_dates` 只读 + `sync_favvault_sparks` 确认闸与未注册灰灯降级，MCP 33→35）；同步 `pyproject.toml` / `__init__.py` / `docs/openapi.json` / `studio/ui.html` / `CHANGELOG.md` 至 `1.4.0`。

## [1.3.0] - 2026-12-21

### 资讯雷达可视化飞轮 · 写作约束治理 · 播客声线预设 · 工程防腐（v1.3 Wave 1–4，2026-12-21）

设计正典 = `docs/项目方案/musespiral/musespiral-v1.3演进详细设计-雷达可视化飞轮与约束治理及工程防腐-2026-12-21.md`。本版经 Mira 三轮真机与实弹真接口（真实 LLM + 真实 `edge-tts` + 隔离工作区 + 真浏览器截图）验收通过 **GO**（代码基线 `ece8e83e9`，模块树 `7138bde189fd58525f388251d7fa32b251d34e19`）。**契约终值五元组**：`CONTRACT_GET_EXACT` **103** / `CONTRACT_POST_EXACT` **180** / `KINDS` **42** / `TASKS` **52** / MCP 工具 31→**33**；体积与视觉硬门全绿：`core.css` **37,672 B**（≤ 38,000 B）、`app.js` gzip-9 **9,890 B**（≤ 10,000 B）、Playwright 视觉门 **58 checks / 0 fails / 0 warns**、前端 Vitest **687 passed**。

- **Wave 1（`#home` 资讯雷达可视化飞轮）**：新增 `studio/handlers/radar.py`（`GET /api/radar/preview`、`POST /api/radar/import`、`POST /api/radar/draft`），支持 `only_uris` 勾选子集导入与单条/多条一键起稿入 `#article`；`draft_from_radar(use_ai=True)` 贯通真实 LLM 网关 `chat_policed(task="compose", cache=False)`（注入 Style DNA 与启用中写作约束；未配置或失败显式报错，零静默回退模板）；安全红线双锁——HTTP 仅接受 `date` 正则定位默认雷达目录并叠加 `is_sensitive_radar_path()` 隔离敏感归档（拒绝任意 `source` 路径）。首页懒加载 `home_radar_card.ts`（两行标题防截断、HTML 实体还原与去重主标题）。
- **Wave 2（写作约束生命周期治理 · 播客声线预设 · MCP 33）**：`feedback_loop_service.py` 补 `RLock` 与 `update_constraint` / `delete_constraint`，新增 `POST /api/feedback/constraints/{update,delete}`；`#insight` 首屏直显「写作约束治理」卡片（启用/暂停/删除，明暗双主题可读）。Style DNA 新增 `podcast_defaults`（声线与语速预设），`podcast_service.render_podcast` 与 `studio/podcast_actions.py` 完整透传生效 `style_dna_id` 与 `rate`。MCP 2.0 扩充 `commands/mcp/tools_v13.py`（新增 `draft_from_radar`、`manage_writing_constraint`，31→33 工具，严守默认 dry-run / `confirm=true` / `--read-only` 三闸）。
- **Wave 3（工程防腐与形式化验证）**：拆分全仓 Top 5 超长文件——`core/fiction/deconstruct.py`（66L + `schema`/`metrics`/`export`）、`services/media_prompt_service.py`（360L + `query`/`versions`/`transfer`）、`services/publish/video_service.py`（432L + `render_backends`/`status`）、`frontend/src/views/material/index.ts`（832L + `list_view`/`batch_actions`）、`frontend/src/views/plugin_run/index.ts`（843L + `preflight_panel`/`verdict_panel`）；`tests/formal/test_state_machines.py` 增补 Formal Model 4 BFS 状态机验证。
- **Wave 4（版本收口与 v1.0–v1.2 演进汇总）**：统一版本号至 `1.3.0`（`pyproject.toml` / `__init__.py` / `studio/ui.html` / `docs/openapi.json` / `CHANGELOG.md`），合并 v1.0 实弹真模型打磨、v1.1 工程防线、v1.2 资讯雷达 CLI/服务层飞轮与 MCP 2.0（24→31）全部已验收基线。

## [0.12.0] - 2026-12-11

### 后 Wave-D1 四轨落地（Studio 2.0 Phase 1 · 拆书与素材 P0+P1 · 素材架构 P2 · Wave E 移动端传书，2026-12-11）

设计正典 = `docs/项目方案/musespiral/musespiral-后WaveD1全景路线图与ZCode实施总览-2026-12-10.md` 与四份 `2026-12-10` 详细设计文。**契约终值五元组逐一对齐总控 §3 全量合集**：`CONTRACT_GET_EXACT` 86→**93** / `CONTRACT_POST_EXACT` 155→**163** / `KINDS` 39→**40** / `TASKS` 45→**47** / MCP 16→**18**；`app.js` gzip **11,850 B ≤ 11,878 B 硬门**。整链由动态工作流串行落地：17/17 实施单元，每单元 8 道全量门禁实跑（3.13 与 3.10 双全量、tsc、vitest、两端构建、mypy、route_manifest），每轨独立验收 + 末端闭环复核（0 漂移 0 重复）。`[实测: ast/route_manifest/import 五元组 → 93/163/40/47/18；pytest 3.13 5234 passed / 3.10 5233 passed；vitest 512 passed]`

- **第 1 轨 Studio 2.0 Phase 1（S1–S5）**：4 条官方流水线配方 + 插件展示元数据只读映射 + `GET /api/pipelines/{recipes,preflight}` 透明预检（0 兼容禁运行钮给推荐配方）；设置 2.0（`core/ai/routing_groups.py` 四场景分组 + `set_routes_batch` 整批原子 400 闸门 + 空 key 保留旧值零明文回显）；`#settings` 控制台 2.0 六分区（预设先预览后写盘；Wave D-1 文风蒸馏/Git 灾备双宿主租约承接；单屏唯一朱砂主按钮）；配方墙 + 人话节点卡（`#plugin-run` 首屏 4 卡）。§6.3 真浏览器走查两条独立实走全绿 `[实测: f133cab89f + 13f80b2f34 + 二次复核 :8781/:8782]`。
- **第 2 轨 拆书与素材 P0+P1（Lane A/B/C + 收口）**：拆书首尾保真采样 `sample_chapter_head_tail` + Map 卡三字段（`value_shift/payoff_or_setup/arc_shift`）全链路 + Stage 1 后 `arc_shifts` 重算弧切分（修 Stage 0 时序缺陷）；只读 MCP 树 `deconstruct_list/deconstruct_tree_query`（MCP +2 → 18）；长素材分块多向量索引（`chunk_text_for_embedding` + `material_vector_chunks` + `INDEX_FULL_TEXT_MAX=24_000` 修 4,000 字隐性截断 + 三搜索函数 `exclude_ids`）；`materials.jsonl` 压缩维护（共享 `_WRITE_LOCK` + `compact.py` .bak 保 5 份 + L4 动作/CLI）；空闲预加工 sidecar（`enrich_service`；`core/materials` 纯度白名单为硬契约——json 解析归 L3）+ 写作期主动浮现（`material_resurface` 挂 article/compose）。
- **第 3 轨 素材架构 P2（M1/M2/M3）**：文内 Highlight 子实体（`highlights.py` 偏移防漂移锚定 + Sidecar 零改 `materials.jsonl`（连续 10 操作 sha256 逐字节不变强断言）+ 10 线程并发零丢条 + 语义路 +0.05 加权返 `matched_snippet` + `[@mid#hl:hlid]` 引用解析 + `promote_spark` 入篮 dedup）+ 多源证据对比矩阵（`evidence_matrix_v1` 复用 `agent_run` 生命周期：反幻觉三态 `verified/paraphrased/not_mentioned` + `drop_cached` 降温重试 1 次 + 单行 `parse_error` 隔离 + 增补素材缓存命中复跑）；`GET/POST /api/materials/highlights`。
- **第 4 轨 Wave E 移动端传书与碎片捕获（E-S0–S4）**：纯 stdlib EPUB 解析器（Zip Slip/Bomb 双门 + 产 `extracted.txt` 零改造兼容拆书实验室）+ 捕获窄门安全底层（0600 令牌/一次性配对码/爆破锁/令牌桶限流/CORS 白名单/`ms_cap_` 脱敏）+ 64 KiB 分块流式上传（边读边算 SHA-256，修整包读入内存 OOM 面）+ `/m` PWA（离线 IndexedDB 队列 + Web Share Target）+ 桌面配对抽屉（设置分区 3 经 `d1_panels.loadLanDropDrawer` 按需装载）+ 窄门对抗测试（`/api/settings`→404 / 无 Token→401 / 超限→413 / 恶意 Origin→403）+ `GET 93/POST 163` 三锁收口。
- **收尾真浏览器走查（2026-12-11）**：T2/T3/T4 新 UI 冒烟 3/3 绿（`tests/e2e/test_wave_d1_tracks_walkthrough_e2e.py`：`/m` 页零外部 CDN 零 JS 异常；设置→`capture_drawer` 按需装载并真查询 `/api/capture/{config,recent}`；`#material` 激活按需装载 `material_books_panel → material_enrich_badge / material_highlights_shell → material_highlights + evidence_matrix_modal` 五块链路 + 整书聚合宿主与密度 chip）。`[实测: 3 passed]`

### Wave D1（文风自进化与审校闭环 + 发布归因/Git 灾备 + TTS 退路，2026-12-09/10）

设计正典 = `docs/项目方案/musespiral/musespiral-WaveD1-文风自进化与审校闭环-详细设计-2026-12-09.md`。

- **D1-M0** 文风纯算法与密钥门 `[实测: 70a9fa15fe]`
- **D1-M1** 文风蒸馏与原创度台账 `[实测: f413a91e2a]`
- **D1-M2** 发布归因与 Git 灾备 `[实测: 9ecfea1c05]`
- **D1-M3a** TTS 可插拔退路 `[实测: 56e896501d]`
- 其后 Wave D-1 审查修复轮 `[实测: 7dc50f4837]`

### Wave B（十三切片 + 缺口修复七项，2026-12-08）

设计正典 = `docs/项目方案/musespiral/musespiral-WaveB{1,2,3}-*-2026-12-07.md` 与 `musespiral-WaveB-总览工作量评估与实施路线-2026-12-07.md`。随 **v0.12.0** 一并发布（原「本段不发布」的暂缓令已随发版解除）。

- **十三切片**（B1 长篇书稿写作台 / B2 专栏与深度长文 / B3 视觉多页图卡与媒体）：
  - **B1-S1** 后端纯读浮现投影 + 提案 Diff 增强 + 拆书模板接力。
  - **B1-S2** CM6 光标感知 + 右栏「本场焦点」按需浮现检查器（`book_surfacing.ts`；请求序号 `ctxSeq` 丢弃过时回包防竞态）。
  - **B1-S3** 拆书配方一键灌注 + 按拍扩写字数闸门 + 左树快捷过滤（`book_template_picker.ts` 懒加载 chunk）。
  - **B1-S4** 三栏对照式提案裁决抽屉 + 双出口分流与 Stale 引导。
  - **B2-S0** 契约与现役 P0/P1 缺陷收口（`article_workbench.ts` / `multimodal_panel.ts` / `edit_actions.py` / `article.js` ?tab 白名单）。`[实测: 提交 20748f98ec + 收编 29d89d92da]`
  - **B2-S1** 后端语境贯通与轻接口（`core/article_sources.py` + `services/editor_context_service.py` + `compose` `voice_persona`/`adopt` 回写 + 2 条 POST：`/api/article/slop-check`、`/api/article/bind-sources`；`CONTRACT_POST_EXACT 149→151`）。
  - **B2-S2** `#article` 同屏审改三栏工作台与引用溯源（`column_workbench.ts` + `column_workbench_panels.ts` + `column_citations.ts`，全部 Vite 懒加载，首屏零静态增量）。
  - **B2-S3** `#compose` 专栏去噪、`#publish` 就绪徽标与全链收口（`column_compose_focus.ts` + `column_publish_readiness.ts`）。
  - **B3-S1** 后端底座：`style_lock` + 溢出预检 + 视频轻量包出口（`GET /api/video/export`，`CONTRACT_GET_EXACT 81→82`）。
  - **B3-S2** `#design` 多模壳 + Cover Cropper + Style Lock 检查器（`design_workbench.ts` + `design_cover_cropper.ts`）。
  - **B3-S3** `#design` Deck Grid 多页网格 + CSS Grid 多图对比情绪板（`design_deck_grid.ts` + `design_compare_grid.ts`）。
  - **B3-S4** `#design` 视频试片工作台 + `#insight` 反馈聚类入篮（`design_video_panel.ts` + `feedback_panel.ts`）。
  - **B3-S5** 契约锁同步、体积门与真实本地媒体冒烟（`tests/test_wave_b3_api.py` + 三锁 + OpenAPI）。
- **本段数字基线**：`CONTRACT_GET_EXACT=82` / `CONTRACT_POST_EXACT=151` / `KINDS=37` / `TASKS=43`；Studio 视图数不变。`[实测: python3 读 tests/test_architecture.py 两集合 len() → 82 / 151]`
- **收口缺口修复**（设计正典 = `docs/项目方案/musespiral/musespiral-WaveB-缺口修复决策台账-2026-12-08.md`）：
  - **#2** `POST /api/book/create` slug 重名由 **400 → 409**（新增专用异常 `BookExistsError`，只映射 slug 冲突，其余 `BookError` 仍 400）。
  - **#14** `POST /api/article/bind-sources` 空 `material_ids` 由 **200 {ok:false} → 400**（非空校验）。
  - **#28** 创作篮 `StagingTray.add()` 溢出返回 `truncated` 信号，三处入篮入口（`feedback_panel` / `insight_radar_tray` / `design_compare_grid`）与弹层头部「已满」角标给出提示，不再静默截断。
  - **#18** `column_workbench_panels.ts` 的实时 Slop 回包接入 `generationGuard`（切文章作废旧回包）。
  - **#4** `book_template_picker.ts` 收到 261→**260** 物理行（守 ≤260 门，无行为变化）。
  - **#3/#9/#10/#20/#22/#24** 三份设计文档口径回写实际实现（首章 `n000001`、序号丢弃代替 `AbortController`、`.venv/bin/python -m pytest`、文件清单数量、真实符号引用、`CONTRACT_POST_EXACT=151`）。
  - **#19** B2 设计首屏 `app.js` 增量预算由 `<150 B` 重锚为实测 `<400 B`（实测 +370 B；硬门 61,440 B 未破）。
  - **#11/#6** 本 CHANGELOG 段 + B1 偏离台账（`musespiral-WaveB1-偏离台账-2026-12-08.md`）。
- **A3 批次（跨线接线 + 风格锚点语义，2026-12-08）**（正典 = 同上台账 **§五**）：
  - **#34** 书稿节点保存不再静默擦除身份头**非身份键**（`serialize_node_text` 通用未知键保留；旧节点头块逐字节不变）——真数据丢失缺陷修复。
  - **#35** `#book` 创作篮横幅补「＋ 取材新建书稿」（**零新增路由**，新模块 `context_book_bridge.ts`）。
  - **#27** 系列视觉锚点 deck 重建透传（`design_style_lock.ts::deckBuildParams` + `design_deck_grid.ts` 接线）；B3 设计 §1.1 措辞按实测口径收回（拆 `design_deck_model.ts` 守 ≤400 行）。
  - **#32** B1 拆书模板 → B2 专栏**数据面缺桥**：降级留档（B2 设计 §五 + 下一波候选）。
  - **#6/#33** `_action_book_node_save` docstring 注释漂移改正；「立绘延后」定性纠正为设计内延后（非缺口）。

## [0.11.0] - 2026-12-07


### 拆书实验室 + MCP 候选写入面 + 全流程端到端集成测试（D0–D4，2026-12-06/07）

设计正典 = `docs/项目方案/musespiral/musespiral-拆书实验室-功能与后端设计-2026-12-06.md`、`musespiral-MCP写入面裁决-2026-12-06.md`、`musespiral-全流程集成测试设计-2026-12-06.md`。**本段不发布、不打 tag、不推上游。**

- **拆书实验室（D0–D2，提交 `18350555b` / `39448e362` / `f338c37d2`）**：
  - `core/fiction/deconstruct.py` 四纯函数（结构抽取 / 四特征张力 / 钩子三分类只留行号+sha+字数 / 模型拍规范化）；零 I/O、零 LLM、同文两次逐元素相等。
  - `services/fiction/deconstruct_service.py`：`plan` **零 LLM 零费用**（识别章节/给调用数/切不出结构如实标 `fallback_chunks`）→ `run_now`（每章 1 次 `chat_policed(task="chapter_digest", cache=True)`；单章两次解析失败 → 该章 `failed` + `raw_output`，**不阻塞其余章**；预算超限整单 `failed` 且 `notes` 写明已用次数、**不产出任何模板**）→ `save_template`（与 `beats/<node>.yaml` **同 schema**，跨章 id 重编 `b01..`、末拍 handoff 清空、`validate_beats` 零 error 才落盘、重名拒绝）→ `discard`（留档不删）。产物在 `<root>/_deconstruct/`（应用级工作区，**不属于任何书 → 零污染**），章节 JSON 不落原句。
  - Studio 端点：`GET /api/deconstruct` + `POST /api/deconstruct/{plan,run,template/save,discard}`；job kind `fiction_deconstruct`；**不新建 `TASKS` 键**。
  - 前端 `#books` 内「拆书」面板（dist 懒加载块 `deconstruct_panel.ts/.css`，不新建视图）：来源 → 计划预览 → 执行与 SSE 进度 → 结果预览（张力曲线 SVG / 钩子分布）→ 存模板 + 模板列表。本地来源取书架 `book_id`（面板不造 root 相对路径输入框）。
- **MCP 候选写入面 A/B 档（D3，提交 `e12f62734`）**：`propose_state`（单条）/ `stage_draft`（批量 ≤20）只写 `state/patches/`，复用 `StateProposal` 状态机 + `validate_extraction` 确定性校验（quote 逐字锚定 / at 场景存在 / 实体在场，任一不符整批拒绝零落盘）。三闸：`--read-only`（最高）> `--allow-candidates` > `confirm`（默认 false 仅预览）。`origin="mcp:<client>"` 写进提案文件头与每条记录 `created_by`。**C 档（真值写入）不做，工具清单里不存在**。
- **全流程端到端集成测试（D4）**：新增 `tests/test_e2e_chains.py` **9 条**（`-m e2e`，随全量跑）——链 1 拆书→模板→新书（含**幂等**：两独立环境章节 JSON 与模板 yaml 逐字节一致）；链 2 写一拍→定稿→抽取→伏笔→衍生全闭环（**核心断言：POV 防火墙端到端**——A 角色账本私有事实与 `ai:never` 字段在 B 角色 POV 的扩写 prompt 与 `/api/book/context` 均不含，正控在 A 自己的 POV 必含；已做红绿对拍，把 `visibility_filter` 换成「永不 DROP」即红）；链 3 MCP 候选面跨客户端往返（真 stdio JSON-RPC ↔ 真 HTTP ↔ 真值面 6 个现存文件 sha 不变 ↔ 采纳后回读）；链 4 三条故障注入（LLM 不可用 / Ollama 未运行 / 书源超时，各自可读原因、无 500 无栈泄漏）；另 `test_zero_pollution_and_zero_egress`（`config.home_dir()` 指 tmp、真实 `docs/ai-knowledge-base` 整树 sha 不变、非回环 `urlopen` 计数 0）。`[实测: .venv/bin/python -m pytest tests/test_e2e_chains.py -m e2e -q → 9 passed in 8.2–8.7s（多次运行区间）]`
- **数字变化（本段合计）**：GET 78→**79**、POST 143→**147**、`KINDS` 35→**36**、`TASKS` 40→40（不变，复用 `chapter_digest`）、`DIALECT_SCAN_FILES` 21→**22**、MCP 工具 14→**16**、Studio 视图 14→14（不变）、TTS 音色 14→14（不变）。D2/D4 为纯前端/纯测试波，注册表零增量。`[实测: route_manifest → GET 字面量 79 | action 字面量 144 | 并集 219；CONTRACT_GET_EXACT 79 / CONTRACT_POST_EXACT 147 / KINDS 36 / TASKS 40 / DIALECT_SCAN_FILES 22 / TOOL_DEFINITIONS 16]`
- **三篇设计稿「实施回写」节已填实际落地与偏离**：拆书 §十（含张力曲线「准确率不适用」如实标注 + 三条待追认）；MCP §七（A 档闸门比裁决更严：默认预览、落盘需双闸；`--allow-candidates` 单开关合并 A/B）；集成测试 §八（POV prompt 指纹断言改为层标题 + `last_context.json` 双段；`~/.musespiral` 不整树哈希因守护进程并发写）。

## [0.10.1] - 2026-12-05

> 补记：以下 F4 验收波原误留在 `[Unreleased]`，实际随 0.10.0 系列交付，此处单列以免与 0.11.0 混淆。

### Tier C F4 浏览器走查 + 可访问性 + 体积门复核（2026-12-05，前端整链验收；设计正典 = TierC-00 §五「浏览器走查」行 + TierC-04 §八/§十/§十一/§6.1/§十四）

- **26 步浏览器走查**（04 §八）+ **§十 可访问性逐条** + **§6.1 体积门三道**：隔离实例（`MUSESPIRAL_HOME`→`/tmp`、`chat_fn` / 图像传输 / `edge_tts` 全桩、零出网零计费）。证据 = `docs/项目方案/musespiral/TierC-浏览器测试-F4-2026-12-05/`（`walk.py` + `walk_steps.py` + `walk-result.json` + 截图 + `audit-report.json`）。
- **走查暴露 F0–F3 前端与 C0–C5 后端的系统性契约不一致，本波就地修复**（见 TierC-04 §14.1 #11–#14）：`/api/book` 的 `tree`/`stats` 形状、`/api/book/node` 的 `node_id`/`meta`、`POST /api/book/{node/save,snapshot/create,node/apply,node/move,node/update,node/create,create,import}` 的字段名与 `confirm`/`slug`、`storyboard/{render,animatic}` 的 `dry_run` 补 `confirm`；`cm6_shell` 组合输入期不再标脏/存盘（§八 #5）；导入 TXT 改工作区相对路径（契约 §3.29 的 `source.type=txt` 只收 path）。
- **体积门复核并回填 §6.1**：首屏 / 单视图 / 块三道全绿；`book.css` 因 §十⑦ 字号下限覆盖（`#view-book --fs-micro→12px`）按「实测 × 1.2」重定档 6,144→7,402（`tests/test_book_ui.py` 同步）。
- **无新增依赖、无新路由 / 无新 job kind / 无新 `TASKS`**（F4 纯前端验收波；注册表计数锁不变）。

## [0.10.0] - 2026-12-05

**Tier C「书稿树与创作台」后端 Wave C0–C5 + 前端子轨 F0–F3。** 设计正典 = `docs/项目方案/musespiral/musespiral-TierC-00-总控与Core最小原语-2026-12-04.md` 与 01–04 篇。**本段仅预备版本号 0.10.0（`pyproject.toml` / `musespiral/__init__.py` / 本文件三处；`studio/ui.html` 底栏版本随 `build_ui.py` 注入），未发布、未打 tag、未推上游**（发版为人工闸）。F3（前端衍生页签）与 F4（浏览器走查 / 体积复核）**已落**（F3 见下「Tier C F3 衍生页签」；F4 见上方 `[Unreleased]` 节）。

### Tier C 注册表终值（C0–C5 收口对拍，2026-12-05；对拍 00 §3.4）

| 注册表 | Tier C 前 | 终值 | 对拍 |
|---|---|---|---|
| GET 路由 | 65 | **78** | `scripts/route_manifest.py` `get_route_literals` 78 = `CONTRACT_GET_EXACT` 78 |
| POST 路由 | 110 | **143** | `CONTRACT_POST_EXACT` 143 = `_ACTION_ROUTES` 139 + 二进制旁路 1 + `POST_DYNAMIC_SURFACE` 3 |
| job kind | 24 | **35** | `jobs/store.py::KINDS` 35 |
| `TASKS` | 34 | **40** | `infra/ai/profiles.py::TASKS` 40 |
| `DIALECT_SCAN_FILES` | 15 | **21** | `tests/test_architecture.py` 常量元组 21 |
| MCP 工具 | 8 | **14** | `commands/mcp/tools.py::TOOL_DEFINITIONS` = `_HANDLERS` = 14 |
| Studio 视图 | 13 | **14** | `scripts/build_ui.py::EXPECTED_VIEWS` 14（含 `book`） |
| TTS 音色 | 7 | **14** | `core/tts/voice.py::VOICES` 14 |

- 口径差说明：`route_manifest` 的 action 字面量 = **140**，比 POST 终值 143 少 **3**——正是三条动态段占位 `/api/pipelines/runs/<run_id>/{adopt,discard,regenerate}`（由 `POST_DYNAMIC_SURFACE` 承载、按既有约定不入静态自省脚本），`CONTRACT_POST_EXACT` 已含之；非漂移。
- 终值号沿革：C6 收口批先记 **77 / 142 / 34**（`[实测: route_manifest → GET 字面量 77 | action 字面量 139 | 并集 212]`）；随后 **F3 后端数据面**（见下「Tier C F3 后端数据面」）再 +1 GET（`/api/book/derive/file`）+1 POST（`/api/book/storyboard/animatic`）+1 kind（`fiction_animatic`），终值升至 **78 / 143 / 35**（`[实测: route_manifest → GET 字面量 78 | action 字面量 140 | 并集 214；KINDS 35]`）。

### Tier C C6 收口（2026-12-05，后端收口；设计正典 = TierC-00 §五/§八）

- **终值对拍**：注册表八项与 00 §3.4 逐项相等（见上表）`[实测: .venv/bin/python scripts/route_manifest.py → GET 字面量 78 | action 字面量 140 | 并集 214；.venv/bin/python -c 计数 CONTRACT_GET_EXACT/CONTRACT_POST_EXACT/KINDS/TASKS/DIALECT_SCAN_FILES/TOOL_DEFINITIONS/_HANDLERS/VOICES/EXPECTED_VIEWS]`；C6 收口本波**零后端增量、零新测试**（C6 当时对拍 GET 77 / action 139 / 并集 212；其后 **F3 后端数据面**再 +1 GET/+1 POST/+1 kind，见下节）。
- **文档回写**：`mdpub-API契约-2026-11-16.md` 增 **§3.29 书稿树与编译**（C0–C1、C3）/ **§3.30 Codex · 伏笔 · POV · MCP**（C2、C4）/ **§3.31 IP 衍生**（C5）；五篇设计文档各「实施回写」节回填（00 §八终值对拍 + C5/C6、01 §九补 C0/C1/C3、02 §十一补 C6 终值、03 §九填 C5、04 §十四补 F3/F4 状态并更正 §4.4 `?source_node=` 笔误为 `?node=`）。
- **F3 / F4 落地后复跑（2026-12-05）**：F3（`683d97eb4`）与 F4（`dabf20b59`）在本段初稿（`a403cfe30`）之后落地，故本轮（C6 复跑）补齐：**03 §0.4 / §5.1 / §5.2** 补登 animatic（独立端点 `storyboard/animatic` + `derive/file`、服务文件 `animatic_service.py`、验收 #21–#26）、§九 #7 的「F3 / F4 未落」按实况更正；**00 §3.4** 表下补「与设计初值的差异」条（三处 F3 增量）；**CHANGELOG** 补 `Tier C F3 衍生页签` 条并更正本段抬头 F3 / F4 状态。
- **版本预备**：`pyproject.toml` / `musespiral/__init__.py` / 本文件 三处置 **0.10.0**（本文件标题 `[0.10.0] - Unreleased`）；**不做发布动作**（不打 tag / 不推上游 / 不上 PyPI）。
- **门禁**：由编排层在提交后统一运行全量门禁（Python 3.13/3.10 全量、前端、壳构建、体积、架构、许可、类型、出口单一性、路由对拍）。

### Tier C F3 后端数据面（2026-12-05，后端补；设计正典 = TierC-00 §3.4/§4.1 的「animatic」条与 TierC-03 §2.4，偏离记录见 TierC-04 §14.1 #8–#10）

- **衍生字节流（`GET /api/book/derive/file`）**：关键帧图片字节流，`kind=preview`（预览区 `~/.musespiral/media_preview/keyframes/<node>/`，24h TTL）或 `kind=asset`（已确认帧 `derive/<node>/assets/<shot>.png`）；三道门沿既有 `/api/media/preview` 纪律（参数形状/路径穿越/扩展名+魔数复核），不发 immutable 缓存头。GET 77→**78**。
- **动态分镜预览（`POST /api/book/storyboard/animatic`）**：`dry_run` 出零费用计划；真跑须 `confirm` → job `fiction_animatic`（`services/fiction/animatic_service.py`：只拼**已确认**关键帧 + Pillow 烧字幕帧 + `infra/video_encode.py` 拼装 + ffprobe 验收，音轨只叠**行级缓存命中**台词音、绝不触发 edge-tts）。POST 142→**143**、`KINDS` 34→**35**。
- **衍生清单扩面（`GET /api/book/derive` 只增字段）**：除既有按章摘要外，逐章附整张分镜表（`storyboard.board`，逐镜脱敏为 preview/asset 布尔可用性）+ 书级 `audiobook`（cast 表 / script 逐行 / 章节进度 / 产物路径）；既有字段逐字节保留、不新增路由。
- **偏离**：契约 §3.31 原把「动态分镜」并入 `/api/book/storyboard/render`；本批立为独立端点（`/api/book/storyboard/animatic` + `derive/file`），记 TierC-04 §14.1 #8–#10。`capabilities.py::CAPABILITIES` 同步（`routes_get` +1 / `routes_post` +1 / `jobs` +1）。
- **测试**：`tests/test_animatic.py`（4）同批补（具名锚 `fiction_animatic` + 两新端点注册面 + 能力清单声明）；全部零出网零计费、静态注册面断言、零源码字符串锚。

### Tier C F3 衍生页签（2026-12-05，前端子轨；设计正典 = TierC-00 §4.2 + TierC-04 §4.6-C/D + §六；后端 = C5 / F3 后端数据面已落地）

- **衍生块（`frontend/src/views/{book_derive,book_storyboard,book_audiobook}.ts` + `book_derive.css`，独立懒加载块）**：点「衍生」页签才装载，对接 C5——分镜表（镜号 / 景别 / 人物 / 画面描述 / 台词，可手工改并保存）/ 关键帧审片（计划对话框 → 逐镜待审缩略图 →「确认 / 重抽 / 跳过」+ 调用计数）/ 动态分镜（至少一镜确认后「合成动态分镜」可用）/ 台词归属 / 多声线有声书工作台。
- **与契约对齐**：`storyboard/{render,animatic}` 的 `dry_run` 补 `confirm`（F4 走查修复，见 TierC-04 §14.1 #11）。
- **测试**：`frontend/tests/book_derive.test.ts`（19）纯函数锁；全部零出网零计费（传输层桩）。本 Wave **零后端增量**（路由 / `KINDS` / `TASKS` 计数锁不变；F3 后端数据面另计，见上「Tier C F3 后端数据面」）。

### Tier C F2 设定/伏笔/提案三页签 + POV 批注 gutter + 定稿重开对话框（2026-12-05，前端子轨；设计正典 = TierC-00 §4.2 + TierC-04 §4.4/§4.5 #4–5/§4.6-B/§七，行为契约 = TierC-02 §三/§四/§五，后端 = C4 已落地面）
- **右栏「设定 / 伏笔 / 提案」真数据面（`frontend/src/views/book_panels.ts`，独立块）**：设定 = 类型筛选 chips（全部 + 7 类带计数）+ 列表行（名称 / 重要性 / 本章提及数）+ 实体卡（字段 kv / 按章 progressions / 禁写词 / 补充描述）+「出场矩阵」开关 + 实体卡增改删对话框（`codex/save` 带 `base_revision` 乐观锁 409、`codex/delete` 两段式确认；「生成立绘 / 发布为素材」按 §4.4 挂 F3 禁用态）；伏笔 = 告警区（逾期红条 +「这是故意的」→ `hooks/save` 写豁免键 `hook:<id>:overdue` + 理由；豁免后灰条；临近回收蓝条）+ 手写 SVG 时间带（横轴章、每条色带埋设→预计回收、触碰章空心点、现在线；>40 条只画活跃与逾期）+ 列表卡（id / 标题 / 九态徽章 / 埋设与预计回收章 / 关联实体 / 推论 / 编辑→`hooks/save`）；提案 = 未定稿空态（「定稿后自动抽取」+「定稿这一章」）/ 抽取中（「用了 1 次 AI 调用。结果只是提案，不会自己写进设定」）/ 待裁决（「N 条待裁决」+ 高置信多于 1 条时「采纳 N 条高置信」+ 逐条类型徽章 / 内容 / 原句引用+「定位」跳回正文 / 置信度 / 采纳 / 丢弃）/ 已处理折叠 / stale 显示「正文已改，这条已作废」不可采纳 / 全 stale「正文已改，N 条作废」/ 抽取失败「正文已定稿，设定未更新」。
- **硬性点落地**：批量采纳**只收高置信**（`confidence ≥ 0.67` 且非 conflict 且仍 pending，Human-in-the-Loop 00 裁决 D3；未采样 null 不算高）；stale 条目无采纳按钮；豁免键不含措辞与章号（02 §4.3）；豁免按钮逐字「这是故意的」；提案原句「定位」在当前正文里 `indexOf` 原句 → `jumpToLine`，找不到如实提示「原句已不在当前正文里」。
- **POV 批注 gutter（`book_desk.ts` 接线）**：状态行「视角审计」按钮走**零费用** `GET /api/book/pov/audit` → `setAnnotations()` 进 CM6（正文行红波浪 `text-decoration: wavy` + 行号位红色 `!`；`severity=warning` 走琥珀），悬停/点击显示违规码与原因（`onSelectAnnotation` → 跳行 + 内联消息）；场景与上下文页签追加审计卡（逐条 `[码] 第 N 行` + 原因 + 原句 + 「定位」+ 未设防场景如实列出 + 「本章账本覆盖 N 条事实」）；「让模型再审一遍」是计费 `POST pov/audit_llm`（job `fiction_pov_audit`），**按钮旁逐字「将发起 1 次调用」**，完成合并 LLM 发现（去重）并如实报「N 条锚不上原文被丢弃」；改正后再审计清零（重跑覆盖批注）。审计只产批注不改稿。
- **定稿前检查 / 重开影响分析对话框（`book_panels.ts` + `ui.views/book.html` 头部按钮）**：#4 定稿前检查四项三态行（场景围栏闭合（`SCENE_UNCLOSED` 红叉**阻塞**、主按钮禁用并写明原因）/ 未写的拍（warn，不阻塞）/ 未裁决候选稿（warn）/ 视角审计状态（未审计 warn、有发现 warn、无发现 ok + 账本覆盖数）+ 说明「定稿会做三件事…最后一步用 1 次 AI 调用，结果只是提案」→ `book/finalize` → job `fiction_extract` → 只读 + 提案页签「抽取中」→ job 完成重取提案；#5 重开影响分析 GET `reopen/impact` 先行呈现六类中有数据的那几类（已采纳设定变更 / 本章推进伏笔 / 知识事件 / 时间点 / 下游节拍 / 衍生物标过期）+ 说明「重开前自动存快照。再定稿时只对改动的段落重新抽取」→ `book/reopen`；两个对话框默认焦点都落**取消 / 安全项**（Esc 取消、焦点回归触发元素，Tab 焦点陷阱）。
- **事件订阅（`sse.on`，destroy 全退订）**：`book.node_locked`（置只读 + 提案页签待刷新 + 树刷新）/ `book.node_reopened`（置回可编辑 + 受影响提案标 stale + 衍生页签标过期）/ `fiction.patch_applied`（设定 / 伏笔 / 提案三页签标待刷新，切到即重取）；`book.node_changed` / `book.tree_changed` / `fiction.candidate_ready` 沿用 F0/F1。
- **体积门处置（04 §6.1 既定路径）**：F2 交付后 `book_desk` 块 gz 27,860 > 24,576 —— 按 §6.1「把右栏页签拆成独立块并与 book_desk 同批 `Promise.all` 装载」拆出 `chunks/book_panels-*.js`（`book_desk.ts` 值面改 `await import('./book_panels')`、类型走 `import type`；`views_registry.loadBookDesk` 预装两块）。实测：`book_desk` gz **17,887** / 门 24,576、`book_panels` gz **11,785** / 门 24,576、块 CSS gz **3,186** / 门 6,144、`book.js` raw 21,693、`book.html.js` raw 1,350、`book.css` raw 6,135（零改动）、`app.js` gz 9,452 / 门 9,719、`core.js` raw 90,915 / 门 91,063、`compose.js` 40,764 **零增量**。`tests/test_book_ui.py::test_f0_byte_profiles` 的块遍历按 §6.1 原文放宽为 `chunks/book_*.js`/`.css`（新块同样受门）。
- **测试**：`frontend/tests/book_panels.test.ts` 新增 **16** 条纯函数锁（置信度分档与批量白名单、五种提案摘要、原句定位、九态徽章、豁免键与命中、列表卡副行、时间带几何与 >40 裁剪、审计批注映射（role=pov_auditor / 行夹取 / source 标注）、定稿四项三态归并含阻塞判据、重开六类归并、矩阵三态互斥折叠）。前端 vitest 53→**69**；`tests/test_book_ui.py` 字节档遍历放宽后仍绿（74 passed，含 build_ui）。POV gutter 走既有 `setAnnotations`（零新增依赖）、审计零费用、模型二遍与定稿抽取测试零出网零计费。
- **集成收口的真实数量（本 Wave 零后端增量，复核时点）**：后端 GET 字面量 **77** / action **139** / 并集 **212**（`scripts/route_manifest.py` exit 0）；`KINDS` 30、`TASKS` 38、`DIALECT_SCAN_FILES` 19（C4 已落地，F2 直接消费，零改动）。

### Tier C C4 账本·抽取·伏笔·POV·定稿重开（2026-12-04，后端 Wave；设计正典 = TierC-00 §3.4/3.7 + TierC-02 §三/§四/§五/§六 + TierC-01 §2.5）
- **伏笔注册表 `core/fiction/hooks.py`**（纯函数零 LLM）：宿主三态（`open|resolved|dropped`）+ **九态派生**（判定顺序前者压过后者：`dropped` 压过一切 → `resolved/mis_resolved`（五项校验：payoff 存在 / 回收章存在 / 不早于埋设 / 不在未来章 / 引用属本书）→ `planned` → `abandoned`（≥40 章无事件，排前）→ `overdue`（≥12 章无事件或已过 target）→ `advanced` → `reinforced` → `planted`；派生态**随时重算不落盘**）；三类告警 `HOOK_OVERDUE / HOOK_MIS_RESOLVED / HOOK_FORECAST`，**豁免键不含措辞与章号**（`hook:<id>:<code>`）——改文案、过章节不复活告警；判据缺一半就不判（无 target 不预报）。宿主记录读写 `services/fiction/hooks_service.py`（`hooks/save` 含显式 dropped；payoff 采纳 → 宿主态置 resolved）。
- **章后抽取 `services/fiction/extract_service.py`**（job `fiction_extract`）：**模型侧零写入通道**——抽取只写 `state/patches/`（提案）与 `state/summaries/`（章末摘要，只作记忆层）；确定性校验 `core/fiction/extraction.py::validate_extraction`（quote 逐字锚定 `UNANCHORED_QUOTE` / 实体必须存在或同批 new_entities / **未出场实体丢弃** / replace 目标自快照后已变标 `conflict` 默认不勾选）；严格模式 `extraction_samples: 3` 取 ≥2 次一致（`majority_consensus`）。**采纳是唯一真值路径**（`patch/adopt`，单事务）：① 复核（重算 `base_state_hash` + 来源章 `text_hash` **双陈旧检查**，任一不符整批标 `stale` 零覆盖）→ ② 卡快照入池 → ③ 应用（卡字段+progression / 建卡默认 detect / 知识事件入 `knowledge.jsonl` / 伏笔事件 / 时间线）→ ④ 标 applied → ⑤ 同一把书锁内原子落盘 → ⑥ 先落盘后发 `fiction.patch_applied`。中途失败按内存副本逐字节回退、已标记条目标 `superseded`（**回滚不删行**）。`patch/discard` 只改状态不动设定。同书单抽取 job（409）。
- **POV 防火墙 `core/fiction/pov.py` + `services/fiction/pov_service.py`**：确定性审计第一遍（零 LLM 纯读，GET `/api/book/pov/audit`）判 A1–A5 / B1–B3 / C1 + 场景级 `MISSING_POV`（未设防不做知识过滤）/ `SCENE_BAD_POV`；**B 组以账本为唯一数据面——账本未记录的事实不判**，并如实返回「本章账本覆盖 N 条事实」；批注与编审批注同构（`role=pov_auditor`）。LLM 二遍（POST confirm + job `fiction_pov_audit`，计费）只审 A5 确认 / A6 / B4 / C2 / D，第一遍结果内联进提示词，输出锚不上即丢。审计只产批注不改稿。
- **定稿与重开 `services/book/lifecycle.py`**（`services/book` 不 import fiction——依赖注入表）：finalize 五步（①预检树零 error + 围栏零未闭合 + 候选数只提示 ②快照 ③置锁 `locked_at/locked_sha` —— **②③同锁**；④经 `enqueue` 注入提交 `fiction_extract`（只引用 kind 字符串），失败只报 `extract_error` 不回滚 ②③；⑤落盘后 publish `book.node_locked`）；reopen（自动快照 → 回 `revising` → 清 locked_* → 经 `mark_stale` 注入把本章 pending 提案标 stale → publish `book.node_reopened`）；`reopen_impact` 纯读六维（提案 / 伏笔及后续触达章 / 知识事件 / 时间线 / 下游节拍提及 / derive 标 stale），经 GET 先于 confirm 呈现。
- **MCP 6 只读工具（`commands/mcp/tools.py`，8→**14**）**：`book_list` / `book_tree` / `book_read_node`（围栏原样）/ `book_context`（POV 过滤后的 ContextBundle 含 manifest）/ `codex_query`（装配裁剪的查回通道，不变量 I4）/ `hooks_list`（宿主态+派生态+告警）。**没有写入类工具**——外部编辑器直改正文，设定与伏笔写入只走 Studio 作者动作（枚举测试锁）。`--read-only` 下全部可用。
- **能力清单 `core/fiction/capabilities.py::CAPABILITIES`**（00 §2.1 机器门）：`view/routes_get/routes_post/jobs/tasks/mcp_tools/events` 与实际注册面逐项相等（测试 = `test_mcp_fiction.py::test_capabilities_registry_matches_reality`；书源域的 `/api/book/{info,toc,original,chapter,search}` 与 `book_search/book_fetch` 虽带前缀但属 R0/R3 批，不在本包清单）。
- **Studio 端点（契约 §3.30）**：GET +4（`hooks` / `patches` / `pov/audit` / `reopen/impact`，72→**76**）、POST +6（`patch/{adopt,discard}`、`hooks/save`、`pov/audit_llm`、`finalize`、`reopen`，128→**134**）。`KINDS` 28→**30**（`fiction_extract`/`fiction_pov_audit`）、`TASKS` 36→**38**、`DIALECT_SCAN_FILES` 17→**19**（`extract_service.py`/`pov_service.py`）。
- **测试**：新增 `tests/test_hooks_registry.py`（14）、`test_fiction_extract.py`（13）、`test_pov_audit.py`（14）、`test_mcp_fiction.py`（6）、`test_book_lifecycle.py`（7），共 **54** 条，覆盖 TierC-02 §7.2 #12–22、#24 与 TierC-01 §5.2 #7–8。全部零出网、零计费（`chat_fn` 传输桩返回纯字符串）、tmp_path 隔离、零源码字符串锚。

### Tier C C5 IP 衍生（2026-12-04，后端 Wave；设计正典 = TierC-00 §3.4/§3.7 + TierC-03 §一–§四）

- **叙事分镜模型与首帧提示词确定性编译（`core/fiction/drama_board.py`）**：分镜 schema（镜头 id `SHOT-<node_id>-<三位序号>` 稳定、作废不复用；`shot_size` / `cast` / `ref_kind` / `source_span` / 台词 `adaptation_added`）、`validate_board`（`SHOT_DUP_ID` / `SHOT_UNKNOWN_CAST` / `SHOT_DIALOGUE_UNANCHORED` / `source_span` 越界）、`compile_keyframe_prompt`（同一输入两次逐字节一致；输出含 `style_lock` 与在场每角色的 `lock_words` 原字；`CU` 镜不含地点陈设；**不含调度术语**「反打/轴线/越轴」）。
- **拆镜 / 关键帧 / 动态分镜（`services/fiction/{storyboard,keyframe}_service.py`）**：拆镜走 `chat_policed(task="fiction_storyboard", cache=False)`，产物只写 `derive/<node_id>/{storyboard.json,csv,subtitles.srt}`，**正文 sha 不变、零图像费用**；分镜表已有则结果进新版本文件（`candidate:true`）不覆盖；章非 `locked` / 正文已变 → 落盘前 `JobFailure`（`stale:true`，不自动重生成）。关键帧生成 job `fiction_keyframe`：`dry_run` 先出**零费用计划** `{shots, calls, refs, missing_assets}`（缺资产镜不计 `calls`，不降级硬出）；真跑需 `confirm` + `max_calls`（缺省 12，计划超限 400）；确认即拷入 `derive/<node_id>/assets/<shot_id>.png`（预览区 24h GC 后仍可读）；重抽是显式动作（单镜 job，`calls` +1，**无自动重试路径**）。
- **台词归属三层（`core/fiction/speaker.py` + `services/fiction/speaker_service.py`，job `fiction_speaker`）**：①确定性解析（「X 道：“…”」说话人零 LLM）②基线（双人场无线索按轮替、三人以上 `unknown`）③LLM 只送 `unknown` 与低置信行（返回别名表外名字 → `unknown`、`evidence` 非本场子串即丢）；人工指认写回 `speaker_source:"human"`，重跑不覆盖；`split_for_tts` 按句切分、跨段对白合并、多字节安全。
- **多声线有声书（`core/tts/{voice,script}.py` 扩展 + `core/fiction/audiobook_plan.py` + `services/fiction/audiobook_service.py`，job `fiction_audiobook`）**：音色白名单 **7→14**（普通话 6 + 方言 2 + 粤语 3 + 台湾 3）+ 开放 `pitch`（本仓上限 `PITCH_MAX_HZ=50`，缺符号的 `15Hz` 拒）；行级缓存键 = `sha1(voice, rate, pitch, volume, 归一化文本)`（同键只合成 1 次、改一字只重合成该行）；TTS 并发 2、间隔 ≥0.35 s（`services/publish/tts_service.py::synthesize_line`，全仓唯一 `import edge_tts` 仍在此）；FFMETADATA 转义（`\ = ; #` 与换行）；经 `infra/video_encode.py::{concat_audio_with_gaps, mux_m4b, probe_duration}`（唯一 ffmpeg 出口）封装 M4B；每章发 `fiction.audiobook_progress`；缺 ffmpeg → `MISSING_TOOL` 可读错误（行合成与缓存仍可用）；连续 3 次 `NoAudioReceived` → job `rate_limited`（非 `failed`），出网调用数恰为 3。固定披露行：语音来自 edge-tts（非官方接口），稳定性与商用授权不保证。
- **Studio 端点（契约 §3.31）**：GET +1（`/api/book/derive`，76→**77**）、POST +8（`storyboard/{build,save,render,approve}`、`audiobook/{speakers,script/save,cast,render}`，134→**142**）。`KINDS` 30→**34**（`fiction_storyboard`/`fiction_keyframe`/`fiction_speaker`/`fiction_audiobook`）、`TASKS` 38→**40**（`fiction_storyboard`/`fiction_speaker`）、`DIALECT_SCAN_FILES` 19→**21**。`capabilities.py::CAPABILITIES` 同步（`routes_get` +1 / `routes_post` +8 / `jobs` +4 / `tasks` +2 / `events` +2）。
- **旁及（非 §5.1 具名、为设计所必须）**：`services/fiction/derive_gate.py` 新增（`DeriveBusyError` → 409，Q5 同书单衍生 job）；`jobs/runner.py` 新增 `JobPaused`（→ `rate_limited` 非失败终态）；`musespiral/services/tts_service.py` 门面 re-export（`synthesize_line`/`TTSRateLimitError`/`normalize_pitch`）。
- **测试**：新增 `tests/test_drama_board.py`（9）/ `test_keyframe_service.py`（7）/ `test_speaker_attribution.py`（7）/ `test_audiobook.py`（6）/ `test_derive_api.py`（9），共 **38** 条，覆盖 TierC-03 §5.2 验收 #1–20；`tests/test_tts.py` 白名单锁 7→14、`test_cli_snapshot.py` tts help 快照 7→14。全部零出网零计费（`chat_fn` 桩 / 图像传输桩固定 PNG / `edge_tts` 假件）、tmp_path 隔离、零源码字符串锚。偏离与待追认见 TierC-03 §九。

### Tier C F1 节拍工作台前端（2026-12-04，前端子轨；设计正典 = TierC-00 §4.2 + TierC-04 §4.3/§4.4/§4.6-A/§五，后端契约 = C2/C3 已落地面）
- **写作台块新增 `frontend/src/views/book_beats.ts`**：场景条（`role=tablist`，`s02 对坐 · 1,180 字`，字数口径镜像 `count_chars`）、节拍步进条（芯片 flex-wrap 换行不滚动，已写绿 / 起草中蓝边 / 待写灰；空表时「AI 起节拍」主按钮并写明 1 次 AI 调用，有表时收为次按钮——结果进候选区不覆盖现有表）、节拍工作区（幽灵段落卡 / 扩写进行态 / 候选稿卡）、右栏「场景与上下文」真数据面（场景卡 + 围栏属性编辑、预算条、九层清单、已隔离、刷新预览 / 看完整提示词）、对照采纳宽对话框（左「现在（上一段结尾）」右「采纳后新增一段」`<ins>`，默认焦点「再想想」）。
- **与 C3 真后端对接（`book_desk.ts` 收口）**：`GET /api/book/beats`（绑定三态驱动幽灵段落）→ `POST /api/book/beats/generate`（job `fiction_beats`）→ `POST /api/book/expand`（job `fiction_expand`；进行态按钮逐字「取消（已发起的调用仍会计费）」，`/api/jobs/cancel` 丢弃式取消；同章单 job 期间其余「扩写」置灰，409 给指向性文案）→ `POST /api/book/node/apply`（hunk 形状同 `article/apply` + `base_sha256`；成功经 **`applyExternalChange`** 写入编辑器，不进 CM6 撤销栈）→ `POST /api/book/expand/discard`（采纳后也调它收候选卡，契约 §3.29.2 注）；刷新后经 `GET /api/book/node` 的 `candidates` 复原未裁决候选卡；`fiction.candidate_ready` SSE → 轻量刷新（不动编辑器）。上下文预览 `GET /api/book/context`，**预算条数字 = 前端对各层 `used` 求和**（不取 `manifest.used`）；分层清单一句说明含弹性序 ①②③ / 永不丢弃 / 收缩档 / trimmed 条数；「看完整提示词」文本镜像 `expand_service._context_section`。
- **呈现偏离（TierC-04 §14.1 #2 已回写）**：幽灵段落与候选卡是编辑区上方「节拍工作区」卡片而非 CM6 widget 装饰——`cm6_shell.ts` 不在 F1 文件归属表（00 §4.2）、无扩展注入点；五步交互可用性与契约一致性不受影响。F0 的一处缺陷顺带修正：右栏页签切换此前只写 hash 不重绘（`book_desk.ts::panelOpts` 现改为状态 + hash 双更新）。场景卡「编辑」写回围栏行走 `applyExternalChange` 后照常自动保存。
- **F0 遗留补回（04 §十四偏离 #1，C1 已落地）**：`ui_src/views/book.js::bkDlgCompile` 接通 `POST /api/book/compile` → `waitForJob` → 产物路径提示；预检阻塞时主按钮禁用 + 原因 title；删除 `ponytail:` 注释；`CONTRACT_PATHS` 登记 `/api/book/compile`（口径注释同步 +2 GET +3 POST）。
- **测试**：`frontend/tests/book_beats.test.ts` 新增 20 条纯函数锁（芯片状态映射、字数口径镜像、预算求和与百分比、分层说明、契约检查 4 项口径、禁写词泄漏、候选摘要、锚点定位与 insert hunk 构建、围栏属性往返、完整提示词文本镜像 `expand_service`）；`tests/test_book_ui.py` 新增编译对话框 node 垫片用例（预检三态行、confirm 请求、产物 toast、阻塞禁用）。体积实测：`book_desk` 块 gz 15,031 / 门 24,576、块 CSS gz 2,300 / 门 6,144；全部零出网零计费。

### Tier C C3 节拍与按拍扩写（2026-12-04，后端 Wave；设计正典 = TierC-00 §3.7/§四 + TierC-01 §四）
- **Beat 契约 `core/fiction/beats.py`**（纯 dataclass + 纯函数，零 I/O）：`Beat` / `BeatSheet` 双向 YAML（键序稳定、空字段省略）、`validate_beats` 四契约检查（id 唯一 / `target_chars > 0` / `hook_refs` 指向存在的伏笔——注册表由服务层注入，core 不认识伏笔 / `handoff_to_next` 非空时下一拍必须存在）、`binding_status`（`bound` / `empty` / `unbound`——`empty` 即前端幽灵段落的判定面）、`merge_by_target` 按目标字数合批（供「一次扩多拍」减调用次数，不改变单次字数上限）。
- **AI 起节拍 `services/fiction/beats_service.py`**（job `fiction_beats`）：输入 = 章节蓝图 brief（请求 > 既有表 > 节点提要）+ 卷提要 + 上一章末拍 handoff + **C2 装配器输出的 POV 过滤上下文整体**；走 `chat_policed(task="fiction_beats", cache=False)`（治理层：预算 → 记账）。网关无 JSON mode——prompt 约定 YAML 围栏 + 宽容解析，解析/校验失败**降温重试一次**（0.6→0.3），再失败 job failed 且 `result.raw_output` 留存原始输出（截 20k）。产物只写 `beats/<node_id>.yaml`、**正文文件字节不变**；已有节拍表 → 结果进 `state/candidates/<node>-beats-<ts>.yaml` 对比替换，不覆盖作者手写的表；同章并发 → 409。
- **按拍扩写 `services/fiction/expand_service.py`**（job `fiction_expand`）：**字数闸** `sum(target_chars) ≤ book.yaml::fiction.expand_max_chars`（缺省 1,200、可调、硬顶 3,000）——超限提交期 400 且**零 LLM 调用零 job**（「拒绝一键整章」的机器化表达）；单位 = 1–N 个 `todo`/`drafting` 拍（`done` 须显式 `rewrite`，`dropped` 拒绝），每拍一次调用、一份候选。固定节序提示词 ①场景上下文（**C2 装配器 ContextBundle 整体**——扩写服务自己不拼任何设定/风格文本）②节拍契约 ③输出协议。候选落 `state/candidates/<node>-<bid>-<ts>.md` + `.json` 元数据 `{node_id, bid, model, chars, checks}`，**不直写正文**；落盘后发 SSE `fiction.candidate_ready`（00 §3.7）。确定性后检（零 LLM）：`must_include` 字面命中 / `must_not_include` 零命中（命中红标「泄漏风险」）/ 字数 `±30%` / `score_slop()` 分档 / `hook_refs` 关键词命中。回调落盘前校验章仍 `drafting`/`revising` 且 sha 未变（五问 Q2）。**取消 = 丢弃式**：协作式取消（逐拍调用界生效），已发出的调用不中断、费用如实入账且文案写明「已取消，但本次调用已计费」。同章并发 → 409。
- **丢弃候选 `expand/discard`**：候选稿 `.md`+`.json` 移入 `state/candidates/discarded/`（按节点滚动保 5 份）；正文与节拍表字节不动；不存在 404。`GET /api/book/node` 新增 `candidates[]`（未裁决候选的元数据 + 正文，刷新复原候选卡）；`GET /api/book/beats`（新读面）返回节拍表 + 每拍 `binding` + 校验 issues + 候选节拍表清单。
- **Studio 端点（契约 §3.29.2）**：GET +1（`/api/book/beats`，71→**72**）、POST +4（`beats/{save,generate}`、`expand`、`expand/discard`，124→**128**；`beats/save` 无 confirm——落盘前校验零 error 即闸门）。`KINDS` 26→**28**、`TASKS` 34→**36**（`fiction_beats` / `fiction_expand`）、`DIALECT_SCAN_FILES` 15→**17**。
- **测试**：新增 `tests/test_book_beats.py`（33），覆盖 TierC-01 §5.2 验收 #14–18、18a（场景/锚解析与 POV 回落链、绑定三态、validate 四契约、起节拍正文不变与重试留痕、字数闸零 LLM、候选落盘与泄漏红标、丢弃 404/保 5、Q2 落盘闸、取消两态、job 端到端）。全部零出网、零计费（`chat_fn` 桩 + 语义召回 `available=False`）、零源码字符串锚。

### Tier C C2 实体原语与装配器（2026-12-04，后端 Wave；设计正典 = TierC-00 §2.1–2.2 + TierC-02 §一、§二）
- **Core 实体与风格记忆原语 `core/entities/`**（`model` / `alias` / `knowledge` / `progressions` / `salience` / `context`，纯函数、mypy 零错、标识符不含小说词表）：实体卡（七种固定类型 + 字段四型 + 字段级 `ai: always|never` + 作者笔记 `notes` 永不进上下文 + `extra` 通用承载领域旗标）；别名索引按**最长匹配**命中（中文无词边界，不做全词匹配；拉丁名走词边界，`case_sensitive` 只管大小写折叠），`exclusions` 抑制误命中，同一别名属多张卡记 `AMBIGUOUS_ALIAS`；知识作用域三档四态（`fold` 按游标现算不缓存，`actionable_known` / `known_by` / `reader_knows`，「未定义 ≠ 不知道」）；Progressions 时间维折叠（`replace` / `addition`，引用已删场景记 `ORPHAN_PROGRESSION` 不猜位置）；召回排序（钉选 → 结构位 → 直接命中 → 关联 → 递归 ≤2 跳，`prevent_recursion` 的正文不触发递归，直接命中恒在递归之前）。
- **通用分层预算管线 `core/entities/context.py::assemble`**：层由调用方声明（`LayerSpec{key, provider, cap, min_chars, shrinkable, never_drop}`），核心只算预算、定收缩顺序、出 manifest。**装配超预算返回 `overflow: true` 并带各层占用，绝不静默截断**；provider 自行超出上限即抛错（裁剪必须由 provider 完成并把被裁条目写进 `trimmed`，不变量 I4「凡被裁剪的内容，模型必须能查回原文」）；字数口径 = 非空白字符数。
- **九层的 fiction 侧声明 `core/fiction/context_layers.py`**（注入 Core，Core 因此不认识「视角」）：九层上限与收缩属性、收缩顺序 `recent → places → cast`、角色卡五级降级（`name / identity / status / speech` 永不丢）、可执行下限默认 1,390、装配期可见性过滤 `visibility_filter`（他人私有认知 drop · 自己的错误信念 keep_with_ban · `canon` 进 · `author` 档不进 · **未设视角则不做知识过滤**）。出场矩阵 `core/fiction/presence.py::presence_matrix`（pov > present > mention 三态互斥，零额外存储）。
- **Service `services/fiction/`**：`codex_service`（实体卡读写，`codex/index.json` 可重建缓存，`base_revision` 乐观锁，删除前先留快照、仍被引用则拒绝；卡快照池 `state/snapshots/codex/<id>/`）；`recall_service`（语义召回条件层，走既有 `infra/embedding`，**Ollama 不可用时整层显式 `unavailable`**，无 lore 卡时不探测不触网）；`context_service`（九层绑定真实数据 → `assemble` → manifest 落 `state/last_context.json`）。`services/voice_service.py::load_voice_profile` 新增 `scope_path`：书级 `style.md` 覆盖合并全局档案（头部 `persona` / `slop_threshold` 覆写，正文为补充指令；唯一注入口仍是 `style_block`）。
- **Studio 端点（契约 §3.30）**：GET +2（`/api/book/codex`、`/api/book/context`，纯读零 LLM，69→**71**）、POST +2（`/api/book/codex/{save,delete}`，122→**124**；`_ACTION_ROUTES` 118→120）。`KINDS`（26）、`TASKS`（34）、`DIALECT_SCAN_FILES`（15）本批**零增**。
- **测试**：新增 `tests/test_entities_alias.py`（14）、`test_knowledge_scope.py`（11）、`test_entities_context.py`（20）、`test_fiction_api.py`（14），共 59 条，覆盖 TierC-02 §7.2 验收 #1–#11、#23；压测夹具 `tests/fixtures/book_stress/generator.py` 确定性现建 120 章 / 50 角色 / **184,800 字**合成书（不落盘入库）。全部零出网、零计费、零源码字符串锚。

### Tier C C1 成书编译（2026-12-04，后端 Wave；设计正典 = TierC-00 §4 + TierC-01 §三）
- **编译计划 `core/tree/compile_plan.py`**：按树序展开进成书的节点（卷 = level 1、章 = level 2）；`compile` 继承——卷 `exclude` 即整卷不进成书，其下章的 `include` 不能覆盖；`numbering=hidden` 的节点连同子树略过；`unnumbered` 占位不计数。
- **编译管线 `services/book_compile/`**：内置五套编译配置（`qidian_txt` 投稿版 / `reader_txt` 阅读版 / `epub3` / `docx_review` 审稿版 / `pdf`），`book.yaml::compile_profiles` 可覆盖具名字段；Scene → Join → Manuscript 三段式纯计算（`strip_comments` / `keep_synopsis` / `title_template` / `renumber` / `normalize_paragraphs` 步骤白名单，按节点 `scene_break` 分场：`auto` / `hard` / `soft` / `append_to_prev`）。
- **写出器**：EPUB 3 **纯标准库**（`mimetype` 首项 `ZIP_STORED`、`container.xml` / `package.opf` / `nav.xhtml` / `toc.ncx` 全部可被 `ElementTree` 解析、ASCII 句柄文件名 `ch-000123.xhtml`、不嵌入字体）；TXT（UTF-8 无 BOM，`gbk` 可选）；DOCX（`python-docx`，中文字体在 XML 层写 `w:eastAsia`、卷标题 `page_break_before`）；PDF（`typst` + `templates/book.typ`）。**确定性**：同样输入连续编译两次，EPUB 与 TXT 逐字节一致。
- **预检**：`validate` 全部 error + `EMPTY_CHAPTER` / `DUP_TITLE` / `ONLY_UNNUMBERED` 三条 warning。有 error → job `book_compile` 直接 failed 并给出可读清单（`result.errors`）；warning 只列出、不阻塞。`GET /api/book` 新增 `preflight.compile: Issue[]`（纯读，供编译确认框列出 warning）。
- **可选依赖组 `book = ["python-docx", "typst"]`**：缺 `python-docx` → DOCX 报 `MISSING_DEP` 可读安装引导、不抛栈；缺 `typst` → PDF 降级输出「可打印 HTML」并提示浏览器打印（`result.fallback="html"`）；EPUB / TXT 不受影响。
- **Studio 端点（契约 §3.29.1）**：POST +1（`/api/book/compile` → job `book_compile`，110→**122**）；`KINDS` 25→**26**。同书已有编译 job 在跑 → 409。产物落 `<slug>.book/compile/<profile>/<slug>-<yyyymmdd>-<sha8>.<ext>` + `manifest.json`。
- **测试**：新增 `tests/test_book_compile.py`（19），覆盖 TierC-01 §5.2 验收 #9–13。`TASKS` 与 `DIALECT_SCAN_FILES` 本批零增（C1 无 LLM 调用点）。

### Tier C F0（2026-12-04，前端子轨；设计正典 = TierC-00 §3.6/§4.2 + TierC-04）
- **第 14 个 Studio 视图 `#book`（书稿）注册八处一次到位**：`build_ui.py::EXPECTED_VIEWS` 13→14；`ui_src/core.js` 四处（`@include:views/book.js` / `CRUMBS.book='书稿'` / `VIEWS` 追加 / `book` 描边图标）——core.js 前端侧就此冻结，后续前端子轨不再触碰；`ui.tmpl.html` 占位行 + 「转化」组导航项（创作工坊之后）；`ui_src/views/book.js` `@view:book` 块；`ui.views/book.html`/`book.css`；测试锁 13→14（`test_studio_ui` / `test_build_ui` / `views.test.ts::EXPECTED_14_VIEWS`）；`views_registry.ts` 条目 + `loadBookDesk()`；`main.ts` 桥。
- **书架两态**：卡片（updated_at 倒序、伏笔逾期告警徽章、进度条、可聚焦 role=button）+ 首次使用空态（三种起点）+ 读失败原因与重试（与空态文案区分）；返回书架零请求。
- **写作台壳层 + 三对话框**：新建（空书名拦截/焦点回书名框）/ 导入（TXT·文章·工坊会话三来源，「原文不动，导入是复制」）/ 编译（预检三态行，阻塞项禁主按钮）；对话框基础样式在 book.css，焦点陷阱 + Esc + 焦点回归。
- **写作台块（懒加载 chunk）**：`frontend/src/views/{book_desk,book_tree,book_panels}.ts` + `book_desk.css`——CM6 编辑器（`loadCm6Module`→`mountCm6Shell`，1,500ms 防抖自动保存 + ⌘S，保存串行排队）、409 冲突对话框（自动保存暂停；「留在这里」默认焦点 / 存快照再加载磁盘版，无覆盖按钮）、`book.node_changed` sha 比对（无脏静默重载 / 有脏进 409）、draftGuard 草稿（键 `book:<slug>:<node>`，回到该章且磁盘 sha 未变时提示「恢复 / 丢弃」）、书稿树（tree/treeitem/group 语义、方向键/Home/End/Shift+F10、行菜单上移/下移/新建/重命名/存快照、结构撤销提示）、右栏五页签骨架与空态、≤1280 覆盖式抽屉（收起 `inert` + 跨断点同步）。
- **测试**：`tests/test_book_ui.py`（§6.1 字节档断言 + node 垫片行为用例五条 + compose.js 基线钉死 40,764）；`frontend/tests/book_desk.test.ts`（路由解析/写回/离开判定纯函数）；视图锁 13→14、占位 12→13、JS 语料 20→21。
- **体积实测**：`book.js` 21,775B（gz 7,029，门 15,360/12,000）· `book.html.js` 1,196B · `book.css` 6,135B（门 6,144）· `book_desk` 块 gz 7,435/1,352（门 24,576/6,144）· `app.js` gz 9,421（基线 9,319 + 400 门内）· `core.js` 90,915B（基线 90,663 + 400 门内）· `compose.js` 零增量。

### Tier C C0 书稿地基（2026-12-04，后端 Wave；设计正典 = TierC-00 §三/§4 + TierC-01 §一/§二）
- **Core 层级文档树原语 `core/tree/`**（`model` / `validate` / `ops` / `numbering` / `scene_parse` / `count`，纯 dataclass + 纯函数，mypy 零错）：不变量校验（`DUP_ID` / `DANGLING_PARENT` / `CYCLE` / `KIND_NESTING` / `BAD_*` / `EMPTY_TITLE`，迭代遍历对别名环有限终止）、结构操作（`insert` / `move` / `replace_meta` / `delete` / `reorder` / `flatten` / `find` / `ancestors`，全部返回新树）、平铺身份头行 → 树的重建、中文编号（卷章各自计数、`unnumbered` 占位不计数）、场景围栏与通用块锚解析（属性原样进 `attrs`，Core 不做语义解释）、字数口径（CJK 字符数 / 去标点 / 词数）。小说域 typed 访问隔离在 `core/fiction/scenes.py`（`scene_pov` 缺省回落章默认等）。
- **书稿存储 `services/book/`**（`store` / `snapshots` / `import_`）+ 文件系统薄层 `infra/storage/tree_fs.py`：书目录 = `<root>/<slug>.book/`（文件即真值）；节点 id `n` + 6 位、`next_seq` 单调分配**永不复用**，改名 / 移动 / 重排不动 id 与正文文件名；`save_node` 以 `base_sha256` 乐观锁防并发覆盖（不匹配 `ConflictError` → 表现层 409 且磁盘未变）；`tree.yaml` 丢失或损坏时由节点身份头重建（读面带 `recovered: "headers"`）；快照池 `state/snapshots/<node_id>/<ts>-<sha8>.md` 保 5 份，回滚前当前内容自动入池；按 slug 的 RLock 串行化写路径。
- **导入 job `book_import`**（`KINDS` 24→25）：文章 / TXT（复用 `core/localbook/chapters.py` 四族章节正则 + 定长切块兜底）/ 创作工坊小说会话三来源；**临时目录装配、成功后整体 rename 进位**——失败或取消不留半本书；单篇文章来源同步完成，其余走 job（协作式可取消）。
- **Studio 端点（契约 §3.29）**：GET +4（`/api/books`、`/api/book`、`/api/book/node`、`/api/book/snapshots`，65→69）、POST +11（`book/{create,update,import}`、`book/node/{create,update,move,delete,save,apply}`、`book/snapshot/{create,restore}`，110→121）。`node/save` 不设 `confirm`（乐观锁即闸门），其余一律 `confirm:true`。handler 追加在既有 `studio/book_actions.py`（与书源域共文件、路由不相交）。
- **扫描排除**：`studio/scan.py` 与 `services/plan_service.py` 两份扫描副本都按后缀 `.book` 排除——书稿章节不进文章队列 / 排期周历 / 写作统计。
- **架构门**：`tests/test_architecture.py` 新增 D1 Core 边界锁（`core/tree` 与 `core/entities` 不得 import `core.fiction`，标识符不得含小说词表）。
- **测试**：新增 `tests/test_tree_model.py`（21）、`test_book_store.py`（12）、`test_book_import.py`（11）、`test_book_api.py`（14），共 58 条，覆盖 TierC-01 §5.2 验收 #1、#4、#5、#6、#19；`test_book_fetch.py` 的 `/api/book/*` 路由锁改为子集断言（书稿域共用该前缀）。`TASKS` 与 `DIALECT_SCAN_FILES` 本批零增（C0 无 LLM 调用点）。

## [0.9.1] - 2026-12-03

**接线上线后的缺陷修复（0.9.0 上线后真页面复核所得五条）+ CI 字体门 + 发布顺序纪律。** 背景：0.9.0 于 2026-12-03 上传 PyPI（latest），但其上游 CI/Release 双红、GitHub Release 未生成、生产仍停在 0.8.0——红点在 Python 3.10/ubuntu 的 Pillow 字体度量（runner 无中文字体），且发布顺序是先传 PyPI 再推上游，CI 红了包已下不去。本版逐条修复复核所得缺陷，并把「CI 矩阵同版本全量」前置到上传之前。

### Fixed
- **编审批注永远渲染不出来（最重一条）**：`GET /api/editorial/latest` 的批注 / Slop / 角色状态嵌在 `editorial` 子对象里（`editorial_service.load_latest` 形状），前端接口与渲染按顶层声明 → 批注恒 0 条、界面谎报「本轮编审未发现问题」（`[实测: 真实记录含 1 条 style_editor 批注，复刻前端读数得 0 条]`）。0.9.1 起前端 `normalizeEditorial()` 收口「嵌套 / 顶层」两形态。
- **编审来源不披露**：无 AI 档案时三角色退规则检查（`role_status[role].source=deterministic`、`status=skipped_no_ai`），界面照旧弹「对抗编审已完成」。0.9.1 起编审面板显式写「编审来源：…」并在降级运行时改口径（`summarizeEditorialRun()`），不再冒充模型审校。
- **图卡缩略图与讲解视频全裂**：`GET /api/xhs_deck` 的 `slides[].png_url` 与前端 `<video src>` 拼成不存在的 `GET /api/file?path=`（服务器答「未知路由」）。0.9.1 起统一走 B3 媒体静态面 `/media/<root 内相对路径>?v=<版本>`（`xhs_deck_actions._deck_media_url()` / 前端 `mediaUrl()`），并补「按 URL 真取一次字节」的回归——旧测试只断言 URL 含 `v=2`，测不出路由不存在。
- **`signal is aborted without reason` 被当加载失败**：abortKey 注册表按 key 取消过期在途请求是**正常竞态**（面板挂载与 SSE `editorial.done` 各触发一次 refresh 即撞上）。新增 `api.isAbortError()`，编审 / 多模态两处 refresh 静默忽略 abort。
- **确定性拆卡越限无声**：长文确定性拆卡可出 21–78 张，而小红书单帖上限 18 张此前只约束 AI 拆卡。按设计「绝不丢弃任何 H2 标题」**不截断**，改为在 `GET /api/xhs_deck` 与 `POST /api/xhs_deck/build` 增读面字段 `slide_count` / `slide_hard_max` / `slide_overflow`，界面显式提示「超小红书单帖上限，导出前请精选」。
- **`scripts/build_ui.py` 共享产物档表滞留旧值**：`views/article-apply.js` 档仍写 5,000B（真硬门在 `tests/test_build_ui.py::SHARED_MAX_BYTES` = 32KiB），构建期因此发无谓 `[deprecated]` 告警。已对齐 32KiB 并更新注释。

### 工程
- **CI 两条 workflow 装 `fonts-noto-cjk`**（`ci.yml` / `release.yml`）：Pillow 溢出断言依赖可缩放 CJK 字体的字号度量，ubuntu runner 默认无中文字体会回退点阵字体并忽略字号。`tests/test_b6_xhs_feedback.py` 同时加前置门——CI 环境加载不到可缩放字体即 fail，本机无字体则 skip（不把「开发机缺字体」伪装成通过）。
- **`scripts/release.sh` 加 CI 矩阵同版本硬门**：`--upload` 前先跑 3.13 与 3.10 全量（`.venv310` 缺席时拒绝上传，逃生门 `--skip-py310`）；不再把模块 tag 推本仓 origin——模块 tag / GitHub Release 属上游 musespiral 仓，由 `release.yml` 在 tag push 时生成。

### 验证
- Python 3.13 全量 `4,569 passed, 1 skipped`；Python 3.10 全量 `4,568 passed, 2 skipped`（`.venv310`，macOS）。
- 前端 `vitest run` 21/21（新增 3 例：编审载荷嵌套形态 / 来源披露文案 / `/media` 地址形态）；`tsc --noEmit` 零错。
- 浏览器复走查（隔离实例 + 真 chromium + 零出网）逐条验证：批注与 Slop 真渲染、来源披露可见、图卡缩略图与视频可播、越限提示出现、无 abort 误报。

## [0.9.0] - 2026-12-03

**A/B 演进 Wave 1–6 + 接线收口：Tier A 战术止血与交互闭环 + Tier B 平台现代化、MCP 枢纽、多 Agent 对抗编审与多模态扇出。** 设计正典：`docs/项目方案/musespiral/musespiral-AB演进-00-总规划与实施路线图-2026-12-03.md`（00/01/02/03 四篇）。全量测试 4,559 passed / 1 skipped / 0 failed（HEAD `9bd7ed31a` 接线收口：挂载 Vite/CM6 与新端点界面入口 + MCP 守卫 + 恢复逐件字节硬门）。

### Added
- **Wave 1（B1-1 + B2 + A1）**：Vite 6 + TypeScript 预编译前端壳（`frontend/` → `studio/assets/dist/`，运行期/CI 严格零 Node、零外链、首屏 gzip ≤ 60KiB）与 `studio/ui_src/` 视图拆源；`/api/events` SSE 实时事件总线（`infra/events.py` 256 条环形缓冲 + `Last-Event-ID` + `MAX_SSE_CLIENTS=16`）；`beforeunload`/IndexedDB 草稿防丢、`tree_index.json` 版本树持久化、付费生图真取消（`POST /api/action/media_cancel`）。
- **Wave 2（A2 + A3）**：900×383 交互式封面焦点裁切（`cover-cropper.js`）与 `#design` / `#material` 视觉闭环；破 16k 字墙的 Myers Per-Hunk Diff（`article-diff-core.js` + `POST /api/article/apply` `scope="hunks"` / `base_sha256` 409 乐观锁）与 `#article` 3 栏可折叠专注工作台。
- **Wave 3（B4 + B3）**：结构化 `VOICE.md` 文风指纹与零 LLM 确定性 Slop Score（`core/style/voice.py`、`core/quality/slop.py`、`services/voice_service.py`，通过库/服务接口、MCP `get_voice_profile` 与 `editorial_review` 消费）；纯 Python `stdio` JSON-RPC 2.0 MCP 工作台枢纽（`musespiral mcp serve`，8 工具 + 5 类资源，`--read-only` 与 `generate_image` / `export_pack` / `run_editorial_check(mode="board")` `confirm` 守卫）。
- **Wave 4（B5 + B1-2）**：`[@src_id]` / `[@vid_id#mm:ss]` 可验证引用图谱与三角色并行对抗式编审委员会（`GET /api/article/citations`、`GET /api/editorial/latest`、`POST /api/action/editorial_review`、`POST /api/editorial/resolve`）；懒加载 CodeMirror 6 编辑器壳（`editor-cm6` 独立 chunk，外部写入撤销栈隔离 + 行边编审批注 + 斜杠菜单 + 大纲）。
- **Wave 5（B6-1 + B6-2）**：小红书 3:4 多页图卡批产与单卡重绘（`GET /api/xhs_deck`、`POST /api/xhs_deck/{build,render,render_slide}`）；受众评论/弹幕导入反哺 `#insight` 选题雷达（`POST /api/feedback/import`）；Track B V1 确定性文章→讲解视频流水线（`GET /api/video/status`、`POST /api/action/video_render`、`POST /api/video/attach`，兼容 `ffmpeg 8.1` 无 `libass`/`drawtext`）。
- **Wave 6（B1-3）**：十三视图统一 ESM 注册表（`frontend/src/views/views_registry.ts`）与 Wave 4/5 懒加载面板客户端（`multimodal_panel.ts`、`feedback_panel.ts`）；`assets/src/main.js` 生产态动态接管 `assets/dist/app.js`（维持壳 3 引用锁与双轨 100% 兼容）；零 Node 环境 wheel 干跑验收通过；同步更新 `CHANGELOG.md` 与 API 契约文档。

## [0.8.0] - 2026-12-02

**闭环收口：生成 → 修图 → 采纳入库 → 设为封面 / 插入正文 → 应用 AI 改写，一条线打通（C1–C7 七批）。** 后端：指令式修图（Kontext 一族）、预览版本树、采纳一步入集合 / 打标签 / 默认启用、把 AI 改写稿或质量环修复稿应用到原文（整篇或按选段）、封面写回。前端：一个共享生成块（`assets/imagegen.js` + `imagegen.css`）接进素材库 / 提示词 / 创作台 / 编辑器 / 文章封面五个调用点；应用改写由只读浮层改为对开双栏应用模态。设计正典=《musespiral-闭环收口-功能与后端设计-2026-12-01》《musespiral-闭环收口-前端设计-2026-12-01》；各批偏离与字节回写见两篇末尾的「实施回写」节。赛道 B（文章转讲解视频）只出调研与裁决建议：《musespiral-赛道B-文章转讲解视频-调研-2026-12-01》。发版前验证：3 次真实图片调用走通新闭环（Z-Image-Turbo 文生图 → Kontext-pro 两次修图，生产档案）；Python 3.10 全量通过；内置浏览器五个调用点真实走查。全量测试 4,422 passed / 1 skipped（py3.13）、4,421 passed / 2 skipped（py3.10）。

**发版前浏览器控制测试与修复（2026-12-02）。** 用 ZCode 内置浏览器对两个隔离实例真实点按（传输层换纯色 PNG 桩，零出网零费用；文章写操作只落临时工作区）。

### Fixed
- **生成面板在素材库 inline 形态下横向溢出**（面板底部出现横向滚动条、档案下拉右侧被裁）：`.mg-sect,.mg-slots,.mg-pick{display:grid}` 未定义列宽，唯一的 auto 列按内容最大宽定尺、撑破 320px 抽屉的内容盒；加 `grid-template-columns:minmax(0,1fr)`（`imagegen.css` 5,912→5,948 / 档 6,000）。380px 固定抽屉的内容盒装得下，所以只在 inline 形态露出。

**闭环收口 C7：验收走查（真浏览器全流程）。** 一份走查件（无产品代码改动）把 C1–C6 的八个场景各写成一条真浏览器用例，逐条按设计文档的状态矩阵与调用点走真实交互链（`studio.make_server` + 隔离 `MUSESPIRAL_HOME` + 真 chromium + 进程内 monkeypatch 传输层，零出网/零付费）。

### Added
- **全流程走查用例**（`tests/e2e/test_loop_closure_e2e.py`，8 例）：① `#material` 生成两态 → 版本条出现并切换 → 采纳条（标题/集合/标签/启用）→ 列表顶部高亮 + 「AI 生成」芯片与 `sort=score` 切换；② `#prompts?from=lib&gen=1&prompt_id=` 选中并展开填值表单 → 生成 → 采纳 Toast「查看」+ 预览保留标「已采纳」；③ `#compose` 插图折叠区抽屉 → 插入选中区块末尾（列表刷新）；④ `#editor` 页签切「生成图片」→ 抽屉 + 编辑器让位（396px＝380+16）、关闭复原 → 插入光标处；⑤ `#article` 两按钮 + 封面抽屉 900×383 裁切框 → 缩略图刷新；⑥ 应用模态范围切换（仅本条只对 quality_fix 可用）→ 正文更新、常驻横幅（1.5s 后仍在）→「知道了」→「打开备份」进版本池；⑦ 传输层抛错面板给可读错误且不丢输入、空态文案；⑧ 暗色主题下面板与模态破版判据（可见元素两两不相交，实测比较面板 25/27、模态 11 个元素、零重叠）。夹具复用 C4 文件（不另抄一份）；文章与 `.annotated.md` / `.quality_fix.md` 产物在 tmp 工作区现造。

**闭环收口 C7 修复批：验收 17 条 + 已知小项 29 条逐条处置（2026-12-02）。** 按「设计范围内的修实现或补测试；走查用例写错的改用例；裁决后置/不该做的不改并给依据」处理，全部改动在 `feat/loop-closure` 工作副本，逐条证据见工作流结果（本条只记结论）。设计偏离与裁决项回写进两篇设计文档末尾的「实施回写」节。

### Fixed
- **后端（C1/C3 语义补齐）**：① 采纳标题上限（后端设计 §3.1 `title ≤ 80`）此前只在 HTML `maxlength` 层，服务端不拦——`media_actions` 增 `TITLE_MAX_CHARS=80`，超限 400 `title 上限 80 字符: N`；② `generate_image` 的 `size` 宽或高为 0 → 400 `size 的宽和高必须大于 0`（原会带 0 出网；`edit_image` 配 `aspect_ratio` 时仍允许单边为 0，不动）；③ 预览旁车 `op` **恒写**（`generate` / `edit`，§9.1 原文如此；此前仅修图节点写——树接口里生成节点没有 op，前端靠「有没有 op」区分节点类型即失效）；④ `_adopted_node_locked` 套预览 TTL（过期的已采纳预览不再被当成在途节点）；⑤ `prompt_from_preview` 接受可选 `material_id`：采纳后旁车已删，按素材 meta 回填 prompt/profile/prompt_id（不回填 size——像素尺寸不是画幅预设）；⑥ `article_apply.new_body`：选段应用加**过期门**（原文 mtime 晚于修复稿 → 400 提示重新运行质量环，避免把其后的手工编辑换成基于旧稿的修复文本）、**换行归一化**（定位/对齐在 LF 文本上做，写回用原文风格 `_eol_of`，未改动行保留原字节；CRLF 原文 + LF 产物此前会退化成整篇替换、多行选段「找不到」）、`applied` **恒为改动块数**（整篇=全文块数，不再返回 `"all"`，横幅「已应用 AI 改正（N 处）」读真实数）、产物与正文一致 → 400 `没有可应用的改动`（不写盘、不入版本池）；⑦ `backup_article` 同一秒内多次备份追加序号 `-1/-2/…`（原覆盖同名文件——应用模态「防双击」的秒级窗口由此关闭）；⑧ `payload._materials_payload` 复用 `services/materials/search.SORT_MODES`（③）。
- **前端共享块（`imagegen.js` 23,639→23,706 / 24,000）**：采纳条补「**存为提示词**」（设计 §四「存为新提示词」；旧面板 `gToLib` 随 C5 退役后是能力回退——验收 3 / 前端设计 §2.3 的 prompts 采纳条 8 / C5 ⑬；走 `POST /api/action/prompt_from_preview`，采纳后带 `material_id`；同图重复点回已有那条并 Toast「去提示词库」）；已采纳后主按钮变「**再采纳一次**」（幂等，可换集合/标签再提；此前显示不可点的「已存入」，验收 4）；副作用失败措辞按 §九（全部落在集合那一步时写「已入库，但未加入集合：…」，验收 14）；采纳完成徽章带时间「这张已存入素材库（HH:MM）」（14）；封面裁切说明「从横/竖图中心裁切」（14）；✕ 关闭作废在途生成的旁注如实写「取消或关闭面板只停本页显示，已发起的生成仍会计费 / 不自动重试，取消或关闭同样计费」（C5 ⑭）；版本条加载骨架（验收 13）。`mgSlots/mgColl/mgTags` 与调色板等价迁入 core（`core.js` 88,257→90,265）——为把 imagegen.js 守在 24,000 档内。
- **竖条态（72px）接上真调用点（验收 9）**：`#editor` 正文有未保存修改（`state.saveSt==='dirty'`）、`#compose` 有区块在编辑（块内编辑框开着）或有未入稿的本地块时抽屉以竖条态打开，点竖条才展开。
- **编辑器媒体页签激活态（C5 ⑮）**：「素材库 / 生成图片」页签的 `is-active` / `aria-selected` 跟着点击切换（此前恒停在「素材库」）；抽屉开着时弹层重开，激活页签是「生成图片」（`editor.js` 60,269→60,855）。
- **应用模态状态矩阵补全（验收 11/12、C6 ㉑㉔）**：产物与正文一致 → 「应用到正文」禁用并写「没有可应用的改动」；正文 > 16,000 字 → 不跑整篇逐行对照、写明「文章较长（N 字）」并引导「仅本条」（已选段落时自动选上）；失败（选段不唯一/找不到/无改动）→ 红字 `role=alert` 落在范围区正下方、模态不关、编辑器选区移到冲突处第一处（`artLocate`）；「应用前」说明按 §九 原文「应用前会自动备份，可在版本池回退（保留 5 份）」；来源行：批注改写写「· N 条批注」（模态自取 `/api/annotations`，不依赖编辑器是否装载过）、质量环修复写「· N 行改动」（对开对照里的改动行数；轮次/修复数产物不带，见设计回写）。范围状态机 `AS.sel/AS.sync` 与 `artLocate` 自 `views/article-apply.js` 等价迁入 `@view:article` 段（`article-apply.js` 4,973→4,707 / 5,000；`article.js` 35,802→37,179 / 40,960）。
- **措辞与命名（C5 ①②④）**：本文件「采纳默认启用」条更正为「已有 AI 判定（不论置信高低）保持关闭」（实现与测试如此，`media_gen_service` 同句 docstring 同步）；`test_media_gen` 模块 docstring 更正（素材侧 `add_material` 不可变，提示词侧才有版本表）；`edit_actions` 模块 docstring 补记 `_action_article_apply`。

### 不改（依据）与待追认
- **回放不重复应用默认置真（验收 2）**：后端设计 §3.1-4 明文「默认置真只在首次采纳那一次生效」，回放只认显式 `enabled=True`——否则会把用户此后的手动关闭改回去。
- **封面 `platform:"mp"`（验收 5）**：后端设计 §5.1「`write_back` 仅在 `platform ∈ {None, mp}` 写 frontmatter」、`cover.DEFAULT_PLATFORM` 即 `mp`；文章详情页没有「当前平台」可取，暂不引入新入参。
- **次按钮「设为封面 / 插入正文」（验收 10）→ 待追认**：后端设计 §5.1 表把 `#material` 定为「采纳条即终点」，「设为封面」只属 `#article` 调用点且那里它就是主按钮「存入并设为封面」；`#material` 没有文章上下文，两个次按钮无处可落。前端设计 §2.3 那句与后端表相左，已回写请裁决（若要 `#editor` 的次按钮「设为封面」，是新增功能，且 imagegen.js 余 294B 需另腾）。
- **状态矩阵两处差异（验收 13）**：集合下拉保留「不加入集合」（首项）与「新建集合…」（末项）两个功能项；版本条加载骨架已补（见上）。
- **`views/material-media.js` 9,357B（验收 15）**：在单视图 15,360 档内，8,000 是设计 §7.1 的目标值而非门；本批不动它。
- **手写总量（验收 16）**：`TOTAL_MAX` 三次抬档与 assert→warn 已在 C5/C6 条目的待追认清单（#7/#8/#9），本批未再抬任何数字；本批后手写总量 817,132→**820,937B**（观测档；首屏/单视图 gzip 与各分档硬门全绿）。增量全部来自守档等价迁移（→core / →article.js）与 editor.js 页签逻辑。
- **C5 ⑲**：`sources.js:387` 的 `/api/materials` 调用未在 C1 的 sort 清单内（它不带 sort，走缺省 recent，与 C1 语义一致），登记于此。
- **C5 ⑳**：跨上下文在途找回——C5 已按上下文各自停放抽屉实例（`s.nodes` 留在原实例里），无需新机制，写进设计回写。
- **C6 ㉙**：防双击秒级窗口（备份按秒命名、同秒再应用会覆盖唯一一份应用前备份）自本批 ⑦ 起不再成立（同秒追加序号）；**仍存的已知限制**：备份文件名只到秒，版本池按名字排序时同一秒的多份靠序号后缀区分。

### Tests
- 后端：`test_article_apply.py` 41 passed（新增 4：一致产物 400 且不写盘 / 过期修复稿 400→重跑后可用 / CRLF 选段与整篇保持 CRLF / `_eol_of`）；`test_media_gen.py` 208 passed 1 skipped（新增 4：size 零值 400 不出网 / 标题 81 字 400 / 采纳后 `prompt_from_preview` 走素材 meta / `_adopted_node_locked` TTL）；`test_restore.py` 11 passed（新增同秒序号）；`test_studio_ui.py` 198→199（新增 ⑪ 静态断言：`cmRe()` 先 await `loadComposeDetail` 再 `renderCompose()`、8 处调用点全部 await、采纳条锚点）。
- 真浏览器：`test_studio_imagegen_e2e.py` 新增 7 例（存为提示词采纳前/后、部分失败措辞 + 时间徽章、双击单请求、版本条骨架、TTL 后再采纳、挑自库后改正文走手写）；`test_studio_imagegen_callsites_e2e.py` 新增 2 例（编辑器脏稿→竖条→展开 + 页签激活态；创作台区块编辑中→竖条）并把创作台用例改成真实路径（整页重进让 `cmSel` 自然为空，不再 `page.evaluate` 重置）；`test_studio_article_apply_e2e.py` 新增 5 例（无改动禁用、超大引导、选段不唯一红字位置 + 光标定位、整篇 N 处 + 改动行数、批注数）。
- 契约锁同步：`CONTRACT_PATHS` 增 `/api/action/prompt_from_preview`（前端重新以单引号字面量消费）与 `/api/annotations`（应用模态自取批注数）。
- C7 走查件（`tests/e2e/test_loop_closure_e2e.py`，未提交、属走查批）有 3 处断言随本批文案变更同步（「已存入」→「再采纳一次」×2、备份说明文案），用例逻辑未动。

**闭环收口 C6：应用改写界面。** 文章详情页只读的 AI 改写 diff 浮层改为**对开双栏应用模态**（左「现在」右「AI 的建议」，下方全部改动）；范围「整篇 / 仅本条」（仅本条只对质量环修复开放，且须在正文里选中）；底部「打开备份对比 / 关闭 / 应用到正文」。应用走 C3 的 `POST /api/article/apply`，成功后 Toast + 详情页顶部常驻横幅（设计 §六/§九/§十/§十一）。

### Added
- **应用改写模态**（`assets/views/article-apply.js` 4,973B ≤5,000 档；**首次点「应用」时按需装载**）：对开双栏**复用 `article.css` 既有 `.sbs-grid/.sbs-col/.sbs-head/.sbs-body`（二轮评审为守 5,000 档把模态行内样式等价迁入 3 条 `.art-apply` 作用域规则，零视觉变化）**，行级「全部改动」复用既有 `diffHtml` 与 `.dl-add/.dl-del` 红删绿增；复用外壳既有 `#viewer` 弹层（`role="dialog" aria-modal="true"` + `aria-describedby` 指备份说明、关闭时经 `#viewer._mgHide` 清除，Esc 关闭走 `core.js` 的 `DM_ESC` 收口表，焦点困在模态内（`#viewer` 容器级 Tab 环）；内容自带 `white-space:normal` 容器、`#viewer-body` 本身一字不改，✕/Esc 直关也不残留覆盖）。范围切换：`仅本条` 只对 `quality_fix` 开放（annotated 是整篇改写，禁用并说明）；须先在编辑器里选中，未选禁用并点名「先在正文里选中要替换的段落」，选中时写明「仅本条只替换选中段落命中的修复块」。
- **应用入口**（`#article` 操作面板新增「应用 AI 改写」组）：`应用批注改写（整篇）` / `应用质量环修复` 两条目（与 C5 的封面两钮同处 `#panel-actions`）。
- **应用与回退**（后端设计 §6.2）：`POST /api/article/apply {confirm,article,source,scope?,selected?}` 成功后模态关闭、Toast「已应用改正，原稿已备份（保留 5 份）」带「打开备份」（切版本历史页签），详情页顶部出现**常驻**横幅「已应用 AI 改正（N 处 / 整篇）· 可回退」（240ms 自上滑入，`prefers-reduced-motion` 下直接出现）——不自动消失，点「知道了」或再次编辑正文才清。失败（选段找不到 / 不唯一 / 无对应改动）红字留在模态内，不关窗、可改范围重试。
- **防双击**（C3 评审：备份按秒命名，同秒连点会覆盖唯一一份应用前备份）：「应用到正文」点击后立即禁用并显示「应用中…」，请求返回即恢复；失败时恢复可点。
- **取消语义文案**（C4 评审）：共享生成面板「正在生成」旁注补「（取消只停本页显示，已发起的生成仍会计费）」。
- **真浏览器用例**（`tests/e2e/test_studio_article_apply_e2e.py`，1 例）：真实 chromium 走完「进文章详情 → 打开应用模态 → 切范围（未选禁用 / 选中可用两态都断言）→ 确认应用 → 正文更新 → 横幅出现 → 点「知道了」横幅消失」；后端用真实隔离工作区，**不 monkeypatch `article_apply`**。

### Changed
- **落点调整（设计 §7.2 预算漏项；经升级提问后按运行 owner 裁决 B 处置）**：`views/article-apply.js` 的 5,000B 档在设计 §7.1 是给「模态骨架 + 双栏 diff + 应用/回退」的，C5 先把封面两钮/缩略图放进同一文件占掉 2,792B，模态写不进。故把**封面两钮 + `#detail-cover` 缩略图**从该文件**迁回 `assets/views/article.js`（源=`ui.js` 的 `@view:article` 段）**，并入既有 `renderActions()`/detail 渲染链（不另起 `A.paint` 空转骨架）；`views/article-apply.js` 只留模态。设计 §7.2 已预告「一次小偏离，须写明理由」。
- **删死码**（被新模态取代）：`@view:article` 段里「批注修改对照」内联块（含 `label:'查看对照'` 的 fn）与 `handleQualityDiff` 及其「查看修复对比」触发按钮——**共删 1,586B**（质量循环结果行改为一行指引，指向操作面板的「应用质量环修复」）。
- **契约锁同步**：`CONTRACT_PATHS` 增 `/api/article/apply`（C3 已锁后端路由面）与 `/api/article/body`（模态首次以单引号字面量消费该 GET，原仅 `mountEdit` 走模板串）。
- **体积（越线→回归 W16 观测档）**：`views/article-apply.js` 2,792→**4,973** / 5,000；`assets/views/article.js` 33,005→35,802 / 40,960；`imagegen.js` 23,576→23,639（+63，C4 评审的取消计费旁注）；手写总量 811,910→**817,132B，超 `TOTAL_MAX` 812,000 共 5,132B**。照 C5 边界③「本线之后再撞此锚，不再抬数字」，本批先做零行为变化瘦身（删死码 1,586B + `views/article-apply.js`（未经 build 压缩的共享产物）注释压到最短；源注释被 build 剥离、本不计入交付面），两轮独立评审修复又 +349B（article-apply.js 4,890→4,973；article.js 因横幅/接线与批注 Toast 指引 +55；article.css 因迁入 3 条 `.art-apply` 作用域规则 +181），仍越线后**未改锚数值**。经升级由运行 owner 裁决 **(b)「回归权威口径」**：本测试内 `handwritten > TOTAL_MAX` 由 `assert raise` 改为与 `test_build_ui::_assert_assets_total_tier` **同形态**（常数名与值都不动、越线 `warnings.warn(UserWarning)` + 醒目 `print`、**不 raise**），**对价＝同一测试内补 gzip 双轨真断言**（首屏 gzip 45,331 ≤51,200 / 单视图 gzip 最大 13,013（compose.js）≤15,360）。这是**代运行 owner 执行 2026-11-24 W16 既有裁决**（非抬锚、非新政策），已列入待追认（主会话收尾清单单列一行、可恢复硬门）。分档锚（imagegen.js 23,639/24,000、imagegen.css 5,981/6,000、views/article-apply.js 4,973/5,000、VIEW_MAX 35,802/40,960）与 gzip 双轨全绿。
- **回归 W16 同源口径（`tests/test_plugins_ui.py`）**：磁盘手写总量由硬 `assert` 降为观测（`warnings.warn` + `print`，常数 `TOTAL_MAX` 812,000 不动、仍计算 `handwritten`），并补 **gzip 双轨真断言**（新增 `FIRST_SCREEN_GZIP_MAX` 50KB / `SINGLE_VIEW_GZIP_MAX` 15KB 与 `_gzip_size`，逐字同形于 `test_build_ui`）——本文件自此与 `test_build_ui` 同源（其 `:57-58` 早已自述三档权威=`test_build_ui::_assert_assets_total_tier`）。
- **独立评审三条修复（2026-12-02，逐条 + 真浏览器用例）**：
  ① **模态不再残留 `#viewer-body` 的 white-space**：原实现 `vb.style.whiteSpace='normal'` 只在 `A.close` 复原，而 Esc（`ui.js` 全局 keydown）与 ✕（`#viewer-close`）走 `closeDlg` 直关**不经 `A.close`**，于是共享 viewer 的多行内容（任务详情缩进 JSON、文件预览）此后被压成一行。改为**内容自带 `white-space:normal` 容器、`#viewer-body` 本身一字不改**（其默认 `pre-wrap` 来自 `core.css`），三条关闭路径统一安全。
  ② **应用横幅随文章切换复位**：`AS.applied` 原只由「知道了」/再次编辑清，切到另一篇时 `artChrome` 只改 `AS.path`，旧横幅留在 DOM 顶部且「打开版本池」指向新文章。改为 `artChrome` 开头 `if(AS.path!==path)artClear();`（同篇重渲染仍保留横幅）。
  ③ **正文有未保存修改时拦下应用**：应用后置 `state.editLoaded=0` 并按磁盘正文重拉，编辑器里未保存的改动会被**静默丢弃**、而备份只含磁盘版（Toast 却说「原稿已备份」）。改为 `A.go` 在派发前用既有脏标记 `state.saveSt==='dirty'`（+ `editPath===A.path && editLoaded` 限定同一篇的在载缓冲）拦下并点名「正文有未保存修改，先保存（⌘S）或撤销后再应用」——不丢缓冲、不发请求。
  三条各配套真浏览器用例：`test_article_apply_modal_never_leaves_viewer_whitespace`（✕/Esc 两路 + 多行对拍）、`test_article_apply_banner_clears_when_switching_article`（hash 原地切篇）、`test_article_apply_blocked_when_editor_dirty`（脏后断言报错、零请求、模态不关）。①的守护用例做过负向对照（把旧 inline 写法放回即 `assert 'normal' == ''` 变红，还原即绿）。`views/article-apply.js` 仍 ≤5,000 档（4,973B）。
- **独立评审（第二轮 11 条）处置（2026-12-02）**：
  **修复**：① 模态异步回调写 DOM 前先确认容器还在（`if(!g('art-apply-old'))return;`）——原实现开模态后在产物未落地前关窗、期间把共享 `#viewer-body` 交给别的用途（如任务详情 `viewJob`），回调落地时 `g()` 为 null 抛未捕获 TypeError（会让 pageerror 零容忍的 e2e 直接红）；`err()` 同批改成「容器不在/弹层已关 → 落 Toast」，不再静默。② `aria-describedby` 不再悬空：登记 `#viewer._mgHide` 在 `closeDlg` 时移除（✕/Esc 直关也覆盖，不只 `A.close`）。④ 注释/文档数字回填真值（`build_ui.py` 4,764→4,973、`test_build_ui` 的「C5 交付 2,792B」→「C5 交付、C6 扩展为模态（4,973B）」）。⑦ 批注改写完成 Toast 补「应用」动作（→ `artApply('annotated')`），与质量环那侧的一行指引对齐，生成后知道下一步去哪。
  为守住 `views/article-apply.js` ≤5,000 档（修复后仍须在档内），把这批行内样式**等价迁进 `article.css`**（`.art-apply` 作用域：`.sbs-body{white-space:pre-wrap}` / `#art-apply-err` 色 / `.art-apply-foot`）——零视觉变化，属 C5 已立的「把字节搬到别的预算」惯例。
  **不认同/仅记录**：③ 磁盘总量观测档——W16（2026-11-24）既有裁决即「磁盘=观测指标、硬门=gzip 双轨」，`test_plugins_ui:57-58` 自述三档权威=`test_build_ui::_assert_assets_total_tier`（后者自 W16 起即观测，`test_build_ui::test_w16_disk_total_is_observation_not_gate` 断言之）；本文件此前「硬 assert」与之背离，改回观测是回归权威口径而非新政策；再改回硬门须用户裁决且不得动 `TOTAL_MAX`。⑤ ⑥ 文案/§八 状态：§八 不在 C6 任务书列举的阅读面（§六/§九/§十/§十一/§七 7.1），且 6c 所需「超大文章」阈值设计未给、6b「冲突处」语义未定义——记录待后续批次。⑧ ⑨ ⑪ 后端秒级命名窗口 / 横幅切篇取舍 / 落点授权不可核实——均记录（⑪ 授权系会话内事实，仓内无签名凭证，同 C5 注档自述）。⑩ 单测层——`article-apply.js` 无纯函数，仓库对这类 DOM/异步视图脚本的既有约定即真浏览器 e2e（本轮已扩到 6 条，含新加的「容器被替换」与「aria 清理」两路），未另造 DOM 桩单测（避免与 e2e 重复且更脆），此条**不认同其必要性**。
- **一次对「结构归 html.js」惯例的延续**：应用模态的 DOM 由 `views/article-apply.js` 在首次打开时注入（`#viewer-body`），不进 `article.html.js`（该文件余 126B）；与 C5 的两钮同一理由。

**闭环收口 C5：五个调用点接入。** 把 C4 的共享生成块接进 `#material` / `#prompts` / `#compose` / `#editor` / `#article`；顺手修掉 C4 评审交接的抽屉生命周期四项（a–d）、把 C1 的排序语义变更在五个调用方上显式钉回，并更正 C1 条目漏记的创作台两处。

### Added
- **`#material` 生成面板交共享块接管**（前端设计 §5.1）：「AI 生成图」打开的是内嵌形态的共享面板（`#gen-panel` 只剩空壳容器，旧 `gen-prompt`/`gen-profile`/`gen-run`/`gen-result` 与跳页式「从提示词库选」退役）；筛选条加「AI 生成」芯片（`data-msrc=ai_gen`，与左轨来源芯片共用同一条委托处理器，core 不直呼视图函数）与排序下拉（「最新」= `sort=recent` 缺省、「评分降序」= `sort=score` 旧语义，两者显式传参；相关度/时间/标题仍是客户端重排）；`#material?focus=<id>` 定位并高亮 2 秒（该行被筛掉时先清筛选再重拉）；采纳后抽屉不关、列表顶部插入该行并高亮 2 秒、副标题下出现「已存入《标题》· 查看」。
- **`#prompts` 槽位直达与生成交接**（§5.2）：`?from=lib&gen=1&prompt_id=<id>` 进视图即跳过列表、直接选中该记录并展开使用面板，有变量时焦点落到第一个空槽（不再弹「先去右侧『使用』填值」）；「生成预览」把生成交给共享块（`context=prompts`，带 `promptId` 与 `values`；共享面板在提示词视图里收起参数区，只留生成键、结果区与采纳条），缺值仍按本面板的状态矩阵点名（红框 + 焦点 + 已填不清空）；有结果后键位换「再修一版」（焦点进共享面板的修图指令框）；采纳成功 Toast「已存入素材库 · 《标题》」+「查看」（`#material?focus=<id>`），预览保留并标「已采纳」。`?gen=1` 跳页式挑选模式退役。
- **`#compose` 插图折叠区**（§5.3）：在「视觉设计」上方新增折叠区（默认收起，一行说明 + 「生成图片」→ 抽屉，预置 16:9、`path` = 当前会话的文章目录/草稿）；`insert_media` 成功后把 `![](rel)` 追加到**当前选中区块**（点过的块；没点过 = 最后一块）末尾、刷新区块列表并滚到新图；插入的是草稿内容——「保留」会按 `adopt_edited` 带文本落库（否则合并回原块文本、插图被静默丢掉），插入与裁决之间仍是 `keep`/`adopt_edited`/`discard` 三态原有语义。
- **`#editor` 媒体选择器页签**（§5.4）：既有「插入媒体」弹层顶部加「素材库 / 生成图片」两页签；「生成图片」= 抽屉（`context=editor`，预置 16:9、`insert_media` 的 `path` = 当前文章），抽屉打开时编辑器右侧让出 380px（不遮挡），✕ 关闭或切视图被收走时复原；采纳并插入与素材库选图同一条路（`insert_media` → `edImgMd(rel)` → 光标处）。
- **`#article` 封面与直达两入口**（§5.5/§5.6）：新共享产物 `views/article-apply.js` 在操作面板顶部注入「生成封面」与「在视觉编辑器打开」（`location.hash='#design?article='+…`，与 `publish.js` 同一手法），并在详情页头部注入封面缩略图（frontmatter `cover`）；「生成封面」= 抽屉（`context=cover`，900×383 中心裁切框预览 + 「主体偏上会被裁掉，可先修一版」提示，裁切框只展示不给拖动），采纳后 `insert_media` + `/api/action/cover`（`route=from-image` + `write_back`）串起 mp 封面，成功后头部缩略图刷新、Toast「封面已更新 · 900×383」+「打开备份」（版本池页签）。
- **真浏览器用例**（`tests/e2e/test_studio_imagegen_callsites_e2e.py`，7 例）：五个调用点各至少一条真实 chromium 用例（服务端进程内 monkeypatch 传输层，零出网）：material 面板接管/缺省 `sort=recent`/采纳置顶高亮/`?focus=` 定位；prompts 槽位直达 + 生成交接（请求带 `prompt_id`+`values`）+ 采纳 Toast 与「查看」；compose 插图追加到选中块末尾 + 「保留」按 `adopt_edited` 落库；editor 页签/让位 380px/插入光标处；article 两按钮注入 + 封面全链（盘上 frontmatter、`.md.bak` 版本池与 900×383 尺寸为证）。

### Fixed
- **独立评审复审六条**（2026-12-02，逐条修复 + 配套真浏览器用例）：
  ① `#editor` 媒体弹层的页签属性名由 `data-msrc` 改为 `data-edmsrc`——素材库的来源芯片委托挂在 `document` 上且不校验取值，撞名会把 `state.msrc` 写成 `lib`/`gen` 并经 `syncMatHash()` 把地址栏改成 `#material?src=gen`（此后素材库落在空筛选态）。
  ② `#editor` 的「生成图片」抽屉：`insert_media` 的 `path` 改为**采纳那一刻**读 `__mdpubEditor.article`（抽屉是 body 级非模态，开着时可能已换文章——旧写法图落旧文章目录、引用插进新文章形成断链）。
  ③ `#article` 的封面链同理：采纳那一刻读 `A.path`（不再写回已离开的那一篇，也不把详情页切回旧文章）。
  ④ 提示词视图复用实例时**重读记录**（`inst.reuse` 里 `usePrompt`），且 prompts 上下文的请求**不带 `size`/`profile`**——共享面板的参数区在提示词视图里被收起，用户看不到也改不了，不得覆盖记录的画幅/档案（旧 `pg()` 也不带）。
  ⑤ `#prompts`：界面上清空变量要传播到共享面板（`setValues` 由合并语义改为**整表替换**），且共享面板自己的「生成/重试」也要先过本面板的缺值矩阵（红框点名 + 焦点跳转、不出网）；此前清空后点面板里的生成键会带旧值发出付费请求。
  ⑥ `#compose`：已采纳入稿的会话禁用插图入口（随「再生成/采纳入稿」同一处状态判断），`cmIllus` 也加终态守卫——此前能付费生图并「存入并插入正文」，图落正稿目录却永远进不了正稿（adopt 拒绝重跑）。
- **独立评审复审·第二轮四条**（2026-12-02，逐条修复 + 配套真浏览器用例）：
  ① **抽屉跨上下文不再丢已计费的图**：`#mg-drawer` 现在按 `context` 各留一份实例**收池**（`PD`；换上下文时只把旧实例移出 DOM，实例、版本树与在途请求都保留），切回该上下文取回同一实例、图还在、不重复发请求；并保证同一时刻 DOM 里只有一个 `#mg-drawer`。修复前 `open()` 对任何换上下文都走 `mount`（推进代际），别的上下文一开抽屉就把在途/尚未采纳（真实场景已计费）的图作废。新增真浏览器用例 `test_c5_cross_context_drawer_parks_and_recovers`。
  ② **「AI 生成」芯片改全库服务端筛**：由客户端在已截断的 `state.mats` 上筛改为服务端 `source=ai_gen`（F64 交互流 1：全库检索不在截断集上做）；点左轨「全部」也回服务端取全量（否则只剩残留集）。`#material` 调用点用例现已断言该请求带 `source=ai_gen`、取消时不再带 `source`。
  ③ **创作台刷新链恢复 `await cmRe()`**：8 处调用点还原为 await（原 `try` 内 `await loadComposeDetail(...)` 的语义——刷新失败走 catch、不与后续语句乱序）。`cmRe` 的合并本身保留（零行为瘦身不变）。
  ④ **文档/注释更正与出处加强**：`scripts/build_ui.py` 与 `tests/test_build_ui.py` 里「`views/article-apply.js` 由 C6 新增、本批只登记档位」改为「由 **C5 交付**（2,792B），C6 只在既有 5,000 档内扩展应用改写模态」；`TOTAL_MAX` 注档补裁决原文与四条边界，并明示「裁决是会话内事实、仓内无签名式凭证」（同见施工报告 deviations 与实施记录「待追认清单 #8」）。

### Changed
- **共享块生命周期修复（C4 评审交接 a–d）**：① 同容器（或同 `#mg-drawer`）且 `context`+`promptId` 相同 → **复用同一实例**：切视图被 core 隐藏时经 `closeDlg` 的逐元素 `_mgHide` 钩子回调 `onClose`（编辑器让位复原）但**不作废在途请求**，已生成（真实场景已计费）的图与在途结果切回即可见；显式 ✕ 关闭后（有过结果）只隐藏不销毁，换上下文才卸旧挂新。② `Instance.result()` 对已采纳节点统一返回**素材地址**（预览地址随采纳删除，调用点拿它插入正文/设为封面才安全）。③ 同图复用既有素材（`dedup`）时面板标「（同图，复用既有素材）」。④ `opts.onAdopt` / `opts.onGen` 的失败单独提示（同步抛错与异步拒绝都算），不再被外层 catch 说成「采纳失败」；采纳请求本身失败时 Toast 带「重试」。C4 用例 `test_review4` 同步改写为新契约（同上下文=复用、换上下文=卸旧挂新）。
- **排序语义钉回（C1 评审发现，设计未覆盖）**：编辑器引用搜索、极速启动候选、创作台「我的素材」池（主路 `limit=200` 与按源补拉 `source=&limit=100`）与人物卡池（`limit=500`）显式补 `sort=score`，保持 C1 之前的「取分最高的 N 条」；素材库自己的列表改缺省 `sort=recent` 并显式传参。**C1 条目更正**：那条「不带 `sort` 的调用方」清单漏了创作台的按源补拉（`source=&limit=100`）与人物卡池（`limit=500`），两处同批补 `sort=score`。
- **体积**：`imagegen.js` 23,576 / `imagegen.css` 5,981 / `views/article-apply.js` 2,792（各自档内，`article-apply.js` 余 2,208 留给 C6 的应用模态）；`material-media.js` 12,072→9,357（旧生成面板骨架退役；**目标 8,000 未达成**，档位 15,360 内——共享块接线本身需约 1.9KB）；`prompts-core.js` 22,830→21,485（**目标 ≤21,500 达成**）；`compose.js` 40,534→40,662（先做零行为瘦身：8 处刷新链合并为 `cmRe()`、四处同形 Enter 监听合并为 `enterKey`、素材池渲染去重、两个装载器迁 core，再接入插图入口；目标 ≤40,700 达成）；`compose.html.js` 8,176（余 16B——行内样式等价迁 `compose.css`）。手写总量 809,241→811,910（+2,669，含复审修复的 766B——就地零行为瘦身回锚内）；**第二轮复审**又净增约 0.5KB 真实代码（抽屉池 + 服务端筛 + 8 处 await），全部由零行为变化瘦身抵消（`node/idle/src` 三个纯函数迁 core + 共享块注释就地精简），实测手写总量**仍 811,910B（未变）**。**先瘦身后抬锚**：`TOTAL_MAX` 810,000→812,000（2026-12-02 运行 owner 收到升级提问后裁决，原文「选 (A)：TOTAL_MAX 810,000→812,000」+ 四条边界；轨迹与边界写在 `tests/test_plugins_ui.py` 的注档：本线之后再撞不再抬数字，要么继续零行为变化瘦身，要么由用户裁决是否按 `test_build_ui` 的 W16 口径把总量降为观测档——真正的硬门是分档锚与 gzip 双轨，全部仍绿）。
- **对「结构归 html.js」惯例的一次小偏离**：`#article` 的两个按钮（生成封面 / 在视觉编辑器打开）与详情页封面缩略图由共享产物 `views/article-apply.js` 注入，**不进 `article.html.js`**——该文件实测余 126B 放不下这两个按钮（前端设计 §7.2 硬约束②；本批按裁决③接受这次偏离，理由同上）。
- **退役与出契约**：素材库旧生成面板骨架与 `state.gen` 记忆、`#prompts` 的跳页式挑选模式（`?gen=1` + `applyFromLib` + `#pm-pick` 横幅）、提示词使用面板的生成两态（`pg`/`padr`）。`/api/action/prompt_from_preview` 随 gToLib 出前端契约集（`tests/test_studio_ui.py` 的 `CONTRACT_PATHS`；后端路由不动）：该动作在提示词视图里对带记录的预览恒回原记录（`existing=true`），接回没有意义。
- **契约锁同步**：`CONTRACT_PATHS` 增 `/api/action/insert_media`、`/api/action/cover`；`assets/views/article-apply.js` 进 `_js()` 语料（19→20 行为脚本）与 `test_build_ui` 的产物枚举。

**闭环收口 C4：前端共享生成面板。** 一个共享块（`assets/imagegen.js` + `imagegen.css`）承载生成面板的全部行为——参数区、结果区五态、版本树、采纳条、就地选库、上下文预置、封面裁切预览；`#material`/`#prompts` 用内嵌形态（`MG.mount`），`#compose`/`#editor`/`#article` 用抽屉形态（`MG.mountDrawer`），共用同一状态机与渲染函数、样式差异只在容器类（`mg--inline` / `mg--drawer`）。本批只做「共享块 + 装载 + 注册」，四个调用点的接线在 C5、应用改写模态在 C6。

### Added
- **生成面板共享块**（`assets/imagegen.js` 24,000B 档、`assets/imagegen.css` 6,000B 档）：经典脚本、零 import，`window.MG` 命名空间——`MG.mount(el,opts)`（内嵌）与 `MG.mountDrawer(opts)`（抽屉）返回同一类 Instance（`setPrompt` / `setValues` / `setSize` / `setProfile` / `setContext` / `focus()` / `result()` / `close()`）。面板只发三类请求：`generate_image` → `edit_image` → `adopt_generated`；采纳之后的动作（插入正文 / 设为封面）由调用点经 `opts.onAdopt` 接续——面板不认识文章与路径。
- **结果区五态**（§3.5）：待生成（虚线框 + 「填好提示词后点生成」）/ 生成中（骨架 3:4 + 转圈 + 「正在生成，通常 3–30 秒…」+ 取消）/ 有结果（主图 + 版本条 + 信息行）/ 修图中（主图保持上一版不动 + 右上角小转圈 + 「正在修图 vN…」）/ 失败（主图保留上一版 + 原因 + 重试 + 「换一个模型」）。在途请求用代际作废——取消 / 关闭只推进代际，响应被丢弃（abort 拦不住服务端已落盘的预览）。
- **版本树**（§3.2）：横排缩略条（`role="radiogroup"` + 每节点 `role="radio"` + `aria-checked`，←/→ 切换、Enter 确认），选中节点朱砂描边 + 12% 朱砂底；已采纳节点带玉绿「已采纳」徽章与左侧虚线连「素材」图标（此节点已入库，可从素材再修），根节点带灰「根」徽章；分叉用 1px 折线连回父节点；单节点时只显示「还没有修过」；≥8 节点时提示「新版本会替换最早的预览（预览只保留 24 小时）」；树查询失败给「版本列表暂时不可用，主图仍可采纳」。
- **采纳条**（§4）：标题（≤80）/ 集合下拉（LED 色点 + 名称 + 成员数，首项「不加入集合」、末项「新建集合…」——新建走 `collection_name` 一步建并入，可选五色点；**未选色不发 `collection_color`**，空串会 400）/ 标签（chip 可删、`+` 手输或 datalist 建议，≤12）/ 启用（默认勾上，附「进入选题推荐的候选池；不影响素材库可见性」）。成功后按钮变「已存入」+ 就地出现「查看素材 ↗」，**面板不关闭不清空**（P0-2 反馈契约）；副作用失败进 `warnings` 时如实显示「已入库，但未全部完成：…」，素材仍成功。
- **就地选库与上下文预置**（§3.4）：「从提示词库选」内嵌选择器（搜索 + 列表，不跳页）+「在提示词中心打开 ↗」；`#prompts?from=lib&gen=1&prompt_id=<id>` 的变量填值表单就在眼前（`{{变量}}` 声明驱动，缺值红框点名 + 焦点跳转，已填内容不清空）。抽屉态在输入框上方显示上下文 chips（画幅 / 平台封面规格），`slim` 时可收成 72px 竖条。
- **封面裁切预览**（§3.1/§5.6）：结果图上叠 2.35:1（或平台比例）的半透明暗底 + 1px 亮框（居中固定、只展示，不给拖动），下方一行「公众号封面 900×383（2.35:1）· 从图中心裁切」；主体偏上时提示「主体偏上会被裁掉，可先修一版」。平台未知或无固定规格 → 退回 16:9 并写明。
- **装载器 `mgLoad()`**（`ui.js` core 段）：幂等 Promise、失败清缓存可重试（`pmPart`/`matPart` 同款）；样式先于脚本（与 `ensureView` 同序，面板首绘不裸闪）。`mg-drawer` 登记进 `OVERLAY_DLGS`——切视图只 `hidden` 不卸载，下次 `mountDrawer` 复用同一元素。
- **构建注册**（`scripts/build_ui.py`）：新常量 `SHARED_PRODUCTS`（三项）/ `SHARED_ORDER`（css → js → article-apply）/ `SHARED_MAX_BYTES`（24,000 / 6,000 / 5,000）；`build()` 对已在册的共享产物做「在档」校验（越档即拒构建——纪律是精简，不是抬档），`__main__` 报告共享产物字节数。`views/article-apply.js` 由 C6 批交付——本批只登记档位，文件缺席时跳过。
- **真浏览器用例**（`tests/e2e/test_studio_imagegen_e2e.py`，8 例）：真实 chromium 验证共享块能被装载（`mgLoad` → `MG.mount`，Instance 面齐全）、面板渲染、点「生成」走两态并出图、修一版后版本条出现（radiogroup 语义）、采纳条提交后**真调用到** `adopt_generated`（不 mock：集合经真实端点创建、素材真落盘，再从服务端读回集合成员与 `triage` 取证）且携带集合 / 标签 / 启用、成功后按钮变「已存入」+「查看素材 ↗」且面板不关闭不清空；另有 5 例独立评审回归（设置已预载时的首帧 / 画幅预置与下拉同步 / 抽屉收成 72px 竖条 / 同容器重挂载作废旧在途请求 / 手写 `{{变量}}` 的填值表单），对修复前产物 5 例全红、修复后全绿。**生成与修图的传输层在服务层接缝 monkeypatch（假 PNG），零真实出网、零付费调用**（采纳是本地零网络动作，走真实服务端）；中间态用 threading 闸门确定性观察（不加闸门时中间态只存在数毫秒，断言会随机失败）。

### Changed
- **体积锚**：`tests/test_build_ui.py` 新增共享产物三项档位（`imagegen.js` ≤24,000 / `imagegen.css` ≤6,000 / `views/article-apply.js` ≤5,000，C5 已交付 2,792B、缺席分支只为未交付批次保留）+ `test_shared_products_registered_and_within_caps`（在册 / 在档 / 装载顺序 / 不进壳）；`tests/test_studio_ui.py` 的 JS 语料纳入 `assets/imagegen.js`（脚本计数 18→19）、`CONTRACT_PATHS` 登记 `/api/action/edit_image` 与 `/api/media/preview/tree`（C2 后端先行时留的登记位）、IME 守卫总数 24→25（共享块的容器级 keydown 委托走 `on()` 助手，不进「内联」计数）；`tests/test_plugins_ui.py` 新增共享产物逐件真断言（`TOTAL_MAX` **不动**）。
- **手写总量越线与本锚最后一次调整**：手写总量 778,369→809,241B（+30,872 = imagegen.js 23,956 + imagegen.css 5,981 + core.js 接线 935），越过 `TOTAL_MAX` 780,000B 29,241B。本批任务书原写「TOTAL_MAX 不抬高、只如实上报水位」；经升级由用户裁决（2026-12-01）**`TOTAL_MAX` 780,000→810,000**（覆盖实测，留 759B 余量），越线事实记入 `test_plugins_ui.py` 的 `TOTAL_MAX` 注释档与本提交说明。**这是本锚的最后一次调整**：此后 C5/C6 再撞 `TOTAL_MAX`，一律先做零行为变化瘦身，不许再抬数字。真正的硬门（分档锚 imagegen.js ≤24,000 / imagegen.css ≤6,000 与 gzip 双轨）全部仍绿。

**闭环收口 C1：后端地基。** 采纳一步入集合/打标签/默认启用、素材列表改按时间排序、集合写锁、质量环修复稿退出文章队列、`op=edit` 血缘校验位。纯后端批次，前端接入在后续批次。

### Added
- **采纳参数化**：`POST /api/action/adopt_generated` 入参增 `collection_id` / `collection_name`（配 `collection_color`，与 id 互斥）/ `tags` / `enabled`（形状错 400）。落素材之后新增**副作用阶段**：写 `triage.tags`、并入集合（`collection_id` 并入既有；`collection_name` 按名复用、不存在才新建，缺省色 `indigo`）、置 `triage.enabled`；出参增 `collection` / `tags` / `warnings`，`material` 与 `tags` 反映盘上现状。副作用互相独立，任一失败**不回滚素材**、如实进 `warnings`；同一预览的回放请求（双击/重放）同样按本次入参写 tags/并入集合——此前回放直接回首次结果，第二次点采纳带的集合/标签会被静默忽略。服务层漏出的裸 `ValueError`（如 `add_material` 的 immutable 冲突）在动作层显式映射 400，不再漏成 500。
- **集合写锁与并集追加**：`collections_service` 新增 `append_members(cid, ids)`（读-并-写，采纳副作用专用）；全部写函数的读-改-写段进 `_LOCK`——此前采纳与前端「+集合」同时写会丢更新。既有 `add_members` 仍是全量替换。
- **素材列表排序参数**：`GET /api/materials?sort=recent|score`（`query_scored` 同名参数；枚举外 400）。
- **血缘 `op=edit`** 进 `PROVENANCE_OPS` 与单链豁免白名单（指令式修图采纳的血统动作位；`image` 仍只许一段链、`derived_from` 必空，两条结构性约束零放宽）。写入面与 `edit_chain` 归后续批次。

### Changed
- **素材列表默认排序由「评分降序」改为「时间降序」**（`sort=recent`：`fetched_at` 降序，`score` 只作并列时的次序）。AI 生成图没有评分，旧默认下沉底再被 200 条截断——采纳后在列表里找不到；现在新采纳的图天然在顶部。旧行为显式 `sort=score` 取回。**所有不带 `sort` 的 `GET /api/materials` 调用同步受影响**：编辑器引用搜索（`q&limit=8`）、创作台「我的素材」池（主路 `limit=200` 与按源补拉 `source=&limit=100`）、创作台人物卡池（`limit=500`）、极速启动候选（`limit=12`）现在按时间而不是按分数取前 N 条（**本条更正**：按源补拉与人物卡池两处是 C5 复核时补记的，初版漏写）；`type=image|video` 的选图器本就按时间（无分并列），无变化。合规处置见 C5 条目「排序语义钉回」——这几处已显式补 `sort=score` 取回旧语义。
- **采纳默认启用**（待裁决①）：`triage.enabled` 由恒 `False` 改为默认 `True`——采纳是人工动作，即「创作者认可」。仅当素材没有 AI 置信判定（`triage.confidence` 为空）时置真，已有 AI 判定（不论置信高低）保持关闭（C7 修复批更正措辞：原写「有低置信判定保持关闭」，实现与测试都是「有任何置信判定即不置真」）；入参 `enabled:false` 可显式不启用。默认置真**只在首次采纳那一次生效**（落素材或同图去重命中）：同一预览的回放（「再采纳一次」）不重复应用，不会把用户此后的手动关闭改回去；判定基准是盘上当前行。每次采纳因此多追加一行同 id 的 triage 行（落地行仍是 `enabled=false`，读序同 id 末次胜出）。读侧实际受影响的是选题雷达的星标池（`starred=true, enabled=true`）：被星标的采纳图此后会进入；素材列表/发现页本就不按 `enabled` 过滤。
- **行为变更：质量环修复稿 `<stem>.quality_fix.md` 不再进文章队列**。它带完整 frontmatter（含 `title`），此前会作为重复文章出现在 `/api/articles`；现在只有原稿一条。`plan_service` 的同名排除集同步（`musespiral plan` CLI 与 Studio 排期周历不再出现重复条目）。若此前靠修复稿出现在队列里对照两版，改为在详情页版本池对比；按路径直接打开修复稿不受影响。

**闭环收口 C2：修图传输与预览版本树（后端）。** 指令式修图走 Kontext 一族、预览旁车扩成版本树、采纳写入修图血缘、两个新路由。纯后端批次，前端接入在 C4/C5。

### Added
- **指令修图传输 `media_gen.edit_image`**：同一出口、同一端点（`POST /images/generations`），JSON 传输、图片以 base64 data URL 进图片字段——按硅基流动官方 OpenAPI 的两个 schema 逐键核对：Kontext pro/max 用 `input_image`（可带 `aspect_ratio`，官方只写「21:9 ~ 9:21」，表外比例按长宽比就近折算）、Kontext dev 用 `image`（官方 schema **没有** `aspect_ratio`，给了也不发，成图保持原图比例）。只支持硅基流动传输（OpenAI 形状档案拒「该档案不支持指令修图」）；输入图 ≤ 4 MiB（base64 后请求体 ≈ 1.37 倍，服务端可能拒大请求）；超时沿用 180s；密钥只进 Authorization 头、异常文本零回显（canary 测试加一条）。模型随档案：档案模型不是 Kontext 族时落默认 `black-forest-labs/FLUX.1-Kontext-pro`（待裁决④：pro 比 max 便宜；max / dev 经档案可选）。
- **方言表两条 Kontext**：`kontext`（前缀 `flux.1-kontext`）与 `kontext-dev`（前缀 `flux.1-kontext-dev`），负向不支持、提示「Kontext 不支持负向，改写进指令」。两条排在 `flux` 之前——`dialect_for` 按表序做前缀匹配，此前 `flux` 的前缀会吃掉 `flux.1-kontext*`。
- **`POST /api/action/edit_image`**（新）：`{confirm, prompt, base, prompt_id?, values?, size?, aspect_ratio?, seed?, profile?}`。`prompt` 即修图指令；`base` = 父节点 id——16 hex 的未采纳预览，或 12 hex 的已采纳素材（采纳即删预览，被采纳过的图只能从素材再修）；`aspect_ratio`（W:H）缺省时若显式给了 `size` 则由像素串约分出比例（1536x864 → 16:9），都不给则保持原图比例；`prompt_id` / `values` 只作溯源写旁车。同步、不建 job。形参错 / 父节点不可读 → 400；未配置 / 档案拒修图 / 网络错 → 200 `{ok:false}`。出参 = 预览结果 + `op` / `root_preview_id` / 父指针 / `aspect_ratio`。
- **预览版本树**：旁车新增 `op` / `parent_preview_id` / `parent_material_id` / `source_kind` / `root_preview_id` / `edit_instruction` / `aspect_ratio`（给了才写，老旁车零变化）。`root_preview_id` 从父旁车继承，继承不到（父是素材 / 父旁车已不在）自己作根。`GET /api/media/preview/tree?id=<preview_id|material_id>`（新）按根汇总**未过期**节点 `{ok, root, nodes:[{preview_id, op, edit_instruction, w, h, bytes, created_at, adopted, material_id?, parent_preview_id?, parent_material_id?}]}`；已采纳节点旁车已删，以 `adopted=true` + `material_id` 呈现（字段读素材 meta 反推）；给素材 id 则反查它所在的那棵树。**版本树是会话便利不是资产**（待裁决⑤）：随预览 24h GC 消失、不单独延长，要长期保存某一版请采纳；已采纳节点与预览的对应关系只活在进程内，Studio 重启后已采纳节点从树里消失（未采纳节点仍在）。
- **采纳血缘**：修图预览采纳时 `provenance.chain` 仍一段 `{from_id: 父素材 id | "ai", op: "edit"}`（`image` 单链、`derived_from` 必空两条约束零放宽）；`payload.meta` 新增 `edit_instruction` / `aspect_ratio` / `source_kind` / `parent_material_id`（缺省不出现）与 `edit_chain`——从旁车向上回溯的修图史，根在前（`{op:"generate", prompt}` / `{op:"edit", instruction}`），上限 8 段，超出保头 3 + 尾 3 并插一条 `{"op":"…","note":"中间 N 步略"}`，再截时省略段数累计。`SIDECAR_PROMPT_KEYS` 扩为 8 键：`root_preview_id` / `parent_preview_id` 是会话便利，**不进**素材 meta。
- **血统 tab 标签**：`assets/lineage.js` 的 OPS 表补 `edit:'指令修图'`（C1 交接，`op=edit` 素材的展示面；测试把标签表与 `PROVENANCE_OPS` 对拍）。

### Changed
- **路由面**：POST 99→100（`/api/action/edit_image`）、GET 59→60（`/api/media/preview/tree`）；`CONTRACT_POST_EXACT` / `CONTRACT_GET_EXACT` 与三处面计数锁同步。`test_studio_ui.CONTRACT_PATHS` 本批不动——它是前端字面量集合（等值断言），两条新端点的前端字面量随 C4/C5 前端批出现时再登记（`/api/prompts/export` 同判例）。
- **测试门判据**：`test_version_pyproject_matches_changelog_head` 由「版本串出现在 CHANGELOG 前 2000 字符内」改为「第一条非 Unreleased 的 `## [x.y.z]` 标题 == pyproject version」——Unreleased 段变长后原窗口代理误红，结构化判据更贴门意也更严。
- `Qwen/Qwen-Image-Edit` 未进首批（官方请求契约待核实）；画笔 / 选区 / 掩膜 / 撤销栈不在范围（§7.5 红线）。

### Fixed
- **采纳失败不再拖垮版本树**：树位置登记改为**落库成功之后**才写（此前先登记再落库——落库失败或旁车孤立时预览同样被删，登记表留下没有采纳对应的孤儿条目，此后查这棵树恒 500）；查树的快照也只带有采纳对应的条目（独立评审修正①）。
- **已采纳祖先的修图史不再丢**：祖先预览先被采纳（旁车随采纳删除）后，后代再采纳时 `edit_chain` 改为经进程内回放缓存接上该祖先素材的链；此前从断点起算，「生成 → 修图 → 先采纳原图 → 再采纳修图」的修图会丢掉 generate 根（独立评审修正②）。血统链 `provenance.chain` 不变（父在旁车里是预览时 `from_id="ai"`，§7.4）。

**闭环收口 C3：应用改写端点与封面后端。** 把 AI 改写稿 / 质量环修复稿一键应用到原文（整篇或按选段），「设为封面」后端复用核实，并处理 C1 / C2 评审记录在案的后端加固项（范文抽取一处遗漏 + C2 六项）。纯后端批次，应用改写 UI 在 C6、封面串与裁切预览在 C5。

### Added
- **`POST /api/article/apply`**（新）：`{confirm, article, source, scope?, selected?}`。`source` = `annotated`（按批注改写稿 `<stem>.annotated.md`）或 `quality_fix`（质量环修复稿 `<stem>.quality_fix.md`）。`scope=all`（缺省）整篇换成产物正文；`scope=selection` 只把与选段相交的改动块换成修复稿里的对应行（按段替换）——**仅 `quality_fix` 支持**（待裁决②：批注改写稿是整篇改写，取不到「对应片段」，`annotated + selection` → 400 并写明只支持整篇）。选段须在原文正文里恰好一处命中（0 / 多处 → 400）；选段落在修复稿没改的段落 → 400「没有对应改动」；对应片段由 difflib 按行精确对齐得出，不做相似度匹配。对齐之前先把产物正文首尾的换行对齐原文：两种产物都经 `frontmatter.dumps` 落盘，`---` 后恒带一个空行、没有文件尾换行（质量环的正文还先 `.strip()`；批注改写稿未带围栏时首部空行原样保留，可以不止一个）——那是落盘形态不是改动，不抹平的话原文末段（或紧接 frontmatter 的首段）会被当成假改动块，选中未改动的段落也会「应用」、整篇应用还会丢掉文件尾换行。落盘走编辑保存同一条路：应用前当前版自动入版本池、frontmatter 字节不动、原子写；同步文件操作，不建 job。返回 `{ok, backup: "<stem>.md.bak.<时间戳>", applied: "all" | N 处}`；文章 / 产物不存在 → 404 可读（点名产物与生成方式）。服务层 `services/article_apply.py` 只算新正文，落盘在表现层经 `annotations._save_body`（现返回备份路径）。
- **封面「设为封面」后端复用**（无新端点、无行为变更）：`POST /api/action/cover` 已接受 `route:"from-image"` + `image`（root 内相对路径，即 `insert_media` 复制进 `media/` 后的返回值）+ `write_back`；`write_back` 只在 `platform` 为空或 `mp` 时写 frontmatter `cover`（并入版本池），其它平台只落 `cover.<platform>.png`、文章字节不动。此前只有服务层测试，补了 HTTP 面测试锁住这条前端串（C5）依赖的三件事。

### Changed
- **路由面**：POST 100→101（`/api/article/apply`）；`CONTRACT_POST_EXACT` 与两处 POST 面计数锁同步（`test_compose_novel` / `test_localbook_service`）。`test_studio_ui.CONTRACT_PATHS` 本批不动——它是前端字面量集合（等值断言），`/api/article/apply` 的前端字面量随 C6 应用改写 UI 批出现时再登记（C2 同判例）。
- **行为变更：`musespiral style init` 不再把质量环修复稿当定稿范文**。`<stem>.quality_fix.md` 沿袭原文 frontmatter（`status` 同为 reviewed / published）且 mtime 更新，此前会按 mtime 抢在原稿前被选为范文来源（与 `.annotated.md` 同类的遗漏）；现在与批注改写稿一并排除。已生成的 `style_samples.md` 不受影响（该文件拒绝覆盖）。

### Fixed
- **C2 评审记录的后端加固项**（与 `article_apply` 无关，同属后端）：
  - `POST /api/action/edit_image` 的 `size` 宽或高为 0（如 `00x00`）：形状门只认位数，约分时 `gcd(0,0)=0` 再整除 → 500；现在提交期 400 可读（`00x768` 这类会约分成无意义比例的同样拒）。
  - `GET /api/media/preview/tree`：节点清单在锁外快照之后才读图像大小，其间节点被并发采纳 / 删除会抛 `FileNotFoundError` → 500；现在已登记采纳的按 `adopted=true` 呈现、否则跳过，读面不 500。
  - 版本树的已采纳节点按同一 24h TTL 过滤（待裁决⑤「版本树随预览 24h GC 消失」）：此前只活在进程内、不过期，盘上节点消失后它留到重启或挤出。
  - `generate_image` 对 Kontext 族档案（修图模型）在出网前给可读 `MediaGenError`（「文生图请换档案」）：官方 Kontext schema 没有 `image_size`，此前把通用像素串发出去、注定被拒。
  - 带 `prompt_id` / `values` 的修图预览不再给提示词记录记 `stats.previewed` / `stats.adopted`（§7.3：修图里只作溯源；溯源四键照写旁车与素材 meta）。
  - 补服务层与传输层的接缝合测：`preview(op=edit)` 不替身、走到真实 `edit_image`（FakeOpener 零真网），覆盖输入图魔数 ext → data URL MIME 键、以及 `aspect_ratio` 回到出参与旁车。

## [0.7.2] - 2026-12-01

**Studio 预览与渲染五项修复。** 修复素材抽屉、封面生成、中文/括号路径资源、Live Preview 引用块换行及文章预览宽度溢出问题。全量测试 4,198 passed。

### Fixed
- **素材库预览抽屉布局与 frontmatter 剥离**：`payload.py` `_materials_render` 通过 `_split_head_body` 剥离 YAML frontmatter（不再将分隔线 `---` 误渲染为巨大 Setext `<h2>`）；`material.css` 优化 `#mat-drawer` 滑出宽度与 `.mat-mdframe` 高度（`58vh`/`420px`）及窄屏回退。
- **URL 编码资源路径解析**：`assets.py` `_asset_url` 与 `_media_url` 在磁盘解析前执行 `unquote(raw)`，修复中文或含特殊字符路径的图片无法加载问题。
- **文章渲染图片居中与防溢出**：`renderer.py` 对段落/列表/引用内的图片统一走 `_inline_image`，并在 `_wrap_document` 注入 `img{max-width:100%;height:auto}`；`platforms/wechat.py` 新增 `_html_to_plain` 在提取摘要前剥离 `<style>...</style>`，避免样式文本渗入公众号 digest。
- **封面副标题过滤 HTML 与纯图段落**：`cover.py` `_title_and_hook` 剥离 HTML 标签并跳过仅含图片的段落，防止 `<img ...>` 原始标签写入 SVG 封面副标题。
- **编辑器 Live Preview 与详情页布局**：`ui.js` `mdToHtml` 引用块改为 `q.map(esc).join('<br>')` 保留换行；`article.css` 固定 `#detail-tabs`、设置 `.pv-stage` `min-width:380px` 及 `max-width:1480px` 下 `.edit-layout` 自动换行。

## [0.7.1] - 2026-12-01

**硅基流动文生图传输层修复 + 真实出图实测通过。** 0.7.0 带出的媒体生成只在假响应上验过，对硅基流动从未可用；本次按官方 OpenAPI 逐项核实重写传输层，并用真 key 走通完整链路（Z-Image-Turbo / 768×1024，12.8 秒出图，成图符合提示词）。全量测试 4,190 passed。

### Fixed
- **硅基流动图像接口七处不兼容**：尺寸字段改为 `image_size`（按模型家族折算，FLUX.1 系列必填）、不再发 `n` / `response_format`、响应同时认 `images[].url` 与 `data[].b64_json|url`、模型名归一为带厂商前缀的完整 ID、各家族尺寸词汇表（Qwen-Image 1328×1328 系、Z-Image 512×512 系、FLUX.2 等）、方言表按「整串或最后一段」匹配带前缀的模型 ID、新增国际站预设 `siliconflow-intl`（两站 key 不通用，此前国际站 key 根本配不进来）。此前照搬 OpenAI 形状：FLUX.1 缺 `image_size` 直接 400，`image_size` 有默认值的模型则**先扣费生成、再在解析响应时失败**。
- **生成超时 120s → 180s**：实测硅基流动网关约 121 秒才回自己的 504（`Model service timeout`），客户端早一秒抢跑会把服务端的明确报错换成含糊的 `TimeoutError`，看起来像本机网络问题。
- **采纳幂等指纹计入 `generated_at`**（秒级时间键）：同一张图跨秒再次采纳会被当成另一张素材，内容寻址去重名存实亡（两处测试因此随时钟偶发失败）；指纹改为「时间键置空后的标注字节」，去重命中时也不再覆盖既有文件（避免磁盘字节与既有行的 `meta.sha256` 对不上）。
- CI（Python 3.10）：`tomllib`（3.11 才进标准库）的使用点改为如实跳过——`package-data` 声明核对在 3.10 矩阵上 skip，文件存在性核对在任何版本都跑。
- CI：缺 playwright 的环境里 `browser` 标记的用例现在自动跳过而不是失败（规则此前只写在标记说明里，未落实成钩子；Release/CI 工作流自 0.6.0 起因此常红）。pytest 9 起函数内的 `importorskip` 会直接报错，用例不必再各自设防。

### Changed
- `media config --provider` 支持 `siliconflow|siliconflow-intl|dashscope`，帮助文本说明两站 key 不通用；未配置时的引导文案同步。

## [0.7.0] - 2026-12-01

提示词中心：Studio 新增「提示词」视图，把图像提示词当资产管理——版本、变量、AI 起草、导入导出与起步模板。自 0.6.0 起在专属分支分五个阶段实施，每阶段经独立评审与第三方复核，全量测试 4,146 passed。

### Added
- **提示词库**：一条提示词一条记录（`~/.musespiral/media_prompts.d/<id>.json`），列表 / 搜索 / 类型与标签筛选 / 常用星标；每次保存追加一版（上限 50 版，超出时最旧一版出列并提示），版本页可看两版差异、恢复为新一版，用法页看使用统计。
- **模板变量与一键带入生成**：正文里的 `{{变量}}` 可声明标签 / 提示 / 选项；使用面板填值后实时预览最终文本，缺值点名并把焦点移过去；`generate_image` 接受 `prompt_id` + `values`，由服务端渲染（缺值 400），记录里的画幅与档案作默认、请求可覆盖；预览可「存为素材」，预览 / 采纳次数按版本记回提示词；素材库生成面板可「从提示词库选」，手写生成的预览可「存为提示词」。
- **AI 起草与打磨**（任务键 `prompt_compose` / `prompt_refine`）：一句话想法 → 候选提示词（缺省 3 条，可要 1–3），或对当前提示词列出改进点并给改写版。候选只是草稿：采纳进编辑器，点保存才入库；「换一批」与打磨不读 AI 缓存。
- **导入导出与起步模板**（视图头部与空态有入口；导入走两段确认，同名 id 可跳过或改名）：`GET /api/prompts/export` 与 `POST /api/action/prompt_import` 是同一种 JSON，任一项不合法整批拒且一条不写，id 撞名可跳过或改名；`POST /api/action/prompt_seed` 载入 6 条随包起步模板（占位内容、不含模型名），按 id 幂等。

### Changed
- `generate_image` 的模型改由媒体档案决定（入参 `profile`；档案不存在或未配置 → 400），素材库生成面板的模型芯片换成「媒体档案」下拉；`params` 收紧为白名单，只认 `negative_prompt`（≤ 2000 字符），其余键 400。
- 负向提示是否随请求发送由方言表决定（FLUX 系不支持，其余未核实按不发处理），记录里的负向文本照存；`GET /api/prompt` 附带 `negative_policy` 供界面说明。
- README 视图数对齐 13；ARCHITECTURE 增「提示词中心」一节；DATA_LAYOUT 补 `media_prompts.d/`。

### Fixed
- 确认框打开期间，⌘K（命令面板）、⌘1–7（视图切换）等全局快捷键仍然生效；且两个确认框叠放时，点一次「确认」会同时触发两个回调。现在确认框打开时全局快捷键一律失效（Esc 仍为取消），新确认到来时先把未决的那个按「取消」结算。
- 素材库生成面板的模型按钮此前实际无效（选了也会被档案里的模型覆盖），现改为「媒体档案」下拉。
- 人物卡的幂等去重把秒级时间戳也算进了「内容相同」的比较，同一张卡跨秒重复提交会被误报为「已存在且内容不同」；现在比较时忽略时间戳。

## [0.6.0] - 2026-11-26

三线扩展 + 双闭环打通 + 发布真跑通。自 0.5.5 起 9 个提交、全量测试 3,584 passed。

### Added
- **本地 TXT 书籍（B1）**：core/localbook 五模块（编码探测 UTF-8/GB18030/Big5、章节规则族+自定义 JSON 规则、目录规整、现读章节）+ 书架 CRUD/6 端点 + from-local-chapters 素材化（正文不复制，只读磁盘原文件）。
- **视觉编辑 2.0（B2）**：Element 层级扩展（z/opacity/locked/visible/blend）+ Background 五型（纯色/渐变/径向/纹样/图片）+ image_slot + 6 个新模板（共 11）+ 三栏编辑器（模板图层/画布/属性背景）+ 发布中心封面深链入口 + 文章搜索 datalist。
- **多媒体与视频发布（B3）**：本地视频登记（ffprobe 时长+ffmpeg 首帧、缺席如实置空）+/media/ 双域只读路由+编辑器插入媒体（图引用/:::video 块）+channels/douyin/xhs 视频物料包（video.mp4/poster/meta.json 含章节时间点/README）。
- **书籍搜索实时渐进重设计**：引擎 SSE /search/stream 逐批推送、并行/串行双模式（串行乱序+单源 6s 上限）、前端渐进渲染（源计数/逐源分组/停止）、详情懒加载（成败有话）、返回列表保持、网页阅读三步骤条。
- **素材查看器四型内容面**：text/crawled→Markdown 沙箱 iframe 渲染+原文切换、>3 万字大小门控+加载全部、localbook 现取全文、image 灯箱、video 内嵌播放。
- **跨源去重与分页**：按 (name,author) 归并且保留 variants 源清单、诚实计数（命中/去重/已显示）、显示更多分批、N 源变体换源阅读。
- **musespiral 手册**：7 篇设计/架构/特色/实现文档+13 张图+16 张截图，经 dir 源导入 Studio 素材库，可直接入池写作。

### Fixed
- **45004 发布阻断**：公众号 digest 上限 120B，中文 3B/字×54=162B 超限——UTF-8 安全字节截断（回退完整字符边界防乱码）；实测草稿创建成功（media_id 已返回）。
- **40164 IP 白名单**：PolessVPN TUN 全局劫持出口 IP 漂移——代码层绕行尝试（curl --interface 物理口），最终以关闭 VPN 直连解决（环境问题如实登记）。
- **手册入库三缺陷**：dir 源采集只存 local_path 不存正文（无法检索/AI 拿空）→ 落 payload.text；创作池只补拉 localbook 单源 → 泛化为所有启用 dir 源；搜索只看顶层 title → 兼容 origin.title。
- **渐进搜索四断点**：localbook 素材无 payload.text 致 AI 生成空/池不可见、素材池 score 截断、API 参数名 source_id/source 混用、launchd PATH 缺 homebrew 致 ffprobe 探测失效。
- **视觉编辑五缺陷**：发布中心零入口、导出产物路径不明、article-long 参数空（服务端取材+前端回填）、下拉无搜索、模板切换选中残留。
- **审查批回归三连**：detail 包形态误删、_IMMUTABLE_CACHE 常量丢失、Python heredoc \n 断链致整份 JS 语法错误——全部恢复并新增 node --check 语法门。
- **双闭环 F1 批**：导出默认 B 路（产物可寻）、章标题从正文剥离、媒体选择器显示标题、pack overwrite 参数、大文本门控边界。

### Changed
- 书籍搜索默认并行模式（32 线程/45s deadline 部分结果），串行观察模式供本地学习。
- 视觉导出默认后端 B 路（服务端产物落 .design/），A 路明确为浏览器下载语义。
- PyPI 0.5.5 → 0.6.0；生产 runtime 同步升级。

## [0.5.5] - 2026-11-25

前端全景审查（21 截图 × 代码核查对抗性审查）驱动三批打磨落地。

### Fixed
- **图标失控（P0）**：`mdpubIcon` 生成的 SVG 无 `width/height` 属性，部分渲染路径（源卡片/搜索结果组头）不在 CSS 约束选择器覆盖内 → 源卡片下半巨箭头、搜索结果 1153px 图标；生成端 TAG 加固定尺寸根治全站。
- **搜索失败渲染成「0 结果」（P0）**：源中枢统一搜索 job 失败（引擎超时）时被静默吞成「书籍里没找到」——用户无从分辨引擎故障与真无结果；补 `failed` 分支：错误卡（「引擎读取失败：<原因>，这不是没有找到」+ 重试按钮）+ 引擎行联动失败态 + 组头 ✕ 标记。
- **读取失败伪装空态（P0）**：11 处 `getJSON` 空 catch 把服务端故障显示成「还没有数据」（loadSources/loadStats/loadColls/…），用户把故障当配置问题排查；新增 `loadFailHTML` 公共失败卡（警示配色+重试）统一改造。
- **批量裁决两处回归**：`cmBlocksClick` 重构丢失 `var` 声明致 `sb is not defined`（块区点击全断、decide 请求不发）+ `data-cm-keepall` 属性孤立引号吞后续 HTML；13 e2e 全绿。

### Added
- **素材→创作直通**：素材行与详情抽屉加「加入创作」——有 composing 会话直接入池（单会话）或多会话选择弹层；无会话跳创作工坊并提示；补上素材库侧唯一的闭环断链。
- **FAIL 徽章直链**：发布中心文章卡 FAIL 徽章可点 → `#article?tab=checks`（修复路径直达，原默认进编辑 tab）。
- **草稿块批量裁决**：「全部保留（N）」按钮，逐块走单块 decide 接口带进度反馈。
- **搜索等待计时**：骨架屏「已等待 Ns」动态文案（长搜索不再无反馈静默等待）。

### Changed
- **浮层统一收口**：视图切换自动关闭命令面板/阅读面板/全局弹层（原 ⌘K 跨视图残留遮挡页面）。
- **空库首落地**：无 hash 首载且文章/素材双空 → 落地源中枢（流程起点）而非发布中心（流程终点）；空库显示「三步走：接源→攒素材→写成稿」主线横幅。
- **badge 口径说明**：侧边栏三徽标加 title（素材=未读/发布=待审/源=异常源数）。
- README 视图数对齐（12 视图）；设置页 AI 卡补 `ai config` CLI 指引。

## [0.5.4] - 2026-11-25

### Added
- **本地目录源（dir）采集落地**：注册本地文件夹 → 扫描 .md 文档 → 引用型素材（只记路径不复制正文，与知识库同族语义）；重扫幂等；`config.path` 注册必填。
- **源中枢重设计（源=流水线输入端）**：9 列技术表 → 源卡片（读什么→得什么/只在本机或会访问外网/素材·未读·上次正常）+ 流水线位置条（源中枢→素材库→创作工坊→发布中心）+ 「还能接什么」连接器目录；与「插件」页同一套输入/处理/输出词汇，新人可触类旁通。
- **添加源对话框**：选类型卡 → 填一件事 → 「测试连接」（登记前探测，`POST /api/sources/probe` 零落盘，失败是信息不是错误）→ 接上（源 id 自动生成，不再要求手填 kebab-case）。
- **统一搜索**：一个输入框三路——书籍（bookengine job）/ 素材（素材库）/ 网址（粘贴即网页阅读）；引擎缺席时书籍组降级说明，素材与网页不受影响。
- **阅读面板（独立 reader 视图）**：书籍详情（封面/作者/换源/目录）→ **点章先读后决定**（`GET /api/book/chapter` 零落盘代理，超长截断 200k）→ 选章入素材库（本章/最新 5 章/最新 10 章）；网页读完 → 存入素材库（确认闸）/ 存入待决区；字号·纸张/夜间·专注模式。

### Fixed
- **URL 导入书源后订阅管理为空**：从 URL 导入书源包（语义即「订阅一个书源包以便自动更新」）落库成功后自动登记订阅，消除「导入成功但订阅里什么都没有」的困惑；JSON 纯文本导入不登记。`import_apply` 响应新增 `subscribed` 字段。
- **底栏版本号硬编码漂移**：模板写死 `musespiral v0.5.2`，发版后不同步；改为构建期从 `__version__` 注入（`build_ui._inject_version`）。

### Changed
- 测试环境脆弱性修复：引擎契约测试改为打桩「不可达」，不再假设本机 8792 端口一定空闲（本机可跑真实 JVM 引擎时原测试会误红）。

## [0.5.3] - 2026-11-24

遗留问题 W16-W19 四工作流落地（体积口径/订阅前端/真引擎/DOM 测试层）。

### Added
- **订阅管理前端**（W17）：书籍视图订阅子态全 CRUD——列表（URL/间隔/静默/状态灯）+ 新增/更新 + 删除确认 + 单源/全部刷新，消费 5 个 booksource 端点。
- **Playwright 书源引擎**（W18）：`browserRule` 子对象（纯 CSS 选择器，不动 legado 键名）驱动本地 Chromium 抓取，四方法（搜索/详情/目录/正文）与 bookengine 同契约；引擎检测顺序 mock→JVM→Playwright→缺席，状态灯如实三态；`examples/booksources/` 三个示例源。
- **DOM Snapshot 测试层**（W19）：11 视图 + 书籍三子态真实浏览器断言（13 用例），首批退役 19 个字符串锚。

### Changed
- **体积口径双轨**（W16）：首屏 gzip ≤50KB / 单视图 gzip ≤15KB 成硬门；磁盘总量降为观测告警（原门量的是仓库体积非用户体验，web.dev 行业标准挂传输面）。
- bookengine 自检 `check_endpoints` 修正 `cli.book_toc`→`cli.toc`（原方法名笔误致自检异常）。

## [0.5.2] - 2026-11-23

发布前全功能实测批（46 CLI / 128 端点 / 12 插件 / 11 视图，真实浏览器 + 真实 API 全扫）。

### Fixed
- **素材库「沉浸」布局不展开**（实测 0/200 行）：`<details>` 的 `open` 被误写成多余 class 名
  （`class="mat-row open"`）而非 attribute，三种布局切换在视觉上全部失效。修为真 attribute。
- **书籍搜索此前是空壳**：灰灯与体验模式已就绪，但按 Enter 只弹「R4 批开放」提示不发请求。
  接上 `POST /api/book/search` → job 轮询 → 结果卡渲染 → 点结果进详情（12 章目录）。
- **bookengine 缺管理入口**：新增 `musespiral bookengine status|demo|check` 三命令 +
  三态灰灯（未建设/体验模式/可搜）+ 解释型引导卡 + 体验模式一键开 + FAQ 章节。
- **书源 URL 导入慢**：`preview`→`apply` 重复拉取 20MB（30.5s→13.0s，URL 原文一次性缓存）。
- **导入默认选中丢失**：分组代表取末条，末条是「已最新」时整组漏选（0→30 条）。
- **误导读时提示**：原文案「大包约 1-2s」实为 10-25s，致用户误判卡死关窗口；改真实计时器。

### Added
- `/api/healthz` 五键健康探针 · `musespiral doctor` 五项环境预检
- 文案一致性门（7 条机器门：CLI/状态词/插件计数/GIF/版本）
- `scripts/release.sh` 发版一条龙（清 pycache→文案门→构建→冒烟→隔离 venv twine→tag）
- `docs/DATA_LAYOUT.md` 数据面语义表（19 项家目录+6 类文章形态）
- CI 发版流水线（release.yml：tag→测试→构建→pycache 断言→gh release）

### Changed
- `agent_service` 1,046 行 → `services/agent/` 四簇包 + 20 行 facade（最大文件降至 422 行）
- CI 首次全绿（此前从未通过：uvx 未预装 / 裸 pytest 缺 sys.path / 依赖面缺 numpy 等 20 处环境耦合）

---

musespiral 全部期次变更记录。格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，按期次组织（F 编号对应主设计文档 `docs/项目方案/musespiral-公众号图文自动化设计.md` §九~§十八）；日期为该期落地日期。

## [0.5.1] - 2026-11-23

> 运维发布改良 W1 波（正典=`docs/项目方案/musespiral-运维发布改良设计-2026-11-23.md` §二）的收口小版：健康/诊断面 + 运维建制 + CI 发版流水线，零行为变更（既有端点与契约锁全部原样）。收口时全量测试 **3231 passed / 1 skipped**（2026-11-23 实测，文案一致性门 7 条同绿）。

### Added

- **CI 发版流水线 `.github/workflows/release.yml`**（2026-11-23，W1-B3；tag `v*` push 触发：安装（与 ci.yml 同法 `pip -e .[test]`）→ 全量测试（同 ci.yml 命令）→ 构建前清 `__pycache__`（判例 J4 第一道）→ `python -m build` → **wheel pycache 断言**（`unzip -l | grep -c __pycache__` 必须为 0——0.5.0 缺陷 CI 化）→ `gh release create` 附 wheel+sdist（`permissions: contents:write` 最小授权）；**不上传 PyPI**——判例 J9（token 不进 CI secret），上传保持本地 `scripts/release.sh --upload`，两者分工以 workflow 头注释固化；独立 **zizmor job**（`--no-online-audits --persona auditor --min-severity high` 门：release.yml 有 High 即红；全目录扫描只记录——既有 ci.yml 的 2 High 留待既有 CI 改良批，不阻塞本线；actions 按 commit SHA 钉死）
- **`GET /api/healthz` 五键健康端点**（2026-11-23，W1-B1 as-built；设计原文「GET /api/health 五键」有事实性错误——九键面板 F20 已存在且前端 4 处消费，故实施裁决=新增 `/api/healthz` **轻面**：`{ok, version, uptime_s, jobs_pending, materials_total}` 恰五键机读（探针/`ctl.sh health` 专用，version 取安装态 `importlib.metadata`，未安装回退 `__version__`），刻意不入前端字面量集——旧九键 `/api/health` 一字不动，前端零字节；契约锁 GET +1，health 测试锁五键形状（J2：只断言 200 不算过）；全量 3231 绿（+11））
- **`musespiral doctor` 五项预检命令**（2026-11-23，W1-B1；credentials 凭证可读 / ai.json 配置形态与默认档案可达性（**不真实出网**——预检≠探活，探活是既有 `ai check` 的事，J9 边界）/ ffmpeg 在 PATH / kb_root.txt 指向存在目录 / 磁盘剩余水位；终端绿黄红三色表 + 退出码（全绿 0 / 有黄 1 / 有红 2）+ `--json` 供脚本消费；三路径测试：缺凭证→黄+exit1、全绿→exit0、ffmpeg 缺→黄不红；本地 `ctl.sh` 增 `doctor` 转发）
- **`deploy/log-rotate.sh`**（2026-11-23，W1-B2 as-built；设计原文 newsyslog 方案**证伪**——launchd 服务无 pidfile，重命名式轮转后进程继续写旧 inode；改 copytruncate 原地截断保 inode，`~/.musespiral/logs/studio.log` 2MB 真实文件链式轮转验证过）
- **`docs/DATA_LAYOUT.md` 数据面语义表**（2026-11-23，W1-B2；60 行覆盖 `~/.musespiral` 19 项家目录+6 类文章形态：哪个能删/缓存/存证/凭证，恢复路径）
- **备份自动化 launchd `com.wagic.musespiral-backup`**（2026-11-23，W1-B2；周日 06:30 跑 runtime `musespiral backup`，产物 tar.gz 落 `~/musespiral-backups/`，手跑 kickstart 验证产物 24.8MB 落位）

### Fixed

- **CLI 定位文案对齐流水线叙事**（0.5.0 PyPI 包 `--help` 首行残留「公众号发布工具」旧叙事——修复在 0.5.0 发布后入库，本版首次随包发布；同批立的文案一致性门 7 条（`tests/test_narrative_consistency.py`）作机器防线：CLI 定位/README 状态词↔classifier/README 插件计数/演示图绝对 URL/版本↔CHANGELOG 对齐）

## [0.5.0] - 2026-11-21

> 0.4.0（2026-11-13）之后的全部期次，按 Keep a Changelog 三类重组；日期为各批落地日。收口时全量测试 **2952 passed / 1 skipped**（2026-11-21 实测）。本版两大主线：**素材侧从零到全**（插件系统 9 内置插件——视频/音频/字幕/文档/本地媒体全进得来）与**独立开源**（许可证合规+改名 musespiral+AI 三态裁决）。

### Added

- **AI-3 重生成机制——AI 三件套（采纳/重生成/弃用）全就位**（2026-11-21，正典=《mdpub-AI产物裁决机制设计-2026-11-21》§2.3；素材域 `refine.regenerate(material_id, feedback=None)`——**复用不重造**：走既有 preview→adopt 链，版本链由 adopt 自动继承 REFINE-ITER 的 iteration 三元组，feedback 拼进 prompt 尾部、链上可直接 diff 新旧版；流水线域 `POST /api/pipelines/runs/<id>/regenerate {step, feedback?}`——**前序节点零重跑**（local-file/transcribe 产物确定），旧产物归档 `outputs.v{N}.json`、新产物 status 重置 draft、config/wiring 从 meta 重建；复核 6 条 medium 全部已修：①重生成丢 config/inputs（mode 参数回缺省）→ meta 落 config ②article-writer 重生成后 sink 永久陈旧 → 加回灌通道+`_REGEN_STEPS` 扩 ③md 归档指数化（3 次重生成产出 8 份同容副本）→ `_ARCHIVED_MD_RE` 排除 ④run 版本链只写不读 → 加读面 ⑤key-segment 重生成命中 AI 缓存变假重生成 → 重生成旁路缓存 ⑥iterations.js 用 `window.prompt` 违反红线+测试假门（`_all()` 不含懒加载产物）→ 自定义弹层+`_all()` 扩域到所有懒加载 assets；POST 契约 64→**72**；2919 passed / 1 skipped（+24））
- **AI-1 三态裁决——AI 产物默认是建议，用户决定是否采纳**（2026-11-21，正典同上；插件层默认 draft：key-segment ranges 每项 `status='draft'`、article-writer `article_status`，`config.auto_adopt` 默认 false（设 true 保留旧行为）；消费方 material-sink 上游 draft → 素材 `meta.ai_status='draft'`，triage.enabled 仍恒 false（preview 红线未动）；裁决端点 `POST /api/pipelines/runs/<id>/adopt|discard {step, indices?}`，非法参数 10 例全部 HTTP 400 可读中文 error 零 5xx；读面 `GET /api/pipelines/runs/<id>` 增 `ai_verdicts={node_id:{port:status}}` 通用映射（owner 裁决：加映射而非标量，一次解决人物卡/标签状态同类需求），老 run 无 status 时该键缺席前端不渲染；前端徽章 draft→琥珀「AI 建议」/adopted→无/discarded→灰，壳零增量（49,124B 原样），增量全在懒加载 plugin-run.js（+3,796B））
- **REFINE-ITER 素材打磨循环——版本链 + diff + 回退**（2026-11-21；迭代元信息 `META_ITERATION_KEYS=(iteration, iteration_root, iteration_of)`——不新增素材类型沿 sub_type 纪律；adopt 增 `as_iteration=True`（链根继承：源是 derived 且有 root 就继承，否则自己当根；iteration_of 指向前一版），False 保持旧行为、既有 test_refine_* 逐字节未动；`list_iterations` 同链根按 iteration 升序 + `diff_iterations` 复用 core/version/diff（不新写算法）；GET 契约 44→**46**；前端打磨历史 tab 拆独立产物 assets/iterations.js（5,544B 懒加载，壳增量 0）；体积锚三层级重构：一级硬门=首屏（抬总量前提 <70%）/二级=单产物上限/三级观测=总量（判增长率不判绝对值）——把「仓库体积运维指标」与「用户体验」分开，超锚的 5,368B 全在懒加载产物）
- **PL-9 local-scan 本地媒体搜索**（2026-11-20；roots 白名单+隐私目录硬排除（Library/Containers、Caches、Application Support、node_modules、.git——**绝对分量匹配**，root=~/Library 也无法绕过）+ 限额防卡死 + ffprobe 并发探测（≤4、单文件 3s）+ 结果按大小降序 + 符号链接不跟随 + 权限拒绝静默计数；真机测出并修两处真缺陷：①限额算错对象导致漏扫（原对每个 dirent 计数，repository/ 下数千无关文件几秒吃满 50000 配额 → count=0）→ 只算「目录+命中媒体文件」②MAX_ENTRIES 对巨型仓偏紧（40836 已近顶仍 truncated）→ 提到 200000 后 repository/ 全扫 count=29、truncated=false、150.3MB、6.8 秒；真机验证 depth=6 → 5 文件/36.2MB、depth=10 → 29 文件/150.3MB；2837 passed / 1 skipped（+19））
- **DOC-1 doc-extract 插件——补文档源最大空洞**（2026-11-20；此前素材上传仅 4 种图片、书籍仅 .txt，PDF/DOCX/EPUB 进不来——doc-extract 一插件四路提取器（pdf/docx/epub/text，PDF/DOCX/EPUB/Markdown/TXT 五格式）文档源首次可入；选型裁决（GitHub API 实测）：docling ★70,813 MIT 格式最全但依赖 2-3GB → 轻量组合 pdfplumber+python-docx+ebooklib ≈7MB 覆盖 90% 真实文档，扫描版 PDF 留 v2；**扫描版可读拒绝**——全文可提取字符/页均值 <50 判「疑似扫描版需 OCR」绝不静默返回空文；四路提取器全部可选依赖（缺则 MISSING_DEP 可读指引）；三格式真实验证：PDF bitcoin.pdf 179KB→9 页/21,235 字符、DOCX 381KB→6,362 字符、EPUB 44MB→154 章/2,012,013 字符；素材上传 accept 就地扩展、输出喂 refine_service 联通（2818 passed / 1 skipped，+24））
- **批2 小说前端 UI + 源级 AI 配置**（2026-11-20；N-1 小说模式前端——E-5 从半成品转完整：compose 右栏 `#cm-novel` 挂载点（壳仅 +26B），kind=novel 两折叠区（📖 前情提要 AI 刷新/编辑/保存+章节覆盖；👥 人物卡挂已有/新建五字段/摘卡），kind=article 时面板**销毁**（innerHTML 置空，零小说 DOM 残留），kind 切换 chips **常驻两种会话**；N-3 源级 AI 配置——registry 增 `AI_CONFIG_KEYS` 四键+clean_ai_config（读侧宽容）+validate_ai_config（写侧窄门），只作用于该源素材的 digest/synthesis/tag，compose generate 不受影响（复核实测：源级 prompt_override 进 refine 请求体、不进 compose 请求体）；复核 1 HIGH+1 MEDIUM 已修：HIGH 创作工坊跨会话裁决串台（cmWork 缓存键只含轮号不含 slug，切会话后「保留」落进**另一个会话**的 decisions.json → 增 slug 字段并校验）、MEDIUM 小说模式 UI 单向门不可达 → chips 常驻；2794 passed / 1 skipped）
- **subtitle 插件——字幕文件直出 segments，跳过 ASR**（2026-11-20；.srt/.vtt 同构 transcribe：输出 segments=[{start,end,text,avg_logprob,no_speech_prob}]，与 transcribe 是同一位置的**可互换生产者**（有字幕走 subtitle、没字幕走 transcribe），下游 key-segment/frame-grab/article-writer 零改动即可消费；解析人工校对字幕比跑 ASR 快约 100 倍且无同音字误识；质量信号语义：人工字幕写 avg_logprob=1.0/no_speech_prob=0.0——「ASR 层面天然满分」，下游低置信告警不误报；勘误注记（2026-11-23）：输出**恒含 `media_path` 键**（无媒体输入时值=None，下游 frame-grab 可读降级；有则透传供抽帧）——此行为 0.5.0 实含，非后续版本新增）
- **插件系统 PL-1~PL-6——契约/引擎/前端视图/首插件族/成稿素材库**（2026-11-20，设计正典=《mdpub-插件系统架构设计-2026-11-19.md》；PL-7 exec runtime / PL-8 插件市场为后续排期与远景，未随本版落地；内置插件集随本批+后续各插件批达 **9 个**）：
  - **PL-1 契约与加载器**：`core/plugins/types.py` 10 契约类型+`types_compatible`（ext/ 命名空间隔离）+ `core/plugins/manifest.py` pydantic 校验（六必需键+六可选键+权限表）+ `infra/plugins_loader.py` 目录扫描（单插件坏 manifest 隔离）+依赖探测 + `services/plugins_service.py` list/get/check（101 测试：契约 10×10 矩阵+坏 manifest 隔离+权限表对齐）。
  - **PL-2 执行引擎**：`core/plugins/context.py` PluginContext（log/progress/tmpdir/cancelled/artifacts_dir）+ `services/pipeline_service_plugins.py` Workspace（引用/值分流，INLINE_MAX_BYTES=1MiB）+ 四阶段执行（校验/执行/收集/清理）+ 失败即停保留 workspace 现场；job kind `plugin_pipeline`（KINDS 18→**19**）；独立复核抓 1 HIGH 已修——collect_output 大产物 read_bytes+write_bytes 整段进内存（GB 级产物成功态收集被全量加载，多产物叠加峰值=各文件之和），改 shutil.copyfile 流式复制（2631 passed / 1 skipped，+105）。
  - **PL-3 插件前端视图**：plugins/plugin-run 两视图（EXPECTED_VIEWS 9→**11**）——清单（kind 筛选）/详情（IO 表+manifest+权限+依赖全从 manifest 渲染）/新建（三步选择+契约校验阻止）/画布（节点链+实时日志+产物预览）；复核 3 条 high/medium 已修：后端路由全缺（四端点 404）→补齐（GET 42→**44** / POST 62→**64**）、前后端节点契约形状不一致（前端传完整 manifest、后端要 id 字符串，实测 UI 形状 100% 被拒）→修 pgBuildNodes 传 src.id、两套契约锁互相矛盾无对拍 →已对拍。
  - **PL-4+5 首插件族（视频→文字→切片→关键帧链路可跑）**：local-file（后缀白名单+ffprobe 时长探测）/ transcribe（faster-whisper 可选依赖缺则 MISSING_DEP 不崩，VAD 必开+防复读+**每段带 avg_logprob/no_speech_prob 质量信号**）/ key-segment（AI 双路径 chat_policed(task=plugin_key_segment)+规则降级+**时间戳吸附段落网格**）/ frame-grab（ffmpeg 抽帧+**窗口感知锚**）；TASKS 23→**24**（+plugin_key_segment）；独立复核 10 条 findings、4 条 medium 已修（时间戳不对齐→吸附、ts 落语音空洞→窗口感知、产物无回收→`musespiral plrun prune` LRU 保 5、编辑版跨节点串味→按上游节点读取）。
  - **PL-6 成稿与素材库（视频转文章飞轮闭合）**：article-writer（AI task=plugin_article_writer+降级双路径，**两路径都保留时间戳锚**，chronological/thematic 双组织模式）+ material-sink（preview 态落库+sub_type=video_article+provenance.chain）；TASKS 24→**25**（+plugin_article_writer）、META_SUB_TYPES (character)→(character, video_article)、PROVENANCE_OPS +plugin_pipeline、**MATERIAL_TYPES 保持 7 个不动**；E-4 segments 三端点接驳（segments 读写+按区间听原声）。
- **E-5 小说模式（前情提要 + 人物卡 + 冲突检测）**（2026-11-19，正典=《musespiral-专业创作者视角深度评审与改进-2026-11-18》§3.6「I3 小说上下文管理」；测试=`tests/test_compose_novel.py` 30 例；全量 **2544 绿+1 skip**）：
  - **前情提要（`novel_summary`）**：AI 摘要**前 N-1 章**（末章=当前正在写的一章，不进摘要——`core/composition/novel.prior_chapters_text` 按 `heading` 切章取用，L2 纯）→ <300 字硬上限（`NOVEL_SUMMARY_MAX`，剥围栏 + 字符截断兜底）→ 落 `session.json` `novel_summary` + `novel_summary_chapters`。**与 G-T4 滚动摘要并存且互不覆盖**（§3.6 两摘要各记各的：rolling=写到哪的近期脉络、novel=此前各章的情节账本），prompt 各占独立插槽。
  - **prompt 注入（本功能的关键）**：`compose_service.build_prompt` 插槽序扩为 `style → sources → novel → characters → rolling → draft → decisions`——两新槽**空则整节缺席**（不写空占位）、自定义 `compose.txt` 缺槽走缺槽回补、值内 `{{token}}` 单遍填充保持字面（沿用 G-T2×G-T4 修复批的 `_fill_slots` 纪律）；`compose/outline` 的 `expand` 分支（`OUTLINE_EXPAND_TEMPLATE`）同插槽同注入——**此前 expand 模板缺槽会让值被静默丢弃，本批实测抓到并补槽**。
  - **人物卡（`payload.meta.sub_type=character`）**：**不新增 `MATERIAL_TYPES` 取值**（正典给了 `sub_type=character` 与 `meta.character=true` 两条等价路，取前者）——人物卡是 `type=text` 载体 + `meta.sub_type=character`，五字段 `{name, role, appearance, speech_style, key_events}` 校验在 `core/composition/novel.validate_character`。建卡 `materials_service.add_character`（同名片同内容幂等 dedup、异内容拒绝——卡是快照不改写）；查/删复用既有 materials 面（`GET /api/materials?source=novel`、`POST /api/materials/delete`）。`model.validate_material` 增**豁免条三**：人物卡（sub_type=character）允许空血统（人工手写）与单条 generate 链（AI 起草后定稿）。
  - **会话挂卡与注入**：`session.json.characters`（素材 id 列表）+ `compose_service.add_character/remove_character`（挂卡幂等、摘卡不删素材、封版拒绝）；生成时按 `render_character` 渲染单行注入 `{{characters}}`（`- 林远（研究员）：外貌：…；说话风格：…；关键事件：…`，空字段整段缺席）。
  - **冲突检测（§3.6「AI 生成后自动检查」——提示不拦截）**：`services/novel_service`（规则表唯一持有者）+ `core/composition/novel.detect_conflicts`（L2 纯算法）。规则=`speech_contains` 触发词 × `line_pattern` 行正则 → `{block, line, character, rule, snippet, message}`；内置三规则（不用感叹号/无感叹号/短句），`~/.musespiral/novel_rules.json` 存在即**整体替换**（坏文件可读拒绝、生成路径降级零提示——**检测器配置失败绝不反噬已完成的生成**）。**生成文本零改写、块序列原样返回**（正典红线，误报可接受）；说话人归属=行内含卡上姓名（无法确证则不归属——误报成本高于漏报）。`generate` 与 `expand` 的响应/job result 新增 `conflicts` 键。
  - **端点 `POST /api/compose/novel-summary`（POST 61→62，契约 §3.18）**：**一个路由按 action 分流六形态**（同 outline/dual 的多形态纪律——任务书契约锁只 +1）——缺省/`refresh`=AI 刷新前情、`edit`（或直接给 `summary`）=手改、`kind`=会话种类切换（article↔novel）、`character_add`/`character_remove`=挂卡/摘卡、`character_create`=建卡（不依赖 slug，卡的家在素材库）。**GET 零新增**：kind/novel/characters/novel_summary 四项随既有 `GET /api/compose/session` 下发。`compose/new` 增 `kind?` 参数可直起小说会话。
  - **TASKS 22→23 键**：`novel_summary`（chat 键）——自动继承 routing / `prompts.d/novel_summary.txt` 覆盖级联 / `ai check` 逐任务探测 / F45 方言守门 / F79 per_task 预算。`PROMPT_SLOTS` 五槽 → **七槽**（`GET /api/settings` 的 `prompts.slots` 随之下发七项）。
  - **封版语义（与 rolling 的分野）**：novel 域全部写面在**已采纳会话上拒绝**——前情提要的唯一消费者是「下一章的生成」，封版后不再有生成；rolling 记的是「正稿已写多长」这一既成事实，故那里允许刷新（§3.13 判例）。
  - **前端：本批未落地（用户裁决）**——`assets/` 手写总量已达 367,766B、距 360KiB 触发线仅 874B，`test_m3_split_trigger_watermark` 的「触线即强制 M3 按视图拆分、不得再放宽锚值」条款要求先做拆分。**右栏「📖 前情提要」/「👤 人物卡」两折叠区排在 M3 之后第一批**；在此之前前端可用面=会话详情载荷 + CLI。零前端字节，assets 水位不受影响。
  - **契约文档**：新增 §3.18 节（六 action 载荷表/人物卡类型口径/校验面/封版语义/prompt 注入/冲突检测/前端延后说明）；§3.1 POST 计数 61→**62**、GET 计数 41→**42**（E-6 `article/diff` 亦在此轮补入目录——两批只更新了各自小节与 EXACT 锁、漏更本目录）；§2.6-1 slots 五槽→七槽；附录复核实测三处一致（GET 42 / POST 62）。
- **G-T5 TTS 朗读**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§六；来源=功能扩展探索 A3「正稿→音频，听稿校对/通勤灵感」；测试=`tests/test_tts.py` 28 例，**全部 mock `edge_tts.Communicate`、零外部网络**（另用非回环连接守卫插件实测 0 次外部连接尝试、40 次回环放行）；全量 2486 绿+1 skip）：
  - **依赖与出口性质**：新增 `edge-tts>=7.0`（pyproject 主 dependencies，收编设计 §6.2 的 `pip install edge-tts`）。**它是微软免费 TTS、零 API key，包内打 `speech.platform.bing.com` 一族——外部第三方服务而非 LLM**，因此**不经 `infra/ai/gateway.chat_policed`**（无 token、无缓存/预算/记账五段序）、**不进 `TASKS`/`routing`/`ai.json` 档案**（同 G1 media 域判例：非 chat 键混进白名单会被 `ai check` 用 chat 端点误探测）。服务层另留**调用期探测**（源码目录未装时给 `pip install edge-tts` 可读引导，不让整包 import 失败）。
  - **领域层 `core/tts/`（L2 纯）**：`voice.py`——声音白名单 7 种中文嗓音（`zh-CN-YunxiNeural` 缺省/男声自然、`YunjianNeural`、`YunyangNeural`、`XiaoxiaoNeural` 女声温柔、`XiaoyiNeural`、`zh-TW-HsiaoChenNeural`、`zh-HK-HiuMaanNeural`，单一事实源同时供 CLI `click.Choice` 与 Studio 校验）+ 语速串规整（`10%`/`+10%`→`+10%`，绝对值 ≤100%）；`script.py`——ParsedArticle → 朗读脚本（标题+段落/列表/引用进，**代码块/表格/图片/分隔线不进**；HTML 标签与实体剥到不动点——mistune `escape=True` 让 `<strong>` 与 `&amp;` 单轮各失败一次，实测抓到）。
  - **服务层 `services/tts_service.py`**：`synthesize(text, voice, rate, out_path=)` → `edge_tts.Communicate(text, voice, rate=…).save_sync()` → 临时文件 + `os.replace` **原子替换**（中断不留半截 MP3——半截文件会被 `<audio>` 播到末尾而不报错）；落盘前**魔数复核**（帧同步字/ID3，远端错误页拒收）；`synthesize_article()` = 解析→脚本→`<stem>.mp3` 落**文章同目录**（设计 §6.2 原文）。
  - **CLI `musespiral tts <article> [--voice] [--rate]`**：产物摘要一行（字数/字节/声音/语速），失败退 1；白名单外由 click 在参数层拒（exit 2，零合成）。同步执行（CLI 不经任务层，正典 §三-3）。
  - **`POST /api/action/tts_generate`（POST 59→60，契约 §3.16）**：`{article, voice?, rate?}` → job **`tts_generate`（KINDS 17→18）** → `result={output, path, voice, rate, bytes, chars}`。形状/白名单/语速非法一律 **400 且零 job**；远端失败落 `job.error`（脱敏可读）。**`GET /api/tts/file`（GET 33→34）**：MP3 字节流（三道门=路径边界/仅 `.mp3`/魔数复核；不打 immutable 缓存头——重朗读覆盖同名产物应听到新版）。
  - **Studio**：文章详情工具条「🔊 朗读」按钮（与「标记已审」同排）→ 提交 job → 轮询 → `#tts-bar` 展开原生 `<audio controls preload="none">`（零自研音频栈）+ 摘要行；切文章即收起旧音频。实现落独立产物 **`assets/tts.js`**（4.5KB 懒加载，同 quickstart/outline/rolling/dual 判例——core.js 只多一个装载字面量与任务面板 `JN` 一个键）。
  - **体积**：壳 44,590→45,004B（+414 朗读按钮与播放栏）；`assets/tts.js` 新增 4,555B；core.js 204,637→204,681B（+44）；core.css 62,970→63,367B（+397 `.tts-bar`）；手写 assets 总量 **359,377B——距 360KiB 触发线 368,640B 仅余 9,263B（水位告警重开）**，两锚据实重估壳→46,000B、assets→361,000B（下一批前端改动前必须先看 M3 按视图拆分）。
  - **契约文档**：§2.4 表 +2 行、新增 §3.16 节（出口性质/载荷表/朗读脚本口径/产物纪律/三条门/前端消费/测试面）；§3.1 GET 目录口径修正（原「33 条」实为 41——R0/R3 两批只更新小节与 EXACT 锁、漏更目录）+ POST 59→60；§1.4 `kind` 枚举 17→**18** 补 `tts_generate`（集成轮补齐——批内只更了 §3.16/§2.4，漏 §1.4 枚举清单；doc 词表与 store KINDS 程序化 set 相等验证）。
- **G-T6 静态站导出**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§七；来源=功能扩展探索「内容自主权——已发布正稿归档为零 JS 纯静态站」；测试=`tests/test_site.py` 11 例，全量 2486 绿+1 skip）：
  - **口径（只导已发布）**：publish_log `action=='publish'` 去重清单——draft（草稿）与 uploaded（仅交付回执）一律不导出；日志读序复用 `publish_log_service.merge_logs`（root 优先+home 补充+去重+demo 滤除，不另起口径）；解析失败/源缺失 skip 记入 `result.skipped` 不阻塞整站（其余文章照常导出）。
  - **纯渲染层 `core/site/exporter.py`（11,964B）**：三支纯函数 render_article_html / render_index / render_rss；正文复用发布链 `core.content.renderer.Renderer`（md→html 同一实现，静态站与正稿视觉一致）；纸墨 token `<style>` 内联（studio/ui.css :root 子集）；RSS 2.0 + `guid isPermaLink`（`--site-link` 给定时绝对 URL）+ RFC 822 pubDate。
  - **编排层 `services/site_service.py`（6,832B）**：`build()` 逐 HTML 跑 `external_resource_refs` 零外联断言 fail-closed（`<script>`/`<link>`/`@import`/`url(http`）。**边界判例（2026-11-19 复核）**：正文外链 `<img>`（Markdown 图片）属**内容面**照原样导出、探针不拦（实测 `https://cdn.example.com/pic.png` 探针返回空）——离线/防盗链环境会裂图，是否拉平为本地资源留产品裁决；「自包含」声称已收窄为「零外联 script/style」并注于 exporter 模块头/探针 docstring。
  - **CLI `musespiral site build --output <dir> [--root] [--title] [--site-link]`（`commands/site_cmds.py` 2,027B）**：CLI-only——**零 Studio 端点**（路由表 GET/POST 零新增）、**零 job kind**（KINDS 仍 18）；报告已发布 N 篇/写出 M 篇/跳过明细，失败可读退 1。`cli.py` 注册（`cli.add_command(site)`）。
  - **体积锚**：后端纯 Python 零前端字节（assets 水位不受影响）——exporter.py 11,964B + site_service.py 6,832B + site_cmds.py 2,027B + `core/site/__init__.py` 372B + test_site.py 10,469B。
  - **测试面**：11 例（三渲染函数形状/发布口径 draft 零泄漏/子目录 home_href 回根/fail-closed 注入即拦/CLI 入口与快照基线）；集成轮另跑真实子进程冒烟——index.html+feed.xml 结构、RSS 合法 XML+site_link 绝对链接、草稿零泄漏、产物 HTML 零外联独立复核，全绿。
- **G-T3 双模型对比出稿**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18》§四；来源=功能扩展探索 B5「同 prompt 双档案并行→对照选优，供应商可转换的终极验证形态」；测试=`tests/test_compose_dual.py` 13 例（含并发行为锚），全量 2445 绿+1 skip）：
  - **后端 `POST /api/compose/dual`（POST 58→59，契约 §3.15）**：三形态合一端点（同 outline 纪律，锁只增一条 POST）——`generate`=`{slug,profile_a,profile_b}` 读会话素材→同一 `build_messages` prompt 两档案**并行** chat(task=compose)（`ThreadPoolExecutor(2)`，耗时=max 非 sum）→两版原文+各自 usage；`pick`=`{slug,text,pick:a|b}` 选定版替换 session 末轮 blocks（复用 parse_ai_output+match_round，decisions 清空、rounds/N.md 同步）进正常三态裁决流；`keep`=两版各存 `draft_v_{a,b}.md` 独立草稿。generate **零落盘零 job**（对比是秒级探索非长任务）——「选优进正常流程」而非旁路。**两 profile 必须 ai.json 已配置**，不存在→400。不新增 TASKS（复用 compose 键，F79 usage 按 profile 分别记账）。
  - **前端**：创作工坊右栏 `details#cm-dual`「⚖️ 对比模式」折叠区（档案 select×2 从 GET /api/settings 读 + 并行生成 + 双栏结果含各自字符用量 + ⬅选 A/🔄保留双版/选 B➡）。实现落独立产物 **`assets/dual.js`**（5.3KB 懒加载；core.js 贴 M3 200KiB 拆分线，三个既有装载钩子合并为单循环避免触线，实测 core.js 204,637B 未触线）。node 行为断言抓到并修复 dSlug 未按视图过滤的真缺陷。
  - **体积**：壳 43,345→44,590B（+1,245 对比面板）；手写 assets 总量 354,325B——两锚据实重估壳→45,000B、assets→356,000B（仍远低于 360KiB 硬触发线）。
- **G-T4 滚动摘要（AI 记住写了什么，长文防前后矛盾）**（2026-11-19，正典=《musespiral-调研吸收功能设计-2026-11-18.md》§五；来源=AI-reads-books「每 20 页滚动综合」的写作迁移；基线（G-T2 大纲 + 本批后端改动落地后、新测试未计入）**2344 绿+1 skip** → 本批后 **2370 绿+1 skip（+26：`tests/test_compose_rolling_summary.py` 17 例 + `tests/test_compose_rolling_ui.py` 9 例）+ e2e 27 绿）**：
  - **TASKS 20→21 键**：`rolling_summary`（chat 键，走 `chat(task="rolling_summary")`）——扩键自动继承 ai.json routing / `prompts.d/rolling_summary.txt` 覆盖级联 / `ai check` 逐任务探测 / F45 方言守门；计数锁 `tests/test_editor_ai.py::test_tasks_contains_five_editor_keys` 同步登记 21。
  - **触发（阈值 + 异步）**：正稿字数（去空白字符数，与编辑器 ed-chars 同口径）每跨 **1500 字档位**（`ROLLING_SUMMARY_STEP`）→ `POST /api/compose/adopt` 成功后由 `maybe_refresh_after_adopt` **起 daemon 后台线程**重算（未跨档零线程零 AI 调用；同会话锁串行防叠线程；摘要失败静默不反噬已完成的采纳）。档位记账 `session.json.rolling_summary_level` 单调推进——掉回低档再跨档会再次触发（删稿重写也刷新）。
  - **生成**：AI 输入=已写全文（真稿优先；会话内两次 generate 之间 draft 为空时取末轮块，见 `_working_blocks`），超 12,000 字取尾部并标注；输出剥 ``` 围栏 + **200 字硬截断兜底**（§五「<200 字」）；落 `session.json.rolling_summary`。
  - **prompt 注入（本功能的关键）**：`compose_service.build_prompt` 固定插槽序扩为 `style → sources → rolling → draft → decisions`；摘要非空即注入节「【到目前为止的文章脉络】（滚动摘要，供保持前后一致；与当前真稿冲突时以真稿为准）」，**空则整节缺席**（不写「无摘要」占位）；自定义 `prompts.d/compose.txt` 缺 `{{rolling}}` 槽走缺槽回补（同文本追加、不双标题）——`compose/generate` 的全部轮次（含 G-T2 大纲展开）自动携带，注入点唯一无第二条 prompt 组装路径。
  - **POST /api/compose/rolling-summary（POST 56→57）**：两形态载荷分流——`{slug}`=AI 刷新（`refreshed:true|false`、`chars`、`level`）；`{slug, summary}`=用户手改（不调 AI、**不推进档位**：这一档摘要已人工定稿，下次跨档才自动重算；清空串即后续 prompt 停注入）。同步瞬时零 job（同 refine preview/editor_ai 判例）；封版会话亦可刷新（触发点就在 adopt 之后）。
  - **前端**：创作工坊右栏 `details#cm-rolling`「📖 滚动摘要」折叠区（只读正文 + `🔄 刷新` + `✏️ 编辑` textarea + 「已写 N 字 · 距下次自动重算 M 字」进度提示）。实现落独立产物 **`assets/rolling.js`**（4,193B，ui.js 一行动态装载——core.js 距 200KiB M3 触发线仅余 39B，新功能一律独立产物，同 quickstart/outline 判例）；重载时机=hashchange + `#cm-rounds` childList 变化（renderCompose 每次重建它，adopt 后异步摘要落盘那次也自然跟上）。
  - **契约**：API 契约 §2.3 表 +10 行、新增 §3.13 节（数据面/两形态/自动触发/prompt 注入/错误面/前端消费）、§3.1 POST 计数 56→**57**；`tests/test_architecture.py` 的 `CONTRACT_POST_EXACT` 56→57 同批锁定。
  - **体积**：壳 42,804→43,345B（+541）；`assets/rolling.js` 新增 4,193B（浏览器实测抓到的编辑态恢复缺陷已修：`paint` 在 `#cm-rolling-text` 被 textarea 替换后重建只读骨架，回归锚 `test_rolling_paint_restores_view_after_edit_state`）；core.js +101B 装载钩子=204,761B（未触 M3 拆分线 204,800B，余 39B）；手写 assets 总量 341,182B → 锚 340,000→**342,000B**（仍远低于 360KiB 硬触发线 368,640B）。
  - **设置面同步**：`PROMPT_SLOTS` 四槽 → 五槽（增 `{{rolling}}`，`GET /api/settings` 的 `prompts.slots` 随之下发五项；契约 §2.6-1 已注记），与模板真实可用插槽一致。
- **R4 #books 书籍视图（详情态批）+ 集成接线轮（含复核修复）**（2026-11-18，正典=《musespiral-书籍视图前端设计-R4实施正典-2026-11-18.md》§二~§四 + 《musespiral-提炼管线前端设计-R3.5实施正典-2026-11-18.md》§二~§四 + API 契约 §3.10 五条；基线 2197 绿+1 skip（R3+R3.5 后端批）→ 前端批后 **2202 绿+1 skip（+5）** → 集成轮后 2208 绿 → **复核修复后 2217 绿+1 skip（+9：integration+1/book_fetch+5/jobs+2/studio_ui+1）**；ui.html 268,206B→**289,928B（净增 +21,722B——R4 正典 §六 自估 5-6KB 偏低 3 倍，估算偏低判例第三次）**，总门 272→**304KiB=311,296B 第十三次扩门**（主会话裁决：详情态全规格零砍，另为弹窗批 D1-D8 预留 ~24.9KB；任务书 4KB 线如实记 miss），防回涨锚 `AFTER_P1_BYTES` 重锚 289,928 → 修复轮真取消落地 +440B=**290,368B（第 3.5 次锚更新，304KiB 门内）**；构建双跑同 sha256 `062440ca…`）：
  - **前端批（R4 详情态+R3.5 四触点，按任务书特性全量落地）**：#books 三子态 hash 驱动（`#books` 默认搜索 / `?book=&source=` 详情 / `?tab=subs` 订阅）+ 导航八视图（供给组第三入口「书籍」+VIEWS/CRUMBS/GK `b` 键/⌘K 跳转同步）；详情态全规格=info/toc 引擎代理读面（absent→灰灯卡）+ 卷分组目录（500+ 章按需渲染：首卷内联、其余卷 `data-pending` 展开才渲染，toggle 捕获监听）+ 标题过滤（只视图不改勾选）+ 范围 chips（全部/最新 5/10/自定义起止，单选即批量设勾）+ 卷全选 + 换源清勾选重拉 + sticky 操作条（已选 N 章·合计约 X 字 + 分章/合并 radio（合并=后端批占位 disabled）+ AI 提炼 switch 默认开 localStorage `musespiral-book-digest` 记忆）；入库=POST /api/materials/from-chapters（confirm 闸端点承载）→job book_fetch→900ms 轮询（jobs `phase` 粗粒度 + `/api/agent/runs?id=` 步级双源——**第二源原恒 404，集成轮补缝见下**）+ 完成 toast 与深链 `#material?q=book:"<书名>"` + 取消=停跟踪任务后台继续；R3.5 四触点=T1 switch（关=「原始文本直入」提示）/T2 步级进度（`.syn-step` 三态+cache✓ 青黛徽）/T3 素材行《书名》第 N 章深链+「未提炼」琥珀徽（`distilled=false`）+ 抽屉来源行/T4 抽屉「原始章节」details 就地展开（>50k 两段折叠「展开全部」带 `full=1`）；搜索态=大搜索框（Enter 未接结果渲染→toast 引导，R4 批占位）+ 引擎灯（GET /api/booksource/engine 绿「可搜」/灰「未就绪」+absent 引导卡+搜索框 disabled）；订阅态=CLI 引导占位卡
  - **集成接线轮收口（2026-11-18，本条目）**：①**步级进度双源补缝**——后端提炼 plan 原只跑不存证、前端 agent runs 第二进度源恒 404（前端骨架降级兜底可用但步级明细永不出现）：`agent_service` 新增 `open_attached_run`/`finish_attached_run`（挂 `agent_runs/<job_id>/`，与 agent_run 读面**同形**：steps/<n>.json 正文+run.json 计数合并；`_interrupted_run_ids` 扩 book_fetch kind——孤儿恢复读侧标 interrupted）；`book_fetch_service` 提炼分支开/回填（**步 id=真实章节 index `digest_<index>`**——跨失败续跑 pass 不撞名，前端「第 N 章提炼」即真实章号；AI 全败 run 面如实 `failed`+error 而 job 按降级终态 done；**AI 未配置不建 run**——无假进度源 404 兜底；进度存证写失败不炸宿主 job——降级优先）；契约 §3.10-2 先行补「步级进度双源」段。②**mock↔灰灯对齐锁+五场景冒烟**：新增 `tests/test_book_integration.py`（终 7 用例）——mock 开=灯数据面 `status:ok,version:mock`+info/toc 12 章载入；mock 关=灯/详情/提交三面灰灯 200 语义；**全链冒烟**（mock 引擎供文+本地 OpenAI 兼容桩跑**真实 gateway plan**：job done 计数+agent runs 步级 digest_1..5+book_synthesis+`steps[0].out_text` 读面合并+素材行 meta.book 七键/license/ai_generated 徽面+原始章节按需加载与 mock 广告行清洗实证）；降级双锁（AI 未配置→全原文+无幽灵 run 404；interrupted 读侧单测）；**mock 分离源面守门**（`MUSESPIRAL_ENGINE_MOCK`/`mock_enabled` 全仓只许 `infra/bookengine.py`）。③**契约锁三处核对绿**：契约 §3.10 五条=路由表（routing GET 3+actions POST 2）=test_architecture `CONTRACT_GET_EXACT`(40)/`CONTRACT_POST_EXACT`(53)+域内第二道锁+前端 `CONTRACT_PATHS` 字面量五端点（engine/info/toc/original/from-chapters；`/api/book/search` 显式排除带理由注释）。④构建确定性：双跑 sha256 一致，289,928B=304KiB 门内=AFTER 锚同值
  - **复核修复轮（2026-11-18，两则 medium 缺陷全清）**：⑤**取消语义按正典落地（§2.2）**——原实现取消钮仅停前端轮询（「已停止跟踪——任务后台继续」）且全仓无 job cancel 端点：`jobs/runner` 新增**协作式取消**（`cancel(job_id)` 置检查点旗标+running 行 phase「取消中（于检查点生效）」/`is_cancelled` 检查点读/终态拒收 False/终态清理旗标）；`book_fetch_service.run_fetch` 贯通 `should_stop`——**取文逐章、提炼逐 pass 检查点**（pass 内不可中断：plan 是原子执行单元），取消=**已完成章（有提炼卡）保留入库、未完成章放弃不落原文**（放弃是用户显式决策≠AI 失败降级，两条路径分流——提炼循环在 pass 结果处理处即查旗标，取消章不进 degraded）；result 带 `cancelled:true`+note 明列「已入库 M 章，未完成 N 章已放弃」；新端点 `POST /api/jobs/cancel {confirm,job_id}`（`_ACTION_ROUTES` 53→54；契约 §1.4 取消条+§3.10-6 先行入档；终态 200 `{cancelled:false}` 幂等不误报/未知 404/缺参 400；KINDS 不变）；前端取消钮重写为真取消+终态 toast「已取消：已入库 M 章，N 章未完成」（正典红线 2 的 M/N 明列）+面板 amber 取消态标注，旧「停止跟踪」死文案与 `stopped` 态分支退役；测试四层=runner 旗标生命周期 2 用例（test_jobs.py）/服务层取消三场景（首章前/取文章界/提炼 pass 界——放弃章不降级不落库、缓存照写内容不丢）/端点形状 1 用例（test_book_fetch.py）/端到端中飞取消冒烟 1 用例（延迟桩+失败章编排，test_book_integration.py）/前端字面量锁 1 用例（test_studio_ui.py；CONTRACT_PATHS +`/api/jobs/cancel`）。⑥**可核验性断言补齐（§六验收 1）**——原两处夹具引用段（「> 原句 N」）不在章节原文中、无任何断言：提炼桩/夹具改为**从 prompt 清洗正文原句逐字摘取引用段**，断言两级落套——服务级正控（`test_quote_verifiability_card_quote_findable_in_cache`：run_fetch 落库后引用段在 `resolve_original_ref` 缓存原文中逐字命中）+端到端（集成冒烟经真实 gateway 全链后引用段在 `/api/book/original` 返回原文中命中）；机制面（管线支持核验）此前已由复核正控实证，本轮补的是设计要求的**自动断言验收物**；运行时不做引用审查（正典未规定未核验引用的处置——不虚构策略，留待后续批次裁决）。⑦契约 §3.1 POST 目录勘正：「46 条」系 R0/R3 批漏更本目录的陈旧计数——补齐 §3.9 五条+§3.10 两条+cancel 一条=**54 条**（枚举清单/EXACT 锁/路由表三处一致），本批 +1 同步在档。
- **R3 书源接驳 + R3.5 提炼管线（后端全链，零前端字节）**（2026-11-18，正典=《musespiral-书籍内容提炼管线设计-2026-11-18.md》+ 架构分期 §四 R3 行 + 《musespiral-提炼管线前端设计-R3.5实施正典-2026-11-18.md》+ API 契约 §3.10 五条；基线 2157 收集 → 2198（+41=test_book_fetch.py 单文件 40 用例 + 既有文件 1 处新增锚），全量 **2197 绿 + 1 既有 skip**；**ui.html 三源零改动**——本批只做数据面与端点，前端四触点（#books 详情态/switch/步级进度/未提炼徽）归后续前端批）：
  - **引擎客户端实调（G1）**：`infra/bookengine` 从抽象转实调——`/search`（POST 聚合）/`/book/info`/`/book/toc`/`/book/content` 四方法按前置分析 §6.1-6.4 响应形状校验（`_require_shape`，形状不符=集成故障→降级异常，不静默）；`available()` 3s 探活、`health()` 缺席返回 `{absent:true}`；**回环钉死**常量 `BASE_URL` 不可配置（无构造参数/不读 base env）；**`MUSESPIRAL_ENGINE_MOCK=1` 全链 mock 开关**——四方法返回确定性假件（health `version="mock"`，正文内含广告行/乱码行作清洗链夹具），供引擎 R1-R2 未就绪期测试与前端联调分离
  - **TASKS 13→15 键**：`chapter_digest`（逐章提炼卡，cache=true）/`book_digest`（全书综述，生成类恒不缓存）——扩键自动继承全套任务面（ai.json routing / `prompts.d/<task>.txt` 覆盖级联 / ai check 探测 / F45 方言守门 `core/agent` 扫描域 / `per_task.chapter_digest.daily_calls` 限额）
  - **`plans_builtin.build_book_digest(chapters)`**：N 个 digest 步（`chapter_digest` cache=true max_out=2000 budget_in=8200）+ ≥5 章追加 1 个 `book_digest` 综述步（`carry={digest_i: tail:2000}` 整卡尾携、`synthesis` 槽、max_out=3000，另给 `synthesis=` 显式覆盖供服务层补综述）；**`budgets.RUN_STEPS` 8→16**（9 章书=10 步、R4 前端「最新 10 章」=11 步，8 步上限会让主场景不可跑；in/out 字符上限不变且构造器仍按 Σ步上界自报 run 预算）；**零新编排代码**——步级进度/预算对账/缓存/失败存证全由 Phase D interp 免费提供
  - **清洗函数**：`core/booksource/clean`（L2 纯）——`extra_rules`（源级 replaceRegex 简化：编译后 `re.sub` 对，非法正则可读拒）+ 内置广告行正则表 + 乱码行判定（U+FFFD/C0/C1 占比阈值，短行放宽）+ 空白归一（行内去空/连续空行压缩/整体修剪）
  - **`services/book_fetch_service`**：选章 → 逐章引擎取文+清洗+**章节缓存**（`~/.musespiral/book_cache/<bookHash>/<idx>-<title>.txt`）→ `build_book_digest` plan 执行（**失败续跑循环**：首个失败章降级→剩余章重跑，预算触顶/连续 3 章失败→剩余全降级）→ ≥5 卡补跑综述（digest 步 cache✓ 全命中，仅综述新出账）→ 素材落库。**降级优先**（设计 §2.4）：AI 失败/AI 未配置/预算触顶/提炼开关关——四路都落「原始清洗文本 + `meta.book.distilled=false`」，**无 AI 环境金路径不断**；**部分成功是合法终态**（result 明列 `fetch_failed` M 完成/N 失败，仅一章未取到才 failed）；素材形态=一章一条 `type=text`（`origin.uri=book://<hash>/<idx>` 幂等锚、`license` 提炼卡 AI-GENERATED+`meta.ai_generated` / 降级 UNKNOWN、`meta.book` 七键含 `original_chars`/`distilled` + `meta.original_ref`、`chain=[{from_id:sourceUrl, op:"book_fetch"}]`、`triage.enabled=false` 初始）+ 综述一条（`uri=…/synthesis`）
  - **Studio 五端点（GET +3 / POST +2，契约 §3.10）**：`POST /api/book/search`（job **book_search**，提交前探活缺席→200 `{ok:false}` 灰灯）/ `POST /api/materials/from-chapters`（confirm 闸 + **提交期零落盘**——materials/book_cache 全由 job 写，形状校验与探活都在 submit 前 → 失败零 job）/ `GET /api/book/info` `/api/book/toc`（同步引擎代理，缺席 `status:"absent"`）/ `GET /api/book/original`（**三道门**：book_cache 边界（`resolve_original_ref` 同款 `_resolve_inside` 纪律）+ `.txt` 白名单 + 50k 折叠「前 20k + `full=1` 展开」）；jobs **KINDS 15→17**（+book_search/+book_fetch）；契约锁 GET 37→40 / POST 51→53 与路由表三处对拍绿 + 域内第二道锁
  - **素材模型扩位**：`META_BOOK_KEYS` 五键→七键（+`original_chars`/`distilled`）；`validate_material` **豁免条二**——原始 text 素材允许**单条 `book_fetch` 链**（from_id=bookSourceUrl 虚拟标记，与 G1 generate 豁免同构；其余 chain 组合照旧拒）
  - **既有锚点重锚（RUN_STEPS 上调的连带）**：`agent_service.build_run` 8 篇综合（9 步）现可执行（原「执行期被步数上限拒」的张力消解）、`tags batch` 分批大小 `_BATCH_CHUNK=8`→`budgets.RUN_STEPS`（16）、plan/budgets/D4 三处锚定测试同步改为 16
- **R0 书源域全链落地（纯 Python，引擎缺席全功能可用）**（2026-11-18，正典=《musespiral-书源功能架构设计与分期规划-2026-11-18.md》+《musespiral-书源功能前置分析-legado-2026-11-18.md》+ API 契约 §3.9 九条；HEAD 基线 2051 收集→2157（+106=书源域六测试文件 102+CLI 快照 booksource 组 1+复核轮回归 3），全量 2156 绿+1 既有 skip；**本批零前端——ui.html 逐字节零变化（268,206B，272KiB 门内，双跑构建同 sha256）**）：
  - **模型与导入（L2 纯，键名不可变生态铁律）**：`core/booksource/model`——BookSource 33 键全表照 `BookSource.kt` 实读+规则组五对象字段表（ruleSearch/ruleExplore/ruleBookInfo/ruleToc/ruleContent 逐键照 `rule/*.kt`）+归一（缺键补 Kotlin 声明缺省、类型宽容、**未知键原样保留**；规则组只解包不补键保 round-trip）+旧格式兼容一层解包（`unwrap_rule_group` 同构 legado INITIAL_GSON jsonDeserializer，不递归）；`importer` 四分支识别（① JSON 数组/单对象→`sourceUrls` URL 数组递归拉取**仅顶层**②绝对 URL→fetcher 注入拉取③拉回内容不再递归④纯 JS 单文件源可读错误「R1 建设中」不给误导性格式错误）；`merge` 三态判定（isNew/isUpdate/latest 按 lastUpdateTime 宽容取整）+importKeep 三开关（keep_name/keep_group/keep_enable；**customOrder 恒保留本地**——legado 原语义无开关）
  - **存储三件套（L1）+单一持有者（L3）**：`~/.musespiral/booksource_subs.json` 订阅表 / `booksources/index.json` 轻量投影（列表页不载规则大字段）/ `booksources/<sha1前16>.json` 规范 JSON **原样**——`services/booksource_service` 唯一编排落点：**导入预览零落库**（字节断言锚 test_import_preview_writes_zero_bytes）/ `import_apply` 唯一写面（selections 显式选择覆盖默认三态，未知 url 忽略）/ 订阅刷新状态机（间隔闸门→**先落 last_fetch 乐观戳（失败不回滚，legado cacheSource 同语义）**→锁外拉取→silent_update 直接落库**继承本地分组**/非静默进待确认缓存 `_PENDING` 取走即清）；`infra/booksource_fetch` 第四条出口线最简门（**https 强制**注册期执法+30s 超时+2MB 读满即停截断拒收+`#requestWithoutUA` 后缀去 UA 逐字同构+utf-8/gb18030 双解码；robots 不适用——订阅 URL 是用户显式提供的规则包地址）；`infra/bookengine` 抽象客户端——**回环钉死** `http://127.0.0.1:8792` 常量不可配置（不读 env/无构造参数），search/book_info/toc/content 四方法 R0 只立签名恒抛 BookEngineUnavailable（实调归 R3），`engine_status` 捕获缺席返回 `absent` 是返回值不是异常（前端灰灯数据源）
  - **Studio 9 端点（4 GET+5 POST）+CLI 面**：契约 §3.9 同批入锁——`CONTRACT_GET_EXACT` 33→37 / `CONTRACT_POST_EXACT` 46→51 与路由表三处对拍绿，域内第二道锁 test_route_surface_locked_to_contract；五 POST 全走 confirm 全局闸门；`musespiral booksource import <text_or_url> [--apply] / list / refresh [url] / subs add|del|list`——import 缺省=三态预览零落盘、`--apply` 落库，refresh 手动刷新旁路间隔闸门（force 缺省 true 显式语义）；素材 `META_BOOK_KEYS`（name/author/source_name/chapter_index/chapter_title）+`book_fetch` 血统动作常量扩位（R0 只定 schema 不写入，取文闭环归 R3）
  - **集成轮收口（2026-11-18，本条目）**：①端点族集成冒烟新增——make_server 夹具 9 端点全 200 + **URL 导入经假订阅文本**（fetcher 注入 monkeypatch `booksource_fetch.fetch`，②→③ 分支全链零真实网络）；②契约锁三处实数核对绿（文档 33→37/46→51 = EXACT 集合 = 路由表 37/51）；③设计正典 §六「族 7 端点」勘正为 9（§四表 7 行实含 9 端点按行数误计，代码 docstring 同步）；④构建确定性双跑同 sha256 + ui.html 与 HEAD 逐字节相等（零前端批断言）；⑤复核轮修复（八项复核记录两项可操作）——**零落库门补强**：既有零写门在空 home 取证（before={} 平凡成立）→ 新增 `test_import_preview_zero_write_on_populated_home`（先 add_sub+apply 落三件套，再对同 URL 旧版/新版各预览一次，全 home 字节不变）；**脏索引降级收口**：`_local_projection` 的索引回退行缺 bookSourceGroup/customOrder/enabledExplore 规范键，被 importKeep/静默刷新分组继承拿去合并会把导入值洗成 None/0/True（源文件被手工删而索引残留时触发）→ 新增 `_local_full`（合并偏好唯一取数面，只认规范 JSON 全字段源；三态判定仍走投影防 isNew 误判），import_preview/refresh 静默路径两调用点切换，双路径回归测试红绿对拍锚定（修复前 2 failed 实证）
- **G1 组合批：文生图 + F1 AI 治理读面 + E1 一键金路径**（2026-11-17~18，正典=`docs/项目方案/musespiral-文生视频文生图调研-2026-11-17.md` §四/§五裁决/§七 A-1~A-5 + 《musespiral-组合批设计评审记录-2026-11-17.md》四修正 + API 契约 §3.7 七条端点；1894→2040 测试绿（+146，含集成轮三条 make_server 冒烟 + 一条 adapt LLM 依赖勘正锚）；构建产物 265,901B 距 260KiB 门余 339B、`AFTER_P1_BYTES` 重锚同值）：
  - **G1 文生图（生成/采纳/连接验证三 POST + 预览字节流 GET）**：`infra/media_gen` 唯一出网出口——host 白名单 https 双上游（PROVIDERS 预设派生单一事实源）、请求恒显式 `response_format=b64_json` + URL-only 模型下载兜底（fetcher SSRF 门 + 8MiB 字节门 + 魔数复核）、seed 可选 + params 透传（model/prompt/response_format 三安全键不覆盖）、api_key 只进 Authorization 头、超时 120s；`services/media_gen_service` preview（**同步预览零落 materials**——A-2 服务端临时文件 `~/.musespiral/media_preview/<id>.<ext>` + sidecar，内存不撑爆；>24h 陈旧预览顺带 GC；「拒绝即消失不留痕」不建 job）/adopt（人工采纳**唯一写面**：临时文件搬正 + 统一转 PNG + tEXt 四键 prompt/provider/model/generated_at（GB 45438-2025 隐式标识合规）+ 缩略图 + 落库）/verify（`{base}/models` 探活三态 ok/down/**unconfigured** 回写 `media_health.json`，down 是返回值永不 4xx/5xx）；落库形状（裁决 1/4）：`type=image`、`license=AI-GENERATED`（第四枚举）、`payload.meta.ai_generated=true`、`origin.source_id=ai_gen`、`provenance.chain=[{from_id:"ai",op:"generate"}]`、`triage.enabled=false`（默认不进发现页推荐）、幂等锚 `generate://sha256:<指纹>` 同图重复采纳 dedup=true 零追加；`GET /api/media/preview` 前端 `<img>` 直指（形状 400/不存在 404/魔数不符 400，Content-Type 按魔数，预览临时态不发 immutable）
  - **评审四修正落位**：①media 档案**独立命名空间**——ai.json 同文件 `media_profiles`+`media_default`，不进 chat TASKS/routing（media 走 /images/generations 不经 chat()，进 TASKS 会被 ai check 用 chat 端点误探测）；chat/media 双命名空间互不擦写；`musespiral media config/list/verify` CLI 面，key 掩码零回显（canary 全链终检：错误文本/CLI 输出/落库行/预览 sidecar/健康快照全零命中）②同步不建 job（图像秒级~十秒级，job result 持久化=预览留痕违规）③E1 触发端点与 steps 执行体/CLI 分离补位 ④采纳统一转 PNG（tEXt 是 PNG 专属）
  - **F1 AI 治理两读面**：`GET /api/ai/usage?days=7`（`infra/ai/usage.summarize` 单一权威——与 CLI `musespiral ai usage` **同数同口径**；任务×档案聚合、命中不出账、days∈[1,90] 越界 400）+ `GET /api/ai/budget`（`infra/ai/budget.load` 三层预算读，缺省兜底零配置可用，零 secret）；设置面「近 7 日用量」pbar 条（对齐仪表盘 viz）+ 日预算行 + 文生图健康灯三态
  - **E1 一键金路径**：`services/pipeline_service`（check→title→cover→adapt→pack **混合管线**——**LLM 步=title+adapt**（2026-11-18 集成轮勘正「其余四步确定性」失实）：title 未配置走启发式 H1 照常写回；adapt 配置态四平台各一次 chat(task=adapt) 进 F79 预算、未配置 xhs/zhihu 启发式降级而 channels/douyin 抛 AdaptNeedsAI 可读引导——**无 AI 环境管线必停于 adapt**；check/cover/pack 确定性；串行调既有 service 非子进程；每步 `{step,status,detail,artifacts}`、**失败即停**保留部分产物、`--skip` 跳步、cover 1+变体 4+物料包 4=9 件产物）+ `POST /api/action/pipeline`（kind=`pipeline`，jobs KINDS 14→15；构造期校验在 `submit_to_runner` 内 `runner.submit` 之前完成——校验不通过零 job）+ `musespiral pipeline run` CLI；前端操作 Tab「一键到物料」btn-primary → job → 步级行（stepRows 任务面板与操作 Tab 同源同形）
  - **集成轮收口（2026-11-18）**：契约锁三处对拍绿——API 契约 §3.7 七条与 `CONTRACT_GET_EXACT`（30→33）/`CONTRACT_POST_EXACT`（41→45）/路由表实测相等；前端三面接线（G1 生成面板 idle→生成中→预览|失败状态机、F1 用量条/健康灯、E1 金路径按钮）；三条 make_server 冒烟——生成 preview→adopt **落库形状全对**（materials.jsonl 行同形 + tEXt 四键 + 读面可见）/pipeline 夹具文章**全链跑通**（POST→后台 job→HTTP 轮询 done 五步九产物）/用量条真浏览器渲染（mock 两读面→pbar 两行 + 条宽按峰值 + 日预算行）；**契约勘正（评审修复）**——「其余四步确定性」五处表述失实（adapt 实为 LLM 依赖步：配置态四平台各一次 chat，未配置 channels/douyin 抛 AdaptNeedsAI），契约 §1.4/§3.7、jobs KINDS 注释、pipeline_service docstring、本条目同步改为「LLM 步=title+adapt」并加回归锚 test_adapt_step_llm_dependency_unconfigured_fails_readable（无 AI → steps_done=3 停于 adapt、可读引导、pack 不执行）
- **Phase D F75-F79 AI 智能体层**（2026-11-17，M0-M4 五里程碑收官，正典=`docs/项目方案/musespiral-D智能体设计-2026-11-16.md`；1646→1894 测试绿（+248）；`infra/ai/client.py` 零改动、Studio 前端字节零增量；CLI 快照只增不删）：
  - **M0+M1 引擎与治理底盘**：`core/agent` 四纯函数模块（plan schema 校验/interp 顺序折叠/budgets 字符口径/plans_builtin 内置计划——零 I/O 零时钟零全局态，chat_fn 依赖注入）+ `infra/ai` 治理四件（cache 五元组 key 200 条 LRU/usage 只记计量不记内容红线/budget 全局+per_task 双层日预算/gateway `chat_policed` 五段序 ①查缓存→②预算→③chat()→④记账→⑤写缓存，命中免计费、BudgetExceeded 可读引导非崩溃）；TASKS 9→12 键（agent_extract/agent_synthesize/tag_suggest，自动继承路由/prompts.d 覆盖/方言守门）、jobs KINDS 12→14（agent_run/topic_radar，result 只放计数无正文）；架构门扩 D1-D4 四条（core/agent 纯度、gateway 只 import 同层、agent+gateway 域无 urllib 旁路、新模板方言守门——守门自身相对导入解析缺陷被抓出并修复，红绿对拍锚定）
  - **F75/F76 多步编排与双采纳（乙组）**：`services/agent_service` + `musespiral agent`（plans/run/runs/adopt）——synthesis_v1 三步（逐素材 extract→synthesize）走 job kind=agent_run、run 目录 `~/.musespiral/agent_runs/<run_id>/` 全程存证；CLI 进程内一次性 runner 轮询打印步级进度；构造期校验失败零 job 零 run 目录；run 级三级预算触顶→budget_stopped 保留已完成步；adopt 双目标（material=derived 素材 provenance.chain 全集+license 最严者胜+synthesis:// uri 幂等；compose=种稿 draft.md 会话，镜像 compose/new 形态）；`agent runs --prune` LRU 清理（keep 50，按 finished 新在前）；契约先行：API 契约 §1.4 kind 14 种+run→job 终态映射表、§3.6 五条端点全量落档
  - **F77 素材标签建议（甲组）**：`services/tag_service` + `musespiral tags suggest|batch` + `POST /api/action/tags_suggest`（同步 preview 不建 job，preview 即焚判例同 refine）；AI 经 gateway `chat_policed(task="tag_suggest", cache=true)`——同素材重看建议零网络零出账；采纳=并集超 12 保序截断→复用既有 `/api/materials/triage` 窄门（不另立写端点），materials.jsonl 采纳前字节不变
  - **F78 选题雷达（M3）**：`core/discovery/topic_radar`（L2 纯，三源聚合 radar/KB/星标、已写过 difflib ≥0.6 排除、kind/title 字典序并列确定性）+ `services/topic_radar_service`（快照史 ≤20 份 LRU+latest.json）+ `GET /api/topic_radar`（只读空态 snapshot:null）+ `musespiral topic-radar`（--refresh/--no-ai，hub down=down_sources 注记不阻塞 KB/星标腿）
  - **M4 运维命令收官**：`musespiral ai cache [--stats|--clear]`（条目概览/按 task 分布/全清零副作用）+ `musespiral ai usage --days N`（任务×档案 调用/命中/命中率/字符日汇总，读侧现算不回写）+ `musespiral ai budget [--set 点路径]`（daily_calls/daily_out_chars/per_task.<task>.<key>，tmp+replace 原子写，与 ai.json 分离）——CLI 快照 ai 组 +3 行只增；**契约锁三处对拍修正两笔**：§3.1 POST 标题 42→41（算术笔误，枚举/CONTRACT_POST_EXACT/路由表三处均 41）与 §1.4 kind 清单补列 `status`（14 词与 KINDS 逐词相等，首版起漏列），附录补 2026-11-17 M4 复核块
  - **复核修复批（2026-11-17，七项全清）**：①**run_id 路径穿越收口（high）**——`run_dir` 咽喉层白名单 `[A-Za-z0-9][A-Za-z0-9._-]`（compose _SLUG_RE 同款）+ `read_run` 穿越形态 None 兜底 + `GET /api/agent/runs?id=` 显式 400（契约 §3.6-4/§五 400 表增补；复现实测 `?id=../sneak` 曾可读出 home 下任意 JSON 含 api_key 明文、`adopt('../../x')` 曾可把 home 外伪 run 落库，修复后攻击重放全阻断）；②**license 据 run 存证（high）**——`run.json inputs.licenses` 构造期快照落盘，采纳按快照取最严（删 ALL-RIGHTS 源不再让综合稿许可变宽松；legacy run 无快照按 id 全集重建、缺失源记 UNKNOWN 参与最严）；③agent 步模板接通 F47 覆盖级联——`apply_prompt_overrides` 在服务层组装期应用（interp L2 纯函数不 import infra），`prompts.d/agent_extract.txt` 等对 agent/tag_batch 步真实生效；④gateway `chat_policed` 增 `template` 参（生效模板文本，F79.1 口径修正）——agent 步/`step_templates(plan)`、tag preview/`load_override or DEFAULT_PROMPT`、雷达增强/`AI_ENHANCE_TEMPLATE` 常量三路透传，内置模板变更也使缓存 key 变（此前仅哈希覆盖文件，tag_suggest 无覆盖时恒 sha1('')）；⑤`topic_radar_service` 补登 F45 方言守门扫描表（红绿对拍：注入 qwen 字样 2 门红、还原绿）；⑥架构门新增 D5「agent_service 写面仅 adopt_*」（add_material/new_session/DRAFT_FILE 只许出现在采纳函数体，违规样本自证）；⑦采纳前零写测试补齐 §七三处字节级（materials/正稿 *.md/既有 compose draft.md）
  - **红线断言**：client.py `git diff` 零改动；ui 前端源（ui.tmpl.html/ui.css/ui.js/ui.views 六视图/构建产物 ui.html）`git diff` 零改动；缓存/台账文件无 prompt 正文/无 api_key（结构 schema+canary grep 零命中）；jobs result 无正文；缓存命中不消耗预算（cache 在 budget 之前）
- **第二十期 F53-F58 素材库与信息源**（2026-11-16，M1-M4 四里程碑收官，1234 测试绿含 e2e）：
  - **数据面三持有者**：`~/.musespiral/sources.json` 信息源注册表（infra/sources/registry 单一落盘面，kebab id/type 枚举 radar_hub|kb|dir/rss 预留拒收/radar_hub base 回环钉死 127.0.0.1——SSRF 纪律延伸）+ `~/.musespiral/materials/materials.jsonl` 追加式素材索引（同 id 末次胜出读序合并；immutable 原始——payload 落库不改写，人工只动 triage 三键；删除=墓碑行+连坐清单+「素材已删」徽章非静默）+ jobs 增 `ingest` kind；core/materials L2 纯函数（模型校验/合并读序/连坐解析/分诊谓词，零 I/O 过架构门）
  - **F54-F55 采集与接驳**：ingest_service 双源刷新（kb 扫描→text 素材引用不复制；radar_hub 订阅表达式求值→radar_signal 素材 meta 四键 line/grade/score/url）；radarhub 只读客户端四端点钉死（/api/overview /api/radars /api/radars/<id>/outputs /api/health，宕机=down 状态不抛、灰灯不阻塞），不接 run/stop；「刷新全部」=串行单步循环（本地单人无调度器）；**重采幂等修正（2026-11-16 门红复测抓出）**：内容指纹剔除 fetched_at/triage——跨时重采等值跳过不改写（旧实现全行比较，重采 fetched_at 必前进→稳定撞 immutable ValueError，同秒背靠背测试走运相等掩盖缺陷；真 hub +37min 复测实证），真内容漂移仍 immutable 零写入 fail-fast，用户分诊态不被重采冲掉
  - **F56 发现页收编**：导航「发现」→「素材」Tab（view-discover 退役）；/api/materials 查询+评分现算（kb 类沿 F27 重扫原文、radar_signal 取 meta 分级）+ drafted 由正稿 frontmatter.source 推导（discovered.json 读侧兼容，收编视图零写入；CLI discover_draft 记录保留——CLI 命令族零变更，专门快照断言 test_discover_cli_snapshot 逐字节对拍）；分诊三键窄门/删除两步 confirm+连坐声明（/api/materials/triage|delete）
  - **F57 加工动作 M0（本期飞轮关键：AI 只起草，人工采纳才落库）**：TASKS 增 `refine` 键（ai route/检查自动扩列）；services/refine_service——chat(task="refine") 摘要**同步预览零落盘**（不建 job：job result 持久化即预览留痕，违反「拒绝即消失不留痕」；prompts.d/refine.txt 覆盖级联+{{material}} 插槽）；人工「存为素材」adopt 落 type=derived（provenance.chain=[{from_id,op:"summarize"}] 血统只由采纳写入、license+license_note 继承源素材、origin.source_id 指回、uri=refine://<源id>/<ts>/<正文指纹> 同秒多采不撞幂等）；/api/action/refine 两形态 confirm 全局闸门+密钥零回显（AIError 面经 _error_payload 脱敏，测试锚定 api_key=*** 形态）
  - **F53 源连接**：GET/POST /api/sources（清单+素材计数/注册 upsert——dir 必带 config.path、kb 必带 config.root、radar_hub 回环钉死拒收）+ /api/sources/verify|enabled（健康三态 unknown|ok|down 显式回写，无自动轮询）
  - **F58 构建器**（M3）：ui.tmpl.html+ui.views/ 五视图拆源+ui.css/ui.js 经 scripts/build_ui.py 合成+保守压缩（注释/尾空白/空行折叠，字符串字面量零触碰对拍）；F58 实测回收 1,031B，M3 六项交付后产物 145,820B 超 136KB 门 6.5KB→主会话裁决 dwfq-81969dd9-1 扩门 144KiB 一次到位（宽授权间接追认：用户 2026-11-15「裁决都可以通过」，逐项明示待用户；锚定防回涨）；**M4 未接 UI 按钮（素材详情「AI 摘要」仍占位 toast）——产物余量为 0，接线须再裁决字节预算**
  - **迁移三件·真实环境执行**（M4）：kb_sources.json 级联→sources.json 固化（真实 ~/.musespiral 已落盘，root=docs/ai-knowledge-base+子源表）；discover_stars.json→triage.starred（真实环境星标空集，0 迁移）；P19 星标端点 /api/discover/star 改读写 materials（契约形状不变，旧文件停写）；两轮连跑幂等断言 PASS（第二轮零写入、旧文件 discovered.json/kb_root.txt 字节零变化）；radar-hub 只读探针实测（health ok/10 线/embedded 产物可达）
- **第十七期 F44-F45 AI 双柱**（2026-11-15，裁决⑦落地，950 测试绿 / ui.html 零增量 102,617B）：
  - **F44 风格档案全任务注入**：habits_inject 语义扩展为 style 块（habits 摘要 ≤12 条 + 新增 `~/.musespiral/style_samples.md` 用户范文选段 ≤3 段冷启动基线；恒定 `<!--style-->` 边界标记）；注入消费面从 rewrite-only 扩到**六生成任务**（rewrite/adapt/title/digest/annotate_rewrite/discover_suggest，位置统一在任务指令之后）；两资产全无不注入不报错；`musespiral style init` 从已定稿抽段或生成模板
  - **F45 供应商无关保障**：`musespiral ai check [--task][--profile]` 逐任务最小真实请求（走 chat 流式/超时/降级，仅 stdout 不落盘）汇总任务×档案×通/不通+错误分型；**方言守门**进 `tests/test_architecture.py`（prompt 组装点目录递归+点名文件扫真实树，禁 gpt/glm/qwen/claude/deepseek/gemini 字样，违规样本自证真拦截）——**守门落位 high 修复实证**：初版落 conftest 不被默认收集（`pytest -q` 收 0 例），修复迁 test_architecture 后默认收集 6 例+真实树扫描+注入即红
  - **真实演练实证（裁决⑦首次机器验证）**：ai check 全任务真路由冒烟通（rewrite/adapt/digest/… × monk 各 ~2s）；title 双档案切换 `--profile monk` 与 `--profile monk-fast` 两通——「换供应商不改代码」成立
  - **low 六项清偿**：L1 cover 版本池文案（残留 title --apply/cover docstring/edit_actions 三处另记）/L2-L3 运营底盘正典措辞对齐实现/L4 platform_cmds 前置查 root 向上探测修正（嵌套布局漏查）/L5 快照注记/L6 title AI 降级不可达端点零 mock 用例
- **第十六期 F41-F43**（2026-11-15，两组并行 + 集成收口，908 测试绿 / ui.html 零增量 102,617B）：
  - **F41 stats 接口迁移**（裁决③落定，F17 遗留「迁移待裁决」就此关闭）：`stats --sync` POST 端点 `getarticletotal`→`getarticletotaldetail` 直接替换零双轨；官方契约 2026-11-14 核实——日期范围仅支持 1 天（begin==end）、end_date 最大昨日、每篇仅统计发表起 30 天、数据存储起始 2025-11-01；响应三形态防御摊平（新 `detail_list[]` 嵌套/旧 `details[]`/扁平），字段「旧名优先、新名（人数口径 read_user 等）兜底」双读、缺失恒 0 不虚报；真机返回形态待批次④b 收敛
  - **F42 平台扩展（掘金+B站专栏）**：PLIMITS 唯一事实源补 juejin（标题≤100 字/封面 1600×900）与 bilibili（标题≤80 字/封面 1600×1000/≤5MB）；registry 两平台 route=manual_pack；adapt/pack/check/banned_words/title/cover 消费面随表扩列；浏览器流 juejin/bilibili 骨架 + 选择器 YAML 外置（待真机批次④校准）；flows 平台集与 registry 对拍锚定（kuaishou 防回潮断言，tests/test_uploader_browser.py）
  - **F43 编辑级版本回滚**：版本池单一持有者 `infra/storage/filesystem`（`<article>.md.bak.<YYYYMMDD-HHMMSS>` 秒级命名、滚动保留 5 份 `MUSESPIRAL_BAK_KEEP` 可调、旧无时间戳 `.md.bak` 读侧兼容恒排尾部）；Studio 批注保存/封面写回/`title --apply` 三处写回统一入池；`musespiral restore` 列版本 + `--apply N` 恢复（当前版先入池——恢复可再恢复）
  - **集成收口**：cli.py 注册 `restore`（F43 注记）；快照基线只增不删扩展（restore 条目 + root 新行列宽 11 不变）+ cover `--platform` 扩列 `juejin|bilibili` 实测捕获；`platform list` 七平台（5+2）实测；README 已知限制②③/架构简图/选择器路径/cookies 表随迁更新（六平台、getarticletotaldetail、`musespiral/browser/selectors/`）
- **真机批次·②公众号 API 全链收官**（2026-11-14，账号「VV写字的地方」= 个人主体·暂未认证订阅号）：
  - **publish 真跑成功**（20:17）：token→封面/正文图上传→建草稿全链通，`draft_media_id=hIe7Ii…`（后台草稿箱可见，人工点发表即终发）；`~/.musespiral/publish_log.jsonl` 首条真实记录 + token.json 缓存落盘
  - **出口 IP 池判例**：PolessVPN TUN 国内直连出口为**池化逐连接轮换**（实测 117.28.97.22 / 59.61.71.190 交替）——白名单只卡 token 端点，**token 到手后整条链路不再查 IP**；40164 时重试即可命中白名单 IP（publish 重试首把即中）。长效解=VPN 把 api.weixin.qq.com 加入代理规则（出口恒为已加白 104.128.72.41）
  - 权限面：草稿箱 `draft/count` ✅ / 素材 `add_material` 权限通（探测体报 40113=已过权限层）；发布 `freepublish` ❌ `48001`——个人未认证账号无发布 API（**账号能力边界**），`submit` 永久不可用→终发走后台人工点击（与红线天然一致）
  - 小债（P14 顺手清偿候选）：publish 建草稿成功后自动置 `published` 与状态机冲突（draft→published 被拒、WARN 引导先 reviewed）——publish 语义=建草稿，自动置位应改 `reviewed`；Studio 演示 fixture 行（root publish_log 2026-11-11 demo）在 F36 周历设计时须排除
- **第十三期 F31-F34 定稿生产线**：封面四路线（title-card 双路径/from-cards/from-poster/from-image；非 mp 平台封面只落图不写 frontmatter，pack 探测优先 `cover.<platform>.png`）+ 平台封面规格表落 PLIMITS（cover_w/cover_h 唯一事实源：mp 900×383 / xhs 1242×1656 / douyin 1080×1440 / channels 1080×1080 / zhihu 豁免）+ `musespiral title` 多候选优选（镜像 digest 范式，TASKS 增 title，--platform 字限过滤）+ 违禁词 WARN（内置表∪用户表，标题行入扫、围栏代码豁免）+ `check --platform` 平台预检（图数口径=pack 语义）+ 五命令批量 nargs=-1（单文件逐字节兼容，聚合退出码）——814 测试绿，ui.html 零增量
- **F35 文章库备份**（独立先行切片）：`musespiral backup` 打包 articles root + ~/.musespiral（除 cookies/）为带时间戳 tar.gz 并轮转（--keep 默认 5）；首备份已落 ~/musespiral-backups/

### Changed

- **项目改名 mdpub → musespiral（独立开源）**（2026-11-21，用户命名裁决：Muse（灵感女神）+ Spiral（螺旋上升的打磨闭环）；全量改名——包目录 mdpub/→musespiral/、模块目录 modules/mdpub→modules/musespiral、环境变量 MDPUB_HOME→MUSESPIRAL_HOME、状态目录 ~/.mdpub→~/.musespiral、CLI 命令/plist label/文档引用同步；360 个文件自动改名+4 处手动修复（paper-ink.css vendor 锚 2713→2718、cli_snapshot cover 快照 CliRunner 重新生成、scan_probe/studio_screenshot 脚本路径、pyproject license 改 PEP 639 字符串格式）；2875 passed / 1 skipped 改名前后测试数一致；**独立开源仓库已推送 github.com/SeekerGalahad/musespiral**（MIT / 12 topics / 524 文件 / 7.7MB；推送前安全审计：零硬编码密钥、零真实路径、零凭据文件））
- **开源准备**（2026-11-21；README 重写 180→230 行——开篇「开源的内容流水线」、三个核心差异（时间戳锚/AI 产物默认建议/飞轮闭环）、插件系统章节、与竞品关系、五条设计原则+Alpha 状态声明；CONTRIBUTING.md 新建（两条硬规则：禁 AGPL/GPL+AI 能力必须配裁决）；.gitignore 排除构建产物与本地凭据；隐私路径清理 4 处测试代码 /Users/wagic→/home/user；2875 passed / 1 skipped）
- **M3 按视图拆分——首屏 286KiB→137KiB，体积门结构性约束解除**（2026-11-19；触发条款强制执行（手写 assets 367,766B / 触发线 368,640B 仅余 874B）；ui.js 源加九视图边界标记（// @view: // @endview），build_ui.py 按标记拆产物：core.js 55,213B（工具/路由/状态/命令面板/toast/jobs/ensureView）+ assets/views/*.js ×9；`core.ensureView(view)` 按视图懒注入 `<script>`（幂等）；死 CSS 清理；分层锚替换单文件 208KiB 锚——core ≤160KiB / 单 view ≤40KiB / 总量 ≤380,000B + 首屏 ≤240KiB；实测首屏 140,444B=137.2KiB（拆分前 ~286KiB，**-52%**）/ 手写总量 323,203B；修拆分过程引入的哨兵段倒置（__IM_END__ 错移 material 尾部致 node 行为测试 8 红）+ 五个测试文件源锚改读 core+views 合并面；2526 passed / 1 skipped）
- **服务层重构——compose 六簇 + actions 六域**（2026-11-19；compose_service 1734 行 → compose/ 包六簇（store 385 / prompt 204 / summary 348 / generate 400 / outline 315 / characters 147）+ 50 行门面 re-export 全部 71 个原定义（符号集对拍零缺失，studio 调用面零改动）；actions.py 904 行 → handlers/ 六域（compose/materials/article/platform/discover/assist）+ 63 行注册表；契约锁 GET 42 / POST 62 未变、架构门 28 断言全绿；顺带修 M3 遗留两个真 bug：DNAV 曾在 design 视图块内（未访 #design 前 ⌘1-7 视图外全失效）、loadAiMeter 曾在 sources 块内但 #ai-meter DOM 在 settings（AI 用量条永不渲染）；2526 passed / 1 skipped，每模块 ≤400 行）
- **M1 前端多文件化·构建器双产物 + 静态服务面**（2026-11-18，正典=《musespiral-前端多文件化设计-2026-11-18.md》§二~§八；**红线级变更，用户 2026-11-18 已裁决**：体积门 13 次扩门的根因是「零依赖单文件交付物」的形式约束 vs 功能持续增长——多文件（本地 assets/ 相对引用）仍是零外部依赖、仍可离线，破的只是「单文件」形式。基线 2217 绿+1 skip → **2226 绿+1 skip（+9：test_build_ui 15→25 用例）** → 复核修正轮后 **2242 绿+1 skip**（+16：build_ui 25→40 参数化/回归锚 + e2e +1）；skip 为 test_media_gen 既有降级分支用例）：
  - **构建器双产物（`scripts/build_ui.py`）**：源组织零改动（ui.tmpl.html/ui.views/ui.css/ui.js 仍唯一源码）→ 双层产物：①`ui.html` 壳=tmpl 骨架+八视图 HTML 内联（F58 纪律 HTML 零压缩）+首屏引用（head 第 7 行 `<link rel="stylesheet" href="assets/core.css">`、`</body>` 前 `<script defer src="assets/core.js"></script>`）；②`assets/core.js`=ui.js 两段 IIFE 各自 `compress_bytes` 后原序拼接、`assets/core.css`=ui.css 压缩全量。`render()`/`render_core_js()`/`render_core_css()` 三个纯函数，无时间戳/环境量；`_write_if_changed` 内容不变不写（保 mtime 防 git 抖动）。
  - **静态服务面（`studio/assets.py` + `studio/server.py`）**：`GET /assets/<rel>` 走 server 层特判（与 `GET /` 同层——静态文件非 API 面，且 ETag 304 需读 `If-None-Match` 请求头，不进 `_get_response` 的 `(ctx,path,query)` 签名）。安全四门=①root 边界（复用 `_resolve_file(_STUDIO_ASSETS_DIR, rel)`：绝对路径/NUL/`../` 穿越 400）②后缀白名单仅 `.js`/`.css`（`_ASSET_TYPES`，svg 恒拒——同源脚本执行面，与 `_STATIC_TYPES` 不收 svg 同理由）③ETag=mtime_ns+size，命中回 304 空体 ④未命中 200 + `Cache-Control: no-cache`（每次 revalidate，改完立即生效）。产物目录按包位置解析（`Path(__file__).resolve().parent / "assets"`）——仓库开发态与 pip 安装态都是磁盘真实目录。
  - **体积账（实测，构建双跑 sha256 一致后 `wc -c`）**：壳 **39,339B=38.4KiB**（tmpl 11,709B + 八视图 HTML 28,636B 为物理下限）+ `core.js` **193,303B=188.8KiB**（源 ui.js 208,738B，压缩率 92.61%）+ `core.css` **57,769B=56.4KiB**（源 ui.css 61,069B，压缩率 94.60%）= 合计 **290,411B**（vs HEAD 单文件 290,368B，**+43B**=两个 asset 引用标签替换掉内联块的净差）。M1 三锚=壳≤48KiB / assets 总量≤400KiB / 单文件≤208KiB + **触发条款硬门**（单文件触及 200KiB 或 assets 总量触及 360KiB → 强制启动 M3 按视图拆分，不得再放宽锚值；`test_m3_split_trigger_watermark` 机器强制）。防回涨双锚=壳 39,339B / assets 总量 251,072B。
  - **正典预估被实测证伪（估算偏低第四次判例）**：§二原估「壳 ~15-20KB / core.js 压缩后 ~110KB」——实测壳 38.4KiB、core.js 188.8KiB（沿 E1-E3 偏低 5 倍 / F72 偏低 ~1 倍 / R4 #books 偏低 3 倍之后）；已回写正典 §二 ※勘正与 §六/§八锚值。
  - **测试锚改造**：`test_build_ui.py` 15→25 用例（三锚+触发条款+防回涨双锚+/assets 静态面五用例：200 逐字节一致、Content-Type、`../` 穿越 400、后缀白名单 svg 404、ETag 304 往返、壳→assets 冒烟；+ 打包契约一条：package-data 必须递归 glob）→ 复核修正轮后 **40 用例**（+13 零外联参数化 + 1 反向 + 1 嵌套目录回归锚）；`test_studio_ui.py` 引入 `_source()/_js()/_css()` 分文件读取 + 合并视图助手（`_shell_js`/`_js_css`/`_shell_css`/`_shell_js_css`），零外联门升级为**壳+assets 全扫**且新增「所有 `<script src>`/`<link href>` 必须是 `assets/` 相对路径」（防被改成 CDN，与构建期 `render()` 内 `_TAG_REF_RE` 断言双保险）；`test_studio.py`/`test_studio_ui_wiring.py` 断言域同步扩到壳+assets。
  - **打包**：`pyproject.toml` package-data 增 `studio/assets/*`（**探针实测**：该 glob 只收一层，M3 的 `assets/views/*.js` 嵌套层会漏装；已改 `studio/assets/**` 并实测嵌套文件随 wheel 发布）。wheel 实物核验（`pip wheel` + 解包）：`musespiral/studio/ui.html` 39,339B、`assets/core.css` 57,769B、`assets/core.js` 193,303B 三件齐；临时 venv 装 wheel 后 `GET /`、`/assets/core.css`、`/assets/core.js` 全 200，`/assets/../ui.html` 400。
  - **零外联**：壳+core.js+core.css 全扫 `http://|https://` 0 命中；壳内引用恰为 `["assets/core.css", "assets/core.js"]` 两条。
  - **复核修正轮（2026-11-18，五项，均为「门本身的缺陷」而非功能缺陷——产物字节零变化，修复前后 sha256 完全一致）**：
    - ① **体积四门嵌套失明（high）**：`_assets_files()` 用 `iterdir()` 只枚举 assets/ 顶层。注入 `assets/views/big.js`(1MiB) 实测：枚举仍只回 2 个顶层文件、计得 2,048B（真实全树 1,050,624B），**400KiB 总量 / 208KiB 单文件 / 200KiB 与 360KiB 触发条款四门全部 PASS 漏报**——而 M3 的计划形态恰是 `assets/views/*.js`，门在最需要它的那一刻失明。改 `rglob("*")` 递归 + 回归锚 `test_assets_budget_gates_cover_nested_dirs`（探针复测：四门转 FAIL，正确拦住）。
    - ② **零外联「双门」实为单一子集（medium）**：构建期 `_TAG_REF_RE` 与产物面正则都只认「双引号 + 小写属性名」。13 样本对拍：修正前 **7 种违规形态漏过**（单引号 https / 无引号 https / 大写 SRC / 单引号绝对路径 / 无引号相对 / 无引号协议相对 / data:）——其中 2 种连产物面的 `https?://` 回退也抓不到。两处现共用同一 `_tag_refs` 口径（标签级扫描 + 属性级提取，引号三态双/单/无 + 属性名大小写全覆盖，同标签多 src 全取），新增 13 参数化用例 `test_zero_external_gate_rejects_all_ref_forms` + 反向 `test_zero_external_gate_accepts_the_real_shell`；复测 **13/13 双门全红，漏报 0**。
    - ③ **触发条款余量与「无体积焦虑」自相矛盾（medium）**：正典 §七 原写「M1 完成后门约束即解除——D1-D8 可直接落地无体积焦虑」，但实测 core.js 193,303B 距 200KiB 触发水位**仅余 11,497B**，而 D1-D8 历史估算区间正是 8-15KB——落上半段即触红强制 M3。已改为三维预算表（壳 80.0% 已用/余 9,813B；core.js **94.4%**/余 11,497B；assets 总量 68.1%/余 117,568B）+ 明确行动序，并把「无体积焦虑」重述为「不必再做扩门实证+用户追认，但仍须按三维核算」。
    - ④ **验收 #5 的 e2e 归属记错（medium）**：正典称「八视图可达+⌘K 开关+jobs 下拉+toast 容器；e2e 10/10」，但套件实测只走 publish/sources/material/compose/insight/settings **六条** hash（`grep -n books tests/e2e/` 零命中），命令面板**零覆盖**（`grep -n cp-input tests/e2e/` 零命中）。功能面当时确无缺口（独立 playwright 探针八视图全可见、⌘K 开/Esc 关、0 pageerror），但结论归属错了。已补真覆盖 `test_eight_views_reachable_smoke`（八视图逐 hash=section 可见+导航高亮+可见视图数恒 1，+ #article 深链，+ ⌘K 开/Esc 关/输入框聚焦，+ 零 pageerror），并做**红绿对拍**（禁用 `server.py` 的 `/assets/` 路由 → 该用例实测 red，恢复后 green），正典 §八 #5 改为分「套件覆盖 / 手工探针补验」两层如实记。
    - ⑤ **分域读取悄悄窄化了否向断言（medium）**：M1 把 `test_studio_ui.py` 的断言域拆成 `_source()/_js()/_css()`，其中 **32 条 `"X" not in src` 从「全产物」窄化成单一产物**（如 `'已停止跟踪'` 只读 `_js()`、`'.nav-tab'` 只读 `_shell_css()`）——退役文案/旧类名若以字符串形态回流到未被读的产物即不再被抓到；另发现旧 `"<link" not in src` 断言随改名被删。修法：**正向断言保持分域（更精确）、否向断言一律回到 `_all()` 全产物并集**（=单文件时代的等价语料），`"<link"` 由「壳内 link 标签数恒为 1」承接。核验：HEAD 37 条否向断言 → 现「`not in src` 3 条 + `not in all_src` 32 条」，**收窄残留 0**；32 条的字面量在当前并集语料里出现 0 次（即当前全部真成立，不是靠窄域装绿）。抽查 3 条正向断言确认为「改读点非放宽」（`renderFunnel` 函数体在 core.js；`/api` 字面量集合 js 域 == 全产物域，差集双空；token 逐值等式不变）。
  - **复核修正轮后的实测**：全量 **2242 passed / 1 skipped**（skip 同前）；`test_build_ui.py` 25→40 用例；e2e 10→11 用例（11 passed）；构建双跑 sha256 与修正前**逐字节相同**（修复只动门，不动产物）。

- 差距分析正典：`docs/项目方案/musespiral-差距分析与第十三期展望-2026-11-14.md`（四镜头 26 项矩阵/不做清单七项/待裁决六项）+ `musespiral-定稿生产线设计-2026-11-14.md`（十三期单期正典）

### Fixed

- **许可证合规——移除 ebooklib AGPL 依赖 + 许可证机器门 + 补 LICENSE**（2026-11-21，商业开源阻塞项：ebooklib AGPL-3.0-or-later 第 13 条网络条款要求任何网络服务开源全部源码，堵死 SaaS 化/闭源商业版/私有部署销售三变现路；EPUB 改纯标准库解析（zipfile 读 container.xml→OPF manifest+spine→ElementTree→script/style 整块剥离→章节标题落 ##，约 130 行），真实样本对比 CORE-The-Economy 43MB：ebooklib 154 章/2,012,013 字符/数秒 vs 标准库 **155 章/2,070,977 字符/0.1 秒**；依赖声明 [pdfplumber, docx, ebooklib, bs4]→[pdfplumber, docx]，测试夹具 real_epub 改 zipfile 手工构造（测试依赖同样不留 AGPL）；新增 tests/test_license_compliance.py 5 测试——扫全部 70+ 依赖元数据 AGPL/GPL 红灯（LGPL 允许）+ ebooklib 具名回归锚+三条反向验证；补 LICENSE（MIT）+pyproject license 字段；2870 passed，可自由选择任何许可证商业开源）
- **M3 跨视图函数错位——复核修 2 medium + 专项 36 处全清，no-op 占位符归零**（2026-11-20 两批；复核批：独立复核员交叉比对「函数定义块 vs 消费点视图」发现系统性缺陷——部分函数随定义搬走而消费点在另一视图，直入该视图捕获到 core.js 的 no-op 占位符静默失效；已修 2 处 medium（mediaVerify 真身在 @view:sources 消费点在 settings——设置页「验证」按钮点击无反应；matIngest 真身在 @view:material 消费点在 sources——源中枢「重新采集/全部采集」直入无效）+5 处 low 备案；专项批：检测器 scripts/audit_cross_view_deps.py 从 ui.js 源解析找出 **36 处**（远超台账已知 5 处，其中 29 个带 no-op 占位符必静默失效），utils 9 个移回 core、view-owned 27 个补真实现或调用守卫——复跑跨视图 DepItem=0、占位符 12→0，整个 no-op 占位符机制消除；两道机器门上线（跨视图错位门+契约锁对拍门——前端 CONTRACT_PATHS 每条必须被后端路由表接住，防「前端永远调 404」被判绿）；台账 A 类 5 项+D-1 全部闭环；2718 passed / 1 skipped（+6））
- **article-writer 标题与分段——真素材全链暴露的两处可读性缺陷**（2026-11-20；①标题是硬截半句：降级路径直接用 range.label（key-segment 从正文前 32 字截的摘要）当标题→「## 1. 大家好,我们从第一页开始,屏幕上最显眼的是这篇论」——加 `_heading_from_text()` 按句读断，判据用「label 是否正文前缀」而非长度（实测 label 截 32 字既没顶 40 上限也无省略号，长度判据失效，而截断产物必然是正文开头子串）；②长段不分段：正文 `''.join()` 把整段转写拼成 300+ 字巨块→用 \n\n 连接 segment（segment 本身就是一句话/一个意群的边界，最忠实原音）；真素材验证标题「## 5. 重点请关注动词making」等、每句独立成段；21 个 PL-6 测试仍绿）
- **transcribe 两处真机修复**（2026-11-20；①PyAV 19 兼容断裂：faster-whisper 1.2.1 decode_audio 调 `av.open(..., metadata_errors='ignore')`，PyAV 19.0.2 不接受该关键字 TypeError，降 faster-whisper 旧版同样报错→ffmpeg 已抽出 16kHz mono PCM 后直接 numpy 读成 float32 传 `model.transcribe(audio)`（原生支持 ndarray），绕开 av 解码还省一次重复解码（真素材 lecture.mp4 513.3s→214 段/152s 完成 3.4× 实时，avg_logprob -0.12~-0.07 低置信 0/214）；②模型探测覆盖实际下载仓库：`WhisperModel('large-v3-turbo')` 按插件指引预下载 1.5GB 落盘仍报「模型未就位」——探测只查 Systran/faster-whisper-<ref>，实际下载 mobiuslabsgmbh/faster-whisper-large-v3-turbo→`_WEIGHT_REPOS` 覆盖三家（Systran 官方/mobiuslabsgmbh turbo/deepdml ct2）逐个探测命中即就位，零网络不变（真素材 513s→147s 完成 3.5× 实时，229 段 zh，avg_logprob -0.07~-0.13 低置信 0 段））
- **G-T2×G-T4 集成修复批（5 项缺陷闭环）**（2026-11-19，来源=集成接线轮探针复现；基线 2397 绿+1 skip → **2405 绿+1 skip（+8：`tests/test_compose_outline.py` 5 例 + `tests/test_compose_rolling_summary.py` 3 例）**；红绿对拍=7 个新用例对修复前代码全红、修复后全绿）：
  - **【高】大纲模式采纳合并全部展开轮次**：`adopt` 按 `outline.json` 是否存在 expanded 节分叉——大纲会话按轮序合并**全部轮次**（每节展开=一轮增量节内容，正典 §三流程终点是「出全文」；旧实现只取末轮 → 三节全展开全 keep 后正稿只剩末节，探针实测 SEC1/SEC2 丢失）；任一轮整轮未裁决 → 可读拒绝（块级人工红线不变）。普通 compose 会话「末轮整稿重写」语义不变。契约 §3.12 增「采纳合并语义」条。
  - **【中】会话元数据写路径串行化**：新增 `compose_service._serialized` 装饰器（per-slug RLock，读-改-写全程持锁——含 AI 调用在内），施于 generate/adopt/expand/大纲写/素材池写/摘要刷新与手改全部写路径——session.json 整份覆写单文件真值的「丢失更新」类缺陷闭环：修复前探针实测①adopt 后台摘要线程覆盖飞行中的用户手改②generate 与刷新并发丢摘要/丢轮次。原 `_ROLLING_LOCKS` 并入（锁移入 refresh 内部，语义不变）。
  - **【中】prompt 插槽单遍填充（`_fill_slots`）**：模板一遍扫描填充，值内残留的 `{{token}}` 保持字面、不再被后续插槽二次消费——摘要/方向是可含花括号的自由文本面（旧逐键 replace 判例：手改摘要「见 {{draft}} 与 {{decisions}}」被替换成「见 （空——首轮创作） 与 （无——…）」；大纲 direction 写 {{prior}} 同律）。build_prompt/outline_generate/expand_section 三处组装点统一。
  - **【中】prompts.d 覆盖键接线**：`compose_outline` / `compose_expand` 两键实际生效（此前 compose_service.py 注释承诺覆盖级联、实现却用硬编码模板，探针 OUTLINE override applied=False）——outline_generate/expand_section 经 load_override 消费，缺文件回退内置。
  - **【中】大纲行标记剥离精化**：新 `_OUTLINE_MARKER_RE` 只剥列表记号（`-`/`*`/`•` 或「数字+[.、)] 且不紧跟数字」，容忍一层嵌套）——旧 `lstrip("-*0123456789.、 ")` 整字符集剥离会把数字开头标题吃掉（判例：「3 条铁律」→「条铁律」、「2026 年展望」→「年展望」、「1.5 倍增长的陷阱」→「倍增长的陷阱」；中文序号「一、引言」历来不受影响故测试未暴露）。
  - **复核**：G-T2×G-T4 全链真机冒烟（真实 Studio 服务+真实 chat 客户端→本地 SSE 桩）11/11 复绿，S9 `merged=6` 证实三轮块并入正稿；契约文档 §3.12 增「采纳合并语义/覆盖级联」两条、§3.13 增「并发面」条并升级「prompt 注入」条（单遍填充）。
- **R0.5 书源导入实弹修复（X1-X4，真实样本驱动）**（2026-11-18，正典=《musespiral-书源功能架构设计与分期规划-2026-11-18.md》R0.5 节；背景=R0 合成 JSON 只证 happy path 的教训——aoaostar `sources/` 实弹扫描 19 包 9060 源，309 条缺 url 的「脏源」实为**非书源类型包**（主题/TTS/净化/排版混放），且主流包 7-20MB 超 2MB 门；基线 2242 绿+1 skip → **2261 绿+1 skip**（+19=新增 `tests/test_booksource_real.py` 15 真样本用例 + fetch/importer/service/studio 四文件扩 4；skip 仍为 test_media_gen 既有降级用例）：
  - **X1 六类型识别+脏源跳过**：新建 `core/booksource/classifier.py`（L2 纯）——`classify_payload` 六类判定（bookSource/theme/tts/replace/layout/unknown，特征键表与真实包对齐：bookSourceUrl / themeName+accentColor / contentType 含 audio 或 id+url+name 三键齐 / pattern+replacement / ruleArticles+singleUrl）；`importer` 两级判定=①包类型先分类，非书源包不抛错返回 `{kind, message}` 类型化可读提示（「这是主题配置包…可在『阅读』APP 导入」，exit 0 不冷漠拒绝）②包内逐条校验，缺 bookSourceUrl 跳过进 `skipped:[{index, reason}]` 不再整批拒绝，仅「bookSource 类型且全部条目无效」才整体 raise；service/CLI/Studio 三面透传 kind/skipped。
  - **X2 大包拉取 2MB→64MB+流式落盘**：`infra/booksource_fetch`——上限 2MB→64MB（主流包 7-20MB 实测），`resp.read(CHUNK)` 64KB 流式循环**边读边写临时文件**（不再整包进内存），超限截断拒收照旧；https 强制/30s 超时/#requestWithoutUA 语义不变。
  - **X3 dupUrls 计数+apply 去重透明**：`import_preview().counts.dupUrls`=包内同 URL 重复条数；`import_apply` 返回增 `stored`（去重后实际落库数，同 URL 保留最后一条）/`deduped_from`（落库前选择条数）——消除「预览 3906 落库 2583」预期落差。
  - **X4 CLI 文件入口+过滤三轴**：`musespiral booksource import` 增 `--file PATH|-`（20MB 级大包只能走文件；`-` 读 stdin；gb18030 回退解码）+ `--filter KW`（名称/URL 包含）/`--group KW`（分组包含）/`--status new|update|latest` 三轴过滤防大包刷屏，过滤态 apply 只落匹配条目。
  - **真样本夹具**：`tests/fixtures/booksource_samples/` 六包——71e56d4f（22 源干净）/3bb7b751 脏子集（前 50+index 25 插 {}）/39c60133（主题）/856adf0e 前 5（TTS）/3f067eb2（净化）/9955b83c（排版），一次性从 gitignored 克隆仓 `repository/musespiral/legado-aoaostar/sources` 拷贝/构造（源仓不入库；六夹具与源仓逐包 `==` 对拍验证）。**tests/ 外全链实测**（隔离 MUSESPIRAL_HOME 驱动已装 CLI）：22 源 --file→apply→list 22 / 脏子集 50 成功+skipped 1+dupUrls 与数据真值一致 / 主题·TTS 可读提示零落库 / 三轴过滤输出全对；Studio 冒烟 make_server 真机 POST /api/booksource/import（confirm 闸门）真实 22 源文本→预览含 kind/skipped/counts.dupUrls 且 import_apply stored=22。
- **P0 修复：发布链正文图零上传**（真机②首跑曝出）：解析器按设计**不产 image 块**（行内图嵌段落文本，`parser._BlockCollector.image`），而 publish_flow 按 `blocks type=="image"` 找图恒为空 → 任何带图文章真发布零上传、本地 src 残留被微信剥掉（草稿无图）。修复=publish_flow 改从渲染 HTML 收集 `<img src>`（与 render_checks 同源正则，去重保序、mmbiz 前缀跳过）；旧测试喂合成 image 块掩住断裂、另一测试把 bug 锁成「预期语义」——两测试改为真实解析形态+mmbiz 跳过用例。**修复后真跑验证：新草稿正文 1 张 mmbiz 真图、零本地残留**。判例：合成构造的测试必须与真实解析形态对齐，真机首跑是唯一照妖镜
- 3-2 趋势截断热修：`_stats_payload` 透传 recent_n=120（renderTrend 逐事件计数，默认 10 截断致单平台 >10 条少柱）

## [0.4.0] - 2026-11-13
- **F25 多提供商 AI 路由**：ai.json v2 档案制（default/profiles/routing，v1 向后兼容）+ `ai.chat()` 统一入口收敛四消费方（adapt/digest/factcheck/annotate_rewrite 不再各自拼 URL）+ `ai config --profile` / `ai use` / `ai list` / `ai route` 四 CLI + /api/health 补 default/profiles + 本地 Ollama 空 key 支持（configured=base_url+model）——552 测试绿

- 验收修复批：Studio e2e 首次真跑全绿（修复轮九压缩引入的 `QA=document.querySelectorAll` 裸调用 Illegal invocation，改 `.bind(document)`）、poster 输出存在即拒绝覆盖（与 adapt/pack/cards 同纪律）、cards 文章路径导语代码块/h3 与变体首段余文不再静默丢失、poster 光栅 `_offline_route` 拦截外域请求（不触网红线执法）


第十期视觉多形态（正典：`docs/项目方案/musespiral-公众号图文自动化设计.md` §十八——模板/光栅分层：模板层纯本地全测，光栅层 lazy Playwright 复用 `uploader_browser.session` 的 BrowserNotInstalled 模式，未装浏览器时 `--html-only` 出 HTML 并给安装提示）：

- **F22 小红书图文卡**：新包 `musespiral/cards/`（templates 三型卡纯内联 CSS 吃 themes 色板 / compose 切卡 / raster 逐卡截图）+ `musespiral cards` 命令——切卡规则细则：变体路径（adapt xhs 产物）空行分段、首段钩子句做封面副标、每 1-2 段一卡（>120 字超长段独占）；文章路径 h2 切节、节标题即卡标题、>6 节反复合并相邻短节；共用卡数 3-10（<3 补足、>10 合并尾部）、标签 >6 截前 6；卡规格 3:4（1242×1656）默认 / 4:5 可选；pack --platform xhs 探测 `.cards/` 整组 PNG 入物料包 images-cards/
- **F23 长图**：`musespiral/poster.py` + `musespiral poster` 命令——1080 固定宽单列（头部大标题区 + 复用 Renderer 块渲染管线字号上调 ×1.2 + 文末标识区）；LaTeX/Mermaid 源码等宽呈现（零外部资源红线：不引 CDN，真公式排版列远期）；full_page 流式高度截图
- **F24 集成最小面**：cli.py 注册 cards/poster（--help 快照基线只增不删）；README 命令速览/功能概览补两行；版本收口 0.4.0；Studio 卡组/长图预览列第十一期（ui.html 46KB 零余量）
- 复核修复批：切卡内容保真三处——文章路径首 h2 前导语区代码块并入导语卡（原静默丢弃）、h3+ 小节标题文本并入所在节正文（原整块跳过）、变体路径首段钩子句余文并入内容卡流（原全篇丢弃）；poster 光栅层挂 offline 路由执法「光栅不触网」红线（外域 http(s) 请求一律中止，外域图片截图时不发起网络请求）

## [0.3.0] - 2026-11-13
- 复核修复批：SSRF 白名单加 `allow_redirects=False`+重定向目标复检（302 绕过实测拦截）、fetch slug O_EXCL 原子创建（并发同名不覆盖）、/api/health 逐数据源降级（损坏配置报「不可读」不再整体 500）


第九期运维可见性（正典：`docs/项目方案/musespiral-公众号图文自动化设计.md` §十七——读侧可见性而非执行权，配置写入表单/进程运维不进 Web）：

- **F20 环境健康面板**：`GET /api/health`（只读零新安全面；布尔与名称 only——凭证只报数量、AI 只报模型名、图床只报主机名，secret 值/凭证形态文本不进响应，泄漏哨兵测试守护）+ Studio 仪表盘顶部「环境健康」卡片（✅/⚠️ 分支；未就绪项旁只读 CLI 修复命令 `musespiral config set …` / `musespiral ai config …` / `musespiral imagehost config …` / `musespiral upload login …`）
- **F21 Studio 抓取入口**：队列页顶部 URL 输入框 +「从 URL 抓取」按钮 → `POST /api/action/fetch {url, confirm:true}` 建 kind="fetch" job（`store.KINDS` 预授权追加一词），job 内调 `sources.url_fetch.fetch_article` 在线路径，产物 `root/<slug>.md`（标题净化 `[\w\u4e00-\u9fff-]` 截断 40 字符、冲突 -2/-3 递增、全符号标题兜底 `fetch-<job_id>` 杜绝文件名穿越；status: draft 入队可见）；输入框下方固定低频提示（微信有频控；批量建议浏览器另存 HTML 走 CLI --html）
- **SSRF 域名白名单**：同一道门（`url_fetch.assert_article_url`——http(s) scheme / hostname 精确等于 `mp.weixin.qq.com` / 拒绝 userinfo）两处执法——Studio 提交期同步校验（400 不建 job）+ 在线抓取重定向逐跳（`allow_redirects=False`，3xx 手动跟随、目标不过门即拒且不发请求——防 30x 把请求导向内网/回环；Studio 是服务端发请求方，白名单把任意域的内网/本机探测面收窄到微信文章域）

### 运维收尾批（2026-11-13）

- 新增 `scripts/setup.sh`：一键环境（venv/依赖/自检，`--with-browser` 可选；bash 3.2 兼容）
- 新增 `deploy/com.wagic.musespiral-studio.plist.example`：Studio 常驻 launchd 模板（`--no-open` 场景）
- `musespiral studio` 新增 `--no-open`（常驻不弹浏览器；快照基线同步）
- README 新增「运维」节：状态目录清单/备份命令（cookies 排除策略）/故障排查表/常驻说明
- 仓库《AI工作流运维手册》登记本线章节（§九）与速览行

## [0.2.0] - 2026-11-13

第八期架构重构轮（正典：`docs/项目方案/musespiral-架构重构设计-2026-11-12.md`，R1-R9 四轮；行为保持红线=331 测试基线语义零变更，四轮各自独立提交点、可单轮 revert；收口时 481 测试绿）：

- **轮次一（R1+R2+R8）**：CLI 模块化——`cli.py` 拆 `commands/` 八命令文件、`--help` 输出快照锚定逐行对拍；Studio 拆分——`studio/` 包五文件（`make_server` 签名不变，ui.html 仅注释分区零功能变更）；产品化文档（README 五分钟上手/命令速览/架构简图/安全模型、本 CHANGELOG）。350 测试绿。
- **轮次二（R3+R4）**：Article 状态机与产物回链（`core/article.py`：draft/reviewed/published/archived 可缺省、adapt/pack 产物入 flags 回链队列卡片）；任务层 `core/jobs/`（jobs.jsonl 单写者追加、phase 进度、JobFailure 部分产物入库、失败重发）+ Studio `/api/jobs*` 任务面板与右上角标、`musespiral status` 命令、动作改走异步 job。421 测试绿。
- **轮次三（R5+R6+R7）**：图床抽象 `core/images/`（github/local/wechat 三 provider + `musespiral imagehost list|config`）；输入源抽象 `core/sources/`（markdown_dir/sqlite 迁入 + `url_fetch` 微信文章匿名抓取 → `musespiral fetch`，source_url 入 frontmatter）；Studio 编辑环节最小版（正文保存留 `.md.bak`、行级批注 sidecar `<article>.annotations.json`、按批注 AI 修改只产 `.annotated.md` 预览绝不覆盖原文）。478 测试绿。
- **轮次四（R9+版本门，收口）**：测试收口（E2E `pytest -m e2e` 需 `pip install ".[browser]"`、性能基线，R9 组交付）；产品收口——Studio 操作面板增「四平台一键生成变体」batch_adapt 入口（轮次二遗留 low#4：确认弹层 → job → 复用任务面板轮询/重发；ui.html 44KB 预算仅余 9B，先合并重复字面量回收 268B 后上限提至 46KB 并注明取舍）；README 命令速览补 status/jobs/fetch/imagehost 四命令对拍 `--help`；版本门 0.2.0（pyproject 与 `__version__` 同步，`/api/meta` version 契约锚定）。

## [0.1.0] - 2026-11-11 ~ 2026-11-12

一期至七期功能均在 0.1.0 版本内落地（版本号未随期次递增）。

### 七期 — 发布执行层与数据闭环（2026-11-12）

- **F16** 浏览器上传器骨架 `uploader_browser/`：Playwright lazy import（browser extra）、cookie 存 `~/.musespiral/cookies/`、选择器外置 `selectors/*.yaml`（channels/douyin/kuaishou/xhs）、`musespiral upload login|publish`（`--dry-run` 不起浏览器）；红线=发布按钮代码永不点击（AST 结构测试守护）。
- **F17** 发布数据回填 `analytics.py`：`stats --sync` 按官方单日窗口契约拉取阅读/分享数，jsonl 行内回填（字节级保留损坏行）；`getarticletotal` 官方已标注停维护，真机迁移目标待裁决。
- **F18** `theme learn`：从公众号文章 HTML（URL 或 `--html` 离线文件）频次归一学习配色/字号生成 `extends: default` 主题；样式值经正则白名单防注入。
- **F19** Studio 收尾批：错误脱敏升级（root 外路径打码）、`/api/meta` 端点、`scripts/musespiral_studio_screenshot.sh` 三视图截图冒烟。
- 收口：331 测试绿，三冒烟实测过。

### 六期 — Studio 本地工作台（2026-11-12）

- 三视图单文件前端（`studio/ui.html`，vanilla JS 零 CDN）+ stdlib HTTP 后端：队列/详情/仪表盘。
- API 契约（§15.2）：`/api/articles`、`/api/article[/html|/review]`、`/api/platforms`、`/api/stats`、`POST /api/action/adapt|pack|publish`。
- 安全门（§15.3）：仅绑 127.0.0.1、路径穿越防护、动作白名单 + `confirm:true` 纪律、错误脱敏、无 submit 接口。
- 开箱演示 fixture `tests/fixtures/studio_demo/`；落地时 273 测试绿，遗留 2 low 留 F19 承接。

### 五期 — 多平台发布层（2026-11-11 设计，2026-11-12 落地）

- **F12** 平台适配器框架 `platforms/`（base/profiles/registry/wechat）：公众号改造为首个 official_api 适配器，行为不变（改造线 207 测试绿）。
- **F13** 发布记录多平台化：publish_log 增 `platform` 字段（旧日志读作 mp），stats 按平台分组。
- **F14** 一稿多态 `musespiral adapt`：xhs/channels/douyin/zhihu 四平台文字变体（AI + 无 AI 降级，仅产出本地文件）。
- **F15** 物料包 `musespiral pack`：manual_pack 四件套（README/payload/checks/cover，含平台限制校验）。
- 遗留批修复：adapt 本地校验与文案对齐、stats 分组 recent 展示、公众号编排统一 `publish_flow`、pack 描述行取材、registry 补全四 manual_pack 平台。
- 收口：三~五期合计 217 测试绿。

### 四期 — 质量门 v2（2026-11-11 定稿，2026-11-12 落地）

- **F7** 审核材料修复（P0）：正文图片缺失 FAIL、preview 真图可见（静态路由）、LaTeX/Mermaid 检测 WARN。
- **F8** 对照审阅 `musespiral review`：原笔记↔文章双栏 diff 高亮单文件 HTML（纯本地）。
- **F9** AI 事实自检 `musespiral ai check-facts`：增量事实清单，AI 只标记不否决。
- **F10** 备选摘要 `musespiral digest`：三候选 + `--apply` 写回。
- **F11** 三期遗留 5 条 low：linkfoot 降级 WARN、habits 去重、data: 协议 WARN、WITHOUT ROWID 主键、`--from-db` 正文兜底。
- 遗留批（2026-11-12）：srcdoc 转义截断、`%00` 路径、货币与行内代码误报、publish 坏主题堆栈、digest 提示语、复合主键多行。

### 三期 — 数据闭环与主题引擎（2026-11-11）

- **F1** 发布数据闭环：publish/submit 落 `~/.musespiral/publish_log.jsonl` + `musespiral stats` 汇总（修「常量定义未写入」缺口）。
- **F2** 主题引擎：`extends` 继承深合并 + 用户主题目录 `~/.musespiral/themes/` + `theme new` 骨架 + 内置主题增至 5 套（+ember/mint）。
- **F3** 渲染级自动验收 `check --render`：外链残留/图片外域/封面比例/标签白名单。
- **F4** 外链脚注增强：微信内链豁免（mp.weixin.qq.com 可点）+ `linkfoot` 开关。
- **F5** 风格飞轮 v1：`ai learn`（底稿↔终稿 diff→habits.json）+ rewrite 提示词注入。
- **F6** SQLite/FTS5 笔记源：`notes list --db`（通用表/列映射，兼容 FavVault）。
- 测试体系从 0 建到全套（含存量化冻的 parser 图片崩溃 bug）。

### 二期（2026-11-11）

- `submit` 命令：freepublish 发表 + 状态轮询。
- 知识库直连：`notes list` 扫描本地 Markdown、`notes draft` 生成待审核文章。
- AI 辅助改写：`ai config` + `rewrite`（OpenAI 兼容接口，仅产出本地文件）。
- 暗黑模式：`--dark` 或 frontmatter `dark: true`，三套主题均含暗色配色。
- 风格学习/SQLite 直连/更多主题当时列远期 → 三期 F5/F6/F2 落地；`theme learn` → 七期 F18 落地。

### 一期 — MVP（2026-11-11）

- Markdown + frontmatter 解析；3 个内置主题（lapis/default/phycat）；Pygments 代码高亮；微信兼容 HTML 渲染（内联 CSS）。
- `generate` / `preview` / `check` / `publish` 四命令。
- Token 管理（stable_token + 缓存）；图片上传（正文图 uploadimg + 封面 add_material）。

---

一~二期首次提交 `242b2876`（2026-11-11）；三~五期合入 `49fba02f`、六~七期合入 `feffa24c`（均 2026-11-12）。
