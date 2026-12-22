/**
 * `#home` 通用「今日简报」卡片单测（纯 Node 环境，零 jsdom 依赖）：
 * 覆盖默认骨架起稿、AI 成稿开关、多源切换、空态引导、以及 D-05 / D-06 根因修复回归。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mountHomeRadarCard } from '../home_radar_card';

function makeItems(n: number) {
  return Array.from({ length: n }, (_, i) => ({
    material_id: `radar-${i + 1}`,
    tier: i === 0 ? 'synthesis' : 'digest',
    title: `简报信号 ${i + 1}`,
    category: 'AI',
    uri: `radar://2026-12-21/${i + 1}`,
    already_imported: false,
  }));
}

interface MockHost {
  innerHTML: string;
  dataset: Record<string, string>;
  dnaValue: string;
  aiChecked: boolean;
  listeners: Record<string, Array<(ev: unknown) => unknown>>;
  addEventListener: (type: string, fn: (ev: unknown) => unknown) => void;
  querySelector: (sel: string) => unknown;
  querySelectorAll: (sel: string) => unknown[];
  dispatchChange: (checked: boolean) => void;
  dispatchClick: (target: Record<string, unknown>) => Promise<void>;
}

function createMockHost(): MockHost {
  const listeners: Record<string, Array<(ev: unknown) => unknown>> = {};
  const host: MockHost = {
    innerHTML: '',
    dataset: {},
    dnaValue: 'dna-1',
    aiChecked: false,
    listeners,
    addEventListener(type, fn) {
      (listeners[type] ??= []).push(fn);
    },
    querySelector(sel: string) {
      if (sel === '[data-radar-dna]') return { value: host.dnaValue };
      if (sel === '[data-radar-use-ai]') return { checked: host.aiChecked };
      return null;
    },
    querySelectorAll() {
      return [];
    },
    dispatchChange(checked: boolean) {
      host.aiChecked = checked;
      const target = {
        checked,
        matches: (s: string) => s === '[data-radar-use-ai]',
      };
      for (const fn of listeners.change ?? []) fn({ target });
    },
    async dispatchClick(target: Record<string, unknown>) {
      for (const fn of listeners.click ?? []) {
        await fn({ target });
      }
    },
  };
  return host;
}

describe('mountHomeRadarCard 通用今日简报与 P2 修复', () => {
  const originalFetch = globalThis.fetch;
  const originalWindow = (globalThis as { window?: unknown }).window;
  let toastMock: ReturnType<typeof vi.fn>;
  let mockLocation: { hash: string };

  beforeEach(() => {
    toastMock = vi.fn();
    mockLocation = { hash: '#home' };
    (globalThis as unknown as { toast?: unknown }).toast = toastMock;
    (globalThis as unknown as { window?: unknown }).window = { location: mockLocation };
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    (globalThis as unknown as { window?: unknown }).window = originalWindow;
    delete (globalThis as unknown as { toast?: unknown }).toast;
    vi.restoreAllMocks();
  });

  it('未配置简报源时展示优雅空态引导卡，直达 #sources?add=digest_dir', async () => {
    globalThis.fetch = vi.fn(async (url: string) => {
      if (url.startsWith('/api/radar/preview')) {
        return new Response(JSON.stringify({ ok: true, available: false, reason: '未配置简报目录' }), { status: 200 });
      }
      if (url === '/api/style-dna') {
        return new Response(JSON.stringify({ items: [], default_id: '' }), { status: 200 });
      }
      if (url.startsWith('/api/radar/dates')) {
        return new Response(JSON.stringify({ ok: true, dates: [], sources: [] }), { status: 200 });
      }
      return new Response('{}', { status: 404 });
    }) as unknown as typeof fetch;

    const host = createMockHost();
    await mountHomeRadarCard(host as unknown as HTMLElement);

    expect(host.innerHTML).toContain('data-brief-empty-guide');
    expect(host.innerHTML).toContain('data-brief-setup');
    expect(host.innerHTML).toContain('#sources?add=digest_dir');
  });

  it('默认不勾选 AI 成稿时渲染通用标题，发送 use_ai: false 并跳转后保持单飞锁（D-05）', async () => {
    const draftPayloads: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/radar/preview')) {
        return new Response(JSON.stringify({
          ok: true,
          available: true,
          date: '2026-12-21',
          source_id: 'obs-daily',
          source_label: 'Obsidian 日报',
          already_imported: 0,
          would_import: 2,
          items: makeItems(2),
        }), { status: 200 });
      }
      if (url === '/api/style-dna') {
        return new Response(JSON.stringify({
          items: [{ id: 'dna-1', name: '犀利评论' }],
          default_id: 'dna-1',
        }), { status: 200 });
      }
      if (url.startsWith('/api/radar/dates')) {
        return new Response(JSON.stringify({ ok: true, dates: [], sources: [] }), { status: 200 });
      }
      if (url === '/api/radar/draft') {
        draftPayloads.push(JSON.parse(String(init?.body || '{}')));
        return new Response(JSON.stringify({
          ok: true,
          used_ai: false,
          title: '测试骨架',
          article_path: 'articles/draft-1.md',
        }), { status: 200 });
      }
      return new Response('{}', { status: 404 });
    }) as unknown as typeof fetch;

    const host = createMockHost();
    await mountHomeRadarCard(host as unknown as HTMLElement);

    expect(host.innerHTML).toContain('今日简报 · Obsidian 日报');
    expect(host.innerHTML).toContain('data-radar-use-ai');
    expect(host.innerHTML).not.toContain('data-radar-use-ai checked');

    const draftBtn = {
      disabled: false,
      textContent: '一键起稿',
      getAttribute: (k: string) => (k === 'data-radar-draft-uri' ? 'radar://2026-12-21/1' : null),
      closest: (s: string) => (s === '[data-radar-draft-uri]' ? draftBtn : null),
    };
    await host.dispatchClick(draftBtn);
    // D-05：跳转已触发后立即二次点击应仍被单飞锁拦截，不会发出第 2 次 POST
    await host.dispatchClick(draftBtn);

    expect(draftPayloads).toHaveLength(1);
    expect(draftPayloads[0].use_ai).toBe(false);
    expect(draftPayloads[0].source_id).toBe('obs-daily');
    expect(draftPayloads[0].style_dna_id).toBe('dna-1');
    expect(toastMock).toHaveBeenCalledWith('已生成骨架草稿：测试骨架', 'ok');
    expect(mockLocation.hash).toBe('#article?path=articles%2Fdraft-1.md&tab=edit');
  });

  it('勾选 AI 成稿后在展开列表重渲染时保持勾选，并发送 use_ai: true', async () => {
    const draftPayloads: Array<Record<string, unknown>> = [];
    globalThis.fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/radar/preview')) {
        return new Response(JSON.stringify({
          ok: true,
          available: true,
          date: '2026-12-21',
          already_imported: 0,
          would_import: 8,
          items: makeItems(8),
        }), { status: 200 });
      }
      if (url === '/api/style-dna') {
        return new Response(JSON.stringify({ items: [], default_id: '' }), { status: 200 });
      }
      if (url.startsWith('/api/radar/dates')) {
        return new Response(JSON.stringify({ ok: true, dates: [], sources: [] }), { status: 200 });
      }
      if (url === '/api/radar/draft') {
        draftPayloads.push(JSON.parse(String(init?.body || '{}')));
        return new Response(JSON.stringify({
          ok: true,
          used_ai: true,
          title: 'AI 正文稿',
          article_path: 'articles/ai-1.md',
        }), { status: 200 });
      }
      return new Response('{}', { status: 404 });
    }) as unknown as typeof fetch;

    const host = createMockHost();
    host.dnaValue = '';
    await mountHomeRadarCard(host as unknown as HTMLElement);

    host.dispatchChange(true);
    const toggleBtn = {
      closest: (s: string) => (s === '[data-radar-toggle]' ? toggleBtn : null),
    };
    await host.dispatchClick(toggleBtn);
    expect(host.innerHTML).toContain('data-radar-use-ai checked');
    expect(host.innerHTML).toContain('简报信号 8');

    const draftBtn = {
      disabled: false,
      textContent: '一键起稿',
      getAttribute: (k: string) => (k === 'data-radar-draft-uri' ? 'radar://2026-12-21/8' : null),
      closest: (s: string) => (s === '[data-radar-draft-uri]' ? draftBtn : null),
    };
    await host.dispatchClick(draftBtn);

    expect(draftPayloads).toHaveLength(1);
    expect(draftPayloads[0].use_ai).toBe(true);
    expect(toastMock).toHaveBeenCalledWith('已生成AI 草稿：AI 正文稿', 'ok');
  });

  it('切换日期请求在途期间保持 pendingDate 不闪回旧日期（D-06）且带 AbortController 防竞态', async () => {
    const previewUrls: string[] = [];
    let firstSwitchSignal: AbortSignal | undefined;
    let resolveFirstSwitch!: (r: Response) => void;

    globalThis.fetch = vi.fn((url: string, init?: RequestInit) => {
      if (url.startsWith('/api/radar/dates')) {
        return Promise.resolve(new Response(JSON.stringify({
          ok: true,
          available: true,
          dates: [
            { date: '2026-12-21', source_file: '2026-12-21.md' },
            { date: '2026-12-20', source_file: '2026-12-20.md' },
            { date: '2026-12-19', source_file: '2026-12-19.md' },
          ],
          sources: [
            { id: 'radar-main', label: '资讯雷达', active: true },
            { id: 'obs-daily', label: 'Obsidian 日报', active: false },
          ],
        }), { status: 200 }));
      }
      if (url.startsWith('/api/radar/preview')) {
        previewUrls.push(url);
        if (url.includes('source_id=obs-daily')) {
          return Promise.resolve(new Response(JSON.stringify({
            ok: true,
            available: true,
            date: '2026-12-21',
            source_id: 'obs-daily',
            source_label: 'Obsidian 日报',
            already_imported: 0,
            would_import: 1,
            items: [{ ...makeItems(1)[0], title: 'Obsidian 专属条目' }],
          }), { status: 200 }));
        }
        if (url.includes('date=2026-12-20')) {
          firstSwitchSignal = init?.signal ?? undefined;
          return new Promise<Response>((resolve) => {
            resolveFirstSwitch = resolve;
          });
        }
        if (url.includes('date=2026-12-19')) {
          return Promise.resolve(new Response(JSON.stringify({
            ok: true,
            available: true,
            date: '2026-12-19',
            already_imported: 1,
            would_import: 0,
            items: [{ ...makeItems(1)[0], title: '12-19 历史信号', already_imported: true }],
          }), { status: 200 }));
        }
        return Promise.resolve(new Response(JSON.stringify({
          ok: true,
          available: true,
          date: '2026-12-21',
          source_id: 'radar-main',
          source_label: '资讯雷达',
          already_imported: 0,
          would_import: 2,
          items: makeItems(2),
        }), { status: 200 }));
      }
      if (url === '/api/style-dna') {
        return Promise.resolve(new Response(JSON.stringify({ items: [], default_id: '' }), { status: 200 }));
      }
      return Promise.resolve(new Response('{}', { status: 404 }));
    }) as unknown as typeof fetch;

    const host = createMockHost();
    await mountHomeRadarCard(host as unknown as HTMLElement);
    expect(host.innerHTML).toContain('data-radar-date');
    expect(host.innerHTML).toContain('data-brief-source');

    // D-06：切换到 2026-12-20 在途期间，option 2026-12-20 应立即保持 selected，不闪回 2026-12-21
    const changeListeners = host.listeners.change ?? [];
    const p1 = Promise.all(changeListeners.map((fn) => fn({
      target: { value: '2026-12-20', matches: (s: string) => s === '[data-radar-date]' },
    })));
    expect(host.innerHTML).toContain('<option value="2026-12-20" selected>');

    // 连续切换到 2026-12-19，第一次读请求应被 abort
    const p2 = Promise.all(changeListeners.map((fn) => fn({
      target: { value: '2026-12-19', matches: (s: string) => s === '[data-radar-date]' },
    })));
    expect(firstSwitchSignal?.aborted).toBe(true);
    resolveFirstSwitch(new Response('{}', { status: 200 }));
    await Promise.all([p1, p2]);

    expect(previewUrls.some((u) => u.includes('date=2026-12-19'))).toBe(true);
    expect(host.innerHTML).toContain('12-19 历史信号');

    // 切换到第二个简报源 obs-daily
    await Promise.all(changeListeners.map((fn) => fn({
      target: { value: 'obs-daily', matches: (s: string) => s === '[data-brief-source]' },
    })));
    expect(host.innerHTML).toContain('Obsidian 专属条目');
  });

  it('AI 起稿在途期间触发卡片级单飞锁，阻止重复 POST 并展示耗时提示', async () => {
    let draftCalls = 0;
    let resolveDraft!: (r: Response) => void;
    globalThis.fetch = vi.fn((url: string) => {
      if (url.startsWith('/api/radar/dates')) {
        return Promise.resolve(new Response(JSON.stringify({ ok: true, dates: [], sources: [] }), { status: 200 }));
      }
      if (url.startsWith('/api/radar/preview')) {
        return Promise.resolve(new Response(JSON.stringify({
          ok: true,
          available: true,
          date: '2026-12-21',
          already_imported: 0,
          would_import: 2,
          items: makeItems(2),
        }), { status: 200 }));
      }
      if (url === '/api/style-dna') {
        return Promise.resolve(new Response(JSON.stringify({ items: [], default_id: '' }), { status: 200 }));
      }
      if (url === '/api/radar/draft') {
        draftCalls += 1;
        return new Promise<Response>((resolve) => {
          resolveDraft = resolve;
        });
      }
      return Promise.resolve(new Response('{}', { status: 404 }));
    }) as unknown as typeof fetch;

    const host = createMockHost();
    await mountHomeRadarCard(host as unknown as HTMLElement);
    host.dispatchChange(true);

    const draftBtn1 = {
      disabled: false,
      textContent: '一键起稿',
      getAttribute: (k: string) => (k === 'data-radar-draft-uri' ? 'radar://2026-12-21/1' : null),
      closest: (s: string) => (s === '[data-radar-draft-uri]' ? draftBtn1 : null),
    };
    const draftBtn2 = {
      disabled: false,
      textContent: '一键起稿',
      getAttribute: (k: string) => (k === 'data-radar-draft-uri' ? 'radar://2026-12-21/2' : null),
      closest: (s: string) => (s === '[data-radar-draft-uri]' ? draftBtn2 : null),
    };

    const firstClick = host.dispatchClick(draftBtn1);
    expect(host.innerHTML).toContain('AI 起稿中（已耗时 0s），请勿重复点击');
    await host.dispatchClick(draftBtn2);
    expect(draftCalls).toBe(1);

    resolveDraft(new Response(JSON.stringify({
      ok: true,
      used_ai: true,
      title: '单飞成稿',
      article_path: 'drafts/single-flight.md',
    }), { status: 200 }));
    await firstClick;
    expect(draftCalls).toBe(1);
  });
});
