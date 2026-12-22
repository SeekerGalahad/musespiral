/**
 * Studio 2.0 Phase 1 · S3 分区 2–6 Vitest 锁（正典 §6.1 S3 验收 ③⑤）。
 *
 * 锁死：分区 2「文风蒸馏」/分区 5「Git 灾备」宿主无损承接与释放、KB 宽幅零折行表、
 * MCP 配置卡片、发布三态灯、三态主题、Prompt 双栏覆盖切换。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { mountSettingsSection } from '../settings_v2_sections';
import { FakeEl, hostEl, installFakeDocument } from './settings_v2_test_dom';
import { fullText, flush, makeCtx } from './settings_v2_fixture';

afterEach(() => {
  vi.restoreAllMocks();
  delete (globalThis as unknown as { localStorage?: unknown }).localStorage;
});

describe('settings_v2_sections：风格/知识库/发布/维护/外观', () => {
  it('风格分区承接「文风蒸馏」宿主并挂载面板', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const mountVoice = vi.fn(() => ({ destroy: vi.fn() }));
    ctx.loaders.voiceDistill = vi.fn(async () => ({ mountVoiceDistill: mountVoice }));
    const handle = mountSettingsSection('style', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    expect(ctx.adoptLegacy).toHaveBeenCalledWith('voice-distill-host');
    expect(mountVoice).toHaveBeenCalledTimes(1);
    expect(fullText(host)).not.toContain('Wave D-1');
    expect(host.querySelector('.ms-set2-compare')?.querySelectorAll('.ms-set2-compare-col').length).toBe(2);
    handle.destroy();
  });

  it('切换分区时经典宿主 release（原样放回），旧面板 destroy', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const destroy = vi.fn();
    const release = vi.fn();
    const node = hostEl('voice-distill-host');
    ctx.adoptLegacy = vi.fn(() => ({ node, release }));
    ctx.loaders.voiceDistill = vi.fn(async () => ({
      mountVoiceDistill: () => {
        node.append(new FakeEl('div'));
        return { destroy };
      },
    }));
    const handle = mountSettingsSection('style', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    await handle.refresh();
    expect(release).toHaveBeenCalled();
    expect(destroy).toHaveBeenCalled();
    handle.destroy();
  });

  it('维护分区承接「Git 灾备」宿主并挂载徽标', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const mountBackup = vi.fn(() => ({ destroy: vi.fn() }));
    ctx.loaders.backupBadge = vi.fn(async () => ({ mountBackupBadge: mountBackup }));
    const handle = mountSettingsSection('maintain', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    expect(ctx.adoptLegacy).toHaveBeenCalledWith('backup-host');
    expect(mountBackup).toHaveBeenCalledTimes(1);
    expect(fullText(host)).not.toContain('Wave D-1');
    handle.destroy();
  });

  it('知识库分区宽幅表四列零折行 + MCP 配置卡片', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const handle = mountSettingsSection('knowledge', host as unknown as HTMLElement, ctx as never);
    await flush();
    const cells = host.querySelector('.ms-set2-kb')?.querySelectorAll('th') ?? [];
    expect(cells.map((c) => c.textContent)).toEqual(['key', '标签', '根内相对路径', '状态']);
    expect(cells.every((c) => c.hasClass('nowrap'))).toBe(true);
    expect(host.querySelector('.ms-set2-code')?.textContent).toBe('musespiral mcp serve --read-only');
    handle.destroy();
  });

  it('知识库分区按需装载 Wave E 移动配对抽屉（设置入口接线）', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const mountCapture = vi.fn(() => ({ destroy: vi.fn() }));
    ctx.loaders.lanDropDrawer = vi.fn(async () => ({ mountCaptureDrawer: mountCapture }));
    const handle = mountSettingsSection('knowledge', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    // 抽屉在已交付 UI 中可达：分区 3 打开即经 ctx.loaders.lanDropDrawer 挂载一次
    expect(ctx.loaders.lanDropDrawer).toHaveBeenCalledTimes(1);
    expect(mountCapture).toHaveBeenCalledTimes(1);
    expect(fullText(host)).toContain('移动端传书与碎片捕获');
    // 装载失败不拖垮分区：loader 拒绝 → toast 错误，其余分区内容照常渲染
    ctx.loaders.lanDropDrawer = vi.fn(async () => { throw new Error('chunk 装载失败'); });
    await handle.refresh();
    await flush();
    await flush();
    expect(ctx.toast).toHaveBeenCalledWith(expect.stringContaining('捕获抽屉装载失败'), 'err');
    expect(host.querySelector('.ms-set2-kb')).toBeTruthy();
    handle.destroy();
  });

  it('知识库分区切换/销毁时移动配对抽屉 destroy（不留孤儿节点）', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const destroy = vi.fn();
    ctx.loaders.lanDropDrawer = vi.fn(async () => ({
      mountCaptureDrawer: () => ({ destroy }),
    }));
    const handle = mountSettingsSection('knowledge', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    expect(destroy).not.toHaveBeenCalled();
    handle.destroy();
    expect(destroy).toHaveBeenCalledTimes(1);
  });

  it('发布分区渲染三态灯（凭证/四平台/图床/磁盘 = 7 行）', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    ctx.api.getJSON = vi.fn(async (path: string) => {
      if (path === '/api/health') {
        return {
          credentials: { configured: true, accounts: 1 },
          imagehost: { default: 'local' },
          cookies: { xhs: true },
          disk_free_gb: 42,
        };
      }
      return {};
    }) as never;
    const host = hostEl('sec');
    const handle = mountSettingsSection('publish', host as unknown as HTMLElement, ctx as never);
    await flush();
    await flush();
    expect(host.querySelectorAll('tr').length).toBe(8); // 表头 + 7 灯
    expect(host.querySelectorAll('.ms-set2-status').length).toBe(7);
    expect(fullText(host)).toContain('小红书登录态');
    handle.destroy();
  });

  it('外观分区三态主题写 musespiral-theme 并切 data-theme', async () => {
    const doc = installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const store: Record<string, string> = {};
    (globalThis as unknown as { localStorage: unknown }).localStorage = {
      getItem: (k: string) => store[k] ?? null,
      setItem: (k: string, v: string) => { store[k] = v; },
    };
    const handle = mountSettingsSection('appearance', host as unknown as HTMLElement, ctx as never);
    await flush();
    const chips = host.querySelectorAll('[data-ms-set2-theme]');
    expect(chips.map((c) => c.getAttribute('data-ms-set2-theme'))).toEqual(['light', 'dark', 'auto']);
    chips[1].click();
    expect(store['musespiral-theme']).toBe('dark');
    expect(doc.documentElement.getAttribute('data-theme')).toBe('dark');
    chips[2].click();
    expect(doc.documentElement.getAttribute('data-theme')).toBeNull();
    expect(host.querySelectorAll('kbd').length).toBeGreaterThanOrEqual(7);
    handle.destroy();
  });

  it('风格分区 Prompt 双栏切换任务时展示对应覆盖内容', async () => {
    installFakeDocument();
    const ctx = makeCtx();
    const host = hostEl('sec');
    const handle = mountSettingsSection('style', host as unknown as HTMLElement, ctx as never);
    await flush();
    const sel = host.querySelector('[data-ms-set2-prompt-task]') as FakeEl;
    expect(sel).toBeTruthy();
    const areaOf = (): FakeEl =>
      (host.querySelector('.ms-set2-compare') as FakeEl).querySelectorAll('textarea')[0] as FakeEl;
    expect(areaOf().value).toBe('我的 compose 覆盖');
    sel.value = 'digest';
    for (const fn of sel.listeners.change ?? []) fn();
    expect(areaOf().value).toBe('');
    expect(fullText(host)).toContain('内置缺省生效');
    handle.destroy();
  });
});

