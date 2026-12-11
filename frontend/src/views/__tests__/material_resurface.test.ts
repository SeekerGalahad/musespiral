/**
 * P1-1 material_resurface 纯函数 + 挂载守卫单测（正典 §3.3 C2）。
 * node 环境无 jsdom（同 settings_v2 纪律）——挂载用例走本地 FakeEl 垫片，
 * 只实现本组件消费面：createElement/dataset/appendChild/innerHTML 存文本/
 * querySelector(属性)/contains/closest 同节点短路/事件监听与 remove。
 * 覆盖：H2 段落提取、<12 字跳过、exclude_ids 路径、防抖、过期响应丢弃、
 * 插入引文动作。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  extractActiveSectionQuery,
  mountMaterialResurface,
  RESURFACE_DEBOUNCE_MS,
  resurfaceSearchPath,
  type ResurfaceDeps,
} from '../material_resurface';

const LONG = '# 标题\n\n## 训练稳定性\n\n大批量训练时学习率需要配合梯度裁剪与预热策略一起调整才稳。\n\n## 其他\n正文继续写关于显存占用的内容与恢复策略。';

describe('extractActiveSectionQuery', () => {
  it('提取光标前最近 H2 + 当前段落首段', () => {
    const cur = LONG.indexOf('预热策略') + 2;
    const q = extractActiveSectionQuery(LONG, cur);
    expect(q).toContain('训练稳定性');
    expect(q).toContain('大批量训练时学习率');
    expect(q).not.toContain('显存占用');
  });

  it('有效长度 < 12 字返回空（跳过不发请求）', () => {
    expect(extractActiveSectionQuery('## 短\n\nabc', 9)).toBe('');
    expect(extractActiveSectionQuery('', 0)).toBe('');
  });

  it('剥离 Markdown 标记', () => {
    const text = '## **标题**`code`\n\n这是正文段落，包含[链接](x)与 *强调* 内容继续写。';
    const q = extractActiveSectionQuery(text, text.length);
    expect(q).not.toMatch(/[#*_`[\]()]/);
    expect(q.length).toBeGreaterThanOrEqual(12);
  });
});

describe('resurfaceSearchPath', () => {
  it('hybrid + limit=3 + exclude_ids 去重', () => {
    const p = resurfaceSearchPath('训练 稳定性', ['a', 'a', 'b']);
    expect(p).toContain('mode=hybrid');
    expect(p).toContain('limit=3');
    expect(p).toContain('exclude_ids=a%2Cb');
  });
});

// ── 最小 FakeEl（本组件消费面）────────────────────────────────────────

class FakeEl {
  tagName: string;
  className = '';
  _innerHTML = '';
  textContent = '';
  hidden = false;
  isConnected = true;
  dataset: Record<string, string> = {};
  attrs: Record<string, string> = {};
  children: FakeEl[] = [];
  parentElement: FakeEl | null = null;
  listeners: Record<string, Array<(ev?: unknown) => void>> = {};
  constructor(tag: string) { this.tagName = tag.toUpperCase(); }
  set innerHTML(v: string) {
    this._innerHTML = v;
    this.children = [];
    // 极简解析：从 HTML 文本里抠带 data-res-id 的卡片与插入按钮，供断言与点击分派
    const cardRe = /data-res-id="([^"]+)"/g;
    let m: RegExpExecArray | null;
    while ((m = cardRe.exec(v))) {
      const card = new FakeEl('article');
      card.dataset.resId = m[1];
      card.attrs['data-res-id'] = m[1];
      const ins = new FakeEl('button');
      ins.dataset.resInsert = m[1];
      ins.attrs['data-res-insert'] = m[1];
      const tray = new FakeEl('button');
      tray.dataset.resTray = m[1];
      ins.parentElement = card;
      tray.parentElement = card;
      card.children.push(ins, tray);
      card.parentElement = this;
      this.children.push(card);
    }
    // 静态骨架选择器落点
    for (const key of ['data-res-list', 'data-res-mode', 'data-res-hint', 'data-res-toggle']) {
      if (v.includes(key)) {
        const node = new FakeEl('div');
        node.attrs[key] = '1';
        node.parentElement = this;
        this.children.push(node);
      }
    }
  }
  get innerHTML(): string { return this._innerHTML; }
  setAttribute(k: string, v: string): void { this.attrs[k] = v; }
  appendChild(n: FakeEl): FakeEl { n.parentElement = this; this.children.push(n); return n; }
  addEventListener(ev: string, fn: (e?: unknown) => void): void { (this.listeners[ev] ??= []).push(fn); }
  removeEventListener(ev: string, fn: (e?: unknown) => void): void {
    this.listeners[ev] = (this.listeners[ev] ?? []).filter((f) => f !== fn);
  }
  remove(): void {
    if (this.parentElement) {
      const i = this.parentElement.children.indexOf(this);
      if (i >= 0) this.parentElement.children.splice(i, 1);
    }
    this.isConnected = false;
  }
  all(): FakeEl[] { return [this, ...this.children.flatMap((c) => c.all())]; }
  contains(n: FakeEl): boolean { return this.all().includes(n); }
  querySelector(sel: string): FakeEl | null {
    const attr = sel.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/);
    if (attr) {
      return this.all().find((n) => n !== this && (attr[2] === undefined ? attr[1] in n.attrs : n.attrs[attr[1]] === attr[2])) ?? null;
    }
    if (sel.startsWith('.')) return this.all().find((n) => n !== this && n.className.split(/\s+/).includes(sel.slice(1))) ?? null;
    return null;
  }
  /** 本组件只用同节点 closest（data-res-* 直接落在按钮上）——垫片段化实现。 */
  closest(sel: string): FakeEl | null {
    const attr = sel.match(/^\[([\w-]+)\]$/);
    if (attr && attr[1] in this.attrs) return this;
    return null;
  }
  dispatchClick(target: FakeEl): void {
    for (const fn of [...(this.listeners.click ?? [])]) fn({ target });
  }
}

function installFakeDom(): void {
  (globalThis as unknown as { document: unknown }).document = {
    createElement: (tag: string) => new FakeEl(tag),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  };
  (globalThis as unknown as { localStorage: unknown }).localStorage = {
    getItem: () => null,
    setItem: () => undefined,
  };
}

function makeDeps(over: Partial<ResurfaceDeps> = {}): ResurfaceDeps {
  return {
    getText: () => LONG,
    getCursorOffset: () => LONG.indexOf('预热策略') + 2,
    insertAtCursor: vi.fn(() => true),
    boundIds: () => ['bound1'],
    fetchImpl: vi.fn(async () => ({
      ok: true, semantic_ready: true,
      items: [{ id: 'm1', title: '旧素材标题', matched_snippet: '命中摘录' }],
    })),
    ...over,
  };
}

describe('mountMaterialResurface', () => {
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it('防抖窗口内不发请求，窗口后发出且 exclude_ids 透传；插入引文走 insertAtCursor', async () => {
    installFakeDom();
    vi.useFakeTimers();
    const host = new FakeEl('div') as unknown as HTMLElement;
    const deps = makeDeps();
    const fetchImpl = deps.fetchImpl as ReturnType<typeof vi.fn>;
    const h = mountMaterialResurface(host, deps);
    h.refresh();
    expect(fetchImpl).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(RESURFACE_DEBOUNCE_MS);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(String(fetchImpl.mock.calls[0][0])).toContain('exclude_ids=bound1');
    const root = (host as unknown as FakeEl).children[0];
    const list = root.querySelector('[data-res-list]') as unknown as FakeEl;
    expect(list._innerHTML).toContain('data-res-id="m1"');
    const card = list.children.find((c) => c.dataset.resId === 'm1');
    const btn = card?.children.find((c) => c.dataset.resInsert === 'm1');
    expect(btn).toBeTruthy();
    root.dispatchClick(btn as unknown as FakeEl);
    expect(deps.insertAtCursor).toHaveBeenCalledWith('[@m1]');
    h.destroy();
  });

  it('过期响应丢弃：销毁后慢请求返回不回写', async () => {
    installFakeDom();
    vi.useFakeTimers();
    const host = new FakeEl('div') as unknown as HTMLElement;
    type SlowResult = { ok: boolean; semantic_ready: boolean; items: Array<{ id: string; title: string; matched_snippet: string }> };
    let release: ((v: SlowResult) => void) | null = null;
    const slow = new Promise<SlowResult>((r) => { release = r; });
    const deps = makeDeps({ fetchImpl: (async () => slow) as ResurfaceDeps['fetchImpl'] });
    const h = mountMaterialResurface(host, deps);
    h.refresh();
    await vi.advanceTimersByTimeAsync(RESURFACE_DEBOUNCE_MS);
    const root = (host as unknown as FakeEl).children[0];
    h.destroy();
    (release as ((v: SlowResult) => void) | null)?.({ ok: true, semantic_ready: true, items: [{ id: 'late', title: '迟到', matched_snippet: '不应出现' }] });
    await Promise.resolve();
    await Promise.resolve();
    expect(root._innerHTML).not.toContain('late');
  });
});
