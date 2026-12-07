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

export const STUDIO_VIEWS: readonly StudioViewDescriptor[] = Object.freeze([
  {
    id: 'sources',
    hash: '#sources',
    sectionId: 'view-sources',
    group: 'supply',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'material',
    hash: '#material',
    sectionId: 'view-material',
    group: 'supply',
    esmFeatures: ['sse-media', 'media-cancel'],
  },
  {
    id: 'books',
    hash: '#books',
    sectionId: 'view-books',
    group: 'supply',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'prompts',
    hash: '#prompts',
    sectionId: 'view-prompts',
    group: 'supply',
    esmFeatures: ['sse-media'],
  },
  {
    id: 'design',
    hash: '#design',
    sectionId: 'view-design',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-media', 'xhs-deck'],
  },
  {
    id: 'compose',
    hash: '#compose',
    sectionId: 'view-compose',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-jobs'],
  },
  {
    id: 'publish',
    hash: '#publish',
    sectionId: 'view-publish',
    group: 'publish',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'article',
    hash: '#article',
    sectionId: 'view-article',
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
    hash: '#insight',
    sectionId: 'view-insight',
    group: 'insight',
    esmFeatures: ['feedback-import'],
  },
  {
    id: 'plugins',
    hash: '#plugins',
    sectionId: 'view-plugins',
    group: 'tools',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'plugin-run',
    hash: '#plugin-run',
    sectionId: 'view-plugin-run',
    group: 'tools',
    esmFeatures: ['sse-jobs'],
  },
  {
    id: 'settings',
    hash: '#settings',
    sectionId: 'view-settings',
    group: 'system',
    esmFeatures: ['sse-status'],
  },
  {
    id: 'reader',
    hash: '#reader',
    sectionId: 'view-reader',
    group: 'supply',
    esmFeatures: ['router-gen'],
  },
  {
    // Tier C F0（2026-12-04）：#book 书稿视图——书架 + 三栏写作台。写作台本体
    // （book_desk 块）懒加载，经典壳只背路由/书架/三对话框。
    id: 'book',
    hash: '#book',
    sectionId: 'view-book',
    group: 'transform',
    esmFeatures: ['draft-guard', 'sse-jobs'],
  },
]);

type MultimodalPanelModule = typeof import('./multimodal_panel');
type FeedbackPanelModule = typeof import('./feedback_panel');
type BookDeskModule = typeof import('./book_desk');
type DeconstructPanelModule = typeof import('./deconstruct_panel');

let cachedMultimodalMod: Promise<MultimodalPanelModule> | null = null;
let cachedFeedbackMod: Promise<FeedbackPanelModule> | null = null;
let cachedBookDeskMod: Promise<BookDeskModule> | null = null;
let cachedDeconstructMod: Promise<DeconstructPanelModule> | null = null;

export function loadMultimodalPanel(): Promise<MultimodalPanelModule> {
  if (!cachedMultimodalMod) {
    cachedMultimodalMod = import('./multimodal_panel');
  }
  return cachedMultimodalMod;
}

export function loadFeedbackPanel(): Promise<FeedbackPanelModule> {
  if (!cachedFeedbackMod) {
    cachedFeedbackMod = import('./feedback_panel');
  }
  return cachedFeedbackMod;
}

/** Tier C F0/F2：#book 写作台懒加载块（缓存 Promise、失败清缓存可重试，同上两款）。
 *  F2（04 §6.1 体积门）：右栏页签拆成独立块 book_panels，与本块同批 Promise.all
 *  装载——不改用户感知的装载时机，只改构建切分（book_desk 块 gzip ≤ 24,576B）。 */
export function loadBookDesk(): Promise<BookDeskModule> {
  if (!cachedBookDeskMod) {
    cachedBookDeskMod = Promise.all([import('./book_desk'), import('./book_panels')]).then(
      ([desk]) => desk,
    );
  }
  return cachedBookDeskMod;
}

/** 拆书实验室（拆书设计 §7.1 M2）：#books 内「拆书」面板懒加载块。
 *  不新建视图（视图仍 14）；与 multimodal_panel 同款——进面板才装载。 */
export function loadDeconstructPanel(): Promise<DeconstructPanelModule> {
  if (!cachedDeconstructMod) {
    cachedDeconstructMod = import('./deconstruct_panel');
  }
  return cachedDeconstructMod;
}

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
});
