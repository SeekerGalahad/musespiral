/**
 * Tier C F2：book_panels 纯函数（Doc 04 §6.2「frontend/tests/book_*.test.ts」；
 * vitest 为 node 环境、无 jsdom——只测纯函数，DOM 行为由 §八走查覆盖）。
 *
 * 口径对齐后端（02 §三/§四/§五 + C4 已落地面）：
 * - confBadge / highConfidenceIds ↔ 04 §4.4「批量采纳只收高置信」（00 裁决 D3）
 * - proposalSummary ↔ StateProposal.payload（core/fiction/extraction.py）
 * - hookStateBadge ↔ DERIVED_STATES 九态（core/fiction/hooks.py::derive_hook_state）
 * - exemptKey / isExempted ↔ exempt_key_for（键不含措辞与章号）
 * - hookCardLine / timelineLayout ↔ HooksPayload（hooks_service.hooks_view）
 * - auditToAnnotations ↔ pov_service.audit_node 的批注形状（role=pov_auditor）
 * - finalizeCheckRows ↔ lifecycle.finalize 预检 + §4.5 #4 四项
 * - impactRows ↔ lifecycle.reopen_impact 六类
 * - buildMatrix ↔ presence_matrix（pov > present > mention 三态互斥）
 */
import { describe, expect, it } from 'vitest';
import {
  auditToAnnotations,
  buildMatrix,
  codexTypeLabel,
  confBadge,
  exemptKey,
  finalizeCheckRows,
  findQuoteLine,
  highConfidenceIds,
  hookCardLine,
  hookStateBadge,
  impactRows,
  isExempted,
  kindLabel,
  proposalSummary,
  timelineLayout,
  type HookView,
  type ProposalView,
  type PovFinding,
} from '../src/views/book_panels';

const prop = (over: Partial<ProposalView>): ProposalView => ({
  id: 'p1',
  kind: 'entity_change',
  node: 'n000123',
  cursor: '5/2',
  source: { scene: 'n000123/s03', start: 412, end: 431, quote: '她掩口咳了半天', text_hash: 'sha256:x' },
  payload: { entity: 'lin_wan', field: 'status', value: '寒毒发作' },
  confidence: 0.8,
  status: 'pending',
  conflict: false,
  ...over,
});

const hook = (over: Partial<HookView>): HookView => ({
  id: 'h003',
  title: '半块玉佩',
  priority: 2,
  status: 'open',
  planted: { cursor: '0/1', scene: 'n000004/s02' },
  planted_chapter_display: 1,
  target_chapter_index: 23,
  derived: 'overdue',
  events: [],
  ...over,
});

describe('置信度与批量采纳白名单（04 §4.4：只收高置信）', () => {
  it('labels 高/中 with percent; null confidence is 中置信 and never high', () => {
    expect(confBadge({ confidence: 0.8 })).toEqual({ label: '高置信 80%', high: true });
    expect(confBadge({ confidence: 0.5 })).toEqual({ label: '中置信 50%', high: false });
    expect(confBadge({ confidence: null })).toEqual({ label: '中置信', high: false });
  });

  it('highConfidenceIds keeps pending + non-conflict + ≥0.67 only', () => {
    const list = [
      prop({ id: 'a', confidence: 0.7 }),
      prop({ id: 'b', confidence: 0.66 }),
      prop({ id: 'c', confidence: 0.9, conflict: true }),
      prop({ id: 'd', confidence: null }),
      prop({ id: 'e', confidence: 0.95, status: 'applied' }),
    ];
    expect(highConfidenceIds(list)).toEqual(['a']);
  });
});

describe('提案内容摘要（按 kind 取 payload 关键字段）', () => {
  it('summarises the five proposal kinds', () => {
    expect(proposalSummary(prop({}))).toBe('lin_wan · status：寒毒发作');
    expect(proposalSummary(prop({ kind: 'new_entity', payload: { name: '更夫老周', type: 'character', identity: '夜巡更夫' } }))).toBe(
      '更夫老周（角色） · 夜巡更夫',
    );
    expect(
      proposalSummary(prop({ kind: 'knowledge_event', payload: { fact: '玉佩是玄铁令的半块', holders: ['gu_yan'] } })),
    ).toBe('玉佩是玄铁令的半块（gu_yan知道了）');
    expect(proposalSummary(prop({ kind: 'hook_event', payload: { hook: 'h003', action: 'advance' } }))).toBe('h003 · advance');
    expect(proposalSummary(prop({ kind: 'timeline', payload: { story_time: '第三日夜' } }))).toBe('第三日夜（n000123/s03）');
    expect(kindLabel('entity_change')).toBe('设定变更');
    expect(kindLabel('unknown')).toBe('unknown');
    expect(codexTypeLabel('character')).toBe('角色');
    expect(codexTypeLabel('weird')).toBe('weird');
  });
});

describe('原句定位（提案「定位」跳回正文）', () => {
  it('finds the 1-based line of a verbatim quote, null when the text changed', () => {
    const text = ['第一行', '她掩口咳了半天，帕子上洇出一点黑', '第三行'].join('\n');
    expect(findQuoteLine(text, '她掩口咳了半天，帕子上洇出一点黑')).toBe(2);
    expect(findQuoteLine(text, '帕子上洇出一点黑')).toBe(2);
    expect(findQuoteLine(text, '这句话不在正文里')).toBeNull();
    expect(findQuoteLine(text, '')).toBeNull();
  });
});

describe('伏笔九态徽章（02 §4.2）', () => {
  it('maps every derived state to a label + tone', () => {
    expect(hookStateBadge('planned')).toEqual({ label: '已登记未写到', tone: '' });
    expect(hookStateBadge('planted')).toEqual({ label: '已埋设', tone: '' });
    expect(hookStateBadge('reinforced')).toEqual({ label: '已加固', tone: '' });
    expect(hookStateBadge('advanced')).toEqual({ label: '已推进', tone: 'ok' });
    expect(hookStateBadge('resolved')).toEqual({ label: '已回收', tone: 'ok' });
    expect(hookStateBadge('mis_resolved')).toEqual({ label: '回收存疑', tone: 'err' });
    expect(hookStateBadge('overdue')).toEqual({ label: '逾期', tone: 'err' });
    expect(hookStateBadge('abandoned')).toEqual({ label: '疑似弃置', tone: 'err' });
    expect(hookStateBadge('dropped')).toEqual({ label: '已放弃', tone: '' });
    expect(hookStateBadge('mystery')).toEqual({ label: 'mystery', tone: '' });
  });
});

describe('豁免键（02 §4.3：不含措辞与章号）', () => {
  it('builds hook:<id>:<code-lower> and detects it on the record', () => {
    expect(exemptKey('h003', 'HOOK_OVERDUE')).toBe('hook:h003:overdue');
    expect(exemptKey('h011', 'HOOK_FORECAST')).toBe('hook:h011:forecast');
    expect(isExempted(hook({ exempt: [{ key: 'hook:h003:overdue', reason: '这是故意的' }] }), 'HOOK_OVERDUE')).toBe(true);
    // 措辞与章号不在键里：换文案、过章节后判定不变
    expect(isExempted(hook({ id: 'h003', exempt: [{ key: 'hook:h003:overdue' }] }), 'HOOK_OVERDUE')).toBe(true);
    expect(isExempted(hook({ id: 'h003' }), 'HOOK_FORECAST')).toBe(false);
  });
});

describe('伏笔列表卡副行', () => {
  it('shows 埋设 / 预计回收 / 关联', () => {
    expect(hookCardLine(hook({}))).toBe('第 1 章埋下 · 预计第 24 章回收');
    expect(hookCardLine(hook({ linked_entities: ['lin_wan', 'gu_yan'] }))).toBe(
      '第 1 章埋下 · 预计第 24 章回收 · 关联：lin_wan、gu_yan',
    );
    expect(hookCardLine(hook({ target_chapter_index: null }))).toBe('第 1 章埋下 · 未设回收章');
  });
});

describe('时间带几何（04 §4.4 伏笔行）', () => {
  it('lays out one band per hook and marks the now line', () => {
    const t = timelineLayout([hook({ id: 'h003', target_chapter_index: 5 }), hook({ id: 'h011', target_chapter_index: null })], 4, {
      h003: [0, 2, 4],
    });
    expect(t.nowChapter).toBe(5);
    expect(t.rows).toHaveLength(2);
    expect(t.rows[0].x1).toBe(92); // 第 1 章 = 左端
    expect(t.rows[0].x2).toBeGreaterThan(t.rows[0].x1);
    expect(t.rows[0].touches).toEqual([1, 3, 5]);
    expect(t.rows[0].color).toBe('var(--crimson)'); // overdue
    expect(t.ticks[0]).toBe(1);
    expect(t.maxChapter).toBeGreaterThanOrEqual(5);
  });

  it('keeps only active/overdue bands when a book has more than 40 hooks', () => {
    const many: HookView[] = [];
    for (let i = 0; i < 45; i += 1) {
      many.push(hook({ id: `h${String(i).padStart(3, '0')}`, derived: i < 30 ? 'resolved' : 'overdue' }));
    }
    const t = timelineLayout(many, 5);
    expect(t.rows).toHaveLength(15);
    expect(t.rows.every((r) => r.color === 'var(--crimson)')).toBe(true);
  });

  it('grows axisY dynamically when a book has 6+ hooks so bars never draw below axisY', () => {
    const list = Array.from({ length: 8 }, (_, i) => hook({ id: `h00${i + 1}` }));
    const t = timelineLayout(list, 3);
    const maxRowBottom = Math.max(...t.rows.map((r) => r.y + 10));
    expect(t.axisY).toBeGreaterThan(maxRowBottom);
  });
});

describe('审计批注映射（role=pov_auditor 走壳的 ! 兜底）', () => {
  it('clamps lines to the document, tags the code and source', () => {
    const findings: PovFinding[] = [
      { code: 'A1', severity: 'error', line: 4, snippet: '顾岩觉得', comment: '内心越界', role: 'pov_auditor', source: 'deterministic' },
      { code: 'D', severity: 'warning', line: 99, snippet: '「谁？」', comment: '无归属台词', role: 'pov_auditor', source: 'llm' },
    ];
    const ann = auditToAnnotations(findings, 10);
    expect(ann[0]).toMatchObject({ role: 'pov_auditor', severity: 'error', line_start: 4, line_end: 4 });
    expect(ann[0].comment).toBe('A1 · 内心越界（规则）');
    expect(ann[1].line_start).toBe(10); // 夹到文档行数内
    expect(ann[1].comment).toContain('模型二遍');
    expect(ann[1].id).not.toBe(ann[0].id);
  });
});

describe('定稿前检查四项（04 §4.5 #4 + 三态行口径）', () => {
  it('blocks on unclosed fences and warns the rest', () => {
    const rows = finalizeCheckRows(
      [{ code: 'SCENE_UNCLOSED', message: 's02 未闭合' }],
      { beats: [{ id: 'b05', title: '咳血', status: 'todo' }] },
      1,
      { ran: true, findings: [{ code: 'A1', severity: 'error', line: 4, snippet: '', comment: '', role: 'pov_auditor', source: 'deterministic' }], coverage: 3 },
      3,
    );
    expect(rows[0].k).toBe('error');
    expect(rows.map((r) => r.k)).toEqual(['error', 'warn', 'warn', 'warn']);
    expect(rows.some((r) => r.k === 'error')).toBe(true); // 主按钮禁用判据
  });

  it('passes clean when nothing is wrong and the audit ran', () => {
    const rows = finalizeCheckRows([], { beats: [{ id: 'b01', title: '试探', status: 'done' }] }, 0, { ran: true, findings: [], coverage: 7 }, 3);
    expect(rows.every((r) => r.k === 'ok')).toBe(true);
    expect(rows.map((r) => r.title)).toEqual(['场景围栏全部闭合', '节拍都已写出', '视角审计无发现']);
  });

  it('warns when the audit has not been run yet', () => {
    const rows = finalizeCheckRows([], null, 0, null, 3);
    expect(rows.some((r) => r.title === '还没做视角审计')).toBe(true);
  });
});

describe('重开影响分析六类（04 §4.5 #5：只列有数据的）', () => {
  it('renders rows for non-empty categories and an ok row when empty', () => {
    const rows = impactRows({
      patches: { applied: [{ id: 'p1', kind: 'entity_change', quote: '寒毒发作' }], pending: [] },
      hooks: [{ id: 'h003', title: '半块玉佩', actions_here: ['advance'] }],
      knowledge_events: [{ id: 'k1', kind: 'learn', fact_id: 'f1', holder: 'gu_yan' }],
      timeline: [{ node: 'n000123' }],
      beats_downstream: [{ node: 'n000124', title: '第六章' }],
      derive_stale: ['n000123'],
    });
    expect(rows).toHaveLength(6);
    expect(rows[0].title).toBe('1 条已采纳的设定变更');
    expect(rows[0].note).toContain('设定变更');
    expect(rows[1].title).toBe('1 条伏笔在本章有事件');
    expect(rows[5].title).toBe('1 项衍生物将标为过期');
    expect(rows.every((r) => r.k === 'warn')).toBe(true);
  });

  it('falls back to a single ok row when nothing is affected', () => {
    expect(impactRows({}).map((r) => r.k)).toEqual(['ok']);
    expect(impactRows(null)).toEqual([]);
  });
});

describe('出场矩阵折叠（02 §5.4：pov > present > mention 互斥取重）', () => {
  it('merges mentions, then present, then pov for the current chapter', () => {
    const grid = buildMatrix(
      [{ id: 'n000001', title: '第一章' }, { id: 'n000123', title: '第五章' }],
      [{ id: 'lin_wan', name: '林晚' }, { id: 'gu_yan', name: '顾岩' }],
      { n000001: { lin_wan: 3, gu_yan: 1 }, n000123: { gu_yan: 2 } },
      [{ attrs: { pov: 'lin_wan', present: 'lin_wan gu_yan' } }],
      'n000123',
    );
    expect(grid.cols.map((c) => c.name)).toEqual(['林晚', '顾岩']);
    expect(grid.cells.n000001).toEqual({ lin_wan: 'mention', gu_yan: 'mention' });
    // 当前章：顾岩在场（命中数被 present 压过），林晚是视角（压过 present）
    expect(grid.cells.n000123).toEqual({ gu_yan: 'present', lin_wan: 'pov' });
  });
});
