# musespiral 剩余界面前端重构与打磨可执行计划

> **文档路径**：`docs/FRONTEND_REMAINING_VIEWS_REFACTOR_PLAN.md`  
> **创建日期**：2026-12-17  
> **前置基线**：Commit `32b28aed7`（已完成 11 个视图暖纸全视口工作台对齐、173 处未定义 CSS 变量清零、全站原生 `confirm/prompt` 清零）  
> **配套规范**：`docs/FRONTEND_UI_PLAYBOOK.md`

---

## 一、范围界定与优先级总览

全站 14 个 Studio 视图中，**11 个视图**（`#sources`、`#material`、`#books`、`#prompts`、`#compose`、`#publish`、`#article`、`#insight`、`#plugins`、`#plugin-run`、`#reader`）已完成 Strangler Fig TS 化与 48px 暖纸工作台统一。本计划覆盖剩余 **3 个桌面视图 + 1 个独立移动端页**：

| 阶段 | 目标界面 | 改造策略 | 优先级 | 状态 |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 1** | `#design` 视觉编辑台 | 零冲突升级 `design_workbench` 壳：48px 单行顶栏融合五模式、按模式上下文隐显按钮、全视口独立滚动、朱砂红 Token 统一 | **P0** | `[x] 已完成` |
| **Phase 2** | `#settings` 设置控制台 2.0 | 隐藏旧版头、补齐 48px 顶栏/全视口锁/窄屏降级/弹窗 Esc 与焦点回归 | **P1** | `[x] 已完成` |
| **Phase 3A** | `#book` 书稿与写作台外围 | 48px 顶栏对齐 + 书架导入选择器升级 + Token 统一（不动核心写作台） | **P2** | `[x] 已完成` |
| **Phase 3B** | `/m` 移动端传书与剪藏 | 暖纸浅/深双主题适配 + 修复 `m-auto-decon` 勾选失效 Bug + 队列反馈 | **P3** | `[x] 已完成` |

---

## 二、硬性护栏与历史教训（每 Phase 准出红线）

以下约束来自前几轮重构与对抗性审查的实测教训，每个 Phase 提交前必须逐条核验：

1. **核心产物零膨胀红线**：
   - `musespiral/studio/assets/core.js`：当前 **90,964 B**（上限 `<= 91,063 B`，余量 `99 B`）——**严禁修改 `ui_src/core.js`**。
   - `musespiral/studio/assets/dist/app.js`：当前 gzip **11,752 B**（上限 `<= 11,878 B`，余量 `126 B`）——**所有新入口只追加在 `frontend/src/views/d1_panels.ts`**，禁止扩大 `views_registry.ts` 导出面。
   - `musespiral/studio/assets/views/book.css`：当前 **7,151 B**（上限 `<= 7,402 B`，余量 `251 B`）——`#book` 样式改动优先通过替换精简或落入 `book_desk.css`（当前 gzip `4,824 B <= 6,144 B`）。
   - `musespiral/studio/assets/views/design.js`（37,618 B）与 `compose.js`（40,764 B）：**冻结不改**。
2. **零外链门禁**：
   - `scripts/build_ui.py::verify_dist` 禁止产物 JS/CSS 中出现任何 `http://` 或 `https://` 字面量（**含 `placeholder`、注释、提示文案**）。
3. **视觉与暗色模式规范**：
   - 全站统一 `core.css` 语义 Token（`--paper-0/1/2`、`--ink-1/2/3`、`--line-1/2`、`--vermilion`、`--jade`、`--amber`、`--crimson`、`--wash`、`--tint`、`--z-modal`）。
   - 激活/选中主色统一收口到 `--vermilion`（清除残留 `--indigo` 选中高亮与旧蓝色 `rgba(59, 91, 219, ...)`）。
   - 严禁硬编码 `#fff` / `white` 背景或深色模式低对比度白字；遮罩层统一 `rgba(0, 0, 0, .48)`。
   - 顶栏统一 `48px` 单行 Command Header，隐藏装饰性 `.amb-*` 渐变条，补齐 `@media (max-width: 900px)` 窄屏降级与 `overflow-x: hidden`。
4. **交互与异步安全（Architecture 5Q）**：
   - 确认/输入弹窗统一走 `frontend/src/core/dialogs.ts`（带 `activeAbort` 防重入、焦点恢复、IME 安全回车），禁止新增原生 `confirm`/`prompt`/`alert`。
   - 异步请求必须带世代令牌（`loadGen`）与 `AbortError` 静默吞吐；禁止使用 `MutationObserver` 监听经典 DOM。
   - 保留 `?legacy_<view>=1` 瞬时回退旧壳路径；现代壳接管时只加 `.ms-*-legacy-hidden` 隐藏旧 DOM，不销毁旧节点。
5. **标准门禁与工作区洁净**：
   - 每 Phase 收官必须依次通过：
     1. `npx tsc --noEmit`（0 errors）
     2. `npx vitest run`（全部通过 + 新增单元测试）
     3. `npm run build && .venv312/bin/python scripts/build_ui.py`（零外链与字节门禁通过）
     4. `.venv312/bin/python -m pytest tests/test_book_ui.py tests/test_studio_ui.py tests/test_build_ui.py tests/test_dialect_gate.py tests/test_wcag_contrast.py tests/test_architecture.py -k "not http and not server and not gzip and not live"`（0 failed）
     5. 检查并清理 `musespiral/studio/assets/zz-*` 测试残留文件。

---

## 三、分阶段可执行明细

### Phase 1：`#design` 视觉编辑台 TS 化与全视口工作台重构（P0）

#### 1.1 目标问题
- 经典 `design.html.js` 的 `.amb-design` + `.view-head` 与外挂 `design_workbench.ts` 的 `.dv-wb-tabs` + `.dv-wb-lock` 形成 4 层堆叠，挤占近 180px 纵向画布。
- 顶栏 `#dv-art-filter`（固定 `100px`）与 `#dv-art` 割裂；切到 `deck`/`video`/`compare` 模式后，顶栏「存稿 / 导出 PNG」仍占位置却无效。
- `design.css` 与 `design_workbench.css` 大量使用 `--indigo` 作为选中边框/手柄高亮，`.dv-dg-ver` 硬编码 `color: #fff`。
- `design_workbench.ts` 与经典 `design.js` 靠 `#dv-art` DOM 事件和 `#mg-drawer._i` 弱耦合。

#### 1.2 实施步骤（实操修正：规避 `core.js` 冻结导致双键监听/重复拉取冲突，采用与 `#article` 同构的 `design_workbench` 零冲突全视口升级）
- [x] **1.1 顶栏融合与上下文动作控制（`design_workbench.ts`）**：现代态打标 `data-dv-wb-v2="1"`（`?legacy_design=1` 回退不打标），将 `#dv-mode-tabs` 融入 `.view-head` 形成单行 48px Command Header；在 `setMode` 同步维护 `data-dv-active-mode`，用 CSS 隐藏非 `single` 模式下的 `#dv-load-btn`/`#dv-dirty`/`#dv-save-btn`/`#dv-export-btn`（不与 `design.js::dvSync()` 的 `.hidden` 竞争）。
- [x] **1.2 全视口暖纸工作台与三栏独立滚动（`design_workbench.css`）**：隐藏 `.amb-design`，锁定 `.container:has(#view-design:not([hidden])[data-dv-wb-v2="1"])`，`single` 模式 `.dv-side`/`.dv-stage-wrap`/`.dv-props` 三栏独立滚动，其余模式 `.dv-wb-panels` 独立滚动，补齐 `@media (max-width: 900px)` 窄屏降级。
- [x] **1.3 视觉 Token 与暗色模式对齐**：全量清除 `design_workbench.css` 及现代态下 `design.css` 残留的 `--indigo` 选中/手柄高亮，统一为 `--vermilion`；修复 `.dv-dg-ver` 硬编码 `#fff` 与 `.modal-overlay` 遮罩色。
- [x] **1.4 全门禁验证**：`tsc --noEmit` 0 err · Vitest 52/666 passed · `build_ui.py` 零外链通过 · Python 非 socket 门禁 308/0 passed · `core.js` 90,964 B (+0 B) · `app.js` gz 11,753 B。

---

### Phase 2：`#settings` 设置控制台 2.0 壳层收口（P1）

#### 2.1 目标问题
- `settings_v2.ts` 只隐藏 `.set-grid`，导致经典 `.amb-settings` 与 `.view-head` 仍暴露在顶部；缺少全视口容器锁定。
- `settings_v2.css` 缺少 `@media (max-width: 900px)` 响应式降级，窄屏下 208px 左栏挤压表格。
- `settings_v2_dom.ts::openModal` 缺少 `Escape` 键关闭、焦点恢复与并发防重入；进入 `#settings` 时旧版 `settings.js` 的 `VAPI.settings.enter()` 仍会并发请求 `/api/settings` 与 `/api/ai/usage`。

#### 2.2 实施步骤
- [x] **2.1 全视口壳与 48px 顶栏（`settings_v2.ts`）**：隐藏 `#view-settings` 的 `.amb-settings` / `.view-head` / `.set-grid`（使用 `.ms-set2-hidden`，`destroy()` 全量还原），新增 48px `.ms-set2-head` 集成「验证状态」探测（`/api/health`）与 `.ms-set2-body` 两栏结构。
- [x] **2.2 全视口锁与窄屏降级（`settings_v2.css` + `ui.css`）**：`settings_v2.css` 严格维持纯 `.ms-set2*` 命名空间，补齐独立滚动与 `@media (max-width: 900px)` 横向标签栏降级；`.container:has(#view-settings:not([hidden]) .ms-set2)` 规则收口到 `ui.css`（`core.css` 40,167 B <= 40,960 B）。
- [x] **2.3 弹窗工效加固（`settings_v2_dom.ts`）**：`openModal` 补齐 `Escape` 关窗、IME 组合态保护、`activeElement` 焦点回归与 `rgba(0, 0, 0, 0.48)` 遮罩（兼容 node 假 DOM）。
- [x] **2.4 回退支持（`d1_panels.ts`）**：支持 `?legacy_settings=1` 瞬时回退经典网格。
- [x] **2.5 单元测试与门禁**：补充 `settings_v2.test.ts` 与 `settings_v2_dom.test.ts` 用例；`tsc` 0 err · Vitest 52/667 passed · `build_ui.py` 零外链通过 · Pytest 非 socket 306/0 passed · `core.js` 90,964 B (+0 B) · `core.css` 40,167 B · `app.js` gz 11,755 B。

---

### Phase 3：`#book` 外围入口优化与 `/m` 移动端暖纸化打磨（P2 & P3）

#### 3.1 Phase 3A：`#book` 书稿外围与 Token 对齐（不动 `book_desk.ts` 核心写作逻辑）
- [x] **3A.1 顶栏高度与书架节奏**：`ui.views/book.css` 中 `.bk-desk-head` `min-height: 46px` → `48px`、`.bk-page-head` 增加 `min-height: 48px`、`.bk-dlg-backdrop` `z-index: 50` → `var(--z-modal)`（构建后 `book.css` 7,390 B <= 7,402 B）。
- [x] **3A.2 导入对话框可用性升级**：`ui_src/views/book.js::bkDlgImport` 接入真实路由 `GET /api/articles`（文章多选勾选同步路径框）与 `GET /api/compose`（会话下拉填充 slug），保留手动输入兜底与静默容错（构建后 `book.js` 32,124 B / gz 9,436 B）。
- [x] **3A.3 视觉 Token 统一**：`ui.views/book.css`（`.bk-shelf .bar > span`）与 `frontend/src/views/book_desk.css`（`.bk-tree-head .bar > span`、`.cm-selectionBackground`）统一为 `--vermilion`（保留语义状态点区分度；`book_desk-*.css` gz 4,820 B <= 6,144 B）。

#### 3.2 Phase 3B：`/m` 移动端传书与剪藏打磨（独立壳，桌面端 +0 B）
- [x] **3B.1 修复双半段真实 Bug**：修复 `assets/mobile.js` 中 `$('m-auto-deconstruct')` → `$('m-auto-decon')`，并同步将传参键 `autoDecon` 修正为 `mobile.io.js::uploadUrl` 实际消费的 `autoDeconstruct`（覆盖直传与离线队列两路）。
- [x] **3B.2 暖纸双主题适配**：重构 `assets/mobile.css` 支持 `prefers-color-scheme` 宣纸浅色（`#FAF7F2` / `#FFFFFF` / `#C84B31`）与墨纸深色（`#171513` / `#221F1C` / `#E06346`），同步更新 `mobile.html` 双媒体查询 `<meta name="theme-color">`。
- [x] **3B.3 灵感快捕交互反馈**：`mobile.html` + `mobile.js` 增加 `#m-capture-msg` 内联状态提示（「已存 · 刚入库」短时高亮）、提交中按钮态（「保存中…」防重入）与 `.m-outbox-retry` 离线待发重试高亮。
- [x] **3B.4 单元测试与门禁**：`mobile_pwa.test.ts` 新增 3 组 Phase 3B 回归测试（ID/参数键名一致性、暖纸双主题、快捕反馈）；`tsc` 0 err · Vitest 52/670 passed · `build_ui.py` 零外链通过 · Pytest 非 socket 296/0 passed。

---

## 四、执行状态登记表

> 每完成一个 Phase，立即在此登记实测指标、Commit Hash 与遗留项。

| 里程碑 | 完成日期 | 关键实测门禁（`tsc` / `vitest` / `pytest` / 字节预算） | Commit | 状态 |
| :--- | :--- | :--- | :--- | :--- |
| 基线快照 | 2026-12-16 | `tsc` 0 err · Vitest 52/666 · Pytest 316/0 · `core.js` 90,964 B · `app.js` gz 11,752 B | `32b28aed7` | `已完成` |
| 计划文档落盘 | 2026-12-17 | `docs/FRONTEND_REMAINING_VIEWS_REFACTOR_PLAN.md` 已创建 | 待提交 | `已完成` |
| Phase 1 (`#design`) | 2026-12-17 | `tsc` 0 err · Vitest 52/666 · Pytest 非 socket 308/0 · `core.js` 90,964 B · `app.js` gz 11,753 B | 待提交 | `已完成` |
| Phase 2 (`#settings`) | 2026-12-17 | `tsc` 0 err · Vitest 52/667 · Pytest 非 socket 306/0 · `core.js` 90,964 B · `core.css` 40,167 B · `app.js` gz 11,755 B | 待提交 | `已完成` |
| Phase 3A (`#book`) | 2026-12-17 | `book.css` 7,390 B (`<=7,402 B`) · `book.js` 32,124 B / gz 9,436 B · `book_desk-*.css` gz 4,820 B | 待提交 | `已完成` |
| Phase 3B (`/m`) | 2026-12-17 | `tsc` 0 err · Vitest 52/670 · Pytest 非 socket 296/0 · `core.js` 90,964 B (+0 B) · `app.js` gz 11,740 B | 待提交 | `已完成` |
