// A1.2 IndexedDB 本地草稿崩溃恢复 + localStorage 紧急同步影子
//
// 冻结契约（Doc 00 §2 / Doc 01 §1.2）：
// - DB 名：musespiral_studio_drafts_v1，version 1，ObjectStore `drafts` (keyPath: 'key', index `by_updated` on `updatedAt`)
// - 紧急同步影子：localStorage 键前缀 `ms.draft.emerg.<key>`（单条上限 200KB；绝不用 sessionStorage）
// - Record Schema：{ key, kind, root, path, content, cursor, baseHash, baseLength, updatedAt, schemaVersion: 1 }
// - 架构五问 Q5：同一 key 的异步 put/remove 经按 key 串行 Promise 链定序，防保存后 remove 被慢 put 覆盖。

export const DB_NAME = 'musespiral_studio_drafts_v1';
export const DB_VERSION = 1;
export const STORE_NAME = 'drafts';
export const SCHEMA_VERSION = 1;
export const EMERG_PREFIX = 'ms.draft.emerg.';
export const EMERG_MAX_BYTES = 200 * 1024;
export const GC_TTL_MS = 14 * 24 * 3600 * 1000;
export const GC_MAX_RECORDS = 50;

function fnv1aHex(str) {
  let h = 0x811c9dc5;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16).padStart(8, '0');
}

export async function sha256Hex(text) {
  const str = String(text ?? '');
  try {
    if (typeof crypto !== 'undefined' && crypto.subtle && typeof TextEncoder !== 'undefined') {
      const buf = new TextEncoder().encode(str);
      const digest = await crypto.subtle.digest('SHA-256', buf);
      return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, '0'))
        .join('');
    }
  } catch (_err) {
    // 非安全上下文等场景自动回退同步 FNV-1a
  }
  return `fnv1a:${fnv1aHex(str)}`;
}

function normalizeRecord(raw) {
  if (!raw || typeof raw !== 'object' || !raw.key) return null;
  const content = typeof raw.content === 'string' ? raw.content : JSON.stringify(raw.content ?? '');
  const rec = {
    key: String(raw.key),
    kind: String(raw.kind || (String(raw.key).startsWith('design:') ? 'design' : 'article')),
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

export function createDraftStore(opts = {}) {
  const idbFactory = opts.indexedDB !== undefined
    ? opts.indexedDB
    : (typeof indexedDB !== 'undefined' ? indexedDB : null);
  const storage = opts.localStorage !== undefined
    ? opts.localStorage
    : (typeof localStorage !== 'undefined' ? localStorage : null);

  let dbPromise = null;
  /** @type {Map<string, Promise<any>>} */
  const chains = new Map();
  /** @type {Map<string, { timer: any, maxTimer: any, getPayload: () => any }>} */
  const pending = new Map();

  function enqueue(key, fn) {
    const prev = chains.get(key) || Promise.resolve();
    const next = prev.then(fn, fn);
    const tracked = next.finally(() => {
      if (chains.get(key) === tracked) {
        chains.delete(key);
      }
    });
    chains.set(key, tracked);
    return next;
  }

  function openDb() {
    if (!idbFactory) return Promise.resolve(null);
    if (dbPromise) return dbPromise;
    dbPromise = new Promise((resolve) => {
      try {
        const req = idbFactory.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = () => {
          const db = req.result;
          let store;
          if (!db.objectStoreNames.contains(STORE_NAME)) {
            store = db.createObjectStore(STORE_NAME, { keyPath: 'key' });
          } else {
            store = req.transaction.objectStore(STORE_NAME);
          }
          if (!store.indexNames.contains('by_updated')) {
            store.createIndex('by_updated', 'updatedAt', { unique: false });
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch (_err) {
        resolve(null);
      }
    });
    return dbPromise;
  }

  function readShadow(key) {
    if (!storage) return null;
    try {
      const raw = storage.getItem(EMERG_PREFIX + key);
      if (!raw) return null;
      return normalizeRecord(JSON.parse(raw));
    } catch (_err) {
      return null;
    }
  }

  function writeShadow(record) {
    if (!storage || !record || record.hasBinaryBg) return false;
    try {
      const json = JSON.stringify(record);
      if (json.length > EMERG_MAX_BYTES) return false;
      storage.setItem(EMERG_PREFIX + record.key, json);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function removeShadow(key) {
    if (!storage) return;
    try {
      storage.removeItem(EMERG_PREFIX + key);
    } catch (_err) {
      // ignore quota/security errors
    }
  }

  async function idbGet(key) {
    const db = await openDb();
    if (!db) return null;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readonly');
        const req = tx.objectStore(STORE_NAME).get(key);
        req.onsuccess = () => resolve(req.result ? normalizeRecord(req.result) : null);
        req.onerror = () => resolve(null);
      } catch (_err) {
        resolve(null);
      }
    });
  }

  async function idbPut(record) {
    const db = await openDb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        tx.objectStore(STORE_NAME).put(record);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
        tx.onabort = () => resolve(false);
      } catch (_err) {
        resolve(false);
      }
    });
  }

  async function idbDelete(key) {
    const db = await openDb();
    if (!db) return false;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        tx.objectStore(STORE_NAME).delete(key);
        tx.oncomplete = () => resolve(true);
        tx.onerror = () => resolve(false);
        tx.onabort = () => resolve(false);
      } catch (_err) {
        resolve(false);
      }
    });
  }

  async function idbGetAll() {
    const db = await openDb();
    if (!db) return [];
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STORE_NAME, 'readonly');
        const req = tx.objectStore(STORE_NAME).getAll();
        req.onsuccess = () => resolve(Array.isArray(req.result) ? req.result : []);
        req.onerror = () => resolve([]);
      } catch (_err) {
        resolve([]);
      }
    });
  }

  function put(rawRecord) {
    const record = normalizeRecord(rawRecord);
    if (!record) return Promise.resolve(false);
    return enqueue(record.key, async () => {
      const ok = await idbPut(record);
      if (ok) {
        removeShadow(record.key);
      } else {
        writeShadow(record);
      }
      return ok;
    });
  }

  function get(key) {
    const k = String(key || '');
    if (!k) return Promise.resolve(null);
    return enqueue(k, async () => {
      const [idbRec, shadowRec] = [await idbGet(k), readShadow(k)];
      if (!shadowRec) return idbRec;
      if (!idbRec || shadowRec.updatedAt >= idbRec.updatedAt) {
        const ok = await idbPut(shadowRec);
        if (ok) removeShadow(k);
        return shadowRec;
      }
      removeShadow(k);
      return idbRec;
    });
  }

  function clearTimers(key) {
    const item = pending.get(key);
    if (!item) return;
    if (item.timer) clearTimeout(item.timer);
    if (item.maxTimer) clearTimeout(item.maxTimer);
    pending.delete(key);
  }

  function remove(key) {
    const k = String(key || '');
    if (!k) return Promise.resolve(false);
    clearTimers(k);
    removeShadow(k);
    return enqueue(k, () => idbDelete(k));
  }

  function flushKeyNow(key, getPayload, { syncShadow = false } = {}) {
    clearTimers(key);
    let payload;
    try {
      payload = typeof getPayload === 'function' ? getPayload() : getPayload;
    } catch (_err) {
      return null;
    }
    const record = normalizeRecord(payload && payload.key ? payload : { ...(payload || {}), key });
    if (!record) return null;
    if (syncShadow) {
      writeShadow(record);
    }
    void put(record);
    return record;
  }

  function scheduleSave(key, getPayload, delayMs = 800, maxWaitMs = 5000) {
    const k = String(key || '');
    if (!k || typeof getPayload !== 'function') return;
    const existing = pending.get(k);
    if (existing && existing.timer) {
      clearTimeout(existing.timer);
    }
    const timer = setTimeout(() => {
      flushKeyNow(k, getPayload, { syncShadow: false });
    }, delayMs);
    let maxTimer = existing ? existing.maxTimer : null;
    if (!maxTimer && maxWaitMs > 0) {
      maxTimer = setTimeout(() => {
        const cur = pending.get(k);
        if (cur) flushKeyNow(k, cur.getPayload, { syncShadow: false });
      }, maxWaitMs);
    }
    pending.set(k, { timer, maxTimer, getPayload });
  }

  function flushSync(filter) {
    const target = filter ? String(filter) : '';
    for (const [key, item] of Array.from(pending.entries())) {
      if (target && key !== target && !key.startsWith(`${target}:`)) {
        continue;
      }
      flushKeyNow(key, item.getPayload, { syncShadow: true });
    }
  }

  async function promoteAllShadows() {
    if (!storage) return 0;
    let promoted = 0;
    try {
      const keys = [];
      for (let i = 0; i < storage.length; i += 1) {
        const k = storage.key(i);
        if (k && k.startsWith(EMERG_PREFIX)) {
          keys.push(k.slice(EMERG_PREFIX.length));
        }
      }
      for (const draftKey of keys) {
        await get(draftKey);
        promoted += 1;
      }
    } catch (_err) {
      // ignore storage enumeration issues
    }
    return promoted;
  }

  async function gc() {
    const all = await idbGetAll();
    if (!all.length) return 0;
    const now = Date.now();
    const cutoff = now - GC_TTL_MS;
    const toDelete = new Set();
    const alive = [];
    for (const row of all) {
      if (!row || !row.key) continue;
      if ((row.updatedAt || 0) < cutoff) {
        toDelete.add(row.key);
      } else {
        alive.push(row);
      }
    }
    if (alive.length > GC_MAX_RECORDS) {
      alive.sort((a, b) => (a.updatedAt || 0) - (b.updatedAt || 0));
      const overflow = alive.length - GC_MAX_RECORDS;
      for (let i = 0; i < overflow; i += 1) {
        toDelete.add(alive[i].key);
      }
    }
    for (const key of toDelete) {
      await enqueue(key, () => idbDelete(key));
    }
    return toDelete.size;
  }

  async function init() {
    await openDb();
    await promoteAllShadows();
    await gc();
  }

  return {
    init,
    get,
    put,
    remove,
    scheduleSave,
    flushSync,
    gc,
    sha256Hex,
  };
}

const draftStore = createDraftStore();

if (typeof window !== 'undefined' && window.__ms) {
  window.__ms.drafts = draftStore;
}

export const init = draftStore.init;
export const get = draftStore.get;
export const put = draftStore.put;
export const remove = draftStore.remove;
export const scheduleSave = draftStore.scheduleSave;
export const flushSync = draftStore.flushSync;
export const gc = draftStore.gc;

export default draftStore;
