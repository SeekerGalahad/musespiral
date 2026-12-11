/**
 * 全局顶栏「🧺 创作篮 (Staging Tray)」持久化 Store（跨视图暂存托盘）。
 *
 * - 常驻 `dist/app.js`，纯逻辑零 UI 渲染（弹层 UI 由 `staging_tray_ui.ts` 懒加载）。
 * - `localStorage` 键：`musespiral.staging_tray.v1`，上限 50 条，按 `id` 去重。
 * - `add()` 若因溢出移出最旧条目，返回 `truncated: true`（调用方据此给「已满」提示，
 *   不再静默截断——Wave B 缺口 #28）。
 * - 支持跨标签页 `storage` 事件同步与订阅者通知。
 */

export const TRAY_STORAGE_KEY = 'musespiral.staging_tray.v1';
export const TRAY_MAX_ITEMS = 50;

export type TrayItemKind = 'material' | 'book' | 'chapter' | 'prompt' | 'article';

export interface TrayItem {
  id: string;
  kind: TrayItemKind;
  title: string;
  subtitle?: string;
  ref: Record<string, unknown>;
  addedAt: string;
}

export type TrayAddInput = Omit<TrayItem, 'addedAt'> & { addedAt?: string };
export type TrayListener = (items: TrayItem[]) => void;

const VALID_KINDS = new Set<string>(['material', 'book', 'chapter', 'prompt', 'article']);

function normalizeItem(raw: unknown): TrayItem | null {
  if (!raw || typeof raw !== 'object') return null;
  const o = raw as Record<string, unknown>;
  const id = String(o.id ?? '').trim();
  const kind = String(o.kind ?? '').trim();
  const title = String(o.title ?? '').trim();
  if (!id || !title || !VALID_KINDS.has(kind)) return null;
  const ref = o.ref && typeof o.ref === 'object' && !Array.isArray(o.ref)
    ? (o.ref as Record<string, unknown>)
    : {};
  const subtitle = o.subtitle != null && String(o.subtitle).trim() ? String(o.subtitle).trim() : undefined;
  const addedAt = typeof o.addedAt === 'string' && o.addedAt ? o.addedAt : new Date().toISOString();
  return { id, kind: kind as TrayItemKind, title, ...(subtitle ? { subtitle } : {}), ref, addedAt };
}

export class StagingTray {
  private items: TrayItem[] = [];
  private readonly listeners = new Set<TrayListener>();
  private readonly storageKey: string;
  private storageBound = false;

  constructor(storageKey = TRAY_STORAGE_KEY) {
    this.storageKey = storageKey;
    this.items = this.readStorage();
  }

  private readStorage(): TrayItem[] {
    try {
      if (typeof localStorage === 'undefined') return [];
      const raw = localStorage.getItem(this.storageKey);
      if (!raw) return [];
      const parsed: unknown = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      const out: TrayItem[] = [];
      const seen = new Set<string>();
      for (const row of parsed) {
        const norm = normalizeItem(row);
        if (norm && !seen.has(norm.id)) {
          seen.add(norm.id);
          out.push(norm);
          if (out.length >= TRAY_MAX_ITEMS) break;
        }
      }
      return out;
    } catch {
      return [];
    }
  }

  private writeStorage(): void {
    try {
      if (typeof localStorage === 'undefined') return;
      localStorage.setItem(this.storageKey, JSON.stringify(this.items));
    } catch {
      // Ignore quota/private-mode errors
    }
  }

  private emit(): void {
    const snap = this.list();
    for (const fn of Array.from(this.listeners)) {
      try {
        fn(snap);
      } catch {
        // Isolate subscriber errors
      }
    }
  }

  installStorageSync(): void {
    if (this.storageBound || typeof window === 'undefined') return;
    this.storageBound = true;
    window.addEventListener('storage', (e) => {
      if (e.key === this.storageKey) {
        this.items = this.readStorage();
        this.emit();
      }
    });
  }

  list(): TrayItem[] {
    return this.items.map((it) => ({ ...it, ref: { ...it.ref } }));
  }

  count(): number {
    return this.items.length;
  }

  has(id: string): boolean {
    return this.items.some((it) => it.id === id);
  }

  byKind(kind: TrayItemKind): TrayItem[] {
    return this.items.filter((it) => it.kind === kind).map((it) => ({ ...it, ref: { ...it.ref } }));
  }

  add(input: TrayAddInput): { added: boolean; replaced: boolean; count: number; truncated: boolean } {
    const norm = normalizeItem({ ...input, addedAt: input.addedAt ?? new Date().toISOString() });
    if (!norm) return { added: false, replaced: false, count: this.items.length, truncated: false };
    const idx = this.items.findIndex((it) => it.id === norm.id);
    const replaced = idx >= 0;
    if (replaced) this.items.splice(idx, 1);
    this.items.unshift(norm);
    let truncated = false;
    if (this.items.length > TRAY_MAX_ITEMS) {
      this.items.length = TRAY_MAX_ITEMS;
      truncated = true; // 溢出被静默截断（最旧一条移出）——调用方据此给「已满」提示
    }
    this.writeStorage();
    this.emit();
    return { added: !replaced, replaced, count: this.items.length, truncated };
  }

  addMany(inputs: TrayAddInput[]): number {
    let changed = 0;
    for (const input of inputs) {
      const norm = normalizeItem({ ...input, addedAt: input.addedAt ?? new Date().toISOString() });
      if (!norm) continue;
      const idx = this.items.findIndex((it) => it.id === norm.id);
      if (idx >= 0) this.items.splice(idx, 1);
      else changed += 1;
      this.items.unshift(norm);
    }
    if (this.items.length > TRAY_MAX_ITEMS) {
      this.items.length = TRAY_MAX_ITEMS;
    }
    if (inputs.length > 0) {
      this.writeStorage();
      this.emit();
    }
    return changed;
  }

  remove(id: string): boolean {
    const idx = this.items.findIndex((it) => it.id === id);
    if (idx < 0) return false;
    this.items.splice(idx, 1);
    this.writeStorage();
    this.emit();
    return true;
  }

  clear(): void {
    if (!this.items.length) return;
    this.items = [];
    this.writeStorage();
    this.emit();
  }

  subscribe(fn: TrayListener): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }
}

export const stagingTray = new StagingTray();
