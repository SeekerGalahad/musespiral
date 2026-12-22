/**
 * `#material` 专业工作台主视图（方案 B 定稿版）：
 * - 单行 48px Command Header + 恒定两栏主壳 + 右侧 540px 非模态悬浮 Reading Folio 抽屉
 * - 默认 `card`（3 列定高卡片）+ `tab='inbox'`（待分诊），支持 `列表 / 画廊 / 按书` 自由切换
 * - 显式全选 + 悬浮 Selection Dock（AI 综合 / 流水线 / 创作篮 / 批量已读 / 批量删除）
 * - `J / K / X / S / E / Space / B / W / [` 全键盘分诊 + SSE 静默增量刷新 + 无损旧壳回退
 */

import { on as sseOn, type SseHandler } from '../../core/sse';
import { createMaterialApiClient, type MaterialApiClient } from './api';
import { createMaterialDataLoader } from './data_loader';
import { createMaterialDrawer, type MaterialDrawerHandle } from './drawer';
import { createMaterialClickHandler, createMaterialKeydownHandler } from './events';
import { buildContextMenuHtml, buildMaterialShellHtml, renderMaterialSnapshot } from './list_view';
import { renderDisplayEntry } from './row';
import {
  MaterialStore,
  parseMaterialHash,
  serializeMaterialHash,
  type DisplayEntry,
  type MaterialSortMode,
} from './store';
import { createVirtualList, type VirtualListHandle } from './virtual_list';
import './material.css';

export type MaterialSseSubscribe = <T = Record<string, unknown>>(
  eventType: string,
  handler: SseHandler<T>,
) => () => void;

export interface MaterialViewDeps {
  api?: MaterialApiClient;
  syncHash?: boolean;
  sseOn?: MaterialSseSubscribe;
  sseDebounceMs?: number;
}

export interface MaterialViewHandle {
  readonly root: HTMLElement;
  readonly store: MaterialStore;
  refresh(opts?: { invalidate?: boolean }): Promise<void>;
  destroy(): void;
}

const MATERIAL_REFRESH_JOB_KINDS = new Set([
  'ingest', 'book_fetch', 'clip', 'crawl', 'fetch', 'plugin_pipeline',
  'agent_run', 'deconstruct', 'material_import', 'topic_radar',
]);

export function isMaterialRefreshJob(data: Record<string, unknown> | null | undefined): boolean {
  if (!data || typeof data !== 'object') return true;
  const nestedJob = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
  const kind = String(data.kind ?? nestedJob?.kind ?? '').trim().toLowerCase();
  if (!kind) return true;
  return MATERIAL_REFRESH_JOB_KINDS.has(kind);
}

const MATERIAL_SSE_EVENTS: readonly string[] = [
  'media.done', 'media.tree_updated', 'material.created',
  'material.updated', 'material.deleted', 'system.resync_required',
];

type MediaModalsModule = typeof import('./media_modals');

let activeHandle: MaterialViewHandle | null = null;
let activeHost: HTMLElement | null = null;
let activePendingRefresh = false;

function isHostVisible(host: HTMLElement): boolean {
  if (!host.isConnected || host.hidden) return false;
  if (host.id === 'view-material' && !host.classList.contains('is-active') && host.style.display === 'none') {
    return false;
  }
  return true;
}

export function unmountMaterialView(): void {
  if (activeHandle) {
    activeHandle.destroy();
    activeHandle = null;
    activeHost = null;
  }
}

export function mountMaterialView(
  hostArg?: HTMLElement | null,
  deps: MaterialViewDeps = {},
): MaterialViewHandle | null {
  if (typeof document === 'undefined') return null;
  const host = hostArg ?? document.getElementById('view-material');
  if (!host) return null;

  if (activeHandle && activeHost === host && activeHandle.root.isConnected) {
    const needInvalidate = activePendingRefresh;
    activePendingRefresh = false;
    void activeHandle.refresh(needInvalidate ? { invalidate: true } : undefined);
    return activeHandle;
  }
  if (activeHandle) {
    activeHandle.destroy();
    activeHandle = null;
    activeHost = null;
  }

  const hiddenLegacyNodes: HTMLElement[] = [];
  host.querySelectorAll<HTMLElement>(':scope > .view-head, :scope > .mat-layout').forEach((el) => {
    if (!el.classList.contains('ms-mat2-legacy-hidden')) {
      el.classList.add('ms-mat2-legacy-hidden');
      hiddenLegacyNodes.push(el);
    }
  });

  const api = deps.api ?? createMaterialApiClient();
  const syncHashEnabled = deps.syncHash !== false;
  const store = new MaterialStore();

  const root = document.createElement('div');
  root.className = 'ms-mat2';
  root.setAttribute('data-ms-mat2-root', '1');
  root.innerHTML = buildMaterialShellHtml();

  host.appendChild(root);

  const scopeTitleEl = root.querySelector<HTMLElement>('[data-m2-scope-t]')!;
  const subEl = root.querySelector<HTMLElement>('[data-m2-sub]')!;
  const posEl = root.querySelector<HTMLElement>('[data-m2-pos]')!;
  const gridEl = root.querySelector<HTMLElement>('[data-m2-grid]')!;
  const railEl = root.querySelector<HTMLElement>('[data-m2-rail-host]')!;
  const searchEl = root.querySelector<HTMLInputElement>('[data-m2-search]')!;
  const typeEl = root.querySelector<HTMLSelectElement>('[data-m2-type]')!;
  const sortEl = root.querySelector<HTMLSelectElement>('[data-m2-sort]')!;
  const selAllEl = root.querySelector<HTMLInputElement>('[data-m2-sel-all]')!;
  const chipsEl = root.querySelector<HTMLElement>('[data-m2-chips]')!;
  const shintEl = root.querySelector<HTMLElement>('[data-m2-shint]')!;
  const selBarEl = root.querySelector<HTMLElement>('[data-m2-selbar]')!;
  const selCountEl = root.querySelector<HTMLElement>('[data-m2-sel-count]')!;
  const uploadTrayEl = root.querySelector<HTMLElement>('[data-m2-upload-tray]')!;
  const importPopEl = root.querySelector<HTMLElement>('[data-m2-import-pop]')!;
  const skelEl = root.querySelector<HTMLElement>('[data-m2-skel]')!;
  const errEl = root.querySelector<HTMLElement>('[data-m2-err]')!;
  const emptyEl = root.querySelector<HTMLElement>('[data-m2-empty]')!;
  const vlistHost = root.querySelector<HTMLElement>('[data-m2-vlist]')!;
  const booksHost = root.querySelector<HTMLElement>('[data-m2-books]')!;
  const drawerEl = root.querySelector<HTMLElement>('[data-m2-drawer]')!;
  const menuEl = root.querySelector<HTMLElement>('[data-m2-menu]')!;
  const kbdModalEl = root.querySelector<HTMLElement>('[data-m2-kbd-modal]')!;
  const fileInput = root.querySelector<HTMLInputElement>('[data-m2-file-in]')!;

  let destroyed = false;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;
  let mediaModPromise: Promise<MediaModalsModule> | null = null;
  let lightboxHandle: ReturnType<MediaModalsModule['createLightbox']> | null = null;
  let railCollapsed = false;
  let wideFolio = false;
  let showAllSources = false;
  let showAllTags = false;
  let batchDeleteArmed = false;
  const sseDebounceMs = Math.max(0, deps.sseDebounceMs ?? 300);
  const subscribeSse: MaterialSseSubscribe = deps.sseOn ?? sseOn;

  const loadMediaModals = (): Promise<MediaModalsModule> => {
    if (!mediaModPromise) mediaModPromise = import('./media_modals');
    return mediaModPromise;
  };

  const closeContextMenu = (): void => {
    menuEl.hidden = true;
    menuEl.innerHTML = '';
  };

  const syncUrlHash = (): void => {
    if (!syncHashEnabled || typeof window === 'undefined') return;
    if (!window.location.hash.startsWith('#material')) return;
    const snap = store.getSnapshot();
    const target = serializeMaterialHash(snap.filter, snap.drawerId);
    if (window.location.hash !== target) {
      try { window.history.replaceState(null, '', target); } catch { /* ignore */ }
    }
  };

  const { loadFacets, loadList, loadMore, handleTriage, handleDelete, handleDraft } = createMaterialDataLoader({
    api,
    store,
    booksHost,
    isDestroyed: () => destroyed,
    getDrawer: () => drawer,
    syncUrlHash,
  });

  const openLightbox = async (id: string): Promise<void> => {
    const mod = await loadMediaModals();
    if (destroyed) return;
    if (!lightboxHandle) lightboxHandle = mod.createLightbox(root);
    const images = store.getSnapshot().items.filter((m) => m.type === 'image');
    const pool = images.length ? images : store.findById(id) ? [store.findById(id)!] : [];
    if (!pool.length) return;
    lightboxHandle.open(id, pool);
  };

  const openDrawer = (id: string): void => {
    if (!id) return;
    store.setDrawer(id);
    store.setFocus(id);
    syncUrlHash();
    void drawer.open(id);
  };

  const drawer: MaterialDrawerHandle = createMaterialDrawer(drawerEl, {
    api,
    getCollections: () => store.getSnapshot().facets?.collections ?? [],
    onClose: () => {
      wideFolio = false;
      gridEl.classList.remove('is-wide-folio');
      store.setDrawer('');
      syncUrlHash();
    },
    onSelectMaterial: (id) => openDrawer(id),
    onTriage: handleTriage,
    onDelete: handleDelete,
    onFilterTag: (tag) => {
      store.setFilter({ tag, tab: 'all' });
      syncUrlHash();
      void loadList();
    },
    onOpenLightbox: (id) => { void openLightbox(id); },
    onDraft: handleDraft,
    onCollectionChanged: async () => { await loadFacets(); },
    onRefined: async (mat) => {
      await Promise.all([loadFacets(), loadList({ invalidate: true })]);
      if (mat?.id) openDrawer(mat.id);
    },
    onToggleWide: () => {
      wideFolio = !wideFolio;
      gridEl.classList.toggle('is-wide-folio', wideFolio);
      return wideFolio;
    },
  });

  const vlist: VirtualListHandle<DisplayEntry> = createVirtualList<DisplayEntry>({
    container: vlistHost,
    renderRow: (entry) => {
      const snap = store.getSnapshot();
      return renderDisplayEntry(entry, {
        selectedSet: new Set(snap.selectedIds),
        drawerId: snap.drawerId,
        focusId: snap.focusId,
        viewMode: snap.filter.viewMode,
      });
    },
    onLoadMore: () => { void loadMore(); },
  });

  const domRefs = {
    root, scopeTitleEl, subEl, posEl, gridEl, railEl, searchEl, typeEl, sortEl,
    selAllEl, chipsEl, shintEl, selBarEl, selCountEl, skelEl, errEl, emptyEl, vlistHost, booksHost,
  };

  const renderFromSnapshot = (): void => {
    renderMaterialSnapshot(store.getSnapshot(), domRefs, vlist, {
      railCollapsed, wideFolio, showAllSources, showAllTags, batchDeleteArmed,
    });
  };

  const unsubscribe = store.subscribe(renderFromSnapshot);

  const openContextMenu = (anchor: HTMLElement, id: string): void => {
    const m = store.findById(id);
    if (!m) return;
    menuEl.innerHTML = buildContextMenuHtml(m);
    const rect = anchor.getBoundingClientRect();
    const rootRect = root.getBoundingClientRect();
    menuEl.style.top = `${Math.max(8, rect.bottom - rootRect.top + 4)}px`;
    menuEl.style.right = `${Math.max(8, rootRect.right - rect.right)}px`;
    menuEl.hidden = false;
  };

  const handleUploadFiles = async (files: File[]): Promise<void> => {
    if (!files.length) return;
    const mod = await loadMediaModals();
    if (destroyed) return;
    mod.openUploadTray(uploadTrayEl, files, api, async () => {
      await Promise.all([loadFacets(), loadList({ invalidate: true })]);
    });
  };

  const eventsCtx = {
    host, root, gridEl, searchEl, importPopEl, menuEl, kbdModalEl, fileInput,
    api, store, drawer, vlist, isHostVisible,
    isDestroyed: () => destroyed,
    isLightboxOpen: () => Boolean(lightboxHandle?.isOpen()),
    getRailCollapsed: () => railCollapsed,
    setRailCollapsed: (v: boolean) => { railCollapsed = v; },
    getWideFolio: () => wideFolio,
    setWideFolio: (v: boolean) => { wideFolio = v; },
    setShowAllSources: (v: boolean) => { showAllSources = v; },
    setShowAllTags: (v: boolean) => { showAllTags = v; },
    isBatchDeleteArmed: () => batchDeleteArmed,
    setBatchDeleteArmed: (v: boolean) => { batchDeleteArmed = v; },
    loadMediaModals, loadFacets, loadList, handleTriage, handleDelete, handleDraft,
    openDrawer, openLightbox, openContextMenu, closeContextMenu, syncUrlHash,
    repaint: renderFromSnapshot,
  };

  const onRootClick = createMaterialClickHandler(eventsCtx);
  const onKeydown = createMaterialKeydownHandler(eventsCtx);

  const onSelectAll = (): void => {
    const snap = store.getSnapshot();
    if (selAllEl.checked) store.selectMany(snap.items.map((m) => m.id));
    else store.clearSelection();
  };
  const onSearchInput = (): void => {
    store.setFilter({ query: searchEl.value });
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { void loadList(); }, 200);
  };
  const onTypeChange = (): void => { store.setFilter({ type: typeEl.value }); syncUrlHash(); void loadList(); };
  const onSortChange = (): void => { store.setFilter({ sort: sortEl.value as MaterialSortMode }); void loadList(); };
  const onFileInputChange = (): void => {
    const files = Array.from(fileInput.files ?? []);
    fileInput.value = '';
    void handleUploadFiles(files);
  };
  const onDragOver = (ev: DragEvent): void => {
    if (ev.dataTransfer?.types?.includes('Files')) { ev.preventDefault(); root.classList.add('is-dragover'); }
  };
  const onDragLeave = (ev: DragEvent): void => { if (ev.target === root) root.classList.remove('is-dragover'); };
  const onDrop = (ev: DragEvent): void => {
    root.classList.remove('is-dragover');
    const files = Array.from(ev.dataTransfer?.files ?? []);
    if (!files.length) return;
    ev.preventDefault();
    void handleUploadFiles(files);
  };
  const onPaste = (ev: ClipboardEvent): void => {
    if (!isHostVisible(host)) return;
    const files = Array.from(ev.clipboardData?.files ?? []);
    if (!files.length) return;
    ev.preventDefault();
    void handleUploadFiles(files);
  };

  const applyHash = (hash: string): { shouldLoad: boolean } => {
    const parsed = parseMaterialHash(hash);
    if (parsed.legacy) { unmountMaterialView(); return { shouldLoad: false }; }
    if (Object.keys(parsed.filter).length) store.setFilter(parsed.filter);
    if (parsed.focusId) store.setFocus(parsed.focusId);
    if (parsed.drawerId && parsed.drawerId !== drawer.currentId()) openDrawer(parsed.drawerId);
    return { shouldLoad: true };
  };
  const onHashChange = (): void => {
    if (!window.location.hash.startsWith('#material')) return;
    const res = applyHash(window.location.hash);
    if (res.shouldLoad) void loadList();
  };

  const scheduleSilentRefresh = (): void => {
    if (destroyed) return;
    if (!isHostVisible(host)) { activePendingRefresh = true; return; }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      sseTimer = null;
      if (destroyed || !isHostVisible(host)) return;
      void Promise.all([loadFacets(), loadList({ invalidate: true })]);
    }, sseDebounceMs);
  };

  const sseUnsubs: Array<() => void> = [
    subscribeSse('job.done', (data) => { if (isMaterialRefreshJob(data)) scheduleSilentRefresh(); }),
    ...MATERIAL_SSE_EVENTS.map((evName) => subscribeSse(evName, () => scheduleSilentRefresh())),
  ];
  const onMaterialsChanged = (): void => scheduleSilentRefresh();

  root.addEventListener('click', onRootClick);
  selAllEl.addEventListener('change', onSelectAll);
  searchEl.addEventListener('input', onSearchInput);
  typeEl.addEventListener('change', onTypeChange);
  sortEl.addEventListener('change', onSortChange);
  fileInput.addEventListener('change', onFileInputChange);
  root.addEventListener('dragover', onDragOver);
  root.addEventListener('dragleave', onDragLeave);
  root.addEventListener('drop', onDrop);
  document.addEventListener('paste', onPaste);
  document.addEventListener('keydown', onKeydown, true);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:materials-changed', onMaterialsChanged);

  const initHash = typeof window !== 'undefined' ? window.location.hash : '';
  const initParsed = initHash.startsWith('#material') ? parseMaterialHash(initHash) : null;
  if (initParsed && Object.keys(initParsed.filter).length) store.setFilter(initParsed.filter);
  if (initParsed?.focusId) store.setFocus(initParsed.focusId);

  renderFromSnapshot();
  void Promise.all([loadFacets(), loadList()]);
  if (initParsed?.drawerId) openDrawer(initParsed.drawerId);

  const handle: MaterialViewHandle = {
    root,
    store,
    async refresh(opts) { await Promise.all([loadFacets(), loadList(opts)]); },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      if (searchTimer) clearTimeout(searchTimer);
      if (sseTimer) clearTimeout(sseTimer);
      for (const unsub of sseUnsubs) unsub();
      unsubscribe();
      vlist.destroy();
      drawer.destroy();
      lightboxHandle?.destroy();
      root.removeEventListener('click', onRootClick);
      selAllEl.removeEventListener('change', onSelectAll);
      searchEl.removeEventListener('input', onSearchInput);
      typeEl.removeEventListener('change', onTypeChange);
      sortEl.removeEventListener('change', onSortChange);
      fileInput.removeEventListener('change', onFileInputChange);
      root.removeEventListener('dragover', onDragOver);
      root.removeEventListener('dragleave', onDragLeave);
      root.removeEventListener('drop', onDrop);
      if (typeof document !== 'undefined') {
        document.removeEventListener('paste', onPaste);
        document.removeEventListener('keydown', onKeydown, true);
      }
      if (typeof window !== 'undefined') {
        window.removeEventListener('hashchange', onHashChange);
        window.removeEventListener('ms:materials-changed', onMaterialsChanged);
      }
      root.remove();
      for (const el of hiddenLegacyNodes) el.classList.remove('ms-mat2-legacy-hidden');
      if (activeHandle === handle) { activeHandle = null; activeHost = null; activePendingRefresh = false; }
    },
  };

  activeHandle = handle;
  activeHost = host;
  return handle;
}
