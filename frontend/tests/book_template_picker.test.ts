/**
 * B1-S3 纯函数（Wave B-1 §3.5.3 / §四 B1-S3 测试卡）。
 *
 * vitest 为 node 环境、无 jsdom——只测纯函数（张力折线几何、模板载荷容错归一、
 * 按拍扩写字数闸门、左树过滤逻辑）；DOM 弹层与树 chips 由 §八 走查清单覆盖。
 *
 * 口径对齐后端：
 * - `sparklinePoints` ↔ GET /api/deconstruct?template= 的 `tension_curve`（0..1）
 * - `expandGate` / `expandMaxFromBook` ↔ expand_service.expand_limit（1200 缺省 / 3000 硬顶）
 * - `filterTreeNodes` ↔ GET /api/book 的 tree.yaml 投影（纯前端过滤，不改盘）
 */
import { describe, expect, it } from 'vitest';
import {
  DEFAULT_EXPAND_MAX_CHARS,
  HARD_EXPAND_MAX_CHARS,
  expandGate,
  expandMaxFromBook,
  toggleExpandPick,
  type BeatView,
} from '../src/views/book_beats';
import {
  beatViewFromRow,
  previewFromPayload,
  sparklineMarkup,
  sparklinePoints,
  templateRows,
} from '../src/views/book_template_picker';
import { filterTreeNodes, treeFilterCount, type TreeFilter } from '../src/views/book_tree';
import type { BookTreeNode } from '../src/views/book_desk';

const beat = (over: Partial<BeatView>): BeatView => ({
  id: 'b01',
  title: '试探',
  purpose: 'hook',
  summary: '',
  target_chars: 400,
  must_include: [],
  must_not_include: [],
  delta: '',
  handoff_to_next: '',
  hook_refs: [],
  status: 'todo',
  binding: 'unbound',
  ...over,
});

describe('sparklinePoints（纯 SVG 张力折线几何）', () => {
  it('returns an empty string for empty / all-NaN input', () => {
    expect(sparklinePoints([])).toBe('');
    expect(sparklinePoints([Number.NaN, Number.POSITIVE_INFINITY])).toBe('');
  });

  it('centres a single point horizontally and vertically', () => {
    // 宽 240、高 36、pad 3 → 中心 x = 3 + 234/2 = 120；单点纵向取居中 0.5
    expect(sparklinePoints([0.7])).toBe('120,18');
  });

  it('normalises across min/max: lowest at bottom, highest at top', () => {
    const pts = sparklinePoints([0, 1], 240, 36, 3).split(' ');
    expect(pts).toHaveLength(2);
    const [x0, y0] = pts[0].split(',').map(Number);
    const [x1, y1] = pts[1].split(',').map(Number);
    expect(x0).toBe(3);
    expect(x1).toBe(237);
    expect(y0).toBe(33); // 最低点贴底（pad 3 → 36-3）
    expect(y1).toBe(3); // 最高点贴顶
  });

  it('keeps a flat series on the vertical midline', () => {
    const pts = sparklinePoints([0.4, 0.4, 0.4], 240, 36, 3).split(' ');
    expect(pts).toHaveLength(3);
    for (const p of pts) expect(Number(p.split(',')[1])).toBe(18);
  });

  it('tolerates arbitrary scales (percentages as well as 0..1)', () => {
    expect(sparklinePoints([0, 50, 100], 240, 36, 3).split(' ')).toHaveLength(3);
  });
});

describe('sparklineMarkup（零外链内联 SVG）', () => {
  it('emits width/height/viewBox and an inline polyline', () => {
    const svg = sparklineMarkup([0.1, 0.9]);
    expect(svg).toContain('width="240"');
    expect(svg).toContain('height="36"');
    expect(svg).toContain('viewBox="0 0 240 36"');
    expect(svg).toContain('<polyline');
    expect(svg).toContain('aria-label="拆书配方参考张力折线"');
  });

  it('contains no external URL literal (test_dist_zero_external_refs 门)', () => {
    const svg = sparklineMarkup([0.2, 0.5, 0.8]);
    // 关键：不得出现 SVG 命名空间字面量 http://www.w3.org/2000/svg
    expect(svg).not.toMatch(/https?:\/\//);
  });

  it('returns an empty string for an empty series (caller skips rendering)', () => {
    expect(sparklineMarkup([])).toBe('');
  });
});

describe('templateRows（GET /api/deconstruct 容错）', () => {
  it('keeps well-formed rows and drops broken ones', () => {
    const rows = templateRows({
      templates: [
        { name: 'golden-3ch', brief: '三章救猫咪', beats: 12, source: { kind: 'local', label: '示例书' } },
        { name: '', brief: '无名' }, // 缺 name → 丢
        null,
        'junk',
        { name: '  spaced  ', beats: '9' },
      ],
    });
    expect(rows.map((r) => r.name)).toEqual(['golden-3ch', 'spaced']);
    expect(rows[0].source?.label).toBe('示例书');
    expect(rows[1].beats).toBe(9);
  });

  it('returns [] when templates is missing or not an array', () => {
    expect(templateRows(null)).toEqual([]);
    expect(templateRows({})).toEqual([]);
    expect(templateRows({ templates: 'x' })).toEqual([]);
  });
});

describe('previewFromPayload（GET /api/deconstruct?template= 容错）', () => {
  const payload = {
    ok: true,
    name: 'golden-3ch',
    sheet: {
      brief: '三章救猫咪',
      beats: [
        { id: 'b01', title: '开场', target_chars: 320 },
        { id: 'b02', title: '转折', target_chars: 480, hook_refs: ['h001'] },
        { id: '', title: '无名拍' }, // 缺 id → 丢
      ],
    },
    tension_curve: [0.2, 0.55, '0.81', null],
  };

  it('normalises beats into BeatView and counts hook refs', () => {
    const p = previewFromPayload(payload);
    expect(p).not.toBeNull();
    expect(p?.name).toBe('golden-3ch');
    expect(p?.brief).toBe('三张救猫咪'.replace('张', '章'));
    expect(p?.beatCount).toBe(2);
    expect(p?.hookRefCount).toBe(1);
    expect(p?.sheet.beats[0].binding).toBe('unbound');
  });

  it('filters non-finite tension values but keeps numeric strings', () => {
    expect(previewFromPayload(payload)?.tensionCurve).toEqual([0.2, 0.55, 0.81]);
  });

  it('returns null when the sheet is missing', () => {
    expect(previewFromPayload(null)).toBeNull();
    expect(previewFromPayload({ name: 'x' })).toBeNull();
    expect(previewFromPayload({ sheet: 'junk' })).toBeNull();
  });

  it('handles an empty beat list without throwing', () => {
    const p = previewFromPayload({ name: 'empty', sheet: { brief: '', beats: [] } });
    expect(p?.beatCount).toBe(0);
    expect(p?.tensionCurve).toEqual([]);
  });

  it('beatViewFromRow defaults missing optional fields', () => {
    const b = beatViewFromRow({ id: 'b09', title: '收束' });
    expect(b.purpose).toBe('setup');
    expect(b.status).toBe('todo');
    expect(b.target_chars).toBe(0);
    expect(b.must_include).toEqual([]);
  });
});

describe('expandMaxFromBook（复用后端 expand_max_chars，不重复校验）', () => {
  it('reads book.fiction.expand_max_chars', () => {
    expect(expandMaxFromBook({ fiction: { expand_max_chars: 900 } })).toBe(900);
  });

  it('falls back to 1,200 for missing / bad / non-positive values', () => {
    expect(expandMaxFromBook(null)).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(expandMaxFromBook({})).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(expandMaxFromBook({ fiction: {} })).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(expandMaxFromBook({ fiction: { expand_max_chars: 'x' } })).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(expandMaxFromBook({ fiction: { expand_max_chars: 0 } })).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(expandMaxFromBook({ fiction: { expand_max_chars: -5 } })).toBe(DEFAULT_EXPAND_MAX_CHARS);
    expect(DEFAULT_EXPAND_MAX_CHARS).toBe(1200);
  });

  it('caps at the hard ceiling 3,000 (expand_service.HARD_MAX_CHARS)', () => {
    expect(expandMaxFromBook({ fiction: { expand_max_chars: 9999 } })).toBe(HARD_EXPAND_MAX_CHARS);
    expect(HARD_EXPAND_MAX_CHARS).toBe(3000);
  });
});

describe('expandGate（勾选拍 sum(target_chars) 超限判定）', () => {
  const beats = [
    beat({ id: 'b01', target_chars: 400 }),
    beat({ id: 'b02', target_chars: 500 }),
    beat({ id: 'b03', target_chars: 700 }),
  ];

  it('is empty and not over when nothing is picked', () => {
    const g = expandGate(beats, [], 1200);
    expect(g.picked).toBe(0);
    expect(g.total).toBe(0);
    expect(g.over).toBe(false);
    expect(g.label).toBe('');
  });

  it('sums only the picked beats', () => {
    const g = expandGate(beats, ['b01', 'b03'], 1200);
    expect(g.picked).toBe(2);
    expect(g.total).toBe(1100);
    expect(g.over).toBe(false);
    expect(g.label).toBe('已选 2 拍 · 合计 1,100 / 1,200 字');
  });

  it('flags over only when the sum exceeds the limit (strictly greater)', () => {
    expect(expandGate(beats, ['b02', 'b03'], 1200).over).toBe(false); // 500+700 = 1200，恰好等于上限不算超
    expect(expandGate(beats, ['b02', 'b03'], 1199).over).toBe(true); // 1200 > 1199
    expect(expandGate(beats, ['b01', 'b02', 'b03'], 1600).over).toBe(false); // 1600 == 1600
    expect(expandGate(beats, ['b01', 'b02', 'b03'], 1599).over).toBe(true);
  });

  it('ignores unknown ids and falls back to 1,200 on a bad limit', () => {
    const g = expandGate(beats, ['b01', 'ghost'], Number.NaN);
    expect(g.picked).toBe(1);
    expect(g.total).toBe(400);
    expect(g.max).toBe(DEFAULT_EXPAND_MAX_CHARS);
  });
});

describe('toggleExpandPick', () => {
  it('appends on pick and removes on unpick, preserving order', () => {
    expect(toggleExpandPick([], 'b01')).toEqual(['b01']);
    expect(toggleExpandPick(['b01'], 'b02')).toEqual(['b01', 'b02']);
    expect(toggleExpandPick(['b01', 'b02'], 'b01')).toEqual(['b02']);
  });
});

describe('filterTreeNodes（左树快捷过滤，不改树数据结构）', () => {
  const vol = (id: string, kids: BookTreeNode[], over: Partial<BookTreeNode> = {}): BookTreeNode => ({
    id,
    kind: 'volume',
    title: id,
    status: 'drafting',
    children: kids,
    ...over,
  });
  const ch = (id: string, status: string): BookTreeNode => ({ id, kind: 'chapter', title: id, status });
  const nodes: BookTreeNode[] = [
    vol('v01', [ch('c01', 'drafting'), ch('c02', 'locked')]),
    ch('c03', 'outline'), // 根级章（扁平书稿）
    vol('v02', [ch('c04', 'locked')]),
  ];

  it('returns the whole tree for the "all" filter (no mutation)', () => {
    const out = filterTreeNodes(nodes, 'all' as TreeFilter);
    expect(out).toHaveLength(3);
    expect(out[0].children).toHaveLength(2);
  });

  it('keeps only drafting/outline chapters under "draft" and prunes empty volumes', () => {
    const out = filterTreeNodes(nodes, 'draft');
    expect(out.map((n) => n.id)).toEqual(['v01', 'c03']);
    expect(out[0].children?.map((c) => c.id)).toEqual(['c01']);
  });

  it('keeps only chapters carrying an overdue hook, with their parent volume', () => {
    const out = filterTreeNodes(nodes, 'overdue', new Set(['c02', 'c04']));
    expect(out.map((n) => n.id)).toEqual(['v01', 'v02']);
    expect(out[0].children?.map((c) => c.id)).toEqual(['c02']);
    expect(out[1].children?.map((c) => c.id)).toEqual(['c04']);
  });

  it('does not mutate the input tree', () => {
    const before = JSON.stringify(nodes);
    filterTreeNodes(nodes, 'draft');
    expect(JSON.stringify(nodes)).toBe(before);
  });

  it('yields an empty tree when nothing matches', () => {
    expect(filterTreeNodes(nodes, 'overdue', new Set())).toEqual([]);
    expect(treeFilterCount(nodes, 'overdue', new Set())).toBe(0);
  });

  it('counts matching chapters for the empty-state hint', () => {
    expect(treeFilterCount(nodes, 'draft')).toBe(2); // c01 + c03
    expect(treeFilterCount(nodes, 'all')).toBe(4); // c01..c04
  });
});
