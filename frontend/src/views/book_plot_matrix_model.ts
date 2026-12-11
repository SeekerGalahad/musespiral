/**
 * D1-M3b 情节矩阵纯函数（无 DOM）。
 * 章序对齐书稿树：跳过卷，章节按树序展开。游标 `章/场` 为 0 基。
 * 人物/地点：视角 > 在场 > 别名命中或设定演进。伏笔：回收 > 超期 > 埋设。
 * 断线：从「当前章」往回看，连续缺席达到阈值即告警（达到，含等于）。
 */

export type MatrixAxis = 'characters' | 'hooks' | 'locations';

export type MatrixStatus =
  | 'pov'
  | 'present'
  | 'hook_plant'
  | 'hook_payoff'
  | 'hook_overdue'
  | 'absent';

export interface MatrixCell {
  status: MatrixStatus;
  count: number;
  tip: string;
}

export interface MatrixGapAlert {
  colId: string;
  colLabel: string;
  maxGap: number;
  lastSeenChapter: number;
  currentChapter: number;
}

export interface MatrixNode {
  id: string;
  kind: 'volume' | 'chapter' | string;
  title: string;
  children?: MatrixNode[];
}

export interface MatrixCard {
  id: string;
  type: string;
  name?: string;
  progressions?: Array<{ at?: string }>;
}

export interface MatrixHook {
  id: string;
  title?: string;
  derived?: string;
  planted_chapter_display?: number | null;
  planted?: { cursor?: string };
  events?: Array<{ action?: string; cursor?: string }>;
}

export interface MatrixAppearance {
  nodeId: string;
  cardId: string;
  role: 'pov' | 'present';
}

export interface PlotMatrixInput {
  nodes: readonly MatrixNode[];
  codexCards: readonly MatrixCard[];
  hooks: readonly MatrixHook[];
  axis: MatrixAxis;
  gapThreshold?: number;
  /** 1 基。缺省 = 最后一章。 */
  currentChapter?: number;
  mentionsByNode?: Readonly<Record<string, Readonly<Record<string, number>>>>;
  appearances?: readonly MatrixAppearance[];
}

export interface MatrixRow {
  id: string;
  title: string;
  index: number;
}

export interface MatrixCol {
  id: string;
  label: string;
  trackGap: boolean;
}

export interface PlotMatrix {
  axis: MatrixAxis;
  gapThreshold: number;
  currentChapter: number;
  rows: MatrixRow[];
  cols: MatrixCol[];
  cells: Record<string, Record<string, MatrixCell>>;
  alerts: MatrixGapAlert[];
}

const WORD: Record<MatrixStatus, string> = {
  pov: '视角',
  present: '在',
  hook_plant: '埋',
  hook_payoff: '收',
  hook_overdue: '超',
  absent: '',
};

const TIP: Record<MatrixStatus, string> = {
  pov: '视角',
  present: '在场',
  hook_plant: '埋设',
  hook_payoff: '已回收',
  hook_overdue: '已超期',
  absent: '未出场',
};

export function chapterRows(nodes: readonly MatrixNode[]): MatrixRow[] {
  const flat: MatrixNode[] = [];
  const walk = (list: readonly MatrixNode[]): void => {
    for (const n of list) {
      if (n.kind === 'chapter') flat.push(n);
      if (n.children && n.children.length) walk(n.children);
    }
  };
  walk(nodes);
  return flat.map((n, i) => ({ id: n.id, title: n.title || n.id, index: i + 1 }));
}

/** `章/场` → 1 基章序；非法返回 0。 */
export function chapterOfCursor(cursor: string | undefined): number {
  const head = String(cursor || '').split('/')[0] || '';
  if (!/^\d+$/.test(head)) return 0;
  return Number(head) + 1;
}

export function gapAlertText(axis: MatrixAxis, alert: MatrixGapAlert): string {
  if (axis === 'hooks') return `伏笔 ${alert.colId} 已超期 ${alert.maxGap} 章`;
  return `${alert.colLabel}已连续 ${alert.maxGap} 章未出场`;
}

export function cellWord(cell: MatrixCell): string {
  const word = WORD[cell.status];
  if (!word) return '';
  return cell.count > 1 ? `${word}×${cell.count}` : word;
}

export function exportMatrixMarkdown(matrix: PlotMatrix): string {
  const esc = (s: string): string => s.replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
  const head = ['章节', ...matrix.cols.map((c) => esc(c.label))];
  const line = (cells: string[]): string => `| ${cells.join(' | ')} |`;
  const body = matrix.rows.map((row) =>
    line([esc(row.title), ...matrix.cols.map((col) => cellWord(matrix.cells[row.id][col.id]))]),
  );
  return [line(head), line(head.map(() => '---')), ...body].join('\n');
}

/** 点击格子（含缺席格）跳到该章。找不到行则不调用。 */
export function activateCell(
  matrix: PlotMatrix,
  rowId: string,
  onJumpNode: (nodeId: string) => void,
): boolean {
  const row = matrix.rows.find((r) => r.id === rowId);
  if (!row) return false;
  onJumpNode(row.id);
  return true;
}

function cell(status: MatrixStatus, count: number, row: MatrixRow, col: MatrixCol): MatrixCell {
  return { status, count: status === 'absent' ? 0 : Math.max(1, count), tip: `${row.title}，${col.label}，${TIP[status]}` };
}

function indexByChapter(rows: readonly MatrixRow[]): Map<number, MatrixRow> {
  return new Map(rows.map((r) => [r.index, r]));
}

export function buildPlotMatrix(input: PlotMatrixInput): PlotMatrix {
  const rows = chapterRows(input.nodes);
  const threshold = input.gapThreshold ?? 10;
  const current = rows.length === 0 ? 0 : Math.min(rows.length, Math.max(1, input.currentChapter ?? rows.length));
  const cols = columnsFor(input);
  const byIndex = indexByChapter(rows);
  const cells: PlotMatrix['cells'] = {};
  for (const row of rows) {
    const line: Record<string, MatrixCell> = {};
    for (const col of cols) line[col.id] = cell('absent', 0, row, col);
    cells[row.id] = line;
  }
  if (input.axis === 'hooks') paintHooks(input.hooks, rows, byIndex, cells, current);
  else paintCards(input, rows, cols, byIndex, cells);
  return {
    axis: input.axis,
    gapThreshold: threshold,
    currentChapter: current,
    rows,
    cols,
    cells,
    alerts: gapAlerts(rows, cols, cells, threshold, current),
  };
}

function columnsFor(input: PlotMatrixInput): MatrixCol[] {
  if (input.axis === 'hooks') {
    return input.hooks
      .filter((h) => h.id && h.derived !== 'dropped')
      .map((h) => ({
        id: h.id,
        label: h.title || h.id,
        trackGap: h.derived !== 'resolved' && h.derived !== 'mis_resolved' && h.derived !== 'planned',
      }));
  }
  const type = input.axis === 'locations' ? 'location' : 'character';
  return input.codexCards
    .filter((c) => c.type === type && c.id)
    .map((c) => ({ id: c.id, label: c.name || c.id, trackGap: true }));
}

function paintCards(
  input: PlotMatrixInput,
  rows: readonly MatrixRow[],
  cols: readonly MatrixCol[],
  byIndex: Map<number, MatrixRow>,
  cells: PlotMatrix['cells'],
): void {
  const pov = new Map<string, number>();
  const present = new Map<string, number>();
  const bump = (map: Map<string, number>, nodeId: string, cardId: string): void => {
    const key = `${nodeId}\0${cardId}`;
    map.set(key, (map.get(key) || 0) + 1);
  };
  for (const a of input.appearances || []) {
    if (a.role === 'pov') bump(pov, a.nodeId, a.cardId);
    else bump(present, a.nodeId, a.cardId);
  }
  const prog = new Map<string, number>();
  for (const card of input.codexCards) {
    for (const p of card.progressions || []) {
      const row = byIndex.get(chapterOfCursor(p.at));
      if (row) bump(prog, row.id, card.id);
    }
  }
  const mentions = input.mentionsByNode || {};
  for (const row of rows) {
    for (const col of cols) {
      const key = `${row.id}\0${col.id}`;
      const povN = input.axis === 'characters' ? pov.get(key) || 0 : 0;
      const presentN = (present.get(key) || 0) + (prog.get(key) || 0) + Number(mentions[row.id]?.[col.id] || 0);
      if (povN > 0) cells[row.id][col.id] = cell('pov', povN, row, col);
      else if (presentN > 0) cells[row.id][col.id] = cell('present', presentN, row, col);
    }
  }
}

function paintHooks(
  hooks: readonly MatrixHook[],
  rows: readonly MatrixRow[],
  byIndex: Map<number, MatrixRow>,
  cells: PlotMatrix['cells'],
  current: number,
): void {
  if (!rows.length) return;
  for (const hook of hooks) {
    if (!hook.id || !cells[rows[0].id][hook.id]) continue;
    const mark = (chapter: number, status: 'hook_plant' | 'hook_payoff'): void => {
      const row = byIndex.get(chapter);
      if (!row) return;
      const prev = cells[row.id][hook.id];
      const next = status === 'hook_payoff' || prev.status !== 'hook_payoff' ? status : 'hook_payoff';
      const count = prev.status === next ? prev.count + 1 : 1;
      const col = { id: hook.id, label: hook.title || hook.id, trackGap: true };
      cells[row.id][hook.id] = cell(next, count, row, col);
    };
    const events = hook.events || [];
    const plants = events.filter((ev) => ev.action === 'plant');
    if (plants.length) {
      for (const ev of plants) mark(chapterOfCursor(ev.cursor), 'hook_plant');
    } else {
      const planted = hook.planted_chapter_display || chapterOfCursor(hook.planted?.cursor);
      if (planted) mark(planted, 'hook_plant');
    }
    for (const ev of events) {
      if (ev.action === 'payoff') mark(chapterOfCursor(ev.cursor), 'hook_payoff');
    }
    if (hook.derived === 'overdue' && current > 0) {
      const row = byIndex.get(current);
      if (row && cells[row.id][hook.id].status !== 'hook_payoff') {
        const col = { id: hook.id, label: hook.title || hook.id, trackGap: true };
        cells[row.id][hook.id] = cell('hook_overdue', 1, row, col);
      }
    }
  }
}

function gapAlerts(
  rows: readonly MatrixRow[],
  cols: readonly MatrixCol[],
  cells: PlotMatrix['cells'],
  threshold: number,
  current: number,
): MatrixGapAlert[] {
  if (!current) return [];
  const out: MatrixGapAlert[] = [];
  for (const col of cols) {
    if (!col.trackGap) continue;
    let last = 0;
    let recovered = false;
    for (const row of rows) {
      if (row.index > current) break;
      const status = cells[row.id][col.id].status;
      // 超期是画在当前章上的警告，不是一次新出场。
      if (status === 'absent' || status === 'hook_overdue') continue;
      if (status === 'hook_payoff') recovered = true;
      last = row.index;
    }
    if (recovered || last === 0) continue;
    const gap = current - last;
    if (gap >= threshold) {
      out.push({ colId: col.id, colLabel: col.label, maxGap: gap, lastSeenChapter: last, currentChapter: current });
    }
  }
  return out;
}
