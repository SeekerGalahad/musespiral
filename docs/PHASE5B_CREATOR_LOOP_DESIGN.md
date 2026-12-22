# musespiral Phase 5B 详细设计：创作者体验跃迁（Creator Loop Closure）

> **文档路径**：`docs/PHASE5B_CREATOR_LOOP_DESIGN.md`  
> **前置基线**：`master @ f6c696867`（Phase 5A 工程止血与核心闭环已完成，全仓 pytest 0 failed，Vitest 52 files / 671 passed）  
> **覆盖台账项**：`HR-02`（文章级 5 载体衍生总控条）、`HR-04`（播客先审后合 + 本地克隆 TTS 预设 + 视频 BGM 压低混音）、`HR-03`（`#book` 设定与伏笔实时体检）、`HR-01`（富文本一键复制 + Playwright 半自动填草稿箱）  
> **硬门禁与契约预算（零膨胀承诺）**：
> - **零新增 HTTP 路由 / 零新增 JOB KIND / 零新增 AI TASK**：严格保持 `CONTRACT_GET_EXACT=97`、`CONTRACT_POST_EXACT=168`、`KINDS=42`、`TASKS=51`、`MCP_TOOLS=24`（全部通过现有端点的向后兼容可选参数与响应附加字段实现）。
> - **资产预算**：`assets/core.js = 90,964 B`（`+0 B` 冻结）、`assets/core.css <= 40,960 B`、`dist/app.js` gzip `<= 11,878 B`、`NO_ZZ_RESIDUE`。
> - **文件行数红线**：本阶段所有新建生产文件严格 `<= 400` 行；触碰老巨石文件（如 `publish/index.ts`、`book_desk.ts`、`video_service.py`）只做最小胶水挂载，新功能一律拆出独立模块。
> - **安全与依赖红线**：严格遵守四层单向依赖（L0 Infra 绝不 import 上层）；F45 零厂商/模型名硬编码；Playwright 仅使用本地持久化 Profile，**零密码落盘、绝不自动点击发布按钮**。

---

## 一、Slice B1 · `HR-02`：文章级「多模态衍生总控条」（轻量 Campaign 视图）

### 1.1 目标与痛点
当前文章正稿与 5 类高频衍生载体（交互长文、小红书图卡、双人播客、讲解视频 V2、多平台物料包）分散在 `#publish` / `#design` / 弹窗中，修改文章正文后无法直观看出哪些衍生品已过时（`stale`），也无法一键批量更新。

### 1.2 架构与数据契约（零新路由）
1. **统一 `source_sha256` 落盘原语**（复用 `hashlib.sha256(body.encode("utf-8")).hexdigest()`）：
   - `podcast_service.py`：写 `script.json` 时附带 `"source_sha256"`；
   - `video_service.py`：写 `storyboard.json` 时附带 `"source_sha256"`；
   - `xhs_deck` 生成链路：写 `deck.json` 时附带 `"source_sha256"`；
   - `interactive_essay` 打包链路：写 `manifest.json`（或 HTML meta）时附带 `"source_sha256"`。
2. **新增纯计算探测模块 `musespiral/studio/derivatives_scan.py`（`<= 220` 行）**：
   - 在 `scan.py::_articles_payload()` 中为每篇文章附加可选 `derivatives` 对象（原有 `flags` 与 `media` 字段完全保留，零破坏）：
     ```json
     {
       "essay":   { "status": "none|synced|stale", "rel": "..." },
       "xhs":     { "status": "none|synced|stale", "rel": "..." },
       "podcast": { "status": "none|synced|stale", "rel": "..." },
       "video":   { "status": "none|synced|stale", "rel": "..." },
       "pack":    { "status": "none|synced|stale", "rel": "..." }
     }
     ```
   - 判定优先级：
     1. 产物主文件不存在 → `none`；
     2. 产物元数据含 `source_sha256` → 与当前文章正文 `sha256` 相等为 `synced`，不等为 `stale`；
     3. 历史旧产物无 `source_sha256` → 回落 mtime 兜底（产物 `mtime >= 文章 mtime` 为 `synced`，否则 `stale`）。
3. **前端 `#publish` 独立组件 `frontend/src/views/publish/derivatives_bar.ts`（`<= 280` 行）**：
   - 在文章队列卡片底部与详情抽屉顶部渲染紧凑 5 载体状态胶囊条：
     - `synced`（竹绿 ✓）/ `stale`（琥珀 ↻ 正文已改·待更新）/ `none`（浅灰 +）；
   - 点击单个胶囊直接触发对应现有动作（`/api/action/pack`、`xhs_deck`、`podcast_render`、`video_render`），并支持「一键同步全部待更新」按钮按序排队扇出、实时轮询进度。

### 1.3 验收标准
- 修改文章正文后刷新 `/api/articles`，已生成的衍生载体自动从 `synced` 变为 `stale`；重新生成后恢复 `synced`。
- 新增后端单测 `tests/test_derivatives_matrix.py` 与前端 Vitest 用例。

---

## 二、Slice B2 · `HR-04`：播客「脚本先审后合」+ 本地 TTS 预设 + 视频 BGM 自动压低混音

### 2.1 目标与痛点
1. 双人播客 20 轮对话若 AI 念错专有名词或节奏不理想，当前只能整篇重跑；需要拆分「先生成可编辑脚本 → 人工微调 → 再合成 MP3」。
2. `local_http` 后端缺乏常见开源克隆/高质量 TTS（FishSpeech、CosyVoice、GPT-SoVITS、Kokoro、OpenAI 兼容本地网关）的开箱预设。
3. 讲解视频 V2 目前纯干声，缺少轻 BGM 自动压低（sidechain ducking）混音能力。

### 2.2 架构与数据契约（零新路由）
1. **播客两步流（复用 `POST /api/action/podcast_render` & `GET /api/podcast/status`）**：
   - `podcast_actions.py::action_podcast_render` 新增可选字段：
     - `stage`: `"full"`（默认，100% 兼容旧调用）| `"script"`（仅生成并落盘 `script.json` + `transcript.md`，不调用 TTS）| `"audio"`（跳过 LLM，使用 `turns` 入参或已落盘 `script.json` 直接合成 MP3）；
     - `turns`: 可选轮次数组（`stage="audio"` 时允许前端直接提交编辑后的台词，经 `pod_core.normalize_turns()` 校验后覆写 `script.json` 再合成）。
   - `podcast_service.py::podcast_status()` 响应新增 `turns` 字段（脚本存在时返回完整可编辑轮次数组）。
   - 前端拆出 `frontend/src/views/publish/podcast_editor.ts`（`<= 280` 行），在播客弹窗内提供两步工作流：
     - Step 1：「生成对谈脚本」→ 逐轮卡片编辑（切换 `host`/`guest`、修改台词、调整 `pause_ms`、增删轮次）；
     - Step 2：「按当前脚本合成 MP3」→ 提交 `stage: "audio"` + `turns`。
2. **本地高质量/克隆 TTS 预设表（`musespiral/core/tts/provider.py`）**：
   - 新增只读常量 `LOCAL_TTS_PRESETS`（5 档：`kokoro`、`fish_speech`、`cosyvoice`、`gpt_sovits`、`openai_compat`），提供默认 `base_url`（全部 `http://127.0.0.1:<port>/...`）、默认 `model`、`voice` 说明。
   - `validate_tts_config()` 支持 `local_http.preset` 字段自动补齐缺省值，仍强制通过 `require_loopback_http_url()` 守卫。
3. **视频轻 BGM 自动压低混音（`musespiral/infra/video_encode.py` + `video_service.py` + `video_actions.py`）**：
   - `video_encode.py` 新增 `mix_audio_with_bgm(voice_path, bgm_path, out_path, *, bgm_volume=0.18, ducking=True)`：
     - FFmpeg 滤镜链：`[1:a]aloop=loop=-1:size=2e+09,volume={bgm_volume}[bgm];[bgm][0:a]sidechaincompress=threshold=0.03:ratio=6:attack=30:release=400[ducked];[0:a][ducked]amix=inputs=2:duration=first:dropout_transition=2[aout]`；
     - 自动截齐人声时长（`duration=first`），原子落盘并兼容无 BGM 时的零改动直通路径。
   - `video_actions.py` 接收可选 `bgm_path`（仅允许 `ctx.root` 内相对路径或 `~/.musespiral/bgm/` 内音频文件，防路径穿越）与 `bgm_volume`（`0.05..0.5`）。

### 2.3 验收标准
- 播客 `stage="script"` 零 TTS 调用即可生成可编辑脚本；修改其中 1 轮台词后提交 `stage="audio"`，零 LLM 调用完成合成且 `transcript.md` 与 `script.json` 一致。
- `LOCAL_TTS_PRESETS` 预设校验通过且拒绝非 `127.0.0.1` 地址。
- `mix_audio_with_bgm` 经真实/mock FFmpeg 验证音轨时长与人声一致，非法 `bgm_path` 返回 400。

---

## 三、Slice B3 · `HR-03`：长篇写作台「设定与伏笔实时体检」（一致性守卫）

### 3.1 目标与痛点
`#book` 已有确定性 POV 审计（`GET /api/book/pov/audit`）与定稿后异步抽取，但作者在写完一章、点击「定稿」之前缺少一个 3 秒内返回、零 LLM 成本的综合设定体检面板（防吃书、防遗漏伏笔、防新人物漏建卡）。

### 3.2 架构与数据契约（零新路由）
1. **新建纯计算规则模块 `musespiral/core/fiction/chapter_health.py`（`<= 240` 行）**：
   - 零 I/O、零 LLM，接收本章正文、Codex 实体卡列表、伏笔视图列表、当前章节拍/场景 `cast_refs`，输出三类结构化体检项：
     1. **`new_entities`（未建卡高频候选人名）**：提取对话引导句（如 `XXX说/道/问/笑/叹`）及引号前主语的高频中文人名，过滤掉已在 Codex `name`/`aliases` 中出现的实体与常见停用词，返回频次 `>= 2` 的候选名与首次出现行号；
     2. **`hook_reminders`（伏笔回收与逾期提醒）**：筛出在本章正文被关键词命中的活跃伏笔（`mentioned_in_chapter`）+ 当前游标下已逾期（`overdue`）待回收的伏笔；
     3. **`consistency_alerts`（称谓与在场冲突告警）**：检测标记为已退场/阵亡（`status` 或正文含退场标记）的 Codex 角色在本章出现活跃对话发言，或同章内混用同一角色的不同互斥称谓提示。
2. **服务层聚合与路由挂接（零新路由）**：
   - 复用 `GET /api/book/pov/audit?slug=&node=`：响应中在保留原有 `issues` 字段的前提下，附加 `health: { new_entities, hook_reminders, consistency_alerts, score, checked_at }`（纯读零 LLM，耗时 `< 50ms`）。
3. **前端 `#book` 独立面板 `frontend/src/views/book_health_check.ts`（`<= 260` 行）**：
   - 在 `#book` 定稿按钮旁挂载轻量「🩺 设定体检」触发按钮（在 `book_desk.ts` 仅新增 `< 15` 行胶水绑定），打开右侧轻抽屉展示三栏体检结果：
     - 未建卡人名支持一键「+ 新建人物卡」（调用现有 `/api/book/codex/save`）；
     - 伏笔与冲突项支持点击定位到编辑器对应行。

### 3.3 验收标准
- 含未建卡高频人名、逾期伏笔、已退场角色发言的测试章调用 `GET /api/book/pov/audit`，三类体检项均准确检出且原有 POV `issues` 零回归。
- 新增 `tests/test_chapter_health.py` 与前端 Vitest 用例。

---

## 四、Slice B4 · `HR-01`：多平台发布“最后一公里”富文本一键复制 + Playwright 半自动填草稿箱

### 4.1 目标与痛点
除公众号草稿箱 API 外，知乎、小红书、掘金等平台仍需创作者手工打开网页、复制排版、逐张传图。

### 4.2 架构与数据契约（零新路由）
1. **富文本一键复制（前端直连既有 `GET /api/article/html`）**：
   - 复用现有 `GET /api/article/html?path=<rel>` 返回的带内联样式 HTML；
   - 在 `frontend/src/views/publish/rich_copy.ts`（`<= 160` 行）封装 `copyRichHtml(html, plainText)`：优先使用 `navigator.clipboard.write([new ClipboardItem({ 'text/html': ..., 'text/plain': ... })])`，不支持时自动降级 `execCommand('copy')` + 离屏 `contenteditable` 选区复制。
   - 在 `#publish` 文章卡与详情页操作条增加「📋 复制富文本」按钮，复制后弹出明确 Toast 提示「已复制富文本（可直接粘贴至公众号/知乎/掘金）」。
2. **Playwright 半自动填草稿箱（安全边界：人工登录一次、零密码落盘、绝不自动点发布）**：
   - **L1 Core 声明式平台规则表 `musespiral/core/publish/browser_draft_plan.py`（`<= 200` 行）**：
     - 定义知乎（`zhihu`）、小红书（`xiaohongshu`）、掘金（`juejin`）3 平台的创作页 URL、登录态探测选择器、标题/正文/图片上传输入框选择器（纯数据与计划构建，零 Playwright import，便于无浏览器单测）。
   - **L2 Service `musespiral/services/publish/browser_draft_service.py`（`<= 280` 行）**：
     - 持久化浏览器 Profile 目录固定为 `home_dir() / "browser_profiles" / platform`（权限 `0700`）；
     - 懒加载 `playwright.sync_api`（未安装时返回明确中文安装提示，不崩溃）；
     - 流程：启动非无头持久化上下文 (`launch_persistent_context(headless=False)`) → 打开创作页 → 若检测到未登录则等待人工扫码（超时可配置）→ 自动填入标题、正文与配图/XHS 图卡 → 截图回执落盘至 `<stem>.<platform>.pack/draft_preview.png` → **停在草稿箱界面并释放控制权给用户人工审阅发布**（代码层严禁定位或点击“发布/发表”按钮）。
   - **入口复用（零新路由 / 零新 JOB KIND）**：
     - `POST /api/action/pack` 支持可选 `browser_draft: true`（在完成平台物料包打包后，若 `platform in ("zhihu", "xiaohongshu", "juejin")` 则触发半自动填草稿箱并返回 `browser_draft` 回执）；
     - CLI `musespiral publish browser-draft <article> --platform zhihu|xiaohongshu|juejin` 同步开放。

### 4.3 验收标准
- `browser_draft_plan.py` 全量覆盖 3 平台选择器校验、非法平台拦截、零发布按钮动作断言；
- `browser_draft_service.py` 通过 mock Playwright 上下文测试（含未安装降级、登录超时、填表与截图回执）；
- `#publish` 富文本复制通过 Vitest 剪贴板 mock 测试。

---

## 五、分片实施顺序与门禁清单

按低风险到高耦合依次推进，每片完成后立即跑对应单测与前端构建检查：

1. **Slice B1 (`HR-02`)**：`source_sha256` 落盘 + `derivatives_scan.py` + `#publish` 5 载体状态条 `derivatives_bar.ts`
2. **Slice B2 (`HR-04`)**：播客两步流（`stage=script|audio` + `podcast_editor.ts`）+ `LOCAL_TTS_PRESETS` + `video_encode.py::mix_audio_with_bgm`
3. **Slice B3 (`HR-03`)**：`chapter_health.py` + `/api/book/pov/audit` 扩展 + `book_health_check.ts`
4. **Slice B4 (`HR-01`)**：`rich_copy.ts` 富文本一键复制 + `browser_draft_plan.py` / `browser_draft_service.py` + `pack` 路由与 CLI 挂接

全部 4 片完成后统一执行：
- `npx tsc --noEmit` & `npx vitest run` & `npm run build`（验证 `dist/app.js` gzip `<= 11,878 B`）
- `.venv312/bin/python scripts/build_ui.py`（验证 `core.js = 90,964 B`、`core.css <= 40,960 B`、`NO_ZZ_RESIDUE`）
- 契约门禁测试（`test_route_manifest.py`、`test_dialect_gate.py`、`test_architecture.py`、`test_anchor_budget.py`）+ 本次新增全量单测
- 回填 `docs/PROJECT_HEALTH_AND_NEXT_ROADMAP.md`
