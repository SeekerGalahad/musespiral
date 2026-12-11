/**
 * Wave E E-S3 · capture_drawer 的 Vitest 锁（node 环境无 jsdom——同 settings_v2
 * 纪律，用 FakeEl 垫片 + vi.mock('../core/api')）。
 *
 *  ① 纯函数：`normalizeOriginInput`（与服务端 capture_auth.normalize_origin 同
 *     规则：scheme/host 小写、禁 userinfo/path/query/fragment、端口数字）、
 *     `parsePairEntry`（完整配对地址 …/m#pair=码 / 裸 6 位码）、`pairStatusText`；
 *  ② 挂载：mount 后自动 GET /api/capture/config + /api/mobile/recent?limit=10，
 *     渲染令牌掩码（不回显明文）、白名单与未读徽标；
 *  ③ 白名单编辑：非法 Origin 前端即拒；保存 POST {confirm:true, allowed_origins}。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { installFakeDocument, hostEl, type FakeEl } from './settings_v2_test_dom';

const h = vi.hoisted(() => ({
  getJSON: vi.fn(),
  postJSON: vi.fn(),
}));

vi.mock('../../core/api', () => ({
  getJSON: h.getJSON,
  postJSON: h.postJSON,
}));

import {
  mountCaptureDrawer,
  normalizeOriginInput,
  pairStatusText,
  parsePairEntry,
} from '../capture_drawer';

const CONFIG = {
  ok: true,
  token: { configured: true, hint: 'ms_cap_***a9f2', source: 'env' },
  allowed_origins: ['http://127.0.0.1:8788'],
  pair: { active: 1, locked: false },
};
const RECENT = {
  ok: true,
  inbox_unread: 3,
  captures: [
    { id: 'm1', title: '桥段灵感', sub_type: 'spark', read: false },
    { id: 'm2', title: '知乎剪藏', sub_type: 'clip', read: true },
  ],
  books: [],
};

const flush = (): Promise<void> => new Promise((r) => { setTimeout(r, 0); });

beforeEach(() => {
  vi.clearAllMocks();
  h.getJSON.mockImplementation((path: string) => Promise.resolve(
    path.startsWith('/api/capture/config') ? CONFIG
      : path.startsWith('/api/mobile/recent') ? RECENT
        : Promise.reject(new Error(`未预期的 GET ${path}`)),
  ));
  h.postJSON.mockResolvedValue({ ok: true });
});

describe('normalizeOriginInput（服务端同规则镜像）', () => {
  it('合法：补全小写与默认端口省略', () => {
    expect(normalizeOriginInput('HTTP://Ext.Example/')).toBe('http://ext.example');
    expect(normalizeOriginInput('https://site.io:8443')).toBe('https://site.io:8443');
  });
  it('非法：无 scheme / path / userinfo / 坏端口 / 空', () => {
    expect(normalizeOriginInput('ext.example')).toBeNull();
    expect(normalizeOriginInput('http://a.b/x')).toBeNull();
    expect(normalizeOriginInput('http://u@a.b')).toBeNull();
    expect(normalizeOriginInput('http://a.b:xx')).toBeNull();
    expect(normalizeOriginInput('')).toBeNull();
  });
});

describe('parsePairEntry', () => {
  it('完整配对地址 → {url, 大写码}', () => {
    const out = parsePairEntry('http://192.168.1.4:8767/m#pair=ab12cd');
    expect(out).toEqual({ url: 'http://192.168.1.4:8767/m', code: 'AB12CD' });
  });
  it('裸 6 位码 → 空地址；其余形态 → null', () => {
    expect(parsePairEntry('ab12cd')).toEqual({ url: '', code: 'AB12CD' });
    expect(parsePairEntry('http://h:1/m')).toBeNull(); // 缺 #pair=
    expect(parsePairEntry('http://h:1/other#pair=ab12cd')).toBeNull(); // 非 /m 页
    expect(parsePairEntry('http://h:1/m#pair=short')).toBeNull();
    expect(parsePairEntry('')).toBeNull();
  });
});

describe('pairStatusText', () => {
  it('锁窗/存活/无码三态', () => {
    expect(pairStatusText({ active: 0, locked: true })).toContain('锁定');
    expect(pairStatusText({ active: 2 })).toContain('2 个配对码存活');
    expect(pairStatusText(undefined)).toContain('无存活配对码');
  });
});

describe('mountCaptureDrawer（FakeEl + mock api）', () => {
  it('挂载即拉 config+recent，渲染令牌掩码与未读徽标', async () => {
    installFakeDocument();
    const host = hostEl('drawer-host');
    const handle = mountCaptureDrawer(host as unknown as HTMLElement);
    await handle.refresh();
    expect(h.getJSON).toHaveBeenCalledWith('/api/capture/config');
    expect(h.getJSON).toHaveBeenCalledWith('/api/mobile/recent?limit=10');
    const status = handle.root.querySelectorAll('.mcap-status')[0] as unknown as FakeEl;
    expect(status.textContent).toContain('ms_cap_***a9f2');
    // FakeEl.textContent 不拼接子节点：配对表状态在追加的 .mcap-sub span 里
    const pairSub = status.querySelectorAll('.mcap-sub')[0] as unknown as FakeEl;
    expect(pairSub.textContent).toContain('1 个配对码存活');
    const badge = handle.root.querySelectorAll('.mcap-badge')[0] as unknown as FakeEl;
    expect(badge.hidden).toBe(false);
    expect(badge.textContent).toContain('3');
    // 白名单渲染一条既有 Origin
    const items = Array.from(handle.root.querySelectorAll('.mcap-list')[0].children) as unknown as FakeEl[];
    expect(items.some((li) => li.textContent.includes('http://127.0.0.1:8788'))).toBe(true);
    handle.destroy();
  });

  it('坏 Origin 前端即拒；合法 Origin 入列并随保存 POST confirm 白名单', async () => {
    installFakeDocument();
    const host = hostEl('drawer-host');
    const handle = mountCaptureDrawer(host as unknown as HTMLElement);
    await handle.refresh();
    const inputs = handle.root.querySelectorAll('.mcap-input');
    const corsInput = inputs[1] as unknown as FakeEl & { value: string };
    const buttons = Array.from(handle.root.querySelectorAll('.mcap-btn')) as unknown as FakeEl[];
    const addBtn = buttons.find((b) => b.textContent === '加入');
    const saveBtn = handle.root.querySelectorAll('.mcap-btn-primary')[0] as unknown as FakeEl;

    corsInput.value = 'not-an-origin';
    addBtn?.click();
    expect(h.postJSON).not.toHaveBeenCalled();

    corsInput.value = 'HTTP://Ext.Example/';
    addBtn?.click();
    saveBtn?.click();
    await flush();
    expect(h.postJSON).toHaveBeenCalledWith('/api/capture/config', {
      confirm: true,
      allowed_origins: ['http://127.0.0.1:8788', 'http://ext.example'],
    });
    handle.destroy();
  });

  it('粘贴配对地址 → 大字号配对码与链接；非法入口报错', async () => {
    installFakeDocument();
    const host = hostEl('drawer-host');
    const handle = mountCaptureDrawer(host as unknown as HTMLElement);
    await handle.refresh();
    const inputs = handle.root.querySelectorAll('.mcap-input');
    const pairInput = inputs[0] as unknown as FakeEl & { value: string };
    const buttons = Array.from(handle.root.querySelectorAll('.mcap-btn')) as unknown as FakeEl[];
    const go = buttons.find((b) => b.textContent === '解析');

    pairInput.value = 'http://192.168.1.4:8767/m#pair=ab12cd';
    go?.click();
    const code = handle.root.querySelectorAll('.mcap-code')[0] as unknown as FakeEl;
    expect(code.textContent).toBe('AB12CD');
    const link = handle.root.querySelectorAll('.mcap-link')[0] as unknown as FakeEl;
    expect(link.getAttribute('href')).toBe('http://192.168.1.4:8767/m');

    pairInput.value = '垃圾输入';
    go?.click();
    const err = handle.root.querySelectorAll('.mcap-err')[0] as unknown as FakeEl;
    expect(err.hidden).toBe(false);
    handle.destroy();
  });

  it('config 读取失败 → 状态行转错误文案（不抛、不白屏）', async () => {
    h.getJSON.mockRejectedValueOnce(new Error('server down'));
    installFakeDocument();
    const host = hostEl('drawer-host');
    const handle = mountCaptureDrawer(host as unknown as HTMLElement);
    await handle.refresh().catch(() => undefined);
    await flush();
    const status = handle.root.querySelectorAll('.mcap-status')[0] as unknown as FakeEl;
    expect(status.textContent).toContain('server down');
    handle.destroy();
  });
});
