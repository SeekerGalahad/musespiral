import { describe, expect, it } from 'vitest';
import {
  bkFilterBooks,
  bkParseRoute,
  bkSerializeRoute,
  bkSlug,
  type BookItem,
} from '../book/pure';
import { BOOK_VIEW_HTML } from '../book/template';

describe('book view v2 pure helpers (ENG-03 Slice 4)', () => {
  it('parses and serializes book routes identically to legacy contract', () => {
    expect(bkParseRoute(new URLSearchParams(''))).toBeNull();
    const r = bkParseRoute(new URLSearchParams('slug=my-book&node=n1&scene=s2&tab=codex'));
    expect(r).toEqual({ slug: 'my-book', node: 'n1', scene: 's2', tab: 'codex' });
    expect(bkSerializeRoute(r!)).toBe('slug=my-book&node=n1&scene=s2&tab=codex');
    const rDefault = bkParseRoute(new URLSearchParams('slug=a&tab=unknown'));
    expect(rDefault?.tab).toBe('scene');
    expect(bkSerializeRoute(rDefault!)).toBe('slug=a');
  });

  it('generates deterministic slugs for ASCII and CJK titles', () => {
    expect(bkSlug('My First Book!')).toBe('my-first-book');
    const cjk1 = bkSlug('寒江记');
    const cjk2 = bkSlug('寒江记');
    expect(cjk1).toMatch(/^book-[a-z0-9]+$/);
    expect(cjk1).toBe(cjk2);
  });

  it('filters and sorts shelf books', () => {
    const books: BookItem[] = [
      { slug: 'a', title: '甲', chars: 100, alerts: { hooks_overdue: 2 } },
      { slug: 'b', title: '乙', chars: 900, status: 'locked' },
      { slug: 'c', title: '丙', chars: 500 },
    ];
    expect(bkFilterBooks(books, '', 'overdue', 'recent').map((x) => x.slug)).toEqual(['a']);
    expect(bkFilterBooks(books, '乙', 'all', 'recent').map((x) => x.slug)).toEqual(['b']);
    expect(bkFilterBooks(books, '', 'all', 'chars').map((x) => x.slug)).toEqual(['b', 'c', 'a']);
  });

  it('keeps required DOM mount hooks in BOOK_VIEW_HTML', () => {
    for (const id of ['bk-shelf', 'bk-desk', 'bk-desk-head', 'bk-tree', 'bk-editor', 'bk-panel', 'bk-msg', 'bk-dlg-host', 'bk-compile-btn']) {
      expect(BOOK_VIEW_HTML).toContain(`id="${id}"`);
    }
  });
});
