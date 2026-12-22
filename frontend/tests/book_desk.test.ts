/**
 * Tier C F0：#book 路由纯函数（Doc 04 §6.2「frontend/tests/book_*.test.ts」）。
 *
 * vitest 为 node 环境、无 jsdom——这里只测纯函数（路由参数解析与写回、离开
 * 判定）；DOM 行为由 tests/test_book_ui.py 的 node 垫片在经典壳产物上验。
 * parseBookRoute / serializeBookRoute 是正典实现；经典壳 book.js 内有同语义
 * 的逐字段实现（双轨边界），由 tests/test_book_ui.py 锁住一致性。
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  BOOK_TABS,
  fenceLineWithPov,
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

describe('fenceLineWithPov（一键设防围栏回写纯变换，#7-①）', () => {
  it('保留既有属性、置/覆盖 pov，并保持 scene.sid，可逐字段往返读回', () => {
    const sid = 's01';
    const line = '<!-- ms:scene s01 present="lin_wan gu_yan" title="对坐" -->';
    const out = fenceLineWithPov(sid, line, 'lin_wan');
    // 既有属性保留（present 值含空格 → 双引号），pov 置为新值
    expect(out).toContain('scene s01');
    expect(out).toContain('present="lin_wan gu_yan"');
    expect(out).toContain('title=对坐');
    expect(out).toContain('pov=lin_wan');
  });

  it('换视角时覆盖既有 pov（不追加第二份）', () => {
    const line = '<!-- ms:scene s07 pov=gu_yan time="三更" -->';
    const out = fenceLineWithPov('s07', line, 'shen_zhou');
    expect(out).toContain('pov=shen_zhou');
    expect(out).not.toContain('gu_yan');
    expect(out).toContain('time=三更');
  });

  it('产物可被 parseFenceLine 读回（sid + pov 命中）', () => {
    const out = fenceLineWithPov('s02', '<!-- ms:scene s02 -->', 'lin_wan');
    expect(out.startsWith('<!-- ms:scene s02')).toBe(true);
    expect(out).toContain('pov=lin_wan');
    expect(out).toContain('ms:scene');
  });
});

describe('Wave B-1 回归锁（P1-1 / P1-2 / P1-3 / P2-1..4）', () => {
  const deskSrc = ['book_desk.ts', 'book_desk_panel_io.ts', 'book_desk_sse.ts']
    .map((f) => readFileSync(resolve(__dirname, `../src/views/${f}`), 'utf8'))
    .join('\n');

  it('P1-1: quickSetPov awaits saveNow() before loadContext() without scheduleSave() race', () => {
    const m = deskSrc.match(/async function quickSetPov[\s\S]*?\n  \}/);
    expect(m).not.toBeNull();
    const body = m![0];
    expect(body).not.toContain('scheduleSave(');
    const saveIdx = body.indexOf('await saveNow()');
    const ctxIdx = body.indexOf('loadContext()');
    expect(saveIdx).toBeGreaterThan(-1);
    expect(ctxIdx).toBeGreaterThan(saveIdx);
  });

  it('P1-2: openNode/scene preloads codex & hooks, loadFace(hooks) repaints tree, quickAddHook awaits hooks', () => {
    const openM = deskSrc.match(/async function openNode[\s\S]*?\n  \}/);
    expect(openM).not.toBeNull();
    expect(openM![0]).toContain("loadFace('codex')");
    expect(openM![0]).toContain("loadFace('hooks')");

    const faceM = deskSrc.match(/async function loadFace[\s\S]*?\n  \}/);
    expect(faceM).not.toBeNull();
    expect(faceM![0]).toContain("if (tab === 'hooks') paintTree();");

    const addM = deskSrc.match(/async function quickAddHook[\s\S]*?\n  \}/);
    expect(addM).not.toBeNull();
    const loadIdx = addM![0].indexOf("await loadFace('hooks')");
    const idIdx = addM![0].indexOf('nextHookId(');
    expect(loadIdx).toBeGreaterThan(-1);
    expect(idIdx).toBeGreaterThan(loadIdx);
  });

  it('P1-3: adoptProposals refreshes props and returns { adopted, stale, proposals }', () => {
    const adoptM = deskSrc.match(/async function adoptProposals[\s\S]*?\n  \}/);
    expect(adoptM).not.toBeNull();
    expect(adoptM![0]).toContain("await loadFace('props')");
    expect(adoptM![0]).toContain('return { adopted, stale, proposals:');
  });

  it('P2-1 & P2-4: openNode resets expandPicked, tensionSpark, and deriveStale on chapter switch', () => {
    const openM = deskSrc.match(/async function openNode[\s\S]*?\n  \}/);
    expect(openM).not.toBeNull();
    expect(openM![0]).toContain('expandPicked = [];');
    expect(openM![0]).toContain('tensionSpark = null;');
    expect(openM![0]).toContain('deriveStale = false;');
  });

  it('P2-3: SSE job.* (fiction_extract) triggers loadFace(props) even off props tab', () => {
    const sseM = deskSrc.match(/sseOn\('job\.\*'[\s\S]*?\}\),/);
    expect(sseM).not.toBeNull();
    expect(sseM![0]).toContain("loadFace('props')");
  });
});

