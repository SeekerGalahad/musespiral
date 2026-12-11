/**
 * musespiral Wave E E-S3（2026-12-11）：移动端 /m 的 I/O 层（独立壳零构建产物，
 * 由 mobile.js 引入；命名 `mobile.*.js` 才能落在 capture_actions.MOBILE_ASSET_PREFIX
 * 窄门静态面）。命名导出均可注入（vitest 直测，见 mobile_pwa.test.ts）。
 *
 *  - IndexedDB `musespiral_mobile_outbox`：pending_outbox 弱网离线队列 + kv
 *    （Token 双存，供 sw.js 的 Web Share Target 上传复用）；
 *  - 发送面：剪藏 JSON fetch（captureBody 补 confirm/kind/client）/ 配对换
 *    Token / 上传 XHR（进度事件）；
 *  - replayAll：串行重放 + inFlight 互斥（服务端 sha256 / uri 锚去重 → 幂等）。
 */
export const DB_NAME = 'musespiral_mobile_outbox';
export const DB_VERSION = 1;
export const STORE_OUTBOX = 'pending_outbox';
export const STORE_KV = 'kv';
export const TOKEN_KEY = 'capture_token';
export const CLIENT_ID = 'android_pwa';

export function authHeaders(token) {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// ── 线格式（URL / 请求体构造，confirm 闸门都在这里）────────────────────

/** 剪藏载荷 → /api/capture/item 请求体（kind=auto 服务端自判）。 */
export function captureBody(input) {
  const src = input || {};
  return {
    confirm: true,
    kind: 'auto',
    text: String(src.text || ''),
    url: String(src.url || ''),
    title: String(src.title || ''),
    tags: Array.isArray(src.tags) ? src.tags.map((t) => String(t)) : [],
    client: CLIENT_ID,
  };
}

/** 传书 URL（confirm 闸门 + 联动开关走 query）。 */
export function uploadUrl(name, opts) {
  const q = new URLSearchParams({ confirm: '1', name: String(name || '') });
  q.set('auto_bundle', opts && opts.autoBundle ? '1' : '0');
  q.set('auto_deconstruct', opts && opts.autoDeconstruct ? '1' : '0');
  return `/api/localbook/upload?${q.toString()}`;
}

/** 媒体 URL（confirm 闸门 + 原名透传）。 */
export function mediaUrl(name) {
  const q = new URLSearchParams({ confirm: '1', name: String(name || '') });
  return `/api/capture/media?${q.toString()}`;
}

// ── IndexedDB（弱网队列 + SW 共享 kv；全部 Promise 化）──────────────────

export function openOutbox(idb) {
  return new Promise((resolve, reject) => {
    const req = idb.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_OUTBOX)) {
        db.createObjectStore(STORE_OUTBOX, { keyPath: 'id', autoIncrement: true });
      }
      if (!db.objectStoreNames.contains(STORE_KV)) db.createObjectStore(STORE_KV);
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error || new Error('IndexedDB 打开失败'));
  });
}

function txDone(tx) {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error || new Error('IndexedDB 事务失败'));
    tx.onabort = () => reject(tx.error || new Error('IndexedDB 事务中止'));
  });
}

export async function enqueue(db, record) {
  const tx = db.transaction(STORE_OUTBOX, 'readwrite');
  tx.objectStore(STORE_OUTBOX).put({ tries: 0, created_at: new Date().toISOString(), ...record });
  await txDone(tx);
}

export async function allRecords(db) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, 'readonly');
    const req = tx.objectStore(STORE_OUTBOX).getAll();
    req.onsuccess = () => resolve(req.result || []);
    req.onerror = () => reject(req.error || new Error('IndexedDB 读失败'));
  });
}

export async function deleteRecord(db, id) {
  const tx = db.transaction(STORE_OUTBOX, 'readwrite');
  tx.objectStore(STORE_OUTBOX).delete(id);
  await txDone(tx);
}

export async function kvSet(db, key, value) {
  const tx = db.transaction(STORE_KV, 'readwrite');
  tx.objectStore(STORE_KV).put(value, key);
  await txDone(tx);
}

export async function kvGet(db, key) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_KV, 'readonly');
    const req = tx.objectStore(STORE_KV).get(key);
    req.onsuccess = () => resolve(req.result === undefined ? null : req.result);
    req.onerror = () => reject(req.error || new Error('IndexedDB kv 读失败'));
  });
}

// ── 发送面（fetch 可注入；上传走 XHR 拿进度事件，XHR 工厂可注入）─────────

export async function sendItem(token, item, fetchImpl) {
  const f = fetchImpl || (typeof fetch === 'function' ? fetch : null);
  if (!f) throw new Error('当前环境无 fetch');
  const res = await f('/api/capture/item', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders(token) },
    body: JSON.stringify(captureBody(item)),
  });
  if (!res.ok) throw new Error(`capture/item HTTP ${res.status}`);
  return res.json();
}

export async function pairWithCode(code, fetchImpl) {
  const f = fetchImpl || (typeof fetch === 'function' ? fetch : null);
  if (!f) throw new Error('当前环境无 fetch');
  const res = await f('/api/capture/pair', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm: true, code: String(code || '') }),
  });
  const out = await res.json().catch(() => ({}));
  if (!res.ok || !out.token) throw new Error(out.error || `配对失败 HTTP ${res.status}`);
  return out;
}

/** XHR 上传（书 / 媒体二进制；onProgress(0..1)）。 */
export function sendUpload(token, pick, opts, XHRImpl) {
  const X = XHRImpl || (typeof XMLHttpRequest === 'function' ? XMLHttpRequest : null);
  if (!X) return Promise.reject(new Error('当前环境无 XMLHttpRequest'));
  const url = pick.kind === 'media'
    ? mediaUrl(pick.name)
    : uploadUrl(pick.name, pick.opts);
  return new Promise((resolve, reject) => {
    const xhr = new X();
    xhr.open('POST', url);
    xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    if (opts && opts.onProgress) {
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && ev.total > 0) opts.onProgress(ev.loaded / ev.total);
      };
    }
    xhr.onerror = () => reject(new Error('网络不可达（已入离线队列）'));
    xhr.ontimeout = () => reject(new Error('上传超时'));
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try { resolve(JSON.parse(xhr.responseText)); } catch { resolve({ ok: true }); }
      } else reject(new Error(`HTTP ${xhr.status}`));
    };
    xhr.send(pick.blob);
  });
}

// ── 离线重放（串行 + inFlight 互斥，防重入）──────────────────────────

let replaying = false;
export function __resetReplayGuard() { replaying = false; }

/**
 * 逐条重放 pending_outbox：成功即删（服务端 sha256/uri 锚去重 → 幂等），
 * 首条失败即停（保序，不吞后续）。返回 {sent, stopped, failed}。
 */
export async function replayAll(db, token, senders) {
  if (replaying) return { sent: 0, stopped: false, failed: null };
  replaying = true;
  let sent = 0;
  let failed = null;
  try {
    const records = await allRecords(db);
    records.sort((a, b) => a.id - b.id);
    for (const rec of records) {
      try {
        if (rec.kind === 'item') await (senders.sendItem || sendItem)(token, rec.item);
        else await (senders.sendUpload || sendUpload)(token, {
          name: rec.name, blob: rec.blob, kind: rec.media ? 'media' : 'book', opts: rec.opts,
        });
        await deleteRecord(db, rec.id);
        sent += 1;
      } catch (err) {
        failed = err instanceof Error ? err : new Error(String(err));
        break;
      }
    }
    return { sent, stopped: records.length > sent, failed };
  } finally {
    replaying = false;
  }
}
