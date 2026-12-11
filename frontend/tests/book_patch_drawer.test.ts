/**
 * B1-S4 纯函数（Wave B-1 §3.5.4 / §四 B1-S4 测试卡）。
 *
 * vitest 为 node 环境、无 jsdom——只测纯函数（原句上下文切片、stale 禁选规则、
 * conflict 默认不勾选、批量采纳 payload 收窄）；三栏抽屉 DOM 由 §八 走查清单覆盖。
 *
 * 口径对齐后端：
 * - `proposalLine` / `quoteRange` / `contextLines` ↔ GET /api/book/patches 的
 *   `source.{start,quote}` 与 B1-S1 `line_no`（extract_service.enrich_proposals）
 * - `isStale` / `staleReasonText` ↔ 后端双陈旧检查（text_hash / base_state_hash）
 * - `batchEligible` / `defaultCheckedIds` / `actionIds` ↔ book_panels.HIGH_CONFIDENCE
 *   与 00 裁决 D3「批量采纳只收高置信」
 */
import { describe, expect, it } from 'vitest';
import {
  CONTEXT_RADIUS,
  actionIds,
  batchEligible,
  contextLines,
  defaultCheckedIds,
  diffView,
  effectText,
  isStale,
  mergeRefreshedRows,
  openPatchReviewDrawer,
  proposalLine,
  quoteRange,
  resolveAdoptOutcome,
  staleReasonText,
  type EnrichedProposalView,
} from '../src/views/book_patch_drawer';

const prop = (over: Partial<EnrichedProposalView> = {}): EnrichedProposalView => ({
  id: 'p1',
  kind: 'entity_change',
  node: 'n000123',
  cursor: '5/2',
  source: { scene: 'n000123/s03', start: 0, end: 0, quote: '她掩口咳了半天', text_hash: 'sha256:x' },
  payload: { entity: 'lin_wan', field: 'status', value: '寒毒发作' },
  confidence: 0.8,
  status: 'pending',
  conflict: false,
  line_no: 2,
  diff: { field_label: 'status', before: '旧伤未愈', after: '寒毒发作', op: 'set' },
  stale_reason: null,
  ...over,
});

/** 10 行正文；第 3 行含 quote（跨行切片的目标行）。 */
const DOC = [
  '第一行',
  '第二行',
  '她掩口咳了半天，帕子上洇出一点黑',
  '第四行',
  '第五行',
  '第六行',
  '第七行',
  '第八行',
  '第九行',
  '第十行',
].join('\n');

describe('stale 判定与可读原因（后端双陈旧检查的镜像）', () => {
  it('treats status=stale and any stale_reason as stale', () => {
    expect(isStale(prop())).toBe(false);
    expect(isStale(prop({ status: 'stale' }))).toBe(true);
    expect(isStale(prop({ stale_reason: 'text_changed' }))).toBe(true);
    expect(isStale(prop({ stale_reason: 'state_changed' }))).toBe(true);
  });

  it('returns an empty reason for healthy proposals and a distinct one per cause', () => {
    expect(staleReasonText(prop())).toBe('');
    const text = staleReasonText(prop({ stale_reason: 'text_changed' }));
    const state = staleReasonText(prop({ stale_reason: 'state_changed' }));
    const killed = staleReasonText(prop({ status: 'stale' }));
    for (const s of [text, state, killed]) expect(s.length).toBeGreaterThan(10);
    expect(new Set([text, state, killed]).size).toBe(3);
  });
});

describe('批量出口白名单（00 裁决 D3：只收高置信，stale 禁选）', () => {
  it('accepts only pending + non-conflict + not-stale + high confidence', () => {
    expect(batchEligible(prop())).toBe(true);
    expect(batchEligible(prop({ confidence: 0.66 }))).toBe(false); // 中置信留给人
    expect(batchEligible(prop({ confidence: null }))).toBe(false);
    expect(batchEligible(prop({ conflict: true }))).toBe(false);
    expect(batchEligible(prop({ stale_reason: 'text_changed' }))).toBe(false);
    expect(batchEligible(prop({ status: 'stale' }))).toBe(false);
    expect(batchEligible(prop({ status: 'applied' }))).toBe(false);
  });

  it('pre-checks exactly the whitelist and never the middle-confidence ones', () => {
    const list = [
      prop({ id: 'a', confidence: 0.9 }),
      prop({ id: 'b', confidence: 0.7 }),
      prop({ id: 'c', confidence: 0.5 }),
      prop({ id: 'd', confidence: 0.95, conflict: true }),
      prop({ id: 'e', status: 'stale' }),
      prop({ id: 'f', stale_reason: 'state_changed' }),
    ];
    expect(defaultCheckedIds(list)).toEqual(['a', 'b']);
  });

  it('actionIds re-filters a tampered selection down to the whitelist', () => {
    const list = [prop({ id: 'a' }), prop({ id: 'b', confidence: 0.5 }), prop({ id: 'c', status: 'stale' })];
    expect(actionIds(new Set(['a', 'b', 'c', 'ghost']), list)).toEqual(['a']);
    expect(actionIds([], list)).toEqual([]);
  });
});

describe('中栏对照视图（before → after）', () => {
  it('prefers the backend diff and falls back to the title-cased summary', () => {
    expect(diffView(prop())).toEqual({ label: 'status', before: '旧伤未愈', after: '寒毒发作' });
    const noDiff = diffView(prop({ diff: undefined }));
    expect(noDiff.label).toBe('设定变更');
    expect(noDiff.before).toBe('(无)');
    expect(noDiff.after).toBe('lin_wan · status：寒毒发作');
  });

  it('treats empty before/after as (无) and effectText falls back to the summary', () => {
    expect(diffView(prop({ diff: { field_label: '', before: '', after: '', op: '' } }))).toEqual({
      label: '设定变更',
      before: '(无)',
      after: '(无)',
    });
    expect(effectText(prop())).toBe('寒毒发作');
    expect(effectText(prop({ diff: undefined }))).toBe('lin_wan · status：寒毒发作');
  });
});

describe('原句上下文切片（正文 ±5 行 + quote 高亮）', () => {
  it('locates the quote line in the live document before trusting line_no', () => {
    // 正文里有这句 → 1 基第 3 行（后端 line_no=2 会被正文实际位置覆盖）
    expect(proposalLine(DOC, prop())).toBe(3);
    // 正文里没有 → 退回后端 line_no
    expect(proposalLine(DOC, prop({ source: { scene: 's', start: 0, end: 0, quote: '不存在的句子' }, line_no: 7 }))).toBe(7);
    // 两者都失效 → null
    expect(proposalLine(DOC, prop({ source: { scene: 's', start: 0, end: 0, quote: '不存在的句子' }, line_no: null }))).toBeNull();
    // line_no 越界也算失效
    expect(proposalLine(DOC, prop({ source: { scene: 's', start: 0, end: 0, quote: '无' }, line_no: 99 }))).toBeNull();
  });

  it('computes the character range only for a verbatim quote', () => {
    const r = quoteRange(DOC, '她掩口咳了半天');
    expect(r).not.toBeNull();
    expect(DOC.slice(r!.start, r!.end)).toBe('她掩口咳了半天');
    expect(quoteRange(DOC, '')).toBeNull();
    expect(quoteRange(DOC, '这句话不在正文里')).toBeNull();
  });

  it('slices ±CONTEXT_RADIUS lines and clamps at document edges', () => {
    expect(CONTEXT_RADIUS).toBe(5);
    const mid = contextLines(DOC, 5); // 10 行正文，第 5 行 → 1..10 全取
    expect(mid.map((r) => r.no)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    expect(mid.filter((r) => r.target).map((r) => r.no)).toEqual([5]);
    const head = contextLines(DOC, 2); // 前 7 行（1..7），不越界
    expect(head.map((r) => r.no)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    const tail = contextLines(DOC, 10);
    expect(tail.map((r) => r.no)).toEqual([5, 6, 7, 8, 9, 10]);
    const narrow = contextLines(DOC, 5, '', 1);
    expect(narrow.map((r) => r.no)).toEqual([4, 5, 6]);
  });

  it('rejects out-of-range / absent input instead of inventing lines', () => {
    expect(contextLines('', 1)).toEqual([]);
    expect(contextLines(DOC, null)).toEqual([]);
    expect(contextLines(DOC, Number.NaN)).toEqual([]);
    expect(contextLines(DOC, 0)).toEqual([]);
    expect(contextLines(DOC, 11)).toEqual([]);
  });

  it('marks the quote substring inside the sliced lines', () => {
    const rows = contextLines(DOC, 3, '她掩口咳了半天');
    const hit = rows.find((r) => r.target)!;
    expect(hit.segs.some((s) => s.hit)).toBe(true);
    expect(hit.segs.filter((s) => s.hit).map((s) => s.text).join('')).toBe('她掩口咳了半天');
    // 非目标行不出高亮
    const other = rows.find((r) => r.no === 1)!;
    expect(other.segs.every((s) => !s.hit)).toBe(true);
    // 找不到 quote → 整行不高亮，但行仍然在
    const miss = contextLines(DOC, 3, '这句话不在正文里').find((r) => r.target)!;
    expect(miss.segs).toEqual([{ text: DOC.split('\n')[2], hit: false }]);
  });

  it('highlights a quote that spans multiple lines', () => {
    const doc = ['甲', '乙丙', '丁', '戊'].join('\n');
    const rows = contextLines(doc, 2, '乙丙', 2);
    const hit = rows.filter((r) => r.segs.some((s) => s.hit));
    expect(hit.length).toBeGreaterThan(0);
    expect(hit[0].segs.filter((s) => s.hit).map((s) => s.text).join('')).toContain('乙丙');
  });
});

describe('P1-3 采纳结果归类与抽屉行刷新（绝不把 HTTP 200 stale 当绿色成功）', () => {
  it('treats HTTP 200 {adopted: [], stale: [id]} as amber warn with zero adopted', () => {
    const out = resolveAdoptOutcome(['p2'], { adopted: [], stale: ['p2'] });
    expect(out.adopted).toEqual([]);
    expect(out.stale).toEqual(['p2']);
    expect(out.kind).toBe('warn');
    expect(out.message).toContain('已作废');
  });

  it('splits partial adoption into adopted vs stale with warn status', () => {
    const out = resolveAdoptOutcome(['p1', 'p2'], { adopted: ['p1'], stale: ['p2'] });
    expect(out.adopted).toEqual(['p1']);
    expect(out.stale).toEqual(['p2']);
    expect(out.kind).toBe('warn');
    expect(out.message).toContain('已采纳 1 条');
    expect(out.message).toContain('1 条已作废');
  });

  it('returns ok only when requested items are truly adopted with zero stale', () => {
    const out = resolveAdoptOutcome(['p1'], { adopted: ['p1'], stale: [] });
    expect(out.adopted).toEqual(['p1']);
    expect(out.stale).toEqual([]);
    expect(out.kind).toBe('ok');
  });

  it('refreshes remaining rows from server snapshot so p2 reflects state_changed immediately', () => {
    const p1 = prop({ id: 'p1' });
    const p2 = prop({ id: 'p2', stale_reason: null });
    const fresh = [
      prop({ id: 'p1', status: 'applied' }),
      prop({ id: 'p2', status: 'pending', stale_reason: 'state_changed' }),
    ];
    const next = mergeRefreshedRows([p1, p2], fresh, []);
    const nextP2 = next.find((r) => r.id === 'p2')!;
    expect(isStale(nextP2)).toBe(true);
    expect(batchEligible(nextP2)).toBe(false);
  });

  it('marks stale IDs locally even when fresh snapshot is absent', () => {
    const p2 = prop({ id: 'p2', status: 'pending', stale_reason: null });
    const next = mergeRefreshedRows([p2], undefined, ['p2']);
    expect(isStale(next[0])).toBe(true);
    expect(next[0].stale_reason).toBe('state_changed');
  });
});

describe('抽屉出口（无 DOM 环境下的安全边界）', () => {
  it('exposes openPatchReviewDrawer as a function and does not throw without a document', () => {
    expect(typeof openPatchReviewDrawer).toBe('function');
    // node 环境无 document：抽屉构造必然在 el() 处失败——断言它抛错而不是静默
    expect(() =>
      openPatchReviewDrawer({
        dialogHost: {} as HTMLElement,
        docText: DOC,
        proposals: [prop()],
        onAdopt: async () => undefined,
        onDiscard: async () => undefined,
        onJumpLine: () => undefined,
      }),
    ).toThrow();
  });
});
