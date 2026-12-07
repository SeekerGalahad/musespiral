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
import { studioStore } from './core/store';
import { articleWorkbench, loadCm6Module } from './views/article_workbench';
import {
  loadBookDesk,
  loadDeconstructPanel,
  loadFeedbackPanel,
  loadMultimodalPanel,
  viewRegistry,
} from './views/views_registry';

export interface MsDistBridge {
  readonly version: string;
  readonly ready: boolean;
  readonly api: typeof api;
  readonly dom: typeof dom;
  readonly sse: typeof sse;
  readonly store: typeof studioStore;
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
