/**
 * `settings_v2.test.ts` 的假 DOM 垫片（node 环境、无 jsdom——同 wave_d1_m2 纪律）。
 *
 * 只实现被 `settings_v2*` 消费到的面：createElement / getElementById / documentElement、
 * append(Child) / insertBefore / replaceChildren / remove、setAttribute/getAttribute、
 * addEventListener + click、以及 `.cls` / `tag` / `[attr="v"]` 三种选择器的最小匹配。
 * 事件不冒泡（本批代码只依赖直接监听，不依赖委托）。
 */

export class FakeEl {
  readonly tagName: string;
  className = '';
  textContent = '';
  value = '';
  type = '';
  hidden = false;
  disabled = false;
  isConnected = true;
  selected = false;
  attrs: Record<string, string> = {};
  children: FakeEl[] = [];
  parentElement: FakeEl | null = null;
  listeners: Record<string, Array<(ev?: unknown) => void>> = {};

  constructor(tag: string) {
    this.tagName = tag.toUpperCase();
  }

  get childNodes(): FakeEl[] {
    return this.children;
  }

  get nextSibling(): FakeEl | null {
    const parent = this.parentElement;
    if (!parent) return null;
    const i = parent.children.indexOf(this);
    return i >= 0 ? parent.children[i + 1] ?? null : null;
  }

  get classList(): { add(cls: string): void; remove(cls: string): void; contains(cls: string): boolean } {
    return {
      add: (cls: string) => {
        if (!this.hasClass(cls)) this.className = `${this.className} ${cls}`.trim();
      },
      remove: (cls: string) => {
        this.className = this.className.split(/\s+/).filter((c) => c && c !== cls).join(' ');
      },
      contains: (cls: string) => this.hasClass(cls),
    };
  }

  hasClass(cls: string): boolean {
    return this.className.split(/\s+/).includes(cls);
  }

  setAttribute(key: string, value: string): void {
    this.attrs[key] = String(value);
    if (key === 'class') this.className = String(value);
    if (key === 'id') registry.set(String(value), this);
  }

  getAttribute(key: string): string | null {
    return this.attrs[key] ?? null;
  }

  removeAttribute(key: string): void {
    delete this.attrs[key];
  }

  append(...nodes: Array<FakeEl | Node | string>): void {
    for (const node of nodes) {
      if (typeof node === 'string') {
        const text = new FakeEl('#text');
        text.textContent = node;
        this.attach(text);
        continue;
      }
      this.attach(node as FakeEl);
    }
  }

  appendChild(node: FakeEl): FakeEl {
    this.attach(node);
    return node;
  }

  insertBefore(node: FakeEl, ref: FakeEl | null): FakeEl {
    if (!ref) {
      this.attach(node);
      return node;
    }
    detach(node);
    const i = this.children.indexOf(ref);
    this.children.splice(i < 0 ? this.children.length : i, 0, node);
    node.parentElement = this;
    node.isConnected = true;
    return node;
  }

  replaceChildren(...nodes: FakeEl[]): void {
    for (const child of this.children) {
      child.parentElement = null;
      child.isConnected = false;
    }
    this.children = [];
    this.append(...nodes);
  }

  remove(): void {
    detach(this);
  }

  addEventListener(ev: string, fn: (ev?: unknown) => void): void {
    (this.listeners[ev] ??= []).push(fn);
  }

  click(): void {
    for (const fn of [...(this.listeners.click ?? [])]) fn({ target: this });
  }

  /** 自身 + 全部后代（深度优先，文档序）。 */
  all(): FakeEl[] {
    return [this, ...this.children.flatMap((c) => (c.tagName === '#TEXT' ? [c] : c.all()))];
  }

  /** 后代包含判定（弹窗降级主按钮时的排除用）。 */
  contains(node: FakeEl): boolean {
    return this.all().includes(node);
  }

  querySelectorAll(sel: string): FakeEl[] {
    const matches = (node: FakeEl): boolean => {
      const valued = sel.match(/^\[([\w-]+)="([^"]*)"\]$/);
      if (valued) return node.attrs[valued[1]] === valued[2];
      const present = sel.match(/^\[([\w-]+)\]$/);
      if (present) return present[1] in node.attrs;
      if (sel.startsWith('.')) return node.hasClass(sel.slice(1));
      return node.tagName === sel.toUpperCase();
    };
    return this.all().filter((node) => node !== this && matches(node));
  }

  querySelector(sel: string): FakeEl | null {
    return this.querySelectorAll(sel)[0] ?? null;
  }

  private attach(node: FakeEl): void {
    detach(node);
    this.children.push(node);
    node.parentElement = this;
    node.isConnected = true;
  }
}

const registry = new Map<string, FakeEl>();

const detach = (node: FakeEl): void => {
  const parent = node.parentElement;
  if (!parent) return;
  const i = parent.children.indexOf(node);
  if (i >= 0) parent.children.splice(i, 1);
  node.parentElement = null;
  node.isConnected = false;
};

export interface FakeDoc {
  createElement(tag: string): FakeEl;
  getElementById(id: string): FakeEl | null;
  documentElement: FakeEl;
}

/** 装一个假 document；返回它以便测试直接读写（如 documentElement 的 data-theme）。 */
export function installFakeDocument(): FakeDoc {
  registry.clear();
  const doc: FakeDoc = {
    createElement: (tag: string) => new FakeEl(tag),
    getElementById: (id: string) => registry.get(id) ?? null,
    documentElement: new FakeEl('html'),
  };
  (globalThis as unknown as { document: FakeDoc }).document = doc;
  return doc;
}

/** 建一个带 id 的节点（自动进 getElementById 注册表）。 */
export function hostEl(id: string, cls = ''): FakeEl {
  const node = new FakeEl('div');
  node.className = cls;
  node.setAttribute('id', id);
  return node;
}

/** 内存 storage（与 workflow_bridges.test 同口径）。 */
export function memoryStorage(): { getItem(k: string): string | null; setItem(k: string, v: string): void; dump(): Record<string, string> } {
  const store: Record<string, string> = {};
  return {
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {
      store[k] = String(v);
    },
    dump: () => ({ ...store }),
  };
}
