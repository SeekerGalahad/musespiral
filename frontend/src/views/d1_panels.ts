/**
 * Wave D-1 懒加载面板枢纽（独立轻量 chunk，不进首屏 app.js；Vite 自动注入各块 JS + CSS）。
 */
import {
  loadBooksBridge,
  loadColumnWorkbench,
  loadContextBanners,
  loadFeedbackPanel,
  loadMaterialBooksPanel,
  loadPipelineBridge,
  memoLoader,
  viewRegistry,
} from './views_registry';

export const loadVoiceDistillPanel = memoLoader(() => import('./voice_distill_panel'));
export const loadProvenanceCard = memoLoader(() => import('./provenance_card'));
export const loadAttributionPanel = memoLoader(() => import('./attribution_panel'));
export const loadBackupBadge = memoLoader(() => import('./backup_badge'));
/** Studio 2.0 Phase 1 §4.2-Lane4：`#settings` 设置控制台 2.0（独立懒 chunk，
 *  `app.js` +0 B——只在本枢纽追加导出，不在 `views_registry.ts` 散装注册）。 */
export const loadSettingsV2 = memoLoader(() => import('./settings_v2'));
/** 素材架构 P2（2026-12-11）：文内 Highlight 与证据对比矩阵两个懒 chunk（`app.js` +0 B
 *  ——只在枢纽追加导出；`#material` 面板与创作篮经此按需 `import()`）。 */
export const loadMaterialHighlights = memoLoader(() => import('./material_highlights'));
export const loadEvidenceMatrixModal = memoLoader(() => import('./evidence_matrix_modal'));
/** Wave E 移动端（2026-12-11）：`/m` 传书与碎片捕获的桌面配对抽屉（懒 chunk，
 *  `app.js` +0 B——只在枢纽追加导出；设置入口已于 2026-12-11 验收修复轮接线：
 *  settings_v2 经 `loadD1Panels().then(m => m.loadLanDropDrawer())` 按需装载，
 *  挂点=设置控制台分区 3「知识库与外部桥接」）。 */
export const loadLanDropDrawer = memoLoader(() => import('./capture_drawer'));
/** `#material` 素材库 TS 化重构 Phase 2（2026-12-15）：独立懒 chunk，
 *  `app.js` 零静态引入；支持 `?legacy_mat=1` 一键回退旧壳。 */
export const loadMaterialView = memoLoader(() => import('./material/index'));
/** `#books` 书籍视图 TS 化重构（2026-12-15）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成全四栏（搜索+详情工作流 / 本地书架 / 订阅+虚拟滚动导入 / 拆书实验室），
 *  支持 `?legacy_books=1` 一键回退旧壳。 */
export const loadBooksView = memoLoader(() => import('./books/index'));
/** `#sources` 源中枢 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  复用 `/api/materials/facets` 替代全量素材拉取，支持 `?legacy_sources=1` 一键回退旧壳。 */
export const loadSourcesView = memoLoader(() => import('./sources/index'));
/** `#compose` 创作工坊 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  原生收口三栏裁决、大纲、双档案、滚动摘要、小说双件套、封面工坊与二级懒加载智能组稿向导，
 *  支持 `?legacy_compose=1` 一键回退旧壳。 */
export const loadComposeView = memoLoader(() => import('./compose/index'));
/** `#publish` 发布中心 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成四段漏斗、就绪徽标与同屏审改直链（零 MutationObserver）、反哺素材库、排期周历与批量检查/打包，
 *  支持 `?legacy_publish=1` 一键回退旧壳。 */
export const loadPublishView = memoLoader(() => import('./publish/index'));
/** `#insight` 洞察视图 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成选题雷达（零 MutationObserver 极速启动与入篮）、受众反馈导入、发布归因、
 *  五段创意漏斗、发布/阅读/写作趋势与环境健康，支持 `?legacy_insight=1` 一键回退旧壳。 */
export const loadInsightView = memoLoader(() => import('./insight/index'));
/** `#reader` 阅读面板 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  承接 `#sources` / `#books` 网页阅读与网络/本地书阅读，彻底消除旧版 `ensureView('reader')` 瀑布流
 *  与 `loadMaterials()` 污染，支持 `?legacy_reader=1` 一键回退旧壳。 */
export const loadReaderView = memoLoader(() => import('./reader/index'));
/** `#prompts` 提示词中心 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成三栏模板库、槽位实时预览、版本 Diff 回滚、共享 MG 生成面板桥接与 AI 助手，
 *  支持 `?legacy_prompts=1` 一键回退旧壳。 */
export const loadPromptsView = memoLoader(() => import('./prompts/index'));
/** `#plugins` 插件中心 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成清单/详情/新建三子态与静态契约校验，支持 `?legacy_plugins=1` 一键回退旧壳。 */
export const loadPluginsView = memoLoader(() => import('./plugins/index'));
/** `#plugin-run` 流水线运行 TS 化重构（2026-12-16）：独立懒 chunk，`app.js` 零静态引入；
 *  零 MutationObserver 原生收口官方配方卡墙、预检卡、上游入站预填、产物回流、AI 裁决与转写编辑，
 *  支持 `?legacy_plugin_run=1` 一键回退旧壳。 */
export const loadPluginRunView = memoLoader(() => import('./plugin_run/index'));
/** `#design` 视觉编辑 TS 化重构（ENG-03 Slice 2）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成 SVG 画布、模板/规格/图层/背景/属性面板、历史栈与共享 MG 生成面板。 */
export const loadDesignView = memoLoader(() => import('./design/index'));
/** `#article` 文章详情/工作台 TS 化重构（ENG-03 Slice 3）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成编辑器/实时预览/划词批注/检查/变体/并排预览/质量环/A/B 标题与封面操作。 */
export const loadArticleView = memoLoader(() => import('./article/index'));
/** `#book` 书稿视图 TS 化重构（ENG-03 Slice 4）：独立懒 chunk，`app.js` 零静态引入；
 *  原生集成书架、新建/导入/编译三对话框、写作台挂载与抽屉同步。 */
export const loadBookView = memoLoader(() => import('./book/index'));
/** `#home` 今日工作台与全局任务/AI 成本托盘（v1.1 轨道 A1/A2，独立懒 chunk，`app.js` +0 B）。 */
export const loadHomeView = memoLoader(() => import('./home_view'));
export const loadGlobalOpsTray = memoLoader(() => import('./global_ops_tray'));

/** 跨菜单工作流懒加载分派（自 main.ts 下沉本枢纽，保证首屏 dist/app.js 严守 ≤11,878 B 门禁）。 */
export function dispatchViewWorkflow(view: string, hasFrom: boolean): void {
  void loadGlobalOpsTray().then((m) => m.mountGlobalOpsTray());
  const h = typeof window !== 'undefined' ? window.location.hash : '';
  if (view === 'home') {
    void loadHomeView().then((m) => m.mountHomeView());
    return;
  }
  if (view === 'sources') {
    if (!h.includes('legacy_sources=1')) void loadSourcesView().then((m) => m.mountSourcesView());
  } else if (view === 'books') {
    if (h.includes('legacy_books=1')) void loadBooksBridge().then((m) => m.mountBooksBridge());
    else void loadBooksView().then((m) => m.mountBooksView());
  } else if (view === 'material') {
    if (h.includes('legacy_mat=1')) void loadMaterialBooksPanel().then((m) => m.mountMaterialBooksPanel());
    else void loadMaterialView().then((m) => m.mountMaterialView());
  } else if (view === 'plugin-run') {
    if (h.includes('legacy_plugin_run=1')) void loadPipelineBridge().then((m) => m.mountPipelineBridge());
    else void loadPluginRunView().then((m) => m.mountPluginRunView());
  } else if (view === 'settings') {
    if (h.includes('legacy_settings=1')) void loadSettingsV2().then((m) => m.unmountSettingsV2());
    else void loadSettingsV2().then((m) => m.mountSettingsV2());
  } else if (view === 'article') {
    void loadArticleView().then((m) => m.mountArticleView());
    void loadColumnWorkbench().then((m) => m.mountColumnWorkbench());
  } else if (view === 'compose') {
    if (h.includes('legacy_compose=1')) void viewRegistry.loadColumnComposeFocus('compose');
    else void loadComposeView().then((m) => m.mountComposeView());
  } else if (view === 'publish') {
    if (h.includes('legacy_publish=1')) void viewRegistry.loadColumnComposeFocus('publish');
    else void loadPublishView().then((m) => m.mountPublishView());
  } else if (view === 'insight') {
    if (h.includes('legacy_insight=1')) void loadFeedbackPanel().then((m) => m.enhanceInsightRadar());
    else void loadInsightView().then((m) => m.mountInsightView());
  } else if (view === 'prompts') {
    if (!h.includes('legacy_prompts=1')) void loadPromptsView().then((m) => m.mountPromptsView());
  } else if (view === 'plugins') {
    if (!h.includes('legacy_plugins=1')) void loadPluginsView().then((m) => m.mountPluginsView());
  }
  if (view === 'compose' || view === 'design' || view === 'book') {
    if (view === 'design') void loadDesignView().then((m) => m.mountDesignView());
    if (view === 'book') void loadBookView().then((m) => m.mountBookView());
    if (hasFrom) void loadContextBanners().then((m) => m.applyContextBannerForView(view));
  }
}
