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
  | 'reader';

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
]);

type MultimodalPanelModule = typeof import('./multimodal_panel');
type FeedbackPanelModule = typeof import('./feedback_panel');

let cachedMultimodalMod: Promise<MultimodalPanelModule> | null = null;
let cachedFeedbackMod: Promise<FeedbackPanelModule> | null = null;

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
});
