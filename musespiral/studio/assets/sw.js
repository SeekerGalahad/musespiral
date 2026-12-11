/**
 * musespiral Wave E E-S3（2026-12-11）：/m 移动壳 Service Worker（ES module SW；
 * 注册见 mobile.js `register('/sw.js', { type: 'module' })`，Chrome 91+/Android 支持）。
 *  - 静态壳缓存（stale-while-revalidate：离线可开 /m）
 *  - Web Share Target：拦截 `POST /m`（manifest share_target action），multipart
 *    表单里的文件转原始二进制 fetch 直传 `/api/localbook/upload`、文本/链接转
 *    `/api/capture/item`（Token 从 IndexedDB kv 读——页面配对时双存于此）
 *  - API 数据面（ping/recent）恒走网络不缓存；弱网语义在页面层（IndexedDB
 *    离线队列），不在 SW 层
 *  - 零外部 CDN：不加载任何远端脚本；缓存列表只有同源路径
 * 函数均导出且依赖可注入（vitest 直测 handleShare；node 导入不注册监听）。
 */
const CACHE = 'musespiral-mobile-v1';
const SHELL = ['/m', '/manifest.webmanifest', '/assets/mobile.css', '/assets/mobile.js',
  '/assets/mobile.io.js', '/mobile-icon-192.png', '/mobile-icon-512.png'];
const DB_NAME = 'musespiral_mobile_outbox';
const STORE_KV = 'kv';
const TOKEN_KEY = 'capture_token';
const BOOK_SUFFIXES = ['.txt', '.text', '.epub', '.md'];

/** 读配对时双存的 Token（IndexedDB kv；读不到 → null → 分享上传按未配对失败）。 */
export function readToken(idb) {
  const factory = idb || (typeof indexedDB !== 'undefined' ? indexedDB : null);
  if (!factory) return Promise.resolve(null);
  return new Promise((resolve) => {
    const req = factory.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains('pending_outbox')) {
        req.result.createObjectStore('pending_outbox', { keyPath: 'id', autoIncrement: true });
      }
      if (!req.result.objectStoreNames.contains(STORE_KV)) {
        req.result.createObjectStore(STORE_KV);
      }
    };
    req.onsuccess = () => {
      try {
        const tx = req.result.transaction(STORE_KV, 'readonly');
        const get = tx.objectStore(STORE_KV).get(TOKEN_KEY);
        get.onsuccess = () => resolve(get.result === undefined ? null : get.result);
        get.onerror = () => resolve(null);
      } catch { resolve(null); }
    };
    req.onerror = () => resolve(null);
  });
}

/** 分享文件 → 原始二进制流式直传（服务端 64 KiB 分块落盘，内存峰值 <2 MiB）。 */
export async function uploadBook(token, file, fetchImpl) {
  const f = fetchImpl || fetch;
  const q = new URLSearchParams({ confirm: '1', name: file.name || 'shared.txt', auto_bundle: '1' });
  const res = await f(`/api/localbook/upload?${q.toString()}`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/octet-stream' },
    body: file,
  });
  if (!res.ok) throw new Error(`upload HTTP ${res.status}`);
}

/** 分享文本/标题/URL → 一条剪藏（服务端 kind=auto 自判与去重）。 */
export async function captureSharedText(token, data, fetchImpl) {
  const text = `${data.get('text') || ''}\n${data.get('title') || ''}`.trim();
  const url = data.get('url') || '';
  if (!text && !url) return;
  const f = fetchImpl || fetch;
  const res = await f('/api/capture/item', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ confirm: true, kind: 'auto', text, url, client: 'share_target' }),
  });
  if (!res.ok) throw new Error(`capture/item HTTP ${res.status}`);
}

/** Web Share Target 主入口：multipart → 书文件直传 + 文本落剪藏，303 回 /m。
 *
 * `deps`（可注入，vitest 直测）：{idb, fetch, base}。`base` 为本源 origin——
 * 重定向用绝对地址（浏览器与 node undici 均合法）；缺省取 SW 自身 origin。
 */
export async function handleShare(request, deps) {
  const d = deps || {};
  const base = d.base
    || (typeof self !== 'undefined' && self.location ? self.location.origin : '');
  try {
    const data = await request.formData();
    const token = await readToken(d.idb);
    if (!token) return Response.redirect(`${base}/m?shared=fail`, 303);
    const files = (data.getAll('file') || []).filter((x) => x && typeof x.name === 'string');
    for (const file of files) {
      const isBook = BOOK_SUFFIXES.some((s) => String(file.name || '').toLowerCase().endsWith(s));
      if (isBook) await uploadBook(token, file, d.fetch);
    }
    await captureSharedText(token, data, d.fetch);
    return Response.redirect(`${base}/m?shared=ok`, 303);
  } catch {
    return Response.redirect(`${base}/m?shared=fail`, 303);
  }
}

function shellResponse(request) {
  return (async () => {
    const cache = await caches.open(CACHE);
    const cached = await cache.match(request);
    const fresh = fetch(request).then((res) => {
      if (res && res.ok) cache.put(request, res.clone());
      return res;
    }).catch(() => null);
    return cached || (await fresh) || Response.error();
  })();
}

/* 浏览器 SW 环境才注册监听（node/vitest 导入零副作用）。 */
if (typeof self !== 'undefined' && typeof self.addEventListener === 'function'
    && typeof location !== 'undefined') {
  self.addEventListener('install', (event) => {
    event.waitUntil(
      caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()),
    );
  });

  self.addEventListener('activate', (event) => {
    event.waitUntil(
      caches.keys()
        .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
        .then(() => self.clients.claim()),
    );
  });

  self.addEventListener('fetch', (event) => {
    const { request } = event;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin) return;
    if (request.method === 'POST' && url.pathname === '/m') {
      event.respondWith(handleShare(request));
      return;
    }
    if (request.method !== 'GET') return; // API POST（上传/剪藏）恒直连：弱网语义在页面层
    if (url.pathname.startsWith('/api/')) return; // 数据面不缓存（新鲜度优先）
    if (!SHELL.includes(url.pathname)) return;
    // 壳资源：stale-while-revalidate（离线可开 /m，后台顺带更新缓存）
    event.respondWith(shellResponse(request));
  });
}
