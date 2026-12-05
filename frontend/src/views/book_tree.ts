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
}

// 折叠状态按卷 id 记（刷新重绘不丢）；单桌面同时只有一棵书稿树
const collapsedVols = new Set<string>();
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
  const pct = opts.totalTarget ? Math.min(100, Math.round((opts.totalChars / opts.totalTarget) * 100)) : 100;
  const head = el('div', { className: 'bk-tree-head' });
  const row1 = el('div', { className: 'bk-tree-headrow' });
  row1.appendChild(el('h2', {}, opts.bookTitle));
  row1.appendChild(el('span', { className: 'num bk-tree-pct' }, `${pct}%`));
  head.appendChild(row1);
  const bar = el('div', {
    className: 'bar',
    role: 'progressbar',
    'aria-valuenow': String(pct),
    'aria-valuemin': '0',
    'aria-valuemax': '100',
    'aria-label': `全书进度 ${fmtInt(opts.totalChars)} / ${fmtInt(opts.totalTarget)} 字`,
  });
  const barFill = el('span');
  barFill.style.width = `${pct}%`;
  bar.appendChild(barFill);
  head.appendChild(bar);
  head.appendChild(el('p', { className: 'hint num' }, `${fmtInt(opts.totalChars)} / ${fmtInt(opts.totalTarget)} 字`));
  host.appendChild(head);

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
  nodes.forEach((vol) => {
    if (vol.kind === 'chapter') {
      tree.appendChild(chapterLi(vol, 1));
      return;
    }
    const kids = vol.children || [];
    const isCollapsed = collapsedVols.has(vol.id);
    const volLi = el('li', { role: 'treeitem', 'aria-level': '1' });
    if (kids.length) volLi.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');
    const volRow = el('div', {
      className: 'bk-tree-row',
      'data-id': vol.id,
      'data-kind': 'volume',
      tabindex: '0',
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
  host.appendChild(scroll);

  // ── 树脚：新建章 ──
  const foot = el('div', { className: 'bk-tree-foot' });
  const newBtn = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '新建章');
  newBtn.addEventListener('click', () => {
    if (opts.onNewChapter) opts.onNewChapter();
  });
  foot.appendChild(newBtn);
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
