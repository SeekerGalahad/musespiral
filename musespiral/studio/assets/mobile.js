/**
 * musespiral Wave E E-S3（2026-12-11）：移动端 /m 页入口（独立壳，零外部 CDN，
 * 零进 app.js）。纯函数 + DOM 装配在本文件；I/O（IndexedDB 离线队列 / 发送 /
 * 重放）在 ./mobile.io.js。DOM 装配受 `document.getElementById('m-root')` 守卫，
 * node 导入零副作用（vitest 直测两文件，见 mobile_pwa.test.ts）。
 *
 * 数据流：扫码配对（#pair= 短时码换 Bearer Token）→ localStorage + IndexedDB kv
 * 双存（kv 供 sw.js 的 Web Share Target 上传复用）；传书/剪藏走同源 fetch；
 * 弱网失败进 IndexedDB `musespiral_mobile_outbox.pending_outbox` 离线队列，
 * online/聚焦/手动触发串行重放（服务端 sha256 / uri 锚去重 → 重放幂等）。
 */
import {
  TOKEN_KEY,
  allRecords,
  authHeaders,
  enqueue,
  kvSet,
  openOutbox,
  pairWithCode,
  replayAll,
  sendItem,
  sendUpload,
} from './mobile.io.js';

export const TOKEN_STORAGE_KEY = 'musespiral_capture_token';
export const MAX_BOOK_BYTES = 64 * 1024 * 1024;
export const MAX_MEDIA_BYTES = 8 * 1024 * 1024;
export const BOOK_SUFFIXES = ['.txt', '.text', '.epub', '.md'];
export const PAIR_CODE_RE = /^[A-Za-z0-9]{6}$/;

// ── 纯函数（测试面）────────────────────────────────────────────────

/** `#pair=AB12CD`（大小写不敏感键名）→ 6 位配对码；无/ malformed → null。 */
export function pairCodeFromHash(hash) {
  const raw = String(hash || '').trim();
  if (!raw.startsWith('#')) return null;
  const m = raw.slice(1).match(/^[?&]?pair=([A-Za-z0-9]{6})$/);
  return m ? m[1] : null;
}

/** 选中文件 → 路由判定：书（后缀门） / 媒体（图片类型门，svg 恒拒）/ 拒绝。 */
export function classifyPick(file) {
  const name = String(file && file.name || '').toLowerCase();
  const type = String(file && file.type || '').toLowerCase();
  const size = Number(file && file.size || 0);
  if (BOOK_SUFFIXES.some((s) => name.endsWith(s))) {
    return size > MAX_BOOK_BYTES
      ? { kind: 'reject', reason: `超过 64 MiB 上限（${size} B）` }
      : { kind: 'book' };
  }
  if (type.startsWith('image/') && !type.includes('svg')) {
    return size > MAX_MEDIA_BYTES
      ? { kind: 'reject', reason: `图片超过 8 MiB 上限（${size} B）` }
      : { kind: 'media' };
  }
  return { kind: 'reject', reason: '只支持 .txt/.epub/.md 书籍与图片' };
}

/** 逗号分隔标签串 → 非空去重列表。 */
export function tagList(raw) {
  const out = [];
  for (const tok of String(raw || '').split(/[,，、\s]+/)) {
    const t = tok.trim();
    if (t && !out.includes(t)) out.push(t);
  }
  return out;
}

// ── DOM 装配（node 导入零副作用）────────────────────────────────────

function fmtBytes(n) {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MiB`;
  if (n >= 1024) return `${(n / 1024).toFixed(0)} KiB`;
  return `${n} B`;
}

async function init() {
  const $ = (id) => document.getElementById(id);
  if (!$('m-root')) return;
  const db = await openOutbox(indexedDB).catch(() => null);
  const state = { token: localStorage.getItem(TOKEN_STORAGE_KEY) || '', db };

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', { type: 'module' }).catch(() => {});
  }

  const setStatus = (text, cls) => {
    const el = $('m-status');
    if (!el) return;
    el.textContent = text;
    el.className = `m-status ${cls || ''}`.trim();
  };

  const refreshRecent = async () => {
    if (!state.token) return;
    try {
      const res = await fetch('/api/mobile/recent?limit=10', { headers: authHeaders(state.token) });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const out = await res.json();
      const badge = $('m-inbox-badge');
      if (badge) {
        badge.hidden = !out.inbox_unread;
        badge.textContent = `收件箱 ${out.inbox_unread}`;
      }
      const books = $('m-recent-books');
      if (books) {
        books.replaceChildren(...(out.books || []).slice(0, 5).map((b) => {
          const li = document.createElement('li');
          const t = document.createElement('span');
          t.textContent = b.title || b.id;
          const s = document.createElement('span');
          s.className = 'm-li-sub';
          s.textContent = `${b.format || ''} · ${b.chapters || 0} 章`;
          li.append(t, s);
          return li;
        }));
      }
      const caps = $('m-recent-caps');
      if (caps) {
        caps.replaceChildren(...(out.captures || []).slice(0, 5).map((c) => {
          const li = document.createElement('li');
          const t = document.createElement('span');
          t.textContent = c.title || c.id;
          const s = document.createElement('span');
          s.className = 'm-li-sub';
          s.textContent = `${c.sub_type || c.type || ''}${c.read ? '' : ' · 未读'}`;
          li.append(t, s);
          return li;
        }));
      }
    } catch { /* 离线：保留上次列表 */ }
  };

  let captureTimer = null;
  const setCaptureMsg = (text, ok) => {
    const el = $('m-capture-msg');
    if (!el) return;
    if (captureTimer) { clearTimeout(captureTimer); captureTimer = null; }
    el.textContent = text || '';
    el.className = ok ? 'm-hint m-capture-ok' : 'm-hint';
    if (text && ok) {
      captureTimer = setTimeout(() => {
        if (el.textContent === text) { el.textContent = ''; el.className = 'm-hint'; }
      }, 2800);
    }
  };

  const syncOutboxInfo = async () => {
    const el = $('m-outbox-info');
    if (!el || !state.db) return;
    const records = await allRecords(state.db).catch(() => []);
    el.textContent = records.length ? `离线待发 ${records.length} 条（点击重试）` : '';
    el.title = records.length ? '重发离线队列' : '';
    el.className = records.length ? 'm-hint m-outbox-retry' : 'm-hint';
  };

  const pairFlow = async (code) => {
    const out = await pairWithCode(code);
    state.token = out.token;
    localStorage.setItem(TOKEN_STORAGE_KEY, out.token);
    if (state.db) await kvSet(state.db, TOKEN_KEY, out.token);
    history.replaceState(null, '', '/m');
    return out;
  };

  const afterPaired = () => {
    $('m-pair')?.setAttribute('hidden', '');
    $('m-main')?.removeAttribute('hidden');
    setStatus('已配对 · 局域网在线', 'm-on');
    void refreshRecent();
    void syncOutboxInfo();
    void replayAll(state.db, state.token).then(syncOutboxInfo);
  };

  const pairFail = (err) => {
    const errEl = $('m-pair-err');
    if (errEl) { errEl.textContent = `配对失败：${err.message || err}`; errEl.hidden = false; }
    $('m-pair')?.removeAttribute('hidden');
  };

  const code = pairCodeFromHash(location.hash);
  if (state.token) {
    afterPaired();
    fetch('/api/capture/ping', { headers: authHeaders(state.token) })
      .then((r) => { if (!r.ok) throw new Error('ping'); })
      .then(() => setStatus('已配对 · 局域网在线', 'm-on'))
      .catch(() => setStatus('已配对 · 服务端不可达', 'm-off'));
  } else if (code) {
    pairFlow(code).then(afterPaired).catch(pairFail);
  } else {
    $('m-pair')?.removeAttribute('hidden');
    setStatus('未配对', 'm-off');
  }

  $('m-pair-form')?.addEventListener('submit', (ev) => {
    ev.preventDefault();
    const val = ($('m-pair-code')?.value || '').trim();
    if (!PAIR_CODE_RE.test(val)) {
      const errEl = $('m-pair-err');
      if (errEl) { errEl.textContent = '配对码是 6 位字母数字'; errEl.hidden = false; }
      return;
    }
    pairFlow(val).then(afterPaired).catch(pairFail);
  });

  $('m-files')?.addEventListener('change', (ev) => {
    const files = [...(ev.target.files || [])];
    const queue = $('m-queue');
    ev.target.value = '';
    const autoBundle = Boolean($('m-auto-bundle')?.checked);
    const autoDeconstruct = Boolean($('m-auto-decon')?.checked);
    for (const file of files) {
      const pick = classifyPick(file);
      const li = document.createElement('li');
      const name = document.createElement('div');
      const meta = document.createElement('div');
      meta.className = 'm-q-meta';
      const bar = document.createElement('div');
      bar.className = 'm-q-line';
      const fill = document.createElement('div');
      fill.className = 'm-q-bar';
      bar.append(fill);
      name.textContent = `${file.name} · ${fmtBytes(file.size)}`;
      li.append(name, meta, bar);
      if (pick.kind === 'reject') {
        li.className = 'm-q-fail';
        meta.textContent = pick.reason;
        queue?.append(li);
        continue;
      }
      meta.textContent = pick.kind === 'book' ? '上传中…' : '图片入素材库…';
      queue?.append(li);
      sendUpload(state.token, { name: file.name, blob: file, kind: pick.kind, opts: { autoBundle, autoDeconstruct } }, {
        onProgress: (p) => { fill.style.width = `${Math.round(p * 100)}%`; },
      }).then((out) => {
        li.className = 'm-q-ok';
        fill.style.width = '100%';
        const b = out && out.book;
        meta.textContent = out && out.deduplicated ? '重复书籍（已去重）'
          : b && b.chapters ? `已入架 · ${b.chapters} 章` : '完成';
        void refreshRecent();
      }).catch(() => {
        if (!state.db) { li.className = 'm-q-fail'; meta.textContent = '失败（无离线队列）'; return; }
        enqueue(state.db, pick.kind === 'media'
          ? { kind: 'upload', media: true, name: file.name, blob: file }
          : { kind: 'upload', name: file.name, blob: file, opts: { autoBundle, autoDeconstruct } })
          .then(() => { meta.textContent = '弱网 · 已入离线队列'; void syncOutboxInfo(); });
      });
    }
  });

  $('m-capture-send')?.addEventListener('click', () => {
    const textEl = $('m-capture-text');
    const tags = tagList($('m-capture-tags')?.value);
    const text = textEl?.value || '';
    if (!text.trim()) return;
    const btn = $('m-capture-send');
    if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
    setCaptureMsg('', false);
    sendItem(state.token, { text, tags })
      .then(() => {
        if (textEl) textEl.value = '';
        if ($('m-capture-tags')) $('m-capture-tags').value = '';
        setCaptureMsg('已存 · 刚入库', true);
        void refreshRecent();
      })
      .catch(() => {
        if (!state.db) { setCaptureMsg('保存失败（无离线队列）', false); return; }
        return enqueue(state.db, { kind: 'item', item: { text, tags } }).then(() => {
          if (textEl) textEl.value = '';
          if ($('m-capture-tags')) $('m-capture-tags').value = '';
          setCaptureMsg('弱网 · 已入离线队列', false);
          void syncOutboxInfo();
        });
      })
      .finally(() => { if (btn) { btn.disabled = false; btn.textContent = '存一条'; } });
  });

  $('m-outbox-info')?.addEventListener('click', () => {
    if (!state.db || !state.token) return;
    void replayAll(state.db, state.token).then(({ sent, failed }) => {
      if (failed) setStatus('重放中断 · 服务端不可达', 'm-off');
      else if (sent > 0) { setStatus('离线队列已清空', 'm-on'); void refreshRecent(); }
      void syncOutboxInfo();
    });
  });

  window.addEventListener('online', () => {
    if (state.db && state.token) void replayAll(state.db, state.token).then(syncOutboxInfo);
  });
  window.addEventListener('focus', () => {
    if (state.db && state.token && navigator.onLine !== false) {
      void replayAll(state.db, state.token).then(syncOutboxInfo);
    }
  });
  const shared = new URLSearchParams(location.search).get('shared');
  if (shared === 'ok') setStatus('分享内容已接收', 'm-on');
  else if (shared === 'fail') setStatus('分享内容已入离线队列', 'm-off');
  if (shared) history.replaceState(null, '', '/m');
}

if (typeof document !== 'undefined' && typeof indexedDB !== 'undefined'
    && document.getElementById('m-root')) {
  void init();
}
