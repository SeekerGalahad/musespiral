/**
 * `#material` 左侧 4 段式创作心智导航轨（方案 B §4.2）：
 * 1. 分诊收件箱（待分诊排除静态 kb / 全部资产 / ★ 精选收藏 / ⚠ 低置信）
 * 2. 创作域（书籍与设定集 / 知识库档案 / 视觉与视频 / 雷达与网页 / 灵感与衍生）
 * 3. 手工集合（含色点 + 已删提示 + 新建入口）
 * 4. 按来源与标签（默认折叠 + 友好中文名映射）
 */

import { escHtml } from '../../core/dom';
import type { MaterialFacetsResponse } from './api';
import { formatSourceLabel } from './sanitize';
import { resolveTriageUnread, type MaterialDomain, type MaterialFilterState } from './store';

const DOMAIN_ITEMS: ReadonlyArray<{ id: Exclude<MaterialDomain, ''>; icon: string; label: string }> = [
  { id: 'books_bible', icon: '📚', label: '书籍与设定集' },
  { id: 'kb', icon: '📄', label: '知识库档案' },
  { id: 'media', icon: '🖼', label: '视觉与视频' },
  { id: 'radar', icon: '📡', label: '雷达与网页' },
  { id: 'spark', icon: '✦', label: '灵感与衍生' },
];

function navItem(active: boolean, attrs: string, labelHtml: string, count?: number | null): string {
  return (
    `<button type="button" class="ms-mat2-rail-item${active ? ' is-active' : ''}" ${attrs}>` +
    `<span class="ms-mat2-rail-label">${labelHtml}</span>` +
    (count != null ? `<span class="ms-mat2-rail-count">${count}</span>` : '') +
    `</button>`
  );
}

export function syncGlobalUnreadBadge(triageUnreadCount: number): void {
  if (typeof document === 'undefined') return;
  const badge = document.getElementById('nav-badge-material');
  if (!badge) return;
  badge.hidden = !(triageUnreadCount > 0);
  badge.textContent = triageUnreadCount > 0 ? String(triageUnreadCount) : '';
}

export function renderMaterialRailHtml(
  facets: MaterialFacetsResponse | null,
  filter: MaterialFilterState,
  opts: { loading?: boolean; error?: string; showAllSources?: boolean; showAllTags?: boolean } = {},
): string {
  if (opts.error && !facets) {
    return (
      `<div class="ms-mat2-rail-err" role="alert">` +
      `<p>左轨聚合加载失败：${escHtml(opts.error)}</p>` +
      `<button type="button" class="btn btn-ghost" data-m2-rail="retry-facets">重试</button>` +
      `</div>`
    );
  }

  if (!facets) {
    return (
      '<div class="ms-mat2-rail-skel" aria-hidden="true">' +
      '<div class="ms-mat2-skel-line w60"></div>' +
      '<div class="ms-mat2-skel-line w85"></div>' +
      '<div class="ms-mat2-skel-line w60"></div>' +
      '<div class="ms-mat2-skel-line w85"></div>' +
      '</div>'
    );
  }

  const c = facets.counts;
  const triageN = resolveTriageUnread(facets);
  const noFacet = !filter.src && !filter.domain && !filter.coll && !filter.tag && !filter.spark && !filter.lowConf;

  const inboxHtml = [
    navItem(noFacet && filter.tab === 'inbox', 'data-m2-rail="tab" data-val="inbox"', '● 待分诊', triageN),
    navItem(noFacet && filter.tab === 'all', 'data-m2-rail="all"', '▤ 全部资产', facets.total),
    navItem(filter.tab === 'starred', 'data-m2-rail="tab" data-val="starred"', '★ 精选收藏', c.starred),
    ...(c.low_conf > 0 || filter.lowConf
      ? [navItem(filter.lowConf, 'data-m2-rail="lowconf"', '⚠ 低置信', c.low_conf)]
      : []),
  ].join('');

  const byDom = facets.by_domain ?? {};
  const domainHtml = DOMAIN_ITEMS.map((d) =>
    navItem(
      filter.domain === d.id,
      `data-m2-rail="domain" data-val="${d.id}"`,
      `${d.icon} ${d.label}`,
      typeof byDom[d.id] === 'number' ? byDom[d.id] : null,
    ),
  ).join('');

  const collections = facets.collections ?? [];
  const collItemsHtml = collections.length
    ? collections
        .map((col) => {
          const delHint =
            col.deleted_member_count > 0
              ? ` <span class="ms-mat2-del-hint">（含 ${col.deleted_member_count} 已删）</span>`
              : '';
          const dot = `<i class="ms-mat2-dot" style="background:var(--${escHtml(col.color || 'indigo')},var(--ink-2))"></i>`;
          return navItem(
            filter.coll === col.id,
            `data-m2-rail="coll" data-val="${escHtml(col.id)}"`,
            `${dot}${escHtml(col.name)}${delHint}`,
            col.active_member_count,
          );
        })
        .join('')
    : '<p class="ms-mat2-rail-empty">暂无手工集合</p>';

  const allSources = facets.by_source ?? [];
  const srcVisible = opts.showAllSources ? allSources : allSources.slice(0, 6);
  const srcItemsHtml = srcVisible.length
    ? srcVisible
        .map((s) =>
          navItem(
            filter.src === s.id,
            `data-m2-rail="src" data-val="${escHtml(s.id)}"`,
            `${escHtml(formatSourceLabel(s.id, s.label))}${s.unread > 0 ? ` <small class="ms-mat2-sub-n">(${s.unread}未读)</small>` : ''}`,
            s.count,
          ),
        )
        .join('') +
      (allSources.length > 6 && !opts.showAllSources
        ? `<button type="button" class="ms-mat2-rail-more" data-m2-rail="more-src">展开全部 ${allSources.length} 个来源</button>`
        : '')
    : '<p class="ms-mat2-rail-empty">暂无来源</p>';

  const allTags = facets.tags ?? [];
  const tagVisible = opts.showAllTags ? allTags.slice(0, 24) : allTags.slice(0, 6);
  const tagHtml = allTags.length
    ? `<details class="ms-mat2-rail-fold"${filter.tag ? ' open' : ''}>` +
      `<summary><span>按标签 (${allTags.length})</span><span>▾</span></summary>` +
      `<div class="ms-mat2-rail-group">` +
      tagVisible
        .map((t) =>
          navItem(
            filter.tag === t.name,
            `data-m2-rail="tag" data-val="${escHtml(t.name)}"`,
            `#${escHtml(t.name)}`,
            t.count,
          ),
        )
        .join('') +
      (allTags.length > 6 && !opts.showAllTags
        ? `<button type="button" class="ms-mat2-rail-more" data-m2-rail="more-tag">展开更多标签</button>`
        : '') +
      `</div></details>`
    : '';

  return (
    `<div class="ms-mat2-rail-cap">分诊收件箱</div><div class="ms-mat2-rail-group">${inboxHtml}</div>` +
    `<div class="ms-mat2-rail-cap">创作域</div><div class="ms-mat2-rail-group">${domainHtml}</div>` +
    `<div class="ms-mat2-rail-cap">手工集合<button type="button" class="ms-mat2-rail-new" data-m2-rail="new-coll">+ 新建</button></div>` +
    `<div class="ms-mat2-rail-group">${collItemsHtml}</div>` +
    `<details class="ms-mat2-rail-fold"${filter.src ? ' open' : ''}>` +
    `<summary><span>按来源 (${allSources.length})</span><span>▾</span></summary>` +
    `<div class="ms-mat2-rail-group">${srcItemsHtml}</div></details>` +
    tagHtml
  );
}
