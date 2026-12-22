/**
 * D1-M3b 情节矩阵抽屉。只在点击顶栏按钮时 import。
 * 快照由 book_desk 交出；本章之后的提及数在这里补读，切维度不再请求。
 */
import { getJSON } from '../core/api';
import { el as elBase, showToast } from '../core/dom';
import {
  activateCell,
  buildPlotMatrix,
  cellWord,
  chapterRows,
  exportMatrixMarkdown,
  gapAlertText,
  type MatrixAppearance,
  type MatrixAxis,
  type MatrixCard,
  type MatrixHook,
  type MatrixNode,
  type PlotMatrix,
} from './book_plot_matrix_model';
import './book_plot_matrix.css';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids = children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

export interface PlotSnapshot {
  nodes: readonly MatrixNode[];
  cards: readonly MatrixCard[];
  hooks: readonly MatrixHook[];
  scenes: ReadonlyArray<{ attrs?: Record<string, string> }>;
  appearances?: readonly MatrixAppearance[];
  currentNodeId: string;
  currentChapter: number;
  warnings?: readonly string[];
}

export interface PlotMatrixOptions {
  dialog: HTMLElement;
  slug: string;
  returnFocus: HTMLElement | null;
  load: () => Promise<PlotSnapshot>;
  onJumpNode: (nodeId: string) => void;
  /** 外部数据源（如 StoryBible）跳过 /api/book/codex 二次拉取，直接消费 snap.appearances。 */
  externalOnly?: boolean;
}

const AXES: Array<{ id: MatrixAxis; label: string }> = [
  { id: 'characters', label: '人物' },
  { id: 'hooks', label: '伏笔' },
  { id: 'locations', label: '地点' },
];
const GAPS = [5, 10, 15, 20];

interface MatrixBundle {
  mentions: Record<string, Record<string, number>>;
  appearances: MatrixAppearance[];
}

let ticket = 0;
let activeAbort: AbortController | null = null;
const matrixCache = new Map<string, MatrixBundle>();

function appearancesOf(snap: PlotSnapshot): MatrixAppearance[] {
  const nodeId = snap.currentNodeId;
  if (!nodeId) return [];
  const out: MatrixAppearance[] = [];
  for (const scene of snap.scenes) {
    const attrs = scene.attrs || {};
    for (const role of ['pov', 'present'] as const) {
      for (const id of String(attrs[role] || '').split(/\s+/).filter(Boolean)) {
        out.push({ nodeId, cardId: id, role });
      }
    }
  }
  return out;
}

function mergeAppearances(
  all: readonly MatrixAppearance[],
  snap: PlotSnapshot,
): MatrixAppearance[] {
  const live = appearancesOf(snap);
  if (!snap.currentNodeId) return [...all];
  return [...all.filter((a) => a.nodeId !== snap.currentNodeId), ...live];
}

async function fetchMatrixBundle(
  slug: string,
  cacheKey: string,
  forceRefresh: boolean,
  signal: AbortSignal,
): Promise<{ bundle: MatrixBundle; partial: boolean }> {
  if (!slug) return { bundle: { mentions: {}, appearances: [] }, partial: false };
  if (!forceRefresh) {
    const hit = matrixCache.get(cacheKey);
    if (hit) return { bundle: hit, partial: false };
  }
  try {
    const res = await getJSON<{
      matrix?: {
        mentions?: Record<string, Record<string, number>>;
        appearances?: MatrixAppearance[];
      };
    }>(`/api/book/codex?slug=${encodeURIComponent(slug)}&matrix=1`, { signal });
    const bundle: MatrixBundle = {
      mentions: res.matrix?.mentions || {},
      appearances: Array.isArray(res.matrix?.appearances) ? res.matrix.appearances : [],
    };
    matrixCache.set(cacheKey, bundle);
    return { bundle, partial: false };
  } catch (err) {
    if (signal.aborted) throw err;
    return { bundle: { mentions: {}, appearances: [] }, partial: true };
  }
}

export async function openPlotMatrix(opts: PlotMatrixOptions, forceRefresh = false): Promise<void> {
  const mine = ++ticket;
  if (activeAbort) activeAbort.abort();
  const ctrl = new AbortController();
  activeAbort = ctrl;
  const alive = (): boolean => mine === ticket;
  const prev = opts.returnFocus;
  opts.dialog.replaceChildren();
  const backdrop = el('div', { className: 'bk-dlg-backdrop bpm-back' });
  const dlg = el('div', {
    className: 'bk-dlg bk-dlg-wide bpm-dlg',
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bpm-title',
  });
  const head = el('div', { className: 'bpm-head' });
  const body = el('div', { className: 'bpm-scroll' });
  dlg.append(head, body);
  backdrop.appendChild(dlg);
  opts.dialog.appendChild(backdrop);

  let axis: MatrixAxis = 'characters';
  let gap = 10;
  let hot = '';
  let snap: PlotSnapshot | null = null;
  let mentions: Record<string, Record<string, number>> = {};
  let allAppearances: MatrixAppearance[] = [];
  let notes: string[] = [];

  const close = (mode: 'dismiss' | 'jump'): void => {
    if (!alive()) return;
    ticket += 1;
    ctrl.abort();
    if (activeAbort === ctrl) activeAbort = null;
    backdrop.remove();
    if (mode === 'dismiss' && prev && document.contains(prev)) prev.focus();
  };
  backdrop.addEventListener('click', (ev) => {
    if (ev.target === backdrop) close('dismiss');
  });
  backdrop.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape') return;
    ev.preventDefault();
    close('dismiss');
  });

  const paintHead = (empty: boolean): void => {
    head.replaceChildren(el('h2', { id: 'bpm-title' }, '情节矩阵'));
    const tabs = el('div', { className: 'bpm-axis', role: 'tablist', 'aria-label': '矩阵维度' });
    for (const item of AXES) {
      const b = el('button', {
        className: `chip${item.id === axis ? ' is-active' : ''}`,
        type: 'button',
        role: 'tab',
        'data-axis': item.id,
        'aria-selected': item.id === axis ? 'true' : 'false',
      }, item.label);
      b.disabled = empty;
      b.addEventListener('click', () => {
        axis = item.id;
        hot = '';
        paint();
        head.querySelector<HTMLButtonElement>(`[data-axis="${item.id}"]`)?.focus();
      });
      tabs.appendChild(b);
    }
    const gaps = el('div', { className: 'bpm-gaps', role: 'radiogroup', 'aria-label': '断线阈值' });
    for (const n of GAPS) {
      const b = el('button', {
        className: `chip${n === gap ? ' is-active' : ''}`,
        type: 'button',
        role: 'radio',
        'data-gap': String(n),
        'aria-checked': n === gap ? 'true' : 'false',
      }, String(n));
      b.disabled = empty;
      b.addEventListener('click', () => {
        gap = n;
        hot = '';
        paint();
        head.querySelector<HTMLButtonElement>(`[data-gap="${n}"]`)?.focus();
      });
      gaps.appendChild(b);
    }
    const copy = el('button', { className: 'btn', type: 'button' }, '复制 Markdown');
    const shut = el('button', { className: 'btn btn-ghost', type: 'button', id: 'bpm-close' }, '关闭');
    copy.disabled = empty;
    copy.addEventListener('click', () => { void copyTable(); });
    shut.addEventListener('click', () => close('dismiss'));
    const side = el('div', { className: 'bpm-grow' }, [copy, shut]);
    head.append(tabs, gaps, side);
  };

  const matrixNow = (): PlotMatrix | null => {
    if (!snap) return null;
    return buildPlotMatrix({
      nodes: snap.nodes,
      codexCards: snap.cards,
      hooks: snap.hooks,
      axis,
      gapThreshold: gap,
      currentChapter: snap.currentChapter,
      mentionsByNode: mentions,
      appearances: mergeAppearances(allAppearances, snap),
    });
  };

  const copyTable = async (): Promise<void> => {
    const matrix = matrixNow();
    if (!matrix) return;
    const text = exportMatrixMarkdown(matrix);
    try {
      await navigator.clipboard.writeText(text);
      showToast('表格已复制', 'ok');
    } catch {
      let box = dlg.querySelector<HTMLTextAreaElement>('.bpm-fallback');
      if (!box) {
        box = el('textarea', { className: 'bpm-fallback', readonly: 'readonly', 'aria-label': 'Markdown 表格' });
        dlg.appendChild(box);
      }
      box.value = text;
      box.focus();
      box.select();
    }
  };

  const syncHot = (): void => {
    body.querySelectorAll<HTMLButtonElement>('.bpm-alert[data-alert-col]').forEach((b) => {
      b.classList.toggle('is-on', b.dataset.alertCol === hot);
    });
    body.querySelectorAll<HTMLElement>('[data-col]').forEach((node) => {
      node.classList.toggle('is-hot', Boolean(hot) && node.dataset.col === hot);
    });
    if (hot) {
      body.querySelector(`[data-col="${CSS.escape(hot)}"]`)?.scrollIntoView({ inline: 'center', block: 'nearest' });
    }
  };

  const paint = (): void => {
    const matrix = matrixNow();
    if (!matrix) return;
    const empty = matrix.rows.length === 0;
    paintHead(empty);
    body.replaceChildren();
    for (const note of notes) body.appendChild(el('p', { className: 'bpm-note' }, note));
    if (empty) {
      body.appendChild(el('p', { className: 'bpm-empty' }, '这本书还没有章节'));
      return;
    }
    const alerts = el('div', { className: 'bpm-alerts' });
    for (const alert of matrix.alerts) {
      const text = gapAlertText(matrix.axis, alert);
      const b = el(
        'button',
        { className: `bpm-alert${hot === alert.colId ? ' is-on' : ''}`, type: 'button', 'data-alert-col': alert.colId },
        text,
      );
      b.addEventListener('click', () => {
        hot = hot === alert.colId ? '' : alert.colId;
        syncHot();
      });
      alerts.appendChild(b);
    }
    if (matrix.alerts.length) body.appendChild(alerts);
    body.appendChild(gridOf(matrix, (rowId) => {
      if (!activateCell(matrix, rowId, opts.onJumpNode)) return;
      close('jump');
    }, hot));
  };

  paintHead(false);
  body.append(
    el('div', { className: 'bpm-skel' }),
    el('p', { className: 'bpm-note', role: 'status' }, '正在读取出场'),
  );
  dlg.querySelector<HTMLButtonElement>('#bpm-close')?.focus();

  try {
    snap = await opts.load();
    if (!alive()) return;
    notes = [...(snap.warnings || [])];
    if (opts.externalOnly || opts.slug.startsWith('bible:')) {
      mentions = {};
      allAppearances = [...(snap.appearances || [])];
    } else {
      const rowIds = chapterRows(snap.nodes).map((r) => r.id);
      const cacheKey = `${opts.slug}|${rowIds.join(',')}`;
      const fetched = await fetchMatrixBundle(opts.slug, cacheKey, forceRefresh, ctrl.signal);
      if (!alive()) return;
      mentions = fetched.bundle.mentions;
      allAppearances = fetched.bundle.appearances;
      if (fetched.partial) notes.push('全书出场聚合未读全，已用当前章与设定演进补齐。');
    }
    paint();
    if (!dlg.contains(document.activeElement)) dlg.querySelector<HTMLButtonElement>('#bpm-close')?.focus();
  } catch (err) {
    if (!alive() || ctrl.signal.aborted) return;
    paintHead(true);
    const retry = el('button', { className: 'btn', type: 'button' }, '重试');
    retry.addEventListener('click', () => { void openPlotMatrix(opts, true); });
    body.replaceChildren(
      el('p', { className: 'bpm-note' }, err instanceof Error ? err.message : '矩阵没有读出来'),
      retry,
    );
  }
}

function gridOf(matrix: PlotMatrix, onCell: (rowId: string) => void, hot: string): HTMLElement {
  const grid = el('div', {
    className: 'bpm-grid',
    role: 'grid',
    'aria-rowcount': String(matrix.rows.length + 1),
    'aria-colcount': String(matrix.cols.length + 1),
  });
  grid.style.setProperty('--bpm-cols', String(Math.max(matrix.cols.length, 1)));
  const corner = el('div', { className: 'bpm-corner' }, '章节');
  grid.appendChild(corner);
  for (const col of matrix.cols) {
    grid.appendChild(el('div', { className: `bpm-col${hot === col.id ? ' is-hot' : ''}`, 'data-col': col.id }, col.label));
  }
  if (!matrix.cols.length) grid.appendChild(el('div', { className: 'bpm-col' }, axisHint(matrix.axis)));
  for (const row of matrix.rows) {
    grid.appendChild(el('div', { className: 'bpm-row' }, row.title));
    if (!matrix.cols.length) {
      grid.appendChild(el('div', { className: 'bpm-cell', 'data-status': 'absent' }, ''));
      continue;
    }
    for (const col of matrix.cols) {
      const data = matrix.cells[row.id][col.id];
      const button = el('button', {
        className: `bpm-cell${hot === col.id ? ' is-hot' : ''}`,
        type: 'button',
        'data-status': data.status,
        'data-col': col.id,
        'aria-label': data.tip,
      }, cellWord(data));
      button.addEventListener('click', () => onCell(row.id));
      grid.appendChild(button);
    }
  }
  return grid;
}

function axisHint(axis: MatrixAxis): string {
  if (axis === 'hooks') return '还没有伏笔';
  if (axis === 'locations') return '还没有地点';
  return '还没有人物';
}
