/**
 * `#publish`（发布中心）纯函数状态与计算模块（零 DOM 依赖，可独立单测）。
 * 收口四段漏斗计数、状态口径、搜索与排序、网格游标步进、正文摘录净化、封面路径拼接、反哺 slug 与 URL 同步。
 */

import type { PublishArticle, PublishChecks } from './api';

export type PublishFilter = 'all' | 'draft' | 'pending' | 'reviewed' | 'published' | 'fail';
export type PublishViewMode = 'grid' | 'list';
export type PublishSort = 'default' | 'fail' | 'date' | 'chars';
export type CardStage = 'draft' | 'pending' | 'reviewed' | 'published' | 'archived';
export type ReadinessLevel = 'ready' | 'warn' | 'blocked';

export interface PublishCounts {
  all: number;
  draft: number;
  pending: number;
  reviewed: number;
  published: number;
  fail: number;
}

export interface ReadinessBadgeInfo {
  level: ReadinessLevel;
  label: string;
  title: string;
}

export const STAGE_LABELS: Record<CardStage, string> = {
  draft: '草稿',
  pending: '待审',
  reviewed: '已审',
  published: '已发布',
  archived: '已归档',
};

export const FILTER_ITEMS: Array<{ key: PublishFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'draft', label: '草稿' },
  { key: 'pending', label: '待审' },
  { key: 'reviewed', label: '已审' },
  { key: 'published', label: '已发布' },
  { key: 'fail', label: '有问题' },
];

export const BATCH_PACK_PLATFORMS: Array<{ code: string; label: string }> = [
  { code: 'xhs', label: '小红书' },
  { code: 'zhihu', label: '知乎' },
  { code: 'douyin', label: '抖音' },
  { code: 'channels', label: '视频号' },
  { code: 'juejin', label: '掘金' },
  { code: 'bilibili', label: 'B 站' },
  { code: 'interactive_essay', label: '交互长文 HTML' },
];

const COVER_GRADIENTS = [
  'linear-gradient(135deg,#2c5f8a,#3d7ab0)',
  'linear-gradient(135deg,#1a7038,#2d8a4e)',
  'linear-gradient(135deg,#9c5700,#bd6e0a)',
  'linear-gradient(135deg,#8e2434,#c0392b)',
];

/**
 * 与旧版 `core.js::cardStatusBadge`、`publish.js::pubCounts` 保持严格一致：
 * published 标记 > status=reviewed > 无 FAIL/WARN 的 draft=待审 > archived/draft。
 */
export function cardStatus(item: PublishArticle): CardStage {
  const c = item.checks ?? {};
  const f = item.flags ?? {};
  const s = String(item.status || 'draft');
  if (f.published) return 'published';
  if (s === 'reviewed') return 'reviewed';
  if (s === 'draft' && (c.fail ?? 0) === 0 && (c.warn ?? 0) === 0) return 'pending';
  if (s === 'archived') return 'archived';
  return 'draft';
}

export function isPendingArticle(item: PublishArticle): boolean {
  const c = item.checks ?? {};
  const f = item.flags ?? {};
  return String(item.status || 'draft') === 'draft' && !f.published && (c.fail ?? 0) === 0 && (c.warn ?? 0) === 0;
}

export function pubCounts(articles: readonly PublishArticle[]): PublishCounts {
  let draft = 0;
  let pending = 0;
  let reviewed = 0;
  let published = 0;
  let fail = 0;
  for (const a of articles) {
    const c = a.checks ?? {};
    const f = a.flags ?? {};
    const st = String(a.status || 'draft');
    if (st === 'draft' && !f.published) draft += 1;
    if (isPendingArticle(a)) pending += 1;
    if (st === 'reviewed' && !f.published) reviewed += 1;
    if (f.published || st === 'published') published += 1;
    if ((c.fail ?? 0) > 0) fail += 1;
  }
  return { all: articles.length, draft, pending, reviewed, published, fail };
}

export function filterArticles(
  articles: readonly PublishArticle[],
  filter: PublishFilter,
): PublishArticle[] {
  if (filter === 'all') return [...articles];
  return articles.filter((a) => {
    const c = a.checks ?? {};
    const f = a.flags ?? {};
    const st = String(a.status || 'draft');
    if (filter === 'draft') return st === 'draft' && !f.published;
    if (filter === 'pending') return isPendingArticle(a);
    if (filter === 'reviewed') return st === 'reviewed' && !f.published;
    if (filter === 'published') return Boolean(f.published) || st === 'published';
    if (filter === 'fail') return (c.fail ?? 0) > 0;
    return true;
  });
}

export function queryAndSortArticles(
  articles: readonly PublishArticle[],
  filter: PublishFilter,
  query = '',
  sort: PublishSort = 'default',
): PublishArticle[] {
  const base = filterArticles(articles, filter);
  const q = query.trim().toLowerCase();
  const matched = q
    ? base.filter((a) => {
        const title = String(a.title || '').toLowerCase();
        const path = String(a.path || '').toLowerCase();
        return title.includes(q) || path.includes(q);
      })
    : base;

  if (sort === 'default') return matched;
  const out = [...matched];
  if (sort === 'fail') {
    out.sort((a, b) => {
      const df = Number(b.checks?.fail ?? 0) - Number(a.checks?.fail ?? 0);
      if (df !== 0) return df;
      return Number(b.checks?.warn ?? 0) - Number(a.checks?.warn ?? 0);
    });
  } else if (sort === 'date') {
    out.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
  } else if (sort === 'chars') {
    out.sort((a, b) => Number(b.chars ?? 0) - Number(a.chars ?? 0));
  }
  return out;
}

export function formatMetaSummary(a: PublishArticle): string {
  const parts: string[] = [];
  if (typeof a.chars === 'number' && a.chars > 0) {
    parts.push(`${a.chars.toLocaleString()} 字`);
  }
  const m = a.media ?? {};
  const f = a.flags ?? {};
  if (m.video) parts.push('视频');
  else if ((m.images ?? 0) > 0) parts.push(`含图 ${m.images}`);
  if (Array.isArray(f.variants) && f.variants.length) parts.push(`变体 ${f.variants.length}`);
  if (f.pack) parts.push('已打包');
  if (f.review) parts.push('已评审');
  return parts.join(' · ') || '纯文本草稿';
}

export function cleanArticleExcerpt(raw: string, maxChars = 720): string {
  const cleaned = String(raw || '')
    .replace(/\r/g, '')
    .replace(/^<!--b:[A-Za-z0-9_-]+-->[ \t]*$/gm, '')
    .replace(/:::video\{[^}]*\}[\s\S]*?:::/g, '[视频片段]')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, (_, alt: string) => (alt ? `[图：${alt}]` : '[插图]'))
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  if (cleaned.length <= maxChars) return cleaned;
  return `${cleaned.slice(0, maxChars).trimEnd()}…`;
}

export function stepGridCursor(current: number, total: number, key: string, cols: number): number {
  if (total <= 0) return -1;
  const safeCols = Math.max(1, cols);
  if (current < 0 || current >= total) {
    return key === 'ArrowUp' || key === 'k' || key === 'ArrowLeft' ? total - 1 : 0;
  }
  if (key === 'j' || key === 'ArrowRight') return (current + 1) % total;
  if (key === 'k' || key === 'ArrowLeft') return (current - 1 + total) % total;
  if (key === 'ArrowDown') return Math.min(total - 1, current + safeCols);
  if (key === 'ArrowUp') return Math.max(0, current - safeCols);
  return current;
}

export function conversionPct(numerator: number, denominator: number): string {
  if (denominator <= 0) return '';
  const pct = Math.min(100, Math.round((numerator / denominator) * 100));
  return `←${pct}%`;
}

/**
 * 原生就绪徽标计算（替代 `column_publish_readiness.ts` 的 MutationObserver 补丁）。
 */
export function readinessOf(checks?: PublishChecks | null): ReadinessBadgeInfo {
  const fail = Number(checks?.fail ?? 0);
  const warn = Number(checks?.warn ?? 0);
  if (fail > 0) {
    return {
      level: 'blocked',
      label: '未就绪',
      title: `存在 ${fail} 项检查失败，请先修复再发布`,
    };
  }
  if (warn > 0) {
    return {
      level: 'warn',
      label: '待复核',
      title: `存在 ${warn} 项检查警告，建议进入同屏审改复核`,
    };
  }
  return {
    level: 'ready',
    label: '就绪',
    title: '检查全部通过，可直接发布或打包',
  };
}

export function fbSlug(path: string): string {
  return String(path || '').replace(/\.md$/i, '').split('/').pop() || '';
}

export function articleHref(path: string, tab?: string): string {
  const base = `#article?path=${encodeURIComponent(path)}`;
  return tab ? `${base}&tab=${encodeURIComponent(tab)}` : base;
}

export function editorialHref(path: string): string {
  return articleHref(path, 'editorial');
}

export function coverHref(path: string): string {
  return `#design?article=${encodeURIComponent(path)}`;
}

export function coverAssetUrl(articlePath: string, cover?: string): string {
  const c = String(cover || '').trim();
  if (!c) return '';
  if (c.startsWith('/asset?')) return c;
  const slash = articlePath.lastIndexOf('/');
  const dir = slash >= 0 ? articlePath.slice(0, slash + 1) : '';
  const rel = c.replace(/^\.\//, '');
  return `/asset?path=${encodeURIComponent(dir + rel)}`;
}

export function coverGradient(seed: string): string {
  let h = 0;
  for (let i = 0; i < seed.length; i += 1) {
    h = (h * 31 + seed.charCodeAt(i)) % 1000;
  }
  return COVER_GRADIENTS[Math.abs(h) % COVER_GRADIENTS.length];
}

const VALID_FILTERS: PublishFilter[] = ['all', 'draft', 'pending', 'reviewed', 'published', 'fail'];
const VALID_SORTS: PublishSort[] = ['default', 'fail', 'date', 'chars'];

export function parsePublishHash(hash: string): {
  filter: PublishFilter;
  view: PublishViewMode;
} {
  const full = parsePublishStateHash(hash);
  return { filter: full.filter, view: full.view };
}

export function parsePublishStateHash(hash: string): {
  filter: PublishFilter;
  view: PublishViewMode;
  query: string;
  sort: PublishSort;
} {
  const raw = String(hash || '').replace(/^#/, '');
  const idx = raw.indexOf('?');
  const params = new URLSearchParams(idx >= 0 ? raw.slice(idx + 1) : '');
  const f = params.get('filter') || 'all';
  const v = params.get('view') || 'grid';
  const s = params.get('sort') || 'default';
  const q = params.get('q') || '';
  return {
    filter: VALID_FILTERS.includes(f as PublishFilter) ? (f as PublishFilter) : 'all',
    view: v === 'list' ? 'list' : 'grid',
    query: q,
    sort: VALID_SORTS.includes(s as PublishSort) ? (s as PublishSort) : 'default',
  };
}

export function buildPublishHash(
  filter: PublishFilter,
  view: PublishViewMode,
  query = '',
  sort: PublishSort = 'default',
): string {
  const params = new URLSearchParams();
  if (filter !== 'all') params.set('filter', filter);
  if (view !== 'grid') params.set('view', view);
  if (query.trim()) params.set('q', query.trim());
  if (sort !== 'default') params.set('sort', sort);
  const qs = params.toString();
  return qs ? `#publish?${qs}` : '#publish';
}
