/**
 * Tier C F0：#book 左栏书稿树（Doc 04 §4.2）。
 *
 * - 两级树（卷可折叠 + 章）；role=tree/treeitem/group，aria-level/expanded/selected 齐全；
 * - 行构成：状态点（颜色 + title + 读屏文本）· 标题 · 只有选中行显示字数 ·
 *   行尾「更多」按钮（16px、tabindex=-1、行聚焦/悬停才显现）；
 * - 键盘：↑↓ 可见行移动；←→ 折叠/展开卷；Enter 打开章；Home/End 首尾；
 *   Shift+F10 / Menu 键打开行菜单；
 * - 行菜单（渲染进对话框宿主的 fixed 浮层，04 §2.4 浮层纪律）：上移/下移/
 *   在后面新建一章/重命名/存快照——定稿与重开项随 F2 对话框一起补；
 * - 重命名是就地输入（POST node/update 经 onRename 回调）。
 *
 * 结构操作的撤销栈与提示在 book_desk.ts（回调收口），这里只发动作。
 * HTML5 DnD 拖拽随 F1 子轨补（04 §4.2；F0 交付口径=语义/键盘/行菜单）。
 */

import { el } from './book_desk';
import { fmtInt, statusLabel } from './book_desk';
import { qs, qsa } from '../core/dom';
import type { BookTreeNode } from './book_desk';

export interface BookTreeOpts {
  bookTitle: string;
  totalChars: number;
  totalTarget: number;
  nodes: BookTreeNode[];
  currentNodeId: string;
  onOpen: (id: string) => void;
  onMenuAction: (act: 'up' | 'down' | 'new-after' | 'snapshot', id: string) => void;
  onRename: (id: string, title: string) => void;
  onNewChapter?: () => void;
  /** B1-S3：超期伏笔节点集 / 衍生过期标记 / 双出口回调（book_desk 注入）。 */
  overdueNodeIds?: ReadonlySet<string>;
  deriveStale?: boolean;
  onOpenCompile?: () => void;
  onOpenDerive?: () => void;
}

/** B1-S3 树过滤档：全部 / 仅看草稿 / 含超期伏笔（纯前端，不改 tree.yaml）。 */
export type TreeFilter = 'all' | 'draft' | 'overdue';

/** B1-S3 树脚双出口按钮规格（纯函数产物；渲染在 paintBookTree 树脚）。 */
export interface TreeExitSpec {
  kind: 'compile' | 'derive';
  label: string;
  title: string;
  /** derive 且有过期产物时置角标；compile 恒 false。 */
  stale: boolean;
}

/**
 * 纯函数（B1-S3 双出口）：按注入的回调产出树脚按钮规格——**仅在有对应回调时产出**
 * （无 `onOpenCompile` 不画编译钮、无 `onOpenDerive` 不画衍生钮）；derive 的 title 随
 * `deriveStale` 切换并对齐角标。抽纯函数便于 vitest 锁「画哪些出口、什么文案、是否带角标」，
 * DOM 注入与点击回调由走查覆盖。
 */
export function treeExitSpecs(
  opts: Pick<BookTreeOpts, 'onOpenCompile' | 'onOpenDerive' | 'deriveStale'>,
): TreeExitSpec[] {
  const specs: TreeExitSpec[] = [];
  if (opts.onOpenCompile) {
    specs.push({
      kind: 'compile', label: '📖 编译成书',
      title: 'TXT / EPUB / DOCX / PDF（走既有编译对话框）', stale: false,
    });
  }
  if (opts.onOpenDerive) {
    specs.push({
      kind: 'derive', label: '🎬 IP 衍生台',
      title: opts.deriveStale
        ? '有过期产物：重开章节后分镜/关键帧需重新生成（不会自动计费）'
        : '分镜 / 关键帧 / 动态分镜 / 有声书',
      stale: !!opts.deriveStale,
    });
  }
  return specs;
}


const TREE_FILTERS: ReadonlyArray<{ key: TreeFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'draft', label: '仅看草稿' },
  { key: 'overdue', label: '含超期伏笔' },
];

/** 纯函数：按过滤档裁树（只按**章**判定；卷仅在含命中章时保留，根部章原样判定）。 */
export function filterTreeNodes(
  nodes: readonly BookTreeNode[],
  filter: TreeFilter,
  overdueNodeIds: ReadonlySet<string> = new Set(),
): BookTreeNode[] {
  if (filter === 'all') return nodes.slice();
  const hit = (n: BookTreeNode): boolean =>
    filter === 'draft' ? n.status === 'drafting' || n.status === 'outline' : overdueNodeIds.has(n.id);
  const out: BookTreeNode[] = [];
  for (const node of nodes) {
    if (node.kind === 'chapter') {
      if (hit(node)) out.push(node);
      continue;
    }
    const kids = (node.children || []).filter(hit);
    if (kids.length) out.push({ ...node, children: kids });
  }
  return out;
}

/** 纯函数：某过滤档下的命中章数（用于空态说明）。 */
export function treeFilterCount(
  nodes: readonly BookTreeNode[],
  filter: TreeFilter,
  overdueNodeIds: ReadonlySet<string> = new Set(),
): number {
  return filterTreeNodes(nodes, filter, overdueNodeIds).reduce(
    (acc, n) => acc + (n.kind === 'chapter' ? 1 : (n.children || []).length),
    0,
  );
}

/** 纯函数：卷行是否折叠。B1-S3 判例——过滤档生效时，命中章所在的卷必须展开（否则命中章
 *  被上一次手动折叠的 `collapsedVols` 遮住，「含超期伏笔 / 仅看草稿」看不出命中）。 */
export const volumeCollapsed = (filter: TreeFilter, collapsed: boolean): boolean =>
  filter === 'all' && collapsed;

// 折叠状态按卷 id 记（刷新重绘不丢）；单桌面同时只有一棵书稿树
const collapsedVols = new Set<string>();
// B1-S3 过滤档（纯前端；刷新重绘保留当前档）
let activeFilter: TreeFilter = 'all';
let closeMenu: (() => void) | null = null;

function dotFor(status: string): HTMLElement {
  const dot = el('span', { className: 'dot', 'data-s': status });
  dot.setAttribute('title', statusLabel(status));
  dot.appendChild(el('span', { className: 'sr' }, statusLabel(status)));
  return dot;
}

function visibleRows(host: HTMLElement): HTMLElement[] {
  return qsa('.bk-tree-row', host).filter((r) => !r.closest('[hidden]'));
}

export function paintBookTree(host: HTMLElement, opts: BookTreeOpts): void {
  const { nodes, currentNodeId } = opts;
  host.innerHTML = '';
  host.setAttribute('aria-label', '书稿结构');

  // ── 树头：书名 / 进度 / 字数 ──
  const hasTarget = opts.totalTarget > 0;
  const pct = hasTarget ? Math.min(100, Math.round((opts.totalChars / opts.totalTarget) * 100)) : 0;
  const head = el('div', { className: 'bk-tree-head' });
  const row1 = el('div', { className: 'bk-tree-headrow' });
  row1.appendChild(el('h2', {}, opts.bookTitle));
  row1.appendChild(el('span', { className: 'num bk-tree-pct' }, hasTarget ? `${pct}%` : '未设目标'));
  head.appendChild(row1);
  const bar = el('div', {
    className: 'bar',
    role: 'progressbar',
    'aria-valuenow': String(pct),
    'aria-valuemin': '0',
    'aria-valuemax': '100',
    'aria-label': hasTarget
      ? `全书进度 ${fmtInt(opts.totalChars)} / ${fmtInt(opts.totalTarget)} 字`
      : `当前已写 ${fmtInt(opts.totalChars)} 字（未设目标字数）`,
  });
  const barFill = el('span');
  barFill.style.width = `${pct}%`;
  bar.appendChild(barFill);
  head.appendChild(bar);
  head.appendChild(
    el(
      'p',
      { className: 'hint num' },
      hasTarget ? `${fmtInt(opts.totalChars)} / ${fmtInt(opts.totalTarget)} 字` : `${fmtInt(opts.totalChars)} 字 · 未设目标`,
    ),
  );
  host.appendChild(head);

  // ── B1-S3 快捷过滤 chips（纯前端过滤，不改 tree.yaml） ──
  const overdueIds = opts.overdueNodeIds || new Set<string>();
  const chips = el('div', { className: 'bk-tree-filters', role: 'group', 'aria-label': '书稿树过滤' });
  for (const f of TREE_FILTERS) {
    const chip = el('button', { className: 'bk-tree-chip', type: 'button', 'data-filter': f.key }, f.label);
    chip.setAttribute('aria-pressed', activeFilter === f.key ? 'true' : 'false');
    chip.addEventListener('click', () => {
      activeFilter = f.key;
      paintBookTree(host, opts);
    });
    chips.appendChild(chip);
  }
  host.appendChild(chips);
  const shown = filterTreeNodes(nodes, activeFilter, overdueIds);
  if (activeFilter !== 'all' && !treeFilterCount(nodes, activeFilter, overdueIds)) {
    host.appendChild(el('p', { className: 'bk-tree-empty' }, '这一档没有命中的章。切回「全部」看完整结构。'));
  }

  // ── 树体 ──
  const scroll = el('div', { className: 'bk-tree-scroll' });
  const tree = el('ul', { className: 'bk-tree', role: 'tree', 'aria-label': '书稿结构' });
  // 根下可以「直接挂章」（01 §1.1：导入/扁平书稿）——根级章按章行渲染（aria-level 1）。
  function chapterLi(ch: BookTreeNode, level: number): HTMLElement {
    const li = el('li', { role: 'treeitem', 'aria-level': String(level) });
    const sel = ch.id === currentNodeId;
    const row = el('div', {
      className: 'bk-tree-row',
      'data-id': ch.id,
      'data-kind': 'chapter',
      tabindex: sel ? '0' : '-1',
    });
    row.setAttribute('aria-selected', sel ? 'true' : 'false');
    row.appendChild(dotFor(ch.status));
    row.appendChild(el('span', { className: 'lbl' }, ch.title));
    if (sel) row.appendChild(el('span', { className: 'cnt num' }, `${fmtInt(ch.chars || 0)} 字`));
    const more = el('button', {
      className: 'bk-tree-more',
      type: 'button',
      tabindex: '-1',
      'aria-label': `${ch.title} 更多操作`,
    });
    more.textContent = '⋯';
    row.appendChild(more);
    li.appendChild(row);
    return li;
  }
  shown.forEach((vol) => {
    if (vol.kind === 'chapter') {
      tree.appendChild(chapterLi(vol, 1));
      return;
    }    const kids = vol.children || [];
    const isCollapsed = volumeCollapsed(activeFilter, collapsedVols.has(vol.id));
    const volLi = el('li', { role: 'treeitem', 'aria-level': '1' });
    if (kids.length) volLi.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');
    const volRow = el('div', {
      className: 'bk-tree-row',
      'data-id': vol.id,
      'data-kind': 'volume',
      tabindex: vol.id === currentNodeId ? '0' : '-1',
    });
    volRow.setAttribute('aria-selected', vol.id === currentNodeId ? 'true' : 'false');
    volRow.appendChild(dotFor(vol.status));
    volRow.appendChild(el('span', { className: 'lbl' }, vol.title));
    volRow.appendChild(el('span', { className: 'cnt' }, `${kids.length} 章`));
    volLi.appendChild(volRow);
    const group = el('ul', { className: 'bk-tree-kids', role: 'group' });
    if (isCollapsed) group.setAttribute('hidden', '');
    kids.forEach((ch) => {
      group.appendChild(chapterLi(ch, 2));
    });
    volLi.appendChild(group);
    tree.appendChild(volLi);
  });
  scroll.appendChild(tree);
  if (!qs('.bk-tree-row[tabindex="0"]', tree)) {
    const firstRow = qs('.bk-tree-row', tree);
    if (firstRow) firstRow.setAttribute('tabindex', '0');
  }
  host.appendChild(scroll);

  // ── 树脚：新建章 + B1-S3 双出口 ──
  const foot = el('div', { className: 'bk-tree-foot' });
  const newBtn = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '新建章');
  newBtn.addEventListener('click', () => {
    if (opts.onNewChapter) opts.onNewChapter();
  });
  foot.appendChild(newBtn);
  const exits = el('div', { className: 'bk-tree-exits' });
  for (const spec of treeExitSpecs(opts)) {
    const btn = el('button', { className: 'btn btn-sm bk-exit', type: 'button' }, spec.label);
    btn.title = spec.title;
    if (spec.stale) btn.appendChild(el('span', { className: 'bk-dot-stale', 'aria-label': '有过期产物' }, '●'));
    btn.addEventListener('click', () => {
      if (spec.kind === 'compile') opts.onOpenCompile?.();
      else opts.onOpenDerive?.();
    });
    exits.appendChild(btn);
  }
  if (exits.children.length) foot.appendChild(exits);
  host.appendChild(foot);
  // ── 事件（委托） ──
  host.onkeydown = (ev: Event) => {
    const kev = ev as KeyboardEvent;
    const rowEl = (kev.target as HTMLElement).closest('.bk-tree-row') as HTMLElement | null;
    if (!rowEl) return;
    const rows = visibleRows(host);
    const i = rows.indexOf(rowEl);
    if (kev.key === 'ArrowDown' && i >= 0 && i < rows.length - 1) {
      kev.preventDefault();
      rows[i + 1].focus();
    } else if (kev.key === 'ArrowUp' && i > 0) {
      kev.preventDefault();
      rows[i - 1].focus();
    } else if (kev.key === 'Home' && rows.length) {
      kev.preventDefault();
      rows[0].focus();
    } else if (kev.key === 'End' && rows.length) {
      kev.preventDefault();
      rows[rows.length - 1].focus();
    } else if (kev.key === 'ArrowRight' || kev.key === 'ArrowLeft') {
      if (rowEl.getAttribute('data-kind') !== 'volume') return;
      const id = rowEl.getAttribute('data-id') || '';
      const wasCollapsed = collapsedVols.has(id);
      const collapse = kev.key === 'ArrowLeft';
      if (collapse && !wasCollapsed) {
        collapsedVols.add(id);
        paintBookTree(host, opts);
        refocus(host, id);
      } else if (!collapse && wasCollapsed) {
        collapsedVols.delete(id);
        paintBookTree(host, opts);
        refocus(host, id);
      }
    } else if (kev.key === 'Enter') {
      kev.preventDefault();
      const id = rowEl.getAttribute('data-id') || '';
      if (rowEl.getAttribute('data-kind') === 'chapter') {
        opts.onOpen(id);
      } else if (collapsedVols.has(id)) {
        collapsedVols.delete(id);
        paintBookTree(host, opts);
        refocus(host, id);
      } else {
        collapsedVols.add(id);
        paintBookTree(host, opts);
        refocus(host, id);
      }
    } else if ((kev.key === 'F10' && kev.shiftKey) || kev.key === 'ContextMenu') {
      kev.preventDefault();
      openRowMenu(host, opts, rowEl, rowEl);
    }
  };

  host.onclick = (ev: Event) => {
    const t = ev.target as HTMLElement;
    const more = t.closest('.bk-tree-more') as HTMLElement | null;
    const rowEl = t.closest('.bk-tree-row') as HTMLElement | null;
    if (more && rowEl) {
      ev.preventDefault();
      openRowMenu(host, opts, rowEl, more);
      return;
    }
    if (!rowEl) return;
    const id = rowEl.getAttribute('data-id') || '';
    if (rowEl.getAttribute('data-kind') === 'chapter') {
      opts.onOpen(id);
    } else if (collapsedVols.has(id)) {
      collapsedVols.delete(id);
      paintBookTree(host, opts);
      refocus(host, id);
    } else {
      collapsedVols.add(id);
      paintBookTree(host, opts);
      refocus(host, id);
    }
  };
}

function refocus(host: HTMLElement, id: string): void {
  const row = qs(`.bk-tree-row[data-id="${id}"]`, host);
  if (row) (row as HTMLElement).focus();
}

/** 行菜单：fixed 浮层渲染进对话框宿主（.bk-dlg-host；04 §2.4 浮层纪律）。 */
export function openRowMenu(
  treeHost: HTMLElement,
  opts: BookTreeOpts,
  rowEl: HTMLElement,
  anchor: HTMLElement,
): void {
  const dialogHost = treeHost.closest('#view-book')?.querySelector('.bk-dlg-host') as HTMLElement | null;
  const mount: HTMLElement = dialogHost || document.body;
  if (closeMenu) closeMenu();
  const id = rowEl.getAttribute('data-id') || '';
  const isChapter = rowEl.getAttribute('data-kind') === 'chapter';
  const menu = el('div', { className: 'bk-menu', role: 'menu', 'aria-label': '章节操作' });
  const mkItem = (label: string, act: 'up' | 'down' | 'new-after' | 'snapshot' | 'rename'): HTMLElement => {
    const b = el('button', { role: 'menuitem', type: 'button' }, label);
    b.addEventListener('click', () => {
      close();
      if (act === 'rename') startRename(treeHost, opts, rowEl);
      else opts.onMenuAction(act, id);
    });
    menu.appendChild(b);
    return b;
  };
  const up = mkItem('上移', 'up');
  const down = mkItem('下移', 'down');
  if (!isChapter) {
    up.setAttribute('disabled', '');
    down.setAttribute('disabled', '');
  }
  menu.appendChild(el('hr'));
  if (isChapter) mkItem('在后面新建一章', 'new-after');
  mkItem('重命名', 'rename');
  mkItem('存快照', 'snapshot');
  mount.appendChild(menu);
  const r = anchor.getBoundingClientRect();
  const mw = menu.offsetWidth;
  const mh = menu.offsetHeight;
  const x = Math.max(8, Math.min(r.left, window.innerWidth - mw - 8));
  let y = r.bottom + 4;
  if (y + mh > window.innerHeight - 8) y = Math.max(8, r.top - mh - 4);
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  const first = qs('button', menu);
  if (first) first.focus();

  function close(): void {
    menu.remove();
    document.removeEventListener('mousedown', onDoc, true);
    document.removeEventListener('keydown', onKey, true);
    closeMenu = null;
    rowEl.focus();
  }
  function onDoc(ev: Event): void {
    if (!menu.contains(ev.target as Node)) close();
  }
  function onKey(ev: Event): void {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Escape') {
      kev.stopPropagation();
      close();
    } else if (kev.key === 'ArrowDown' || kev.key === 'ArrowUp') {
      kev.preventDefault();
      const items = qsa('button:not([disabled])', menu);
      const i = items.indexOf(document.activeElement as HTMLButtonElement);
      const n = kev.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
      items[n].focus();
    }
  }
  document.addEventListener('mousedown', onDoc, true);
  document.addEventListener('keydown', onKey, true);
  closeMenu = close;
}

/** 就地重命名：标题 span 换 input；Enter/blur 提交、Esc 取消。 */
export function startRename(treeHost: HTMLElement, opts: BookTreeOpts, rowEl: HTMLElement): void {
  const lbl = qs('.lbl', rowEl);
  if (!lbl) return;
  const id = rowEl.getAttribute('data-id') || '';
  const original = lbl.textContent || '';
  const input = document.createElement('input');
  input.className = 'input bk-rename-input';
  input.value = original;
  input.setAttribute('aria-label', '重命名');
  lbl.innerHTML = '';
  lbl.appendChild(input);
  input.focus();
  input.select();
  let done = false;
  const commit = () => {
    if (done) return;
    done = true;
    const title = input.value.trim();
    if (title && title !== original) opts.onRename(id, title);
    else paintBookTree(treeHost, opts);
  };
  const cancel = () => {
    if (done) return;
    done = true;
    paintBookTree(treeHost, opts);
  };
  input.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Enter') {
      kev.preventDefault();
      commit();
    } else if (kev.key === 'Escape') {
      kev.preventDefault();
      cancel();
    }
  });
  input.addEventListener('blur', commit);
}
