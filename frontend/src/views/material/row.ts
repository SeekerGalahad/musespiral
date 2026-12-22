/**
 * `#material` 多态资产渲染器（方案 B §4.3.B）：
 * - `card`（默认）：168px 舒适卡片，显式 Checkbox + 设定/来源徽章 + 星标 + 干净摘要
 * - `compact`：64px 紧凑行，首行护标题（`flex:1` + 至多 1 枚徽章），《书名》置次行前导
 * - `gallery`：4:3 视觉画廊格（图片大缩略图 + 视频时长角标）
 * - 自动剥离 HTML 广告与 YAML frontmatter 噪音，杜绝脏数据裸露
 */

import { escHtml } from '../../core/dom';
import type { MaterialItem } from './api';
import { formatSourceLabel, isStoryBibleItem, stripPreviewNoise } from './sanitize';
import type { BookGroupEntry, DisplayEntry, MaterialViewMode } from './store';

export const TYPE_LABELS: Record<string, string> = {
  text: '文档',
  image: '图片',
  video: '视频',
  link: '链接',
  radar_signal: '雷达',
  crawled: '抓取',
  derived: '衍生',
};

const TYPE_ICONS: Record<string, string> = {
  text: '📄',
  image: '🖼',
  video: '🎬',
  link: '🔗',
  radar_signal: '📡',
  crawled: '🌐',
  derived: '✦',
};

export function previewSnippet(m: MaterialItem, maxChars = 120): string {
  const raw = m.payload?.excerpt || m.payload?.text || m.payload?.meta?.summary || m.origin?.title || m.origin?.uri || m.id;
  return stripPreviewNoise(raw, maxChars);
}

function shortDate(iso?: string): string {
  if (!iso) return '';
  return String(iso).replace('T', ' ').slice(5, 16);
}

function compactDate(iso?: string): string {
  if (!iso) return '';
  return String(iso).replace('T', ' ').slice(5, 10);
}

/** 模式 A（默认）：168px 定高舒适卡片（Checkbox / 设定徽章 / 星标 / 2行干净摘要 / 底栏）。 */
export function renderMaterialCard(
  m: MaterialItem,
  opts: { selected?: boolean; active?: boolean; focused?: boolean } = {},
): string {
  const tri = m.triage ?? {};
  const origin = m.origin ?? {};
  const book = m.payload?.meta?.book;
  const starred = Boolean(tri.starred);
  const read = Boolean(tri.read);
  const bible = isStoryBibleItem(m);
  const id = escHtml(m.id);
  const title = escHtml(m.title || origin.title || origin.uri || m.id);
  const prev = escHtml(previewSnippet(m, 110));
  const srcLabel = formatSourceLabel(origin.source_id);
  const badgeHtml = bible
    ? `<span class="ms-mat2-badge is-bible">设定${book?.name ? ` · ${escHtml(String(book.name).slice(0, 6))}` : ''}</span>`
    : `<span class="ms-mat2-badge">${escHtml(srcLabel)}</span>`;
  const bookLead = book?.name ? `<span class="ms-mat2-book-lead">《${escHtml(String(book.name).slice(0, 12))}》</span>` : '';
  const tagsHtml = (tri.tags ?? [])
    .slice(0, 2)
    .map((t) => `<span class="ms-mat2-tag-mini">#${escHtml(t)}</span>`)
    .join('');
  const rightFoot = `${m.score != null ? `${m.score}分 · ` : ''}${compactDate(m.fetched_at)}`;
  const cls = [
    'ms-mat2-card',
    read ? 'is-read' : 'is-unread',
    opts.selected ? 'is-selected' : '',
    opts.active ? 'is-active' : '',
    opts.focused ? 'is-focused' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    `<article class="${cls}" data-mid="${id}" role="listitem">` +
    `<div class="ms-mat2-card-head">` +
    `<div class="ms-mat2-card-head-l">` +
    `<input type="checkbox" class="ms-mat2-chk" data-m2-act="pick" data-mid="${id}"${opts.selected ? ' checked' : ''} aria-label="选择 ${title}">` +
    badgeHtml +
    `</div>` +
    `<button type="button" class="ms-mat2-star${starred ? ' on' : ''}" data-m2-act="star" data-mid="${id}" aria-label="${starred ? '取消收藏' : '收藏'}">${starred ? '★' : '☆'}</button>` +
    `</div>` +
    `<div class="ms-mat2-card-body" data-m2-act="open" data-mid="${id}">` +
    `<div class="ms-mat2-card-title">${read ? '' : '<span class="ms-mat2-dot-unread" aria-hidden="true"></span>'}${title}</div>` +
    `<div class="ms-mat2-card-prev">${bookLead}${prev}</div>` +
    `</div>` +
    `<div class="ms-mat2-card-foot">` +
    `<span class="ms-mat2-card-tags">${tagsHtml || escHtml(TYPE_LABELS[m.type] || m.type)}</span>` +
    `<span>${escHtml(rightFoot)}</span>` +
    `</div>` +
    `</article>`
  );
}

/** 模式 B：64px 紧凑分诊行（空间分槽：护标题 `flex:1` + 显式 Checkbox + hover 快操作）。 */
export function renderMaterialRow(
  m: MaterialItem,
  opts: { selected?: boolean; active?: boolean; nested?: boolean; focused?: boolean } = {},
): string {
  const tri = m.triage ?? {};
  const origin = m.origin ?? {};
  const book = m.payload?.meta?.book;
  const starred = Boolean(tri.starred);
  const read = Boolean(tri.read);
  const bible = isStoryBibleItem(m);
  const id = escHtml(m.id);
  const title = escHtml(m.title || origin.title || origin.uri || m.id);
  const prev = escHtml(previewSnippet(m, 120));
  const srcLabel = formatSourceLabel(origin.source_id);
  const timePart = shortDate(m.fetched_at);
  const topBadge = bible
    ? '<span class="ms-mat2-badge is-bible">设定</span>'
    : m.score != null && m.score >= 85
      ? `<span class="ms-mat2-badge is-score">${m.score}分</span>`
      : '';
  const bookLead = book?.name ? `<span class="ms-mat2-book-lead">《${escHtml(String(book.name).slice(0, 12))}》</span>` : '';

  const classes = [
    'ms-mat2-row',
    read ? 'is-read' : 'is-unread',
    opts.selected ? 'is-selected' : '',
    opts.active ? 'is-active' : '',
    opts.nested ? 'is-nested' : '',
    opts.focused ? 'is-focused' : '',
  ]
    .filter(Boolean)
    .join(' ');

  const mediaHtml =
    m.type === 'image'
      ? `<img class="ms-mat2-thumb" loading="lazy" src="/api/materials/file?id=${encodeURIComponent(m.id)}&variant=thumb" alt="" data-m2-act="lightbox" data-mid="${id}">`
      : `<span class="ms-mat2-ico" aria-hidden="true">${TYPE_ICONS[m.type] || '📄'}</span>`;

  return (
    `<article class="${classes}" data-mid="${id}" role="listitem">` +
    `<input type="checkbox" class="ms-mat2-chk" data-m2-act="pick" data-mid="${id}"${opts.selected ? ' checked' : ''} aria-label="选择 ${title}">` +
    `<button type="button" class="ms-mat2-star${starred ? ' on' : ''}" data-m2-act="star" data-mid="${id}" aria-label="${starred ? '取消收藏' : '收藏'}">${starred ? '★' : '☆'}</button>` +
    mediaHtml +
    `<div class="ms-mat2-main" data-m2-act="open" data-mid="${id}">` +
    `<div class="ms-mat2-row-top">${read ? '' : '<span class="ms-mat2-dot-unread" aria-hidden="true"></span>'}<span class="ms-mat2-title">${title}</span>${topBadge}</div>` +
    `<div class="ms-mat2-prev">${bookLead}${prev}</div>` +
    `</div>` +
    `<div class="ms-mat2-row-r">` +
    `<span class="ms-mat2-meta">${escHtml(`${srcLabel}${timePart ? ` · ${timePart}` : ''}`)}</span>` +
    `<span class="ms-mat2-row-ops">` +
    `<button type="button" class="ms-mat2-read" data-m2-act="read" data-mid="${id}">${read ? '已读' : '未读'}</button>` +
    `<button type="button" class="ms-mat2-more" data-m2-act="more" data-mid="${id}" aria-label="更多操作">⋯</button>` +
    `</span>` +
    `</div>` +
    `</article>`
  );
}

/** 模式 C：4:3 视觉画廊格（图片高清缩略图 + 视频时长角标 + 文本兜底紧凑样式）。 */
export function renderGalleryTile(
  m: MaterialItem,
  opts: { selected?: boolean; active?: boolean; focused?: boolean } = {},
): string {
  const origin = m.origin ?? {};
  const meta = m.payload?.meta ?? {};
  const id = escHtml(m.id);
  const title = escHtml(m.title || origin.title || m.id);
  const dur = meta.duration_text ? `<span class="ms-mat2-gal-dur">▶ ${escHtml(meta.duration_text)}</span>` : '';
  const mediaBody =
    m.type === 'image'
      ? `<img class="ms-mat2-gal-img" loading="lazy" src="/api/materials/file?id=${encodeURIComponent(m.id)}&variant=thumb" alt="${title}">`
      : `<div class="ms-mat2-gal-ph">${TYPE_ICONS[m.type] || '📄'}<span>${escHtml(TYPE_LABELS[m.type] || m.type)}</span></div>`;

  const cls = [
    'ms-mat2-gal',
    opts.selected ? 'is-selected' : '',
    opts.active ? 'is-active' : '',
    opts.focused ? 'is-focused' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    `<article class="${cls}" data-mid="${id}" role="listitem">` +
    `<div class="ms-mat2-gal-box" data-m2-act="${m.type === 'image' ? 'lightbox' : 'open'}" data-mid="${id}">` +
    `<input type="checkbox" class="ms-mat2-chk ms-mat2-gal-chk" data-m2-act="pick" data-mid="${id}"${opts.selected ? ' checked' : ''} aria-label="选择 ${title}">` +
    mediaBody +
    dur +
    `</div>` +
    `<div class="ms-mat2-gal-meta" data-m2-act="open" data-mid="${id}">` +
    `<div class="ms-mat2-gal-t">${title}</div>` +
    `<div class="ms-mat2-gal-s">${escHtml(formatSourceLabel(origin.source_id))} · ${escHtml(compactDate(m.fetched_at))}</div>` +
    `</div>` +
    `</article>`
  );
}

export function renderBookGroupRow(group: BookGroupEntry): string {
  const bk = escHtml(group.bookName);
  const metaParts = [
    `${group.count} 条`,
    group.unreadCount > 0 ? `未读 ${group.unreadCount}` : '',
    group.distilledCount > 0 ? `已提炼 ${group.distilledCount}` : '',
    group.author || '',
  ].filter(Boolean);

  return (
    `<article class="ms-mat2-row ms-mat2-book-row${group.expanded ? ' is-expanded' : ''}" data-book-group="${bk}" role="listitem">` +
    `<span class="ms-mat2-ico" aria-hidden="true">📚</span>` +
    `<div class="ms-mat2-main" data-m2-act="toggle-book" data-book="${bk}">` +
    `<div class="ms-mat2-title">《${bk}》</div>` +
    `<div class="ms-mat2-meta">${escHtml(metaParts.join(' · '))}</div>` +
    `</div>` +
    `<button type="button" class="btn btn-ghost ms-mat2-bk-btn" data-m2-act="toggle-book" data-book="${bk}">${group.expanded ? '收起 ▴' : '展开 ▾'}</button>` +
    `<a class="btn btn-ghost ms-mat2-bk-btn" href="#books?search=${encodeURIComponent(group.bookName)}">去书架</a>` +
    `</article>`
  );
}

export function renderDisplayEntry(
  entry: DisplayEntry,
  ctx: { selectedSet: ReadonlySet<string>; drawerId: string; focusId: string; viewMode?: MaterialViewMode },
): string {
  if (entry.kind === 'book_group') {
    return renderBookGroupRow(entry);
  }
  const opts = {
    selected: ctx.selectedSet.has(entry.item.id),
    active: ctx.drawerId === entry.item.id,
    nested: Boolean(entry.nestedUnderBook),
    focused: ctx.focusId === entry.item.id,
  };
  if (ctx.viewMode === 'gallery') return renderGalleryTile(entry.item, opts);
  if (ctx.viewMode === 'compact') return renderMaterialRow(entry.item, opts);
  return renderMaterialCard(entry.item, opts);
}

export function renderSkeletonRows(count = 6): string {
  const rows: string[] = [];
  for (let i = 0; i < count; i += 1) {
    rows.push(
      '<div class="ms-mat2-skel-row" aria-hidden="true">' +
      '<div class="ms-mat2-skel-line w60"></div>' +
      '<div class="ms-mat2-skel-line w85"></div>' +
      '</div>',
    );
  }
  return rows.join('');
}

export function renderSkeletonCards(count = 6): string {
  const cards: string[] = [];
  for (let i = 0; i < count; i += 1) {
    cards.push(
      '<div class="ms-mat2-skel-card" aria-hidden="true">' +
      '<div class="ms-mat2-skel-line w40"></div>' +
      '<div class="ms-mat2-skel-line w85"></div>' +
      '<div class="ms-mat2-skel-line w60"></div>' +
      '</div>',
    );
  }
  return `<div class="ms-mat2-skel-grid">${cards.join('')}</div>`;
}
