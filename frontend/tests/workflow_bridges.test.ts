import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { StagingTray, TRAY_MAX_ITEMS, TRAY_STORAGE_KEY } from '../src/core/staging_tray';
import {
  buildWorkflowHash,
  canonicalViewName,
  parseWorkflowHash,
  stripWorkflowParams,
} from '../src/core/workflow_context';
import {
  addBookSelectionToTray,
  buildTrayItemsFromBK,
  formatBookEngineError,
  selectedChaptersFromBK,
  shouldUseBundleMode,
} from '../src/views/books_bridge';
import {
  collectIncomingComposeAssets,
  createComposeSessionFromContext,
  formatBookengineGuidance,
} from '../src/views/context_banners';
import {
  buildTraySeedBody,
  createBookFromContext,
  trayKindLabel,
} from '../src/views/context_book_bridge';
import { extractDeconstructPrefillFromHash } from '../src/views/deconstruct_panel';
import {
  filterCompatiblePipelines,
  renderMaterialBookCard,
} from '../src/views/material_books_panel';
import {
  buildPipelineOverrides,
  savePipelineOutputToMaterial,
  savePipelineOutputToTray,
} from '../src/views/pipeline_bridge';
import { groupTrayItems } from '../src/views/staging_tray_ui';

function makeMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
  };
}

describe('StagingTray (musespiral.staging_tray.v1)', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', makeMemoryStorage());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('supports add, dedup, remove, clear and persists to localStorage', () => {
    const tray = new StagingTray(TRAY_STORAGE_KEY);
    expect(tray.count()).toBe(0);

    const events: number[] = [];
    const unsub = tray.subscribe((items) => events.push(items.length));

    const r1 = tray.add({ id: 'mat:1', kind: 'material', title: '素材一', ref: { materialId: '1' } });
    expect(r1).toEqual({ added: true, replaced: false, count: 1, truncated: false });
    expect(tray.has('mat:1')).toBe(true);

    // Dedup replaces existing entry
    const r2 = tray.add({ id: 'mat:1', kind: 'material', title: '素材一（新）', ref: { materialId: '1' } });
    expect(r2).toEqual({ added: false, replaced: true, count: 1, truncated: false });
    expect(tray.list()[0]?.title).toBe('素材一（新）');

    // Re-hydrate from localStorage
    const tray2 = new StagingTray(TRAY_STORAGE_KEY);
    expect(tray2.count()).toBe(1);
    expect(tray2.list()[0]?.id).toBe('mat:1');

    expect(tray2.remove('mat:1')).toBe(true);
    expect(tray2.count()).toBe(0);

    tray2.add({ id: 'book:b1', kind: 'book', title: '《诡秘之主》', ref: {} });
    expect(tray2.byKind('book')).toHaveLength(1);
    tray2.clear();
    expect(tray2.count()).toBe(0);

    unsub();
    expect(events).toEqual([1, 1]);
  });

  it('enforces the 50-item cap', () => {
    const tray = new StagingTray('test.tray.cap');
    for (let i = 0; i < TRAY_MAX_ITEMS + 15; i++) {
      tray.add({ id: `mat:${i}`, kind: 'material', title: `Item ${i}`, ref: {} });
    }
    expect(tray.count()).toBe(TRAY_MAX_ITEMS);
    expect(tray.list()[0]?.id).toBe(`mat:${TRAY_MAX_ITEMS + 14}`);
  });

  it('#28: add() reports truncation instead of silently dropping the oldest', () => {
    const tray = new StagingTray('test.tray.trunc');
    // 未满：入篮不截断
    const under = tray.add({ id: 'mat:0', kind: 'material', title: 'A', ref: {} });
    expect(under.truncated).toBe(false);

    // 填满到上限：最后一次刚好落在 cap，仍未截断
    for (let i = 1; i < TRAY_MAX_ITEMS; i++) {
      tray.add({ id: `mat:${i}`, kind: 'material', title: `Item ${i}`, ref: {} });
    }
    expect(tray.count()).toBe(TRAY_MAX_ITEMS);

    // 已满再入新条目：截断 = true，最旧一条被移出
    const overflow = tray.add({ id: 'mat:new', kind: 'material', title: '溢出', ref: {} });
    expect(overflow.truncated).toBe(true);
    expect(overflow.count).toBe(TRAY_MAX_ITEMS);
    expect(tray.list()[0]?.id).toBe('mat:new');
    expect(tray.list().some((it) => it.id === 'mat:0')).toBe(false);

    // 已满但替换既有条目（去重刷新）不算截断
    const replaced = tray.add({ id: 'mat:new', kind: 'material', title: '溢出改', ref: {} });
    expect(replaced.truncated).toBe(false);
    expect(replaced.replaced).toBe(true);
  });

  it('groups items in canonical kind order', () => {
    const groups = groupTrayItems([
      { id: 'art:1', kind: 'article', title: '文章', ref: {}, addedAt: '2026-12-07T00:00:00Z' },
      { id: 'mat:1', kind: 'material', title: '素材', ref: {}, addedAt: '2026-12-07T00:00:00Z' },
      { id: 'book:1', kind: 'book', title: '书', ref: {}, addedAt: '2026-12-07T00:00:00Z' },
    ]);
    expect(groups.map((g) => g.kind)).toEqual(['material', 'book', 'article']);
  });
});

describe('workflow_context hash contract', () => {
  it('parses all 6 views and normalizes #manuscript to book', () => {
    expect(canonicalViewName('#manuscript')).toBe('book');
    const c1 = parseWorkflowHash('#compose?from=material&mids=m1,m2,m1&title=Test');
    expect(c1.view).toBe('compose');
    expect(c1.from).toBe('material');
    expect(c1.mids).toEqual(['m1', 'm2']);
    expect(c1.title).toBe('Test');

    const c2 = parseWorkflowHash('#manuscript?from=deconstruct&template=hero-arc');
    expect(c2.view).toBe('book');
    expect(c2.from).toBe('deconstruct');
    expect(c2.template).toBe('hero-arc');

    const c3 = parseWorkflowHash('#books?tab=decon&sourceUrl=https%3A%2F%2Fs&bookUrl=https%3A%2F%2Fb&name=Book');
    expect(c3.view).toBe('books');
    expect(c3.tab).toBe('decon');
    expect(c3.sourceUrl).toBe('https://s');
    expect(c3.bookUrl).toBe('https://b');

    const c4 = parseWorkflowHash('#plugin-run?id=video-to-article&from=tray');
    expect(c4.view).toBe('plugin-run');
    expect(c4.id).toBe('video-to-article');
    expect(c4.from).toBe('tray');
  });

  it('builds and strips transient workflow params cleanly', () => {
    const h = buildWorkflowHash('plugin-run', { id: 'p1', from: 'material', mids: ['a', 'b'], empty: '' });
    expect(h).toBe('#plugin-run?id=p1&from=material&mids=a%2Cb');
    expect(stripWorkflowParams(h, ['id'])).toBe('#plugin-run?id=p1');
    expect(stripWorkflowParams('#design?article=foo.md&from=tray&title=Hi', ['article'])).toBe('#design?article=foo.md');
  });
});

describe('books_bridge & deconstruct_panel prefill', () => {
  it('selects bundle mode when >30 chapters or explicitly toggled', () => {
    expect(shouldUseBundleMode(10, false)).toBe(false);
    expect(shouldUseBundleMode(30, false)).toBe(false);
    expect(shouldUseBundleMode(31, false)).toBe(true);
    expect(shouldUseBundleMode(5, true)).toBe(true);
  });

  it('extracts selected chapters from classic BK state', () => {
    const chaps = selectedChaptersFromBK({
      bookUrl: 'https://b',
      sourceUrl: 'https://s',
      name: '测试书',
      toc: [
        { url: 'u1', index: 1, title: '第一章' },
        { url: 'u2', index: 2, title: '第二章' },
      ],
      sel: { u2: true },
    });
    expect(chaps).toEqual([{ url: 'u2', index: 2, title: '第二章' }]);
  });

  it('extracts deconstruct prefill from hash for both bookengine and localbook', () => {
    const p1 = extractDeconstructPrefillFromHash('#books?tab=decon&sourceUrl=http://s&bookUrl=http://b&name=X');
    expect(p1).toEqual({ sourceKind: 'bookengine', sourceUrl: 'http://s', bookUrl: 'http://b', label: 'X' });

    const p2 = extractDeconstructPrefillFromHash('#books?tab=decon&localBookId=abc123&name=L');
    expect(p2).toEqual({ sourceKind: 'local', localBookId: 'abc123', label: 'L' });

    expect(extractDeconstructPrefillFromHash('#books?tab=decon')).toBeUndefined();
  });
});

describe('material_books_panel & pipeline_bridge', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('ranks compatible pipelines first for given material types', () => {
    const ranked = filterCompatiblePipelines(
      [
        { id: 'img-ocr', name: '图片识别' },
        { id: 'video-to-article', name: '视频转文章' },
      ],
      ['video'],
    );
    expect(ranked[0]?.id).toBe('video-to-article');
    expect(ranked[0]?.compatible).toBe(true);
    expect(ranked[1]?.compatible).toBe(false);
  });

  it('renders book card with bundle & deconstruct badges', () => {
    const html = renderMaterialBookCard({
      book_key: '诡秘之主::乌贼',
      name: '诡秘之主',
      author: '乌贼',
      source_name: '起点',
      chapter_count: 100,
      distilled_count: 15,
      bundle_id: 'mat-bundle-1',
      bundle_chapters_count: 100,
      material_ids: ['m1', 'm2'],
      deconstruct_run_id: 'dec-123',
    });
    expect(html).toContain('诡秘之主');
    expect(html).toContain('整书聚合包');
    expect(html).toContain('已拆书');
    expect(html).toContain('data-bk-act="decon"');
  });

  it('builds pipeline config_overrides targeting source node', () => {
    const ov = buildPipelineOverrides(
      [
        { id: 'n-transform', kind: 'transform', plugin: 'summarize' },
        { id: 'n-src', kind: 'source', plugin: 'material-input' },
      ],
      ['m1', 'm2'],
    );
    expect(ov).toEqual({ 'n-src': { material_ids: ['m1', 'm2'] } });
    expect(buildPipelineOverrides([], ['m1'])).toEqual({});
  });

  it('submits save-material with confirm: true', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ ok: true, id: 'mat-99', dedup: false, title: 'article.md' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    const res = await savePipelineOutputToMaterial({
      run_id: 'pl-123',
      artifact: 'article.md',
      tags: ['pipeline:demo'],
    });
    expect(res.id).toBe('mat-99');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/pipelines/runs/save-material');
    expect(JSON.parse(String(init.body))).toEqual({
      confirm: true,
      run_id: 'pl-123',
      artifact: 'article.md',
      tags: ['pipeline:demo'],
    });
  });

  it('FE-3: savePipelineOutputToTray saves idempotently and pushes material into stagingTray (artifact & inline)', async () => {
    vi.stubGlobal('localStorage', makeMemoryStorage());
    const tray = new StagingTray('test.tray.pipe');
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ ok: true, id: 'mat-art-1', dedup: false, title: '成稿.md' }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ ok: true, id: 'mat-seg-2', dedup: true, title: '转写切片' }),
      });
    vi.stubGlobal('fetch', fetchMock);

    const r1 = await savePipelineOutputToTray(
      { run_id: 'pl-1', pipe_id: 'video-to-article', artifact: 'article.md' },
      tray,
    );
    expect(r1).toEqual({ id: 'mat-art-1', title: '成稿.md', dedup: false, trayCount: 1 });
    expect(tray.has('mat:mat-art-1')).toBe(true);
    expect(tray.list()[0]?.ref).toMatchObject({
      materialId: 'mat-art-1',
      runId: 'pl-1',
      pipeId: 'video-to-article',
      artifact: 'article.md',
    });

    const r2 = await savePipelineOutputToTray(
      { run_id: 'pl-1', pipe_id: 'video-to-article', node_id: 'n-asr', port: 'segments', fallbackTitle: '转写/切片' },
      tray,
    );
    expect(r2).toEqual({ id: 'mat-seg-2', title: '转写切片', dedup: true, trayCount: 2 });
    expect(tray.has('mat:mat-seg-2')).toBe(true);
    expect(tray.list()[0]?.ref).toMatchObject({
      materialId: 'mat-seg-2',
      runId: 'pl-1',
      node_id: 'n-asr',
      port: 'segments',
    });
  });
});

describe('FE-2: books_bridge multi-chapter tray push & bookengine guidance', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', makeMemoryStorage());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('pushes each selected chapter as kind="chapter" so 2 chapters + 2 materials shows badge 4', () => {
    const tray = new StagingTray('test.tray.fe2');
    tray.add({ id: 'mat:img-1', kind: 'material', title: '配图一', ref: { materialId: 'img-1' } });
    tray.add({ id: 'mat:clip-2', kind: 'material', title: '剪藏二', ref: { materialId: 'clip-2' } });

    const bk = {
      bookUrl: 'https://b/1',
      sourceUrl: 'https://s/1',
      name: '诡秘之主',
      info: { name: '诡秘之主', author: '爱潜水的乌贼', sourceName: '起点' },
      toc: [
        { url: 'u1', index: 1, title: '绯红' },
        { url: 'u2', index: 2, title: '情况' },
        { url: 'u3', index: 3, title: '梅丽莎' },
      ],
      sel: { u1: true, u3: true },
    };

    const res = addBookSelectionToTray(bk, tray);
    expect(res).toEqual({ mode: 'chapters', count: 2, bookName: '诡秘之主' });
    expect(tray.count()).toBe(4);
    const chapters = tray.byKind('chapter');
    expect(chapters).toHaveLength(2);
    expect(chapters.map((c) => c.id).sort()).toEqual(['chapter:https://b/1:1', 'chapter:https://b/1:3']);
    expect(chapters[0]?.ref).toMatchObject({
      sourceUrl: 'https://s/1',
      bookUrl: 'https://b/1',
      bookName: '诡秘之主',
    });
  });

  it('pushes a single kind="book" item when 0 chapters are selected', () => {
    const items = buildTrayItemsFromBK({
      bookUrl: 'https://b/2',
      sourceUrl: 'https://s/2',
      name: '三体',
      toc: [{ url: 'u1', index: 1, title: '科学边界' }],
      sel: {},
    });
    expect(items).toHaveLength(1);
    expect(items[0]?.kind).toBe('book');
    expect(items[0]?.id).toBe('book:https://b/2');
  });

  it('formats clear Chinese guidance when bookengine is offline', () => {
    const msg = formatBookEngineError(new Error('bookengine unavailable: connection refused'));
    expect(msg).toContain('bookengine');
    expect(msg).toContain('启动');
  });
});

describe('FE-1: context_banners canonical /api/compose/new + /api/compose/add + chapter auto-materialization', () => {
  it('materializes pending chapter items via from-chapters then attaches all assets via /api/compose/new and /api/compose/add', async () => {
    const calls: Array<{ path: string; body: Record<string, unknown> }> = [];
    const postMock = vi.fn(async (path: string, body?: unknown) => {
      const payload = (body ?? {}) as Record<string, unknown>;
      calls.push({ path, body: payload });
      if (path === '/api/materials/from-chapters') {
        return { ok: true, job_id: 'job-ch-1' };
      }
      if (path === '/api/compose/new') {
        return { ok: true, slug: payload.slug };
      }
      if (path === '/api/compose/add') {
        return { ok: true, slug: payload.slug };
      }
      throw new Error(`Unexpected endpoint: ${path}`);
    });
    const waitJobMock = vi.fn(async (jobId: string) => {
      expect(jobId).toBe('job-ch-1');
      return { ok: true, result: { materials: ['mat-ch-1', 'mat-ch-2'] } };
    });

    const trayItems = [
      {
        id: 'chapter:https://b/1:1',
        kind: 'chapter' as const,
        title: '《诡秘》第1章 绯红',
        subtitle: '诡秘',
        ref: {
          sourceUrl: 'https://s/1',
          bookUrl: 'https://b/1',
          bookName: '诡秘',
          author: '乌贼',
          chapter: { url: 'u1', index: 1, title: '绯红' },
        },
        addedAt: '2026-12-07T00:00:00Z',
      },
      {
        id: 'chapter:https://b/1:2',
        kind: 'chapter' as const,
        title: '《诡秘》第2章 情况',
        subtitle: '诡秘',
        ref: {
          sourceUrl: 'https://s/1',
          bookUrl: 'https://b/1',
          bookName: '诡秘',
          author: '乌贼',
          chapter: { url: 'u2', index: 2, title: '情况' },
        },
        addedAt: '2026-12-07T00:00:00Z',
      },
      {
        id: 'mat:m1',
        kind: 'material' as const,
        title: '素材1',
        ref: { materialId: 'm1' },
        addedAt: '2026-12-07T00:00:00Z',
      },
      {
        id: 'art:intro',
        kind: 'article' as const,
        title: '旧文引子',
        ref: { articleSlug: 'intro-article' },
        addedAt: '2026-12-07T00:00:00Z',
      },
    ];

    const ctx = parseWorkflowHash('#compose?from=tray');
    const res = await createComposeSessionFromContext(ctx, {
      post: postMock as unknown as typeof import('../src/core/api').postJSON,
      waitJob: waitJobMock,
      trayItems,
      slug: 'tray-draft-1',
    });

    expect(res).toEqual({
      slug: 'tray-draft-1',
      title: '跨视图导入草稿',
      attachedCount: 4,
      failedCount: 0,
      materializedIds: ['mat-ch-1', 'mat-ch-2'],
    });

    // Verify canonical routes only (no /api/compose/create or /api/compose/materials)
    expect(calls.map((c) => c.path)).toEqual([
      '/api/materials/from-chapters',
      '/api/compose/new',
      '/api/compose/add',
      '/api/compose/add',
      '/api/compose/add',
      '/api/compose/add',
    ]);
    expect(calls[0]?.body).toMatchObject({
      confirm: true,
      digest: false,
      mode: 'chapters',
      sourceUrl: 'https://s/1',
      bookUrl: 'https://b/1',
    });
    expect(calls[1]?.body).toEqual({ confirm: true, slug: 'tray-draft-1', title: '跨视图导入草稿' });
    expect(calls[5]?.body).toEqual({ confirm: true, slug: 'tray-draft-1', article_slug: 'intro-article' });
  });

  it('attaches >20 tray materials without any 20-item slice cap', async () => {
    const addedIds: string[] = [];
    const postMock = vi.fn(async (path: string, body?: unknown) => {
      const payload = (body ?? {}) as Record<string, unknown>;
      if (path === '/api/compose/add' && typeof payload.material_id === 'string') {
        addedIds.push(payload.material_id);
      }
      return { ok: true };
    });

    const trayItems = Array.from({ length: 25 }, (_, i) => ({
      id: `mat:m${i}`,
      kind: 'material' as const,
      title: `M${i}`,
      ref: { materialId: `m${i}` },
      addedAt: '2026-12-07T00:00:00Z',
    }));

    const ctx = parseWorkflowHash('#compose?from=tray');
    const res = await createComposeSessionFromContext(ctx, {
      post: postMock as unknown as typeof import('../src/core/api').postJSON,
      trayItems,
      slug: 'bulk-25',
    });

    expect(res.attachedCount).toBe(25);
    expect(addedIds).toHaveLength(25);
  });

  it('surfaces clear Chinese guidance if bookengine is unavailable for chapter-only tray', async () => {
    const warnings: string[] = [];
    const postMock = vi.fn(async () => {
      throw new Error('bookengine unavailable');
    });
    const trayItems = [
      {
        id: 'chapter:https://b/1:1',
        kind: 'chapter' as const,
        title: '第1章',
        ref: {
          sourceUrl: 'https://s/1',
          bookUrl: 'https://b/1',
          bookName: '测试书',
          chapter: { url: 'u1', index: 1, title: '第一章' },
        },
        addedAt: '2026-12-07T00:00:00Z',
      },
    ];
    const ctx = parseWorkflowHash('#compose?from=tray');
    await expect(
      createComposeSessionFromContext(ctx, {
        post: postMock as unknown as typeof import('../src/core/api').postJSON,
        trayItems,
        onWarning: (m) => warnings.push(m),
      }),
    ).rejects.toThrow(/bookengine/);
    expect(warnings[0]).toContain('启动');
    expect(formatBookengineGuidance(new Error('bookengine offline'))).toContain('bookengine');
    expect(collectIncomingComposeAssets(parseWorkflowHash('#compose?from=article&slug=my-post'), []).articleSlugs).toEqual([
      'my-post',
    ]);
  });
});

describe('#35: #book 创作篮取材桥 (context_book_bridge)', () => {
  const trayItems = [
    { id: 'mat:m1', kind: 'material' as const, title: '素材1', ref: { materialId: 'm1' }, addedAt: '2026-12-08T00:00:00Z' },
    { id: 'art:a1', kind: 'article' as const, title: '文章1', ref: { articleSlug: 'a1' }, addedAt: '2026-12-08T00:00:00Z' },
    { id: 'pr:p1', kind: 'prompt' as const, title: '提示1', ref: {}, addedAt: '2026-12-08T00:00:00Z' },
  ];

  it('trayKindLabel 覆盖五类 + 兜底', () => {
    expect(trayKindLabel('material')).toBe('素材');
    expect(trayKindLabel('article')).toBe('文章');
    expect(trayKindLabel('chapter')).toBe('章节');
    expect(trayKindLabel('book')).toBe('书稿');
    expect(trayKindLabel('prompt')).toBe('提示词');
    expect(trayKindLabel('weird')).toBe('参考');
  });

  it('buildTraySeedBody 产 scene 围栏 + 取材参考清单', () => {
    const body = buildTraySeedBody(trayItems);
    expect(body.startsWith('<!-- ms:scene s01 -->\n<!-- /ms:scene -->\n')).toBe(true);
    expect(body).toContain('## 取材参考');
    expect(body).toContain('> 素材：素材1');
    expect(body).toContain('> 文章：文章1');
  });

  it('以创作篮取材新建书稿 + 灌首章参考（零新增路由，仅四条现役接口）', async () => {
    const calls: Array<{ path: string; body: Record<string, unknown> }> = [];
    const postMock = vi.fn(async (path: string, body?: unknown) => {
      calls.push({ path, body: (body ?? {}) as Record<string, unknown> });
      if (path === '/api/book/node/create') return { node_id: 'n000001' };
      return { ok: true };
    });
    const getMock = vi.fn(async (_path: string) => ({ sha256: 'h0' }));
    const res = await createBookFromContext(parseWorkflowHash('#book?from=tray'), {
      post: postMock as unknown as typeof import('../src/core/api').postJSON,
      get: getMock as unknown as typeof import('../src/core/api').getJSON,
      trayItems,
      slug: 'take-1',
      title: '取材书',
    });

    expect(res).toEqual({ slug: 'take-1', title: '取材书', chapterId: 'n000001', sourceCount: 2 });
    // 零新增路由：只用现役四条（create / node/create / node GET / node/save）
    expect(calls.map((c) => c.path)).toEqual([
      '/api/book/create',
      '/api/book/node/create',
      '/api/book/node/save',
    ]);
    expect(getMock).toHaveBeenCalledWith('/api/book/node?slug=take-1&node=n000001');
    expect(calls[0]?.body).toEqual({ confirm: true, slug: 'take-1', title: '取材书' });
    expect(calls[1]?.body).toMatchObject({ confirm: true, slug: 'take-1', kind: 'chapter' });
    expect(calls[2]?.body).toMatchObject({ confirm: true, slug: 'take-1', node_id: 'n000001', base_sha256: 'h0' });
    const text = String(calls[2]?.body.text ?? '');
    expect(text).toContain('> 素材：素材1');
    expect(text).toContain('> 文章：文章1');
    expect(text).not.toContain('提示1'); // prompt 类不作为取材参考
  });

  it('prompt-only 创作篮 → sourceCount 0（仍可建空书稿）', async () => {
    const postMock = vi.fn(async () => ({ node_id: 'n000001', ok: true }));
    const res = await createBookFromContext(parseWorkflowHash('#book?from=tray'), {
      post: postMock as unknown as typeof import('../src/core/api').postJSON,
      get: (async () => ({ sha256: 'h0' })) as unknown as typeof import('../src/core/api').getJSON,
      trayItems: [trayItems[2]!],
      slug: 'p-only',
      title: '仅提示词',
    });
    expect(res.sourceCount).toBe(0);
  });
});
