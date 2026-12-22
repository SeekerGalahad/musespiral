/**
 * `#insight`（洞察）纯 Node 单元测试：
 * 覆盖创意漏斗、发布趋势、阅读周/月聚合、源贡献、评分分布、AI 用量、
 * 创作活动点阵、SVG 构建与 URL 同步。
 */
import { describe, expect, it } from 'vitest';
import {
  buildAiUsage,
  buildComposeActivity,
  buildIdeaFunnel,
  buildInsightHash,
  buildPublishTrend,
  buildScoreDistribution,
  buildSourceContrib,
  buildStatsBuckets,
  buildStatsTrendSvg,
  buildWritingBarsSvg,
  countPendingArticles,
  parseInsightHash,
  qsSlug,
  qsWriteHash,
  safeExternalUrl,
} from '../src/views/insight/store';

describe('insight store — 漏斗、待审与分布统计', () => {
  it('countPendingArticles 仅统计无 FAIL/WARN 且未发布的草稿', () => {
    expect(
      countPendingArticles([
        { path: 'a.md', status: 'draft', checks: { fail: 0, warn: 0 }, flags: {} },
        { path: 'b.md', status: 'draft', checks: { fail: 1, warn: 0 }, flags: {} },
        { path: 'c.md', status: 'draft', checks: { fail: 0, warn: 0 }, flags: { published: true } },
        { path: 'd.md', status: 'reviewed', checks: { fail: 0, warn: 0 }, flags: {} },
      ]),
    ).toBe(1);
  });

  it('buildIdeaFunnel 正确计算五段计数与转化率', () => {
    const segs = buildIdeaFunnel(
      [
        { id: 'm1', triage: { starred: true }, drafted: true },
        { id: 'm2', triage: { starred: true }, drafted: false },
        { id: 'm3', triage: { starred: false }, drafted: false },
        { id: 'm4' },
      ],
      [
        { path: 'a.md', flags: { published: true } },
        { path: 'b.md', flags: { published: false } },
      ],
    );
    expect(segs.map((s) => [s.label, s.count, s.rate])).toEqual([
      ['采集', 4, '—'],
      ['收藏', 2, '50%'],
      ['骨架', 1, '50%'],
      ['成稿', 2, '200%'],
      ['发布', 1, '50%'],
    ]);
  });

  it('buildSourceContrib 与 buildScoreDistribution 计算准确', () => {
    const mats = [
      { id: '1', score: 85, origin: { source_id: 's1' }, triage: { starred: true } },
      { id: '2', score: 65, origin: { source_id: 's1' } },
      { id: '3', score: 40, origin: { source_id: 's2' } },
      { id: '4', score: null, origin: { source_id: 's2' } },
    ];
    const contrib = buildSourceContrib(mats, [{ id: 's1', label: '博客源' }]);
    expect(contrib[0]).toMatchObject({ sourceId: 's1', label: '博客源', count: 2, starred: 1, pct: 100 });
    expect(contrib[1]).toMatchObject({ sourceId: 's2', label: 's2', count: 2, starred: 0, pct: 100 });

    const dist = buildScoreDistribution(mats);
    expect(dist.map((b) => [b.label, b.count])).toEqual([
      ['<60', 1],
      ['60-79', 1],
      ['≥80', 1],
      ['无分', 1],
    ]);
  });
});

describe('insight store — 趋势、SVG 与极速启动工具', () => {
  it('buildPublishTrend 与 buildStatsBuckets 正确聚合与去重', () => {
    const now = new Date('2026-12-16T12:00:00');
    const stats = {
      by_platform: {
        mp: {
          recent: [
            { ts: '2026-12-15T10:00:00', action: 'publish', title: 'T1' },
            { ts: '2026-12-15T10:00:00', action: 'publish', title: 'T1' }, // duplicate
            { ts: '2026-12-16T08:00:00', action: 'draft', title: 'T2' },
          ],
        },
      },
      recent: [
        { ts: '2026-11-10T10:00:00', action: 'publish', stats: { reads: 100, zaikan: 5, shares: 3 } },
        { ts: '2026-11-20T10:00:00', action: 'publish', stats: { reads: 200, zaikan: 8, shares: 4 } },
        { ts: '2026-12-01T10:00:00', action: 'draft', stats: { reads: 999 } },
      ],
    };
    const trend = buildPublishTrend(stats, 30, now);
    expect(trend).toHaveLength(30);
    expect(trend.find((d) => d.date === '2026-12-15')).toEqual({
      date: '2026-12-15',
      total: 1,
      publishes: 1,
      drafts: 0,
    });
    expect(trend.find((d) => d.date === '2026-12-16')?.drafts).toBe(1);

    const monthly = buildStatsBuckets(stats, 'month');
    expect(monthly).toEqual([{ key: '2026-11', reads: 300, zaikan: 13, shares: 7 }]);
    expect(buildStatsTrendSvg(monthly)).toContain('<svg');
    expect(buildStatsTrendSvg([])).toContain('发表并回填数据后');
  });

  it('buildAiUsage、buildComposeActivity 与 buildWritingBarsSvg 输出完整', () => {
    const now = new Date('2026-12-16T12:00:00');
    const jobs = [
      { id: '1', kind: 'compose_generate', created: '2026-12-16 09:00:00' },
      { id: '2', kind: 'compose_generate', created: '2026-12-16 10:00:00' },
      { id: '3', kind: 'publish', created: '2026-12-15 11:00:00' },
    ];
    expect(buildAiUsage(jobs)).toEqual([
      { kind: 'compose_generate', label: '创作再生成', count: 2 },
      { kind: 'publish', label: '创建草稿', count: 1 },
    ]);
    const act = buildComposeActivity(jobs, now);
    expect(act.total).toBe(2);
    expect(act.days).toHaveLength(30);

    const svg = buildWritingBarsSvg([
      { date: '2026-12-15', chars_added: 1200, sessions: 1 },
      { date: '2026-12-16', chars_added: 0, sessions: 0 },
    ]);
    expect(svg).toContain('<rect');
  });

  it('parseInsightHash、buildInsightHash、qsWriteHash 与 safeExternalUrl 行为准确', () => {
    expect(parseInsightHash('#insight?range=90')).toEqual({ range: 90 });
    expect(parseInsightHash('#dashboard')).toEqual({ range: 30 });
    expect(buildInsightHash(30)).toBe('#insight');
    expect(buildInsightHash(90)).toBe('#insight?range=90');
    expect(qsSlug(1000)).toMatch(/^qs-/);
    expect(qsWriteHash('articles/a.md')).toBe('#article?path=articles%2Fa.md&tab=edit');
    const okHttps = ['https:', '', 'example.test', 'post'].join('/');
    const okHttp = ['http:', '', '127.0.0.1:8766', 'x'].join('/');
    expect(safeExternalUrl(okHttps)).toBe(okHttps);
    expect(safeExternalUrl(okHttp)).toBe(okHttp);
    expect(safeExternalUrl('javascript:alert(1)')).toBe('');
    expect(safeExternalUrl('data:text/html,<svg>')).toBe('');
    expect(safeExternalUrl('')).toBe('');
  });
});
