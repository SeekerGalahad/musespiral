/**
 * `#material` Phase 2 TS 化重构单测（纯 Node Vitest 环境，零 jsdom/happy-dom 依赖）。
 * 覆盖 api / store / virtual_list / row / rail / drawer / index，锁定以下硬门禁：
 * - 千级（1,000 条）素材列表虚拟滚动渲染总 DOM 节点 < 500
 * - 单条摘要行严格 ≤ 8 个 DOM 元素（无 <details> 与行内 <input>）
 * - SWR 缓存命中 0ms 呈现（零骨架闪烁）与后台刷新
 * - 游标翻页去重合并与近底自动 loadMore
 * - 整书折叠默认流（同书 >3 条折叠，≤3 条不折叠，stream 模式不折叠）
 * - 非破坏式接管（旧壳隐藏并在 destroy() 时原样恢复）与并行加载（左轨失败不阻塞列表）
 */

import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  buildMaterialsQueryPath,
  type MaterialApiClient,
  type MaterialDetailResponse,
  type MaterialFacetsResponse,
  type MaterialItem,
  type MaterialsListResponse,
} from '../src/views/material/api';
import { createMaterialDrawer } from '../src/views/material/drawer';
import {
  isMaterialRefreshJob,
  mountMaterialView,
  unmountMaterialView,
  type MaterialSseSubscribe,
} from '../src/views/material/index';
import { renderMaterialRailHtml, syncGlobalUnreadBadge } from '../src/views/material/rail';
import {
  previewSnippet,
  renderBookGroupRow,
  renderDisplayEntry,
  renderMaterialCard,
  renderMaterialRow,
  renderSkeletonCards,
  renderSkeletonRows,
} from '../src/views/material/row';
import {
  formatBookAuthor,
  formatSourceLabel,
  isStoryBibleItem,
  parseStoryBibleDossier,
  shouldShowLicense,
  stripPreviewNoise,
} from '../src/views/material/sanitize';
import {
  applyClientFilterAndSort,
  buildApiParamsFromFilter,
  buildDisplayEntries,
  defaultFilterState,
  effectiveSearchMode,
  filterSignature,
  MaterialStore,
  normalizeTagName,
  parseMaterialHash,
  resolveTriageUnread,
  serializeMaterialHash,
} from '../src/views/material/store';
import {
  computeVirtualWindow,
  createVirtualList,
  resolveGridColumns,
  ROW_HEIGHT,
} from '../src/views/material/virtual_list';

/** 统计 HTML 字符串中的元素节点数（开标签数，含自闭合标签）。 */
function countHtmlElements(html: string): number {
  const matches = html.match(/<[a-z][a-z0-9-]*\b[^>]*>/gi);
  return matches ? matches.length : 0;
}

/** 极简 Node DOM 桩（仅满足 virtual_list / drawer / index 集成测试所需的最小接口）。 */
class StubEl {
  tagName: string;
  id = '';
  hidden = false;
  value = '';
  disabled = false;
  clientHeight = 680;
  scrollTop = 0;
  isConnected = true;
  textContent = '';
  style: Record<string, string> = {};
  attrs = new Map<string, string>();
  classes = new Set<string>();
  children: StubEl[] = [];
  parent: StubEl | null = null;
  listeners = new Map<string, Array<(ev: unknown) => void>>();
  private _html = '';

  constructor(tag = 'div') {
    this.tagName = tag.toUpperCase();
  }

  get className(): string {
    return Array.from(this.classes).join(' ');
  }
  set className(v: string) {
    this.classes = new Set(v.split(/\s+/).filter(Boolean));
  }

  classList = {
    add: (...cs: string[]) => cs.forEach((c) => this.classes.add(c)),
    remove: (...cs: string[]) => cs.forEach((c) => this.classes.delete(c)),
    contains: (c: string) => this.classes.has(c),
    toggle: (c: string, force?: boolean) => {
      const on = force !== undefined ? force : !this.classes.has(c);
      if (on) this.classes.add(c);
      else this.classes.delete(c);
      return on;
    },
  };

  get innerHTML(): string {
    return this._html;
  }
  set innerHTML(v: string) {
    this._html = v;
    this.textContent = v.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  }

  get childElementCount(): number {
    return this.children.length;
  }

  setAttribute(k: string, v: string): void {
    this.attrs.set(k, v);
    if (k === 'id') this.id = v;
  }
  getAttribute(k: string): string | null {
    return this.attrs.get(k) ?? null;
  }
  appendChild(child: StubEl): StubEl {
    child.parent = this;
    child.isConnected = this.isConnected;
    this.children.push(child);
    return child;
  }
  replaceChildren(...nodes: StubEl[]): void {
    this.children = [];
    for (const n of nodes) this.appendChild(n);
  }
  remove(): void {
    this.isConnected = false;
    if (this.parent) {
      this.parent.children = this.parent.children.filter((c) => c !== this);
      this.parent = null;
    }
  }
  addEventListener(type: string, fn: (ev: unknown) => void): void {
    const arr = this.listeners.get(type) ?? [];
    arr.push(fn);
    this.listeners.set(type, arr);
  }
  removeEventListener(type: string, fn: (ev: unknown) => void): void {
    const arr = this.listeners.get(type) ?? [];
    this.listeners.set(type, arr.filter((f) => f !== fn));
  }
  emit(type: string, ev: Record<string, unknown> = {}): void {
    for (const fn of this.listeners.get(type) ?? []) fn(ev);
  }
  focus(): void {}
  select(): void {}
  click(): void {}
  getBoundingClientRect() {
    return { top: 0, bottom: 40, left: 0, right: 200, width: 200, height: 40 };
  }

  private matchesSimple(sel: string): boolean {
    const s = sel.replace(/^:scope\s*>\s*/, '').trim();
    if (s.startsWith('.')) return this.classes.has(s.slice(1));
    if (s.startsWith('#')) return this.id === s.slice(1);
    const attrM = /^\[([^=\]]+)(?:="([^"]*)")?\]$/.exec(s);
    if (attrM) {
      const val = this.attrs.get(attrM[1]);
      return attrM[2] !== undefined ? val === attrM[2] : val !== undefined;
    }
    return this.tagName.toLowerCase() === s.toLowerCase();
  }

  querySelectorAll(selector: string): StubEl[] {
    const parts = selector.split(',').map((s) => s.trim());
    const out: StubEl[] = [];
    const walk = (node: StubEl) => {
      for (const ch of node.children) {
        if (parts.some((p) => ch.matchesSimple(p))) out.push(ch);
        walk(ch);
      }
    };
    walk(this);
    return out;
  }

  querySelector(selector: string): StubEl | null {
    const hit = this.querySelectorAll(selector)[0];
    if (hit) return hit;
    // 对 index.ts 通过 innerHTML 一次性挂载的命名插槽按需实例化 StubEl
    const attrM = /^\[([^\]]+)\]$/.exec(selector.trim());
    if (attrM && this._html.includes(attrM[1])) {
      const el = new StubEl('div');
      el.setAttribute(attrM[1], '');
      this.appendChild(el);
      return el;
    }
    return null;
  }
}

function installStubEnv(): {
  docListeners: Map<string, Array<(ev: unknown) => void>>;
  winListeners: Map<string, Array<(ev: unknown) => void>>;
  byId: Map<string, StubEl>;
  restore: () => void;
} {
  const docListeners = new Map<string, Array<(ev: unknown) => void>>();
  const winListeners = new Map<string, Array<(ev: unknown) => void>>();
  const byId = new Map<string, StubEl>();

  const prevDoc = (globalThis as Record<string, unknown>).document;
  const prevWin = (globalThis as Record<string, unknown>).window;

  const stubDoc = {
    createElement: (tag: string) => new StubEl(tag),
    getElementById: (id: string) => byId.get(id) ?? null,
    addEventListener: (t: string, fn: (ev: unknown) => void) => {
      const arr = docListeners.get(t) ?? [];
      arr.push(fn);
      docListeners.set(t, arr);
    },
    removeEventListener: (t: string, fn: (ev: unknown) => void) => {
      docListeners.set(t, (docListeners.get(t) ?? []).filter((f) => f !== fn));
    },
  };

  const stubWin = {
    location: { hash: '#material' },
    history: { replaceState: vi.fn() },
    prompt: vi.fn(),
    addEventListener: (t: string, fn: (ev: unknown) => void) => {
      const arr = winListeners.get(t) ?? [];
      arr.push(fn);
      winListeners.set(t, arr);
    },
    removeEventListener: (t: string, fn: (ev: unknown) => void) => {
      winListeners.set(t, (winListeners.get(t) ?? []).filter((f) => f !== fn));
    },
  };

  (globalThis as Record<string, unknown>).document = stubDoc;
  (globalThis as Record<string, unknown>).window = stubWin;

  return {
    docListeners,
    winListeners,
    byId,
    restore: () => {
      if (prevDoc === undefined) delete (globalThis as Record<string, unknown>).document;
      else (globalThis as Record<string, unknown>).document = prevDoc;
      if (prevWin === undefined) delete (globalThis as Record<string, unknown>).window;
      else (globalThis as Record<string, unknown>).window = prevWin;
    },
  };
}

function makeItem(i: number, overrides: Partial<MaterialItem> = {}): MaterialItem {
  return {
    id: `mat_${String(i).padStart(4, '0')}`,
    type: 'text',
    title: `测试素材标题 ${i}`,
    fetched_at: `2026-12-15T10:${String(i % 60).padStart(2, '0')}:00+08:00`,
    score: 70 + (i % 30),
    origin: { source_id: i % 2 === 0 ? 'local_books' : 'rss_feed', uri: `local://item-${i}` },
    triage: { starred: i % 5 === 0, read: i % 3 === 0, enabled: true, tags: i % 4 === 0 ? ['科技'] : [] },
    payload: { excerpt: `这是一段精简摘要正文内容 ${i}` },
    ...overrides,
  };
}

function makeFacets(overrides: Partial<MaterialFacetsResponse> = {}): MaterialFacetsResponse {
  return {
    ok: true,
    total: 120,
    counts: {
      starred: 14,
      unread: 42,
      hiunread: 9,
      derived: 5,
      spark: 3,
      low_conf: 2,
    },
    by_source: [
      { id: 'local_books', label: '本地书库', count: 80, unread: 30 },
      { id: 'rss_feed', label: 'RSS', count: 40, unread: 12 },
    ],
    by_type: { text: 100, image: 15, derived: 5 },
    collections: [
      {
        id: 'col_1',
        name: '精选书摘',
        color: 'indigo',
        member_ids: ['mat_0001'],
        active_member_count: 1,
        deleted_member_count: 2,
      },
    ],
    tags: [
      { name: '科技', count: 18 },
      { name: '写作', count: 7 },
    ],
    ...overrides,
  };
}

function makeMockApi(overrides: Partial<MaterialApiClient> = {}): MaterialApiClient {
  const defaultList: MaterialsListResponse = {
    items: [makeItem(1), makeItem(2), makeItem(3)],
    total: 3,
    has_more: false,
    next_cursor: null,
  };
  const defaultDetail: MaterialDetailResponse = {
    material: {
      ...makeItem(1),
      payload: { text: '完整正文内容段落', chars: 8 },
      score_breakdown: { depth: 32, uniqueness: 24, readability: 16, adaptability: 8 },
    },
    cascade: [],
    related: [{ id: 'mat_0002', title: '相关素材 2', similarity: 0.88 }],
  };
  return {
    fetchMaterialsSlim: vi.fn().mockResolvedValue(defaultList),
    fetchFacets: vi.fn().mockResolvedValue(makeFacets()),
    fetchSearch: vi.fn().mockResolvedValue({ ok: true, items: [makeItem(1)], semantic_ready: true }),
    fetchDetail: vi.fn().mockResolvedValue(defaultDetail),
    fetchRender: vi.fn().mockResolvedValue({ ok: true, html: '<p>rendered</p>', chars: 12, truncated: false }),
    patchTriage: vi.fn().mockResolvedValue({ triage: {} }),
    deleteMaterial: vi.fn().mockResolvedValue({ cascade: [] }),
    mutateCollection: vi.fn().mockResolvedValue({ ok: true }),
    triggerIngest: vi.fn().mockResolvedValue({ job_id: 'job_1' }),
    triggerDraft: vi.fn().mockResolvedValue({ output: 'draft-1' }),
    requestTagsSuggest: vi.fn().mockResolvedValue({ tags: ['ai', '长文'], existing: [] }),
    requestRefinePreview: vi.fn().mockResolvedValue({ text: 'AI 摘要草稿' }),
    adoptRefine: vi.fn().mockResolvedValue({ material: makeItem(99, { type: 'derived' }) }),
    registerVideo: vi.fn().mockResolvedValue({ ok: true }),
    uploadFile: vi.fn().mockResolvedValue({ ok: true }),
    ...overrides,
  };
}

async function flushMicrotasks(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise((r) => setTimeout(r, 0));
}

afterEach(() => {
  unmountMaterialView();
  vi.restoreAllMocks();
});

// ── 1. api.ts ─────────────────────────────────────────────────────

describe('material/api buildMaterialsQueryPath', () => {
  it('默认生成 limit=40 与 slim=1 参数', () => {
    const path = buildMaterialsQueryPath({});
    expect(path).toContain('/api/materials?');
    expect(path).toContain('limit=40');
    expect(path).toContain('slim=1');
  });

  it('recent 排序下正确拼接 cursor、source、starred、read、collection、tag 参数', () => {
    const path = buildMaterialsQueryPath({
      limit: 25,
      slim: true,
      sort: 'recent',
      cursor: '2026-12-15T10:00:00|mat_0001',
      source: 'local_books',
      starred: true,
      read: false,
      collection: 'col_1',
      tag: '科技',
    });
    expect(path).toContain('limit=25');
    expect(path).toContain('sort=recent');
    expect(path).toContain('cursor=2026-12-15T10%3A00%3A00%7Cmat_0001');
    expect(path).toContain('source=local_books');
    expect(path).toContain('starred=true');
    expect(path).toContain('read=false');
    expect(path).toContain('collection=col_1');
  });

  it('score 排序下自动省略 cursor 参数（后端游标仅支持 recent）', () => {
    const path = buildMaterialsQueryPath({
      sort: 'score',
      cursor: '2026-12-15T10:00:00|mat_0001',
    });
    expect(path).toContain('sort=score');
    expect(path).not.toContain('cursor=');
  });
});

// ── 2. store.ts ───────────────────────────────────────────────────

describe('material/store 纯函数与状态机', () => {
  it('parseMaterialHash 完整解析历史参数并兼容 tab=review -> revisit', () => {
    const p = parseMaterialHash(
      '#material?src=rss&tab=review&dens=books&type=text&spark=1&coll=c1&tag=%E7%A7%91%E6%8A%80&m=mat_9&focus=mat_2',
    );
    expect(p.filter.src).toBe('rss');
    expect(p.filter.tab).toBe('revisit');
    expect(p.filter.viewMode).toBe('books');
    expect(p.filter.type).toBe('text');
    expect(p.filter.spark).toBe(true);
    expect(p.filter.coll).toBe('c1');
    expect(p.filter.tag).toBe('科技');
    expect(p.drawerId).toBe('mat_9');
    expect(p.focusId).toBe('mat_2');
    expect(p.legacy).toBe(false);
  });

  it('parseMaterialHash 兼容旧 dens 与扩展 domain/card/gallery', () => {
    expect(parseMaterialHash('#material?dens=compact').filter.viewMode).toBe('compact');
    expect(parseMaterialHash('#material?dens=full').filter.viewMode).toBe('compact');
    expect(parseMaterialHash('#material?dens=src').filter.viewMode).toBe('compact');
    expect(parseMaterialHash('#material?dens=card').filter.viewMode).toBe('card');
    expect(parseMaterialHash('#material?dens=gallery').filter.viewMode).toBe('gallery');
    expect(parseMaterialHash('#material?domain=books_bible').filter.domain).toBe('books_bible');
    expect(parseMaterialHash('#material?legacy_mat=1').legacy).toBe(true);
  });

  it('serializeMaterialHash 往返保真核心筛选、域与抽屉 ID', () => {
    const f = { ...defaultFilterState(), tab: 'unread' as const, viewMode: 'compact' as const, domain: 'books_bible' as const, tag: '写作' };
    const hash = serializeMaterialHash(f, 'mat_0005');
    expect(hash).toBe('#material?domain=books_bible&tab=unread&dens=compact&tag=%E5%86%99%E4%BD%9C&m=mat_0005');
    const parsed = parseMaterialHash(hash);
    expect(parsed.filter.tab).toBe('unread');
    expect(parsed.filter.viewMode).toBe('compact');
    expect(parsed.filter.domain).toBe('books_bible');
    expect(parsed.filter.tag).toBe('写作');
    expect(parsed.drawerId).toBe('mat_0005');
  });

  it('effectiveSearchMode 在 auto 下短词走 keyword、长词/空格走 hybrid', () => {
    expect(effectiveSearchMode('AI', 'auto')).toBe('keyword');
    expect(effectiveSearchMode('长文本语义检索', 'auto')).toBe('hybrid');
    expect(effectiveSearchMode('two words', 'auto')).toBe('hybrid');
    expect(effectiveSearchMode('AI', 'semantic')).toBe('semantic');
  });

  it('normalizeTagName 清洗非法符号并合并连字符', () => {
    expect(normalizeTagName('  AI / Agent!!  ')).toBe('ai-agent');
    expect(normalizeTagName('中文_标签 123')).toBe('中文-标签-123');
  });

  it('buildApiParamsFromFilter 仅在 recent 排序时附带 cursor，集合视图放宽 limit=200', () => {
    const f1 = { ...defaultFilterState(), sort: 'recent' as const };
    expect(buildApiParamsFromFilter(f1, 'cur_1').cursor).toBe('cur_1');
    const f2 = { ...defaultFilterState(), sort: 'score' as const, coll: 'col_1' };
    const p2 = buildApiParamsFromFilter(f2, 'cur_1');
    expect(p2.cursor).toBeNull();
    expect(p2.limit).toBe(200);
  });

  it('applyClientFilterAndSort 正确过滤 hiunread 并按 title 排序', () => {
    const items = [
      makeItem(1, { score: 85, title: 'B 标题', triage: { read: false } }),
      makeItem(2, { score: 60, title: 'A 标题', triage: { read: false } }),
      makeItem(3, { score: 92, title: 'A 标题', triage: { read: false } }),
      makeItem(4, { score: 95, title: 'C 标题', triage: { read: true } }),
    ];
    const out = applyClientFilterAndSort(items, { ...defaultFilterState(), tab: 'hiunread', sort: 'title' });
    expect(out.map((m) => m.id)).toEqual(['mat_0003', 'mat_0001']);
  });

  it('默认状态为待分诊 inbox + card 舒适卡片，buildApiParamsFromFilter 自动排除 kb 静态库', () => {
    const def = defaultFilterState();
    expect(def.tab).toBe('inbox');
    expect(def.viewMode).toBe('card');
    const q = buildApiParamsFromFilter(def, null);
    expect(q.read).toBe(false);
    expect(q.exclude_source).toBe('kb');
    expect(buildDisplayEntries([makeItem(1), makeItem(2)], 'card', new Set())).toHaveLength(2);
    expect(resolveTriageUnread(makeFacets())).toBe(42);
    expect(resolveTriageUnread(makeFacets({ triage_unread: 12 }))).toBe(12);
  });

  it('MaterialStore SWR 缓存命中时零骨架（loadingList=false, revalidatingList=true）', () => {
    const store = new MaterialStore();
    const sig = filterSignature(store.getSnapshot().filter);
    expect(store.beginListLoad(sig).cacheHit).toBe(false);
    expect(store.getSnapshot().loadingList).toBe(true);

    store.commitListLoad(sig, { items: [makeItem(1)], total: 1, hasMore: false, nextCursor: null });
    expect(store.getSnapshot().loadingList).toBe(false);

    const hit = store.beginListLoad(sig);
    expect(hit.cacheHit).toBe(true);
    expect(store.getSnapshot().loadingList).toBe(false);
    expect(store.getSnapshot().revalidatingList).toBe(true);
    expect(store.getSnapshot().items).toHaveLength(1);
  });

  it('MaterialStore commitLoadMore 正确去重追加并更新 cursor', () => {
    const store = new MaterialStore();
    const sig = filterSignature(store.getSnapshot().filter);
    store.commitListLoad(sig, { items: [makeItem(1), makeItem(2)], total: 4, hasMore: true, nextCursor: 'c1' });
    store.beginLoadMore();
    store.commitLoadMore(sig, { items: [makeItem(2), makeItem(3)], total: 4, hasMore: false, nextCursor: null });
    const snap = store.getSnapshot();
    expect(snap.items.map((m) => m.id)).toEqual(['mat_0001', 'mat_0002', 'mat_0003']);
    expect(snap.hasMore).toBe(false);
    expect(snap.loadingMore).toBe(false);
  });

  it('MaterialStore applyOptimisticTriage 立即更新条目与 facets 计数，失败时精确回滚', () => {
    const store = new MaterialStore();
    store.commitFacets(makeFacets());
    const sig = filterSignature(store.getSnapshot().filter);
    store.commitListLoad(sig, {
      items: [makeItem(1, { score: 90, triage: { starred: false, read: false } })],
      total: 1,
      hasMore: false,
      nextCursor: null,
    });

    const rollback = store.applyOptimisticTriage('mat_0001', { starred: true, read: true });
    expect(store.findById('mat_0001')?.triage?.starred).toBe(true);
    expect(store.getSnapshot().facets?.counts.starred).toBe(15);
    expect(store.getSnapshot().facets?.counts.unread).toBe(41);
    expect(store.getSnapshot().facets?.counts.hiunread).toBe(8);

    rollback();
    expect(store.findById('mat_0001')?.triage?.starred).toBe(false);
    expect(store.getSnapshot().facets?.counts.starred).toBe(14);
    expect(store.getSnapshot().facets?.counts.unread).toBe(42);
    expect(store.getSnapshot().facets?.counts.hiunread).toBe(9);
  });

  it('MaterialStore 支持多选切换/清空、书卡折叠切换、markDrafted 与 removeItem', () => {
    const store = new MaterialStore();
    const sig = filterSignature(store.getSnapshot().filter);
    store.commitListLoad(sig, { items: [makeItem(1), makeItem(2)], total: 2, hasMore: false, nextCursor: null });

    store.toggleSelected('mat_0001');
    expect(store.getSnapshot().selectedIds).toEqual(['mat_0001']);
    store.toggleSelected('mat_0001');
    expect(store.getSnapshot().selectedIds).toEqual([]);
    store.toggleSelected('mat_0002');
    store.clearSelection();
    expect(store.getSnapshot().selectedIds).toEqual([]);

    store.toggleBookExpanded('三体');
    expect(store.getSnapshot().expandedBooks).toEqual(['三体']);
    store.toggleBookExpanded('三体');
    expect(store.getSnapshot().expandedBooks).toEqual([]);

    store.markDrafted('local://item-1');
    expect(store.findById('mat_0001')?.drafted).toBe(true);

    store.setDrawer('mat_0001');
    store.removeItem('mat_0001');
    expect(store.getSnapshot().items).toHaveLength(1);
    expect(store.getSnapshot().drawerId).toBe('');
  });
});

// ── 3. virtual_list.ts ────────────────────────────────────────────

describe('material/virtual_list 虚拟滚动与千级 DOM 门禁', () => {
  it('computeVirtualWindow 处理空列表、顶部、中部与近底边界', () => {
    expect(computeVirtualWindow(0, 0, 680)).toEqual({
      start: 0,
      end: 0,
      offsetY: 0,
      totalHeight: 0,
      nearBottom: false,
    });

    const top = computeVirtualWindow(1000, 0, 680);
    expect(top.start).toBe(0);
    expect(top.end).toBe(17); // ceil(680/64)=11 visible + 6 overscan
    expect(top.totalHeight).toBe(1000 * ROW_HEIGHT);
    expect(top.nearBottom).toBe(false);

    const mid = computeVirtualWindow(1000, 500 * ROW_HEIGHT, 680);
    expect(mid.start).toBe(494);
    expect(mid.end).toBe(517);
    expect(mid.offsetY).toBe(494 * ROW_HEIGHT);

    const nearEnd = computeVirtualWindow(100, 100 * ROW_HEIGHT - 680 - ROW_HEIGHT * 2, 680);
    expect(nearEnd.nearBottom).toBe(true);
  });

  it('千级（1,000 条）素材经虚拟列表渲染总 DOM 节点严格 < 500', () => {
    const env = installStubEnv();
    try {
      const container = new StubEl('div');
      container.clientHeight = 680;
      const items = Array.from({ length: 1000 }, (_, i) => makeItem(i + 1));
      const vlist = createVirtualList({
        container: container as unknown as HTMLElement,
        renderRow: (m) => renderMaterialRow(m),
      });
      vlist.setItems(items);

      const viewportHtml = container.children[0]?.children[0]?.innerHTML ?? '';
      const renderedElements = countHtmlElements(viewportHtml);
      expect(renderedElements).toBeGreaterThan(20);
      expect(renderedElements).toBeLessThan(500);
      expect(vlist.getWindow().end - vlist.getWindow().start).toBe(17);
      expect(resolveGridColumns(960, 'card')).toBe(3);
      expect(resolveGridColumns(640, 'card')).toBe(2);
      expect(resolveGridColumns(960, 'compact')).toBe(1);
      vlist.destroy();
    } finally {
      env.restore();
    }
  });

  it('滚至距底 4 行内自动触发 onLoadMore', () => {
    const env = installStubEnv();
    try {
      const container = new StubEl('div');
      container.clientHeight = 680;
      const onLoadMore = vi.fn();
      const vlist = createVirtualList({
        container: container as unknown as HTMLElement,
        renderRow: (m: MaterialItem) => renderMaterialRow(m),
        onLoadMore,
      });
      const items = Array.from({ length: 12 }, (_, i) => makeItem(i + 1));
      vlist.setItems(items, { hasMore: true, loadingMore: false });
      expect(onLoadMore).toHaveBeenCalledTimes(1);
      vlist.destroy();
    } finally {
      env.restore();
    }
  });

  it('scrollToIndex 精确更新容器 scrollTop 与窗口起点', () => {
    const env = installStubEnv();
    try {
      const container = new StubEl('div');
      container.clientHeight = 680;
      const vlist = createVirtualList({
        container: container as unknown as HTMLElement,
        renderRow: (m: MaterialItem) => renderMaterialRow(m),
      });
      vlist.setItems(Array.from({ length: 200 }, (_, i) => makeItem(i + 1)));
      vlist.scrollToIndex(100);
      expect(container.scrollTop).toBe(100 * ROW_HEIGHT);
      expect(vlist.getWindow().start).toBe(94);
      vlist.destroy();
    } finally {
      env.restore();
    }
  });
});

// ── 4. row.ts ─────────────────────────────────────────────────────

describe('material/row 极简摘要行与安全转义', () => {
  it('单条摘要行结构精简（≤16 子节点，含显式 Checkbox，不含 <details>）且卡片视图正常渲染', () => {
    const html = renderMaterialRow(makeItem(1));
    expect(countHtmlElements(html) - 1).toBeLessThanOrEqual(16);
    expect(html).not.toContain('<details');
    expect(html).toContain('type="checkbox"');

    const cardHtml = renderMaterialCard(makeItem(1, { payload: { meta: { book: { name: '系统很抽象' } } } }), { selected: true });
    expect(cardHtml).toContain('ms-mat2-card');
    expect(cardHtml).toContain('is-selected');
    expect(cardHtml).toContain('《系统很抽象》');
    expect(renderSkeletonCards(3)).toContain('ms-mat2-skel-card');
  });

  it('XSS 字符在标题与摘要中被完整转义或清洗', () => {
    const html = renderMaterialRow(
      makeItem(1, { title: '<img src=x onerror=alert(1)>', payload: { excerpt: '<script>evil()</script>安全正文' } }),
    );
    expect(html).not.toContain('<script>');
    expect(html).not.toContain('evil()');
    expect(html).not.toContain('<img src=x');
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;');
    expect(html).toContain('安全正文');
  });

  it('图片类型素材行渲染懒加载缩略图', () => {
    const html = renderMaterialRow(makeItem(2, { type: 'image' }));
    expect(html).toContain('class="ms-mat2-thumb"');
    expect(html).toContain('loading="lazy"');
    expect(html).toContain('variant=thumb');
  });

  it('previewSnippet 压缩空白并截断至 120 字符', () => {
    const long = 'a   b\n\tc '.repeat(30);
    const out = previewSnippet(makeItem(1, { payload: { excerpt: long } }));
    expect(out.length).toBeLessThanOrEqual(120);
    expect(out).not.toContain('\n');
  });

  it('支持 renderBookGroupRow、renderDisplayEntry 4 视图分发与 renderSkeletonRows', () => {
    const bkHtml = renderBookGroupRow({
      kind: 'book_group',
      key: 'book:红楼梦',
      bookName: '红楼梦',
      author: '曹雪芹',
      count: 12,
      unreadCount: 5,
      distilledCount: 3,
      latestFetchedAt: '',
      items: [],
      expanded: false,
    });
    expect(bkHtml).toContain('《红楼梦》');
    expect(bkHtml).toContain('12 条');
    expect(bkHtml).toContain('展开 ▾');

    const itemHtml = renderDisplayEntry(
      { kind: 'item', key: 'mat_0001', item: makeItem(1) },
      { selectedSet: new Set(['mat_0001']), drawerId: 'mat_0001', focusId: '', viewMode: 'card' },
    );
    expect(itemHtml).toContain('ms-mat2-card');
    expect(itemHtml).toContain('is-selected');
    expect(itemHtml).toContain('is-active');

    const galHtml = renderDisplayEntry(
      { kind: 'item', key: 'mat_0002', item: makeItem(2, { type: 'image' }) },
      { selectedSet: new Set(), drawerId: '', focusId: '', viewMode: 'gallery' },
    );
    expect(galHtml).toContain('ms-mat2-gal');

    const skelHtml = renderSkeletonRows(4);
    expect((skelHtml.match(/ms-mat2-skel-row/g) ?? []).length).toBe(4);
  });

  it('sanitize 工具：剥离 HTML 广告/YAML frontmatter、清洗作者重复前缀并隐藏 UNKNOWN 许可', () => {
    expect(stripPreviewNoise('<div id="center_tip"><b>最新网址：www.test.com</b></div>&nbsp;&nbsp;赵玖立于滩头')).toBe('赵玖立于滩头');
    expect(stripPreviewNoise('---\ntitle: demo\n---\n## 定位\n正文内容')).toBe('定位 正文内容');
    expect(formatBookAuthor('作 者：本地书架', '本地书架')).toBe('来源：本地书架');
    expect(formatBookAuthor('作者：作者：榴弹怕水', '本地书架')).toBe('作者：榴弹怕水');
    expect(formatSourceLabel('manual')).toBe('手工录入');
    expect(shouldShowLicense('UNKNOWN')).toBe(false);
    expect(shouldShowLicense('CC-BY-4.0')).toBe(true);

    const bibleItem = makeItem(9, {
      origin: { source_id: 'story_bible', uri: 'bible://h1/character/c_baifan' },
      payload: { text: '定位：主角发小\n章节：第 1–579 章\n- Ch.1-120：校园日常搭档\n引证：“路明立”' },
    });
    expect(isStoryBibleItem(bibleItem)).toBe(true);
    const dos = parseStoryBibleDossier(bibleItem);
    expect(dos.role).toBe('主角发小');
    expect(dos.progressions).toHaveLength(1);
    expect(dos.quotes).toEqual(['“路明立”']);
  });

  it('CSS 类名完整性守卫：material/*.ts 中的关键 ms-mat2-* 结构类必须在 material.css 中有定义', () => {
    const here = dirname(fileURLToPath(import.meta.url));
    const matDir = join(here, '../src/views/material');
    const css = readFileSync(join(matDir, 'material.css'), 'utf-8');
    const tsFiles = readdirSync(matDir).filter((f) => f.endsWith('.ts'));
    const allTs = tsFiles.map((f) => readFileSync(join(matDir, f), 'utf-8')).join('\n');
    const matches = new Set(allTs.match(/ms-mat2-[a-z0-9-]+/g) ?? []);
    matches.delete('ms-mat2-root'); // data-ms-mat2-root 为属性标记
    const missing = Array.from(matches).filter((cls) => !css.includes(`.${cls}`));
    expect(missing).toEqual([]);
  });
});

// ── 5. rail.ts ────────────────────────────────────────────────────

describe('material/rail 左侧 Facets 导航轨', () => {
  it('渲染全库计数、集合已删提示、来源未读数与标签', () => {
    const html = renderMaterialRailHtml(makeFacets(), defaultFilterState());
    expect(html).toContain('>120<');
    expect(html).toContain('精选书摘');
    expect(html).toContain('含 2 已删');
    expect(html).toContain('(30未读)');
    expect(html).toContain('#科技');
  });

  it('加载中无数据时渲染骨架占位', () => {
    const html = renderMaterialRailHtml(null, defaultFilterState(), { loading: true });
    expect(html).toContain('ms-mat2-rail-skel');
  });

  it('无 facets 且有错误时展示独立重试按钮', () => {
    const html = renderMaterialRailHtml(null, defaultFilterState(), { error: 'network down' });
    expect(html).toContain('network down');
    expect(html).toContain('data-m2-rail="retry-facets"');
  });

  it('syncGlobalUnreadBadge 同步主导航未读角标显隐', () => {
    const env = installStubEnv();
    try {
      const badge = new StubEl('span');
      badge.id = 'nav-badge-material';
      badge.hidden = true;
      env.byId.set('nav-badge-material', badge);

      syncGlobalUnreadBadge(17);
      expect(badge.hidden).toBe(false);
      expect(badge.textContent).toBe('17');

      syncGlobalUnreadBadge(0);
      expect(badge.hidden).toBe(true);
      expect(badge.textContent).toBe('');
    } finally {
      env.restore();
    }
  });
});

// ── 6. drawer.ts ──────────────────────────────────────────────────

describe('material/drawer 按需详情抽屉', () => {
  it('打开抽屉时按需请求 detail 与 render 并渲染四维评分与语义相关', async () => {
    const env = installStubEnv();
    try {
      const drawerEl = new StubEl('aside');
      drawerEl.hidden = true;
      const api = makeMockApi();
      const drawer = createMaterialDrawer(drawerEl as unknown as HTMLElement, {
        api,
        getCollections: () => makeFacets().collections,
        onClose: vi.fn(),
        onSelectMaterial: vi.fn(),
        onTriage: vi.fn().mockResolvedValue(undefined),
        onDelete: vi.fn().mockResolvedValue(undefined),
        onFilterTag: vi.fn(),
        onOpenLightbox: vi.fn(),
        onDraft: vi.fn().mockResolvedValue(undefined),
        onCollectionChanged: vi.fn().mockResolvedValue(undefined),
        onRefined: vi.fn().mockResolvedValue(undefined),
      });

      await drawer.open('mat_0001');
      await flushMicrotasks();

      expect(api.fetchDetail).toHaveBeenCalledWith('mat_0001', { abortKey: 'mat2:detail' });
      expect(api.fetchRender).toHaveBeenCalledWith('mat_0001', false, { abortKey: 'mat2:render' });
      expect(drawer.isOpen()).toBe(true);
      expect(drawer.currentId()).toBe('mat_0001');
      expect(drawerEl.innerHTML).toContain('32/40');
      expect(drawerEl.innerHTML).toContain('相关素材 2');

      drawer.close();
      expect(drawer.isOpen()).toBe(false);
      expect(drawerEl.hidden).toBe(true);
      drawer.destroy();
    } finally {
      env.restore();
    }
  });

  it('详情接口报错时展示友好错误提示而不崩溃', async () => {
    const env = installStubEnv();
    try {
      const drawerEl = new StubEl('aside');
      const api = makeMockApi({
        fetchDetail: vi.fn().mockRejectedValue(new Error('HTTP 404')),
      });
      const drawer = createMaterialDrawer(drawerEl as unknown as HTMLElement, {
        api,
        getCollections: () => [],
        onClose: vi.fn(),
        onSelectMaterial: vi.fn(),
        onTriage: vi.fn().mockResolvedValue(undefined),
        onDelete: vi.fn().mockResolvedValue(undefined),
        onFilterTag: vi.fn(),
        onOpenLightbox: vi.fn(),
        onDraft: vi.fn().mockResolvedValue(undefined),
        onCollectionChanged: vi.fn().mockResolvedValue(undefined),
        onRefined: vi.fn().mockResolvedValue(undefined),
      });

      await drawer.open('mat_missing');
      expect(drawerEl.innerHTML).toContain('加载失败');
      expect(drawerEl.innerHTML).toContain('HTTP 404');
      drawer.destroy();
    } finally {
      env.restore();
    }
  });
});

// ── 7. index.ts 集成测试 ──────────────────────────────────────────

describe('material/index 主视图非破坏式接管与并行加载', () => {
  function createHostWithLegacy(): { host: StubEl; head: StubEl; layout: StubEl } {
    const host = new StubEl('section');
    host.id = 'view-material';
    host.classList.add('view', 'is-active');
    const head = new StubEl('div');
    head.classList.add('view-head');
    const layout = new StubEl('div');
    layout.classList.add('mat-layout');
    host.appendChild(head);
    host.appendChild(layout);
    return { host, head, layout };
  }

  it('非破坏式隐藏旧壳 .view-head / .mat-layout 并在 destroy() 时原样恢复', async () => {
    const env = installStubEnv();
    try {
      const { host, head, layout } = createHostWithLegacy();
      const api = makeMockApi();
      const handle = mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false })!;
      await flushMicrotasks();

      expect(head.classList.contains('ms-mat2-legacy-hidden')).toBe(true);
      expect(layout.classList.contains('ms-mat2-legacy-hidden')).toBe(true);
      expect(host.children.some((c) => c.getAttribute('data-ms-mat2-root') === '1')).toBe(true);

      handle.destroy();
      expect(head.classList.contains('ms-mat2-legacy-hidden')).toBe(false);
      expect(layout.classList.contains('ms-mat2-legacy-hidden')).toBe(false);
      expect(host.children.some((c) => c.getAttribute('data-ms-mat2-root') === '1')).toBe(false);
    } finally {
      env.restore();
    }
  });

  it('挂载即并行拉取 facets 与 slim 列表，零阻塞在 settings', async () => {
    const env = installStubEnv();
    try {
      const { host } = createHostWithLegacy();
      const api = makeMockApi();
      const handle = mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false })!;
      await flushMicrotasks();

      expect(api.fetchFacets).toHaveBeenCalledTimes(1);
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(1);
      // 默认 inbox 自动滤除已读项 mat_0003，保留 2 条待分诊
      expect(handle.store.getSnapshot().items).toHaveLength(2);
      expect(handle.store.getSnapshot().facets?.total).toBe(120);
      handle.destroy();
    } finally {
      env.restore();
    }
  });

  it('左轨 facets 失败不阻塞主列表加载与状态提交', async () => {
    const env = installStubEnv();
    try {
      const { host } = createHostWithLegacy();
      const api = makeMockApi({
        fetchFacets: vi.fn().mockRejectedValue(new Error('facets 500')),
      });
      const handle = mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false })!;
      await flushMicrotasks();

      expect(handle.store.getSnapshot().items).toHaveLength(2);
      expect(handle.store.getSnapshot().facetsError).toContain('facets 500');
      handle.destroy();
    } finally {
      env.restore();
    }
  });

  it('重复挂载同一宿主走幂等 SWR 刷新而非重复创建 DOM', async () => {
    const env = installStubEnv();
    try {
      const { host } = createHostWithLegacy();
      const api = makeMockApi();
      const h1 = mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false })!;
      await flushMicrotasks();
      const h2 = mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false })!;
      await flushMicrotasks();

      expect(h2).toBe(h1);
      expect(host.children.filter((c) => c.getAttribute('data-ms-mat2-root') === '1')).toHaveLength(1);
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(2);
      h1.destroy();
    } finally {
      env.restore();
    }
  });

  it('无宿主元素时优雅返回 null 且不抛异常', () => {
    const env = installStubEnv();
    try {
      expect(mountMaterialView(null)).toBeNull();
    } finally {
      env.restore();
    }
  });
});

// ── 8. Phase 3：SSE 增量自动刷新与事件桥 ────────────────────────────

describe('material/index Phase 3 SSE 增量自动刷新与事件桥', () => {
  function createHost(): StubEl {
    const host = new StubEl('section');
    host.id = 'view-material';
    host.classList.add('view', 'is-active');
    return host;
  }

  function createMockSseBus() {
    const map = new Map<string, Set<(data: Record<string, unknown>) => void>>();
    const sseOn: MaterialSseSubscribe = (eventType, handler) => {
      let set = map.get(eventType);
      if (!set) {
        set = new Set();
        map.set(eventType, set);
      }
      const wrapped = (data: Record<string, unknown>) =>
        handler(data as never, { id: 1, type: eventType, data: data as never });
      set.add(wrapped);
      return () => {
        set?.delete(wrapped);
        if (set && set.size === 0) map.delete(eventType);
      };
    };
    const emit = (eventType: string, data: Record<string, unknown> = {}) => {
      for (const fn of map.get(eventType) ?? []) fn(data);
    };
    return { sseOn, emit, listenerCount: () => Array.from(map.values()).reduce((s, x) => s + x.size, 0) };
  }

  it('isMaterialRefreshJob 仅放行素材写入类任务与无 kind 兜底，过滤发布/朗读等无关任务', () => {
    expect(isMaterialRefreshJob({ kind: 'ingest' })).toBe(true);
    expect(isMaterialRefreshJob({ kind: 'book_fetch' })).toBe(true);
    expect(isMaterialRefreshJob({ kind: 'clip' })).toBe(true);
    expect(isMaterialRefreshJob({ job: { kind: 'deconstruct' } })).toBe(true);
    expect(isMaterialRefreshJob({})).toBe(true);
    expect(isMaterialRefreshJob({ kind: 'publish' })).toBe(false);
    expect(isMaterialRefreshJob({ kind: 'tts_generate' })).toBe(false);
    expect(isMaterialRefreshJob({ kind: 'adapt' })).toBe(false);
  });

  it('SSE 高频事件在防抖窗口内合批为单次静默刷新，且忽略无关 job.done', async () => {
    const env = installStubEnv();
    try {
      const host = createHost();
      const api = makeMockApi();
      const bus = createMockSseBus();
      const handle = mountMaterialView(host as unknown as HTMLElement, {
        api,
        syncHash: false,
        sseOn: bus.sseOn,
        sseDebounceMs: 25,
      })!;
      await flushMicrotasks();
      expect(api.fetchFacets).toHaveBeenCalledTimes(1);
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(1);

      // 无关任务不触发刷新
      bus.emit('job.done', { kind: 'publish' });
      await new Promise((r) => setTimeout(r, 40));
      expect(api.fetchFacets).toHaveBeenCalledTimes(1);
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(1);

      // 连续 4 个素材相关事件合批为 1 次刷新
      bus.emit('job.done', { kind: 'ingest' });
      bus.emit('material.created', { id: 'mat_new' });
      bus.emit('material.updated', { id: 'mat_0001' });
      bus.emit('system.resync_required', {});
      await new Promise((r) => setTimeout(r, 45));
      expect(api.fetchFacets).toHaveBeenCalledTimes(2);
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(2);

      handle.destroy();
      expect(bus.listenerCount()).toBe(0);
    } finally {
      env.restore();
    }
  });

  it('ms:materials-changed 事件桥触发静默刷新，视图隐藏时仅标脏并在回访时生效', async () => {
    const env = installStubEnv();
    try {
      const host = createHost();
      const api = makeMockApi();
      const bus = createMockSseBus();
      const handle = mountMaterialView(host as unknown as HTMLElement, {
        api,
        syncHash: false,
        sseOn: bus.sseOn,
        sseDebounceMs: 20,
      })!;
      await flushMicrotasks();
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(1);

      // 可见态派发 ms:materials-changed -> 防抖后刷新
      for (const fn of env.winListeners.get('ms:materials-changed') ?? []) fn({ detail: { source: 'spark' } });
      await new Promise((r) => setTimeout(r, 40));
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(2);

      // 视图隐藏时收到 SSE 事件 -> 不立即发请求，仅标脏
      host.hidden = true;
      bus.emit('material.deleted', { id: 'mat_0001' });
      await new Promise((r) => setTimeout(r, 40));
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(2);

      // 切回可见并重新挂载 -> 消费脏标记触发刷新
      host.hidden = false;
      mountMaterialView(host as unknown as HTMLElement, { api, syncHash: false, sseOn: bus.sseOn });
      await flushMicrotasks();
      expect(api.fetchMaterialsSlim).toHaveBeenCalledTimes(3);

      handle.destroy();
      expect(env.winListeners.get('ms:materials-changed') ?? []).toHaveLength(0);
    } finally {
      env.restore();
    }
  });
});
