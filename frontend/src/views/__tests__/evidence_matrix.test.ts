/**
 * P2-2 证据矩阵前端单测（正典 §3.3）。node 环境无 jsdom：挂载用例走本地 FakeEl 垫片
 * （同 wave_d1_m2_panels / material_highlights 纪律），只实现本组件消费面。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  adoptPayload, buildRunPayload, cellBadge, columnsFromInput, matrixCanAdopt,
  mountEvidenceMatrixModal, PRESET_COLUMNS, type MatrixObj,
} from '../evidence_matrix_modal';

// ── 纯函数 ────────────────────────────────────────────────────

describe('证据矩阵纯函数', () => {
  it('三套预设列：技术对比/学术论文/观点交锋，列数均在 2-4', () => {
    expect(PRESET_COLUMNS.map((p) => p.name)).toEqual(['技术对比', '学术论文', '观点交锋']);
    for (const p of PRESET_COLUMNS) {
      expect(p.columns.length).toBeGreaterThanOrEqual(2);
      expect(p.columns.length).toBeLessThanOrEqual(4);
    }
  });

  it('列输入按 | 切分去空白；提交载荷带 confirm 闸门与平铺 params', () => {
    expect(columnsFromInput(' 方法 | 差异 || 场景 ')).toEqual(['方法', '差异', '场景']);
    expect(buildRunPayload(['m1', 'm2'], '本地优先', ['方法', '差异'], true)).toEqual({
      confirm: true, plan: 'evidence_matrix_v1', material_ids: ['m1', 'm2'],
      params: { topic: '本地优先', columns: '方法|差异', include_summary: '1' },
    });
    expect((buildRunPayload([], 't', ['a', 'b'], false).params as Record<string, string>).include_summary)
      .toBe('0');
  });

  it('采纳载荷带 confirm 闸门', () => {
    expect(adoptPayload('r1', 'material')).toEqual({ confirm: true, run_id: 'r1', target: 'material' });
    expect(adoptPayload('r1', 'compose')).toEqual({ confirm: true, run_id: 'r1', target: 'compose' });
  });

  it('核验徽标：三态 + 坏行恒解析失败；rows_ok==0 禁采纳', () => {
    expect(cellBadge({ verification: 'verified' }, 'ok').label).toBe('原文确认');
    expect(cellBadge({ verification: 'paraphrased' }, 'ok').label).toBe('AI 转述');
    expect(cellBadge({ verification: 'not_mentioned' }, 'ok').label).toBe('原文未提及');
    expect(cellBadge({ verification: 'verified' }, 'parse_error').label).toBe('解析失败');
    const ok: MatrixObj = { stats: { rows_ok: 1 } };
    expect(matrixCanAdopt(ok)).toBe(true);
    expect(matrixCanAdopt({ stats: { rows_ok: 0 } })).toBe(false);
    expect(matrixCanAdopt(null)).toBe(false);
  });
});

// ── 最小 FakeEl（本组件消费面）───────────────────────────────

class FakeEl {
  tagName: string;
  className = '';
  textContent = '';
  value = '';
  type = '';
  placeholder = '';
  checked = false;
  disabled = false;
  hidden = false;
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

afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

const MATRIX: MatrixObj = {
  topic: '本地优先',
  columns: [{ key: 'c1', label: '方法' }, { key: 'c2', label: '局限' }],
  rows: [
    { material_id: 'm1', material_title: '甲', row_status: 'ok',
      cells: { c1: { status: 'found', claim: '主张 X', quote: '原文逐字', verification: 'verified' },
               c2: { status: 'not_mentioned', verification: 'not_mentioned' } } },
    { material_id: 'm2', material_title: '乙', row_status: 'parse_error', cells: {} },
  ],
  stats: { rows_ok: 1, rows_failed: 1, found_cells: 1, verified_cells: 1, verified_ratio: 1.0 },
  summary_md: '## 核心共识\n一致。',
};

describe('mountEvidenceMatrixModal', () => {
  it('配置态渲染已选素材（含高亮提示）与预设列', () => {
    const host = setupFakeDom();
    mountEvidenceMatrixModal(host as unknown as HTMLElement, {
      materialIds: ['m1', 'm2'],
      materials: [{ id: 'm1', title: '甲', highlights_count: 3 }, { id: 'm2', title: '乙' }],
    });
    const txt = host.fullText();
    expect(txt).toContain('甲');
    expect(txt).toContain('✨3');
    expect(txt).toContain('技术对比');
    expect(host.all().some((e) => e.className === 'mx-cols')).toBe(true);
  });

  it('提交：填主题 → POST /api/agent/run（confirm + 平铺 params）→ 读 run → 渲染矩阵与采纳按钮', async () => {
    const host = setupFakeDom();
    const postJSON = vi.fn(async () => ({ ok: true, job_id: 'j1', run_id: 'r1' }));
    const getJSON = vi.fn(async () => ({ ok: true, run: { matrix: MATRIX } }));
    mountEvidenceMatrixModal(host as unknown as HTMLElement, {
      materialIds: ['m1', 'm2'], postJSON, getJSON, waitForJobImpl: async () => ({}),
    });
    (host.all().find((e) => e.className === 'mx-topic') as FakeEl).value = '本地优先';
    (host.all().find((e) => e.className === 'mx-submit') as FakeEl).click();
    await flush();

    expect(postJSON).toHaveBeenCalledWith('/api/agent/run', {
      confirm: true, plan: 'evidence_matrix_v1', material_ids: ['m1', 'm2'],
      params: { topic: '本地优先', columns: '核心方法|关键差异|适用场景', include_summary: '1' },
    });
    expect(getJSON).toHaveBeenCalledWith('/api/agent/runs?id=r1');
    const txt = host.fullText();
    expect(txt).toContain('主张 X');
    expect(txt).toContain('原文逐字');
    expect(txt).toContain('原文确认');
    expect(txt).toContain('解析失败');
    expect(txt).toContain('核验率 100%');
    // 采纳按钮可用（rows_ok>=1）：点「存为衍生素材」发 confirm 载荷
    const adoptBtn = host.all().find((e) => e.className === 'mx-adopt-btn') as FakeEl;
    expect(adoptBtn.disabled).toBe(false);
    adoptBtn.click();
    await flush();
    expect(postJSON).toHaveBeenCalledWith('/api/agent/adopt', { confirm: true, run_id: 'r1', target: 'material' });
  });

  it('全行失败（rows_ok==0）→ 双采纳按钮置灰禁用', async () => {
    const host = setupFakeDom();
    const failed: MatrixObj = { columns: [{ key: 'c1', label: '方法' }], rows: [], stats: { rows_ok: 0, rows_failed: 2 } };
    mountEvidenceMatrixModal(host as unknown as HTMLElement, {
      materialIds: ['m1', 'm2'],
      postJSON: vi.fn(async () => ({ ok: true, run_id: 'r9', job_id: 'j9' })),
      getJSON: vi.fn(async () => ({ run: { matrix: failed } })),
      waitForJobImpl: async () => ({}),
    });
    (host.all().find((e) => e.className === 'mx-topic') as FakeEl).value = 'T';
    (host.all().find((e) => e.className === 'mx-submit') as FakeEl).click();
    await flush();
    const adoptBtns = host.all().filter((e) => e.className === 'mx-adopt-btn');
    expect(adoptBtns.length).toBe(2);
    expect(adoptBtns.every((b) => b.disabled)).toBe(true);
  });

  it('主题为空 → 不发请求；destroy 清空 host', async () => {
    const host = setupFakeDom();
    const postJSON = vi.fn();
    const handle = mountEvidenceMatrixModal(host as unknown as HTMLElement, {
      materialIds: ['m1'], postJSON, getJSON: vi.fn(),
    });
    (host.all().find((e) => e.className === 'mx-submit') as FakeEl).click();
    await flush();
    expect(postJSON).not.toHaveBeenCalled();
    handle.destroy();
    expect(host.children.length).toBe(0);
  });
});
