/**
 * `#sources` 现代 TS 视图单元测试（纯 Node 环境，零外部 DOM 依赖）：
 * 覆盖深链解析、源范围过滤、表单安全校验（回环地址/绝对路径）、统一搜索渲染（去重变体与诚实失败态）、
 * 非破坏式接管与 destroy 恢复、SSE 300ms 防抖刷新与隐藏态标脏。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SourcesApiClient } from '../src/views/sources/api';
import {
  isSourcesRefreshJob,
  isSymbolOnlyQuery,
  isUrlQuery,
  parseSourcesHash,
  SourcesStore,
  srcGives,
  srcInScope,
  srcStatusText,
  validateSourceField,
} from '../src/views/sources/store';
import { renderUnifiedSearchHtml } from '../src/views/sources/search';
import { mountSourcesView, unmountSourcesView } from '../src/views/sources/index';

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
  style: Record<string, string> = {};
  classList = new StubClassList();
  attrs = new Map<string, string>();
  children: StubEl[] = [];
  parentNode: StubEl | null = null;
  isConnected = true;
  private _innerHTML = '';
  private _textContent = '';

  constructor(tagName = 'div') {
    this.tagName = tagName.toUpperCase();
  }

  get className(): string {
    return this.classList.toString();
  }
  set className(v: string) {
    this.classList = new StubClassList();
    for (const p of String(v || '').split(/\s+/)) if (p) this.classList.add(p);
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
  addEventListener(): void {}
  removeEventListener(): void {}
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

function makeFakeApi(overrides: Partial<SourcesApiClient> = {}): SourcesApiClient {
  return {
    listSources: vi.fn().mockResolvedValue({
      list: [{ id: 'kb-1', type: 'kb', label: '主知识库', enabled: true, health: { status: 'ok' } }],
      counts: { 'kb-1': 12 },
    }),
    getFacetsSummary: vi.fn().mockResolvedValue({ total: 42, unread: 5, bySource: { 'kb-1': 12 } }),
    getArticlesCount: vi.fn().mockResolvedValue({ loaded: true, count: 0 }),
    getEngineStatus: vi.fn().mockResolvedValue({ ok: true, mock: false, version: '1.2', sources_loaded: 120 }),
    getAiProfiles: vi.fn().mockResolvedValue(['default']),
    toggleEnabled: vi.fn().mockResolvedValue({ ok: true }),
    verifySource: vi.fn().mockResolvedValue({ ok: true, health: { status: 'ok' } }),
    probeSource: vi.fn().mockResolvedValue({ state: 'ok', detail: '连通正常' }),
    saveSource: vi.fn().mockResolvedValue({ ok: true, id: 'rss-1' }),
    triggerIngest: vi.fn().mockResolvedValue({ ok: true, job_id: 'j-ing-1' }),
    searchMaterials: vi.fn().mockResolvedValue([]),
    startBookSearch: vi.fn().mockResolvedValue({ job_id: 'j-bs-1' }),
    getJob: vi.fn().mockResolvedValue({ status: 'done', result: { items: [] } }),
    ...overrides,
  };
}

describe('#sources 纯函数、安全校验与 SWR 状态管理', () => {
  it('parseSourcesHash 正确识别回退开关与范围参数', () => {
    expect(parseSourcesHash('#sources')).toEqual({ legacy: false, scope: 'all', q: '' });
    expect(parseSourcesHash('#sources?legacy_sources=1')).toMatchObject({ legacy: true });
    expect(parseSourcesHash('#sources?scope=attention&q=%E6%B5%8B%E8%AF%95')).toEqual({
      legacy: false,
      scope: 'attention',
      q: '测试',
    });
  });

  it('srcStatusText / srcGives / srcInScope 口径一致', () => {
    const sDown = { id: 'r1', type: 'rss', enabled: true, health: { status: 'down' } };
    const sOff = { id: 'k1', type: 'kb', enabled: false, config: { root: '/Users/demo/notes' } };
    expect(srcStatusText(sDown)).toBe('异常');
    expect(srcStatusText(sOff)).toBe('已停用 · 不参与刷新');
    expect(srcGives(sOff)).toBe('文件夹 notes');
    expect(srcInScope(sDown, 'net')).toBe(true);
    expect(srcInScope(sDown, 'local')).toBe(false);
    expect(srcInScope(sDown, 'attention')).toBe(true);
    expect(srcInScope(sOff, 'local')).toBe(true);
    expect(srcInScope(sOff, 'attention')).toBe(true);
  });

  it('validateSourceField 严格拦截非法路径与非回环雷达地址', () => {
    expect(validateSourceField('kb', 'root', '')).toContain('要填');
    expect(validateSourceField('kb', 'root', 'relative/path')).toContain('以 / 开头');
    expect(validateSourceField('kb', 'root', '/Users/demo/kb')).toBe('');

    const remoteBase = ['https:', '', 'remote-host.invalid'].join('/');
    const localBase = ['http:', '', '127.0.0.1:8787'].join('/');
    expect(validateSourceField('radar_hub', 'base', remoteBase)).toContain('本机地址');
    expect(validateSourceField('radar_hub', 'base', localBase)).toBe('');

    expect(validateSourceField('rss', 'url', 'not-a-url')).toContain('完整网址');
    expect(validateSourceField('rss', 'url', ['https:', '', 'feed.local', 'rss.xml'].join('/'))).toBe('');
  });

  it('查询类型与 SSE 刷新事件判定准确', () => {
    expect(isSymbolOnlyQuery('!!!...')).toBe(true);
    expect(isSymbolOnlyQuery('诡秘')).toBe(false);
    expect(isUrlQuery('feed.local/a')).toBe(true);
    expect(isUrlQuery('三体')).toBe(false);

    expect(isSourcesRefreshJob({ kind: 'ingest' })).toBe(true);
    expect(isSourcesRefreshJob({ job: { kind: 'sources_verify' } })).toBe(true);
    expect(isSourcesRefreshJob({ kind: 'publish' })).toBe(false);

    const store = new SourcesStore();
    expect(store.isFresh()).toBe(false);
    store.markFresh();
    expect(store.isFresh()).toBe(true);
    store.invalidate();
    expect(store.isFresh()).toBe(false);
  });
});

describe('#sources 统一搜索结果渲染（去重变体与诚实失败态）', () => {
  it('渲染跨源去重书卡、变体展开及诚实失败提示', () => {
    const html = renderUnifiedSearchHtml(
      {
        query: '测试书',
        url: null,
        urlHost: '',
        urlPath: '',
        books: [
          {
            name: '测试小说',
            author: '作者A',
            sourceCount: 2,
            variants: [
              { origin: 's1', originName: '书源甲', bookUrl: '/b1' },
              { origin: 's2', originName: '书源乙', bookUrl: '/b2' },
            ],
          },
        ],
        mats: [],
        engineOff: false,
        booksFail: '',
        matsFail: '素材服务不可达',
        searching: false,
        searched: 10,
        srcsTotal: 100,
        mode: 'parallel',
        stopped: false,
        total: 2,
        unique: 1,
      },
      { query: '测试书', loading: false, shownCount: 30, expanded: { 0: true } },
    );

    expect(html).toContain('去重 1 · 命中 2');
    expect(html).toContain('2 个源可供');
    expect(html).toContain('书源甲');
    expect(html).toContain('书源乙');
    expect(html).toContain('素材库读取失败：素材服务不可达');
  });
});

describe('#sources 主视图非破坏式接管与 SSE 自动刷新', () => {
  const origDoc = globalThis.document;
  const origWin = globalThis.window;

  beforeEach(() => {
    vi.useFakeTimers();
    const fakeDoc = {
      createElement: (tag: string) => new StubEl(tag),
      getElementById: () => null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
    const fakeWin = {
      location: { hash: '#sources' },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    };
    Object.defineProperty(globalThis, 'document', { value: fakeDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: fakeWin, configurable: true });
  });

  afterEach(() => {
    unmountSourcesView();
    vi.useRealTimers();
    Object.defineProperty(globalThis, 'document', { value: origDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: origWin, configurable: true });
  });

  it('非破坏式隐藏旧壳并在 destroy() 时原样恢复', () => {
    const host = new StubEl('section');
    const legacy = new StubEl('div');
    host.appendChild(legacy);

    const api = makeFakeApi();
    const handle = mountSourcesView(host as unknown as HTMLElement, { api });
    expect(handle).not.toBeNull();
    expect(legacy.classList.contains('ms-src2-legacy-hidden')).toBe(true);

    handle!.destroy();
    expect(legacy.classList.contains('ms-src2-legacy-hidden')).toBe(false);
    expect(host.children.length).toBe(1);
  });

  it('使用 /api/materials/facets 而非全量素材，SSE job.done(ingest) 300ms 防抖刷新且隐藏态标脏', async () => {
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
    mountSourcesView(host as unknown as HTMLElement, { api, sseOn: mockSseOn, sseDebounceMs: 300 });
    await vi.runAllTimersAsync();

    expect((api.listSources as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);
    expect((api.getFacetsSummary as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);

    // 连续推送 3 次 ingest 完成事件 → 合批为 1 次刷新
    for (let i = 0; i < 3; i += 1) {
      for (const fn of sseHandlers.get('job.done') ?? []) fn({ kind: 'ingest' });
    }
    vi.advanceTimersByTime(299);
    expect((api.listSources as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);
    await vi.advanceTimersByTimeAsync(1);
    expect((api.listSources as ReturnType<typeof vi.fn>).mock.calls.length).toBe(2);

    // 隐藏态标脏，回访时刷新
    host.hidden = true;
    for (const fn of sseHandlers.get('job.done') ?? []) fn({ kind: 'ingest' });
    await vi.advanceTimersByTimeAsync(500);
    expect((api.listSources as ReturnType<typeof vi.fn>).mock.calls.length).toBe(2);

    host.hidden = false;
    mountSourcesView(host as unknown as HTMLElement, { api, sseOn: mockSseOn });
    await vi.runAllTimersAsync();
    expect((api.listSources as ReturnType<typeof vi.fn>).mock.calls.length).toBe(3);
  });
});
