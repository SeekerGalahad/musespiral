/**
 * P2-1 material_highlights 纯函数 + 挂载单测（正典 §3.2）。
 * node 环境无 jsdom（同 material_resurface / settings_v2 纪律）——挂载用例走
 * 本地 FakeEl 垫片，只实现本组件消费面（createElement/createTextNode/
 * createDocumentFragment/createTreeWalker/replaceChild/querySelector(All)/
 * closest/contains/事件与 remove）；innerHTML 解析按本组件渲染模板抠
 * data-hl-card / data-hl-note / data-hl-act 三类节点供断言与点击分派。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  addHighlightPayload, codePointToUtf16, highlightCitationToken, normalizeTextNewlines,
  resolveMarkRange, splitSegments, trayInputForHighlight, utf16ToCodePoint,
} from '../material_highlights_model';
import { mountMaterialHighlights, type HighlightsDeps } from '../material_highlights';

const QUOTE = '本地优先不是怀旧';
const ROW = {
  id: 'hl_9f86d081884c', quote: QUOTE, note: '开篇钩子', color: 'amber',
  start: 0, end: 8, anchored: true, drifted: false, match_kind: 'exact_offset',
};

// ── 纯函数 ────────────────────────────────────────────────────

describe('UTF-16 ↔ Unicode 码点纯函数', () => {
  it('Emoji / CJK 扩展 B 代理对换算与边界钳制', () => {
    const s = '🚀rocal🚀';           // 🚀 占 2 个 UTF-16 单元、1 个码点（共 7 码点 / 9 单元）
    expect(utf16ToCodePoint(s, 2)).toBe(1);
    expect(utf16ToCodePoint(s, 0)).toBe(0);
    expect(utf16ToCodePoint(s, 999)).toBe(7);
    expect(codePointToUtf16(s, 1)).toBe(2);
    expect(codePointToUtf16(s, 7)).toBe(s.length);
    expect(codePointToUtf16(s, 999)).toBe(s.length);
  });
  it('多段选区往返（含代理对）', () => {
    const s = '𝕏开头𠀀结尾';
    for (let i = 0; i <= Array.from(s).length; i += 1) {
      expect(utf16ToCodePoint(s, codePointToUtf16(s, i))).toBe(i);
    }
  });
  it('换行归一与引文令牌', () => {
    expect(normalizeTextNewlines('a\r\nb\rc\nd')).toBe('a\nb\nc\nd');
    expect(highlightCitationToken('a1b2c3d4e5f6', ROW.id)).toBe(`[@a1b2c3d4e5f6#hl:${ROW.id}]`);
  });
});

describe('载荷构造纯函数', () => {
  const cap = { quote: QUOTE, start: 1, end: 9, context_prefix: '前', context_suffix: '后' };
  it('addHighlightPayload 带 confirm 闸门与码点坐标', () => {
    expect(addHighlightPayload('m1', cap, 'jade', '注')).toMatchObject({
      confirm: true, action: 'add', material_id: 'm1', quote: QUOTE,
      start: 1, end: 9, context_prefix: '前', context_suffix: '后', color: 'jade', note: '注',
    });
  });
  it('trayInputForHighlight 合 §1.5.4（kind=material + sub_kind=highlight）', () => {
    const input = trayInputForHighlight('m1', { ...ROW, quote: 'x'.repeat(60) }, '父标题');
    expect(input.id).toBe(`hl:m1:${ROW.id}`);
    expect(input.kind).toBe('material');
    expect(String(input.title).length).toBe(40);
    expect(input.subtitle).toBe('开篇钩子');           // note 优先
    expect(input.ref).toEqual({ material_id: 'm1', highlight_id: ROW.id, sub_kind: 'highlight', quote: 'x'.repeat(60), note: '开篇钩子' });
    const noNote = trayInputForHighlight('m1', { id: 'hl_x', quote: 'q' }, '父标题');
    expect(noNote.subtitle).toBe('父标题');             // 无 note 回退父标题
  });
});

describe('splitSegments / resolveMarkRange 纯函数', () => {
  it('按码点区间跨节点切段', () => {
    const segs = splitSegments(['本地优先', '不是怀旧'], [{ start: 2, end: 6, hlId: 'h1' }]);
    expect(segs[0]).toEqual([{ text: '本地', hlId: null }, { text: '优先', hlId: 'h1' }]);
    expect(segs[1]).toEqual([{ text: '不是', hlId: 'h1' }, { text: '怀旧', hlId: null }]);
  });
  it('无 mark 单段；mark 覆盖整节点', () => {
    expect(splitSegments(['abc'], [])).toEqual([[{ text: 'abc', hlId: null }]]);
    expect(splitSegments(['abc'], [{ start: 0, end: 3, hlId: 'h1' }]))
      .toEqual([[{ text: 'abc', hlId: 'h1' }]]);
  });
  it('resolveMarkRange：精确位优先 / 脱锚 null / 首现回退含代理对', () => {
    expect(resolveMarkRange('本地优先不是怀旧', ROW)).toEqual({ start: 0, end: 8, hlId: ROW.id, color: 'amber' });
    expect(resolveMarkRange('本地优先不是怀旧', { ...ROW, anchored: false })).toBeNull();
    expect(resolveMarkRange('本地优先不是怀旧', { ...ROW, quote: '不存在' })).toBeNull();
    // 偏移失效 → 首现回退；hostText 头部含代理对时码点换算正确
    const host = '🚀🚀本地优先不是怀旧';
    expect(resolveMarkRange(host, { ...ROW, start: 99, end: 120 }))
      .toEqual({ start: 2, end: 10, hlId: ROW.id, color: 'amber' });
  });
});

// ── 最小 FakeEl（本组件消费面）───────────────────────────────

class FakeText {
  tagName = '#text';
  parentNode: FakeEl | null = null;
  constructor(public data: string) {}
}

class FakeEl {
  tagName: string;
  className = '';
  textContent = '';
  value = '';
  type = '';
  _html = '';
  attrs: Record<string, string> = {};
  children: Array<FakeEl | FakeText> = [];
  parentNode: FakeEl | null = null;
  listeners: Record<string, Array<(e?: { target?: unknown }) => void>> = {};
  constructor(tag: string) { this.tagName = tag.toUpperCase(); }
  set innerHTML(v: string) {
    this._html = v;
    this.children = [];
    // 通用抠节点：button/input/article 的属性与文本，供断言与点击分派
    const tagRe = /<(button|input|article)\b([^>]*)>/g;
    let m: RegExpExecArray | null;
    while ((m = tagRe.exec(v))) {
      const el = new FakeEl(m[1]);
      const aRe = /([\w-]+)="([^"]*)"/g;
      let a: RegExpExecArray | null;
      while ((a = aRe.exec(m[2]))) el.attrs[a[1]] = a[2];
      el.className = el.attrs.class ?? '';
      if (m[1] === 'button') el.textContent = v.slice(tagRe.lastIndex, v.indexOf('</button>', tagRe.lastIndex));
      if (m[1] === 'input') el.value = el.attrs.value ?? '';
      this.appendChild(el);
    }
  }
  get innerHTML(): string { return this._html; }
  setAttribute(k: string, v: unknown): void { this.attrs[k] = String(v); }
  getAttribute(k: string): string | null { return this.attrs[k] ?? null; }
  get classList() {
    const el = this;
    return {
      add: (c: string) => { if (!el.className.split(' ').includes(c)) el.className = `${el.className} ${c}`.trim(); },
      remove: (c: string) => { el.className = el.className.split(' ').filter((x) => x !== c).join(' '); },
    };
  }
  appendChild(n: FakeEl | FakeText): FakeEl | FakeText { n.parentNode = this; this.children.push(n); return n; }
  replaceChild(n: FakeEl | FakeText, old: FakeEl | FakeText): FakeEl | FakeText {
    const i = this.children.indexOf(old);
    if (i < 0) return old;
    const incoming = n.tagName === 'FRAGMENT' ? (n as FakeEl).children.splice(0) : [n];
    for (const c of incoming) c.parentNode = this;
    this.children.splice(i, 1, ...incoming);
    return old;
  }
  remove(): void {
    const p = this.parentNode;
    if (p) p.children = p.children.filter((c) => c !== this);
    this.parentNode = null;
  }
  addEventListener(ev: string, fn: (e?: { target?: unknown }) => void): void { (this.listeners[ev] ??= []).push(fn); }
  removeEventListener(ev: string, fn: (e?: { target?: unknown }) => void): void {
    this.listeners[ev] = (this.listeners[ev] ?? []).filter((f) => f !== fn);
  }
  contains(n: unknown): boolean { return this === n || this.children.some((c) => c instanceof FakeEl && c.contains(n)); }
  closest(sel: string): FakeEl | null {
    const m = /^\[([\w-]+)\]$/.exec(sel);
    if (m && this.attrs[m[1]] !== undefined) return this;
    return this.parentNode?.closest(sel) ?? null;
  }
  all(): FakeEl[] { return [this, ...this.children.filter((c): c is FakeEl => c instanceof FakeEl).flatMap((c) => c.all())]; }
  querySelectorAll(sel: string): FakeEl[] {
    const m = /^(\w*)\[([\w-]+)(?:="([^"]*)")?\]$/.exec(sel);
    if (m) {
      return this.all().filter((n) => (m[1] ? n.tagName === m[1].toUpperCase() : true)
        && (m[3] === undefined ? n.attrs[m[2]] !== undefined : n.attrs[m[2]] === m[3]));
    }
    if (sel === 'button') return this.all().filter((n) => n.tagName === 'BUTTON');
    return [];
  }
  querySelector(sel: string): FakeEl | null { return this.querySelectorAll(sel)[0] ?? null; }
  dispatch(ev: string, target?: FakeEl): void {
    for (const fn of [...(this.listeners[ev] ?? [])]) fn({ target: target ?? this });
  }
}

function installFakeDom(): void {
  const doc = {
    createElement: (tag: string) => new FakeEl(tag),
    createTextNode: (t: string) => new FakeText(t),
    createDocumentFragment: () => new FakeEl('fragment'),
    createTreeWalker: (root: FakeEl) => {
      const texts = root.all().flatMap((n) => n.children.filter((c): c is FakeText => c instanceof FakeText));
      const extra = root.children.filter((c): c is FakeText => c instanceof FakeText);
      const list = extra.length ? extra : texts;
      let i = -1;
      return { nextNode: () => { i += 1; return (list[i] ?? null) as unknown as Node | null; } };
    },
    querySelectorAll: () => [],
  };
  (globalThis as unknown as { document: unknown }).document = doc;
}

function makeDeps(over: Partial<HighlightsDeps> = {}): Required<Pick<HighlightsDeps, 'fetchImpl' | 'postImpl'>> & HighlightsDeps {
  return {
    materialId: () => 'mat1',
    parentTitle: () => '父素材标题',
    fetchImpl: vi.fn(async () => ({ ok: true, highlights: [ROW] })),
    postImpl: vi.fn(async () => ({ ok: true, highlight: { id: 'hl_new' } })),
    copyImpl: vi.fn(() => true),
    trayAddImpl: vi.fn(),
    selectionImpl: () => ({ quote: QUOTE, start: 0, end: 8, context_prefix: '', context_suffix: '，而是' }),
    ...over,
  } as never;
}

const flush = async (): Promise<void> => { await Promise.resolve(); await Promise.resolve(); };

describe('mountMaterialHighlights', () => {
  afterEach(() => { vi.restoreAllMocks(); });

  it('refresh 拉取并渲染卡片（GET 路径 + 摘录 + 批注 + 动作按钮）', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    mountMaterialHighlights(body, list, deps);
    await flush();
    expect(deps.fetchImpl).toHaveBeenCalledWith('/api/materials/highlights?id=mat1');
    const html = (list as unknown as FakeEl)._html;
    expect(html).toContain('✨ 高亮 (1)');
    expect(html).toContain('data-hl-card="hl_9f86d081884c"');
    expect(html).toContain(QUOTE);
    expect(html).toContain('data-hl-act="cite"');
    expect(html).toContain('data-hl-act="del"');
  });

  it('划词浮动条：5 色圆点 + 高亮/高亮并批注；选色后提交 confirm 载荷', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    mountMaterialHighlights(body, list, deps);
    await flush();
    (body as unknown as FakeEl).dispatch('mouseup');
    const bar = (body as unknown as FakeEl).children.find((c) => (c as FakeEl).className === 'hl-float') as FakeEl;
    expect(bar).toBeTruthy();
    expect(bar.querySelectorAll('[data-hl-color]')).toHaveLength(5);
    // 浮动条挂在正文宿主内（嵌套冒泡）：对其内按钮的点击派发到宿主监听面
    (body as unknown as FakeEl).dispatch('click', bar.querySelector('[data-hl-color="jade"]') as FakeEl);
    (body as unknown as FakeEl).dispatch('click', (bar.querySelectorAll('button').find((b) => b.attrs['data-hl-act'] === 'add')) as FakeEl);
    await flush();
    expect(deps.postImpl).toHaveBeenCalledWith('/api/materials/highlights', {
      confirm: true, action: 'add', material_id: 'mat1', quote: QUOTE, start: 0, end: 8,
      context_prefix: '', context_suffix: '，而是', note: '', color: 'jade',
    });
    // 提交后浮动条移除
    expect((body as unknown as FakeEl).children.some((c) => (c as FakeEl).className === 'hl-float')).toBe(false);
  });

  it('卡片动作：引文复制 / 进创作篮形状 / 升灵感 / 删除两步确认态', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    mountMaterialHighlights(body, list, deps);
    await flush();
    const btn = (act: string): FakeEl =>
      ((list as unknown as FakeEl).querySelectorAll('button').find((b) => b.attrs['data-hl-act'] === act)) as FakeEl;
    (list as unknown as FakeEl).dispatch('click', btn('cite'));
    await flush();
    expect(deps.copyImpl).toHaveBeenCalledWith(`[@mat1#hl:${ROW.id}]`);
    (list as unknown as FakeEl).dispatch('click', btn('tray'));
    expect(deps.trayAddImpl).toHaveBeenCalledWith(expect.objectContaining({
      id: `hl:mat1:${ROW.id}`, kind: 'material', ref: expect.objectContaining({ sub_kind: 'highlight' }),
    }));
    (list as unknown as FakeEl).dispatch('click', btn('spark'));
    await flush();
    expect(deps.postImpl).toHaveBeenCalledWith('/api/materials/highlights', expect.objectContaining({ action: 'promote_spark' }));
    const del = btn('del');
    (list as unknown as FakeEl).dispatch('click', del);       // 首点武装（禁 window.confirm）
    expect(del.getAttribute('data-armed')).toBe('1');
    expect(del.textContent).toBe('❗ 确认删除');
    expect(deps.postImpl).not.toHaveBeenCalledWith('/api/materials/highlights', expect.objectContaining({ action: 'delete' }));
    (list as unknown as FakeEl).dispatch('click', del);       // 再点执行
    await flush();
    expect(deps.postImpl).toHaveBeenCalledWith('/api/materials/highlights', expect.objectContaining({ action: 'delete' }));
  });

  it('批注失焦保存（值变化才发 update）', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    mountMaterialHighlights(body, list, deps);
    await flush();
    const input = (list as unknown as FakeEl).querySelector(`[data-hl-note="${ROW.id}"]`) as FakeEl;
    input.value = '改过的批注';
    (list as unknown as FakeEl).dispatch('focusout', input);
    await flush();
    expect(deps.postImpl).toHaveBeenCalledWith('/api/materials/highlights', expect.objectContaining({
      action: 'update', highlight_id: ROW.id, note: '改过的批注',
    }));
  });

  it('安全 mark 渲染：TreeWalker 按码点区间包裹，正文零 innerHTML', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const bodyEl = body as unknown as FakeEl;
    bodyEl.appendChild(new FakeText('本地优先不是怀旧，底线的选择。'));
    mountMaterialHighlights(body, list, makeDeps());
    await flush();
    const mark = bodyEl.querySelectorAll('mark[data-hl-id]')[0];
    expect(mark).toBeTruthy();
    expect(mark.getAttribute('data-hl-id')).toBe(ROW.id);
    expect(mark.textContent).toBe(QUOTE);
    expect(mark.className).toContain('hl-amber');
    expect(bodyEl._html).toBe('');    // 正文从未走 innerHTML 字符串拼接
  });

  it('未选中素材：不请求、卡片区空态', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps({ materialId: () => null });
    mountMaterialHighlights(body, list, deps);
    await flush();
    expect(deps.fetchImpl).not.toHaveBeenCalled();
    expect((list as unknown as FakeEl)._html).toContain('✨ 高亮 (0)');
  });

  it('destroy 解绑监听并清卡片区', async () => {
    installFakeDom();
    const body = new FakeEl('div') as unknown as HTMLElement;
    const list = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    const h = mountMaterialHighlights(body, list, deps);
    await flush();
    h.destroy();
    expect((list as unknown as FakeEl)._html).toBe('');
    (body as unknown as FakeEl).dispatch('mouseup');   // 监听已解绑 → 无浮动条
    expect((body as unknown as FakeEl).children.some((c) => (c as FakeEl).className === 'hl-float')).toBe(false);
  });
});
