/**
 * `#books` 现代 TS 主视图（Strangler Fig 迁移，设计闭环）：
 * - 非破坏式接管 `#view-books`（旧壳子元素加 `.ms-bk2-legacy-hidden` 隐藏，`?legacy_books=1` 或 `destroy()` 原样恢复）
 * - 独立懒 chunk（经 `d1_panels.ts` 按需加载，不进首屏 `app.js`）；书源导入弹窗为二级懒 chunk（`import('./import_modal')`）
 * - 4 Tab 完整闭环：搜索找书（含原生详情与工作流栏，零 MutationObserver）/ 本地书架 / 订阅与书源 / 🔬 拆书实验室
 * - 300ms 防抖 SSE 自动刷新（`job.done` 之 `book_export_txt` / `book_fetch` / `localbook_add` 与 `ms:books-changed`）
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import { on as sseOn, type SseHandler } from '../../core/sse';
import { loadDeconstructPanel } from '../views_registry';
import type { DeconstructPanelHandle, DeconstructPrefill } from '../deconstruct_panel';
import { createBooksApiClient, type BooksApiClient } from './api';
import { createBookDetail, type BookDetailHandle } from './detail';
import { handleLocalShelfAction, renderLocalShelfHtml } from './local_shelf';
import {
  BooksStore,
  deterministicCoverGradient,
  formatBookEngineError,
  isBooksRefreshJob,
  parseBooksHash,
  serializeBooksHash,
  type BooksTab,
} from './store';
import { handleSubsAction, renderSubsHtml } from './subs';
import './books.css';

export type BooksSseSubscribe = <T = Record<string, unknown>>(
  eventType: string,
  handler: SseHandler<T>,
) => () => void;

export interface BooksViewDeps {
  api?: BooksApiClient;
  syncHash?: boolean;
  sseOn?: BooksSseSubscribe;
  sseDebounceMs?: number;
  loadDecon?: typeof loadDeconstructPanel;
}

export interface BooksViewHandle {
  readonly root: HTMLElement;
  readonly store: BooksStore;
  refresh(opts?: { invalidate?: boolean }): Promise<void>;
  destroy(): void;
}

let activeHandle: BooksViewHandle | null = null;
let activeHost: HTMLElement | null = null;
let activePendingRefresh = false;

function isHostVisible(host: HTMLElement): boolean {
  if (!host.isConnected) return false;
  if (host.hidden) return false;
  if (host.style.display === 'none') return false;
  return true;
}

export function unmountBooksView(): void {
  if (activeHandle) {
    activeHandle.destroy();
    activeHandle = null;
    activeHost = null;
  }
}

export function mountBooksView(
  hostArg?: HTMLElement | null,
  deps: BooksViewDeps = {},
): BooksViewHandle | null {
  if (typeof document === 'undefined') return null;
  const host = hostArg ?? document.getElementById('view-books');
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

  // 非破坏式隐藏旧壳 DOM（destroy() 时原样恢复）
  const hiddenLegacyNodes: HTMLElement[] = [];
  Array.from(host.children).forEach((child) => {
    const el = child as HTMLElement;
    if (el.getAttribute('data-ms-bk2-root') === '1') return;
    if (!el.classList.contains('ms-bk2-legacy-hidden')) {
      el.classList.add('ms-bk2-legacy-hidden');
      hiddenLegacyNodes.push(el);
    }
  });

  const api = deps.api ?? createBooksApiClient();
  const syncHashEnabled = deps.syncHash !== false;
  const subscribeSse: BooksSseSubscribe = deps.sseOn ?? sseOn;
  const sseDebounceMs = Math.max(0, deps.sseDebounceMs ?? 300);
  const loadDecon = deps.loadDecon ?? loadDeconstructPanel;
  const store = new BooksStore();

  const root = document.createElement('div');
  root.className = 'ms-bk2';
  root.setAttribute('data-ms-bk2-root', '1');
  root.innerHTML =
    `<header class="ms-bk2-head">` +
    `<div class="ms-bk2-head-l">` +
    `<h1 class="ms-bk2-h1">书籍</h1>` +
    `<span class="ms-bk2-lamp" data-bk2-lamp><i></i><span data-bk2-lamp-t>检查书源引擎…</span></span>` +
    `<button type="button" class="btn btn-ghost" data-bk2-demo hidden>一键开启演示模式</button>` +
    `</div>` +
    `<nav class="ms-bk2-tabs" role="tablist" aria-label="书籍视图切换">` +
    `<button type="button" class="chip is-active" role="tab" data-bk2-tab="search">搜索找书</button>` +
    `<button type="button" class="chip" role="tab" data-bk2-tab="local">本地书架</button>` +
    `<button type="button" class="chip" role="tab" data-bk2-tab="subs">订阅与书源</button>` +
    `<button type="button" class="chip" role="tab" data-bk2-tab="decon">拆书实验室</button>` +
    `</nav>` +
    `</header>` +
    `<div class="ms-bk2-body"><div class="ms-bk2-inner">` +
    `<section data-bk2-pane="search">` +
    `<div data-bk2-search-wrap>` +
    `<form class="ms-bk2-search-bar" data-bk2-search-form>` +
    `<input id="bk-search-box" class="input ms-bk2-search-in" type="search" placeholder="输入书名或作者搜索（按 / 聚焦）…" data-bk2-search-in aria-label="搜索书籍">` +
    `<button type="submit" class="btn btn-primary" data-bk2-search-btn>搜索</button>` +
    `</form>` +
    `<div data-bk2-search-body style="margin-top:12px"></div>` +
    `</div>` +
    `<div data-bk2-detail-host hidden></div>` +
    `</section>` +
    `<section data-bk2-pane="local" hidden></section>` +
    `<section data-bk2-pane="subs" hidden></section>` +
    `<section data-bk2-pane="decon" hidden><div id="bk-deconstruct" data-bk2-decon-host></div></section>` +
    `</div></div>`;

  host.appendChild(root);

  const lampEl = root.querySelector<HTMLElement>('[data-bk2-lamp]')!;
  const lampTextEl = root.querySelector<HTMLElement>('[data-bk2-lamp-t]')!;
  const demoBtn = root.querySelector<HTMLButtonElement>('[data-bk2-demo]')!;
  const searchPane = root.querySelector<HTMLElement>('[data-bk2-pane="search"]')!;
  const searchWrap = root.querySelector<HTMLElement>('[data-bk2-search-wrap]')!;
  const searchForm = root.querySelector<HTMLFormElement>('[data-bk2-search-form]')!;
  const searchInput = root.querySelector<HTMLInputElement>('[data-bk2-search-in]')!;
  const searchBtn = root.querySelector<HTMLButtonElement>('[data-bk2-search-btn]')!;
  const searchBody = root.querySelector<HTMLElement>('[data-bk2-search-body]')!;
  const detailHost = root.querySelector<HTMLElement>('[data-bk2-detail-host]')!;
  const localPane = root.querySelector<HTMLElement>('[data-bk2-pane="local"]')!;
  const subsPane = root.querySelector<HTMLElement>('[data-bk2-pane="subs"]')!;
  const deconPane = root.querySelector<HTMLElement>('[data-bk2-pane="decon"]')!;
  const deconHost = root.querySelector<HTMLElement>('[data-bk2-decon-host]')!;

  let destroyed = false;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;
  let deconHandle: DeconstructPanelHandle | null = null;
  let lastDeconKey = '';
  let importModalHandle: { open(): void; close(): void; destroy(): void } | null = null;

  const syncUrlHash = (extra?: { localBookId?: string; sourceUrl?: string; bookUrl?: string; name?: string }): void => {
    if (!syncHashEnabled || typeof window === 'undefined') return;
    if (!window.location.hash.startsWith('#books')) return;
    const snap = store.getSnapshot();
    const target = serializeBooksHash({
      tab: snap.tab,
      search: snap.searchQuery,
      bookUrl: extra?.bookUrl ?? snap.activeBook?.bookUrl ?? '',
      sourceUrl: extra?.sourceUrl ?? snap.activeBook?.sourceUrl ?? '',
      name: extra?.name ?? snap.activeBook?.name ?? '',
      localBookId: extra?.localBookId ?? '',
    });
    if (window.location.hash !== target) {
      try {
        window.history.replaceState(null, '', target);
      } catch {
        // ignore sandbox replaceState restriction
      }
    }
  };

  const loadEngine = async (force = false): Promise<void> => {
    if (!force && store.isEngineFresh()) return;
    store.patch({ engineLoading: true });
    try {
      const eng = await api.getEngineStatus({ abortKey: 'bk2:engine' });
      if (destroyed) return;
      store.markEngineLoaded(eng);
    } catch (err) {
      if (destroyed || isAbortError(err)) return;
      store.patch({ engine: { status: 'absent', error: err instanceof Error ? err.message : String(err) }, engineLoading: false });
    }
  };

  const loadLocalBooks = async (force = false): Promise<void> => {
    if (!force && store.isLocalFresh()) return;
    store.patch({ localLoading: true, localError: '' });
    try {
      const res = await api.listLocalBooks({ abortKey: 'bk2:local' });
      if (destroyed) return;
      store.markLocalLoaded(res.books || []);
    } catch (err) {
      if (destroyed || isAbortError(err)) return;
      store.patch({ localLoading: false, localError: err instanceof Error ? err.message : String(err) });
    }
  };

  const loadSubs = async (force = false): Promise<void> => {
    if (!force && store.isSubsFresh()) return;
    store.patch({ subsLoading: true, subsError: '' });
    try {
      const res = await api.listSubs({ abortKey: 'bk2:subs' });
      if (destroyed) return;
      store.markSubsLoaded(res.subs || []);
    } catch (err) {
      if (destroyed || isAbortError(err)) return;
      store.patch({ subsLoading: false, subsError: err instanceof Error ? err.message : String(err) });
    }
  };

  const runSearch = async (key: string): Promise<void> => {
    const q = key.trim();
    store.patch({ searchQuery: q, activeBook: null });
    if (!q) {
      store.patch({ searchResults: [], searchTotal: 0, searchHasRun: false, searchError: '' });
      return;
    }
    syncUrlHash();
    store.patch({ searchLoading: true, searchError: '', searchHasRun: true });
    try {
      const res = await api.searchBooks(q, { abortKey: 'bk2:search' });
      if (destroyed) return;
      store.patch({
        searchResults: res.items || [],
        searchTotal: res.total ?? (res.items || []).length,
        searchLoading: false,
        searchError: '',
      });
    } catch (err) {
      if (destroyed || isAbortError(err)) return;
      store.patch({
        searchLoading: false,
        searchError: formatBookEngineError(err),
        searchResults: [],
      });
    }
  };

  const mountDeconIfNeeded = async (prefill?: DeconstructPrefill): Promise<void> => {
    const key = JSON.stringify(prefill || {});
    if (deconHandle && lastDeconKey === key && deconHost.childElementCount > 0) {
      deconHandle.refresh();
      return;
    }
    deconHandle?.destroy();
    deconHandle = null;
    lastDeconKey = key;
    try {
      const mod = await loadDecon();
      if (destroyed) return;
      deconHandle = mod.mountDeconstructPanel(deconHost, prefill ? { prefill } : undefined);
    } catch (err) {
      if (!destroyed) {
        deconHost.innerHTML = `<div class="ms-bk2-err">拆书实验室加载失败：${escHtml(err instanceof Error ? err.message : String(err))}</div>`;
      }
    }
  };

  const openDeconstructTab = (prefill: DeconstructPrefill): void => {
    store.patch({ tab: 'decon' });
    syncUrlHash({
      localBookId: prefill.localBookId,
      sourceUrl: prefill.sourceUrl,
      bookUrl: prefill.bookUrl,
      name: prefill.label,
    });
    void mountDeconIfNeeded(prefill);
  };

  const detailHandle: BookDetailHandle = createBookDetail(detailHost, {
    api,
    sseOn: subscribeSse,
    onBack: () => {
      store.patch({ activeBook: null });
      syncUrlHash();
    },
    onOpenDeconstruct: (t) => {
      openDeconstructTab({
        sourceKind: 'bookengine',
        sourceUrl: t.sourceUrl,
        bookUrl: t.bookUrl,
        label: t.name,
      });
    },
    onLocalShelfUpdated: () => {
      void loadLocalBooks(true);
    },
  });

  const openDetail = (target: { sourceUrl: string; bookUrl: string; name: string }): void => {
    store.patch({ tab: 'search', activeBook: target });
    syncUrlHash();
    void detailHandle.load(target);
  };

  const openImportModal = async (): Promise<void> => {
    if (!importModalHandle) {
      const mod = await import('./import_modal');
      if (destroyed) return;
      importModalHandle = mod.createImportModal(root, api, () => {
        void Promise.all([loadSubs(true), loadEngine(true)]);
      });
    }
    importModalHandle.open();
  };

  const renderSearchBody = (): void => {
    const snap = store.getSnapshot();
    if (snap.searchLoading) {
      searchBody.innerHTML = `<div class="ms-bk2-hint">正在跨书源检索「${escHtml(snap.searchQuery)}」…</div>`;
      return;
    }
    if (snap.searchError) {
      searchBody.innerHTML = `<div class="ms-bk2-err" role="alert">${escHtml(snap.searchError)}</div>`;
      return;
    }
    if (!snap.searchHasRun) {
      searchBody.innerHTML =
        `<div class="ms-bk2-empty">` +
        `<div class="ms-bk2-empty-t">搜索全网书源或管理本地书架</div>` +
        `<p class="ms-bk2-hint">输入书名/作者开始检索；点击结果可按卷勾选章节、打包收入素材库、导出整本 TXT 或直接送入拆书实验室。</p>` +
        `</div>`;
      return;
    }
    if (snap.searchResults.length === 0) {
      searchBody.innerHTML = `<div class="ms-bk2-empty"><div class="ms-bk2-empty-t">未找到匹配「${escHtml(snap.searchQuery)}」的书籍</div></div>`;
      return;
    }

    searchBody.innerHTML =
      `<div class="ms-bk2-hint" style="margin-bottom:8px">共找到 ${snap.searchTotal} 条结果</div>` +
      `<div class="ms-bk2-sgrid">${snap.searchResults
        .map((it, idx) => {
          const grad = deterministicCoverGradient(it.bookUrl || it.name);
          const cover = it.coverUrl
            ? `<img class="ms-bk2-scover" src="${escHtml(it.coverUrl)}" alt="${escHtml(it.name)}" loading="lazy">`
            : `<div class="ms-bk2-scover" style="background:${grad}">${escHtml((it.name || '书').slice(0, 6))}</div>`;
          return (
            `<article class="ms-bk2-scard" data-bk2-sidx="${idx}" role="button" tabindex="0">` +
            `${cover}` +
            `<div class="ms-bk2-sbody">` +
            `<h3 class="ms-bk2-stitle">${escHtml(it.name)}</h3>` +
            `<div class="ms-bk2-smeta">` +
            (it.author ? `<span>${escHtml(it.author)}</span>` : '') +
            (it.sourceName ? `<span>${escHtml(it.sourceName)}</span>` : '') +
            (it.wordCount ? `<span>${escHtml(String(it.wordCount))}</span>` : '') +
            `</div>` +
            (it.intro ? `<p class="ms-bk2-sintro">${escHtml(it.intro)}</p>` : '') +
            `</div>` +
            `</article>`
          );
        })
        .join('')}</div>`;
  };

  const renderFromSnapshot = (): void => {
    const snap = store.getSnapshot();

    // 1. Engine 3-state health lamp
    const eng = snap.engine;
    const st = eng?.mock || eng?.status === 'mock' ? 'mock' : eng?.status === 'ok' ? 'ok' : 'absent';
    lampEl.className = `ms-bk2-lamp is-${st}`;
    if (snap.engineLoading && !eng) {
      lampTextEl.textContent = '检查书源引擎…';
      demoBtn.hidden = true;
    } else if (st === 'ok') {
      lampTextEl.textContent = `书源引擎就绪${eng?.version ? ` v${eng.version}` : ''}`;
      demoBtn.hidden = true;
    } else if (st === 'mock') {
      lampTextEl.textContent = '演示模式（Mock 书源）';
      demoBtn.hidden = true;
    } else {
      lampTextEl.textContent = '书源引擎未连接';
      demoBtn.hidden = false;
    }

    // 2. Tabs
    root.querySelectorAll<HTMLElement>('[data-bk2-tab]').forEach((b) => {
      const on = b.getAttribute('data-bk2-tab') === snap.tab;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-selected', String(on));
    });

    searchPane.hidden = snap.tab !== 'search';
    localPane.hidden = snap.tab !== 'local';
    subsPane.hidden = snap.tab !== 'subs';
    deconPane.hidden = snap.tab !== 'decon';

    // 3. Active tab body
    if (snap.tab === 'search') {
      const hasDetail = Boolean(snap.activeBook);
      searchWrap.hidden = hasDetail;
      detailHost.hidden = !hasDetail;
      if (searchInput.value !== snap.searchQuery) searchInput.value = snap.searchQuery;
      searchBtn.disabled = snap.searchLoading;
      if (!hasDetail) renderSearchBody();
    } else if (snap.tab === 'local') {
      localPane.innerHTML = renderLocalShelfHtml(snap.localBooks, {
        loading: snap.localLoading,
        error: snap.localError,
      });
    } else if (snap.tab === 'subs') {
      subsPane.innerHTML = renderSubsHtml(snap.subs, {
        loading: snap.subsLoading,
        error: snap.subsError,
      });
    }
  };

  const unsubscribe = store.subscribe(renderFromSnapshot);

  const switchTab = (tab: BooksTab): void => {
    store.patch({ tab });
    syncUrlHash();
    if (tab === 'local') void loadLocalBooks();
    else if (tab === 'subs') void loadSubs();
    else if (tab === 'decon') void mountDeconIfNeeded();
  };

  const onRootClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement | null;
    if (!target) return;

    const tabBtn = target.closest<HTMLElement>('[data-bk2-tab]');
    if (tabBtn) {
      switchTab(tabBtn.getAttribute('data-bk2-tab') as BooksTab);
      return;
    }

    if (target.closest('[data-bk2-demo]')) {
      demoBtn.disabled = true;
      void api
        .enableDemoMode()
        .then(async () => {
          showToast('已开启演示模式', 'ok');
          await loadEngine(true);
        })
        .catch((err) => {
          showToast(`开启演示模式失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        })
        .finally(() => {
          demoBtn.disabled = false;
        });
      return;
    }

    const scard = target.closest<HTMLElement>('[data-bk2-sidx]');
    if (scard) {
      const idx = Number(scard.getAttribute('data-bk2-sidx'));
      const item = store.getSnapshot().searchResults[idx];
      if (item) {
        openDetail({ sourceUrl: item.sourceUrl, bookUrl: item.bookUrl, name: item.name });
      }
      return;
    }

    if (store.getSnapshot().tab === 'local' && localPane.contains(target)) {
      void handleLocalShelfAction(localPane, target, store.getSnapshot().localBooks, {
        api,
        onRefresh: () => loadLocalBooks(true),
        onOpenDeconstruct: (book) => {
          openDeconstructTab({
            sourceKind: 'local',
            localBookId: book.id,
            label: book.title || book.id,
          });
        },
      });
      return;
    }

    if (store.getSnapshot().tab === 'subs' && subsPane.contains(target)) {
      void handleSubsAction(subsPane, target, {
        api,
        onRefresh: () => loadSubs(true),
        onOpenImportModal: () => {
          void openImportModal();
        },
      });
    }
  };

  const onSearchSubmit = (ev: Event): void => {
    ev.preventDefault();
    void runSearch(searchInput.value);
  };

  const onKeydown = (ev: KeyboardEvent): void => {
    if (!isHostVisible(host) || ev.isComposing || ev.keyCode === 229) return;
    const t = ev.target as HTMLElement | null;
    const inEditable = Boolean(
      t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable),
    );
    if (ev.key === '/' && !ev.metaKey && !ev.ctrlKey && !ev.altKey && !inEditable) {
      if (store.getSnapshot().tab === 'search' && !store.getSnapshot().activeBook) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        searchInput.focus();
        searchInput.select();
      }
    }
  };

  const applyHash = (hash: string): void => {
    const parsed = parseBooksHash(hash);
    if (parsed.legacy) {
      unmountBooksView();
      return;
    }
    store.patch({ tab: parsed.tab });
    if (parsed.tab === 'local') {
      void loadLocalBooks();
    } else if (parsed.tab === 'subs') {
      void loadSubs();
    } else if (parsed.tab === 'decon') {
      const prefill: DeconstructPrefill | undefined = parsed.localBookId
        ? { sourceKind: 'local', localBookId: parsed.localBookId, label: parsed.name }
        : parsed.sourceUrl || parsed.bookUrl
          ? {
              sourceKind: 'bookengine',
              sourceUrl: parsed.sourceUrl,
              bookUrl: parsed.bookUrl,
              label: parsed.name,
            }
          : undefined;
      void mountDeconIfNeeded(prefill);
    } else if (parsed.bookUrl && parsed.sourceUrl) {
      openDetail({ sourceUrl: parsed.sourceUrl, bookUrl: parsed.bookUrl, name: parsed.name });
    } else if (parsed.search) {
      void runSearch(parsed.search);
    }
  };

  const onHashChange = (): void => {
    if (!window.location.hash.startsWith('#books')) return;
    applyHash(window.location.hash);
  };

  const scheduleSilentRefresh = (): void => {
    if (destroyed) return;
    if (!isHostVisible(host)) {
      activePendingRefresh = true;
      return;
    }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      sseTimer = null;
      if (destroyed || !isHostVisible(host)) return;
      store.invalidateSwr();
      const tab = store.getSnapshot().tab;
      void loadEngine(true);
      if (tab === 'local') void loadLocalBooks(true);
      else if (tab === 'subs') void loadSubs(true);
    }, sseDebounceMs);
  };

  const sseUnsubs: Array<() => void> = [
    subscribeSse('job.done', (data) => {
      if (isBooksRefreshJob(data)) scheduleSilentRefresh();
    }),
  ];

  const onBooksChanged = (): void => {
    scheduleSilentRefresh();
  };

  root.addEventListener('click', onRootClick);
  searchForm.addEventListener('submit', onSearchSubmit);
  document.addEventListener('keydown', onKeydown, true);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:books-changed', onBooksChanged);

  // 初始渲染与深链应用
  renderFromSnapshot();
  void loadEngine();
  const initHash = typeof window !== 'undefined' ? window.location.hash : '';
  if (initHash.startsWith('#books')) {
    applyHash(initHash);
  }

  const handle: BooksViewHandle = {
    root,
    store,
    async refresh(opts) {
      if (opts?.invalidate) store.invalidateSwr();
      const tab = store.getSnapshot().tab;
      await Promise.all([
        loadEngine(opts?.invalidate),
        tab === 'local' ? loadLocalBooks(opts?.invalidate) : Promise.resolve(),
        tab === 'subs' ? loadSubs(opts?.invalidate) : Promise.resolve(),
      ]);
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      if (sseTimer) clearTimeout(sseTimer);
      for (const unsub of sseUnsubs) unsub();
      unsubscribe();
      detailHandle.destroy();
      deconHandle?.destroy();
      importModalHandle?.destroy();
      root.removeEventListener('click', onRootClick);
      searchForm.removeEventListener('submit', onSearchSubmit);
      document.removeEventListener('keydown', onKeydown, true);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:books-changed', onBooksChanged);
      root.remove();
      for (const el of hiddenLegacyNodes) {
        el.classList.remove('ms-bk2-legacy-hidden');
      }
      if (activeHandle === handle) {
        activeHandle = null;
        activeHost = null;
        activePendingRefresh = false;
      }
    },
  };

  activeHandle = handle;
  activeHost = host;
  return handle;
}
