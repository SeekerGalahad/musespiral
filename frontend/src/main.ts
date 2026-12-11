/**
 * musespiral Studio modern frontend entry (Phase B1-2: TS Core + Lazy CM6 Shell).
 *
 * Dual-track Strangler Fig contract:
 * - Zero external URLs (all assets served from local studio/assets/dist/).
 * - `@codemirror/*` is NEVER statically imported here; it is lazily loaded via
 *   `loadCm6Module()` / `articleWorkbench.mount()` into `dist/chunks/editor-cm6-*.js`.
 * - Production wiring (Q4): installs `draftGuard` (beforeunload / pagehide /
 *   visibilitychange) and starts serialized `router` + SSE status tracking.
 * - Smoothly augments `window.__ms` without breaking legacy `assets/core.js`
 *   or `assets/src/main.js`.
 */

import * as api from './core/api';
import * as dom from './core/dom';
import { draftGuard } from './core/draft_guard';
import { router } from './core/router';
import * as sse from './core/sse';
import { stagingTray } from './core/staging_tray';
import { studioStore } from './core/store';
import * as workflowContext from './core/workflow_context';
import { articleWorkbench, loadCm6Module } from './views/article_workbench';
import {
  loadBookDesk,
  loadBooksBridge,
  loadColumnWorkbench,
  loadContextBanners,
  loadDeconstructPanel,
  loadFeedbackPanel,
  loadMaterialBooksPanel,
  loadMultimodalPanel,
  loadPipelineBridge,
  loadStagingTrayUI,
  viewRegistry,
} from './views/views_registry';

export interface MsDistBridge {
  readonly version: string;
  readonly ready: boolean;
  readonly api: typeof api;
  readonly dom: typeof dom;
  readonly sse: typeof sse;
  readonly store: typeof studioStore;
  readonly tray: typeof stagingTray;
  readonly workflowContext: typeof workflowContext;
  readonly router: typeof router;
  readonly draftGuard: typeof draftGuard;
  readonly workbench: typeof articleWorkbench;
  readonly views: typeof viewRegistry;
  readonly loadCm6: typeof loadCm6Module;
  readonly loadMultimodalPanel: typeof loadMultimodalPanel;
  readonly loadFeedbackPanel: typeof loadFeedbackPanel;
  readonly loadBookDesk: typeof loadBookDesk;
  readonly loadDeconstructPanel: typeof loadDeconstructPanel;
}

declare global {
  interface Window {
    __ms?: Record<string, unknown>;
    __msDist?: MsDistBridge;
  }
}

const distBridge: MsDistBridge = Object.freeze({
  version: 'b1-3',
  ready: true,
  api,
  dom,
  sse,
  store: studioStore,
  tray: stagingTray,
  workflowContext,
  router,
  draftGuard,
  workbench: articleWorkbench,
  views: viewRegistry,
  loadCm6: loadCm6Module,
  loadMultimodalPanel,
  loadFeedbackPanel,
  loadBookDesk,
  loadDeconstructPanel,
});

function bootDist(): void {
  if (typeof window === 'undefined') {
    return;
  }

  // Q4 落盘义务：生产入口真实安装 beforeunload / pagehide / visibilitychange 守卫
  draftGuard.install();
  void draftGuard.init();

  // 串行路由 + SSE 实时连接与状态同步至 store
  router.start();
  sse.connect();
  sse.onStatus((status) => {
    studioStore.setState({ sseStatus: status });
  });

  // 全局创作篮：顶栏角标同步 + 点击懒加载弹层
  stagingTray.installStorageSync();
  const syncTrayBadge = (): void => {
    const badge = document.getElementById('tray-badge');
    if (!badge) return;
    const n = stagingTray.count();
    badge.textContent = String(n);
    badge.hidden = n <= 0;
  };
  syncTrayBadge();
  stagingTray.subscribe(syncTrayBadge);
  document.getElementById('tray-btn')?.addEventListener('click', (e) => {
    e.stopPropagation();
    void loadStagingTrayUI().then((m) => m.toggleTrayPopover());
  });

  // 跨菜单工作流视图懒加载分派
  const dispatchViewWorkflow = (view: string): void => {
    if (view === 'books') {
      void loadBooksBridge().then((m) => m.mountBooksBridge());
    } else if (view === 'material') {
      void loadMaterialBooksPanel().then((m) => m.mountMaterialBooksPanel());
    } else if (view === 'plugin-run') {
      void loadPipelineBridge().then((m) => m.mountPipelineBridge());
    } else if (view === 'settings') {
      // Studio 2.0 Phase 1 §4.2-Lane4：设置控制台 2.0（懒 chunk；经典 .set-grid 只隐藏）
      void viewRegistry.loadD1Panels().then((p) => p.loadSettingsV2()).then((m) => m.mountSettingsV2());
    } else if (view === 'article') {
      void loadColumnWorkbench().then((m) => m.mountColumnWorkbench());
    } else if (view === 'compose' || view === 'publish') {
      // B2-S3：article 去噪 / 人设选单 / 入稿深链 / 发布队列就绪徽标
      void viewRegistry.loadColumnComposeFocus(view);
    }
    if (view === 'compose' || view === 'design' || view === 'book') {
      // B3-S2：多模工作台壳（single 模式原单图编辑器零回归）
      if (view === 'design') void viewRegistry.loadDesignWorkbench().then((m) => m.mountDesignWorkbench());
      if (workflowContext.parseWorkflowHash().from) {
        void loadContextBanners().then((m) => m.applyContextBannerForView(view));
      }
    }
    if (view === 'insight') {
      // B3-S4：选题雷达行「🧺 入篮」无侵入增强（幂等；雷达重渲染由块内观察器跟随）
      void loadFeedbackPanel().then((m) => m.enhanceInsightRadar());
    }
  };
  window.addEventListener('ms:view-enter', (ev) => {
    const detail = (ev as CustomEvent<{ view?: string }>).detail;
    if (detail?.view) dispatchViewWorkflow(detail.view);
  });
  dispatchViewWorkflow(workflowContext.parseWorkflowHash().view);

  window.__msDist = distBridge;
  if (window.__ms && typeof window.__ms === 'object') {
    window.__ms.dist = distBridge;
    window.__ms.sse = sse;
    window.__ms.draftGuard = draftGuard;
    window.__ms.workbench = articleWorkbench;
    window.__ms.views = viewRegistry;
  }

  window.dispatchEvent(
    new CustomEvent<MsDistBridge>('ms:dist-ready', { detail: distBridge }),
  );
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootDist, { once: true });
  } else {
    bootDist();
  }
}

export { distBridge, bootDist, loadCm6Module, articleWorkbench };
export default distBridge;
