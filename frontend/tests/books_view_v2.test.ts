/**
 * `#books` 现代 TS 视图全量单元测试（纯 Node 环境，零外部 DOM 库依赖）：
 * 覆盖 store 深链/卷分组/整书聚合阈值、3,906+ 书源虚拟滚动窗口、本地书架/订阅渲染、
 * 非破坏式接管与 destroy 回退、SSE 防抖刷新与隐藏态标脏。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { BooksApiClient, BookChapter, ImportPreviewItem } from '../src/views/books/api';
import {
  BooksStore,
  deterministicCoverGradient,
  filterChapters,
  formatBookEngineError,
  formatEncodingClass,
  formatWanChars,
  groupChaptersByVolume,
  isBooksRefreshJob,
  parseBooksHash,
  selectChapterPreset,
  serializeBooksHash,
  shouldUseBundleMode,
} from '../src/views/books/store';
import {
  calcVirtualWindow,
  filterImportGroups,
  groupImportRows,
  IMPORT_ROW_HEIGHT,
} from '../src/views/books/import_modal';
import { renderLocalShelfHtml } from '../src/views/books/local_shelf';
import { renderSubsHtml } from '../src/views/books/subs';
import { mountBooksView, unmountBooksView } from '../src/views/books/index';

// ── 轻量纯 Node DOM 桩（兼容 mountBooksView 的全部最小 DOM 契约） ──

class StubClassList {
  private set = new Set<string>();
  add(...names: string[]): void {
    for (const n of names) if (n) this.set.add(n);
  }
  remove(...names: string[]): void {
    for (const n of names) this.set.delete(n);
  }
  contains(name: string): boolean {
    return this.set.has(name);
  }
  toggle(name: string, force?: boolean): boolean {
    const on = force !== undefined ? force : !this.set.has(name);
    if (on) this.set.add(name);
    else this.set.delete(name);
    return on;
  }
  toString(): string {
    return Array.from(this.set).join(' ');
  }
}

class StubEl {
  tagName: string;
  id = '';
  hidden = false;
  disabled = false;
  value = '';
  checked = false;
  style: Record<string, string> = {};
  classList = new StubClassList();
  attrs = new Map<string, string>();
  children: StubEl[] = [];
  parentNode: StubEl | null = null;
  isConnected = true;
  private _innerHTML = '';
  private _textContent = '';
  private listeners = new Map<string, Set<(...args: unknown[]) => void>>();

  constructor(tagName = 'div') {
    this.tagName = tagName.toUpperCase();
  }

  get className(): string {
    return this.classList.toString();
  }
  set className(v: string) {
    this.classList = new StubClassList();
    for (const part of String(v || '').split(/\s+/)) {
      if (part) this.classList.add(part);
    }
  }

  get childElementCount(): number {
    return this.children.length;
  }

  get innerHTML(): string {
    return this._innerHTML;
  }
  set innerHTML(v: string) {
    this._innerHTML = String(v);
    this._textContent = this._innerHTML.replace(/<[^>]+>/g, '');
  }

  get textContent(): string {
    return this._textContent;
  }
  set textContent(v: string) {
    this._textContent = String(v);
  }

  setAttribute(k: string, v: string): void {
    this.attrs.set(k, String(v));
    if (k === 'id') this.id = String(v);
  }
  getAttribute(k: string): string | null {
    return this.attrs.get(k) ?? null;
  }
  hasAttribute(k: string): boolean {
    return this.attrs.has(k);
  }

  appendChild(child: StubEl): StubEl {
    child.parentNode = this;
    child.isConnected = this.isConnected;
    this.children.push(child);
    return child;
  }

  remove(): void {
    if (this.parentNode) {
      this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
      this.parentNode = null;
    }
    this.isConnected = false;
  }

  contains(other: unknown): boolean {
    return other === this || this.children.includes(other as StubEl);
  }

  addEventListener(type: string, fn: (...args: unknown[]) => void): void {
    let set = this.listeners.get(type);
    if (!set) {
      set = new Set();
      this.listeners.set(type, set);
    }
    set.add(fn);
  }

  removeEventListener(type: string, fn: (...args: unknown[]) => void): void {
    this.listeners.get(type)?.delete(fn);
  }

  focus(): void {}
  select(): void {}

  querySelector(sel: string): StubEl | null {
    const key = sel.replace(/^\[|\]$/g, '');
    let found = this.children.find((c) => c.getAttribute('data-stub-sel') === key);
    if (!found) {
      found = new StubEl('div');
      found.setAttribute('data-stub-sel', key);
      this.appendChild(found);
    }
    return found;
  }

  querySelectorAll(): StubEl[] {
    return [];
  }
}

function makeFakeApi(overrides: Partial<BooksApiClient> = {}): BooksApiClient {
  return {
    getEngineStatus: vi.fn().mockResolvedValue({ status: 'ok', version: '1.2.0', mock: false }),
    enableDemoMode: vi.fn().mockResolvedValue({ ok: true, status: 'mock' }),
    searchBooks: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    getBookInfo: vi.fn().mockResolvedValue({ name: '测试书', author: '作者甲' }),
    getBookToc: vi.fn().mockResolvedValue({ chapters: [] }),
    importChaptersToMaterials: vi.fn().mockResolvedValue({ ok: true, job_id: 'j-mat-1' }),
    exportBookTxt: vi.fn().mockResolvedValue({ ok: true, job_id: 'j-exp-1' }),
    getJob: vi.fn().mockResolvedValue({ status: 'done', result: {} }),
    waitJob: vi.fn().mockResolvedValue({ status: 'done', result: {} }),
    getAgentRunSteps: vi.fn().mockResolvedValue([]),
    cancelJob: vi.fn().mockResolvedValue({ ok: true }),
    listLocalBooks: vi.fn().mockResolvedValue({ books: [] }),
    addLocalBook: vi.fn().mockResolvedValue({ ok: true }),
    removeLocalBook: vi.fn().mockResolvedValue({ ok: true }),
    listSubs: vi.fn().mockResolvedValue({ subs: [] }),
    addSub: vi.fn().mockResolvedValue({ ok: true }),
    deleteSub: vi.fn().mockResolvedValue({ ok: true }),
    refreshSub: vi.fn().mockResolvedValue({ ok: true, count: 10 }),
    previewImportSources: vi.fn().mockResolvedValue({ ok: true, items: [] }),
    applyImportSources: vi.fn().mockResolvedValue({ ok: true, added: 1, updated: 0, skipped: 0 }),
    ...overrides,
  };
}

describe('#books store 纯函数与 SWR 状态管理', () => {
  it('parseBooksHash 与 serializeBooksHash 完整兼容四栏与深链', () => {
    expect(parseBooksHash('#books')).toMatchObject({ tab: 'search', legacy: false });
    expect(parseBooksHash('#books?legacy_books=1')).toMatchObject({ legacy: true });
    expect(parseBooksHash('#books?tab=local')).toMatchObject({ tab: 'local' });
    expect(parseBooksHash('#books?tab=subs')).toMatchObject({ tab: 'subs' });

    const deconLocal = parseBooksHash('#books?tab=decon&localBookId=lb-42&name=%E6%B5%8B%E8%AF%95');
    expect(deconLocal).toMatchObject({ tab: 'decon', localBookId: 'lb-42', name: '测试' });

    const detail = parseBooksHash('#books?book=%2Fmock%2Fb1&source=mock-src-1&name=Book1');
    expect(detail).toMatchObject({
      tab: 'search',
      bookUrl: '/mock/b1',
      sourceUrl: 'mock-src-1',
      name: 'Book1',
    });

    expect(serializeBooksHash({ tab: 'local' })).toBe('#books?tab=local');
    expect(serializeBooksHash({ tab: 'search', search: '诡秘' })).toBe('#books?search=%E8%AF%A1%E7%A7%98');
    expect(
      serializeBooksHash({ tab: 'decon', localBookId: 'lb-9', name: 'Test' }),
    ).toBe('#books?tab=decon&localBookId=lb-9&name=Test');
  });

  it('groupChaptersByVolume 正确按卷标切分并保留原始索引', () => {
    const chs: BookChapter[] = [
      { title: '第一卷 起始', url: '', isVolume: true },
      { title: '第1章 初遇', url: '/c1' },
      { title: '第2章 转折', url: '/c2' },
      { title: '第二卷 进阶', url: '' },
      { title: '第3章 爆发', url: '/c3' },
    ];
    const groups = groupChaptersByVolume(chs);
    expect(groups).toHaveLength(2);
    expect(groups[0].name).toBe('第一卷 起始');
    expect(groups[0].chapters.map((c) => c.idx)).toEqual([1, 2]);
    expect(groups[1].name).toBe('第二卷 进阶');
    expect(groups[1].chapters.map((c) => c.idx)).toEqual([4]);
  });

  it('selectChapterPreset 跳过卷头并支持 l5/l10/all/range/none', () => {
    const chs: BookChapter[] = [
      { title: '第一卷', url: '', isVolume: true },
      ...Array.from({ length: 12 }, (_, i) => ({ title: `第${i + 1}章`, url: `/c${i + 1}` })),
    ];
    expect(selectChapterPreset(chs, 'l5').size).toBe(5);
    expect(selectChapterPreset(chs, 'l10').size).toBe(10);
    expect(selectChapterPreset(chs, 'all').size).toBe(12);
    expect(selectChapterPreset(chs, 'none').size).toBe(0);
    expect(Array.from(selectChapterPreset(chs, 'range', { start: 3, end: 5 }))).toEqual([3, 4, 5]);
  });

  it('filterChapters 大小写不敏感且不修改原数组', () => {
    const src = [
      { title: '第1章 Alpha 启程', url: '/1', idx: 0 },
      { title: '第2章 Beta 决战', url: '/2', idx: 1 },
    ];
    const hit = filterChapters(src, 'alpha');
    expect(hit).toHaveLength(1);
    expect(hit[0].idx).toBe(0);
    expect(src).toHaveLength(2);
  });

  it('shouldUseBundleMode 严格遵循 >30 章自动聚合包阈值', () => {
    expect(shouldUseBundleMode(10, false)).toBe(false);
    expect(shouldUseBundleMode(30, false)).toBe(false);
    expect(shouldUseBundleMode(31, false)).toBe(true);
    expect(shouldUseBundleMode(5, true)).toBe(true);
  });

  it('编码配色、万字格式、确定性渐变封面与错误翻译口径一致', () => {
    expect(formatEncodingClass('utf-8')).toBe('jade');
    expect(formatEncodingClass('gb18030')).toBe('amber');
    expect(formatEncodingClass('big5')).toBe('indigo');
    expect(formatEncodingClass('latin1')).toBe('');

    expect(formatWanChars(125000)).toBe('12.5 万字');
    expect(formatWanChars(850)).toBe('850 字');
    expect(formatWanChars(0)).toBe('');

    expect(deterministicCoverGradient('book-1')).toBe(deterministicCoverGradient('book-1'));
    expect(formatBookEngineError(new Error('HTTP 503 Service Unavailable'))).toContain('演示模式');
    expect(formatBookEngineError(new Error('request timeout'))).toContain('超时');

    expect(isBooksRefreshJob({ kind: 'book_export_txt' })).toBe(true);
    expect(isBooksRefreshJob({ job: { kind: 'book_fetch' } })).toBe(true);
    expect(isBooksRefreshJob({ kind: 'publish' })).toBe(false);
  });

  it('BooksStore SWR 缓存新鲜度与 invalidateSwr 正常工作', () => {
    const store = new BooksStore();
    expect(store.isLocalFresh()).toBe(false);
    store.markLocalLoaded([{ id: 'b1', title: '测试' }]);
    expect(store.isLocalFresh()).toBe(true);
    expect(store.getSnapshot().localBooks).toHaveLength(1);
    store.invalidateSwr();
    expect(store.isLocalFresh()).toBe(false);
  });
});

describe('#books 书源导入弹窗 3,906+ 虚拟滚动与去重筛选', () => {
  it('calcVirtualWindow 在 3,906 条书源下恒定渲染 < 40 行且上下垫高精确', () => {
    const total = 3906;
    const viewport = 360; // 12 visible rows @ 30px
    const top = calcVirtualWindow(total, 0, viewport);
    expect(top.end - top.start).toBeLessThan(40);
    expect(top.padTop).toBe(0);
    expect(top.padTop + (top.end - top.start) * IMPORT_ROW_HEIGHT + top.padBottom).toBe(
      total * IMPORT_ROW_HEIGHT,
    );

    const mid = calcVirtualWindow(total, 60000, viewport);
    expect(mid.end - mid.start).toBeLessThan(40);
    expect(mid.start).toBeGreaterThan(1900);
    expect(mid.padTop + (mid.end - mid.start) * IMPORT_ROW_HEIGHT + mid.padBottom).toBe(
      total * IMPORT_ROW_HEIGHT,
    );

    const bot = calcVirtualWindow(total, total * IMPORT_ROW_HEIGHT, viewport);
    expect(bot.end).toBe(total);
    expect(bot.padBottom).toBe(0);
  });

  it('groupImportRows 按 URL 去重并保留多版本副本，filterImportGroups 支持三轴过滤', () => {
    const items: ImportPreviewItem[] = [
      { bookSourceUrl: 'src-alpha', bookSourceName: '书源A', bookSourceGroup: '精选', status: 'new' },
      { bookSourceUrl: 'src-alpha', bookSourceName: '书源A-旧版', bookSourceGroup: '精选', status: 'same' },
      { bookSourceUrl: 'src-beta', bookSourceName: '书源B', bookSourceGroup: '网文', status: 'update' },
    ];
    const grouped = groupImportRows(items);
    expect(grouped).toHaveLength(2);
    expect(grouped[0].duplicates).toHaveLength(1);

    const onlyUpdate = filterImportGroups(grouped, { status: 'update', group: '', keyword: '' });
    expect(onlyUpdate.map((g) => g.primary.bookSourceName)).toEqual(['书源B']);

    const byGroupAndKw = filterImportGroups(grouped, { status: 'all', group: '精选', keyword: 'alpha' });
    expect(byGroupAndKw).toHaveLength(1);
  });
});

describe('#books 本地书架与订阅面板纯渲染', () => {
  it('renderLocalShelfHtml 诚实展示 fixed 结构警示与编码色标', () => {
    const html = renderLocalShelfHtml(
      [
        { id: 'lb1', title: '测试小说', chapters: 0, chars: 250000, charset: 'gb18030', structure: 'fixed' },
        { id: 'lb2', title: 'UTF小说', chapters: 80, chars: 120000, charset: 'utf-8', structure: 'chapters' },
      ],
      { loading: false, error: '' },
    );
    expect(html).toContain('未识别章节结构');
    expect(html).toContain('amber');
    expect(html).toContain('jade');
    expect(html).toContain('25.0 万字');
    expect(html).toContain('80 章');
  });

  it('renderSubsHtml 正确渲染订阅行与空态', () => {
    const empty = renderSubsHtml([], { loading: false, error: '' });
    expect(empty).toContain('暂无书源订阅');

    const withRows = renderSubsHtml(
      [{ url: '/mock/sub-a.json', name: '主力书源', count: 120, update_interval_h: 12, silent_update: true }],
      { loading: false, error: '' },
    );
    expect(withRows).toContain('主力书源');
    expect(withRows).toContain('120');
    expect(withRows).toContain('12h · 静默');
  });
});

describe('#books 主视图非破坏式接管、SSE 自动刷新与隐藏态标脏', () => {
  const origDoc = globalThis.document;
  const origWin = globalThis.window;
  let winListeners: Map<string, Set<(...args: unknown[]) => void>>;
  let docListeners: Map<string, Set<(...args: unknown[]) => void>>;

  beforeEach(() => {
    vi.useFakeTimers();
    winListeners = new Map();
    docListeners = new Map();

    const fakeDoc = {
      createElement: (tag: string) => new StubEl(tag),
      getElementById: () => null,
      addEventListener: (type: string, fn: (...args: unknown[]) => void) => {
        if (!docListeners.has(type)) docListeners.set(type, new Set());
        docListeners.get(type)!.add(fn);
      },
      removeEventListener: (type: string, fn: (...args: unknown[]) => void) => {
        docListeners.get(type)?.delete(fn);
      },
    };
    const fakeWin = {
      location: { hash: '#books?tab=local' },
      history: { replaceState: vi.fn() },
      addEventListener: (type: string, fn: (...args: unknown[]) => void) => {
        if (!winListeners.has(type)) winListeners.set(type, new Set());
        winListeners.get(type)!.add(fn);
      },
      removeEventListener: (type: string, fn: (...args: unknown[]) => void) => {
        winListeners.get(type)?.delete(fn);
      },
      dispatchEvent: vi.fn(),
    };
    Object.defineProperty(globalThis, 'document', { value: fakeDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: fakeWin, configurable: true });
  });

  afterEach(() => {
    unmountBooksView();
    vi.useRealTimers();
    Object.defineProperty(globalThis, 'document', { value: origDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: origWin, configurable: true });
  });

  it('非破坏式隐藏旧壳子节点并在 destroy() 时原样恢复', async () => {
    const host = new StubEl('section');
    const legacyChild = new StubEl('div');
    host.appendChild(legacyChild);

    const api = makeFakeApi();
    const handle = mountBooksView(host as unknown as HTMLElement, { api, syncHash: false });
    expect(handle).not.toBeNull();
    expect(legacyChild.classList.contains('ms-bk2-legacy-hidden')).toBe(true);
    expect(host.children.length).toBe(2);

    handle!.destroy();
    expect(legacyChild.classList.contains('ms-bk2-legacy-hidden')).toBe(false);
    expect(host.children.length).toBe(1);
  });

  it('SSE job.done (book_export_txt) 300ms 防抖合批刷新，隐藏态仅标脏并在回访时生效', async () => {
    const host = new StubEl('section');
    const sseHandlers = new Map<string, Set<(data: Record<string, unknown>) => void>>();
    const mockSseOn = <T = Record<string, unknown>>(ev: string, fn: (data: T) => void) => {
      if (!sseHandlers.has(ev)) sseHandlers.set(ev, new Set());
      sseHandlers.get(ev)!.add(fn as (data: Record<string, unknown>) => void);
      return () => {
        sseHandlers.get(ev)?.delete(fn as (data: Record<string, unknown>) => void);
      };
    };

    const api = makeFakeApi();
    const handle = mountBooksView(host as unknown as HTMLElement, {
      api,
      syncHash: false,
      sseOn: mockSseOn,
      sseDebounceMs: 300,
    });
    expect(handle).not.toBeNull();
    await vi.runAllTimersAsync();

    const initialLocalCalls = (api.listLocalBooks as ReturnType<typeof vi.fn>).mock.calls.length;
    expect(initialLocalCalls).toBe(1);

    // 连续推送 3 次 book_export_txt，300ms 防抖后应合批为 1 次刷新
    for (let i = 0; i < 3; i += 1) {
      for (const fn of sseHandlers.get('job.done') ?? []) fn({ kind: 'book_export_txt' });
    }
    vi.advanceTimersByTime(299);
    expect((api.listLocalBooks as ReturnType<typeof vi.fn>).mock.calls.length).toBe(initialLocalCalls);
    await vi.advanceTimersByTimeAsync(1);
    expect((api.listLocalBooks as ReturnType<typeof vi.fn>).mock.calls.length).toBe(initialLocalCalls + 1);

    // 隐藏态收到事件不发请求，仅标脏；重新进入时触发刷新
    host.hidden = true;
    for (const fn of sseHandlers.get('job.done') ?? []) fn({ kind: 'book_export_txt' });
    await vi.advanceTimersByTimeAsync(500);
    expect((api.listLocalBooks as ReturnType<typeof vi.fn>).mock.calls.length).toBe(initialLocalCalls + 1);

    host.hidden = false;
    mountBooksView(host as unknown as HTMLElement, { api, syncHash: false, sseOn: mockSseOn });
    await vi.runAllTimersAsync();
    expect((api.listLocalBooks as ReturnType<typeof vi.fn>).mock.calls.length).toBe(initialLocalCalls + 2);
  });
});
