/**
 * `#insight`（洞察）纯函数计算与 SVG 图表构建模块（零 DOM 依赖，可独立单测）。
 */

import { escHtml } from '../../core/dom';
import type {
  InsightArticleItem,
  InsightJobItem,
  InsightMaterialItem,
  InsightSourceItem,
  InsightStatsPayload,
  WritingDailyPoint,
} from './api';

export type InsightRange = 30 | 90;
export type StatsGranularity = 'week' | 'month';

export interface IdeaFunnelSegment {
  label: string;
  count: number;
  href: string;
  color: string;
  desc: string;
  rate: string;
}

export interface PublishTrendDay {
  date: string;
  total: number;
  publishes: number;
  drafts: number;
}

export interface StatsBucket {
  key: string;
  reads: number;
  zaikan: number;
  shares: number;
}

export interface SourceContribRow {
  sourceId: string;
  label: string;
  count: number;
  starred: number;
  pct: number;
}

export interface ScoreBucket {
  label: string;
  count: number;
  pct: number;
}

export interface AiUsageRow {
  kind: string;
  label: string;
  count: number;
}

export interface ComposeActivityDay {
  date: string;
  count: number;
}

export const QS_MODES = ['技术', '观点', '教程', '对比'] as const;

export const PLATFORM_NAMES: Record<string, string> = {
  mp: '公众号',
  xhs: '小红书',
  channels: '视频号',
  douyin: '抖音',
  zhihu: '知乎',
  kuaishou: '快手',
};

const AI_JOB_LABELS: Record<string, string> = {
  compose_generate: '创作再生成',
  annotate_rewrite: '批注改写',
  adapt: '变体生成',
  batch_adapt: '批量变体',
  fetch: 'URL 抓取',
  ingest: '源刷新',
  sync_stats: '数据回采',
  pack: '物料包',
  publish: '创建草稿',
};

export function dateKey(dt: Date): string {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const d = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function countPendingArticles(articles: readonly InsightArticleItem[]): number {
  let n = 0;
  for (const a of articles) {
    const c = a.checks ?? {};
    const f = a.flags ?? {};
    const st = String(a.status || 'draft');
    if ((c.fail ?? 0) === 0 && (c.warn ?? 0) === 0 && st === 'draft' && !f.published) {
      n += 1;
    }
  }
  return n;
}

export function buildIdeaFunnel(
  mats: readonly InsightMaterialItem[],
  articles: readonly InsightArticleItem[],
): IdeaFunnelSegment[] {
  let starred = 0;
  let drafted = 0;
  for (const m of mats) {
    if (m.triage?.starred) starred += 1;
    if (m.drafted) drafted += 1;
  }
  const published = articles.filter((a) => Boolean(a.flags?.published)).length;
  const raw: Array<[string, number, string, string, string]> = [
    ['采集', mats.length, '#material', 'var(--viz-1,#2c5f8a)', '入库素材总数'],
    ['收藏', starred, '#material?tab=starred', 'var(--viz-4,#9c5700)', '素材行首星标数'],
    ['骨架', drafted, '#material', 'var(--viz-5,#5d6d7e)', '素材已生成骨架数'],
    ['成稿', articles.length, '#publish?filter=draft', 'var(--viz-2,#c0392b)', '草稿文章数（含手动新建，可不经骨架）'],
    ['发布', published, '#publish?filter=published', 'var(--viz-3,#1a7038)', '已发布文章数'],
  ];
  return raw.map((item, idx) => {
    const prev = idx > 0 ? raw[idx - 1][1] : 0;
    const rate = idx > 0 && prev > 0 ? `${Math.round((item[1] / prev) * 100)}%` : '—';
    return {
      label: item[0],
      count: item[1],
      href: item[2],
      color: item[3],
      desc: item[4],
      rate,
    };
  });
}

export function buildPublishTrend(
  stats: InsightStatsPayload | null,
  range: InsightRange,
  now: Date = new Date(),
): PublishTrendDay[] {
  const span = range === 90 ? 89 : 29;
  const days: PublishTrendDay[] = [];
  const byDate = new Map<string, PublishTrendDay>();
  for (let i = span; i >= 0; i -= 1) {
    const k = dateKey(new Date(now.getTime() - i * 86_400_000));
    const entry: PublishTrendDay = { date: k, total: 0, publishes: 0, drafts: 0 };
    days.push(entry);
    byDate.set(k, entry);
  }
  const bp = stats?.by_platform ?? {};
  const seen = new Set<string>();
  for (const [code, group] of Object.entries(bp)) {
    for (const r of group?.recent ?? []) {
      if (!r?.ts) continue;
      const dedupKey = `${r.ts}|${code}|${r.action ?? ''}|${r.title ?? r.article ?? ''}`;
      if (seen.has(dedupKey)) continue;
      seen.add(dedupKey);
      const bucket = byDate.get(String(r.ts).slice(0, 10));
      if (!bucket) continue;
      bucket.total += 1;
      if (r.action === 'publish') bucket.publishes += 1;
      else bucket.drafts += 1;
    }
  }
  return days;
}

export function buildStatsBuckets(
  stats: InsightStatsPayload | null,
  mode: StatsGranularity,
): StatsBucket[] {
  const rows = stats?.recent ?? [];
  const map = new Map<string, StatsBucket>();
  for (const r of rows) {
    if (!r || r.action !== 'publish' || !r.ts) continue;
    const d = String(r.ts).slice(0, 10);
    let key: string;
    if (mode === 'month') {
      key = d.slice(0, 7);
    } else {
      const dt = new Date(`${d}T00:00:00`);
      const wd = (dt.getDay() + 6) % 7;
      dt.setDate(dt.getDate() - wd);
      key = dateKey(dt);
    }
    const s = r.stats ?? {};
    const reads = Number(s.reads ?? r.reads ?? 0) || 0;
    const zaikan = Number(s.zaikan ?? 0) || 0;
    const shares = Number(s.shares ?? r.shares ?? 0) || 0;
    const existing = map.get(key) ?? { key, reads: 0, zaikan: 0, shares: 0 };
    existing.reads += reads;
    existing.zaikan += zaikan;
    existing.shares += shares;
    map.set(key, existing);
  }
  return Array.from(map.values()).sort((a, b) => a.key.localeCompare(b.key));
}

export function buildSourceContrib(
  mats: readonly InsightMaterialItem[],
  sources: readonly InsightSourceItem[],
  limit = 8,
): SourceContribRow[] {
  const counts = new Map<string, { n: number; star: number }>();
  for (const m of mats) {
    const sid = m.origin?.source_id || '—';
    const cur = counts.get(sid) ?? { n: 0, star: 0 };
    cur.n += 1;
    if (m.triage?.starred) cur.star += 1;
    counts.set(sid, cur);
  }
  const names = new Map<string, string>();
  for (const s of sources) {
    if (s.id) names.set(s.id, s.label || s.id);
  }
  const sorted = Array.from(counts.entries())
    .sort((a, b) => b[1].n - a[1].n)
    .slice(0, limit);
  const max = sorted[0]?.[1].n || 1;
  return sorted.map(([sid, val]) => ({
    sourceId: sid,
    label: names.get(sid) || sid,
    count: val.n,
    starred: val.star,
    pct: Math.round((val.n / max) * 100),
  }));
}

export function buildScoreDistribution(mats: readonly InsightMaterialItem[]): ScoreBucket[] {
  const buckets = [0, 0, 0, 0];
  for (const m of mats) {
    const s = m.score;
    if (s == null) buckets[3] += 1;
    else if (s >= 80) buckets[2] += 1;
    else if (s >= 60) buckets[1] += 1;
    else buckets[0] += 1;
  }
  const max = Math.max(1, ...buckets);
  const labels = ['<60', '60-79', '≥80', '无分'];
  return buckets.map((count, i) => ({
    label: labels[i],
    count,
    pct: Math.round((count / max) * 100),
  }));
}

export function buildAiUsage(jobs: readonly InsightJobItem[]): AiUsageRow[] {
  const counts = new Map<string, number>();
  for (const j of jobs) {
    if (!j?.kind) continue;
    counts.set(j.kind, (counts.get(j.kind) ?? 0) + 1);
  }
  const rows: AiUsageRow[] = [];
  for (const [kind, label] of Object.entries(AI_JOB_LABELS)) {
    const count = counts.get(kind) ?? 0;
    if (count > 0) rows.push({ kind, label, count });
  }
  return rows;
}

export function buildComposeActivity(
  jobs: readonly InsightJobItem[],
  now: Date = new Date(),
): { days: ComposeActivityDay[]; total: number } {
  const days: ComposeActivityDay[] = [];
  const map = new Map<string, ComposeActivityDay>();
  for (let i = 29; i >= 0; i -= 1) {
    const k = dateKey(new Date(now.getTime() - i * 86_400_000));
    const entry: ComposeActivityDay = { date: k, count: 0 };
    days.push(entry);
    map.set(k, entry);
  }
  let total = 0;
  for (const j of jobs) {
    if (!j || j.kind !== 'compose_generate' || !j.created) continue;
    const entry = map.get(String(j.created).slice(0, 10));
    if (entry) {
      entry.count += 1;
      total += 1;
    }
  }
  return { days, total };
}

export function buildStatsTrendSvg(buckets: readonly StatsBucket[]): string {
  const list = buckets.slice(-8);
  const n = list.length;
  if (!n) {
    return '<svg viewBox="0 0 300 150" role="img" aria-label="阅读在看分享趋势"><text class="st-empty" x="150" y="75" text-anchor="middle">发表并回填数据后，此处显示趋势</text></svg>';
  }
  const W = 300;
  const H = 150;
  const PL = 32;
  const PR = 8;
  const PT = 10;
  const PB = 24;
  let max = 1;
  for (const x of list) {
    max = Math.max(max, x.reads, x.zaikan, x.shares);
  }
  const sx = (i: number): number => PL + (n === 1 ? 0.5 : i / (n - 1)) * (W - PL - PR);
  const sy = (v: number): number => PT + (1 - v / max) * (H - PT - PB);
  const line = (key: 'reads' | 'zaikan' | 'shares'): string =>
    list.map((x, i) => `${i ? 'L' : 'M'}${sx(i).toFixed(1)} ${sy(x[key]).toFixed(1)}`).join(' ');
  const dots = (key: 'reads' | 'zaikan' | 'shares', cls: string): string =>
    list
      .map(
        (x, i) =>
          `<circle class="st-dot ${cls}" cx="${sx(i).toFixed(1)}" cy="${sy(x[key]).toFixed(1)}" r="2.5"><title>${escHtml(x.key)} · ${x[key]}</title></circle>`,
      )
      .join('');
  const grids = [0, 0.5, 1]
    .map((f) => {
      const y = sy(max * f);
      return `<line class="st-grid" x1="${PL}" y1="${y}" x2="${W - PR}" y2="${y}"></line><text class="st-axis" x="${PL - 4}" y="${y + 3}" text-anchor="end">${Math.round(max * f)}</text>`;
    })
    .join('');
  const labels = list
    .map(
      (x, i) =>
        `<text class="st-axis" x="${sx(i).toFixed(1)}" y="${H - 6}" text-anchor="middle">${escHtml(x.key.slice(5))}</text>`,
    )
    .join('');
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="阅读在看分享趋势">${grids}<path class="st-line st-reads" d="${line('reads')}"></path><path class="st-line st-zaikan" d="${line('zaikan')}"></path><path class="st-line st-shares" d="${line('shares')}"></path>${dots('reads', 'st-reads')}${dots('zaikan', 'st-zaikan')}${dots('shares', 'st-shares')}${labels}</svg><div class="st-legend"><span><i class="st-reads"></i>阅读</span><span><i class="st-zaikan"></i>在看</span><span><i class="st-shares"></i>分享</span></div>`;
}

export function buildWritingBarsSvg(daily: readonly WritingDailyPoint[]): string {
  const n = daily.length;
  if (!n) return '';
  const W = 300;
  const H = 100;
  const PL = 34;
  const PR = 6;
  const PT = 8;
  const PB = 18;
  let ma = 1;
  for (const d of daily) {
    if (d.chars_added > ma) ma = d.chars_added;
  }
  const bw = Math.max(1, (W - PL - PR) / n - 1);
  const y = (v: number): number => PT + (1 - v / ma) * (H - PT - PB);
  const grid = [0, 0.5, 1]
    .map((f) => {
      const yy = y(ma * f).toFixed(1);
      return `<line class="wr-grid" x1="${PL}" y1="${yy}" x2="${W - PR}" y2="${yy}"></line><text class="wr-axis" x="${PL - 4}" y="${yy}" text-anchor="end">${Math.round(ma * f)}</text>`;
    })
    .join('');
  const bars = daily
    .map((x, k) => {
      const h = x.chars_added ? Math.max(2, Math.round((x.chars_added / ma) * (H - PT - PB))) : 0;
      const xx = (PL + k * (bw + 1)).toFixed(1);
      return `<rect class="wr-bar${h ? ' on' : ''}" x="${xx}" y="${(H - PB - h).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(h, 1)}" rx="1"><title>${escHtml(x.date)} · ${x.chars_added} 字${x.sessions ? ` · ${x.sessions} 个会话` : ''}</title></rect>`;
    })
    .join('');
  const labs = daily
    .map((x, k) =>
      k % 5
        ? ''
        : `<text class="wr-axis" x="${(PL + k * (bw + 1) + bw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle">${escHtml(x.date.slice(5))}</text>`,
    )
    .join('');
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="近 30 天每日字数增量">${grid}${bars}${labs}</svg>`;
}

export function parseInsightHash(hash: string): { range: InsightRange } {
  const raw = String(hash || '').replace(/^#/, '');
  const idx = raw.indexOf('?');
  const params = new URLSearchParams(idx >= 0 ? raw.slice(idx + 1) : '');
  return { range: params.get('range') === '90' ? 90 : 30 };
}

export function buildInsightHash(range: InsightRange): string {
  return range === 90 ? '#insight?range=90' : '#insight';
}

export function qsSlug(ts?: number): string {
  return `qs-${(ts ?? Date.now()).toString(36)}`;
}

export function qsWriteHash(articlePath: string): string {
  return `#article?path=${encodeURIComponent(articlePath)}&tab=edit`;
}

const HTTP_PREFIX = ['http:', '', ''].join('/');
const HTTPS_PREFIX = ['https:', '', ''].join('/');

/** 仅放行 http/https 外链，拦截 javascript:/data: 等协议注入。 */
export function safeExternalUrl(raw?: string | null): string {
  const u = String(raw ?? '').trim();
  if (!u) return '';
  const low = u.toLowerCase();
  if (low.startsWith(HTTP_PREFIX) || low.startsWith(HTTPS_PREFIX)) return u;
  return '';
}
