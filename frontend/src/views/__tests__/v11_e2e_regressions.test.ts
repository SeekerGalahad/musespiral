import { describe, expect, it } from 'vitest';
import { normalizeUsageSummary } from '../global_ops_tray';
import { renderAppliedConstraintsHtml } from '../compose/blocks';

describe('v1.1 E2E defect regressions (D-02 & D-06)', () => {
  it('D-02: normalizes backend compute_usage_summary nested totals and array by_task', () => {
    const backendPayload = {
      ok: true,
      window: 'today',
      days: 1,
      totals: {
        calls: 7,
        hits: 3,
        cache_hit_rate: 0.3,
        chars_in: 4200,
        chars_out: 3100,
        tokens_in: 1400,
        tokens_out: 950,
      },
      by_task: [
        { task: 'compose', calls: 4, hits: 1, tokens_in: 900, tokens_out: 600 },
        { task: 'feedback_distill', calls: 3, hits: 2, tokens_in: 500, tokens_out: 350 },
      ],
    };

    const norm = normalizeUsageSummary(backendPayload);
    expect(norm.calls).toBe(7);
    expect(norm.hits).toBe(3);
    expect(norm.cache_hit_rate).toBe(0.3);
    expect(norm.tokens_in).toBe(1400);
    expect(norm.tokens_out).toBe(950);
    expect(norm.by_task).toHaveLength(2);
    expect(norm.by_task[0]).toMatchObject({ task: 'compose', calls: 4, tokens_in: 900 });
  });

  it('D-06: renders applied feedback constraints badge when constraint ids are present', () => {
    expect(renderAppliedConstraintsHtml([])).toBe('');
    const html = renderAppliedConstraintsHtml(['wc_abc123', 'wc_def456']);
    expect(html).toContain('data-applied-constraints="2"');
    expect(html).toContain('已应用反馈约束 2 条');
    expect(html).toContain('wc_abc123');
    expect(html).toContain('wc_def456');
  });
});
