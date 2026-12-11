/**
 * B2-S3 `#publish` 专栏就绪徽标（正典=WaveB2 §3.5.4「#publish 专栏就绪角标」）。
 *
 * 与 `column_compose_focus.ts` 同属一个懒加载 chunk（它单向 re-export 本块）；拆开只为
 * 守住 §3.5.4 给 `column_compose_focus.ts` 的 ≤220 行预算（同 B2-S2 把 DOM 面板拆进
 * `column_workbench_panels.ts` 的先例）。本块零反向依赖，避免循环 import。
 *
 * 数据面 100% 复用既有 `GET /api/articles` 的 `checks`（含 Slop WARN 与引用死链 WARN），
 * 零新增路由、零写盘。**禁止编辑** `publish.js`：徽标与深链全部由本块在既有卡片/行上
 * 就地追加，`data-cf-*` 前缀独占命名空间，不覆盖 classic 的 `data-checks` / `data-fbart`。
 */
import { getJSON } from '../core/api';
import { escHtml } from '../core/dom';

export type ReadinessLevel = 'ready' | 'warn' | 'blocked';
export type Rec = Record<string, unknown>;
export interface Readiness { level: ReadinessLevel; fail: number; warn: number; label: string }
export interface PublishHandle { refresh: () => void; destroy: () => void }

export const READY_LABEL: Record<ReadinessLevel, string> = {
  ready: '就绪', warn: '待复核', blocked: '未就绪',
};

const q = <T extends Element = HTMLElement>(sel: string): T | null =>
  typeof document === 'undefined' ? null : document.querySelector<T>(sel);

/** 同屏审改台深链（入稿 Toast 与发布队列徽标共用一个形状）。 */
export const editorialHref = (article: string): string => {
  const rel = String(article ?? '').trim();
  return rel ? `#article?path=${encodeURIComponent(rel)}&tab=editorial` : '';
};

/** 就绪判定：FAIL 阻断 → WARN（含 Slop / 引用死链 WARN）待复核 → 就绪。 */
export function readinessOf(checks: unknown): Readiness {
  const rec = (checks ?? {}) as Rec;
  const n = (v: unknown): number => Math.max(0, Math.trunc(Number(v) || 0));
  const fail = n(rec.fail), warn = n(rec.warn);
  const level: ReadinessLevel = fail > 0 ? 'blocked' : warn > 0 ? 'warn' : 'ready';
  const detail = fail > 0 ? `FAIL ${fail}` : warn > 0 ? `WARN ${warn}` : '';
  return { level, fail, warn, label: detail ? `${READY_LABEL[level]} · ${detail}` : READY_LABEL[level] };
}

/** 徽标 + 深链（role=link 的 span：卡片本身是 `<a>`，内嵌锚会被浏览器隐式闭合）。 */
export function readinessBadgeHtml(article: string, checks: unknown): string {
  const href = editorialHref(article);
  if (!href) return '';
  const r = readinessOf(checks);
  return `<span class="cf-ready ${r.level}" data-cf-ready="${escHtml(article)}">${escHtml(r.label)}</span>` +
    `<span class="cf-editorial" role="link" tabindex="0" data-cf-goto="${escHtml(href)}" title="进入同屏审改台">同屏审改 →</span>`;
}

/** `#article?path=<enc>&tab=…` → 文章相对路径（发布队列卡片 href 反解）。 */
export function pathFromHash(href: string): string {
  const raw = String(href ?? '');
  const at = raw.indexOf('?');
  return at < 0 ? '' : (new URLSearchParams(raw.slice(at + 1)).get('path') ?? '').trim();
}

/** `#article-list` 卡片 / `#pub-rows` 行的徽标注入 + 「同屏审改」深链委托。 */
export function mountPublishReadiness(): PublishHandle {
  let index = new Map<string, Rec>();
  const cleanups: Array<() => void> = [];

  const absorb = (rows: unknown): void => {
    if (!Array.isArray(rows)) return;
    index = new Map<string, Rec>();
    for (const row of rows) {
      const rec = (row ?? {}) as Rec;
      const path = String(rec.path ?? '');
      if (path) index.set(path, rec);
    }
  };

  const decorate = (): void => {
    const hosts = document.querySelectorAll<HTMLElement>('#article-list .article-card, #pub-rows .pub-row');
    for (const host of Array.from(hosts)) {
      if (host.querySelector('[data-cf-ready]')) continue;
      const path = pathFromHash(host.getAttribute('href') ?? '');
      const row = path ? index.get(path) : undefined;
      if (!row) continue;
      (host.querySelector('.qcard-foot') ?? host)
        .insertAdjacentHTML('beforeend', readinessBadgeHtml(path, row.checks));
    }
  };

  const go = (ev: Event): void => {
    const link = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-cf-goto]');
    if (!link) return;
    ev.preventDefault();
    ev.stopPropagation();
    const href = link.getAttribute('data-cf-goto') ?? '';
    if (href) window.location.hash = href.replace(/^#/, '');
  };
  const onKey = (ev: KeyboardEvent): void => {
    if (ev.key === 'Enter' || ev.key === ' ') go(ev);
  };

  for (const sel of ['#article-list', '#pub-rows']) {
    const host = q(sel);
    if (!host) continue;
    const mo = new MutationObserver(decorate);
    mo.observe(host, { childList: true, subtree: true });
    cleanups.push(() => mo.disconnect());
  }
  const view = q('#view-publish');
  if (view) {
    view.addEventListener('click', go);
    view.addEventListener('keydown', onKey);
    cleanups.push(() => {
      view.removeEventListener('click', go);
      view.removeEventListener('keydown', onKey);
    });
  }

  return {
    refresh: () => {
      const rows = (window as unknown as { state?: { articles?: unknown[] } }).state?.articles;
      if (Array.isArray(rows) && rows.length) {
        absorb(rows);
        decorate();
        return;
      }
      void getJSON<{ articles?: unknown[] }>('/api/articles').then((res) => {
        absorb(res.articles);
        decorate();
      }).catch(() => undefined);
    },
    destroy: () => {
      for (const fn of cleanups) fn();
      cleanups.length = 0;
    },
  };
}
