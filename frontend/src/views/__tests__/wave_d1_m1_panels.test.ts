import { afterEach, describe, expect, it, vi } from 'vitest';

const apiMocks = vi.hoisted(() => ({
  getJSON: vi.fn(),
  postJSON: vi.fn(),
  waitForJob: vi.fn(),
}));

vi.mock('../../core/api', () => apiMocks);

import {
  formatBreakdownText,
  formatCitationsText,
  mountProvenanceCard,
  showsHumanPercent,
} from '../provenance_card';
import {
  acceptedSaveBody,
  formatProposalItemLabel,
  mountVoiceDistill,
  progressText,
} from '../voice_distill_panel';

class FakeEl {
  tagName: string;
  className = '';
  textContent = '';
  type = '';
  value = '';
  checked = false;
  selected = false;
  hidden = false;
  disabled = false;
  isConnected = true;
  children: FakeEl[] = [];
  listeners: Record<string, Array<() => void>> = {};
  constructor(tag: string) { this.tagName = tag.toUpperCase(); }
  setAttribute(): void {}
  append(...nodes: FakeEl[]): void {
    this.children.push(...nodes);
    if (this.tagName === 'SELECT') {
      const sel = this.children.find((c) => c.selected) ?? this.children[0];
      if (sel) this.value = sel.value;
    }
  }
  replaceChildren(...nodes: FakeEl[]): void { this.children = [...nodes]; }
  addEventListener(ev: string, fn: () => void): void { (this.listeners[ev] ??= []).push(fn); }
  click(): void { for (const fn of this.listeners.click ?? []) fn(); }
  all(): FakeEl[] { return [this, ...this.children.flatMap((c) => c.all())]; }
  querySelectorAll(sel: string): FakeEl[] {
    if (sel === 'input:checked') return this.all().filter((e) => e.tagName === 'INPUT' && e.checked);
    return this.all().filter((e) => e.className.split(' ').includes(sel.replace(/^\./, '')));
  }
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

describe('D1-M1 面板纯函数', () => {
  it('进度按已有样本 / 5 显示', () => {
    expect(progressText(2)).toBe('2 / 5');
  });

  it('保存体带确认和勾选编号', () => {
    expect(acceptedSaveBody('p1', ['bl1'])).toEqual({
      confirm: true,
      proposal_id: 'p1',
      accepted_ids: ['bl1'],
    });
  });

  it('没有块级记录时不展示人机百分比', () => {
    expect(showsHumanPercent({ evidence_level: 'version_only', human_ratio: null })).toBe(false);
    expect(showsHumanPercent({ evidence_level: 'block_tracked', human_ratio: 40 })).toBe(true);
  });

  it('格式化提案标签、块构成与引文断链', () => {
    expect(formatProposalItemLabel({ kind: 'blacklist', value: '赋能' })).toBe('[禁用词] 赋能');
    expect(formatBreakdownText({ human_ratio: 50, edited_ratio: 30, ai_kept_ratio: 10, source_ref_ratio: 10 }))
      .toContain('改写 30%');
    expect(formatCitationsText({ resolved_count: 3, total_tokens: 4, unique_sources: 2, broken_count: 1 }))
      .toContain('断链 1');
  });
});

describe('D1-M1 面板交互回归', () => {
  it('voice_distill_panel 渲染人设/待审提案、处理失败任务并在保存后清空', async () => {
    apiMocks.getJSON.mockResolvedValue({
      personas_list: [{ id: 'tech', label: '技术专栏', is_active: true }],
      diff_signals_preview: { sample_count: 6, min_samples: 5, sufficient: true },
      proposals: [{ id: 'p0', status: 'open', item_count: 1 }],
    });
    const host = setupFakeDom();
    mountVoiceDistill(host as unknown as HTMLElement);
    await flush();

    const personaSel = host.all().find((e) => e.className.includes('vd-persona'));
    const openHint = host.all().find((e) => e.className.includes('vd-open-hint'));
    const progress = host.all().find((e) => e.className.includes('vd-progress'));
    const [distillBtn, saveBtn] = host.all().filter((e) => e.tagName === 'BUTTON');
    expect(personaSel?.value).toBe('tech');
    expect(openHint?.textContent).toContain('p0');

    // 失败任务显示可见错误
    apiMocks.postJSON.mockResolvedValueOnce({ sufficient: true, job_id: 'j1' });
    apiMocks.waitForJob.mockResolvedValueOnce({ status: 'failed', error: '模型超时' });
    distillBtn.click();
    await flush();
    expect(progress?.textContent).toContain('模型超时');

    // 成功任务展示 kind/examples，保存后隐藏保存按钮并清空列表
    apiMocks.postJSON.mockResolvedValueOnce({ sufficient: true, job_id: 'j2' });
    apiMocks.waitForJob.mockResolvedValueOnce({
      status: 'done',
      result: {
        proposal_id: 'p2',
        proposal: { items: [{ id: 'bl1', kind: 'blacklist', value: '赋能', examples: ['赋能业务'] }] },
      },
    });
    distillBtn.click();
    await flush();
    expect(host.fullText()).toContain('[禁用词] 赋能');
    expect(host.fullText()).toContain('赋能业务');

    const box = host.all().find((e) => e.tagName === 'INPUT');
    expect(box).toBeDefined();
    if (box) box.checked = true;
    apiMocks.postJSON.mockResolvedValueOnce({ ok: true });
    expect(saveBtn.hidden).toBe(false);
    saveBtn.click();
    await flush();
    expect(saveBtn.hidden).toBe(true);
    expect(host.querySelectorAll('.vd-item').length).toBe(0);
  });

  it('provenance_card 渲染块构成/引文/AI 腔徽章并捕获剪贴板异常', async () => {
    apiMocks.getJSON.mockResolvedValue({
      evidence_level: 'block_tracked',
      human_ratio: 75,
      block_breakdown: { human_ratio: 50, edited_ratio: 25, ai_kept_ratio: 15, source_ref_ratio: 10 },
      citations: { resolved_count: 2, total_tokens: 3, unique_sources: 2, broken_count: 1 },
      slop: { score: 12, grade: 'clean' },
      disclosure_footnote: '> 创作披露：测试脚注',
    });
    const host = setupFakeDom();
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockRejectedValue(new Error('denied')) } });
    mountProvenanceCard(host as unknown as HTMLElement, { targetType: 'article', target: 'a.md' });
    await flush();

    expect(host.fullText()).toContain('75%');
    expect(host.fullText()).toContain('改写 25%');
    expect(host.fullText()).toContain('断链 1');
    expect(host.all().find((e) => e.className.includes('pv-slop'))?.textContent).toContain('12');

    const copyBtn = host.all().find((e) => e.tagName === 'BUTTON');
    copyBtn?.click();
    await flush();
    expect(copyBtn?.textContent).toBe('复制失败');
  });
});
