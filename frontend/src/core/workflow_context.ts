/**
 * 统一跨视图上下文跳转契约（Hash 查询参数解析、构建与消费后清理）。
 *
 * 覆盖 6 大视图：`#books` / `#material` / `#compose` / `#design` / `#book`（兼容 `#manuscript`）/ `#plugin-run`。
 */

export type WorkflowView =
  | 'books'
  | 'material'
  | 'compose'
  | 'design'
  | 'book'
  | 'plugin-run';

export interface WorkflowContext {
  view: string;
  from: string;
  tab?: string;
  mids: string[];
  mid?: string;
  book?: string;
  slug?: string;
  node?: string;
  template?: string;
  id?: string;
  title?: string;
  sourceUrl?: string;
  bookUrl?: string;
  localBookId?: string;
  name?: string;
  article?: string;
  raw: Record<string, string>;
}

const VIEW_ALIASES: Record<string, string> = {
  queue: 'publish',
  dashboard: 'insight',
  discover: 'material',
  'plugin-pipeline': 'plugin-run',
  manuscript: 'book',
};

const TRANSIENT_KEYS = new Set<string>([
  'from',
  'mids',
  'mid',
  'book',
  'template',
  'title',
  'sourceUrl',
  'bookUrl',
  'localBookId',
  'name',
  'node',
]);

export function canonicalViewName(rawName: string): string {
  const clean = rawName.replace(/^#/, '').trim();
  return VIEW_ALIASES[clean] ?? (clean || 'publish');
}

export function parseWorkflowHash(hash?: string): WorkflowContext {
  const h = (hash ?? (typeof window !== 'undefined' ? window.location.hash : '')).replace(/^#/, '');
  const qIdx = h.indexOf('?');
  const rawView = qIdx >= 0 ? h.slice(0, qIdx) : h;
  const view = canonicalViewName(rawView);
  const sp = new URLSearchParams(qIdx >= 0 ? h.slice(qIdx + 1) : '');
  const raw: Record<string, string> = {};
  sp.forEach((v, k) => {
    raw[k] = v;
  });

  const midsRaw = raw.mids ?? '';
  const mids: string[] = [];
  const seen = new Set<string>();
  for (const part of midsRaw.split(',')) {
    const t = part.trim();
    if (t && !seen.has(t)) {
      seen.add(t);
      mids.push(t);
    }
  }
  if (raw.mid && !seen.has(raw.mid)) {
    mids.unshift(raw.mid);
  }

  return {
    view,
    from: (raw.from ?? '').trim(),
    tab: raw.tab || undefined,
    mids,
    mid: raw.mid || undefined,
    book: raw.book || undefined,
    slug: raw.slug || undefined,
    node: raw.node || undefined,
    template: raw.template || undefined,
    id: raw.id || undefined,
    title: raw.title || undefined,
    sourceUrl: raw.sourceUrl || undefined,
    bookUrl: raw.bookUrl || undefined,
    localBookId: raw.localBookId || undefined,
    name: raw.name || undefined,
    article: raw.article || undefined,
    raw,
  };
}

export function buildWorkflowHash(
  view: WorkflowView,
  params: Record<string, string | string[] | undefined | null> = {},
): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined) continue;
    const val = Array.isArray(v) ? v.filter(Boolean).join(',') : String(v).trim();
    if (val) sp.set(k, val);
  }
  const qs = sp.toString();
  return qs ? `#${view}?${qs}` : `#${view}`;
}

export function stripWorkflowParams(hash?: string, keepKeys: string[] = []): string {
  const h = (hash ?? (typeof window !== 'undefined' ? window.location.hash : '')).replace(/^#/, '');
  const qIdx = h.indexOf('?');
  const view = canonicalViewName(qIdx >= 0 ? h.slice(0, qIdx) : h);
  if (qIdx < 0) return `#${view}`;
  const sp = new URLSearchParams(h.slice(qIdx + 1));
  const keep = new Set(keepKeys);
  for (const key of Array.from(sp.keys())) {
    if (TRANSIENT_KEYS.has(key) && !keep.has(key)) {
      sp.delete(key);
    }
  }
  const qs = sp.toString();
  return qs ? `#${view}?${qs}` : `#${view}`;
}

export function clearWorkflowParamsInUrl(keepKeys: string[] = []): void {
  if (typeof window === 'undefined' || !window.history?.replaceState) return;
  const next = stripWorkflowParams(window.location.hash, keepKeys);
  if (next !== window.location.hash) {
    window.history.replaceState(null, '', next);
  }
}
