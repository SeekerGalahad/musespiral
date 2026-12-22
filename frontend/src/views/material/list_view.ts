/**
 * `#material` 主视图壳模板、筛选芯片、列表快照渲染与右键菜单纯模块（Wave 3 拆出）。
 */

import { escHtml } from '../../core/dom';
import type { MaterialItem } from './api';
import { renderMaterialRailHtml } from './rail';
import { renderSkeletonCards, renderSkeletonRows } from './row';
import { formatSourceLabel } from './sanitize';
import {
  buildDisplayEntries,
  type DisplayEntry,
  type MaterialDomain,
  type MaterialFilterState,
  type MaterialStoreSnapshot,
  type MaterialTab,
} from './store';
import type { VirtualListHandle } from './virtual_list';

export const DOMAIN_TITLES: Record<Exclude<MaterialDomain, ''>, string> = {
  books_bible: '书籍与设定集',
  kb: '知识库档案',
  media: '视觉与视频',
  radar: '雷达与网页',
  spark: '灵感与衍生',
};

export function buildFilterChips(f: MaterialFilterState, collName?: string): Array<{ key: string; label: string }> {
  const chips: Array<{ key: string; label: string }> = [];
  if (f.domain) chips.push({ key: 'domain', label: `域: ${DOMAIN_TITLES[f.domain] || f.domain}` });
  if (f.coll) chips.push({ key: 'coll', label: `集合: ${collName || f.coll}` });
  if (f.src) chips.push({ key: 'src', label: `来源: ${formatSourceLabel(f.src)}` });
  if (f.tag) chips.push({ key: 'tag', label: `#${f.tag}` });
  if (f.type) chips.push({ key: 'type', label: `类型: ${f.type}` });
  if (f.spark) chips.push({ key: 'spark', label: '灵感速记' });
  if (f.lowConf) chips.push({ key: 'lowConf', label: '低置信' });
  if (f.query.trim()) chips.push({ key: 'query', label: `搜索: ${f.query.trim()}` });
  return chips;
}

export function buildMaterialShellHtml(): string {
  return (
    `<header class="ms-mat2-cmd">` +
    `<div class="ms-mat2-cmd-l">` +
    `<button type="button" class="btn btn-ghost ms-mat2-rail-tog" data-m2-top="toggle-rail" title="收起/展开筛选轨 ([)">☰</button>` +
    `<span class="ms-mat2-scope-t" data-m2-scope-t>待分诊</span>` +
    `<span class="ms-mat2-sub" data-m2-sub>加载中…</span>` +
    `<button type="button" class="btn btn-ghost ms-mat2-kbd-btn" data-m2-top="kbd" title="键盘分诊快捷键">?</button>` +
    `</div>` +
    `<div class="ms-mat2-omni">` +
    `<span class="ms-mat2-omni-ico" aria-hidden="true">⌕</span>` +
    `<input id="mat2-search" class="ms-mat2-search" type="search" placeholder="搜索标题、正文或 #标签（按 / 聚焦）…" autocomplete="off" data-m2-search>` +
    `<div class="ms-mat2-smode" role="group" aria-label="检索模式">` +
    `<button type="button" class="chip is-active" data-m2-sm="auto">自动</button>` +
    `<button type="button" class="chip" data-m2-sm="keyword">关键词</button>` +
    `<button type="button" class="chip" data-m2-sm="semantic">语义</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-mat2-cmd-r">` +
    `<button type="button" class="btn btn-primary" data-m2-top="ingest">立即采集</button>` +
    `<button type="button" class="btn" data-m2-top="import-toggle">+ 导入 ▾</button>` +
    `<div class="ms-mat2-import-pop" data-m2-import-pop hidden>` +
    `<button type="button" data-m2-top="upload">↑ 上传本地文件（支持拖放）</button>` +
    `<button type="button" data-m2-top="video">🎬 登记视频链接</button>` +
    `<button type="button" data-m2-top="spark">✦ 快速灵感速记</button>` +
    `</div>` +
    `<input type="file" hidden multiple data-m2-file-in accept=".png,.jpg,.jpeg,.gif,.webp,.pdf,.docx,.epub,.md,.markdown,.txt">` +
    `</div>` +
    `</header>` +
    `<div class="ms-mat2-grid" data-m2-grid>` +
    `<aside class="ms-mat2-rail" aria-label="素材筛选导航" data-m2-rail-host></aside>` +
    `<section class="ms-mat2-center" aria-label="素材列表工作区">` +
    `<div class="ms-mat2-subbar">` +
    `<div class="ms-mat2-subbar-l">` +
    `<input type="checkbox" class="ms-mat2-chk" data-m2-sel-all aria-label="全选当前列表" title="全选当前列表">` +
    `<div class="ms-mat2-mode" role="group" aria-label="视图模式">` +
    `<button type="button" class="chip is-active" data-m2-vmode="card">卡片</button>` +
    `<button type="button" class="chip" data-m2-vmode="compact">列表</button>` +
    `<button type="button" class="chip" data-m2-vmode="gallery">画廊</button>` +
    `<button type="button" class="chip" data-m2-vmode="books">按书</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-mat2-subbar-r">` +
    `<select class="input ms-mat2-sel" aria-label="按类型筛选" data-m2-type>` +
    `<option value="">全部类型</option>` +
    `<option value="text">文档</option>` +
    `<option value="image">图片</option>` +
    `<option value="video">视频</option>` +
    `<option value="link">链接</option>` +
    `<option value="radar_signal">雷达</option>` +
    `<option value="crawled">抓取</option>` +
    `<option value="derived">衍生</option>` +
    `</select>` +
    `<select class="input ms-mat2-sel" aria-label="排序方式" data-m2-sort>` +
    `<option value="recent">按最新</option>` +
    `<option value="score">按高分</option>` +
    `<option value="relevance">按相关度</option>` +
    `<option value="time">按时间</option>` +
    `<option value="title">按标题</option>` +
    `</select>` +
    `<span class="ms-mat2-pos" data-m2-pos></span>` +
    `</div>` +
    `</div>` +
    `<div class="ms-mat2-chips" data-m2-chips hidden></div>` +
    `<div class="ms-mat2-shint" data-m2-shint hidden></div>` +
    `<div class="ms-mat2-upload-tray" data-m2-upload-tray hidden></div>` +
    `<div class="ms-mat2-stage">` +
    `<div class="ms-mat2-skel" data-m2-skel hidden></div>` +
    `<div class="ms-mat2-err" data-m2-err hidden></div>` +
    `<div class="ms-mat2-empty" data-m2-empty hidden></div>` +
    `<div class="ms-mat2-vlist-host" role="list" data-m2-vlist></div>` +
    `<div class="ms-mat2-books-host" data-m2-books hidden></div>` +
    `</div>` +
    `<div class="ms-mat2-selbar" data-m2-selbar hidden>` +
    `<span class="ms-mat2-selbar-n" data-m2-sel-count>已选 0 条</span>` +
    `<div class="ms-mat2-acts">` +
    `<button type="button" class="btn btn-primary" data-m2-sel="synth">✦ AI 综合</button>` +
    `<button type="button" class="btn" data-m2-sel="pipe">⚡ 流水线</button>` +
    `<button type="button" class="btn" data-m2-sel="tray">🧺 创作篮</button>` +
    `<button type="button" class="btn" data-m2-sel="read">✓ 标已读</button>` +
    `<button type="button" class="btn ms-mat2-danger" data-m2-sel="delete">删除</button>` +
    `<button type="button" class="btn btn-ghost" data-m2-sel="clear">取消</button>` +
    `</div>` +
    `</div>` +
    `</section>` +
    `<aside class="ms-mat2-drawer" aria-label="素材详情" data-m2-drawer hidden></aside>` +
    `</div>` +
    `<div class="ms-mat2-menu" role="menu" data-m2-menu hidden></div>` +
    `<div class="ms-mat2-modal-ov" data-m2-kbd-modal hidden>` +
    `<div class="ms-mat2-modal" role="dialog" aria-modal="true" aria-label="键盘快捷键">` +
    `<div class="ms-mat2-dhead-top"><strong>素材库键盘分诊快捷键</strong>` +
    `<button type="button" class="btn btn-ghost" data-m2-kbd-close>✕</button></div>` +
    `<div class="ms-mat2-kbd-grid">` +
    `<div><span>聚焦搜索</span><kbd>/</kbd></div><div><span>上下移动</span><kbd>J / K</kbd></div>` +
    `<div><span>开/关精读</span><kbd>Space</kbd></div><div><span>勾选切换</span><kbd>X</kbd></div>` +
    `<div><span>收藏切换</span><kbd>S</kbd></div><div><span>已读切换</span><kbd>E</kbd></div>` +
    `<div><span>放创作篮</span><kbd>B</kbd></div><div><span>宽屏精读</span><kbd>W</kbd></div>` +
    `<div><span>折叠左轨</span><kbd>[</kbd></div><div><span>退出抽屉/多选</span><kbd>Esc</kbd></div>` +
    `</div></div></div>`
  );
}

export interface MaterialListDomRefs {
  root: HTMLElement;
  scopeTitleEl: HTMLElement;
  subEl: HTMLElement;
  posEl: HTMLElement;
  gridEl: HTMLElement;
  railEl: HTMLElement;
  searchEl: HTMLInputElement;
  typeEl: HTMLSelectElement;
  sortEl: HTMLSelectElement;
  selAllEl: HTMLInputElement;
  chipsEl: HTMLElement;
  shintEl: HTMLElement;
  selBarEl: HTMLElement;
  selCountEl: HTMLElement;
  skelEl: HTMLElement;
  errEl: HTMLElement;
  emptyEl: HTMLElement;
  vlistHost: HTMLElement;
  booksHost: HTMLElement;
}

export interface MaterialListRenderFlags {
  railCollapsed: boolean;
  wideFolio: boolean;
  showAllSources: boolean;
  showAllTags: boolean;
  batchDeleteArmed: boolean;
}

export function renderMaterialSnapshot(
  snap: MaterialStoreSnapshot,
  dom: MaterialListDomRefs,
  vlist: VirtualListHandle<DisplayEntry>,
  flags: MaterialListRenderFlags,
): void {
  const { filter } = snap;
  const totalShown = snap.facets ? snap.facets.total : snap.total;
  const revTag = snap.revalidatingList ? ' · 更新中…' : '';

  const tabLabelMap: Record<MaterialTab, string> = {
    inbox: '待分诊收件箱',
    all: '全部资产',
    starred: '精选收藏',
    unread: '全部未读',
    hiunread: '高分未读',
    derived: '衍生素材',
    revisit: '待重温',
  };
  const collName = filter.coll ? snap.facets?.collections.find((c) => c.id === filter.coll)?.name : undefined;
  dom.scopeTitleEl.textContent = filter.domain
    ? DOMAIN_TITLES[filter.domain]
    : collName
      ? `集合 · ${collName}`
      : filter.src
        ? `来源 · ${formatSourceLabel(filter.src)}`
        : filter.tag
          ? `#${filter.tag}`
          : tabLabelMap[filter.tab];
  dom.subEl.textContent =
    filter.viewMode === 'books' ? `按书工作台${revTag}` : `${snap.total || totalShown} 条${revTag}`;
  dom.posEl.textContent =
    filter.viewMode === 'books' ? '' : `已载 ${snap.items.length} / ${snap.total || totalShown}`;

  dom.root.querySelectorAll<HTMLElement>('[data-m2-vmode]').forEach((b) => {
    b.classList.toggle('is-active', b.getAttribute('data-m2-vmode') === filter.viewMode);
  });
  dom.root.querySelectorAll<HTMLElement>('[data-m2-sm]').forEach((b) => {
    b.classList.toggle('is-active', b.getAttribute('data-m2-sm') === filter.searchMode);
  });
  if (dom.searchEl.value !== filter.query) dom.searchEl.value = filter.query;
  if (dom.typeEl.value !== filter.type) dom.typeEl.value = filter.type;
  if (dom.sortEl.value !== filter.sort) dom.sortEl.value = filter.sort;

  const chips = buildFilterChips(filter, collName);
  if (chips.length) {
    dom.chipsEl.hidden = false;
    dom.chipsEl.innerHTML =
      chips
        .map(
          (c) =>
            `<span class="ms-mat2-chip">${escHtml(c.label)}` +
            `<button type="button" data-m2-chip-rm="${escHtml(c.key)}" aria-label="移除筛选">×</button></span>`,
        )
        .join('') +
      `<button type="button" class="btn btn-ghost ms-mat2-chip-clear" data-m2-chip-rm="all">清空全部</button>`;
  } else {
    dom.chipsEl.hidden = true;
    dom.chipsEl.innerHTML = '';
  }

  if (snap.searchHint) {
    dom.shintEl.hidden = false;
    dom.shintEl.textContent = snap.searchHint;
  } else {
    dom.shintEl.hidden = true;
    dom.shintEl.textContent = '';
  }

  const selSet = new Set(snap.selectedIds);
  dom.selAllEl.checked = snap.items.length > 0 && snap.items.every((m) => selSet.has(m.id));
  dom.selAllEl.indeterminate = !dom.selAllEl.checked && snap.items.some((m) => selSet.has(m.id));

  const selN = snap.selectedIds.length;
  dom.selBarEl.hidden = selN === 0;
  dom.selCountEl.textContent = `已选 ${selN} 条`;
  const delBtn = dom.selBarEl.querySelector<HTMLElement>('[data-m2-sel="delete"]');
  if (delBtn) delBtn.textContent = flags.batchDeleteArmed ? `确认删除 (${selN})` : '删除';

  dom.railEl.innerHTML = renderMaterialRailHtml(snap.facets, filter, {
    loading: snap.loadingFacets,
    error: snap.facetsError,
    showAllSources: flags.showAllSources,
    showAllTags: flags.showAllTags,
  });

  dom.gridEl.classList.toggle('has-drawer', Boolean(snap.drawerId));
  dom.gridEl.classList.toggle('is-rail-collapsed', flags.railCollapsed);
  dom.gridEl.classList.toggle('is-wide-folio', Boolean(snap.drawerId) && flags.wideFolio);

  if (filter.viewMode === 'books') {
    dom.skelEl.hidden = true;
    dom.errEl.hidden = true;
    dom.emptyEl.hidden = true;
    dom.vlistHost.hidden = true;
    dom.booksHost.hidden = false;
    return;
  }
  dom.booksHost.hidden = true;

  if (snap.loadingList && snap.items.length === 0) {
    dom.skelEl.hidden = false;
    dom.skelEl.innerHTML = filter.viewMode === 'compact' ? renderSkeletonRows(8) : renderSkeletonCards(6);
    dom.errEl.hidden = true;
    dom.emptyEl.hidden = true;
    dom.vlistHost.hidden = true;
    return;
  }
  dom.skelEl.hidden = true;

  if (snap.listError && snap.items.length === 0) {
    dom.errEl.hidden = false;
    dom.errEl.innerHTML =
      `<p>素材列表加载失败：${escHtml(snap.listError)}</p>` +
      `<button type="button" class="btn btn-primary" data-m2-retry="list">重试</button>`;
    dom.emptyEl.hidden = true;
    dom.vlistHost.hidden = true;
    return;
  }
  dom.errEl.hidden = true;

  const entries = buildDisplayEntries(snap.items, filter.viewMode, new Set(snap.expandedBooks));
  if (entries.length === 0) {
    dom.emptyEl.hidden = false;
    const inInbox = filter.tab === 'inbox' && chips.length === 0;
    dom.emptyEl.innerHTML =
      `<div class="ms-mat2-empty-t">${inInbox ? '待分诊已清空' : '当前筛选下暂无素材'}</div>` +
      `<p class="ms-mat2-hint">${inInbox ? '当前没有新增待分诊素材，你可以浏览全部资产或点击右上角采集/导入。' : '可以清空筛选条件、切换左侧创作域或点击右上角导入。'}</p>` +
      `<div class="ms-mat2-acts">` +
      (inInbox
        ? `<button type="button" class="btn btn-primary" data-m2-empty-act="all">查看全部资产 (${totalShown})</button>`
        : `<button type="button" class="btn btn-primary" data-m2-empty-act="reset">清空筛选</button>`) +
      `<a class="btn" href="#books">去书籍视图</a>` +
      `</div>`;
    dom.vlistHost.hidden = true;
    return;
  }
  dom.emptyEl.hidden = true;
  dom.vlistHost.hidden = false;
  vlist.setItems(entries, {
    hasMore: snap.hasMore,
    loadingMore: snap.loadingMore,
    total: snap.total || totalShown,
    mode: filter.viewMode === 'gallery' ? 'gallery' : filter.viewMode === 'compact' ? 'compact' : 'card',
  });
}

export function buildContextMenuHtml(m: MaterialItem): string {
  const tri = m.triage ?? {};
  const id = m.id;
  return (
    `<button type="button" class="ms-mat2-mi" data-m2-mi="open" data-mid="${escHtml(id)}">查看详情</button>` +
    `<button type="button" class="ms-mat2-mi" data-m2-mi="star" data-mid="${escHtml(id)}">${tri.starred ? '取消收藏' : '★ 收藏'}</button>` +
    `<button type="button" class="ms-mat2-mi" data-m2-mi="read" data-mid="${escHtml(id)}">${tri.read ? '标为未读' : '✓ 标为已读'}</button>` +
    `<button type="button" class="ms-mat2-mi" data-m2-mi="tray" data-mid="${escHtml(id)}">🧺 放入创作篮</button>` +
    (m.type === 'text' && m.origin?.uri && !m.drafted
      ? `<button type="button" class="ms-mat2-mi" data-m2-mi="draft" data-mid="${escHtml(id)}">生成骨架</button>`
      : '') +
    `<button type="button" class="ms-mat2-mi is-danger" data-m2-mi="delete" data-mid="${escHtml(id)}">删除</button>`
  );
}
