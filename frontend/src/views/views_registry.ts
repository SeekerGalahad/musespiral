/**
 * B1-3 十三视图统一 ESM 注册表与按需懒加载入口（Doc 00 Wave 6 / Doc 02 §1.4）。
 *
 * 保持双轨兼容：
 * - 十三视图（article / design / material / prompts / publish / compose /
 *   sources / books / insight / plugins / plugin-run / settings / reader）
 *   均维持既有 `#<view>` hash 契约与 DOM 锚点；
 * - Wave 4/5 增强面板（多模态 XHS 图卡、讲解视频、对抗编审、受众反馈导入）
 *   全部通过动态 `import()` 懒加载，确保首屏 `dist/app.js` 严格 ≤15KiB gzip。
 */

export type StudioViewId =
  | 'article'
  | 'design'
  | 'material'
  | 'prompts'
  | 'publish'
  | 'compose'
  | 'sources'
  | 'books'
  | 'insight'
  | 'plugins'
  | 'plugin-run'
  | 'settings'
  | 'reader'
  | 'book';

export interface StudioViewDescriptor {
  readonly id: StudioViewId;
  readonly hash: `#${StudioViewId}`;
  readonly sectionId: `view-${StudioViewId}`;
  readonly group: 'supply' | 'transform' | 'publish' | 'insight' | 'tools' | 'system';
  readonly esmFeatures: readonly string[];
}

const VIEW_SPECS = [
  {
    id: 'sources',
    group: 'supply',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'material',
    group: 'supply',
    esmFeatures: ['sse-media', 'media-cancel'],
  },
  {
    id: 'books',
    group: 'supply',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'prompts',
    group: 'supply',
    esmFeatures: ['sse-media'],
  },
  {
    id: 'design',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-media', 'xhs-deck'],
  },
  {
    id: 'compose',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-jobs'],
  },
  {
    id: 'publish',
    group: 'publish',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'article',
    group: 'publish',
    esmFeatures: [
      'cm6-lazy',
      'draft-guard',
      'hunk-diff',
      'editorial-board',
      'citations',
      'xhs-deck',
      'video-render',
    ],
  },
  {
    id: 'insight',
    group: 'insight',
    esmFeatures: ['feedback-import'],
  },
  {
    id: 'plugins',
    group: 'tools',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'plugin-run',
    group: 'tools',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'settings',
    group: 'system',
    esmFeatures: ['sse-status'],
  },
  {
    id: 'reader',
    group: 'supply',
    esmFeatures: ['router-gen'],
  },
  {
    // Tier C F0（2026-12-04）：#book 书稿视图——书架 + 三栏写作台。写作台本体
    // （book_desk 块）懒加载，经典壳只背路由/书架/三对话框。
    id: 'book',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-jobs'],
  },
] as const;

export const STUDIO_VIEWS: readonly StudioViewDescriptor[] = Object.freeze(
  VIEW_SPECS.map((v) => ({
    ...v,
    hash: `#${v.id}` as StudioViewDescriptor['hash'],
    sectionId: `view-${v.id}` as StudioViewDescriptor['sectionId'],
  })),
);

type BookDeskModule = typeof import('./book_desk');
type ColumnWorkbenchModule = typeof import('./column_workbench');

/**
 * 懒加载块缓存器：成功即缓存同一 promise（不重复装载）；**装载失败清缓存**，下次调用重新
 * `import()`（丢失的 chunk 可重取，配合 §B1-2 判例）。
 */
export function memoLoader<T>(load: () => Promise<T>): () => Promise<T> {
  let cached: Promise<T> | null = null;
  return () => (cached ??= load().catch((err: unknown) => {
    cached = null;
    throw err;
  }));
}

const loadComposeFocusMod = memoLoader(() => import('./column_compose_focus'));

export const loadMultimodalPanel = memoLoader(() => import('./multimodal_panel'));
export const loadFeedbackPanel = memoLoader(() => import('./feedback_panel'));
export const loadBookDesk = memoLoader((): Promise<BookDeskModule> =>
  Promise.all([import('./book_desk'), import('./book_panels')]).then(([desk]) => desk));
export const loadDeconstructPanel = memoLoader(() => import('./deconstruct_panel'));
export const loadStagingTrayUI = memoLoader(() => import('./staging_tray_ui'));
export const loadBooksBridge = memoLoader(() => import('./books_bridge'));
export const loadMaterialBooksPanel = memoLoader(() => import('./material_books_panel'));
export const loadPipelineBridge = memoLoader(() => import('./pipeline_bridge'));
export const loadContextBanners = memoLoader(() => import('./context_banners'));
export const loadColumnWorkbench = memoLoader((): Promise<ColumnWorkbenchModule> => import('./column_workbench'));
export const loadDesignWorkbench = memoLoader(() => import('./design_workbench'));

/** Wave D-1 面板枢纽（单入口进 app.js 守首屏门，内部按需加载 4 个面板 JS+CSS）。 */
export const loadD1Panels = memoLoader(() => import('./d1_panels'));

/** B2-S3：`#compose` 去噪 / `#publish` 就绪徽标懒加载块（`view` 非空即就地挂载）。
 *  **挂载必须在被缓存的 promise 之外**：`#compose` 与 `#publish` 是两份视图、各一单例，
 *  每次视图进入都要执行 `mountColumnFocus(view)`（重复进入只刷新）。若把 mount 塞进被
 *  记忆化的 promise 内部，第二次传另一 view 会直接命中缓存 → 该视图的入口永不执行
 *  （B2-S3 判例：`#publish` 就绪徽标永不挂载）。装载失败走 `memoLoader` 清缓存可重试。 */
export const loadColumnComposeFocus = (view = ''): Promise<typeof import('./column_compose_focus')> =>
  loadComposeFocusMod().then((m) => {
    m.mountColumnFocus(view);
    return m;
  });

export function getViewDescriptor(id: string): StudioViewDescriptor | undefined {
  return STUDIO_VIEWS.find((v) => v.id === id);
}

export function listViewIds(): StudioViewId[] {
  return STUDIO_VIEWS.map((v) => v.id);
}

export const viewRegistry = Object.freeze({
  views: STUDIO_VIEWS,
  get: getViewDescriptor,
  listIds: listViewIds,
  loadMultimodalPanel,
  loadFeedbackPanel,
  loadBookDesk,
  loadDeconstructPanel,
  loadStagingTrayUI,
  loadBooksBridge,
  loadMaterialBooksPanel,
  loadPipelineBridge,
  loadContextBanners,
  loadColumnWorkbench,
  loadColumnComposeFocus,
  loadDesignWorkbench,
  loadD1Panels,
});
