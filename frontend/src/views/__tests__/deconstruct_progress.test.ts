import { describe, expect, it } from 'vitest';
import {
  computePercent,
  estimateEtaSeconds,
  phaseIndexOf,
  renderQuotaPlanCard,
  telemetryLine,
} from '../deconstruct_progress';
import { usageHeadline } from '../story_bible_model';

describe('deconstruct_progress helpers', () => {
  it('computes bounded percentage & phase index cleanly', () => {
    expect(computePercent(0, 0)).toBe(0);
    expect(computePercent(290, 580)).toBe(50);
    expect(computePercent(999, 580)).toBe(100);
    expect(phaseIndexOf('phase1:extract')).toBe(0);
    expect(phaseIndexOf('awaiting_review')).toBe(1);
    expect(phaseIndexOf('phase3:synthesize')).toBe(2);
    expect(phaseIndexOf('ready')).toBe(3);
  });

  it('estimates ETA only after measurable progress beyond initial baseDone', () => {
    expect(estimateEtaSeconds(50, 580, 10, 50)).toBeNull();
    expect(estimateEtaSeconds(60, 580, 1, 50)).toBeNull();
    expect(estimateEtaSeconds(100, 200, 20, 50)).toBe(40);
  });

  it('renders quota plan card with breakdown, tokens, and daily limits', () => {
    const html = renderQuotaPlanCard({
      mode: 'story_bible',
      book_hash: '18c38411806aafe2',
      chapters: 580,
      calls: 420,
      cached_chapters: 100,
      chars_total: 3_220_000,
      quota_plan: {
        profile: 'magpie',
        is_local: true,
        phase_breakdown: { phase1: 260, phase2: 4, phase3: 156 },
        chars_total: 3_220_000,
        estimated_tokens_in: 2_100_000,
        estimated_tokens_out: 450_000,
        estimated_minutes_min: 18,
        estimated_minutes_max: 60,
        daily_calls_used: 12,
        daily_calls_limit: 5000,
        reasoning_tip: '长思考提示',
      },
    });
    expect(html).toContain('本机免费端点');
    expect(html).toContain('580 章');
    expect(html).toContain('100 章（零重复扣费）');
    expect(html).toContain('Phase 1 抽取');
    expect(html).toContain('18–60 分钟');
    expect(html).toContain('长思考提示');
  });

  it('formats live telemetry with real tokens & fallback chars', () => {
    const lineTok = telemetryLine(
      {
        done: 50,
        total: 100,
        stage: 'Phase 1',
        meta: { calls: 12, cache_hits: 3, tokens_in: 15000, tokens_out: 4200, tokens_reasoning: 1800 },
      },
      30,
      0,
    );
    expect(lineTok).toContain('调用 12 次');
    expect(lineTok).toContain('缓存命中 3');
    expect(lineTok).toContain('Token 入 1.5万 / 出 4,200（思考 1,800）');
    expect(lineTok).toContain('预计剩余 ~30s');
  });

  it('renders usageHeadline with live usage and graceful legacy fallback', () => {
    expect(
      usageHeadline({
        manifest: {},
        usage: { calls: 42, tokens_in: 120000, tokens_out: 30000, cache_hits: 8, elapsed_s: 95 },
      }),
    ).toContain('实耗：调用 42 次 · Token 入 12.0万 / 出 3.0万 · 缓存命中 8 · 耗时 1m 35s');

    const legacy = usageHeadline({
      manifest: {
        finished_at: '2026-12-14T22:55:10',
        cache_fingerprint: { ledger_chapters: 580, cards: 66 },
      },
      usage: null,
    });
    expect(legacy).toContain('缓存指纹：账本 580 章 · 设定卡 66 张');
    expect(legacy).not.toContain('undefined');
  });
});
