/**
 * D1-M3b 情节矩阵纯函数。vitest 为 node 环境，不测 DOM。
 * 点击跳章锁在 activateCell：抽屉格子按下时调用同一个函数。
 */
import { describe, expect, it } from 'vitest';
import {
  activateCell,
  buildPlotMatrix,
  cellWord,
  chapterRows,
  exportMatrixMarkdown,
  gapAlertText,
  type MatrixCard,
  type MatrixHook,
  type MatrixNode,
} from '../src/views/book_plot_matrix_model';

const chapter = (id: string, title = id): MatrixNode => ({ id, kind: 'chapter', title });
const volume = (id: string, children: MatrixNode[]): MatrixNode => ({ id, kind: 'volume', title: id, children });
const person = (id: string, name: string, at?: string): MatrixCard => ({
  id,
  type: 'character',
  name,
  progressions: at ? [{ at }] : [],
});
const place = (id: string, name: string): MatrixCard => ({ id, type: 'location', name });

const chapters = (n: number): MatrixNode[] =>
  Array.from({ length: n }, (_, i) => chapter(`c${i + 1}`, `第${i + 1}章`));

describe('章节展开', () => {
  it('空书稿没有行', () => {
    const matrix = buildPlotMatrix({ nodes: [], codexCards: [], hooks: [], axis: 'characters' });
    expect(matrix.rows).toEqual([]);
    expect(matrix.alerts).toEqual([]);
    expect(exportMatrixMarkdown(matrix)).toBe('| 章节 |\n| --- |');
  });

  it('忽略卷目录，单章与 50 章按树序展开', () => {
    expect(chapterRows([volume('v', [chapter('a', '甲')])])).toEqual([{ id: 'a', title: '甲', index: 1 }]);
    const matrix = buildPlotMatrix({
      nodes: [volume('上', chapters(50))],
      codexCards: [person('lin', '林震天', '0/0')],
      hooks: [],
      axis: 'characters',
      currentChapter: 50,
    });
    expect(matrix.rows).toHaveLength(50);
    expect(matrix.rows[0].title).toBe('第1章');
    expect(matrix.rows[49].id).toBe('c50');
    expect(matrix.cells.c1.lin.status).toBe('present');
    expect(matrix.cells.c50.lin.status).toBe('absent');
  });
});

describe('人物视角与在场', () => {
  const nodes = [chapter('c1', '第一章'), chapter('c2', '第二章')];
  const cards = [person('lin', '林震天'), person('su', '苏晚'), place('inn', '客栈')];

  it('区分视角与普通出场，地点轴不标视角', () => {
    const people = buildPlotMatrix({
      nodes,
      codexCards: cards,
      hooks: [],
      axis: 'characters',
      appearances: [
        { nodeId: 'c1', cardId: 'lin', role: 'pov' },
        { nodeId: 'c1', cardId: 'su', role: 'present' },
        { nodeId: 'c1', cardId: 'lin', role: 'pov' },
      ],
      mentionsByNode: { c2: { su: 2 } },
    });
    expect(people.cells.c1.lin.status).toBe('pov');
    expect(people.cells.c1.lin.count).toBe(2);
    expect(people.cells.c1.su.status).toBe('present');
    expect(people.cells.c2.su).toMatchObject({ status: 'present', count: 2 });
    expect(people.cells.c2.lin.status).toBe('absent');
    expect(people.cols.map((c) => c.id)).toEqual(['lin', 'su']);

    const locations = buildPlotMatrix({
      nodes,
      codexCards: cards,
      hooks: [],
      axis: 'locations',
      appearances: [{ nodeId: 'c1', cardId: 'inn', role: 'present' }],
    });
    expect(locations.cols.map((c) => c.id)).toEqual(['inn']);
    expect(locations.cells.c1.inn.status).toBe('present');
  });
});

describe('伏笔三态与断线', () => {
  const hook = (over: Partial<MatrixHook> = {}): MatrixHook => ({
    id: 'h003',
    title: '旧伤',
    derived: 'overdue',
    planted_chapter_display: 1,
    events: [{ action: 'plant', cursor: '0/0' }],
    ...over,
  });

  it('埋设、回收、超期落在对应章', () => {
    const planted = buildPlotMatrix({
      nodes: chapters(13),
      codexCards: [],
      hooks: [hook()],
      axis: 'hooks',
      currentChapter: 13,
      gapThreshold: 10,
    });
    expect(planted.cells.c1.h003.status).toBe('hook_plant');
    expect(planted.cells.c13.h003.status).toBe('hook_overdue');
    expect(planted.alerts).toEqual([
      { colId: 'h003', colLabel: '旧伤', maxGap: 12, lastSeenChapter: 1, currentChapter: 13 },
    ]);
    expect(gapAlertText('hooks', planted.alerts[0])).toBe('伏笔 h003 已超期 12 章');

    const paid = buildPlotMatrix({
      nodes: chapters(8),
      codexCards: [],
      hooks: [hook({ derived: 'resolved', events: [{ action: 'plant', cursor: '0/0' }, { action: 'payoff', cursor: '4/1' }] })],
      axis: 'hooks',
      currentChapter: 8,
      gapThreshold: 5,
    });
    expect(paid.cells.c1.h003.status).toBe('hook_plant');
    expect(paid.cells.c5.h003.status).toBe('hook_payoff');
    expect(paid.cells.c8.h003.status).not.toBe('hook_overdue');
    expect(paid.alerts).toEqual([]);
  });

  it('断线阈值按达到即告警，差一章不告警', () => {
    const nodes = chapters(11);
    const cards = [person('lin', '林震天', '0/0')];
    const hit = buildPlotMatrix({ nodes, codexCards: cards, hooks: [], axis: 'characters', currentChapter: 11, gapThreshold: 10 });
    const miss = buildPlotMatrix({ nodes, codexCards: cards, hooks: [], axis: 'characters', currentChapter: 11, gapThreshold: 15 });
    expect(hit.alerts[0]).toMatchObject({ colId: 'lin', maxGap: 10, lastSeenChapter: 1, currentChapter: 11 });
    expect(gapAlertText('characters', hit.alerts[0])).toBe('林震天已连续 10 章未出场');
    expect(miss.alerts).toEqual([]);
  });
});

describe('导出与跳章', () => {
  it('导出 Markdown，竖线被转义', () => {
    const matrix = buildPlotMatrix({
      nodes: [chapter('c1', '第一章')],
      codexCards: [person('lin', '林|震天')],
      hooks: [],
      axis: 'characters',
      appearances: [{ nodeId: 'c1', cardId: 'lin', role: 'pov' }, { nodeId: 'c1', cardId: 'lin', role: 'pov' }],
    });
    expect(cellWord(matrix.cells.c1.lin)).toBe('视角×2');
    expect(exportMatrixMarkdown(matrix)).toBe('| 章节 | 林\\|震天 |\n| --- | --- |\n| 第一章 | 视角×2 |');
  });

  it('点击单元格（含缺席格）把章节 id 交给 onJumpNode', () => {
    const matrix = buildPlotMatrix({
      nodes: [chapter('c1', '第一章'), chapter('c2', '第二章')],
      codexCards: [person('lin', '林震天', '0/0')],
      hooks: [],
      axis: 'characters',
    });
    const jumped: string[] = [];
    expect(activateCell(matrix, 'c2', (id) => jumped.push(id))).toBe(true);
    expect(activateCell(matrix, 'missing', (id) => jumped.push(id))).toBe(false);
    expect(jumped).toEqual(['c2']);
    expect(matrix.cells.c2.lin.status).toBe('absent');
  });

  it('多章 POV 优先于普通在场与提及，且中间章不误报后续章伏笔超期', () => {
    const nodes = chapters(15);
    const cards = [person('lin', '林震天'), person('su', '苏晚')];
    const m = buildPlotMatrix({
      nodes,
      codexCards: cards,
      hooks: [],
      axis: 'characters',
      currentChapter: 5,
      appearances: [
        { nodeId: 'c1', cardId: 'lin', role: 'pov' },
        { nodeId: 'c1', cardId: 'lin', role: 'present' },
        { nodeId: 'c3', cardId: 'su', role: 'pov' },
      ],
      mentionsByNode: { c1: { lin: 3 }, c3: { su: 2, lin: 1 } },
    });
    expect(m.cells.c1.lin).toMatchObject({ status: 'pov', count: 1 });
    expect(m.cells.c3.su).toMatchObject({ status: 'pov', count: 1 });
    expect(m.cells.c3.lin).toMatchObject({ status: 'present', count: 1 });

    const hooks = buildPlotMatrix({
      nodes,
      codexCards: [],
      hooks: [
        {
          id: 'h010',
          title: '后卷伏笔',
          derived: 'open',
          planted_chapter_display: 12,
          events: [{ action: 'plant', cursor: '11/0' }],
        },
      ],
      axis: 'hooks',
      currentChapter: 5,
      gapThreshold: 5,
    });
    expect(hooks.cells.c12.h010.status).toBe('hook_plant');
    expect(hooks.alerts).toEqual([]);
  });
});
