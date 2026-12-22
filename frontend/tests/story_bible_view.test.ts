/**
 * 逆向设定集（Story Bible）纯函数与请求形状（SB-M3；vitest node 环境、无 jsdom——DOM 挂载由
 * `mountStoryBibleView(null)` 的空句柄回落覆盖，真渲染走人工走查）。
 *
 * 口径对齐后端（studio/bible_actions.py + services/fiction/bible_library.py + 契约 §3.33）：
 * - 六栏恒为 characters/main/subplots/world/hooks/craft（后端 `COLUMNS` 顺序）
 * - 勾选 → POST /api/deconstruct/bible/adopt {confirm, book_hash, items[{sub_type,item_id}]}
 * - 校正 → POST /api/deconstruct/bible/resolve {confirm, book_hash, yaml, resume?}
 * - 矩阵 → GET /api/deconstruct/bible?section=matrix&lens=characters 实测同构 PlotMatrixInput
 */
import { describe, expect, it, vi } from 'vitest';
import {
  BIBLE_COLUMNS_FALLBACK,
  adoptConfirmMessage,
  adoptPayload,
  adoptRequest,
  buildMatrixSnapshot,
  cardRequest,
  chapterOfNodeId,
  chapterSpanLabel,
  columnSubtotals,
  libraryRequest,
  listBiblesRequest,
  matrixRequest,
  nodeIdOfChapter,
  resolutionCheck,
  resolutionRequest,
  resolvePayload,
  resolveRequest,
  resumeConfirmMessage,
  scoreHeadline,
  selectionItems,
  selectionKey,
  type BibleColumn,
  type BibleMatrix,
} from '../src/views/story_bible_model';
import { mountStoryBibleView } from '../src/views/story_bible_view';

function mockFetch(body: Record<string, unknown> = { ok: true }) {
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as unknown as typeof fetch;
}

const row = (subType: string, itemId: string, label = itemId) => ({
  id: itemId,
  item_id: itemId,
  sub_type: subType,
  path: `${subType}/${itemId}.yaml`,
  label,
  role: '主角',
  summary: '',
  evidence_chapters: [1, 9],
});

describe('六栏模型（列序与栏数恒等后端 COLUMNS）', () => {
  it('always six columns in backend order, missing column counts 0', () => {
    const columns: BibleColumn[] = [{ id: 'characters', label: '人物', items: [row('character', 'c1')] }];
    const subs = columnSubtotals({ columns });
    expect(subs.map((c) => c.id)).toEqual(['characters', 'main', 'subplots', 'world', 'hooks', 'craft']);
    expect(subs).toHaveLength(BIBLE_COLUMNS_FALLBACK.length);
    expect(subs[0]).toMatchObject({ label: '人物', count: 1 });
    expect(subs[5]).toMatchObject({ label: '技法', count: 0 });
  });

  it('keeps backend labels when present', () => {
    const subs = columnSubtotals({ columns: [{ id: 'hooks', label: '伏笔台账', items: [] }] });
    expect(subs.find((c) => c.id === 'hooks')?.label).toBe('伏笔台账');
  });
});

describe('勾选入库（幂等条目：去重 + 稳定排序 + confirm）', () => {
  it('selection key is sub_type/item_id (same id in two columns does not collide)', () => {
    expect(selectionKey('character', 'c1')).toBe('character/c1');
    expect(selectionKey('plotline', 'c1')).toBe('plotline/c1');
    expect(selectionKey('', '')).toBe('/');
  });

  it('items are deduped and sorted deterministically', () => {
    const picked = new Set(['world/world_rules', 'character/c1', 'character/c1', 'main/main']);
    expect(selectionItems(picked)).toEqual([
      { sub_type: 'character', item_id: 'c1' },
      { sub_type: 'main', item_id: 'main' },
      { sub_type: 'world', item_id: 'world_rules' },
    ]);
    expect(adoptPayload('a1b2c3d4e5f60718', picked)).toMatchObject({ confirm: true, book_hash: 'a1b2c3d4e5f60718' });
  });

  it('drops malformed keys instead of sending half entries', () => {
    expect(selectionItems(['nope', '/x', 'y/'])).toEqual([]);
  });

  it('confirm message states idempotence and the collection', () => {
    const msg = adoptConfirmMessage(3, '系统很抽象');
    expect(msg).toContain('3');
    expect(msg).toContain('逆向设定集');
    expect(msg).toContain('幂等');
  });
});

describe('消歧表校正（resume 闸门与请求形状）', () => {
  it('rejects empty / skeleton-less yaml before a round trip', () => {
    expect(resolutionCheck('').ok).toBe(false);
    expect(resolutionCheck('   ').ok).toBe(false);
    expect(resolutionCheck('phases: []').message).toContain('characters');
    expect(resolutionCheck('name_map:\n  a: b\n').ok).toBe(true);
    expect(resolutionCheck('characters:\n  - id: c1\n').ok).toBe(true);
  });

  it('payload carries confirm; resume only when asked', () => {
    expect(resolvePayload('h1', 'characters: []', false)).toEqual({
      confirm: true,
      book_hash: 'h1',
      yaml: 'characters: []',
    });
    expect(resolvePayload('h1', 'characters: []', true).resume).toBe(true);
  });

  it('resume confirm message states Phase 1/2 are reused (no re-resolution)', () => {
    const msg = resumeConfirmMessage();
    expect(msg).toContain('Phase 3');
    expect(msg).toContain('零重跑');
  });
});

describe('体检卡文案（缺项如实，不冒充达标）', () => {
  it('missing scorecard → says Phase 4 not run', () => {
    expect(scoreHeadline({ scorecard: null })).toContain('未跑 Phase 4');
  });

  it('percentages and pass flags are reported as-is', () => {
    const line = scoreHeadline({
      scorecard: {
        chapter_coverage_ratio: 0.995,
        quote_grounding_ratio: 0.812,
        alias_merge_count: 7,
        plotlines_count: 4,
        pass_coverage: true,
        pass_grounding: true,
      },
    });
    expect(line).toContain('99.5%');
    expect(line).toContain('81.2%');
    expect(line).toContain('别名合并 7');
    expect(line).toContain('双达标');
    expect(scoreHeadline({ scorecard: { chapter_coverage_ratio: 0.9, pass_grounding: true } })).toContain('未双达标');
    expect(scoreHeadline({ scorecard: {} })).toContain('未测');
  });
});

describe('情节矩阵（复用 openPlotMatrix 的 PlotSnapshot 同构面）', () => {
  const matrix: BibleMatrix = {
    nodes: [
      { id: 'v001', kind: 'volume', title: '崛起', children: [{ id: 'ch1', kind: 'chapter', title: '第 1 章', chapter: 1 }] },
      { id: 'v002', kind: 'volume', title: '终局', children: [{ id: 'ch9', kind: 'chapter', title: '第 9 章', chapter: 9 }] },
    ],
    cards: [{ id: 'c1', type: 'character', name: '主角', progressions: [{ at: '1' }] }],
    hooks: [{ id: 'h1', title: '玉玺' }],
    axis: 'characters',
    currentChapter: 9,
  };

  it('maps matrix JSON → snapshot with empty scenes, appearances, and the current node', () => {
    const withAppearances: BibleMatrix = {
      ...matrix,
      appearances: [{ nodeId: 'ch1', cardId: 'c1', role: 'present' }],
    };
    const snap = buildMatrixSnapshot(withAppearances);
    expect(snap.scenes).toEqual([]);
    expect(snap.currentNodeId).toBe('ch9');
    expect(snap.currentChapter).toBe(9);
    expect(snap.cards).toHaveLength(1);
    expect(snap.hooks).toHaveLength(1);
    expect(snap.appearances).toEqual([{ nodeId: 'ch1', cardId: 'c1', role: 'present' }]);
    expect(snap.warnings).toBeUndefined();
  });

  it('empty matrix → empty snapshot, no fabricated chapter', () => {
    const snap = buildMatrixSnapshot(null);
    expect(snap).toMatchObject({ nodes: [], cards: [], hooks: [], currentNodeId: '', currentChapter: 0 });
    expect(buildMatrixSnapshot(matrix, ['部分卡片缺失']).warnings).toEqual(['部分卡片缺失']);
  });

  it('node id ↔ chapter mapping；unknown id → 0（不回跳）', () => {
    expect(nodeIdOfChapter(matrix.nodes, 1)).toBe('ch1');
    expect(nodeIdOfChapter(matrix.nodes, 42)).toBe('');
    expect(chapterOfNodeId('ch12')).toBe(12);
    expect(chapterOfNodeId('v001')).toBe(0);
  });

  it('chapter span label is honest about missing anchors', () => {
    expect(chapterSpanLabel([])).toBe('无章锚');
    expect(chapterSpanLabel([3])).toBe('第 3 章');
    expect(chapterSpanLabel([3, 9])).toContain('第 3–9 章');
  });
});

describe('网络动作（GET 只读面 + POST 全带 confirm）', () => {
  it('library GET hits /api/deconstruct/bible with book_hash only', async () => {
    const fetchImpl = mockFetch({ ok: true, columns: [] });
    await libraryRequest('a1b2c3d4e5f60718', { fetchImpl });
    const [url] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct/bible?book_hash=a1b2c3d4e5f60718');
  });

  it('listBiblesRequest GET hits /api/deconstruct/bible?section=list', async () => {
    const fetchImpl = mockFetch({ ok: true, items: [{ book_hash: 'h1', book_title: '测试书' }] });
    const res = await listBiblesRequest({ fetchImpl });
    const [url] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct/bible?section=list');
    expect(res.items).toHaveLength(1);
  });

  it('resolution / card / matrix sections are query-addressed', async () => {
    const fetchImpl = mockFetch({ ok: true, yaml: '', exists: false });
    await resolutionRequest('h1', { fetchImpl });
    await cardRequest('h1', 'character', 'ou yang/锋', { fetchImpl });
    await matrixRequest('h1', { fetchImpl });
    const urls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls.map((c) => String(c[0]));
    expect(urls[0]).toBe('/api/deconstruct/bible?book_hash=h1&section=resolution');
    expect(urls[1]).toBe('/api/deconstruct/bible?book_hash=h1&section=card&sub_type=character&item_id=ou%20yang%2F%E9%94%8B');
    expect(urls[2]).toBe('/api/deconstruct/bible?book_hash=h1&section=matrix&lens=characters');
  });

  it('resolve / adopt POST confirm:true（契约 §1.2）', async () => {
    const fetchImpl = mockFetch({ ok: true, adopted: 2 });
    await resolveRequest('h1', 'characters: []', true, { fetchImpl });
    await adoptRequest('h1', ['character/c1'], { fetchImpl });
    const calls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls;
    expect(String(calls[0][0])).toBe('/api/deconstruct/bible/resolve');
    expect(JSON.parse(String(calls[0][1]?.body))).toMatchObject({ confirm: true, book_hash: 'h1', resume: true });
    expect(String(calls[1][0])).toBe('/api/deconstruct/bible/adopt');
    expect(JSON.parse(String(calls[1][1]?.body))).toEqual({
      confirm: true,
      book_hash: 'h1',
      items: [{ sub_type: 'character', item_id: 'c1' }],
    });
  });
});

describe('挂载入口的守门（非法 book_hash / 无宿主 → 空句柄，零请求）', () => {
  it('null host → noop handle', () => {
    const handle = mountStoryBibleView(null, { bookHash: 'a1b2c3d4e5f60718' });
    expect(handle.refresh()).toBeUndefined();
    expect(handle.destroy()).toBeUndefined();
  });

  it('illegal book_hash → noop handle + 宿主内可见报错（不静默）', () => {
    const host = {} as unknown as HTMLElement & { innerHTML?: string };
    const handle = mountStoryBibleView(host, { bookHash: '../../etc' });
    expect(String(host.innerHTML)).toContain('book_hash 非法');
    expect(handle.refresh()).toBeUndefined();
    expect(handle.destroy()).toBeUndefined();
  });
});

describe('出口 A 增量同步与出口 D 写作台直通（纯函数 + 请求契约）', () => {
  it('filterColumnItems filters by 3-state adopt_status and keyword query', async () => {
    const { filterColumnItems } = await import('../src/views/story_bible_model');
    const items = [
      { ...row('character', 'c1', '林凡'), role: '主角', summary: '剑修', adopt_status: 'none' as const },
      { ...row('character', 'c2', '苏婉'), role: '女主', summary: '丹师', adopt_status: 'changed' as const },
      { ...row('character', 'c3', '墨长老'), role: '导师', summary: '阵法', adopt_status: 'synced' as const },
    ];
    expect(filterColumnItems(items, 'all', '')).toHaveLength(3);
    expect(filterColumnItems(items, 'changed', '').map((i) => i.item_id)).toEqual(['c2']);
    expect(filterColumnItems(items, 'synced', '').map((i) => i.item_id)).toEqual(['c3']);
    expect(filterColumnItems(items, 'none', '剑修').map((i) => i.item_id)).toEqual(['c1']);
    expect(filterColumnItems(items, 'all', '不存在')).toHaveLength(0);
  });

  it('adoptPayload supports on_conflict and per_item_policy without breaking legacy shape', async () => {
    const { adoptPayload: buildAdopt } = await import('../src/views/story_bible_model');
    expect(buildAdopt('h1', ['character/c1'], {
      onConflict: 'skip',
      perItemPolicy: { 'character/c1': 'replace' },
    })).toEqual({
      confirm: true,
      book_hash: 'h1',
      items: [{ sub_type: 'character', item_id: 'c1' }],
      on_conflict: 'skip',
      per_item_policy: { 'character/c1': 'replace' },
    });
  });

  it('suggestBookSlug generates valid lowercase slugs for CJK and ASCII titles', async () => {
    const { suggestBookSlug } = await import('../src/views/story_bible_model');
    expect(suggestBookSlug('My Epic Novel!')).toBe('my-epic-novel');
    expect(suggestBookSlug('逆向测试长篇')).toMatch(/^[a-z0-9][a-z0-9_-]{0,63}$/);
  });

  it('adoptDiffRequest / bookPreviewRequest / importBookRequest hit exact contract URLs', async () => {
    const {
      adoptDiffRequest,
      bookPreviewRequest,
      importBookRequest,
    } = await import('../src/views/story_bible_model');
    const fetchImpl = mockFetch({ ok: true, items: [], codex: [], hooks: [] });
    await adoptDiffRequest('h1', ['character/c1', 'world_lore/p1'], { fetchImpl });
    await bookPreviewRequest('h1', {
      slug: 'my-book',
      mode: 'skeleton',
      onConflict: 'replace',
      pickedKeys: ['character/c1'],
      hookIds: ['hk1'],
    }, { fetchImpl });
    await importBookRequest({
      bookHash: 'h1',
      slug: 'my-book',
      createBook: { title: '新书', kind: 'novel' },
      mode: 'skeleton',
      onConflict: 'skip',
      pickedKeys: ['character/c1'],
      hookIds: ['hk1'],
    }, { fetchImpl });

    const calls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls;
    expect(String(calls[0][0])).toContain('/api/deconstruct/bible?book_hash=h1&section=adopt_diff');
    expect(String(calls[0][0])).toContain('items=character%2Fc1%2Cworld_lore%2Fp1');
    expect(String(calls[1][0])).toContain('/api/deconstruct/bible?book_hash=h1&section=book_preview');
    expect(String(calls[1][0])).toContain('slug=my-book');
    expect(String(calls[1][0])).toContain('hook_ids=hk1');
    expect(String(calls[2][0])).toBe('/api/deconstruct/bible/import-book');
    expect(JSON.parse(String(calls[2][1]?.body))).toMatchObject({
      confirm: true,
      book_hash: 'h1',
      slug: 'my-book',
      create_book: { title: '新书', kind: 'novel' },
      mode: 'skeleton',
      on_conflict: 'skip',
      hook_ids: ['hk1'],
    });
  });
});
