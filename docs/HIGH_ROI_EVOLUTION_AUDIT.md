# musespiral Wave 1–4 对抗性代码审查与设计对齐报告

> **文档路径**：`docs/HIGH_ROI_EVOLUTION_AUDIT.md`  
> **审查日期**：2026-12-17  
> **对照基线**：`docs/HIGH_ROI_EVOLUTION_PLAN.md`（代码基线 `68e3281d8` + Wave 1–4 全部未提交改动）  
> **审查结论**：共发现并原地修复 **2 项 P0**、**3 项 P1**、**1 项 P2** 生产代码缺陷，新增 4 组专项对抗回归单测，全部核心门禁 100% 绿灯；另登记 2 项设计口径/历史测试债务供本机真浏览器实测后统一决策。

## 一、对抗性审查发现与原地修复清单

| 编号 | 级别 | 波次 / 文件 | 对抗问题与攻击/故障路径 | 修复方案与验证 |
| :--- | :--- | :--- | :--- | :--- |
| **AUD-01** | **P0 安全** | Wave 2B `musespiral/infra/feedback_fetch.py` | `decode_response_text()` 调用 `zlib.decompress(data, wbits)` 未设解压后体积上限；恶意外部源可返回 `<50 KB` 的 `raw-deflate` 压缩流解压出数百 MB 触发内存 DoS（Zip-Bomb）。 | 改为 `zlib.decompressobj(wbits).decompress(data, limit + 1)` 增量限长解压，默认上限 `MAX_DECOMPRESSED_BYTES = 10 MiB`，超限或残留 `unconsumed_tail` 立即抛 `FeedbackFetchError`。已补 `test_decode_raw_deflate_rejects_zip_bomb`。 |
| **AUD-02** | **P0 契约** | Wave 3B `musespiral/core/video/html_stage.py` | `video_service.py` 传入 `brand_kit_service.get_brand_kit()` 返回的标准对象（`palette:{bg,surface,ink,accent}`、`fonts:{heading,body}`），但 `merge_brand_palette()` 仅读取 `colors`/`primary_color`/`font_family`，导致真实 Brand Kit 的色板与字体在 HTML 动效舞台中**静默失效**（仅 watermark 生效）。 | 优先解析标准 `brand_kit["palette"]` 与 `brand_kit["fonts"]`，同时向后兼容 `colors` 与扁平键名；文件精简至 382 行（`<=400`）。已补 `test_brand_kit_canonical_schema_applied_in_html_stage`。 |
| **AUD-03** | **P1 正确性** | Wave 2C `musespiral/services/fiction/bible_extract.py` | 连载增量追更若发生**删章/缩章**（如 25 章缩为 20 章），`run_phase1()` 仅遍历当前章节，未清理 `bible/ledger/` 中残留的 `0021.json..0025.json`，导致 Phase 2/3 `load_ledgers()` 幽灵读入已删章节。 | 在全书范围运行（`chapter_start is None and chapter_end is None`）时，自动清理 `ledger_dir` 中不在当前章节集合内的残留 `NNNN.json`。已补 `test_incremental_prunes_deleted_chapters_and_reextracts_mid_edit`。 |
| **AUD-04** | **P1 正确性/安全** | Wave 3A `musespiral/core/content/interactive_essay.py` | ① `_inject_toc()` 正则未排除已有 `id=` 属性的标题，导致同名 H2/H3（如多处 `## 小结`）二次命中首个标题产生重复 `id` 属性；② `_EXT_CSS_URL_RE` 漏检协议相对 `url(//...)`；③ `_safe_http_url()` 对大写 `HTTPS://` 大小写敏感。 | ① 标题注入正则增加负向前瞻 `(?![^>]*\bid=)`；② `_EXT_CSS_URL_RE` 扩为 `url\(\s*['"]?(?:https?:|//)`；③ `_safe_http_url()` 统一 `lower().startswith(("http://", "https://"))`。已补 `test_duplicate_headings_and_protocol_relative_css_guard`。 |
| **AUD-05** | **P1 稳定性** | Wave 3B `musespiral/infra/video_stage_render.py` & `services/video_service.py` | ① `page.goto(f"file://{html_path.resolve()}")` 在文章文件名含 `#`/`?`/`%`/空格时会发生 URI 截断；② `context` 未在 `finally` 中显式关闭；③ `video_service.py` 短镜头时长下限钳死在 `0.5s`，可能略超极短分镜时长。 | ① 改为 `html_path.resolve().as_uri()`；② 增加 `try/finally: context.close()` 保证异常时零泄漏；③ 短镜头下限下调至 `0.08s` 对齐 `plan_motion_frames`。 |
| **AUD-06** | **P2 防御** | Wave 1A `musespiral/commands/mcp/tools_media.py` | `limit` 与 `material_ids` 上限仅依赖 JSON Schema 声明，直接调用 handler 时缺少防御性钳制。 | handler 内补齐 `limit = max(1, min(limit, 200))` 与 `2 <= len(raw_ids) <= 12` 校验。 |

## 二、代码设计与原方案（`HIGH_ROI_EVOLUTION_PLAN.md`）逐波次对齐分析

| 波次 / 阶段 | 原设计预期 | 实际实现与架构评估 | 对齐结论 |
| :--- | :--- | :--- | :--- |
| **Wave 1 · Phase 1A** MCP 高阶补全 | 新增 4 工具（20→24），只读/写分离，`confirm=false` 零计费，`--read-only` 拒绝写操作 | 薄转发层 `tools_media.py`（293 行），无业务逻辑泄漏，路径统一走 `articles_service.resolve_article_path` 防止穿越 | **完全符合预期** |
| **Wave 1 · Phase 1B** Brand Kit | 持久化 `~/.musespiral/brand_kits.json`，贯通 `#design`、小红书 Deck、生图参考锚点 | L1/L2/L3 分层清晰、原子写+线程锁+至少保留 1 套；已贯通 `#design`、`xhs_deck_service` 与 Phase 3B `video_service`，**但尚未接入 `media_gen_service.py`** | **基本符合（1 项 P2 缺口见 §三）** |
| **Wave 2 · Phase 2A** 双人播客引擎 | `chat_policed(task="podcast_script")` + 唯一 `tts_service` 出口 + `local_http` 降级 + FFmpeg 拼接，登记 `DIALECT_SCAN_FILES` | L1 `podcast.py`（222 行）+ L2 `podcast_service.py`（333 行）严格守住唯一 `import edge_tts` 出口与 F45 零方言门禁；`TASKS` 50→51、`KINDS` 41→42 | **完全符合预期** |
| **Wave 2 · Phase 2B** 受众自动采集 | 复用 `infra/fetcher.py` 单出口与既有 `POST /api/feedback/import`（0 新增路由），离线 fixture 覆盖 | B 站弹幕 XML + HN + 公开 RSS/Atom/JSON 零认证采集，XXE/DOCTYPE 拦截 + 修复后 10 MiB 解压上限防炸弹，失败返回人工粘贴降级提示 | **完全符合预期** |
| **Wave 2 · Phase 2C** 增量追更拆书 | 基于 `source_sha256` + `prompt_hash` 跳过旧章、`RollingRoster` 预热、Phase 3 单卡缓存复用 | `bible_incremental.py`（127 行）纯函数差异计算；修复后额外覆盖删章清理与中段改章重抽，20→25 章实测旧章 0 LLM 调用、Phase 4 覆盖率 100% | **超出原预期** |
| **Wave 3 · Phase 3A** 可交互长文 | 零外链单文件 HTML、暖纸/暗墨双主题、悬停引证侧栏、`:::details`、内联 JS `<4 KB`、0 新增路由 | `interactive_essay.py`（340 行）复用 `/api/action/pack` 与 `batch_pack`，修复同名标题 TOC 与协议相对 CSS 外链拦截后无明显短板 | **完全符合预期** |
| **Wave 3 · Phase 3B** HTML 动效舞台 | 3 套声明式 CSS 关键帧模板、`16:9`/`9:16`、Playwright 离线截帧、无 Playwright 自动回落 Pillow、音画误差 `<=0.2s` | `html_stage.py`（382 行）+ `video_stage_render.py`（147 行，L0 零向上依赖）；修复 Brand Kit schema 断层与 `as_uri()` 后端到端闭环打通 | **完全符合预期（修复后）** |
| **Wave 4 · Phase 4** 旧壳物理退役 | 清理旧壳消除 `970 KB > 600 KB` 红档告警，守住 `core.js` `+0 B` 与 `app.js` gzip 门禁 | 物理退役 10 个纯 TS 视图与 32 个旧产物，保留 4 个混合视图（`article`/`book`/`design`/`settings`）确保 `core.js` `+0 B` 与正常导航零 404；手写总交付面 `970,005 B → 565,894 B`（`-41.7%`） | **务实达标（2 项已知约束见 §三）** |

## 三、登记的 P2 偏差与待决策债务

1. **Wave 1B · `media_gen_service.py` 默认参考锚点透传（已在 Phase 5A · DEF-02 补齐）**
   - `brand_kit_service.resolve_media_gen_defaults()` + `media_gen_service.preview()` 已贯通默认 Brand Kit 的 `brand_kit_id` / `style_ref_material_id` 透传与 sidecar 溯源（仅在 `brand_kits.json` 落盘后生效，支持 `use_brand_kit=False` 关闭，不篡改原始 prompt）。
2. **Wave 4 · 历史旧壳测试债务与 `?legacy_<k>=1` 约束（历史旧壳静态断言已在 Phase 5A · ENG-01 清理）**
   - **URL 回退参数**：因 `core.js`（`90,964 B`）处于字节冻结状态，`isMV()` 仍识别 `?legacy_<k>=1` 并调用 `ensureView()`；若用户手工为已退役的 10 个视图附加 `?legacy_<k>=1`，将产生预期内 404（正常访问全 14 视图零 404）。
   - **历史旧壳测试清单**：5 个纯退役旧壳测试文件已删除，12 个混合测试中的已退役旧壳静态断言已剥离（全部后端 API、CSS 与活跃 4 视图测试保留），3 个漂移单测已同步修正。

## 四、最终硬门禁复核快照（2026-12-17）

- **单文件 400 行红线**：Wave 1–4 全部 13 个新增生产源码文件均 `<= 400` 行（最大 `html_stage.py` **382 行**，`feedback_sources.py` **362 行**，`interactive_essay.py` **340 行**，`podcast_service.py` **333 行**，`tools_media.py` **293 行**）。
- **架构与方言门禁**：`tests/test_architecture.py` + `tests/test_dialect_gate.py` 100% 通过（四层单向依赖、唯一 `edge_tts` 出口、`infra/fetcher.py` 单出口、F45 零厂商/模型方言）。
- **前端构建与体积门禁**：
  - `npx tsc --noEmit`：**0 errors**
  - `npx vitest run`：**52 files / 670 tests passed**
  - `dist/app.js` gzip：**`11,748 B`**（`<= 11,878 B` 硬门禁）
  - `assets/core.js`：**`90,964 B`**（`+0 B` 冻结）；`assets/core.css`：**`40,167 B`**（`<= 40,960 B`）
  - 手写总交付面（`ui.html` + `assets/`）：**`565,894 B`**（较基线 `970,005 B` 下降 **`-41.7%`**，消除红档告警）
  - 残留探针检查：**`NO_ZZ_RESIDUE`**
- **核心与新增对抗回归单测**：离线执行 12 个核心+特性测试集 **139 passed, 0 failed**（含本次新增的 4 项 P0/P1 对抗回归用例）。
- **Git 状态**：所有 Wave 1–4 改动及本审查修复均保持未提交（`待提交`），待本机实测确认后统一提交。
