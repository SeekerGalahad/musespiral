/**
 * B1-S4 三栏对照式提案裁决抽屉（Wave B-1 §3.5.4 / §四 B1-S4）。只能由
 * `import('./book_patch_drawer')` 按点击懒加载（§二风险 6：与 book_panels 共块会顶穿
 * 24,576B 块档）。三栏：左=原句（±5 行 + quote 高亮 + 跳行）/ 中=`before → after` 对照卡
 * （conflict / confidence / stale 可读原因）/ 右=采纳后效果。硬性点（00 裁决 D3）：批量
 * 只收高置信（≥0.67），中置信留给人；`stale` 显示可读原因且不可采纳；conflict 默认不勾。
 */
import { el as elBase } from '../core/dom';
import { confBadge, findQuoteLine, kindLabel, proposalSummary, type ProposalView } from './book_panels';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids = children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}
export interface DiffPreview { field_label: string; before: string; after: string; op: string }
export interface EnrichedProposalView extends ProposalView {
  line_no?: number | null;
  diff?: DiffPreview;
  stale_reason?: 'text_changed' | 'state_changed' | null;
}

/** 左栏引证半径（±5 行，§3.5.4）。 */
export const CONTEXT_RADIUS = 5;
const UNSET = '(无)';
type Staleish = Pick<ProposalView, 'status'> & Pick<EnrichedProposalView, 'stale_reason'>;

// ── 纯函数（vitest 锁；口径对齐 B1-S1 后端 + 00 裁决 D3） ────────────────

/** stale：重开整批标 stale（status）或实时预判（stale_reason）任一成立。 */
export function isStale(p: Staleish): boolean {
  return p.status === 'stale' || !!p.stale_reason;
}
/** stale 的可读原因（非 stale → 空串；界面据此决定是否渲染原因行）。 */
export function staleReasonText(p: Staleish): string {
  if (p.status === 'stale') {
    return '正文已改：重开这一章时整批标为作废。作废条不可采纳——重开→改正文→再定稿会重新抽取。';
  }
  if (p.stale_reason === 'text_changed') {
    return '正文改过了：这条引用的原句已不在当前正文里，采纳会把旧状态写到你改过的段落上。';
  }
  if (p.stale_reason === 'state_changed') {
    return '设定已变：抽取后设定被改过，这条的「旧状态」不再成立（采纳会覆盖别人的改动）。';
  }
  return '';
}
/** 批量出口白名单：pending、无 conflict、未作废、高置信（三口径合一）。 */
export function batchEligible(p: EnrichedProposalView): boolean {
  return p.status === 'pending' && !p.conflict && !isStale(p) && confBadge(p).high;
}
/** 抽屉初始勾选 = 批量白名单（中置信/冲突/作废一律不勾）。 */
export function defaultCheckedIds(list: readonly EnrichedProposalView[]): string[] {
  return list.filter(batchEligible).map((p) => p.id);
}
/** 提交前的最后一道过滤：勾选集即便被篡改，批量出口也绝不含白名单外的条目。 */
export function actionIds(checked: Iterable<string>, list: readonly EnrichedProposalView[]): string[] {
  const ok = new Set(list.filter(batchEligible).map((p) => p.id));
  return [...checked].filter((id) => ok.has(id));
}
/** 右栏「采纳后效果」一行：优先用后端 diff.after，缺省退回提案摘要。 */
export function effectText(p: EnrichedProposalView): string {
  const after = p.diff && typeof p.diff.after === 'string' ? p.diff.after.trim() : '';
  return after || proposalSummary(p);
}
/** 中栏对照：旧状态（缺省 `(无)`）/ 新提案 / 字段名；无 diff 时用摘要兜底。 */
export function diffView(p: EnrichedProposalView): { label: string; before: string; after: string } {
  const d = p.diff;
  if (!d) return { label: kindLabel(p.kind), before: UNSET, after: proposalSummary(p) };
  return { label: d.field_label || kindLabel(p.kind), before: d.before || UNSET, after: d.after || UNSET };
}
/** 1 基行号：当前正文里找 quote（正文优先），找不到退回后端 line_no，越界回 null。 */
export function proposalLine(docText: string, p: EnrichedProposalView): number | null {
  const text = String(docText ?? '');
  const quote = String(p.source?.quote || '');
  const hit = quote ? findQuoteLine(text, quote) : null;
  if (hit !== null) return hit;
  const n = Number(p.line_no);
  return Number.isFinite(n) && n >= 1 && n <= text.split('\n').length ? Math.trunc(n) : null;
}
export interface Segment { text: string; hit: boolean }
export interface ContextLine { no: number; target: boolean; segs: Segment[] }

/** quote 在正文里的字符区间（trim 后首次出现；找不到 → null）。 */
export function quoteRange(docText: string, quote: string): { start: number; end: number } | null {
  const q = String(quote ?? '').trim();
  if (!q) return null;
  const idx = String(docText ?? '').indexOf(q);
  return idx < 0 ? null : { start: idx, end: idx + q.length };
}
/** 原句上下文切片：目标行 ±radius 行（首尾截齐），行内标出 quote 命中段（可跨行）。 */
export function contextLines(
  docText: string,
  line1: number | null,
  quote = '',
  radius = CONTEXT_RADIUS,
): ContextLine[] {
  const text = String(docText ?? '');
  if (!text || line1 === null || !Number.isFinite(line1)) return [];
  const lines = text.split('\n');
  const target = Math.trunc(line1);
  if (target < 1 || target > lines.length) return [];
  const range = quoteRange(text, quote);
  const out: ContextLine[] = [];
  let start = 0;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const no = i + 1;
    if (no >= target - radius && no <= target + radius) {
      const a = range ? Math.max(start, range.start) : 0;
      const b = range ? Math.min(start + line.length, range.end) : 0;
      const segs: Segment[] = a < b
        ? [
            ...(a > start ? [{ text: line.slice(0, a - start), hit: false }] : []),
            { text: line.slice(a - start, b - start), hit: true },
            ...(b < start + line.length ? [{ text: line.slice(b - start), hit: false }] : []),
          ]
        : [{ text: line, hit: false }];
      out.push({ no, target: no === target, segs });
    }
    start += line.length + 1; // +1 = '\n'
  }
  return out;
}

// ── 抽屉（挂到 hosts.dialog；焦点默认落安全项） ──────────────────────────

export interface AdoptOutcome { adopted: string[]; stale: string[]; proposals?: readonly EnrichedProposalView[] }
export interface AdoptResolution { adopted: string[]; stale: string[]; kind: 'ok' | 'warn'; message: string }

/** 根据后端 `/api/book/patch/adopt` 返回的 `{adopted, stale}` 归类本次提交结果（不把 stale 当绿成功）。 */
export function resolveAdoptOutcome(requestedIds: readonly string[], res?: AdoptOutcome | void): AdoptResolution {
  const req = new Set(requestedIds);
  const adopted = res && Array.isArray(res.adopted) ? res.adopted.filter((id) => req.has(id)) : [...requestedIds];
  const stale = res && Array.isArray(res.stale) ? res.stale.filter((id) => req.has(id)) : [];
  if (stale.length) {
    const head = adopted.length ? `已采纳 ${adopted.length} 条；` : '';
    return { adopted, stale, kind: 'warn', message: `${head}${stale.length} 条已作废（设定或正文已变），未能采纳；已刷新提案列表。` };
  }
  return {
    adopted,
    stale: [],
    kind: adopted.length ? 'ok' : 'warn',
    message: adopted.length ? `已提交采纳 ${adopted.length} 条（每条都留快照）` : '没有可采纳的提案。',
  };
}

/** 采纳/作废后用服务端最新提案快照刷新抽屉行（更新其余条目的 stale_reason/status/diff）。 */
export function mergeRefreshedRows(
  current: readonly EnrichedProposalView[],
  fresh: readonly EnrichedProposalView[] | undefined,
  staleIds: readonly string[],
): EnrichedProposalView[] {
  const staleSet = new Set(staleIds);
  const freshById = new Map((fresh || []).map((p) => [p.id, p]));
  return current.map((row) => {
    const next = freshById.get(row.id);
    if (next) return staleSet.has(row.id) && !isStale(next) ? { ...next, status: 'stale', stale_reason: next.stale_reason || 'state_changed' } : next;
    return staleSet.has(row.id) ? { ...row, status: 'stale', stale_reason: row.stale_reason || 'state_changed' } : row;
  });
}

export interface PatchDrawerOpts {
  dialogHost: HTMLElement;
  docText: string;
  proposals: readonly EnrichedProposalView[];
  onAdopt: (ids: string[]) => Promise<AdoptOutcome | void>;
  onDiscard: (ids: string[]) => Promise<void>;
  onJumpLine: (line1: number) => void;
}

export function openPatchReviewDrawer(opts: PatchDrawerOpts): void {
  const prevFocus = (typeof document !== 'undefined' ? document.activeElement : null) as HTMLElement | null;
  let rows = opts.proposals.filter((p) => p.status === 'pending' || p.status === 'stale');
  const killed = rows.filter(isStale);
  let activeId = (rows.find((p) => p.status === 'pending' && !isStale(p)) || rows[0] || { id: '' }).id;
  let busy = false;
  const checked = new Set<string>(defaultCheckedIds(rows));
  const settled = new Map<string, 'adopted' | 'discarded'>();

  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg bk-dlg-wide bk-pdr', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'bk-pdr-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-pdr-title' }, `三栏对照裁决 · ${rows.length - killed.length} 条待裁决`));
  dlg.appendChild(el('p', { className: 'bk-dlg-note' },
    '左：这句原话在正文里的位置；中：旧状态 → 新提案；右：勾选后批量提交的效果。提案不会自己写进设定，只有你采纳才写。'));
  if (killed.length) {
    dlg.appendChild(el('p', { className: 'bk-pdr-guide' },
      `${killed.length} 条已作废（正文改过）：作废条不可采纳；重开→改正文→再定稿会重新抽取。`));
  }
  const grid = el('div', { className: 'bk-pdr-body' });
  const bodies: HTMLElement[] = [];
  ['原句', '提案：旧状态 → 新提案', '采纳后效果 · 批量队列'].forEach((head, i) => {
    const body = el('div', { className: 'bk-pdr-scroll' });
    grid.appendChild(el('section', { className: `bk-pdr-col bk-pdr-c${i + 1}`, 'aria-label': head }, [
      el('h3', {}, head),
      body,
    ]));
    bodies.push(body);
  });
  dlg.appendChild(grid);
  const [leftBody, midBody, rightBody] = bodies;
  const status = el('p', { className: 'bk-pdr-status', 'data-k': 'muted' });
  const closeBtn = el('button', { className: 'btn', type: 'button' }, '关闭');
  const discardBtn = el('button', { className: 'btn', type: 'button' }, '丢弃所选');
  const adoptBtn = el('button', { className: 'btn btn-primary', type: 'button' }, '采纳所选');
  dlg.appendChild(status);
  dlg.appendChild(el('div', { className: 'bk-dlg-foot' }, [closeBtn, discardBtn, adoptBtn]));
  backdrop.appendChild(dlg);
  opts.dialogHost.innerHTML = '';
  opts.dialogHost.appendChild(backdrop);

  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    if ((ev as KeyboardEvent).key === 'Escape') { ev.preventDefault(); close(); }
  });
  const note = (body: HTMLElement, text: string, cls = 'bk-pdr-note'): void => {
    body.appendChild(el('p', { className: cls }, text));
  };
  const quoteEl = (quote: string): HTMLElement | null =>
    quote ? el('blockquote', { className: 'bk-pdr-quote' }, `「${quote}」`) : null;
  const active = (): EnrichedProposalView | null => rows.find((p) => p.id === activeId) || null;
  const togglePick = (id: string, on: boolean): void => { if (on) checked.add(id); else checked.delete(id); };

  const paintLeft = (): void => {
    leftBody.innerHTML = '';
    const p = active();
    if (!p) return note(leftBody, '没有待裁决的提案。');
    const quote = String(p.source?.quote || '');
    const line = proposalLine(opts.docText, p);
    if (line === null) {
      note(leftBody, '原句已不在当前正文里（正文改过）：无法定位引证行。');
      const q = quoteEl(quote);
      if (q) leftBody.appendChild(q);
      return;
    }
    const head = el('div', { className: 'bk-pdr-ctx-head' }, [
      el('span', { className: 'bk-pdr-ctx-line' }, `第 ${line} 行`),
      ...(quote && !quoteRange(opts.docText, quote) ? [el('span', { className: 'badge badge-warn' }, '原句已不在正文')] : []),
    ]);
    const jump = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '跳回编辑器此行');
    jump.addEventListener('click', () => opts.onJumpLine(line));
    head.appendChild(jump);
    leftBody.appendChild(head);
    const ol = el('ol', { className: 'bk-pdr-ctx', start: String(Math.max(1, line - CONTEXT_RADIUS)) });
    for (const row of contextLines(opts.docText, line, quote)) {
      const li = el('li', { className: 'bk-pdr-line', 'data-target': row.target ? '1' : '0' });
      for (const seg of row.segs) {
        if (!seg.text) continue;
        li.appendChild(seg.hit ? el('mark', { className: 'bk-pdr-mark' }, seg.text) : document.createTextNode(seg.text));
      }
      ol.appendChild(li);
    }
    leftBody.appendChild(ol);
    const q = quoteEl(quote);
    if (q) leftBody.appendChild(q);
  };

  const paintMid = (): void => {
    midBody.innerHTML = '';
    const p = active();
    if (!p) return note(midBody, '点右侧任一条查看对照。');
    const d = diffView(p);
    const conf = confBadge(p);
    const stale = isStale(p);
    midBody.appendChild(el('div', { className: 'bk-pdr-diff' }, [
      el('div', { className: 'bk-pdr-diff-top' }, [
        el('span', { className: 'bk-pdr-field' }, d.label),
        el('span', { className: `badge${conf.high ? ' badge-ok' : ''}` }, conf.label),
        el('span', { className: 'badge' }, kindLabel(p.kind)),
        ...(p.conflict ? [el('span', { className: 'badge badge-err' }, '与当前设定冲突')] : []),
        ...(stale ? [el('span', { className: 'badge badge-warn' }, '已作废')] : []),
      ]),
      el('p', { className: 'bk-pdr-before' }, d.before),
      el('p', { className: 'bk-pdr-arrow', 'aria-hidden': 'true' }, '↓'),
      el('p', { className: 'bk-pdr-after' }, d.after),
    ]));
    if (stale) note(midBody, staleReasonText(p), 'bk-pdr-stale');
    else if (p.conflict) note(midBody, '与当前设定冲突：批量出口不收，请逐条判断是否仍然成立。');
    else if (!conf.high) note(midBody, '中置信：批量采纳只收高置信，这一条留给逐条裁决。');
    if (settled.has(p.id)) return note(midBody, settled.get(p.id) === 'adopted' ? '已提交采纳。' : '已丢弃。');
    if (stale) return; // 硬性点：stale 不可采纳（也不提供单条出口）
    const one = el('button', { className: 'btn btn-sm', type: 'button' }, '采纳这一条');
    one.addEventListener('click', () => void run('adopted', [p.id]));
    const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃这一条');
    drop.addEventListener('click', () => void run('discarded', [p.id]));
    midBody.appendChild(el('div', { className: 'bk-pdr-acts' }, [one, drop]));
  };

  const paintRight = (): void => {
    rightBody.innerHTML = '';
    if (!rows.length) return note(rightBody, '没有待裁决或已作废的提案。');
    for (const p of rows) {
      const stale = isStale(p);
      const eligible = batchEligible(p);
      const conf = confBadge(p);
      const row = el('div', { className: 'bk-pdr-item', 'data-active': p.id === activeId ? '1' : '0', 'data-stale': stale ? '1' : '0' });
      const cb = el('input', { className: 'bk-pdr-cb', type: 'checkbox', 'aria-label': `选择：${proposalSummary(p)}` });
      cb.checked = checked.has(p.id);
      cb.disabled = !eligible || settled.has(p.id);
      cb.addEventListener('change', () => { togglePick(p.id, cb.checked); paintFoot(); });
      const badge = stale ? ['badge-warn', '已作废'] : [conf.high ? 'badge-ok' : '', conf.label];
      const pick = el('button', { className: 'bk-pdr-pick', type: 'button' }, [
        el('span', { className: 'bk-pdr-kind' }, kindLabel(p.kind)),
        el('span', { className: 'bk-pdr-effect' }, effectText(p)),
        el('span', { className: 'bk-pdr-tail' }, [
          el('span', { className: `badge${badge[0] ? ` ${badge[0]}` : ''}` }, badge[1]),
          ...(p.conflict ? [el('span', { className: 'badge badge-err' }, '冲突')] : []),
        ]),
      ]);
      pick.addEventListener('click', () => { activeId = p.id; paint(); });
      row.appendChild(cb);
      row.appendChild(pick);
      const why = stale ? staleReasonText(p) : eligible ? '' : '批量只收高置信/无冲突：这条请在中栏逐条裁决';
      if (why) note(row, why, 'bk-pdr-why');
      rightBody.appendChild(row);
    }
  };

  const paintFoot = (): void => {
    const n = actionIds(checked, rows).length;
    discardBtn.textContent = n ? `丢弃所选 (${n})` : '丢弃所选';
    adoptBtn.textContent = n ? `采纳所选 (${n})` : '采纳所选';
    discardBtn.disabled = busy || !n;
    adoptBtn.disabled = busy || !n;
    adoptBtn.title = '批量出口只收高置信（≥67%）、无冲突、未作废的提案';
    discardBtn.title = '只标记为已丢弃，不写设定';
  };

  const paint = (): void => {
    paintLeft();
    paintMid();
    paintRight();
    paintFoot();
  };

  async function run(kind: 'adopted' | 'discarded', ids: string[]): Promise<void> {
    if (busy || !ids.length) return;
    const verb = kind === 'adopted' ? '采纳' : '丢弃';
    busy = true;
    paintFoot();
    status.dataset.k = 'muted';
    status.style.color = '';
    status.textContent = `正在提交 ${ids.length} 条${verb}…`;
    try {
      if (kind === 'adopted') {
        const res = await opts.onAdopt(ids);
        const out = resolveAdoptOutcome(ids, res);
        for (const id of out.adopted) {
          settled.set(id, 'adopted');
          checked.delete(id);
        }
        rows = mergeRefreshedRows(rows, res ? res.proposals : undefined, out.stale);
        for (const r of rows) {
          if (isStale(r)) checked.delete(r.id);
        }
        status.dataset.k = out.kind;
        status.style.color = out.kind === 'warn' ? 'var(--amber)' : '';
        status.textContent = out.message;
      } else {
        await opts.onDiscard(ids);
        for (const id of ids) {
          settled.set(id, 'discarded');
          checked.delete(id);
        }
        status.dataset.k = 'ok';
        status.style.color = '';
        status.textContent = `已丢弃 ${ids.length} 条（设定未动）`;
      }
    } catch {
      status.dataset.k = 'err';
      status.style.color = '';
      status.textContent = '提交没有完成（设定未改）；右栏消息条给出原因，可重试。';
    } finally {
      busy = false;
      const cur = active();
      if (!cur || settled.has(cur.id)) {
        const next = rows.find((p) => !settled.has(p.id) && (p.status === 'pending' || isStale(p)));
        if (next) activeId = next.id;
      }
      paint();
    }
  }

  closeBtn.addEventListener('click', close);
  adoptBtn.addEventListener('click', () => void run('adopted', actionIds(checked, rows)));
  discardBtn.addEventListener('click', () => void run('discarded', actionIds(checked, rows)));
  paint();
  closeBtn.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）
}
