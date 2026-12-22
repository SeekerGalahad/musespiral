/**
 * Wave E E-S3 · 移动端 /m 壳（`musespiral/studio/assets/mobile.js` + `sw.js`）的
 * Vitest 锁（node 环境直测产物文件——零外部 CDN 的独立壳没有 Vite 构建，本测试
 * 是它唯一的机器门；import 路径指到仓库产物，transform 走 vitest 同管线）。
 *
 *  ① 纯函数：配对 hash 解析（6 位）、选中文件分类（书/媒体/拒绝 + 体量门）、
 *     请求体/URL 构造（confirm 闸门与联动开关）、标签清洗；
 *  ② IndexedDB 弱网队列（验收「离线写 IndexedDB 恢复后重放」）：enqueue →
 *     弱网发送失败保留 → replayAll 串行重放成功即删、失败保序中断、重入互斥；
 *  ③ XHR 上传（工厂注入）：confirm=1 + name + Bearer + 进度回调；
 *  ④ Web Share Target（验收「接收文件与文本」）：sw.handleShare 的 multipart
 *     → 书文件转原始二进制 fetch 直传 /api/localbook/upload、文本+URL 落
 *     /api/capture/item、Token 从 IndexedDB kv 读、303 回 /m。
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DB_NAME,
  allRecords,
  authHeaders,
  captureBody,
  deleteRecord,
  enqueue,
  kvGet,
  kvSet,
  mediaUrl,
  openOutbox,
  pairWithCode,
  replayAll,
  sendItem,
  sendUpload,
  uploadUrl,
  __resetReplayGuard,
} from '../../../../musespiral/studio/assets/mobile.io.js';
import {
  TOKEN_STORAGE_KEY,
  classifyPick,
  pairCodeFromHash,
  tagList,
} from '../../../../musespiral/studio/assets/mobile.js';
import { handleShare, readToken } from '../../../../musespiral/studio/assets/sw.js';

// ── 最小 IndexedDB 假件（仅实现 mobile.js 消费的面：open/upgrade + tx 读写）──

interface FakeStore { put(value: unknown, key?: unknown): unknown; get(key: unknown): unknown; getAll(): unknown; delete(key: unknown): unknown }
function fakeIDB() {
  const outbox = new Map<number, Record<string, unknown> & { id?: number }>();
  const kv = new Map<string, unknown>();
  let seq = 1;
  const mkReq = (result: unknown) => {
    const req: { result: unknown; onsuccess: (() => void) | null; onerror: (() => void) | null } = {
      result, onsuccess: null, onerror: null,
    };
    return req;
  };
  const db = {
    objectStoreNames: { contains: (name: string) => name === 'pending_outbox' || name === 'kv' },
    createObjectStore: vi.fn(),
    transaction(store: string, _mode?: string) {
      const map = store === 'kv' ? kv : outbox;
      const tx: {
        objectStore: () => FakeStore;
        oncomplete: (() => void) | null;
        onerror: (() => void) | null;
        onabort: (() => void) | null;
      } = { objectStore: () => ({} as FakeStore), oncomplete: null, onerror: null, onabort: null };
      const storeApi: FakeStore = {
        put(value, key) {
          if (map === outbox) {
            const rec = value as Record<string, unknown> & { id?: number };
            if (rec.id === undefined) rec.id = seq++;
            outbox.set(rec.id, rec);
          } else if (key !== undefined) kv.set(String(key), value);
          return mkReq(undefined);
        },
        get(key) {
          const req = mkReq(map === outbox ? outbox.get(key as number) : kv.get(String(key)));
          queueMicrotask(() => req.onsuccess?.());
          return req;
        },
        getAll() {
          const req = mkReq([...(map as Map<unknown, unknown>).values()]);
          queueMicrotask(() => req.onsuccess?.());
          return req;
        },
        delete(key) {
          if (map === outbox) outbox.delete(key as number);
          else kv.delete(String(key));
          return mkReq(undefined);
        },
      };
      tx.objectStore = () => storeApi;
      queueMicrotask(() => tx.oncomplete?.());
      return tx;
    },
  };
  const openReq: {
    result: unknown; onupgradeneeded: (() => void) | null;
    onsuccess: (() => void) | null; onerror: (() => void) | null;
  } = { result: db, onupgradeneeded: null, onsuccess: null, onerror: null };
  const openImpl = (_name: string, _version?: number) => {
    queueMicrotask(() => { openReq.onupgradeneeded?.(); openReq.onsuccess?.(); });
    return openReq;
  };
  return {
    open: vi.fn(openImpl),
    __outbox: outbox,
    __kv: kv,
  };
}

beforeEach(() => {
  __resetReplayGuard();
});

// ── 纯函数 ───────────────────────────────────────────────────────

describe('pairCodeFromHash（6 位配对码）', () => {
  it('#pair=AB12CD → 码；malformed/空 → null', () => {
    expect(pairCodeFromHash('#pair=AB12CD')).toBe('AB12CD');
    expect(pairCodeFromHash('#pair=ab12')).toBeNull();
    expect(pairCodeFromHash('#pair=ABCDEF1')).toBeNull();
    expect(pairCodeFromHash('pair=AB12CD')).toBeNull();
    expect(pairCodeFromHash('#other=x')).toBeNull();
    expect(pairCodeFromHash('')).toBeNull();
  });
});

describe('classifyPick（书/媒体/拒绝 三分类 + 体量门）', () => {
  it('书后缀门：.txt/.text/.epub/.md → book；64 MiB 拒绝', () => {
    expect(classifyPick({ name: '诡秘之主.epub', size: 1024, type: '' })).toEqual({ kind: 'book' });
    expect(classifyPick({ name: 'notes.MD', size: 10, type: '' })).toEqual({ kind: 'book' });
    expect(classifyPick({ name: 'a.txt', size: 64 * 1024 * 1024 + 1, type: '' }).kind).toBe('reject');
  });
  it('图片门：image/* → media（svg 恒拒）；8 MiB 拒绝', () => {
    expect(classifyPick({ name: 'shot.png', size: 1024, type: 'image/png' })).toEqual({ kind: 'media' });
    expect(classifyPick({ name: 'x.svg', size: 10, type: 'image/svg+xml' }).kind).toBe('reject');
    expect(classifyPick({ name: 'shot.jpg', size: 8 * 1024 * 1024 + 1, type: 'image/jpeg' }).kind).toBe('reject');
  });
  it('其余一律拒绝（如 .mp4/.docx）', () => {
    expect(classifyPick({ name: 'a.mp4', size: 5, type: 'video/mp4' }).kind).toBe('reject');
    expect(classifyPick({ name: 'a.docx', size: 5, type: '' }).kind).toBe('reject');
  });
});

describe('URL 与请求体构造（confirm 闸门）', () => {
  it('uploadUrl：confirm=1 + name + 联动开关；mediaUrl：confirm=1 + name', () => {
    expect(uploadUrl('书 名.txt', { autoBundle: true, autoDeconstruct: false })).toBe(
      '/api/localbook/upload?confirm=1&name=%E4%B9%A6+%E5%90%8D.txt&auto_bundle=1&auto_deconstruct=0',
    );
    expect(mediaUrl('截图.png')).toContain('confirm=1');
    expect(mediaUrl('截图.png')).toContain('%E6%88%AA%E5%9B%BE.png');
  });
  it('captureBody：confirm:true + kind:auto + client=android_pwa', () => {
    const body = captureBody({ text: '灵感', url: '', tags: ['a'] });
    expect(body.confirm).toBe(true);
    expect(body.kind).toBe('auto');
    expect(body.client).toBe('android_pwa');
    expect(body.tags).toEqual(['a']);
  });
  it('tagList：逗号/顿号/空格分隔 + 去重；authHeaders', () => {
    expect(tagList('灵感, 桥段、灵感　伏笔')).toEqual(['灵感', '桥段', '伏笔']);
    expect(authHeaders('ms_cap_X')).toEqual({ Authorization: 'Bearer ms_cap_X' });
    expect(authHeaders('')).toEqual({});
  });
});

// ── IndexedDB 弱网队列（离线写 → 恢复后重放）────────────────────────

describe('outbox（fake IDB：enqueue / 重放 / kv）', () => {
  it('离线写入保留 → 恢复重放成功即删（服务端幂等由 sha256/uri 锚兜底）', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    expect(idb.open).toHaveBeenCalledWith(DB_NAME, 1);
    await enqueue(db, { kind: 'item', item: { text: '弱网灵感', tags: [] } });
    await enqueue(db, { kind: 'item', item: { text: '第二条', tags: [] } });
    expect((await allRecords(db)).length).toBe(2);

    const sendItemFn = vi.fn().mockResolvedValue({ ok: true, status: 'created' });
    const out = await replayAll(db, 'ms_cap_T', { sendItem: sendItemFn });
    expect(out).toEqual({ sent: 2, stopped: false, failed: null });
    expect(sendItemFn).toHaveBeenCalledTimes(2);
    expect((await allRecords(db)).length).toBe(0);
  });

  it('重放失败保序中断（首条卡住不吞后续）且记录保留', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await enqueue(db, { kind: 'item', item: { text: 'a' } });
    await enqueue(db, { kind: 'item', item: { text: 'b' } });
    const sendItemFn = vi.fn().mockRejectedValue(new Error('offline'));
    const out = await replayAll(db, 'ms_cap_T', { sendItem: sendItemFn });
    expect(out.sent).toBe(0);
    expect(out.failed).toBeInstanceOf(Error);
    expect(out.stopped).toBe(true);
    expect((await allRecords(db)).length).toBe(2);
  });

  it('重入互斥：在飞重放期间并发调用零发送', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await enqueue(db, { kind: 'item', item: { text: 'a' } });
    let release!: () => void;
    const gate = new Promise<void>((r) => { release = r; });
    const sendItemFn = vi.fn().mockImplementation(() => gate.then(() => ({ ok: true })));
    const first = replayAll(db, 't', { sendItem: sendItemFn });
    const second = await replayAll(db, 't', { sendItem: sendItemFn });
    expect(second.sent).toBe(0);
    release();
    const done = await first;
    expect(done.sent).toBe(1);
    expect(sendItemFn).toHaveBeenCalledTimes(1);
  });

  it('upload 记录按 kind 分流到 sendUpload（media/书籍带 opts）', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await enqueue(db, { kind: 'upload', name: 'book.epub', blob: { size: 9 }, opts: { autoBundle: true } });
    await enqueue(db, { kind: 'upload', media: true, name: 'shot.png', blob: { size: 3 } });
    const sendUploadFn = vi.fn().mockResolvedValue({ ok: true });
    await replayAll(db, 't', { sendUpload: sendUploadFn });
    expect(sendUploadFn).toHaveBeenCalledWith('t', { name: 'book.epub', blob: { size: 9 }, kind: 'book', opts: { autoBundle: true } });
    expect(sendUploadFn).toHaveBeenCalledWith('t', { name: 'shot.png', blob: { size: 3 }, kind: 'media', opts: undefined });
    expect((await allRecords(db)).length).toBe(0);
  });

  it('kv 双存（Token 供 sw 共享）：kvSet/kvGet/deleteRecord', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await kvSet(db, 'capture_token', 'ms_cap_T');
    expect(await kvGet(db, 'capture_token')).toBe('ms_cap_T');
    expect(await kvGet(db, 'missing')).toBeNull();
    await enqueue(db, { kind: 'item', item: { text: 'x' } });
    const [rec] = await allRecords(db);
    expect(rec).toBeDefined();
    await deleteRecord(db, rec!.id as number);
    expect((await allRecords(db)).length).toBe(0);
    expect(TOKEN_STORAGE_KEY).toBe('musespiral_capture_token');
  });
});

// ── 发送面（fetch / XHR 注入）────────────────────────────────────

describe('sendItem / pairWithCode（fetch 注入）', () => {
  it('成功路径：JSON + Bearer；失败抛 HTTP 状态', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true, status: 'created' }) });
    const out = await sendItem('ms_cap_T', { text: 'hi' }, fetchImpl as unknown as typeof fetch);
    expect(out.status).toBe('created');
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe('/api/capture/item');
    expect(init.headers.Authorization).toBe('Bearer ms_cap_T');
    const bad = vi.fn().mockResolvedValue({ ok: false, json: async () => ({ error: 'x' }) });
    await expect(sendItem('t', { text: 'x' }, bad as unknown as typeof fetch)).rejects.toThrow('HTTP');
  });

  it('pairWithCode：confirm+code 换 token；401 无 token 抛错', async () => {
    const okFetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true, token: 'ms_cap_OK' }) });
    expect(await pairWithCode('AB12CD', okFetch as unknown as typeof fetch)).toMatchObject({ token: 'ms_cap_OK' });
    const badFetch = vi.fn().mockResolvedValue({ ok: false, json: async () => ({ error: '配对码错误' }) });
    await expect(pairWithCode('ZZZZZZ', badFetch as unknown as typeof fetch)).rejects.toThrow('配对码错误');
  });
});

describe('sendUpload（XHR 工厂注入）', () => {
  class FakeXHR {
    method = ''; url = ''; body: unknown = null;
    headers: Record<string, string> = {};
    status = 0; responseText = '';
    upload: { onprogress: ((ev: { loaded: number; total: number; lengthComputable: boolean }) => void) | null } = { onprogress: null };
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    ontimeout: (() => void) | null = null;
    open(method: string, url: string) { this.method = method; this.url = url; }
    setRequestHeader(key: string, value: string) { this.headers[key] = value; }
    send(body: unknown) { this.body = body; }
  }
  it('书上传：URL 带 confirm/name/auto_bundle；Bearer；进度回调；200 解析 JSON', async () => {
    const instances: FakeXHR[] = [];
    const factory = class extends FakeXHR {
      constructor() { super(); instances.push(this); }
    };
    const onProgress = vi.fn();
    const blob = { size: 9, name: 'b.txt' };
    const p = sendUpload('ms_cap_T', { name: 'b.txt', blob, kind: 'book', opts: { autoBundle: true } }, { onProgress }, factory as unknown as typeof XMLHttpRequest);
    const xhr = instances[0];
    expect(xhr.url).toContain('/api/localbook/upload?');
    expect(xhr.url).toContain('confirm=1');
    expect(xhr.url).toContain('name=b.txt');
    expect(xhr.url).toContain('auto_bundle=1');
    expect(xhr.headers.Authorization).toBe('Bearer ms_cap_T');
    expect(xhr.body).toBe(blob);
    xhr.upload.onprogress?.({ loaded: 5, total: 10, lengthComputable: true });
    xhr.status = 200;
    xhr.responseText = '{"ok":true,"book":{"chapters":3}}';
    xhr.onload?.();
    await expect(p).resolves.toEqual({ ok: true, book: { chapters: 3 } });
    expect(onProgress).toHaveBeenCalledWith(0.5);
  });
  it('媒体上传走 /api/capture/media；非 2xx 拒绝', async () => {
    const instances: FakeXHR[] = [];
    const factory = class extends FakeXHR {
      constructor() { super(); instances.push(this); }
    };
    const p = sendUpload('t', { name: 's.png', blob: { size: 1 }, kind: 'media' }, {}, factory as unknown as typeof XMLHttpRequest);
    expect(instances[0].url).toContain('/api/capture/media?confirm=1&name=s.png');
    instances[0].status = 413;
    instances[0].onload?.();
    await expect(p).rejects.toThrow('HTTP 413');
  });
});

// ── Web Share Target（sw.handleShare：接收文件与文本）────────────────

describe('handleShare（Web Share Target 主入口）', () => {
  const BASE = 'http://192.168.1.4:8767';
  const file = (name: string, bytes: number[] = [1, 2, 3]) =>
    new File([new Uint8Array(bytes)], name);

  it('书文件转原始二进制直传 + 文本落剪藏；303 回 /m?shared=ok', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await kvSet(db, 'capture_token', 'ms_cap_T');
    const fetchImpl = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true }) });
    const form = new FormData();
    form.append('file', file('手机传的书.epub'));
    form.append('file', file('忽略我.png')); // 非书文件：不上传（媒体走页面选择器语义）
    form.append('text', '分享的灵感文本');
    form.append('title', '标题');
    const res = await handleShare({ formData: async () => form }, { idb, fetch: fetchImpl as unknown as typeof fetch, base: BASE });
    expect(res.status).toBe(303);
    expect(res.headers.get('location')).toBe(`${BASE}/m?shared=ok`);
    const calls = fetchImpl.mock.calls as Array<[string, RequestInit]>;
    const upload = calls.find(([u]) => u.startsWith('/api/localbook/upload'))!;
    expect(upload[0]).toContain('confirm=1');
    expect(upload[0]).toContain(encodeURIComponent('手机传的书.epub'));
    const upHeaders = upload[1].headers as Record<string, string>;
    expect(upHeaders.Authorization).toBe('Bearer ms_cap_T');
    expect(upHeaders['Content-Type']).toBe('application/octet-stream');
    expect(upload[1].body).toBeInstanceOf(File);
    const item = calls.find(([u]) => u === '/api/capture/item')!;
    const body = JSON.parse(String(item[1].body));
    expect(body.confirm).toBe(true);
    expect(body.kind).toBe('auto');
    expect(body.text).toContain('分享的灵感文本');
    expect(body.text).toContain('标题');
    expect(body.client).toBe('share_target');
    // 只有一次文件上传（.png 不在书后缀门内）
    expect(calls.filter(([u]) => u.startsWith('/api/localbook/upload'))).toHaveLength(1);
  });

  it('未配对（kv 无 Token）→ 不发任何请求，303 回 /m?shared=fail', async () => {
    const idb = fakeIDB();
    await openOutbox(idb); // 建库但未存 Token
    const fetchImpl = vi.fn();
    const form = new FormData();
    form.append('file', file('a.txt'));
    const res = await handleShare({ formData: async () => form }, { idb, fetch: fetchImpl as unknown as typeof fetch, base: BASE });
    expect(res.status).toBe(303);
    expect(res.headers.get('location')).toBe(`${BASE}/m?shared=fail`);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it('上传失败 → 整体 303 fail（页面按 shared=fail 提示入离线队列语义）', async () => {
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await kvSet(db, 'capture_token', 'ms_cap_T');
    const fetchImpl = vi.fn().mockResolvedValue({ ok: false, json: async () => ({}) });
    const form = new FormData();
    form.append('file', file('a.epub'));
    const res = await handleShare({ formData: async () => form }, { idb, fetch: fetchImpl as unknown as typeof fetch, base: BASE });
    expect(res.headers.get('location')).toBe(`${BASE}/m?shared=fail`);
  });

  it('readToken 直读 kv（无注入环境无 indexedDB → null）', async () => {
    expect(await readToken(null)).toBeNull();
    const idb = fakeIDB();
    const db = await openOutbox(idb);
    await kvSet(db, 'capture_token', 'ms_cap_X');
    expect(await readToken(idb)).toBe('ms_cap_X');
  });
});

describe('Phase 3B：/m DOM ID 对齐、双主题与参数键名', () => {
  const studioDir = resolve(__dirname, '../../../../musespiral/studio');
  const html = readFileSync(resolve(studioDir, 'mobile.html'), 'utf-8');
  const css = readFileSync(resolve(studioDir, 'assets/mobile.css'), 'utf-8');
  const js = readFileSync(resolve(studioDir, 'assets/mobile.js'), 'utf-8');

  it('m-auto-decon ID 与 autoDeconstruct 参数键名全链路一致', () => {
    expect(html).toContain('id="m-auto-decon"');
    expect(js).toContain("$('m-auto-decon')");
    expect(js).not.toContain("$('m-auto-deconstruct')");
    expect(js).toContain('autoDeconstruct');
    expect(uploadUrl('test.txt', { autoBundle: true, autoDeconstruct: true })).toContain('auto_deconstruct=1');
  });

  it('暖纸浅/深双主题变量与 theme-color 媒体查询齐备', () => {
    expect(html).toContain('content="#FAF7F2" media="(prefers-color-scheme: light)"');
    expect(html).toContain('content="#171513" media="(prefers-color-scheme: dark)"');
    expect(css).toContain('--m-bg: #FAF7F2');
    expect(css).toContain('--m-acc: #C84B31');
    expect(css).toContain('@media (prefers-color-scheme: dark)');
    expect(css).toContain('--m-bg: #171513');
    expect(css).toContain('--m-acc: #E06346');
  });

  it('灵感快捕内联反馈节点与状态文案齐备', () => {
    expect(html).toContain('id="m-capture-msg"');
    expect(js).toContain("setCaptureMsg('已存 · 刚入库', true)");
    expect(css).toContain('.m-capture-ok');
    expect(css).toContain('.m-outbox-retry');
  });
});
