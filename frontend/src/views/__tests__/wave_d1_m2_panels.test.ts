import { afterEach, describe, expect, it, vi } from 'vitest';

const apiMocks = vi.hoisted(() => ({
  getJSON: vi.fn(),
  postJSON: vi.fn(),
  waitForJob: vi.fn(),
}));

vi.mock('../../core/api', () => apiMocks);

import {
  emptyAttributionText,
  formatDimensionRows,
  mountAttributionPanel,
  suggestionTrayInput,
} from '../attribution_panel';
import { backupMetaText, backupStatusText, mountBackupBadge } from '../backup_badge';

class FakeEl {
  tagName: string;
  className = '';
  textContent = '';
  type = '';
  hidden = false;
  disabled = false;
  isConnected = true;
  children: FakeEl[] = [];
  listeners: Record<string, Array<() => void>> = {};
  constructor(tag: string) { this.tagName = tag.toUpperCase(); }
  append(...nodes: FakeEl[]): void { this.children.push(...nodes); }
  replaceChildren(...nodes: FakeEl[]): void { this.children = [...nodes]; }
  addEventListener(ev: string, fn: () => void): void { (this.listeners[ev] ??= []).push(fn); }
  click(): void { for (const fn of this.listeners.click ?? []) fn(); }
  all(): FakeEl[] { return [this, ...this.children.flatMap((c) => c.all())]; }
  fullText(): string { return this.all().map((e) => e.textContent).join(' '); }
}

const setupFakeDom = (): FakeEl => {
  vi.stubGlobal('document', { createElement: (tag: string) => new FakeEl(tag) });
  return new FakeEl('div');
};

const flush = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('D1-M2 面板纯函数', () => {
  it('样本不足时给出原因', () => {
    expect(emptyAttributionText({ sufficient: false, reason: '还不够', sample_count: 1 })).toBe('还不够');
    expect(emptyAttributionText({ sufficient: true, sample_count: 6 })).toBe('');
  });

  it('建议可以放进创作篮', () => {
    expect(suggestionTrayInput({ title: '沿用问题式', action_hint: '下一篇继续' })).toMatchObject({
      id: 'attr:沿用问题式',
      kind: 'prompt',
      title: '沿用问题式',
    });
  });

  it('灾备状态写出上次快照和待同步数', () => {
    expect(backupStatusText({ last_commit_at: '2026-12-10', pending_changes: 2, git_available: true }))
      .toBe('上次快照 2026-12-10 · 待同步 2 个文件');
    expect(backupMetaText({ remote_configured: true, tar_backup_latest: '/tmp/musespiral-backup-1.tar.gz' }))
      .toBe('远端已配置 · 压缩包 musespiral-backup-1.tar.gz');
  });

  it('6 维特征表格式化', () => {
    const rows = formatDimensionRows({
      title_style: [{ value: 'question', count: 3, avg_ratio: 2.1, breakout_count: 1 }],
    });
    expect(rows).toEqual([{ dim: '标题风格', value: 'question', count: 3, avgRatio: '2.10x', breakouts: 1 }]);
  });
});

describe('D1-M2 面板交互回归', () => {
  it('attribution_panel 同步天数、渲染 6 维表与建议详情', async () => {
    apiMocks.getJSON.mockResolvedValue({
      ok: true,
      days: 30,
      sufficient: true,
      sample_count: 6,
      top_outliers: [{ title: '为什么架构会腐化', article: 'a.md', outlier_ratio: 3.4, platform: 'wechat' }],
      dimensions: {
        title_style: [{ value: 'question', count: 4, avg_ratio: 2.25, breakout_count: 1 }],
      },
    });
    apiMocks.postJSON.mockResolvedValue({
      ok: true,
      suggestions: [{ title: '继续问题式', rationale: '平均倍率 2.25', action_hint: '下周写一篇对比分析' }],
    });
    const host = setupFakeDom();
    mountAttributionPanel(host as unknown as HTMLElement, { days: 30 });
    await flush();

    expect(apiMocks.getJSON).toHaveBeenCalledWith('/api/insight/attribution?days=30');
    expect(host.fullText()).toContain('为什么架构会腐化');
    expect(host.all().find((e) => e.tagName === 'TABLE')?.fullText()).toContain('标题风格');

    host.all().find((e) => e.tagName === 'BUTTON')?.click();
    await flush();
    expect(apiMocks.postJSON).toHaveBeenCalledWith('/api/insight/attribution_brief', { confirm: true, days: 30 });
    expect(host.fullText()).toContain('平均倍率 2.25');
    expect(host.fullText()).toContain('下周写一篇对比分析');
  });

  it('backup_badge 在无 git 或运行中禁用按钮并展示远端/压缩包状态', async () => {
    apiMocks.getJSON.mockResolvedValueOnce({
      git_available: false,
      remote_configured: false,
      tar_backup_latest: null,
    });
    const host = setupFakeDom();
    mountBackupBadge(host as unknown as HTMLElement);
    await flush();

    const btn = host.all().find((e) => e.tagName === 'BUTTON');
    expect(btn?.disabled).toBe(true);
    expect(host.all().find((e) => e.className.includes('bkup-meta'))?.textContent).toContain('仅本地仓库');

    let resolveJob!: (v: Record<string, unknown>) => void;
    apiMocks.getJSON.mockResolvedValue({
      git_available: true,
      last_commit_at: '2026-12-10',
      pending_changes: 1,
      remote_configured: true,
      tar_backup_latest: '/backups/b.tar.gz',
    });
    apiMocks.postJSON.mockResolvedValueOnce({ job_id: 'jb1' });
    apiMocks.waitForJob.mockImplementationOnce(() => new Promise((r) => { resolveJob = r; }));

    const host2 = setupFakeDom();
    mountBackupBadge(host2 as unknown as HTMLElement);
    await flush();
    const btn2 = host2.all().find((e) => e.tagName === 'BUTTON');
    expect(btn2?.disabled).toBe(false);
    btn2?.click();
    expect(btn2?.disabled).toBe(true);
    await flush();
    expect(btn2?.disabled).toBe(true);
    resolveJob({ status: 'done' });
    await flush();
    await flush();
    expect(btn2?.disabled).toBe(false);
    expect(host2.all().find((e) => e.className.includes('bkup-meta'))?.textContent).toContain('b.tar.gz');
  });
});