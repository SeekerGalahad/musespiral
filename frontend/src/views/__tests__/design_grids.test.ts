/**
 * B3-S3 `#design` Deck Grid 多页网格 + CSS Grid 多图对比情绪板
 * （WaveB3 §3.5.3-2/§3.5.3-3 / §四 B3-S3 Done Criteria）。
 *
 * vitest node 环境、无 jsdom——只测纯函数与「假 fetch」的请求形状（同
 * design_workbench.test.ts 的纪律）；DOM/懒加载行为由 §八 走查清单覆盖。
 *
 * 口径对齐后端（实测 2026-12-08）：
 * - `toDeckCards` / `parseOverflowIssues` ↔ `xhs_deck_actions._xhs_deck_payload`
 *   （`slides[].png_url`=`/media/<rel>?v=<version>`、B3-S1 `overflow_issues` 形状）；
 * - `redrawSlide` ↔ `POST /api/xhs_deck/render_slide {confirm, article, slide_id, updates}`
 *   （`updates` 白名单 title/subtitle/code/image_ref/bullets/body/style_override）；
 * - `treeNodesToItems` ↔ `media_gen_service.preview_tree` 节点形状；
 * - `buildEditRequest` ↔ `media_actions._action_edit_image`（`base` 16hex 预览 / 12hex 素材）；
 * - `buildAdoptRequest` ↔ `_action_adopt_generated`（title ≤80）。
 */
import { describe, expect, it, vi } from 'vitest';

import {
  DECK_HARD_MAX_FALLBACK,
  DECK_MIN_CARD_PX,
  LAZY_ATTR,
  buildSlideUpdates,
  deckGridSummary,
  mountDeckGrid,
  parseOverflowIssues,
  redrawSlide,
  revealImage,
  toDeckCards,
} from '../design_deck_grid';
import {
  COMPARE_PIN_MAX,
  buildAdoptRequest,
  buildEditRequest,
  buildTrayInput,
  compareSummary,
  composeEditPrompt,
  deckPayloadToItems,
  filterCompareItems,
  loadCompareItems,
  mergeCompareItems,
  mountCompareGrid,
  pinColumnCount,
  togglePin,
  trayItemsToItems,
  treeNodesToItems,
  type CompareItem,
} from '../design_compare_grid';

type FetchFn = typeof fetch;
type Calls = Array<[RequestInfo | URL, RequestInit | undefined]>;

function mockFetch(body: Record<string, unknown> = { ok: true }): FetchFn {
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    })) as unknown as FetchFn;
}

const callsOf = (f: FetchFn): Calls => (f as unknown as { mock: { calls: Calls } }).mock.calls;
const sentBody = (f: FetchFn, i = 0): Record<string, unknown> =>
  JSON.parse(String(callsOf(f)[i]?.[1]?.body ?? '{}')) as Record<string, unknown>;

const deckPayload = {
  ok: true,
  exists: true,
  article: 'a.md',
  deck: {},
  slides: [
    { slide_id: 's01', title: '开篇', bullets: [' 一 ', ''], version: 3, png_url: '/media/x/s01.png?v=3', overflow_warn: false },
    { slide_id: 's02', title: '', bullets: null, png_url: null },
  ],
  slide_count: 2,
  slide_hard_max: 18,
  slide_overflow: false,
  overflow_issues: [
    { slide_id: 's02', index: 2, estimated_chars: 236, budget_chars: 180, bullet_count: 5, budget_bullets: 4, estimated_lines: 16, max_lines: 13, severity: 'warn', reason: '正文超限' },
  ],
};

describe('B3-S3 多页图卡卡片模型（toDeckCards / overflow_issues）', () => {
  it('slide → 卡片：缺字段自兜底，bullets 去空、版本 ≥1', () => {
    const cards = toDeckCards(deckPayload);
    expect(cards).toHaveLength(2);
    expect(cards[0]).toMatchObject({
      slideId: 's01', title: '开篇', bullets: ['一'], version: 3,
      pngUrl: '/media/x/s01.png?v=3', overflowWarn: false,
    });
    // 空 title 回落 slide_id；无 version 记 1；无 png_url 记空串（=尚未渲染）
    expect(cards[1]).toMatchObject({ slideId: 's02', title: 's02', version: 1, pngUrl: '' });
    // 该卡在 overflow_issues 里 → 即使 overflow_warn 缺省也标警，并带上 reason
    expect(cards[1].overflowWarn).toBe(true);
    expect(cards[1].overflowReason).toBe('正文超限');
  });

  it('脏数据不画假告警：非数组/缺 slide_id 直接丢弃', () => {
    expect(parseOverflowIssues(null)).toEqual([]);
    expect(parseOverflowIssues({ overflow_issues: 'x' })).toEqual([]);
    expect(parseOverflowIssues({ overflow_issues: [{}, { slide_id: '  ' }, null] })).toEqual([]);
    expect(toDeckCards({ slides: 'nope' })).toEqual([]);
    expect(toDeckCards(undefined)).toEqual([]);
  });

  it('deckGridSummary：正常 / 超单帖上限 / 空态三种文案', () => {
    const ok = deckGridSummary(deckPayload);
    expect(ok).toMatchObject({ count: 2, hardMax: 18, overflow: false, issueCount: 1 });
    expect(ok.hint).toContain('共 2 张');

    const many = deckGridSummary({
      slides: Array.from({ length: 20 }, (_, i) => ({ slide_id: `s${i}` })),
      slide_hard_max: 18,
    });
    expect(many.overflow).toBe(true);
    expect(many.hint).toContain('超小红书单帖上限 18 张');

    const empty = deckGridSummary({ slides: [] });
    expect(empty.count).toBe(0);
    expect(empty.hint).toContain('尚未生成图卡大纲');
    // 读面没给 slide_hard_max 时用 XHS_HARD_MAX_SLIDES 兜底
    expect(empty.hardMax).toBe(DECK_HARD_MAX_FALLBACK);
    expect(DECK_MIN_CARD_PX).toBe(220);
  });

  it('buildSlideUpdates：标题 trim、要点按行拆并去空行', () => {
    expect(buildSlideUpdates({ title: '  新标题 ', bulletsText: ' a \n\n b \r\n c ' }))
      .toEqual({ title: '新标题', bullets: ['a', 'b', 'c'] });
    expect(buildSlideUpdates({ title: '', bulletsText: '' })).toEqual({ title: '', bullets: [] });
  });

  it('redrawSlide 只发本卡的 slide_id + updates（服务端白名单字段）', async () => {
    const f = mockFetch({ ok: true, slide_id: 's03', version: 4, png_url: '/media/x/s03.png?v=4' });
    const res = await redrawSlide('a.md', 's03', { title: 'T', bullets: ['b'] }, { fetchImpl: f });
    expect(String(callsOf(f)[0][0])).toBe('/api/xhs_deck/render_slide');
    expect(callsOf(f)[0][1]?.method).toBe('POST');
    expect(sentBody(f)).toEqual({
      confirm: true,
      article: 'a.md',
      slide_id: 's03',
      updates: { title: 'T', bullets: ['b'] },
    });
    expect(res.version).toBe(4);
  });

  it('revealImage：回填 src 并摘掉懒加载属性（无 IO 时立即回填同一路径）', () => {
    const attrs = new Map<string, string>([['src', ''], [LAZY_ATTR, '/media/a.png?v=1']]);
    const classes = new Set<string>();
    let errCb: (() => void) | undefined;
    const img = {
      getAttribute: (n: string) => attrs.get(n) ?? null,
      setAttribute: (n: string, v: string) => void attrs.set(n, v),
      removeAttribute: (n: string) => void attrs.delete(n),
      addEventListener: (_t: string, cb: () => void) => { errCb = cb; },
      classList: { add: (c: string) => void classes.add(c) },
      src: '',
    } as unknown as HTMLImageElement;
    revealImage(img, '图卡加载失败');
    expect(attrs.has(LAZY_ATTR)).toBe(false);
    expect(img.src).toBe('/media/a.png?v=1');
    // 裂图兜底：加 is-broken + 中文 alt（不弹红字）
    errCb?.();
    expect(classes.has('is-broken')).toBe(true);
    expect(attrs.get('alt')).toBe('图卡加载失败');
  });
});

describe('B3-S3 多图对比：数据源与去重', () => {
  it('预览树节点 → 对比项（未采纳走预览字节流 / 已采纳切素材，修图父节点随之切换）', () => {
    const items = treeNodesToItems({
      nodes: [
        { preview_id: 'a1b2c3d4e5f60718', op: 'generate', w: 1024, h: 1024, adopted: false },
        {
          preview_id: 'b1b2c3d4e5f60718', op: 'edit', edit_instruction: '加一只橘猫',
          adopted: true, material_id: 'abcdef123456',
        },
        { preview_id: 'short', adopted: false },
      ],
    });
    expect(items).toHaveLength(2);
    expect(items[0]).toMatchObject({
      key: 'tree:a1b2c3d4e5f60718', source: 'tree', adoptable: 'a1b2c3d4e5f60718',
      editBase: 'a1b2c3d4e5f60718', adopted: false,
      imageUrl: '/api/media/preview?id=a1b2c3d4e5f60718',
    });
    expect(items[1]).toMatchObject({
      key: 'tree:b1b2c3d4e5f60718', adoptable: '', editBase: 'abcdef123456', adopted: true,
      imageUrl: '/api/materials/file?id=abcdef123456&variant=full',
    });
    expect(items[1].title).toContain('加一只橘猫');
  });

  it('Deck 图卡只收已渲染 PNG 的卡，且不可采纳/修图', () => {
    const items = deckPayloadToItems(deckPayload);
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({
      key: 'deck:s01', source: 'deck', imageUrl: '/media/x/s01.png?v=3',
      editBase: '', adoptable: '', version: 3,
    });
  });

  it('托盘只认 kind=material 且 materialId 为 12 位 hex', () => {
    const items = trayItemsToItems([
      { kind: 'material', title: '参考图', ref: { materialId: 'abcdef123456' } },
      { kind: 'material', title: '坏 id', ref: { materialId: '../etc' } },
      { kind: 'book', title: '书', ref: { materialId: 'abcdef123456' } },
    ]);
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ key: 'tray:abcdef123456', adopted: true, editBase: 'abcdef123456' });
  });

  it('三路合并同 key 先到先得，顺序保持', () => {
    const a: CompareItem = { key: 'tree:x', source: 'tree', id: 'x', title: 'A', imageUrl: '', editBase: 'x', adoptable: 'x', adopted: false, version: 0 };
    const dup: CompareItem = { ...a, title: 'DUP' };
    const b: CompareItem = { ...a, key: 'deck:y', source: 'deck', title: 'B' };
    const merged = mergeCompareItems([a], [dup, b]);
    expect(merged.map((m) => m.title)).toEqual(['A', 'B']);
  });

  it('loadCompareItems 缺 ref 不查版本树；三路并行且各自失败静默', async () => {
    const urls: string[] = [];
    const f = vi.fn(async (input: RequestInfo | URL) => {
      urls.push(String(input));
      return new Response(JSON.stringify({ ok: true, slides: [], nodes: [] }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      });
    }) as unknown as FetchFn;
    const items = await loadCompareItems({ article: 'a.md', treeRef: '' }, { fetchImpl: f });
    expect(items).toEqual([]);
    expect(urls.some((u) => u.includes('/api/media/preview/tree'))).toBe(false);

    const okRef = await loadCompareItems(
      { article: 'a.md', treeRef: 'a1b2c3d4e5f60718' }, { fetchImpl: f },
    );
    expect(okRef).toEqual([]);
    expect(urls.some((u) => u.startsWith('/api/media/preview/tree?id=a1b2c3d4e5f60718'))).toBe(true);
  });
});

describe('B3-S3 多图对比：Pin / Star / 请求载荷', () => {
  it('togglePin 最多 4 张，重复 Pin 幂等', () => {
    let pinned: string[] = [];
    for (const k of ['a', 'b', 'c', 'd', 'e']) pinned = togglePin(pinned, k);
    expect(pinned).toEqual(['a', 'b', 'c', 'd']);
    expect(COMPARE_PIN_MAX).toBe(4);
    expect(togglePin(pinned, 'b')).toEqual(['a', 'c', 'd']);
    expect(togglePin(['a'], 'a')).toEqual([]);
  });

  it('pinColumnCount：2-up / 4-up 与 Pin 数取小', () => {
    expect(pinColumnCount(0, '2')).toBe(1);
    expect(pinColumnCount(1, '4')).toBe(1);
    expect(pinColumnCount(3, '2')).toBe(2);
    expect(pinColumnCount(3, '4')).toBe(3);
    expect(pinColumnCount(9, '4')).toBe(4);
  });

  it('filterCompareItems：仅看标星时仍保留已 Pin 的项', () => {
    const mk = (key: string): CompareItem => ({ key, source: 'tree', id: key, title: key, imageUrl: '', editBase: key, adoptable: key, adopted: false, version: 0 });
    const items = [mk('a'), mk('b'), mk('c')];
    const starred = new Set(['b']);
    expect(filterCompareItems(items, { starredOnly: false, starred, pinned: ['a'] }).map((i) => i.key))
      .toEqual(['a', 'b', 'c']);
    expect(filterCompareItems(items, { starredOnly: true, starred, pinned: ['a'] }).map((i) => i.key))
      .toEqual(['a', 'b']);
  });

  it('compareSummary 空态文案只在无素材时给', () => {
    expect(compareSummary([], [], new Set()).emptyHint).toContain('暂无可对比的图');
    const one = compareSummary([{} as CompareItem], ['k'], new Set(['k']));
    expect(one).toMatchObject({ count: 1, pinned: 1, starred: 1, emptyHint: '' });
  });

  it('composeEditPrompt 自动拼 style_lock 前缀且幂等', () => {
    expect(composeEditPrompt('加一只猫', { prompt_prefix: '胶片暖调' })).toBe('胶片暖调，加一只猫');
    expect(composeEditPrompt('胶片暖调，加一只猫', { prompt_prefix: '胶片暖调' })).toBe('胶片暖调，加一只猫');
    expect(composeEditPrompt('加一只猫', null)).toBe('加一只猫');
  });

  it('buildEditRequest：base 取预览/素材 id；空指令或不支持修图直接抛', () => {
    const prev: CompareItem = { key: 'tree:x', source: 'tree', id: 'x', title: 't', imageUrl: '', editBase: 'a1b2c3d4e5f60718', adoptable: 'a1b2c3d4e5f60718', adopted: false, version: 0 };
    expect(buildEditRequest(prev, '加一只猫')).toEqual({
      confirm: true, prompt: '加一只猫', base: 'a1b2c3d4e5f60718',
    });
    expect(() => buildEditRequest(prev, '   ')).toThrow('先写一句修图指令');
    expect(() => buildEditRequest({ ...prev, editBase: '' }, 'x')).toThrow('不支持就地修图');
  });

  it('buildAdoptRequest：preview_id + title 截断到 80；不可采纳直接抛', () => {
    const item: CompareItem = { key: 'tree:x', source: 'tree', id: 'x', title: 't', imageUrl: '', editBase: 'x', adoptable: 'a1b2c3d4e5f60718', adopted: false, version: 0 };
    expect(buildAdoptRequest(item, 'T'.repeat(90))).toEqual({
      confirm: true, preview_id: 'a1b2c3d4e5f60718', title: 'T'.repeat(80),
    });
    expect(buildAdoptRequest(item)).toEqual({ confirm: true, preview_id: 'a1b2c3d4e5f60718' });
    expect(() => buildAdoptRequest({ ...item, adoptable: '' }, 'x')).toThrow('不可再采纳');
  });

  it('buildTrayInput：kind=material、id 按 key 稳定去重、ref 带来源；已采纳树节点发 12 位 materialId', () => {
    const item: CompareItem = { key: 'tree:x', source: 'tree', id: 'x', title: 'T', imageUrl: '', editBase: 'x', adoptable: 'a1b2c3d4e5f60718', adopted: false, version: 0 };
    expect(buildTrayInput(item)).toEqual({
      id: 'design:tree:x',
      kind: 'material',
      title: 'T',
      subtitle: '设计工作台 · 预览版本',
      ref: { materialId: '', previewId: 'a1b2c3d4e5f60718', source: 'tree' },
    });
    // 已采纳树节点：id 是 16 位 preview_id，material_id 存在 editBase（12 位 hex）
    const adoptedTree = treeNodesToItems({
      nodes: [{ preview_id: 'b1b2c3d4e5f60718', adopted: true, material_id: 'abcdef123456' }],
    })[0];
    const trayInput = buildTrayInput(adoptedTree);
    expect(trayInput.ref.materialId).toBe('abcdef123456');
    expect(trayItemsToItems([trayInput])).toHaveLength(1);
  });
});

describe('B3-S3 点击委派选择器回归（禁止双括号 [[data-*]] 语法错）', () => {
  const makeFakeHost = () => {
    const listeners = new Map<string, (ev: Event) => void>();
    const host = {
      innerHTML: '',
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener: (type: string, cb: (ev: Event) => void) => { listeners.set(type, cb); },
    } as unknown as HTMLElement;
    return { host, triggerClick: (target: unknown) => listeners.get('click')?.({ target } as unknown as Event) };
  };

  it('mountDeckGrid 点击委派全部使用合法单括号 [data-dg*] 选择器', async () => {
    const { host, triggerClick } = makeFakeHost();
    const handle = mountDeckGrid(host, { getArticle: () => '' });
    const seen: string[] = [];
    triggerClick({ closest: (sel: string) => { seen.push(sel); return null; } });
    await Promise.resolve();
    expect(seen).toEqual(['[data-dg]', '[data-dg-toggle]', '[data-dg-cancel]', '[data-dg-apply]', '[data-dg-redraw]']);
    expect(seen.every((s) => !s.includes('[[') && !s.includes(']]'))).toBe(true);
    handle.destroy();
  });

  it('mountCompareGrid 点击委派全部使用合法单括号 [data-cg*] 选择器', async () => {
    const { host, triggerClick } = makeFakeHost();
    const handle = mountCompareGrid(host, { getArticle: () => '' });
    const seen: string[] = [];
    triggerClick({ closest: (sel: string) => { seen.push(sel); return null; } });
    await Promise.resolve();
    expect(seen).toEqual([
      '[data-cg="refresh"]', '[data-cg-up]', '[data-cg-pin]', '[data-cg-star]',
      '[data-cg-edit]', '[data-cg-run]', '[data-cg-adopt]', '[data-cg-tray]',
    ]);
    expect(seen.every((s) => !s.includes('[[') && !s.includes(']]'))).toBe(true);
    handle.destroy();
  });
});
