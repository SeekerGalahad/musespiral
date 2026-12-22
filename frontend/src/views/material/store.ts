/**
 * `#material` 单一状态源（方案 B 专业工作台）：
 * - 默认进入 `tab='inbox'`（待分诊，排除静态 kb）+ `viewMode='card'`（3 列定高舒适卡片）
 * - 完整保留历史 `#material?...` 深链参数与 SWR 内存缓存 + 键集游标分页
 * - 显式多选集（全选/清空/增量增删）+ 键盘游标 `focusId` + 乐观分诊回滚
 */

import type {
  MaterialFacetsResponse,
  MaterialItem,
  MaterialQueryParams,
  MaterialTriage,
} from './api';

export type MaterialDomain = '' | 'books_bible' | 'kb' | 'media' | 'radar' | 'spark';
export type MaterialTab = 'inbox' | 'all' | 'starred' | 'unread' | 'hiunread' | 'derived' | 'revisit';
export type MaterialViewMode = 'card' | 'compact' | 'gallery' | 'books';
export type MaterialSearchMode = 'auto' | 'keyword' | 'semantic';
export type MaterialSortMode = 'recent' | 'score' | 'relevance' | 'time' | 'title';

export interface MaterialFilterState {
  src: string;
  domain: MaterialDomain;
  tab: MaterialTab;
  viewMode: MaterialViewMode;
  type: string;
  spark: boolean;
  lowConf: boolean;
  coll: string;
  tag: string;
  query: string;
  searchMode: MaterialSearchMode;
  sort: MaterialSortMode;
}

export interface BookGroupEntry {
  kind: 'book_group';
  key: string;
  bookName: string;
  author: string;
  count: number;
  unreadCount: number;
  distilledCount: number;
  latestFetchedAt: string;
  items: MaterialItem[];
  expanded: boolean;
}

export interface SingleItemEntry {
  kind: 'item';
  key: string;
  item: MaterialItem;
  nestedUnderBook?: string;
}

export type DisplayEntry = BookGroupEntry | SingleItemEntry;

export interface ListCacheEntry {
  items: MaterialItem[];
  total: number;
  hasMore: boolean;
  nextCursor: string | null;
  cachedAt: number;
}

export interface MaterialStoreSnapshot {
  filter: MaterialFilterState;
  items: MaterialItem[];
  total: number;
  hasMore: boolean;
  nextCursor: string | null;
  loadingList: boolean;
  loadingMore: boolean;
  revalidatingList: boolean;
  listError: string;
  facets: MaterialFacetsResponse | null;
  loadingFacets: boolean;
  facetsError: string;
  searchHint: string;
  drawerId: string;
  focusId: string;
  selectedIds: string[];
  expandedBooks: string[];
}

export const BOOK_FOLD_THRESHOLD = 3;
export const LIST_PAGE_LIMIT = 40;
const MAX_CACHE_KEYS = 24;

const VALID_TABS = new Set<MaterialTab>(['inbox', 'all', 'starred', 'unread', 'hiunread', 'derived', 'revisit']);
const VALID_DOMAINS = new Set<MaterialDomain>(['', 'books_bible', 'kb', 'media', 'radar', 'spark']);

export function defaultFilterState(): MaterialFilterState {
  return {
    src: '',
    domain: '',
    tab: 'inbox',
    viewMode: 'card',
    type: '',
    spark: false,
    lowConf: false,
    coll: '',
    tag: '',
    query: '',
    searchMode: 'auto',
    sort: 'recent',
  };
}

/** 推算待分诊未读数（优先用服务端 `triage_unread`，缺失时由 `unread - kb.unread` 推导）。 */
export function resolveTriageUnread(facets: MaterialFacetsResponse | null): number {
  if (!facets) return 0;
  if (typeof facets.triage_unread === 'number') return Math.max(0, facets.triage_unread);
  const kbUnread = facets.by_source?.find((s) => s.id === 'kb')?.unread ?? 0;
  return Math.max(0, (facets.counts?.unread ?? 0) - kbUnread);
}

/** 解析 `#material?...` 深链参数（兼容历史参数与方案 B 四态视图/域）。 */
export function parseMaterialHash(hash: string): {
  filter: Partial<MaterialFilterState>;
  drawerId: string;
  focusId: string;
  legacy: boolean;
} {
  const raw = String(hash || '').replace(/^#/, '');
  const qIdx = raw.indexOf('?');
  const params = new URLSearchParams(qIdx >= 0 ? raw.slice(qIdx + 1) : '');
  const filter: Partial<MaterialFilterState> = {};

  if (params.has('src')) filter.src = params.get('src') ?? '';
  const dom = params.get('domain') as MaterialDomain | null;
  if (dom && VALID_DOMAINS.has(dom)) filter.domain = dom;

  let tab = params.get('tab');
  if (tab === 'review') tab = 'revisit';
  if (tab && VALID_TABS.has(tab as MaterialTab)) filter.tab = tab as MaterialTab;

  const dens = params.get('dens');
  if (dens === 'books') filter.viewMode = 'books';
  else if (dens === 'gallery') filter.viewMode = 'gallery';
  else if (dens === 'compact' || dens === 'stream' || dens === 'full' || dens === 'src') filter.viewMode = 'compact';
  else if (dens === 'card' || dens === 'mixed') filter.viewMode = 'card';

  if (params.has('type')) filter.type = params.get('type') ?? '';
  if (params.has('spark')) filter.spark = params.get('spark') !== '0' && params.get('spark') !== '';
  if (params.has('coll')) filter.coll = params.get('coll') ?? '';
  if (params.has('tag')) filter.tag = params.get('tag') ?? '';
  if (params.has('q')) filter.query = (params.get('q') ?? '').trim();

  return {
    filter,
    drawerId: params.get('m') ?? '',
    focusId: params.get('focus') ?? '',
    legacy: params.get('legacy_mat') === '1',
  };
}

/** 序列化为向后兼容的 `#material?...` hash 字符串。 */
export function serializeMaterialHash(filter: MaterialFilterState, drawerId = ''): string {
  const parts: string[] = [];
  if (filter.src) parts.push(`src=${encodeURIComponent(filter.src)}`);
  if (filter.domain) parts.push(`domain=${encodeURIComponent(filter.domain)}`);
  if (filter.tab !== 'inbox') parts.push(`tab=${encodeURIComponent(filter.tab)}`);
  if (filter.viewMode !== 'card') parts.push(`dens=${encodeURIComponent(filter.viewMode)}`);
  if (filter.type) parts.push(`type=${encodeURIComponent(filter.type)}`);
  if (filter.spark) parts.push('spark=1');
  if (filter.coll) parts.push(`coll=${encodeURIComponent(filter.coll)}`);
  if (filter.tag) parts.push(`tag=${encodeURIComponent(filter.tag)}`);
  if (drawerId) parts.push(`m=${encodeURIComponent(drawerId)}`);
  return `#material${parts.length ? `?${parts.join('&')}` : ''}`;
}

export function filterSignature(f: MaterialFilterState): string {
  return JSON.stringify([
    f.src,
    f.domain,
    f.tab,
    f.type,
    f.spark ? 1 : 0,
    f.lowConf ? 1 : 0,
    f.coll,
    f.tag,
    f.query,
    f.searchMode,
    f.sort,
  ]);
}

export function buildApiParamsFromFilter(
  f: MaterialFilterState,
  cursor: string | null = null,
): MaterialQueryParams {
  const params: MaterialQueryParams = {
    limit: f.coll ? 200 : LIST_PAGE_LIMIT,
    slim: true,
    sort: f.sort === 'score' ? 'score' : 'recent',
    cursor: f.sort === 'recent' ? cursor : null,
  };
  if (f.src) params.source = f.src;
  if (f.domain) params.domain = f.domain;
  if (f.type) params.type = f.type;
  if (f.spark) params.sub_type = 'spark';
  if (f.lowConf) params.confidence = 'low';
  if (f.coll) params.collection = f.coll;
  if (f.tag) params.tag = f.tag;
  if (f.tab === 'inbox') {
    if (!f.src && !f.domain && !f.coll && !f.tag && !f.spark && !f.lowConf) {
      params.read = false;
      params.exclude_source = 'kb';
    }
  } else if (f.tab === 'starred' || f.tab === 'revisit') {
    params.starred = true;
  } else if (f.tab === 'unread') {
    params.read = false;
  } else if (f.tab === 'derived') {
    params.type = 'derived';
  }
  return params;
}

export function effectiveSearchMode(query: string, mode: MaterialSearchMode): 'hybrid' | 'keyword' | 'semantic' {
  if (mode === 'keyword' || mode === 'semantic') return mode;
  const q = query.trim();
  return /\s/.test(q) || q.length >= 6 ? 'hybrid' : 'keyword';
}

/** 客户端二次过滤与排序（inbox/hiunread/relevance/time/title 语义对齐）。 */
export function applyClientFilterAndSort(
  rawItems: MaterialItem[],
  f: MaterialFilterState,
): MaterialItem[] {
  let list = rawItems.slice();
  if (f.tab === 'inbox' && !f.src && !f.domain && !f.coll && !f.tag && !f.spark && !f.lowConf && !f.query.trim()) {
    list = list.filter((m) => !m.triage?.read && (m.origin?.source_id ?? '') !== 'kb');
  } else if (f.tab === 'starred') {
    list = list.filter((m) => Boolean(m.triage?.starred));
  } else if (f.tab === 'unread') {
    list = list.filter((m) => !m.triage?.read);
  } else if (f.tab === 'hiunread') {
    list = list.filter((m) => !m.triage?.read && (m.score ?? 0) >= 80);
  } else if (f.tab === 'derived') {
    list = list.filter((m) => m.type === 'derived');
  } else if (f.tab === 'revisit') {
    list = list
      .filter((m) => Boolean(m.triage?.starred))
      .sort((a, b) => String(b.fetched_at ?? '').localeCompare(String(a.fetched_at ?? '')));
  }
  if (f.sort === 'relevance') {
    list.sort((a, b) => (b.similarity ?? b.score ?? 0) - (a.similarity ?? a.score ?? 0));
  } else if (f.sort === 'time') {
    list.sort((a, b) => String(b.fetched_at ?? '').localeCompare(String(a.fetched_at ?? '')));
  } else if (f.sort === 'title') {
    list.sort((a, b) => String(a.title || a.id).localeCompare(String(b.title || b.id), 'zh'));
  }
  return list;
}

/** `buildDisplayEntries`：方案 B 中 card/compact/gallery 直接逐条出项（整书工作台由 books 模式承载）。 */
export function buildDisplayEntries(
  items: MaterialItem[],
  _viewMode: MaterialViewMode,
  _expandedBooks: ReadonlySet<string>,
): DisplayEntry[] {
  return items.map((item) => ({ kind: 'item', key: item.id, item }));
}

export function normalizeTagName(raw: string): string {
  return String(raw)
    .toLowerCase()
    .replace(/[^a-z0-9\u4e00-\u9fff-]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '');
}

type Listener = (snap: MaterialStoreSnapshot) => void;

export class MaterialStore {
  private filter: MaterialFilterState = defaultFilterState();
  private items: MaterialItem[] = [];
  private total = 0;
  private hasMore = false;
  private nextCursor: string | null = null;
  private loadingList = false;
  private loadingMore = false;
  private revalidatingList = false;
  private listError = '';
  private facets: MaterialFacetsResponse | null = null;
  private loadingFacets = false;
  private facetsError = '';
  private searchHint = '';
  private drawerId = '';
  private focusId = '';
  private selectedIds = new Set<string>();
  private expandedBooks = new Set<string>();
  private readonly listCache = new Map<string, ListCacheEntry>();
  private readonly listeners = new Set<Listener>();

  getSnapshot(): MaterialStoreSnapshot {
    return {
      filter: { ...this.filter },
      items: this.items,
      total: this.total,
      hasMore: this.hasMore,
      nextCursor: this.nextCursor,
      loadingList: this.loadingList,
      loadingMore: this.loadingMore,
      revalidatingList: this.revalidatingList,
      listError: this.listError,
      facets: this.facets,
      loadingFacets: this.loadingFacets,
      facetsError: this.facetsError,
      searchHint: this.searchHint,
      drawerId: this.drawerId,
      focusId: this.focusId,
      selectedIds: Array.from(this.selectedIds),
      expandedBooks: Array.from(this.expandedBooks),
    };
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private emit(): void {
    const snap = this.getSnapshot();
    for (const fn of this.listeners) fn(snap);
  }

  setFilter(patch: Partial<MaterialFilterState>): void {
    this.filter = { ...this.filter, ...patch };
    this.emit();
  }

  resetFilters(): void {
    this.filter = { ...defaultFilterState(), viewMode: this.filter.viewMode };
    this.searchHint = '';
    this.emit();
  }

  setDrawer(id: string): void {
    this.drawerId = id;
    this.emit();
  }

  setFocus(id: string): void {
    this.focusId = id;
    this.emit();
  }

  setSearchHint(msg: string): void {
    this.searchHint = msg;
    this.emit();
  }

  toggleBookExpanded(bookName: string): void {
    if (this.expandedBooks.has(bookName)) this.expandedBooks.delete(bookName);
    else this.expandedBooks.add(bookName);
    this.emit();
  }

  toggleSelected(id: string): void {
    if (this.selectedIds.has(id)) this.selectedIds.delete(id);
    else this.selectedIds.add(id);
    this.emit();
  }

  selectMany(ids: string[]): void {
    let changed = false;
    for (const id of ids) {
      if (!this.selectedIds.has(id)) {
        this.selectedIds.add(id);
        changed = true;
      }
    }
    if (changed) this.emit();
  }

  clearSelection(): void {
    if (this.selectedIds.size === 0) return;
    this.selectedIds.clear();
    this.emit();
  }

  getCachedList(sig = filterSignature(this.filter)): ListCacheEntry | undefined {
    return this.listCache.get(sig);
  }

  private putCachedList(sig: string, entry: ListCacheEntry): void {
    this.listCache.delete(sig);
    this.listCache.set(sig, entry);
    if (this.listCache.size > MAX_CACHE_KEYS) {
      const oldest = this.listCache.keys().next().value;
      if (oldest !== undefined) this.listCache.delete(oldest);
    }
  }

  invalidateCache(): void {
    this.listCache.clear();
  }

  beginListLoad(sig = filterSignature(this.filter)): { cacheHit: boolean } {
    const cached = this.listCache.get(sig);
    this.listError = '';
    if (cached) {
      this.items = cached.items;
      this.total = cached.total;
      this.hasMore = cached.hasMore;
      this.nextCursor = cached.nextCursor;
      this.loadingList = false;
      this.revalidatingList = true;
      this.emit();
      return { cacheHit: true };
    }
    this.loadingList = true;
    this.revalidatingList = false;
    this.emit();
    return { cacheHit: false };
  }

  commitListLoad(
    sig: string,
    payload: { items: MaterialItem[]; total: number; hasMore: boolean; nextCursor: string | null },
  ): void {
    const entry: ListCacheEntry = {
      items: payload.items,
      total: payload.total,
      hasMore: payload.hasMore,
      nextCursor: payload.nextCursor,
      cachedAt: Date.now(),
    };
    this.putCachedList(sig, entry);
    if (filterSignature(this.filter) === sig) {
      this.items = entry.items;
      this.total = entry.total;
      this.hasMore = entry.hasMore;
      this.nextCursor = entry.nextCursor;
      this.loadingList = false;
      this.revalidatingList = false;
      this.listError = '';
      this.emit();
    }
  }

  failListLoad(sig: string, message: string): void {
    if (filterSignature(this.filter) !== sig) return;
    this.loadingList = false;
    this.revalidatingList = false;
    this.listError = message;
    this.emit();
  }

  beginLoadMore(): void {
    this.loadingMore = true;
    this.emit();
  }

  commitLoadMore(
    sig: string,
    payload: { items: MaterialItem[]; total: number; hasMore: boolean; nextCursor: string | null },
  ): void {
    if (filterSignature(this.filter) !== sig) return;
    const seen = new Set(this.items.map((m) => m.id));
    const merged = this.items.slice();
    for (const item of payload.items) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        merged.push(item);
      }
    }
    this.items = merged;
    this.total = payload.total;
    this.hasMore = payload.hasMore;
    this.nextCursor = payload.nextCursor;
    this.loadingMore = false;
    this.putCachedList(sig, {
      items: merged,
      total: payload.total,
      hasMore: payload.hasMore,
      nextCursor: payload.nextCursor,
      cachedAt: Date.now(),
    });
    this.emit();
  }

  failLoadMore(): void {
    this.loadingMore = false;
    this.emit();
  }

  beginFacetsLoad(): void {
    this.facetsError = '';
    if (!this.facets) this.loadingFacets = true;
    this.emit();
  }

  commitFacets(facets: MaterialFacetsResponse): void {
    this.facets = facets;
    this.loadingFacets = false;
    this.facetsError = '';
    this.emit();
  }

  failFacets(message: string): void {
    this.loadingFacets = false;
    this.facetsError = message;
    this.emit();
  }

  findById(id: string): MaterialItem | undefined {
    return this.items.find((m) => m.id === id);
  }

  applyOptimisticTriage(id: string, patch: Partial<MaterialTriage>): () => void {
    const idx = this.items.findIndex((m) => m.id === id);
    if (idx < 0) return () => undefined;
    const prevItem = this.items[idx];
    const prevTriage: MaterialTriage = { ...(prevItem.triage ?? {}) };
    const nextTriage: MaterialTriage = { ...prevTriage, ...patch };
    const nextItems = this.items.slice();
    nextItems[idx] = { ...prevItem, triage: nextTriage };
    this.items = nextItems;

    const prevFacets = this.facets ? structuredClone(this.facets) : null;
    if (this.facets) {
      const counts = { ...this.facets.counts };
      let triageUnread = this.facets.triage_unread;
      if (patch.starred !== undefined && Boolean(prevTriage.starred) !== Boolean(patch.starred)) {
        counts.starred = Math.max(0, counts.starred + (patch.starred ? 1 : -1));
      }
      if (patch.read !== undefined && Boolean(prevTriage.read) !== Boolean(patch.read)) {
        const delta = patch.read ? -1 : 1;
        counts.unread = Math.max(0, counts.unread + delta);
        if (typeof triageUnread === 'number' && (prevItem.origin?.source_id ?? '') !== 'kb') {
          triageUnread = Math.max(0, triageUnread + delta);
        }
        if ((prevItem.score ?? 0) >= 80) {
          counts.hiunread = Math.max(0, counts.hiunread + delta);
        }
      }
      this.facets = { ...this.facets, triage_unread: triageUnread, counts };
    }
    this.emit();

    return () => {
      const curIdx = this.items.findIndex((m) => m.id === id);
      if (curIdx >= 0) {
        const restored = this.items.slice();
        restored[curIdx] = prevItem;
        this.items = restored;
      }
      if (prevFacets) this.facets = prevFacets;
      this.emit();
    };
  }

  markDrafted(uri: string): void {
    let changed = false;
    const next = this.items.map((m) => {
      if (m.origin?.uri === uri && !m.drafted) {
        changed = true;
        return { ...m, drafted: true };
      }
      return m;
    });
    if (changed) {
      this.items = next;
      this.emit();
    }
  }

  removeItem(id: string): void {
    const next = this.items.filter((m) => m.id !== id);
    this.selectedIds.delete(id);
    if (this.drawerId === id) this.drawerId = '';
    if (next.length !== this.items.length) {
      this.items = next;
      this.total = Math.max(0, this.total - 1);
      this.invalidateCache();
      this.emit();
    }
  }
}
