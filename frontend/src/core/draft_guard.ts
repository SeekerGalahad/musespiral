/**
 * B1-2 脏态守卫 + IndexedDB 草稿崩溃恢复 + localStorage 同步影子（Doc 00 §2 / Doc 02 §4 Q4）。
 *
 * 跨文档冻结契约：
 * - DB 名：musespiral_studio_drafts_v1，version 1，ObjectStore `drafts`（keyPath: 'key'）
 * - Key 格式：article:<ROOT>:<rel_path> / design:<ROOT>:<article>:<spec>
 * - Record Schema：{ key, kind, root, path, content, cursor, baseHash, baseLength, updatedAt, schemaVersion }
 * - 同步影子：beforeunload / pagehide / visibilitychange(hidden) 写入 localStorage 键
 *   `ms.draft.emerg.<key>`（单条上限 200KB；严禁使用 sessionStorage）。
 */

export const DB_NAME = 'musespiral_studio_drafts_v1';
export const DB_VERSION = 1;
export const STORE_NAME = 'drafts';
export const SCHEMA_VERSION = 1;
export const EMERG_PREFIX = 'ms.draft.emerg.';
export const EMERG_MAX_BYTES = 200 * 1024;
export const GC_TTL_MS = 14 * 24 * 3600 * 1000;
export const GC_MAX_RECORDS = 50;

export interface DraftCursor {
  line?: number;
  ch?: number;
  anchor?: number;
  head?: number;
}

export interface DraftRecord {
  key: string;
  kind: 'article' | 'design' | string;
  root: string;
  path: string;
  content: string;
  cursor: DraftCursor | null;
  baseHash: string;
  baseLength: number;
  updatedAt: number;
  schemaVersion: number;
  hasBinaryBg?: boolean;
}

export interface DirtySourceSpec {
  category?: string;
  label?: string;
  isDirty: () => boolean;
  flush?: () => void;
}

export interface DirtySourceItem {
  key: string;
  category: string;
  label: string;
}

export interface DraftGuardOptions {
  indexedDB?: IDBFactory | null;
  localStorage?: Storage | null;
  window?: Window | null;
  document?: Document | null;
}

export function makeArticleDraftKey(root: string, relPath: string): string {
  return `article:${root}:${relPath}`;
}

export function makeDesignDraftKey(root: string, article: string, spec: string): string {
  return `design:${root}:${article}:${spec}`;
}

function fnv1aHex(str: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16).padStart(8, '0');
}

export async function sha256Hex(text: string): Promise<string> {
  const str = String(text ?? '');
  try {
    if (
      typeof crypto !== 'undefined' &&
      crypto.subtle &&
      typeof TextEncoder !== 'undefined'
    ) {
      const buf = new TextEncoder().encode(str);
      const digest = await crypto.subtle.digest('SHA-256', buf);
      return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, '0'))
        .join('');
    }
  } catch {
    // 非安全上下文等场景回退同步 FNV-1a
  }
  return `fnv1a:${fnv1aHex(str)}`;
}

export function normalizeDraftRecord(raw: Partial<DraftRecord> | null | undefined): DraftRecord | null {
  if (!raw || typeof raw !== 'object' || !raw.key) return null;
  const key = String(raw.key);
  const content = typeof raw.content === 'string' ? raw.content : JSON.stringify(raw.content ?? '');
  const rec: DraftRecord = {
    key,
    kind: String(raw.kind || (key.startsWith('design:') ? 'design' : 'article')),
    root: String(raw.root || ''),
    path: String(raw.path || ''),
    content,
    cursor: raw.cursor && typeof raw.cursor === 'object' ? { ...raw.cursor } : null,
    baseHash: String(raw.baseHash || ''),
    baseLength: Number.isFinite(raw.baseLength) ? Number(raw.baseLength) : 0,
    updatedAt: Number.isFinite(raw.updatedAt) ? Number(raw.updatedAt) : Date.now(),
    schemaVersion: SCHEMA_VERSION,
  };
  if (raw.hasBinaryBg) {
    rec.hasBinaryBg = true;
  }
  return rec;
}

interface PendingSave {
  timer: ReturnType<typeof setTimeout> | null;
  maxTimer: ReturnType<typeof setTimeout> | null;
  getPayload: () => Partial<DraftRecord> | null;
}

interface RegisteredDirtySource {
  category: string;
  label: string;
  isDirty: () => boolean;
  flush?: () => void;
}

export class DraftGuard {
  private readonly idbFactory: IDBFactory | null;
  private readonly storage: Storage | null;
  private readonly win: Window | null;
  private readonly doc: Document | null;

  private dbPromise: Promise<IDBDatabase | null> | null = null;
  private readonly chains = new Map<string, Promise<unknown>>();
  private readonly pending = new Map<string, PendingSave>();
  private readonly dirtySources = new Map<string, RegisteredDirtySource>();
  private installed = false;

  private readonly onBeforeUnloadBound: (e: BeforeUnloadEvent) => string | undefined;
  private readonly onPageHideBound: () => void;
  private readonly onVisibilityChangeBound: () => void;

  constructor(opts: DraftGuardOptions = {}) {
    this.idbFactory =
      opts.indexedDB !== undefined
        ? opts.indexedDB
        : typeof indexedDB !== 'undefined'
          ? indexedDB
          : null;
    this.storage =
      opts.localStorage !== undefined
        ? opts.localStorage
        : typeof localStorage !== 'undefined'
          ? localStorage
          : null;
    this.win = opts.window !== undefined ? opts.window : typeof window !== 'undefined' ? window : null;
    this.doc = opts.document !== undefined ? opts.document : typeof document !== 'undefined' ? document : null;

    this.onBeforeUnloadBound = (e: BeforeUnloadEvent) => {
      this.flushAll();
      if (this.hasDirty()) {
        e.preventDefault();
        e.returnValue = '';
        return '';
      }
      return undefined;
    };

    this.onPageHideBound = () => {
      this.flushAll();
    };

    this.onVisibilityChangeBound = () => {
      if (this.doc && this.doc.visibilityState === 'hidden') {
        this.flushAll();
      }
    };
  }

  install(): void {
    if (this.installed || !this.win || typeof this.win.addEventListener !== 'function') return;
    this.installed = true;
    this.win.addEventListener('beforeunload', this.onBeforeUnloadBound);
    this.win.addEventListener('pagehide', this.onPageHideBound);
    if (this.doc && typeof this.doc.addEventListener === 'function') {
      this.doc.addEventListener('visibilitychange', this.onVisibilityChangeBound);
    }
  }

  uninstall(): void {
    if (!this.installed || !this.win || typeof this.win.removeEventListener !== 'function') return;
    this.installed = false;
    this.win.removeEventListener('beforeunload', this.onBeforeUnloadBound);
    this.win.removeEventListener('pagehide', this.onPageHideBound);
    if (this.doc && typeof this.doc.removeEventListener === 'function') {
      this.doc.removeEventListener('visibilitychange', this.onVisibilityChangeBound);
    }
  }

  isInstalled(): boolean {
    return this.installed;
  }

  register(key: string, spec: DirtySourceSpec): () => void {
    const entry: RegisteredDirtySource = {
      category: String(spec.category || 'editor'),
      label: String(spec.label || key),
      isDirty: spec.isDirty,
      flush: spec.flush,
    };
    this.dirtySources.set(key, entry);
    this.refreshIndicator();
    return () => {
      if (this.dirtySources.get(key) === entry) {
        this.dirtySources.delete(key);
        this.refreshIndicator();
      }
    };
  }

  listDirty(): DirtySourceItem[] {
    const dirty: DirtySourceItem[] = [];
    for (const [key, entry] of this.dirtySources.entries()) {
      try {
        if (entry.isDirty()) {
          dirty.push({ key, category: entry.category, label: entry.label });
        }
      } catch {
        // 单源异常不阻断其他脏源
      }
    }
    return dirty;
  }

  hasDirty(): boolean {
    return this.listDirty().length > 0;
  }

  refreshIndicator(): void {
    if (!this.doc || typeof this.doc.getElementById !== 'function') return;
    const dot = this.doc.getElementById('dirty-dot');
    if (!dot) return;
    const dirty = this.listDirty();
    const active = dirty.length > 0;
    dot.classList.toggle('is-dirty', active);
    dot.hidden = !active;
    dot.title = active ? `未保存/进行中：${dirty.map((d) => d.label).join('、')}` : '';
  }

  flushAll(): void {
    for (const entry of this.dirtySources.values()) {
      if (entry.flush) {
        try {
          entry.flush();
        } catch {
          // 隔离单源落盘异常
        }
      }
    }
    this.flushSync();
  }

  private enqueue<T>(key: string, fn: () => Promise<T>): Promise<T> {
    const prev = this.chains.get(key) ?? Promise.resolve();
    const next = prev.then(fn, fn);
    const tracked = next.finally(() => {
      if (this.chains.get(key) === tracked) {
        this.chains.delete(key);
      }
    });
    this.chains.set(key, tracked);
    return next;
  }

  private openDb(): Promise<IDBDatabase | null> {
    if (!this.idbFactory) return Promise.resolve(null);
    if (this.dbPromise) return this.dbPromise;
    this.dbPromise = new Promise((resolve) => {
      try {
        const req = this.idbFactory!.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = () => {
          const db = req.result;
          const store = db.objectStoreNames.contains(STORE_NAME)
            ? req.transaction!.objectStore(STORE_NAME)
            : db.createObjectStore(STORE_NAME, { keyPath: 'key' });
          if (!store.indexNames.contains('by_updated')) {
            store.createIndex('by_updated', 'updatedAt', { unique: false });
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
    return this.dbPromise;
  }

  readShadow(key: string): DraftRecord | null {
    if (!this.storage) return null;
    try {
      const raw = this.storage.getItem(EMERG_PREFIX + key);
      if (!raw) return null;
      return normalizeDraftRecord(JSON.parse(raw) as Partial<DraftRecord>);
    } catch {
      return null;
    }
  }

  writeShadow(record: DraftRecord): boolean {
    if (!this.storage || record.hasBinaryBg) return false;
    try {
      const json = JSON.stringify(record);
      if (json.length > EMERG_MAX_BYTES) return false;
      this.storage.setItem(EMERG_PREFIX + record.key, json);
      return true;
    } catch {
      return false;
    }
  }

  removeShadow(key: string): void {
    if (!this.storage) return;
    try {
      this.storage.removeItem(EMERG_PREFIX + key);
    } catch {
      // ignore quota/security errors
    }
  }

  private async idbGet(key: string): Promise<DraftRecord | null> {
    const db = await this.openDb();
    if (!db) return null;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readonly');
        const req = tx.objectStore(STORE_NAME).get(key);
        req.onsuccess = () =>
          resolve(req.result ? normalizeDraftRecord(req.result as Partial<DraftRecord>) : null);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }

  private async idbPut(record: DraftRecord): Promise<boolean> {
    const db = await this.openDb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        tx.objectStore(STORE_NAME).put(record);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
        tx.onabort = () => resolve(false);
      } catch {
        resolve(false);
      }
    });
  }

  private async idbDelete(key: string): Promise<boolean> {
    const db = await this.openDb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        tx.objectStore(STORE_NAME).delete(key);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
        tx.onabort = () => resolve(false);
      } catch {
        resolve(false);
      }
    });
  }

  private async idbGetAll(): Promise<DraftRecord[]> {
    const db = await this.openDb();
    if (!db) return [];
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readonly');
        const req = tx.objectStore(STORE_NAME).getAll();
        req.onsuccess = () =>
          resolve(Array.isArray(req.result) ? (req.result as DraftRecord[]) : []);
        req.onerror = () => resolve([]);
      } catch {
        resolve([]);
      }
    });
  }

  put(rawRecord: Partial<DraftRecord>): Promise<boolean> {
    const record = normalizeDraftRecord(rawRecord);
    if (!record) return Promise.resolve(false);
    return this.enqueue(record.key, async () => {
      const ok = await this.idbPut(record);
      if (ok) {
        this.removeShadow(record.key);
      } else {
        this.writeShadow(record);
      }
      return ok;
    });
  }

  get(key: string): Promise<DraftRecord | null> {
    if (!key) return Promise.resolve(null);
    return this.enqueue(key, async () => {
      const [idbRec, shadowRec] = [await this.idbGet(key), this.readShadow(key)];
      if (!shadowRec) return idbRec;
      if (!idbRec || shadowRec.updatedAt >= idbRec.updatedAt) {
        const ok = await this.idbPut(shadowRec);
        if (ok) this.removeShadow(key);
        return shadowRec;
      }
      this.removeShadow(key);
      return idbRec;
    });
  }

  private clearTimers(key: string): void {
    const item = this.pending.get(key);
    if (!item) return;
    if (item.timer) clearTimeout(item.timer);
    if (item.maxTimer) clearTimeout(item.maxTimer);
    this.pending.delete(key);
  }

  remove(key: string): Promise<boolean> {
    if (!key) return Promise.resolve(false);
    this.clearTimers(key);
    this.removeShadow(key);
    return this.enqueue(key, () => this.idbDelete(key));
  }

  flushDraft(
    key: string,
    payloadOrFn: Partial<DraftRecord> | (() => Partial<DraftRecord> | null) | null,
    syncShadow = true,
  ): DraftRecord | null {
    this.clearTimers(key);
    let payload: Partial<DraftRecord> | null = null;
    try {
      payload = typeof payloadOrFn === 'function' ? payloadOrFn() : payloadOrFn;
    } catch {
      return null;
    }
    const record = normalizeDraftRecord(
      payload && payload.key ? payload : { ...(payload ?? {}), key },
    );
    if (!record) return null;
    if (syncShadow) {
      this.writeShadow(record);
    }
    void this.put(record);
    return record;
  }

  scheduleSave(
    key: string,
    getPayload: () => Partial<DraftRecord> | null,
    delayMs = 800,
    maxWaitMs = 5000,
  ): void {
    if (!key) return;
    const existing = this.pending.get(key);
    if (existing?.timer) clearTimeout(existing.timer);
    const timer = setTimeout(() => {
      this.flushDraft(key, getPayload, false);
    }, delayMs);
    let maxTimer = existing?.maxTimer ?? null;
    if (!maxTimer && maxWaitMs > 0) {
      maxTimer = setTimeout(() => {
        const cur = this.pending.get(key);
        if (cur) this.flushDraft(key, cur.getPayload, false);
      }, maxWaitMs);
    }
    this.pending.set(key, { timer, maxTimer, getPayload });
  }

  flushSync(filter = ''): void {
    for (const [key, item] of Array.from(this.pending.entries())) {
      if (filter && key !== filter && !key.startsWith(`${filter}:`)) {
        continue;
      }
      this.flushDraft(key, item.getPayload, true);
    }
  }

  async promoteAllShadows(): Promise<number> {
    if (!this.storage) return 0;
    let promoted = 0;
    try {
      const keys: string[] = [];
      for (let i = 0; i < this.storage.length; i += 1) {
        const k = this.storage.key(i);
        if (k && k.startsWith(EMERG_PREFIX)) {
          keys.push(k.slice(EMERG_PREFIX.length));
        }
      }
      for (const draftKey of keys) {
        await this.get(draftKey);
        promoted += 1;
      }
    } catch {
      // ignore storage enumeration issues
    }
    return promoted;
  }

  async gc(): Promise<number> {
    const all = await this.idbGetAll();
    if (!all.length) return 0;
    const cutoff = Date.now() - GC_TTL_MS;
    const toDelete = new Set<string>();
    const alive: DraftRecord[] = [];
    for (const row of all) {
      if (!row?.key) continue;
      if ((row.updatedAt || 0) < cutoff) {
        toDelete.add(row.key);
      } else {
        alive.push(row);
      }
    }
    if (alive.length > GC_MAX_RECORDS) {
      alive.sort((a, b) => (a.updatedAt || 0) - (b.updatedAt || 0));
      for (let i = 0; i < alive.length - GC_MAX_RECORDS; i += 1) {
        toDelete.add(alive[i].key);
      }
    }
    for (const key of toDelete) {
      await this.enqueue(key, () => this.idbDelete(key));
    }
    return toDelete.size;
  }

  async init(): Promise<void> {
    await this.openDb();
    await this.promoteAllShadows();
    await this.gc();
  }
}

export function createDraftGuard(opts?: DraftGuardOptions): DraftGuard {
  return new DraftGuard(opts);
}

export const draftGuard = createDraftGuard();
export default draftGuard;
