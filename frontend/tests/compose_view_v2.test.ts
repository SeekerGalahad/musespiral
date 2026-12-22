/**
 * `#compose` 现代 TS 视图单元测试（纯 Node 环境，零外部 DOM 依赖）：
 * 覆盖模式/人设/预算/审改台深链、自动 slug 与首会话落位、工作副本 slug+round 隔离与 `loc-*` 事务合并、
 * N-1↔N 按块对照、状态筛选、标题解析、大纲重排纯函数、人物关系与确定性 SVG 力导向图、
 * 块卡/冲突渲染、AbortError 静默吞并，以及非破坏式接管与 destroy 恢复。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ComposeApiClient, ComposeSessionDetail } from '../src/views/compose/api';
import { renderBlockCardHtml, renderConflictsHtml } from '../src/views/compose/blocks';
import { mountComposeView } from '../src/views/compose/index';
import {
  budgetPercent,
  composeModeOf,
  computeBudgetStats,
  computeRoundDiff,
  editorialHref,
  ensureWorkCopy,
  filterBlocks,
  forceLayout,
  formatDualUsage,
  type MaterialMeta,
  mergeWorkCopy,
  moveOutlineSection,
  parseCharacterRelations,
  parseComposeHash,
  personaOptions,
  pickInitialSessionSlug,
  renderRelationGraphSvg,
  resolveSourceLabel,
  slugifyTitle,
} from '../src/views/compose/store';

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
  toString(): string {
    return Array.from(this.set).join(' ');
  }
}

class StubEl {
  tagName: string;
  id = '';
  hidden = false;
  disabled = false;
  open = false;
  value = '';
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
  addEventListener(): void {}
  removeEventListener(): void {}
  focus(): void {}

  querySelector(sel: string): StubEl | null {
    if (sel.startsWith(':scope > .')) {
      const cls = sel.slice(':scope > .'.length);
      return this.children.find((c) => c.classList.contains(cls)) ?? null;
    }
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

function makeMockApi(detail: ComposeSessionDetail): ComposeApiClient {
  return {
    listSessions: vi.fn(async () => [
      { slug: detail.slug, title: detail.title, status: detail.status, rounds: detail.rounds.length },
    ]),
    getSession: vi.fn(async () => detail),
    createSession: vi.fn(async () => ({ slug: 'new-slug' })),
    addSource: vi.fn(async () => ({ path: 'a.md', known_sections: ['一', '二'] })),
    addMaterialSource: vi.fn(async () => ({ path: 'material://m1' })),
    removeSource: vi.fn(async () => ({ sections: [] })),
    decideBlock: vi.fn(async () => ({ ok: true })),
    generateRound: vi.fn(async () => ({ job_id: 'j1' })),
    adoptSession: vi.fn(async () => ({ article: `${detail.slug}.md`, habits_learned: 2 })),
    outlineAction: vi.fn(async () => ({ ok: true })),
    dualAction: vi.fn(async () => ({ text_a: 'A', text_b: 'B' })),
    rollingSummaryAction: vi.fn(async () => ({ ok: true })),
    novelSummaryAction: vi.fn(async () => ({ ok: true, voice_persona: 'default' })),
    smartStart: vi.fn(async () => ({ suggestions: [] })),
    listDiscover: vi.fn(async () => [{ path: 'kb/high.md', title: '高分候选', score: 92 }]),
    listMyMaterials: vi.fn(async () => [
      { id: 'm1', title: '我的素材一', score: 85, type: 'text', payload: { text: '正文' } },
    ]),
    getMaterialDetail: vi.fn(async (id: string) => ({
      id,
      origin: { title: `详情标题-${id}` },
      payload: { text: '正文内容' },
    })),
    listCharacterMaterials: vi.fn(async () => []),
    listAiProfiles: vi.fn(async () => ({ profiles: { p1: {}, p2: {} }, defaultProfile: 'p1' })),
    renderVisualCover: vi.fn(async () => ({ svg: '<svg></svg>' })),
    listVisualPresets: vi.fn(async () => []),
    saveAndExportCover: vi.fn(async () => ({ job_id: 'j2' })),
    saveVisualPreset: vi.fn(async () => ({ ok: true })),
    insertMedia: vi.fn(async () => ({ rel: 'img.png' })),
    getJob: vi.fn(async () => ({ id: 'j1', status: 'done', result: {} })),
  };
}

describe('#compose v2 纯逻辑、图形与块卡渲染', () => {
  it('正确计算模式、人设候选、预算百分比、双档案用量与审改台深链', () => {
    expect(composeModeOf('novel')).toBe('novel');
    expect(composeModeOf('article')).toBe('article');
    expect(composeModeOf('')).toBe('none');
    expect(personaOptions('tech').map((o) => o.id)).toEqual(['', 'tech', 'default']);
    expect(budgetPercent(3)).toBe(75);
    expect(budgetPercent(6)).toBe(100);
    expect(editorialHref('posts/demo.md')).toBe('#article?path=posts%2Fdemo.md&tab=editorial');
    expect(parseComposeHash('#compose?s=alpha&r=2')).toEqual({ slug: 'alpha', round: 2 });
    expect(formatDualUsage({ profile: 'p1', chars_in: 1200, chars_out: 800, cache_hit: true })).toContain('缓存');
  });

  it('正确生成中文/英文标题 slug、首屏自动落位与素材标题解析', () => {
    expect(slugifyTitle('Transformer Architecture Guide')).toBe('transformer-architecture-guide');
    const zhSlug = slugifyTitle('绍宋北伐情绪节奏复盘');
    expect(zhSlug).toMatch(/^draft-[a-z0-9]+$/);
    expect(slugifyTitle('绍宋北伐情绪节奏复盘')).toBe(zhSlug);

    expect(
      pickInitialSessionSlug([
        { slug: 'empty', status: 'composing', sources: 0, rounds: 0 },
        { slug: 'old', status: 'adopted', sources: 3, rounds: 1 },
        { slug: 'draft-0ave', status: 'composing', sources: 10, rounds: 0 },
      ]),
    ).toBe('draft-0ave');
    expect(
      pickInitialSessionSlug([
        { slug: 'old', status: 'adopted' },
        { slug: 'active-one', status: 'composing' },
      ]),
    ).toBe('active-one');
    expect(pickInitialSessionSlug([{ slug: 'only-adopted', status: 'adopted' }])).toBe('only-adopted');
    expect(pickInitialSessionSlug([{ slug: 'a', status: 'composing' }], 'manual')).toBe('manual');

    const metaMap = new Map<string, MaterialMeta>([
      ['57fca8b71d9e', { title: '《系统很抽象》第2章', chars: 2600, sourceLabel: '我的素材' }],
    ]);
    const resolved = resolveSourceLabel('material://57fca8b71d9e', metaMap);
    expect(resolved.title).toBe('《系统很抽象》第2章');
    expect(resolved.chars).toBe(2600);
    expect(resolveSourceLabel('material://abcdef123456', metaMap).title).toBe('素材 #abcdef12');
  });

  it('按实字符与章节勾选比例估算三色预算，并支持分块状态筛选统计', () => {
    const metaMap = new Map<string, MaterialMeta>([
      ['material://m1', { title: '材料一', chars: 4000 }],
      ['material://m2', { title: '材料二', chars: 4000 }],
      ['material://m3', { title: '材料三', chars: 3000 }],
    ]);
    const okStats = computeBudgetStats(
      [{ path: 'material://m1', sections: ['一'] }],
      { 'material://m1': ['一', '二', '三', '四'] },
      metaMap,
    );
    expect(okStats).toEqual({ usedChars: 1000, maxChars: 8000, percent: 13, level: 'ok' });

    const warnStats = computeBudgetStats(
      [
        { path: 'material://m1', sections: [] },
        { path: 'material://m2', sections: ['一', '二'] },
      ],
      { 'material://m2': ['一', '二', '三'] },
      metaMap,
    );
    expect(warnStats.level).toBe('warn');

    const overStats = computeBudgetStats(
      [
        { path: 'material://m1', sections: [] },
        { path: 'material://m2', sections: [] },
        { path: 'material://m3', sections: [] },
      ],
      {},
      metaMap,
    );
    expect(overStats.level).toBe('over');

    const fb = filterBlocks(
      [
        { id: 'b1', text: '1234' },
        { id: 'b2', text: '123456' },
        { id: 'loc-1', text: '本地', loc: true },
      ],
      { b1: { block: 'b1', action: 'keep' } },
      'pending',
    );
    expect(fb.visible.map((b) => b.id)).toEqual(['b2']);
    expect(fb.counts).toEqual({ all: 3, pending: 1, keep: 1, adopt_edited: 0, discard: 0 });
    expect(fb.totalChars).toBe(12);
  });

  it('工作副本按 slug + round 双键隔离，mergeWorkCopy 跨重载保留 loc-* 本地块', () => {
    const r1 = { n: 1, blocks: [{ id: 'b1', text: 'old' }, { id: 'b2', text: 'drop' }] };
    const r2 = { n: 2, blocks: [{ id: 'b1', text: 'new' }, { id: 'b3', text: 'added' }] };
    const w1 = ensureWorkCopy(null, 's1', r1);
    expect(ensureWorkCopy(w1, 's1', r1)).toBe(w1);
    expect(ensureWorkCopy(w1, 's2', r1)).not.toBe(w1);

    // 模拟用户拆分/前插产生 loc-1（位于 b1 之后），服务端重载后必须保留在 b1 后方
    w1.seq = 1;
    w1.locN = 1;
    w1.list.splice(1, 0, { id: 'loc-1', kind: 'para', text: '人工补段', loc: true });
    const merged = mergeWorkCopy(w1, 's1', {
      n: 1,
      blocks: [{ id: 'b1', text: 'old-updated' }, { id: 'b2', text: 'drop' }],
    });
    expect(merged.locN).toBe(1);
    expect(merged.list.map((b) => b.id)).toEqual(['b1', 'loc-1', 'b2']);
    expect(merged.list[0].text).toBe('old-updated');
    expect(merged.list[1].text).toBe('人工补段');

    const diff = computeRoundDiff({
      slug: 's1',
      title: 'T',
      status: 'composing',
      sources: [],
      rounds: [r1, r2],
    });
    expect(diff?.prevN).toBe(1);
    expect(diff?.lastN).toBe(2);
    expect(diff?.rows.map((r) => `${r.kind}:${r.blockId}`)).toEqual(['del:b2', 'chg:b1', 'add:b3']);
  });

  it('moveOutlineSection 正确处理拖拽与键盘重排边界', () => {
    const secs = [
      { id: 's1', title: '一' },
      { id: 's2', title: '二' },
      { id: 's3', title: '三' },
    ];
    expect(moveOutlineSection(secs, 's1', 3)?.map((s) => s.id)).toEqual(['s2', 's3', 's1']);
    expect(moveOutlineSection(secs, 's3', 0)?.map((s) => s.id)).toEqual(['s3', 's1', 's2']);
    expect(moveOutlineSection(secs, 's2', 1)).toBeNull();
  });

  it('解析人物关系并生成确定性 SVG 力导向图', () => {
    const rels = parseCharacterRelations('陈默=宿敌\n林风\n  苏青 = 同门  ');
    expect(rels).toEqual([
      { to: '陈默', relation: '宿敌' },
      { to: '林风', relation: '' },
      { to: '苏青', relation: '同门' },
    ]);
    const p1 = forceLayout(3, [[0, 1], [1, 2]], 300, 216, 60);
    const p2 = forceLayout(3, [[0, 1], [1, 2]], 300, 216, 60);
    expect(p1).toEqual(p2);

    const svg = renderRelationGraphSvg([
      { id: 'c1', name: '主角', relations: [{ to: '陈默', relation: '宿敌' }] },
    ]);
    expect(svg).toContain('<svg class="ms-cm2-graph"');
    expect(svg).toContain('主角');
    expect(svg).toContain('陈默');
  });

  it('渲染分块三态卡片、废弃折叠条与人物卡冲突提示条', () => {
    const origWin = globalThis.window;
    Object.defineProperty(globalThis, 'window', { value: {}, configurable: true });
    try {
      const card = renderBlockCardHtml(
        { id: 'b1', kind: 'para', text: '**重要**内容' },
        { block: 'b1', action: 'keep' },
        true,
        true,
      );
      expect(card).toContain('ms-cm2-block inh st-keep is-sel');
      expect(card).toContain('锚继承');
      expect(card).toContain('保留');
      expect(card).toContain('<b>重要</b>内容');

      const dropCard = renderBlockCardHtml(
        { id: 'b2', kind: 'para', text: '旧段内容' },
        { block: 'b2', action: 'discard', direction: '删掉废话' },
        false,
        false,
      );
      expect(dropCard).toContain('ms-cm2-drop-summary');
      expect(dropCard).toContain('恢复保留');

      const conf = renderConflictsHtml([
        { block: 'b1', character: '陈默', rule: '外貌', message: '设定冲突' },
      ]);
      expect(conf).toContain('人物卡冲突 1 条');
      expect(conf).toContain('陈默');
    } finally {
      Object.defineProperty(globalThis, 'window', { value: origWin, configurable: true });
    }
  });
});

describe('#compose 非破坏式接管、自动落位与 AbortError 吞并', () => {
  const origDoc = globalThis.document;
  const origWin = globalThis.window;

  beforeEach(() => {
    const fakeDoc = {
      createElement: (tag: string) => new StubEl(tag),
      getElementById: () => null,
      querySelector: () => null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
    const fakeWin = {
      location: { hash: '#compose' },
      history: { replaceState: vi.fn() },
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    };
    Object.defineProperty(globalThis, 'document', { value: fakeDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: fakeWin, configurable: true });
  });

  afterEach(() => {
    Object.defineProperty(globalThis, 'document', { value: origDoc, configurable: true });
    Object.defineProperty(globalThis, 'window', { value: origWin, configurable: true });
  });

  it('无 ?s= 时自动落位首个进行中会话，隐藏旧壳并支持 destroy 原样恢复', async () => {
    const section = new StubEl('section');
    const legacy = new StubEl('div');
    section.appendChild(legacy);

    const detail: ComposeSessionDetail = {
      slug: 'demo',
      title: '演示会话',
      status: 'composing',
      kind: 'novel',
      sources: [{ path: 'high.md', sections: [] }],
      rounds: [{ n: 1, blocks: [{ id: 'b1', kind: 'para', text: '正文' }], decisions: [] }],
      outline: { sections: [{ id: 'o1', title: '开篇', status: 'approved' }] },
      characters: [{ id: 'c1', name: '林白', relations: [{ to: '陈默', relation: '宿敌' }] }],
      foreshadowing: [{ id: 'f1', note: '神秘信封', status: 'planted' }],
    };

    const api = makeMockApi(detail);
    const handle = mountComposeView(section as unknown as HTMLElement, api);
    expect(handle).not.toBeNull();
    expect(legacy.classList.contains('ms-cm2-legacy-hidden')).toBe(true);

    await new Promise((r) => setTimeout(r, 20));
    expect((api.listSessions as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);
    expect((api.getSession as ReturnType<typeof vi.fn>).mock.calls.length).toBe(1);
    expect((api.getSession as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe('demo');

    handle!.destroy();
    expect(legacy.classList.contains('ms-cm2-legacy-hidden')).toBe(false);
    expect(section.children.length).toBe(1);
  });

  it('切会话触发 AbortError 时静默吞并，不弹出错误 toast', async () => {
    const section = new StubEl('section');
    const toastSpy = vi.fn();
    (globalThis.window as unknown as { toast: unknown }).toast = toastSpy;

    const detail: ComposeSessionDetail = {
      slug: 'demo',
      title: '演示',
      status: 'composing',
      sources: [],
      rounds: [],
    };
    const api = makeMockApi(detail);
    const abortErr = new Error('signal is aborted without reason');
    abortErr.name = 'AbortError';
    (api.getSession as ReturnType<typeof vi.fn>).mockRejectedValueOnce(abortErr);

    const handle = mountComposeView(section as unknown as HTMLElement, api);
    await new Promise((r) => setTimeout(r, 20));
    expect(toastSpy).not.toHaveBeenCalled();
    handle!.destroy();
  });
});
