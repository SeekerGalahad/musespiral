/**
 * Studio 2.0 Phase 1 · S3 外壳 Vitest 锁（正典 §6.1 S3 验收 ①）。
 *
 * 锁死：六分区左栏与切换、经典 `.set-grid` 只隐藏不销毁、`ms:set2:` 分区记忆、
 * 快速连点时的过期响应丢弃（ticket 守卫）、分区装载失败的可读降级、以及
 * `settings_v2.css` 的宽幅画布与零折行规则（验收 ③ 的样式面，读源文件断言）。
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { mountSettingsV2 } from '../settings_v2';
import { SECTION_STORAGE_KEY } from '../settings_v2_contract';
import { hostEl, installFakeDocument, memoryStorage, type FakeEl } from './settings_v2_test_dom';
import { flush } from './settings_v2_fixture';

afterEach(() => {
  vi.restoreAllMocks();
});

const panel = () => ({ destroy: vi.fn() });

describe('settings_v2：六分区切换与懒 chunk 契约', () => {
  it('默认装 AI 分区；逐个切到其余五分区各调对应 loader 一次', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const grid = hostEl('set-grid', 'set-grid');
    scene.append(grid);
    const aiMount = vi.fn(panel);
    const secMount = vi.fn(panel);
    const loadAi = vi.fn(async () => ({ mountSettingsAiSection: aiMount }));
    const loadSections = vi.fn(async () => ({ mountSettingsSection: secMount }));
    const storage = memoryStorage();

    const handle = mountSettingsV2(scene as unknown as HTMLElement, { loadAi, loadSections, storage });
    await flush();
    expect(handle.section()).toBe('ai');
    expect(aiMount).toHaveBeenCalledTimes(1);
    // 经典网格只隐藏不销毁（双轨回滚零风险）
    expect(grid.hasClass('ms-set2-hidden')).toBe(true);

    for (const id of ['style', 'knowledge', 'publish', 'maintain', 'appearance'] as const) {
      await handle.show(id);
      await flush();
      expect(handle.section()).toBe(id);
    }
    expect(secMount).toHaveBeenCalledTimes(5);
    expect(storage.dump()[SECTION_STORAGE_KEY]).toBe('appearance');

    const navs = Array.from(handle.root.querySelectorAll('[data-ms-set2-nav]')) as unknown as FakeEl[];
    expect(navs.map((b) => b.getAttribute('data-ms-set2-nav'))).toEqual([
      'ai', 'style', 'knowledge', 'publish', 'maintain', 'appearance',
    ]);
    expect(navs.filter((b) => b.getAttribute('aria-selected') === 'true')
      .map((b) => b.getAttribute('data-ms-set2-nav'))).toEqual(['appearance']);

    handle.destroy();
    expect(grid.hasClass('ms-set2-hidden')).toBe(false);
    expect(handle.root.isConnected).toBe(false);
  });

  it('记忆分区被恢复（刷新后落回上次位置）', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const storage = memoryStorage();
    storage.setItem(SECTION_STORAGE_KEY, 'knowledge');
    const secMount = vi.fn(panel);
    const handle = mountSettingsV2(scene as unknown as HTMLElement, {
      loadAi: vi.fn(async () => ({ mountSettingsAiSection: vi.fn(panel) })),
      loadSections: vi.fn(async () => ({ mountSettingsSection: secMount })),
      storage,
    });
    await flush();
    expect(handle.section()).toBe('knowledge');
    expect(secMount).toHaveBeenCalledWith('knowledge', expect.anything(), expect.anything());
    handle.destroy();
  });

  it('快速连点：先发的装载晚到也不覆盖新分区（ticket 守卫）', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    let releaseAi!: (m: unknown) => void;
    const slowAi = new Promise((resolve) => { releaseAi = resolve; });
    const secMount = vi.fn(panel);
    const aiMount = vi.fn(panel);
    const handle = mountSettingsV2(scene as unknown as HTMLElement, {
      loadAi: () => slowAi as Promise<{ mountSettingsAiSection: (h: HTMLElement, c: unknown) => { destroy(): void } }>,
      loadSections: vi.fn(async () => ({ mountSettingsSection: secMount })),
      storage: memoryStorage(),
    });
    await handle.show('style');
    await flush();
    releaseAi({ mountSettingsAiSection: aiMount });
    await flush();
    expect(handle.section()).toBe('style');
    expect(secMount).toHaveBeenCalledTimes(1);
    expect(aiMount).not.toHaveBeenCalled();
    handle.destroy();
  });

  it('同一宿主二次挂载 = 刷新当前分区，不重复建根', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const handle = mountSettingsV2(scene as unknown as HTMLElement, {
      loadAi: vi.fn(async () => ({ mountSettingsAiSection: vi.fn(panel) })),
      loadSections: vi.fn(async () => ({ mountSettingsSection: vi.fn(panel) })),
      storage: memoryStorage(),
    });
    await flush();
    const again = mountSettingsV2(scene as unknown as HTMLElement);
    expect(again).toBe(handle as never);
    expect(scene.querySelectorAll('.ms-set2').length).toBe(1);
    handle.destroy();
  });

  it('分区装载失败只显示可读错误，不炸外壳', async () => {
    installFakeDocument();
    const scene = hostEl('view-settings');
    const handle = mountSettingsV2(scene as unknown as HTMLElement, {
      loadAi: async () => { throw new Error('chunk 404'); },
      loadSections: vi.fn(),
      storage: memoryStorage(),
    });
    await flush();
    expect(handle.root.querySelector('.ms-set2-error')?.textContent).toContain('chunk 404');
    handle.destroy();
  });
});

describe('settings_v2.css：宽幅画布与零折行（验收 ③ 的样式面）', () => {
  const css = (): string => readFileSync(resolve(__dirname, '../settings_v2.css'), 'utf-8');

  it('画布单栏 max-width: 860px（宽幅），不是经典双列网格', () => {
    const src = css();
    expect(src).toMatch(/\.ms-set2-panel\s*\{[^}]*max-width:\s*860px/);
    expect(src).not.toMatch(/\.ms-set2-panel\s*\{[^}]*grid-template-columns/);
  });

  it('表格单元格强制 white-space: nowrap（URL / KB 路径零断词折行）', () => {
    const rule = css().match(/\.ms-set2-table th,[^{]*\.ms-set2-table td\s*\{([^}]*)\}/)?.[1] ?? '';
    expect(rule).toContain('white-space: nowrap');
    expect(css()).toMatch(/\.ms-set2-url\s*\{[^}]*white-space:\s*nowrap/);
  });

  it('每条声明块的选择器都落在 .ms-set2 命名空间（不污染经典 set-* 空间）', () => {
    const src = css().replace(/\/\*[\s\S]*?\*\//g, ''); // 去注释
    const preludes = [...src.matchAll(/(?:^|\})\s*([^{}@]+)\{/g)].map((m) => m[1].trim());
    const foreign = preludes.filter(
      (sel) => sel && !sel.split(',').every((one) => one.trim().startsWith('.ms-set2')),
    );
    expect(foreign).toEqual([]);
  });
});
