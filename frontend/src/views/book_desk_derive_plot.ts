/**
 * #book 写作台 · F3 衍生页签懒加载与情节矩阵入口子模块（从 book_desk.ts 拆出，ENG-02）。
 */

import { qs } from '../core/dom';
import type { SceneSpanView } from './book_beats';
import type { BookDeriveHandle } from './book_derive';
import type { PanelFaceState } from './book_panels';
import {
  el,
  type BookDeskOptions,
  type BookRoute,
  type BookTreeNode,
  type BookViewPayload,
} from './book_desk_types';

type DeriveModule = typeof import('./book_derive');
let cachedDerive: Promise<DeriveModule> | null = null;
function loadDeriveModule(): Promise<DeriveModule> {
  if (!cachedDerive) {
    cachedDerive = import('./book_derive');
    cachedDerive.catch(() => {
      cachedDerive = null;
    });
  }
  return cachedDerive;
}

export interface DeriveAndPlotDeps {
  slug: string;
  route: BookRoute;
  hosts: BookDeskOptions['hosts'];
  msg: BookDeskOptions['msg'];
  faces: PanelFaceState;
  isDestroyed: () => boolean;
  getBook: () => BookViewPayload | null;
  getCurNodeId: () => string;
  getCurStatus: () => string;
  getScenes: () => SceneSpanView[];
  loadBook: () => Promise<BookViewPayload>;
  loadFace: (tab: 'codex' | 'hooks' | 'props') => Promise<void>;
  flatChapters: () => BookTreeNode[];
  openNode: (id: string) => Promise<void>;
  paintPanel: () => void;
}

export function createDeriveAndPlotOps(deps: DeriveAndPlotDeps) {
  let deriveHandle: BookDeriveHandle | null = null;
  let deriveLoading = false;
  let deriveErr = '';
  let deriveBadge = 0;

  async function ensureDerivePanel(body: HTMLElement): Promise<void> {
    if (!deps.slug) return;
    if (deriveHandle) {
      deriveHandle.attach(body);
      deriveHandle.setContext(deps.getCurNodeId(), deps.getCurStatus() === 'locked');
      await deriveHandle.refresh();
      return;
    }
    if (deriveLoading) return;
    deriveLoading = true;
    try {
      const mod = await loadDeriveModule();
      if (deps.isDestroyed()) return;
      deriveHandle = await mod.mountBookDerive({
        host: body,
        dialog: deps.hosts.dialog,
        slug: deps.slug,
        nodeId: deps.getCurNodeId(),
        locked: deps.getCurStatus() === 'locked',
        msg: (text, kind, action) => deps.msg(text, kind, action),
      });
      deriveBadge = 0;
      if ((deps.route.tab || 'scene') === 'derive') {
        const now = qs<HTMLElement>('[role="tabpanel"]', deps.hosts.panel);
        if (now && now !== body) {
          deriveHandle.attach(now);
          await deriveHandle.refresh();
        }
      }
    } catch (err) {
      if (deps.isDestroyed()) return;
      deriveErr = err instanceof Error ? err.message : '未知错误';
      const row = el('p', { className: 'bk-panel-note' }, `衍生块装载失败：${deriveErr}`);
      const retry = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
      retry.addEventListener('click', () => {
        deriveErr = '';
        deriveHandle = null;
        deps.paintPanel();
      });
      row.appendChild(retry);
      body.appendChild(row);
    } finally {
      deriveLoading = false;
    }
  }

  function paintDeriveBadge(): void {
    const tabBtn = qs('[data-tab="derive"]', deps.hosts.panel);
    if (!tabBtn) return;
    const n = deriveHandle ? deriveHandle.pendingFrames() : deriveBadge;
    let badge = qs('.bk-tab-n', tabBtn);
    if (n > 0) {
      if (!badge) {
        badge = el('span', { className: 'bk-tab-n' }, '');
        tabBtn.appendChild(badge);
      }
      badge.textContent = String(n > 99 ? 99 : n);
    } else if (badge) {
      badge.remove();
    }
  }

  function onKeyframeReady(p: Record<string, unknown>): void {
    if (deriveHandle) deriveHandle.keyframeReady(p);
    else deriveBadge += 1;
    paintDeriveBadge();
  }

  function onAudiobookProgress(p: Record<string, unknown>): void {
    if (deriveHandle) deriveHandle.audiobookProgress(p);
  }

  function refreshDerive(): void {
    if (deriveHandle) void deriveHandle.refresh();
  }

  function destroyDerive(): void {
    if (deriveHandle) {
      deriveHandle.destroy();
      deriveHandle = null;
    }
  }

  function createPlotMatrixHandler(plotBtn: HTMLButtonElement | null): () => void {
    return () => {
      void import('./book_plot_matrix').then((m) => m.openPlotMatrix({
        dialog: deps.hosts.dialog,
        slug: deps.slug,
        returnFocus: plotBtn,
        onJumpNode: (id) => {
          void deps.openNode(id);
          qs<HTMLElement>('#bk-editor')?.focus();
        },
        load: async () => {
          if (deps.isDestroyed()) throw new Error('写作台已关闭');
          if (!deps.getBook()) await deps.loadBook();
          if (deps.isDestroyed()) throw new Error('写作台已关闭');
          if (deps.faces.codex.state === 'err') deps.faces.codex.state = 'idle';
          if (deps.faces.hooks.state === 'err') deps.faces.hooks.state = 'idle';
          if (deps.faces.codex.state !== 'ok') await deps.loadFace('codex');
          if (deps.faces.hooks.state !== 'ok') await deps.loadFace('hooks');
          if (deps.isDestroyed()) throw new Error('写作台已关闭');
          const chapters = deps.flatChapters();
          const curNodeId = deps.getCurNodeId();
          const at = chapters.findIndex((n) => n.id === curNodeId);
          const warnings: string[] = [];
          if (chapters.length && deps.faces.codex.state !== 'ok') warnings.push('人物与地点未载入，伏笔仍可用');
          if (chapters.length && deps.faces.hooks.state !== 'ok') warnings.push('伏笔未载入，人物与地点仍可用');
          const book = deps.getBook();
          return {
            nodes: (book && book.tree) || [],
            cards: deps.faces.codex.cards,
            hooks: (deps.faces.hooks.data && deps.faces.hooks.data.hooks) || [],
            scenes: deps.getScenes(),
            currentNodeId: curNodeId,
            currentChapter: at >= 0 ? at + 1 : chapters.length,
            warnings,
          };
        },
      })).catch((err: unknown) => {
        if (!deps.isDestroyed()) {
          deps.msg(`情节矩阵装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
        }
      });
    };
  }

  return {
    ensureDerivePanel,
    paintDeriveBadge,
    onKeyframeReady,
    onAudiobookProgress,
    refreshDerive,
    destroyDerive,
    createPlotMatrixHandler,
  };
}
