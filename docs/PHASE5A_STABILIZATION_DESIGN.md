# musespiral Phase 5A：工程止血与核心闭环收口详细设计

> **文档路径**：`docs/PHASE5A_STABILIZATION_DESIGN.md`  
> **上位台账**：`docs/PROJECT_HEALTH_AND_NEXT_ROADMAP.md`（覆盖 `ENG-01`、`DEF-01`、`DEF-02`、`DEF-03`、`DEF-05`）  
> **代码基线**：`master @ 145a1e81f`（契约 `GET=97 / POST=168 / KINDS=42 / TASKS=51 / MCP=24`）  
> **设计原则**：**零新增 HTTP 路由、零新增 JOB KIND、零破坏既有契约、`core.js` 保持 `+0 B` 冻结、`dist/app.js` gzip `<= 11,878 B`、所有新增源码文件严格 `<= 400` 行**。  
> **设计日期**：2026-12-17

## 一、目标与契约预算

Phase 5A 的核心目标是把 Wave 1–4 落地后遗留的“工程破窗”和“最后 5% 闭环断点”彻底清零，为后续 Phase 5B（创作者体验跃迁）提供 **全仓 `pytest tests/` 0 failed** 的可信底座。

| 维度 | 基线值（`145a1e81f`） | Phase 5A 目标值 | 增量 |
| :--- | :--- | :--- | :--- |
| `CONTRACT_GET_EXACT` | `97` | `97` | **`+0`** |
| `CONTRACT_POST_EXACT` | `168` | `168` | **`+0`** |
| `KINDS` | `42` | `42` | **`+0`** |
| `TASKS` | `51` | `51` | **`+0`** |
| `MCP_TOOLS` | `24` | `24` | **`+0`** |
| `assets/core.js` | `90,964 B` | `90,964 B` | **`+0 B`（冻结）** |
| `dist/app.js` gzip | `11,754 B` | `<= 11,878 B` | 懒加载块，首屏 **`+0 B`** |
| 全仓 `pytest tests/`（不含外部网络） | `375 failed, 16 errors` | **`0 failed, 0 errors`** | 清零破窗 |

## 二、切片一（S1）：全仓测试清零与退役旧壳历史测试归档（`ENG-01`）

### 2.1 问题根因与分层盘点
Wave 4 物理退役了 10 个纯 TS 视图的旧壳源码与 32 个 `assets/views/` 产物后，全仓 `pytest tests/` 出现 `375 failed, 16 errors`，可分为三类：
1. **A 类（已退役旧壳静态断言测试，占 ~90%）**：直接读取已删除的 `musespiral/studio/assets/views/{books,compose,insight,material*,plugins,plugin-run,prompts*,publish,reader,sources}.js` 或对旧 DOM 跑静态字符串断言的文件，已核实包含：
   - `tests/test_studio_ui.py`
   - `tests/test_media_prompt_ui_runtime.py`
   - `tests/test_booksource_import_modal.py`
   - `tests/test_compose_novel_ui.py`
   - `tests/test_plugins_ui.py`
   - `tests/test_quickstart_ui.py`
   - `tests/test_booksource_studio.py`（部分 UI 断言）
   - 以及其他针对已退役旧 DOM 的 Playwright e2e 历史文件。
2. **B 类（混合旧壳 + 仍有效行为断言测试）**：部分文件同时测后端 API 行为和旧壳 JS 字符串（如 `test_booksource_studio.py`、`test_a2_visual.py`、`test_writing_stats.py` 等）。
3. **C 类（非旧壳历史陈旧断言）**：与 Wave 4 无关、因前期字段演进导致的少量陈旧测试（如 E2E 报告点名的 `test_ai.py` 请求体新字段、`test_studio_materials.py` 分页字段，以及收集期 16 个 `errors` 根因）。

### 2.2 精确处置策略（严禁暴力删有效后端测试）
1. **先跑全量失败分类脚本**：在本地有 socket 权限的环境执行 `python -m pytest tests/ --tb=no -q`，按文件聚合并逐一标记为 A / B / C 三类。
2. **A 类（纯退役旧壳断言）**：直接删除（Git 历史完整保留），绝不用 `@pytest.mark.skip` 堆积僵尸代码；其对应 UI 行为已由 `frontend/tests/` 52 个 Vitest 套件（670 用例）接管。
3. **B 类（混合文件）**：仅移除针对已退役 10 视图旧 JS/HTML 的静态字符串断言，**100% 保留后端 API、安全边界、以及 4 个现役混合视图（`article`/`book`/`design`/`settings`）的测试**。
4. **C 类（真实历史陈旧断言 & 16 errors）**：逐条查明根因（是测试过时还是生产代码真退化），真退化修生产代码，字段演进则对齐测试断言；16 个收集/fixture error 逐个清零。
5. **收口验收**：
   - 本机执行 `.venv312/bin/python -m pytest tests/ -q` 达到 **`0 failed, 0 errors`**。
   - 同步更新 `docs/HIGH_ROI_EVOLUTION_AUDIT.md` §三 债务状态为已清零。

## 三、切片二（S2）：僵尸任务防死锁锁定 + `#design`/`#reader` 体验去噪（`DEF-01`, `DEF-05`）

### 3.1 僵尸任务与视频并发 409 防死锁（`DEF-01`）
- **现状核实**：`musespiral/jobs/runner.py::JobRunner.startup()` 已实现孤儿恢复（将 `jobs.jsonl` 中遗留的 `running/queued` 行标记为 `failed`）。
- **设计检查与加固**：
  1. 核查 `musespiral/studio/actions.py::_runner()`、`musespiral/studio/server.py` 启动入口，确保**首次建池必调 `runner.startup()`** 且幂等，不存在绕过 `_runner()` 直接读 `JobStore()` 却未做启动恢复的分支。
  2. 新增端到端回归测试（`tests/test_video_html_stage.py`）：人工向 `jobs.jsonl` 写入一条进程崩溃残留的 `kind="video_render", status="running"` 僵尸记录 → 模拟 Studio 重启调用 `runner.startup()` → 验证僵尸行被转为 `failed` 且再次提交同文章 `POST /api/action/video_render` 返回 **200（不再永久卡 409）**。

### 3.2 `#design` 404 控制台去噪 & `#reader` 直访空态引导（`DEF-05`）
- **`#design` 无设计稿 404 去噪**：
  - 既有契约测试 `test_studio_visual.py` 锁定 `GET /api/visual/design?article=<rel>` 无 `design.json` 时返回 HTTP 404，**不得破坏默认语义**。
  - **零破坏方案**：在 `musespiral/studio/visual_actions.py`（或对应 GET handler）中，为 `GET /api/visual/design` 支持可选查询参数 `optional=1`：当 `optional=1` 且 `design.json` 不存在时返回 `200 {"ok": True, "exists": False, "design": None}`；默认不带 `optional` 时维持原有 404 契约不变。前端 `#design` 初始化探测改为带 `?optional=1`，彻底消除浏览器 Console 404 红字。
- **`#reader` 直访空态引导**：
  - 在 `frontend/src/views/reader/index.ts` 中，当用户直接访问 `#reader` 且无当前打开书目/素材上下文时，不再渲染空白容器，而是展示简洁的暖纸空态引导卡（「尚未选择阅读对象」+ 一键跳转 `#books` 书架与 `#sources` 订阅源按钮）。

## 四、切片三（S3）：Brand Kit 全链路收口（`DEF-02`）

### 4.1 后端：`media_gen_service.py::preview()` 默认 Brand Kit 锚点透传
- **现状问题**：`#design`、小红书 Deck（`xhs_deck_service.py`）、讲解视频 V2（`video_service.py`）均已贯通默认 Brand Kit，唯独生图链 `media_gen_service.py::preview()` 尚未读取默认 Brand Kit 的 `style_ref_material_ids` 与配色/氛围提示。
- **架构五问自检**：
  - **状态归谁**：Brand Kit 真值仍在 `~/.musespiral/brand_kits.json`，`media_gen_service.py` 只读不写。
  - **显式优先原则**：仅当满足以下全部条件时才自动套用默认 Brand Kit：① 用户已持久化 `brand_kits.json` 文件（无文件时零行为变化，保住全部历史生图测试）；② 调用方未显式传入 `reference_material_id` / `style_ref` 且未显式传 `use_brand_kit=False`。
  - **可选参数**：在 `preview(..., brand_kit_id: str | None = None, use_brand_kit: bool = True)` 中解析生效 Kit：
    - 若 Kit 配置了 `style_ref_material_ids` 且首项素材存在，自动作为默认风格参考图锚点透传（记录在预览 sidecar 的 `brand_kit_id` 字段便于溯源）；
    - 若调用方未显式传参考图且 Kit 仅有配色/主题，按需在 sidecar 记入 `brand_kit_id`，不强行篡改用户原始 prompt（遵循诚实可控原则）。
  - **防文件继续膨胀**：`media_gen_service.py` 已有 1,388 行，本次仅新增 ≤15 行薄调用，具体解析逻辑放至新建或既有轻量辅助函数（`brand_kit_service.resolve_media_gen_defaults(brand_kit_id=...)`），不恶化巨石文件。

### 4.2 前端：`#design` 品牌包完整 CRUD UI 与 `design_style_lock.ts` 瘦身
- **现状问题**：`frontend/src/views/design_style_lock.ts` 当前 **447 行**（略超 400 行建议线），且新建品牌包表单硬编码 `theme: 'lapis'`、缺少「设为默认」与「删除」操作。
- **模块化拆分方案**：
  1. 新建 `frontend/src/views/design_brand_kit.ts`（严格 `<= 220` 行，懒加载随 `#design` 块打包，不进首屏 `app.js`），承载全部品牌包管理 UI 与交互：
     - 品牌包下拉选择 + 当前默认徽章；
     - 「设为默认」按钮 → `POST /api/brand_kits {confirm: true, action: "set_default", id}`；
     - 「删除」按钮 → 走项目统一 `confirmGate` 弹窗 → `POST /api/brand_kits {confirm: true, action: "delete", id}`（最后一套时展示服务端可读中文 400 提示）；
     - 「＋ 新建品牌包」折叠表单：补齐 `theme` 下拉（与 `VIDEO_THEMES` / 风格主题对齐，不再写死 `lapis`）、四色板输入、水印输入、可选「保存并设为默认」勾选框。
  2. `frontend/src/views/design_style_lock.ts` 剥离品牌包表单后回落至 **`<= 340` 行**，仅保留样式锁自身逻辑并挂载 `design_brand_kit.ts`。
  3. 补充 Vitest 单测覆盖新建、设默认、删除确认与错误提示闭环。

## 五、切片四（S4）：Story Bible Phase 3 失败单卡一键定向重试（`DEF-03`）

### 5.1 后端：零新路由复用既有缓存过滤
- **现状核实**：`musespiral/services/fiction/bible_synthesize.py:110` 在增量缓存判断中已具备 `and data.get("synth_status") != "failed"`，天然只重跑失败卡、跳过全部成功卡。
- **最小改动方案（0 新路由、0 新 KIND）**：
  1. 在 `musespiral/services/fiction/bible_service.py::run_bible()` 中支持 `payload.get("retry_failed_cards")`（布尔值，默认 `False`）：
     - 当 `retry_failed_cards=True` 时，**直接跳过 Phase 1 与 Phase 2**（校验 `ledger/` 与 `resolution` 已存在，否则报可读中文错），直接进入 `bible_synthesize.run_phase3(..., incremental=True)` 仅重跑 `synth_status == "failed"` 的卡片，随后重跑 Phase 4 核验更新 `scorecard.json` 与 `manifest.json`。
  2. 在 `musespiral/studio/deconstruct_actions.py` 的 `_BIBLE_RUN_KEYS` 白名单中追加 `"retry_failed_cards"`，复用既有 `POST /api/deconstruct/run` 入口（零新路由）。
  3. 同步更新 `bible_service.py` 统计输出 `retried_failed_cards` 计数，便于前端 toast 明确告知“重试 2 张失败卡，成功 2 / 仍失败 0”。

### 5.2 前端：`#book` 拆书面板失败卡定向重试入口
- 在 `frontend/src/views/deconstruct_panel.ts`（或其状态摘要渲染块）中：
  - 当 Story Bible `scorecard.failed_cards_count > 0` 时，在摘要条旁渲染显眼的按钮 **`🔁 重试失败卡（N）`**；
  - 点击后调用既有 `POST /api/deconstruct/run`（带 `confirm: true, mode: "story_bible", incremental: true, retry_failed_cards: true`），轮询 job 完成后自动刷新六栏视图与 scorecard。
- 补充单测（`tests/test_story_bible_incremental.py`）：构造 3 张实体卡（2 张成功 + 1 张 `synth_status="failed"`），调用 `run_bible(..., payload={"retry_failed_cards": True})` 断言：**Phase 1/2 零调用、2 张成功卡 0 次 LLM 调用、仅 1 张失败卡触发 LLM 重试并转绿**。

## 六、实施顺序与准出硬门禁

### 推荐串行切片顺序
1. **Step 1（S1）**：先清零全仓 `pytest tests/` 破窗，建立绝对干净的回归基线；
2. **Step 2（S2）**：补齐僵尸任务防永久 409 测试 + `#design` `?optional=1` 去噪 + `#reader` 空态引导；
3. **Step 3（S3）**：Brand Kit 贯通 `media_gen_service.py::preview()` + 拆分 `design_brand_kit.ts` 补齐完整 CRUD UI；
4. **Step 4（S4）**：Story Bible Phase 3 `retry_failed_cards` 后端透传 + `#book` 一键重试按钮；
5. **Step 5（验收与回填）**：跑通全量门禁，将结果回填至 `docs/PROJECT_HEALTH_AND_NEXT_ROADMAP.md` §六，待本地实测确认后再统一提交。

### 每切片准出硬门禁
- `npx tsc --noEmit`：**0 errors**；`npx vitest run`：100% 通过；`npm run build` 后 `dist/app.js` gzip **`<= 11,878 B`**。
- `.venv312/bin/python scripts/build_ui.py` 通过；`assets/core.js` 严格 **`90,964 B`（`+0 B`）**；`assets/core.css <= 40,960 B`。
- 全仓 `.venv312/bin/python -m pytest tests/ -q`：**`0 failed, 0 errors`**（无新增 skip 逃避）。
- 架构与方言门禁：`tests/test_architecture.py`、`tests/test_dialect_gate.py`、`tests/test_route_manifest.py` 100% 通过；所有新增文件 `<= 400` 行；`NO_ZZ_RESIDUE`。
