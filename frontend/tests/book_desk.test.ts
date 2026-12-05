/**
 * Tier C F0：#book 路由纯函数（Doc 04 §6.2「frontend/tests/book_*.test.ts」）。
 *
 * vitest 为 node 环境、无 jsdom——这里只测纯函数（路由参数解析与写回、离开
 * 判定）；DOM 行为由 tests/test_book_ui.py 的 node 垫片在经典壳产物上验。
 * parseBookRoute / serializeBookRoute 是正典实现；经典壳 book.js 内有同语义
 * 的逐字段实现（双轨边界），由 tests/test_book_ui.py 锁住一致性。
 */
import { describe, expect, it } from 'vitest';
import {
  BOOK_TABS,
  needsBookFlush,
  parseBookRoute,
  serializeBookRoute,
  statusLabel,
  type BookRoute,
} from '../src/views/book_desk';

describe('book route parse', () => {
  it('parses slug/node/scene/tab from hash params', () => {
    const p = new URLSearchParams('slug=han-jiang-ji&node=n000033&scene=s02&tab=codex');
    expect(parseBookRoute(p)).toEqual({
      slug: 'han-jiang-ji',
      node: 'n000033',
      scene: 's02',
      tab: 'codex',
    });
  });

  it('returns null without slug (shelf state, not desk)', () => {
    expect(parseBookRoute(new URLSearchParams(''))).toBeNull();
    expect(parseBookRoute(new URLSearchParams('slug='))).toBeNull();
    expect(parseBookRoute(new URLSearchParams('node=n1'))).toBeNull();
  });

  it('falls back to tab=scene on unknown tab and keeps optional fields undefined', () => {
    const r = parseBookRoute(new URLSearchParams('slug=a&tab=whatever'));
    expect(r).toEqual({ slug: 'a', node: undefined, scene: undefined, tab: 'scene' });
  });

  it('accepts exactly the five declared tabs', () => {
    expect(BOOK_TABS).toEqual(['scene', 'codex', 'hooks', 'props', 'derive']);
    for (const t of BOOK_TABS) {
      const r = parseBookRoute(new URLSearchParams(`slug=a&tab=${t}`));
      expect(r?.tab).toBe(t);
    }
  });
});

describe('book route serialize', () => {
  it('writes slug always and omits defaults (scene omitted, tab=scene omitted)', () => {
    expect(serializeBookRoute({ slug: 'a' })).toBe('slug=a');
    expect(serializeBookRoute({ slug: 'a', tab: 'scene' })).toBe('slug=a');
    expect(serializeBookRoute({ slug: 'a', node: 'n000001', scene: 's01', tab: 'hooks' })).toBe(
      'slug=a&node=n000001&scene=s01&tab=hooks',
    );
  });

  it('round-trips parse(serialize(route)) for every tab and optional field', () => {
    const routes: BookRoute[] = [
      { slug: 'b' },
      { slug: 'b', node: 'n000009' },
      { slug: 'b', node: 'n000009', scene: 's03' },
      ...BOOK_TABS.map((t) => ({ slug: 'b', node: 'n1', scene: 's1', tab: t })),
    ];
    for (const r of routes) {
      const back = parseBookRoute(new URLSearchParams(serializeBookRoute(r)));
      // tab 缺省项写回后落定 scene（canonical：解析结果恒有 tab）
      expect(back).toEqual({ ...r, tab: r.tab ?? 'scene' });
    }
  });
});

describe('needsBookFlush (leave → flushSave)', () => {
  it('flushes when leaving #book for another view', () => {
    expect(needsBookFlush({ view: 'book', slug: 'a' }, { view: 'publish' })).toBe(true);
    expect(needsBookFlush({ view: 'book', slug: 'a' }, null)).toBe(true);
  });

  it('flushes on slug change within #book, not on same-slug re-route', () => {
    expect(needsBookFlush({ view: 'book', slug: 'a' }, { view: 'book', slug: 'b' })).toBe(true);
    expect(needsBookFlush({ view: 'book', slug: 'a' }, { view: 'book', slug: 'a' })).toBe(false);
  });

  it('never flushes when the previous view is not the desk', () => {
    expect(needsBookFlush(null, { view: 'book', slug: 'a' })).toBe(false);
    expect(needsBookFlush({ view: 'compose', slug: 'x' }, { view: 'book', slug: 'a' })).toBe(false);
  });
});

describe('statusLabel', () => {
  it('maps the four node states and passes unknown through', () => {
    expect(statusLabel('outline')).toBe('大纲');
    expect(statusLabel('drafting')).toBe('写作中');
    expect(statusLabel('revising')).toBe('修改中');
    expect(statusLabel('locked')).toBe('已定稿');
    expect(statusLabel('mystery')).toBe('mystery');
  });
});
