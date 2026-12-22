/**
 * Lazy-loaded IndexedDB persistence, shadow promotion, and 14-day GC for DraftGuard.
 * Split out of `draft_guard.ts` in v1.2 Wave 0 to keep `dist/app.js` gzip well below budget.
 */

import {
  DB_NAME,
  DB_VERSION,
  EMERG_PREFIX,
  GC_MAX_RECORDS,
  GC_TTL_MS,
  STORE_NAME,
  normalizeDraftRecord,
  type DraftRecord,
} from './draft_guard';

export function openDraftDb(idbFactory: IDBFactory | null): Promise<IDBDatabase | null> {
  if (!idbFactory) return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      const req = idbFactory.open(DB_NAME, DB_VERSION);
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
}

export async function idbGetRecord(
  db: IDBDatabase | null,
  key: string,
): Promise<DraftRecord | null> {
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

export async function idbPutRecord(
  db: IDBDatabase | null,
  record: DraftRecord,
): Promise<boolean> {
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

export async function idbDeleteRecord(
  db: IDBDatabase | null,
  key: string,
): Promise<boolean> {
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

export async function idbGetAllRecords(db: IDBDatabase | null): Promise<DraftRecord[]> {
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

export async function promoteShadowsWith(
  storage: Storage | null,
  getFn: (key: string) => Promise<DraftRecord | null>,
): Promise<number> {
  if (!storage) return 0;
  let promoted = 0;
  try {
    const keys: string[] = [];
    for (let i = 0; i < storage.length; i += 1) {
      const k = storage.key(i);
      if (k && k.startsWith(EMERG_PREFIX)) {
        keys.push(k.slice(EMERG_PREFIX.length));
      }
    }
    for (const draftKey of keys) {
      await getFn(draftKey);
      promoted += 1;
    }
  } catch {
    // ignore storage enumeration issues
  }
  return promoted;
}

export async function gcDraftRecords(
  db: IDBDatabase | null,
  enqueueDelete: (key: string) => Promise<boolean>,
): Promise<number> {
  const all = await idbGetAllRecords(db);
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
    await enqueueDelete(key);
  }
  return toDelete.size;
}
