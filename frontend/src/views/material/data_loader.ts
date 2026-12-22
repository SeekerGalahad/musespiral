/**
 * `#material` 数据加载与写操作封装（facets / list / loadMore / triage / delete / draft）。
 */

import { isAbortError } from '../../core/api';
import { showToast } from '../../core/dom';
import { renderMaterialBooksView } from '../material_books_panel';
import type { MaterialApiClient, MaterialItem, MaterialTriage } from './api';
import type { MaterialDrawerHandle } from './drawer';
import { syncGlobalUnreadBadge } from './rail';
import {
  applyClientFilterAndSort,
  buildApiParamsFromFilter,
  effectiveSearchMode,
  filterSignature,
  resolveTriageUnread,
  type MaterialStore,
} from './store';

export interface MaterialDataLoaderDeps {
  api: MaterialApiClient;
  store: MaterialStore;
  booksHost: HTMLElement;
  isDestroyed: () => boolean;
  getDrawer: () => MaterialDrawerHandle;
  syncUrlHash: () => void;
}

export interface MaterialDataLoader {
  loadFacets(): Promise<void>;
  loadList(opts?: { invalidate?: boolean }): Promise<void>;
  loadMore(): Promise<void>;
  handleTriage(id: string, changes: Partial<MaterialTriage>): Promise<void>;
  handleDelete(id: string): Promise<void>;
  handleDraft(uri: string): Promise<void>;
}

export function createMaterialDataLoader(deps: MaterialDataLoaderDeps): MaterialDataLoader {
  const { api, store, booksHost, isDestroyed, getDrawer, syncUrlHash } = deps;
  let lastBooksQueryKey = '';

  const loadFacets = async (): Promise<void> => {
    store.beginFacetsLoad();
    try {
      const data = await api.fetchFacets({ abortKey: 'mat2:facets' });
      if (isDestroyed()) return;
      store.commitFacets(data);
      syncGlobalUnreadBadge(resolveTriageUnread(data));
    } catch (err) {
      if (isDestroyed() || isAbortError(err)) return;
      store.failFacets(err instanceof Error ? err.message : String(err));
    }
  };

  const loadList = async (opts: { invalidate?: boolean } = {}): Promise<void> => {
    if (opts.invalidate) store.invalidateCache();
    const snap = store.getSnapshot();
    const filter = snap.filter;
    if (filter.viewMode === 'books') {
      const bkKey = `${filter.query}`;
      if (opts.invalidate || lastBooksQueryKey !== bkKey || !booksHost.childElementCount) {
        lastBooksQueryKey = bkKey;
        await renderMaterialBooksView(booksHost, filter.query);
      }
      return;
    }

    const sig = filterSignature(filter);
    store.beginListLoad(sig);
    try {
      let rawItems: MaterialItem[] = [];
      let total = 0;
      let hasMore = false;
      let nextCursor: string | null = null;

      if (filter.query.trim()) {
        const mode = effectiveSearchMode(filter.query, filter.searchMode);
        const res = await api.fetchSearch(filter.query.trim(), mode, 60, { abortKey: 'mat2:list' });
        if (isDestroyed()) return;
        rawItems = res.items ?? [];
        total = rawItems.length;
        if (mode === 'semantic' && res.semantic_ready === false) {
          store.setSearchHint('语义索引未就绪，已自动降级为关键词检索');
        } else {
          store.setSearchHint(`检索模式：${mode} · 命中 ${total} 条`);
        }
      } else {
        store.setSearchHint('');
        const params = buildApiParamsFromFilter(filter, null);
        const res = await api.fetchMaterialsSlim(params, { abortKey: 'mat2:list' });
        if (isDestroyed()) return;
        rawItems = res.items ?? [];
        total = res.total ?? rawItems.length;
        hasMore = Boolean(res.has_more);
        nextCursor = res.next_cursor ?? null;
      }

      const processed = applyClientFilterAndSort(rawItems, filter);
      store.commitListLoad(sig, { items: processed, total, hasMore, nextCursor });
    } catch (err) {
      if (isDestroyed() || isAbortError(err)) return;
      store.failListLoad(sig, err instanceof Error ? err.message : String(err));
    }
  };

  const loadMore = async (): Promise<void> => {
    const snap = store.getSnapshot();
    if (!snap.hasMore || snap.loadingMore || !snap.nextCursor || snap.filter.query.trim()) return;
    const sig = filterSignature(snap.filter);
    store.beginLoadMore();
    try {
      const params = buildApiParamsFromFilter(snap.filter, snap.nextCursor);
      const res = await api.fetchMaterialsSlim(params, { abortKey: 'mat2:more' });
      if (isDestroyed()) return;
      const processed = applyClientFilterAndSort(res.items ?? [], snap.filter);
      store.commitLoadMore(sig, {
        items: processed,
        total: res.total ?? snap.total,
        hasMore: Boolean(res.has_more),
        nextCursor: res.next_cursor ?? null,
      });
    } catch (err) {
      if (isDestroyed() || isAbortError(err)) return;
      store.failLoadMore();
      showToast(`加载更多失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const handleTriage = async (id: string, changes: Partial<MaterialTriage>): Promise<void> => {
    const drawer = getDrawer();
    const rollback = store.applyOptimisticTriage(id, changes);
    const updatedItem = store.findById(id);
    if (updatedItem) drawer.repaintItem(updatedItem);
    try {
      await api.patchTriage(id, changes);
      store.invalidateCache();
      if (changes.tags !== undefined || changes.enabled !== undefined) void loadFacets();
      const nextSnap = store.getSnapshot();
      if (nextSnap.facets) syncGlobalUnreadBadge(resolveTriageUnread(nextSnap.facets));
    } catch (err) {
      rollback();
      const reverted = store.findById(id);
      if (reverted) drawer.repaintItem(reverted);
      showToast(`更新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const handleDelete = async (id: string): Promise<void> => {
    try {
      await api.deleteMaterial(id);
      store.removeItem(id);
      getDrawer().close();
      syncUrlHash();
      showToast('已删除素材（墓碑保留）', 'ok');
      void loadFacets();
    } catch (err) {
      showToast(`删除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const handleDraft = async (uri: string): Promise<void> => {
    try {
      const res = await api.triggerDraft(uri);
      store.markDrafted(uri);
      const drawer = getDrawer();
      const cur = store.findById(drawer.currentId());
      if (cur) drawer.repaintItem(cur);
      showToast(`已生成骨架${res.output ? `：${res.output}` : ''}`, 'ok');
    } catch (err) {
      showToast(`生成骨架失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  return { loadFacets, loadList, loadMore, handleTriage, handleDelete, handleDraft };
}
