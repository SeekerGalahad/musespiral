/**
 * Tier C F1：book_beats 纯函数（Doc 04 §6.2「frontend/tests/book_*.test.ts」；
 * vitest 为 node 环境、无 jsdom——只测纯函数，DOM 行为由 §八走查覆盖）。
 *
 * 口径对齐后端（契约 §3.29.2 / TierC-01 §四）：
 * - countCharsStrip / sceneBodyChars ↔ core/tree/count.py::count_chars（cjk，剥 HTML 注释）
 * - sumLayerChars / budgetPct ↔ 装配器 LayerOutput.used（预算条数字 = 各层字数之和）
 * - layerNote ↔ core/fiction/context_layers.py（弹性 ①②③ / 永不丢弃 / 收缩档）
 * - contractReport ↔ expand_service.postcheck（must_include / must_not / 字数 / 伏笔关键词）
 * - buildInsertHunk ↔ article_apply.apply_hunks（0 基半开 [L, L) + new_lines）
 * - parseFenceLine / serializeFenceLine ↔ scene_parse._parse_fence（双引号值保空格）
 * - contextPreviewText ↔ expand_service._context_section（空层跳过，### key 正文）
 */
import { describe, expect, it } from 'vitest';
import {
  beatChip,
  budgetPct,
  buildInsertHunk,
  candidateSummary,
  contextPreviewText,
  contextTail,
  contractReport,
  countCharsStrip,
  expandBidSet,
  expandingBeats,
  findAnchorLine,
  ghostTitle,
  insertLineAfterAnchor,
  layerNote,
  parseFenceLine,
  sceneBodyChars,
  serializeFenceLine,
  slopBadge,
  sumLayerChars,
  type BeatView,
  type ChecksView,
  type LayerRowView,
} from '../src/views/book_beats';

const okChecks = (over: Partial<ChecksView> = {}): ChecksView => ({
  must_include: { missing: [], ok: true },
  must_not_include: { hits: [], ok: true, risk: '' },
  chars: { target: 420, actual: 400, tolerance: 0.3, ok: true },
  slop: { score: 8, grade: 'A' },
  hooks: [],
  ...over,
});

const beat = (over: Partial<BeatView>): BeatView => ({
  id: 'b01',
  title: '试探',
  purpose: 'hook',
  summary: '',
  target_chars: 380,
  must_include: [],
  must_not_include: [],
  delta: '',
  handoff_to_next: '',
  hook_refs: [],
  status: 'todo',
  binding: 'unbound',
  ...over,
});

describe('beatChip（节拍步进条状态）', () => {
  it('maps done→已写 / drafting→起草中 / todo→待写 / dropped→弃用', () => {
    expect(beatChip(beat({ status: 'done', binding: 'bound' }))).toEqual({ state: 'done', label: '已写' });
    expect(beatChip(beat({ status: 'drafting', binding: 'empty' }))).toEqual({ state: 'drafting', label: '起草中' });
    expect(beatChip(beat({ status: 'todo', binding: 'empty' }))).toEqual({ state: 'todo', label: '待写' });
    expect(beatChip(beat({ status: 'dropped', binding: 'unbound' }))).toEqual({ state: 'dropped', label: '弃用' });
  });
});

describe('P2-2 多拍扩写进行态匹配（expandBidSet / expandingBeats）', () => {
  const all = [beat({ id: 'b01', title: '开场' }), beat({ id: 'b02', title: '冲突' }), beat({ id: 'b03', title: '收尾' })];

  it('matches both single-beat and comma-joined multi-beat expandBid', () => {
    expect([...expandBidSet('b01')]).toEqual(['b01']);
    expect([...expandBidSet('b01,b02')]).toEqual(['b01', 'b02']);
    expect(expandingBeats(all, 'b01', true).map((b) => b.id)).toEqual(['b01']);
    expect(expandingBeats(all, 'b01,b02', true).map((b) => b.id)).toEqual(['b01', 'b02']);
  });

  it('returns empty when busyExpand is false or expandBid is empty', () => {
    expect(expandingBeats(all, 'b01,b02', false)).toEqual([]);
    expect(expandingBeats(all, '', true)).toEqual([]);
  });
});

describe('countCharsStrip / sceneBodyChars（字数口径镜像）', () => {
  it('strips HTML comments and counts non-whitespace chars', () => {
    expect(countCharsStrip('林晚开门。<!-- ms:beat b02 -->')).toBe(5);
    expect(countCharsStrip('a b\n c')).toBe(3);
    expect(countCharsStrip('<!-- 整行注释\n跨行 -->正文')).toBe(2);
  });

  it('sceneBodyChars excludes fence lines and beat anchors', () => {
    const text = [
      '<!-- ms:scene s01 pov=lin_wan -->',
      '<!-- ms:beat b01 -->',
      '更夫敲响三更。',
      '',
      '有人叩门。',
      '<!-- /ms:scene -->',
      '围栏外的字不算',
    ].join('\n');
    // 围栏内正文 = 更夫敲响三更。(7) + 有人叩门。(5) = 12；锚是注释被剥掉
    expect(sceneBodyChars(text, { start_line: 1, end_line: 6 })).toBe(12);
    // 开闭围栏相邻 → 正文为空（锚后无正文的「empty」绑定就是这种形态）
    expect(sceneBodyChars('<!-- ms:scene s01 -->\n正文一。\n正文二。\n<!-- /ms:scene -->', { start_line: 1, end_line: 4 })).toBe(8);
  });
});

describe('预算条（数字 = 各层字数之和）', () => {
  const rows: LayerRowView[] = [
    { name: 'style', cap: 600, used: 320, shrunk_tier: null, trimmed: [] },
    { name: 'recent', cap: 500, used: 500, shrunk_tier: 1, trimmed: ['n000001'] },
    { name: 'cast', cap: 300, used: 2894, shrunk_tier: 0, trimmed: [] },
  ];
  it('sumLayerChars adds every layer used', () => {
    expect(sumLayerChars(rows)).toBe(3714);
    expect(sumLayerChars([])).toBe(0);
  });
  it('budgetPct clamps to 0..100 and rounds', () => {
    expect(budgetPct(3714, 4000)).toBe(93);
    expect(budgetPct(4200, 4000)).toBe(100);
    expect(budgetPct(0, 4000)).toBe(0);
  });
  it('layerNote marks elasticity order / never-drop / shrink tier / trimmed / absent', () => {
    expect(layerNote('cast', rows[2])).toBe('在场卡 · 弹性 ③ · 收缩至 300 字');
    expect(layerNote('recent', rows[1])).toBe('本章尾部 · 弹性 ① · 收缩至 500 字 · 另有 1 条未展开');
    expect(layerNote('style', rows[0])).toBe('风格 · 固定');
    expect(layerNote('hooks', { cap: 600, used: 120, shrunk_tier: null, trimmed: [] }, 'present')).toBe(
      '伏笔 · 永不丢弃',
    );
    expect(layerNote('recalled', { cap: 400, used: 0, shrunk_tier: null, trimmed: [] }, 'absent')).toBe(
      '语义召回 · 固定 · 缺席',
    );
  });
});

describe('contractReport（契约检查徽章）', () => {
  it('counts 3 base items when the beat has no hook refs', () => {
    const r = contractReport(okChecks());
    expect(r).toMatchObject({ passed: 3, total: 3, ok: true, fails: [], leaks: [] });
  });
  it('lists missing must_include words and leaks', () => {
    const r = contractReport(
      okChecks({
        must_include: { missing: ['乳名', '袖中匕首'], ok: false },
        must_not_include: { hits: ['顾岩'], ok: false, risk: '泄漏风险' },
      }),
    );
    expect(r.ok).toBe(false);
    expect(r.passed).toBe(1);
    expect(r.total).toBe(3);
    expect(r.fails[0]).toContain('乳名');
    expect(r.fails[1]).toBe('出现禁写词');
    expect(r.leaks).toEqual(['顾岩']);
  });
  it('counts chars tolerance failure with the exact numbers', () => {
    const r = contractReport(
      okChecks({ chars: { target: 420, actual: 1200, tolerance: 0.3, ok: false } }),
    );
    expect(r.fails[0]).toBe('字数 1200 超出目标 420 ±30%');
  });
  it('hook keyword rows count as items only when keywords exist', () => {
    const r = contractReport(
      okChecks({ hooks: [{ id: 'h003', keywords: [{ kw: '玉佩', found: true }] }] }),
    );
    expect(r.total).toBe(4);
    expect(r.ok).toBe(true);
    const r2 = contractReport(
      okChecks({ hooks: [{ id: 'h004', keywords: [{ kw: '脚印', found: false }] }] }),
    );
    expect(r2.total).toBe(4);
    expect(r2.ok).toBe(false);
    expect(r2.fails[0]).toContain('h004');
    const r3 = contractReport(okChecks({ hooks: [{ id: 'h009', keywords: [] }] }));
    expect(r3.total).toBe(3);
  });
  it('slopBadge shows grade and score', () => {
    expect(slopBadge(okChecks())).toBe('文风 A 级 · 8 分');
  });
});

describe('candidateSummary / ghostTitle', () => {
  it('takes the first two non-empty lines and truncates', () => {
    expect(candidateSummary('第一段。\n\n第二段。')).toBe('第一段。 第二段。');
    expect(candidateSummary('x'.repeat(200)).length).toBe(121);
    expect(candidateSummary('')).toBe('（空）');
  });
  it('ghostTitle follows 「b04 匕首 · 待写 · 目标 380 字」', () => {
    expect(ghostTitle(beat({ id: 'b04', title: '匕首', target_chars: 380 }))).toBe(
      'b04 匕首 · 待写 · 目标 380 字',
    );
  });
});

describe('锚点定位与 hunk 构建', () => {
  const spans = { b01: { start_line: 5, end_line: 9 }, b04: { start_line: 12, end_line: 11 } };
  it('insertLineAfterAnchor returns 0-based line right after the anchor', () => {
    expect(insertLineAfterAnchor(spans, 'b01')).toBe(4);
    expect(insertLineAfterAnchor(spans, 'b04')).toBe(11);
    expect(insertLineAfterAnchor(spans, 'b99')).toBeNull();
  });
  it('findAnchorLine locates the exact anchor comment', () => {
    const text = '第一行\n  <!-- ms:beat b02 -->  \n第三行';
    expect(findAnchorLine(text, 'b02')).toBe(1);
    expect(findAnchorLine(text, 'b03')).toBeNull();
  });
  it('buildInsertHunk produces an insert hunk with trimmed lines', () => {
    expect(buildInsertHunk('第一段。\n第二段。\n', 4)).toEqual({
      old_start: 4,
      old_end: 4,
      new_lines: ['第一段。', '第二段。'],
    });
  });
  it('contextTail keeps the previous lines above the insert point', () => {
    const text = ['一', '二', '三', '四'].join('\n');
    expect(contextTail(text, 3)).toBe('一\n二\n三');
    expect(contextTail('', 0)).toBe('（此处还没有正文）');
  });
});

describe('围栏属性（parseFenceLine / serializeFenceLine）', () => {
  it('parses sid and quoted attrs', () => {
    expect(parseFenceLine('<!-- ms:scene s02 pov=lin_wan present="lin_wan messenger" title="对坐" -->')).toEqual({
      sid: 's02',
      attrs: { pov: 'lin_wan', present: 'lin_wan messenger', title: '对坐' },
    });
    expect(parseFenceLine('不是围栏')).toEqual({ sid: '', attrs: {} });
  });
  it('round-trips and quotes values containing spaces', () => {
    const line = serializeFenceLine('s03', { pov: 'lin_wan', time: '三更 夜' });
    expect(line).toBe('<!-- ms:scene s03 pov=lin_wan time="三更 夜" -->');
    expect(parseFenceLine(line)).toEqual({ sid: 's03', attrs: { pov: 'lin_wan', time: '三更 夜' } });
  });
});

describe('contextPreviewText（看完整提示词 ↔ expand 第①节）', () => {
  it('joins non-empty layers as ### key sections and skips empty ones', () => {
    expect(
      contextPreviewText({ style: '克制、冷。', recalled: '', recent: '更夫敲响三更。' }),
    ).toBe('### style\n克制、冷。\n\n### recent\n更夫敲响三更。');
    expect(contextPreviewText({})).toBe('（本章尚无已写正文与设定）');
  });
});
