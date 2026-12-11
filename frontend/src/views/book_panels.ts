/**
 * Tier C F2：#book 右栏「设定 / 伏笔 / 提案」数据面 + 定稿前检查 / 重开影响分析对话框
 * （Doc 04 §4.4 / §4.5 #4–5 / §4.6 B / §七状态矩阵；行为契约 = TierC-02 §三/§四/§五；
 * 后端 = C4 已落地面：GET codex|hooks|patches|pov/audit|reopen/impact +
 * POST patch/{adopt,discard} + hooks/save + codex/{save,delete}）。
 *
 * F0 骨架保留：页签条（role=tablist、←→ 切换、提案角标=待裁决数）与 scene/derive
 * 兜底；codex/hooks/props 的 body 由 book_desk 在 renderBookPanel 之后以
 * renderPanelData 整体替换（F1 同款接缝）。审计结果卡（视角越界 + 账本覆盖数 +
 * 逐条「定位」）由 book_desk 追加进 scene 页签（renderAuditCard）。
 *
 * 硬性点：批量采纳只收高置信（confidence ≥ 0.67，Human-in-the-Loop，00 裁决 D3）；
 * stale 项「正文已改，这条已作废」不可采纳；豁免键 `hook:<id>:overdue` 不含措辞与
 * 章号（02 §4.3）；豁免按钮逐字「这是故意的」；对话框默认焦点落取消/安全项；
 * 计费面文案「将发起 1 次调用」。
 *
 * 纯函数正典在本文件（frontend/tests/book_panels.test.ts 锁行为）；DOM 行为不在
 * vitest（node 环境），由 04 §八走查覆盖。
 */

import { el as elBase, qs } from '../core/dom';
import type { BookTab } from './book_desk';

/** dom.el 的窄包装（语义同 core/dom.el / book_desk.el；本块不静态依赖 book_desk——
 *  04 §6.1 体积门要求它是独立 chunk）。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（契约 §3.30 / studio/fiction_actions.py C4 段） ──────

export interface CodexCardView {
  id: string;
  type: string;
  name: string;
  aliases?: string[];
  importance?: number;
  include?: string;
  lock_words?: string[];
  fields?: Record<string, { type?: string; value?: string; ai?: string }>;
  progressions?: Array<{ at: string; scene?: string; field: string; mode: string; value: string }>;
  portraits?: Array<Record<string, unknown>>;
  revision?: number;
  notes?: string;
  body?: string;
  path?: string;
  mentions?: number;
}

export interface HookEventView {
  action: string;
  cursor: string;
  scene: string;
  quote?: string;
  by?: string;
}

export interface HookView {
  id: string;
  title: string;
  summary?: string;
  priority: number;
  status: string;
  planted?: { cursor: string; scene?: string };
  target_chapter_index?: number | null;
  trigger?: string;
  implications?: string;
  linked_entities?: string[];
  plot?: string;
  events?: HookEventView[];
  exempt?: Array<{ key: string; reason?: string }>;
  derived: string;
  planted_chapter_display?: number | null;
}

export interface HookAlertView {
  code: string;
  hook_id: string;
  key: string;
  message: string;
}

export interface HooksPayload {
  cursor: { chapter: number; scene: number };
  hooks: HookView[];
  alerts: HookAlertView[];
  counts?: { total?: number; open?: number; derived_overdue?: number };
}

export interface ProposalView {
  id: string;
  kind: string;
  node: string;
  cursor: string;
  source: { scene: string; start: number; end: number; quote: string; text_hash?: string };
  payload: Record<string, unknown>;
  confidence: number | null;
  status: string;
  created_by?: string;
  conflict?: boolean;
  /** B1-S1 后端 enrich_proposals 透传（`GET /api/book/patches`）：1 基行号 + 对照预览 + 陈旧原因。 */
  line_no?: number | null;
  diff?: { field_label: string; before: string; after: string; op: string };
  stale_reason?: 'text_changed' | 'state_changed' | null;
}

export interface PovFinding {
  code: string;
  severity: string;
  line: number;
  snippet: string;
  comment: string;
  role: string;
  source: string;
}

export interface PovAuditPayload {
  annotations: PovFinding[];
  scenes: Array<{ sid: string; ref: string; pov: string | null; flag?: string; unprotected?: boolean }>;
  ledger_coverage: { facts: number; hint?: string };
}

export interface ReopenImpactPayload {
  patches?: Record<string, Array<{ id: string; kind: string; quote?: string }>>;
  hooks?: Array<{ id: string; title: string; actions_here?: string[]; later_chapters_display?: number[] }>;
  knowledge_events?: Array<{ id: string; kind: string; fact_id: string; holder: string; scene_ref?: string }>;
  timeline?: Array<Record<string, unknown>>;
  beats_downstream?: Array<{ node: string; title: string }>;
  derive_stale?: string[];
}

// ── 纯函数（vitest 锁；口径对齐 02 §四/§三） ────────────────────────────

export const CODEX_TYPES: readonly string[] = [
  'character',
  'location',
  'object',
  'faction',
  'lore',
  'subplot',
  'other',
];

const CODEX_TYPE_NAMES: Record<string, string> = {
  character: '角色',
  location: '地点',
  object: '物品',
  faction: '势力',
  lore: '设定',
  subplot: '支线',
  other: '其他',
};

export function codexTypeLabel(t: string): string {
  return CODEX_TYPE_NAMES[t] || t;
}

/** 高置信线（批量采纳只收高置信，00 裁决 D3）：confidence ≥ 0.67；未采样（null）不算高。 */
export const HIGH_CONFIDENCE = 0.67;

export function confBadge(p: Pick<ProposalView, 'confidence'>): { label: string; high: boolean } {
  const c = p.confidence;
  if (c === null || c === undefined || !Number.isFinite(Number(c))) return { label: '中置信', high: false };
  const pct = Math.round(Number(c) * 100);
  const high = Number(c) >= HIGH_CONFIDENCE;
  return { label: `${high ? '高' : '中'}置信 ${pct}%`, high };
}

/** 批量采纳白名单：pending、无 conflict、未失效、高置信
 *  （04 §4.4 批量口径 + 02 §3.3 conflict 默认不勾选 + B1-S4 stale 不可采纳）。 */
export function highConfidenceIds(list: ReadonlyArray<ProposalView>): string[] {
  return list
    .filter((p) => p.status === 'pending' && !p.conflict && !p.stale_reason && confBadge(p).high)
    .map((p) => p.id);
}

const KIND_NAMES: Record<string, string> = {
  entity_change: '设定变更',
  new_entity: '新角色/实体',
  knowledge_event: '知识事件',
  hook_event: '伏笔推进',
  timeline: '时间点',
};

export function kindLabel(kind: string): string {
  return KIND_NAMES[kind] || kind;
}

/** 提案内容一行摘要（按 kind 取 payload 关键字段）。 */
export function proposalSummary(p: ProposalView): string {
  const pay = p.payload || {};
  switch (p.kind) {
    case 'entity_change':
      return `${pay.entity || '?'} · ${pay.field || '?'}：${pay.value ?? ''}`;
    case 'new_entity':
      return `${pay.name || '?'}（${codexTypeLabel(String(pay.type || 'other'))}）${pay.identity ? ` · ${pay.identity}` : ''}`;
    case 'knowledge_event':
      return `${pay.fact || '?'}${pay.holders ? `（${(pay.holders as string[]).join('、')}知道了）` : ''}`;
    case 'hook_event':
      return `${pay.hook || '?'} · ${pay.action || '?'}`;
    case 'timeline':
      return `${pay.story_time || '?'}（${p.source.scene || p.cursor}）`;
    default:
      return Object.keys(pay).length ? JSON.stringify(pay) : '（无内容）';
  }
}

/** 原句在当前正文中的行号（1 基；正文已改找不到 → null → 界面提示不可定位）。 */
export function findQuoteLine(docText: string, quote: string): number | null {
  const q = String(quote || '').trim();
  if (!q) return null;
  const idx = String(docText ?? '').indexOf(q);
  if (idx < 0) return null;
  return String(docText).slice(0, idx).split('\n').length;
}

/** B1-S4 卡片摘要：`before → after` 一行（无 diff 时退回提案摘要）。
 *  中栏三栏抽屉里展示完整对照；卡片只留这一行，避免右栏被长文顶穿。 */
export function proposalDiffLine(p: ProposalView): string {
  const d = p.diff;
  if (!d || (!d.before && !d.after)) return proposalSummary(p);
  return `${d.before || '(无)'} → ${d.after || '(无)'}`;
}

/** 九态徽章（02 §4.2）：文案 + 色调（ok 绿 / warn 琥珀 / err 红 / 空 = 中性）。 */
export function hookStateBadge(derived: string): { label: string; tone: '' | 'ok' | 'warn' | 'err' } {
  const map: Record<string, { label: string; tone: '' | 'ok' | 'warn' | 'err' }> = {
    planned: { label: '已登记未写到', tone: '' },
    planted: { label: '已埋设', tone: '' },
    reinforced: { label: '已加固', tone: '' },
    advanced: { label: '已推进', tone: 'ok' },
    resolved: { label: '已回收', tone: 'ok' },
    mis_resolved: { label: '回收存疑', tone: 'err' },
    overdue: { label: '逾期', tone: 'err' },
    abandoned: { label: '疑似弃置', tone: 'err' },
    dropped: { label: '已放弃', tone: '' },
  };
  return map[derived] || { label: derived, tone: '' };
}

/** 豁免键（02 §4.3：不含措辞与章号——`hook:h003:overdue`）。 */
export function exemptKey(hookId: string, code: string): string {
  return `hook:${hookId}:${String(code).replace(/^HOOK_/, '').toLowerCase()}`;
}

export function isExempted(hook: HookView, code: string): boolean {
  const key = exemptKey(hook.id, code);
  return (hook.exempt || []).some((e) => e && e.key === key);
}

/** 伏笔列表卡副行：「第 1 章埋下 · 预计第 24 章回收 · 关联：林晚、顾岩」。 */
export function hookCardLine(hook: HookView): string {
  const parts: string[] = [];
  const planted = hook.planted_chapter_display ?? (hook.planted ? Number(hook.planted.cursor.split('/')[0]) + 1 : null);
  if (planted !== null && planted !== undefined) parts.push(`第 ${planted} 章埋下`);
  if (hook.target_chapter_index !== null && hook.target_chapter_index !== undefined) {
    parts.push(`预计第 ${Number(hook.target_chapter_index) + 1} 章回收`);
  } else {
    parts.push('未设回收章');
  }
  const linked = (hook.linked_entities || []).filter(Boolean);
  if (linked.length) parts.push(`关联：${linked.join('、')}`);
  return parts.join(' · ');
}

export interface TimelineRow {
  id: string;
  title: string;
  y: number;
  x1: number;
  x2: number;
  color: string;
  touches: number[];
}

export interface TimelineLayout {
  width: number;
  axisY: number;
  maxChapter: number;
  nowChapter: number;
  ticks: number[];
  rows: TimelineRow[];
}

const TIMELINE_COLORS: Record<string, string> = {
  overdue: 'var(--crimson)',
  abandoned: 'var(--crimson)',
  mis_resolved: 'var(--crimson)',
  resolved: 'var(--jade)',
  advanced: 'var(--indigo)',
  reinforced: 'var(--indigo)',
  planted: 'var(--indigo)',
  planned: 'var(--ink-3)',
  dropped: 'var(--ink-3)',
};

/**
 * 时间带几何（纯函数，04 §4.4 伏笔行）：横轴 = 章（1 基显示），每条伏笔一条
 * 色带（埋设章 → 预计回收章或「现在」），触碰章画空心圆点。章上限超 40 条
 * 只画未回收的活跃与逾期（§七 边界列）。
 */
export function timelineLayout(
  hooks: ReadonlyArray<HookView>,
  cursorChapter0: number,
  eventsByHook: Record<string, number[]> = {},
): TimelineLayout {
  const nowChapter = cursorChapter0 + 1;
  let rows = hooks;
  if (hooks.length > 40) {
    const active = new Set(['planted', 'reinforced', 'advanced', 'overdue', 'mis_resolved', 'abandoned']);
    rows = hooks.filter((h) => active.has(h.derived));
  }
  let maxChapter = nowChapter;
  for (const h of rows) {
    if (h.target_chapter_index !== null && h.target_chapter_index !== undefined) {
      maxChapter = Math.max(maxChapter, Number(h.target_chapter_index) + 1);
    }
    for (const c of eventsByHook[h.id] || []) maxChapter = Math.max(maxChapter, c + 1);
  }
  maxChapter = Math.max(maxChapter, 1);
  const left = 92;
  const right = 272;
  const span = maxChapter - 1 || 1;
  const xFor = (chapter1: number): number => left + ((chapter1 - 1) * (right - left)) / span;
  const ticks: number[] = [];
  const step = maxChapter > 24 ? Math.ceil(maxChapter / 8) : maxChapter > 12 ? 3 : 2;
  for (let c = 1; c <= maxChapter; c += step) ticks.push(c);
  return {
    width: 280,
    axisY: 122,
    maxChapter,
    nowChapter,
    ticks,
    rows: rows.map((h, i) => {
      const planted = h.planted_chapter_display ?? 1;
      const target =
        h.target_chapter_index !== null && h.target_chapter_index !== undefined
          ? Number(h.target_chapter_index) + 1
          : nowChapter;
      return {
        id: h.id,
        title: h.title || h.id,
        y: 14 + i * 24,
        x1: xFor(planted),
        x2: Math.max(xFor(planted) + 6, xFor(Math.max(target, planted))),
        color: TIMELINE_COLORS[h.derived] || 'var(--indigo)',
        touches: (eventsByHook[h.id] || []).map((c) => c + 1),
      };
    }),
  };
}

/** 审计发现 → CM6 批注（行夹取到文档内；role=pov_auditor 经壳的 '!' 兜底渲染）。 */
export function auditToAnnotations(
  findings: ReadonlyArray<PovFinding>,
  totalLines: number,
): Array<{ id: string; role: string; verdict: string; severity: string; line_start: number; line_end: number; comment: string; evidence_refs: string[]; source: string }> {
  const total = Math.max(1, totalLines);
  return findings.map((f, i) => {
    const line = Math.max(1, Math.min(Number(f.line) || 1, total));
    return {
      id: `pov-${f.code}-${f.line}-${i}`,
      role: String(f.role || 'pov_auditor'),
      verdict: String(f.code || ''),
      severity: String(f.severity || 'warning'),
      line_start: line,
      line_end: line,
      comment: `${f.code} · ${f.comment || ''}（${f.source === 'llm' ? '模型二遍' : '规则'}）`,
      evidence_refs: [String(f.snippet || '')],
      source: String(f.source || 'deterministic'),
    };
  });
}

export interface CheckRow {
  k: 'ok' | 'warn' | 'error';
  title: string;
  note: string;
}

/**
 * 定稿前检查四项（04 §4.5 #4：围栏闭合 / 未写的拍 / 未裁决候选稿 / 视角审计状态）。
 * 阻塞 = 围栏未闭合（后端 finalize 预检同样拦截）；其余不阻塞。
 */
export function finalizeCheckRows(
  issues: ReadonlyArray<{ code?: string; message?: string }>,
  sheet: { beats: Array<{ id: string; title: string; status: string }> } | null,
  candidatesCount: number,
  audit: { ran: boolean; findings: ReadonlyArray<PovFinding>; coverage: number } | null,
  scenesCount = -1,
): CheckRow[] {
  const rows: CheckRow[] = [];
  const unclosed = issues.filter((i) => i.code === 'SCENE_UNCLOSED');
  if (unclosed.length) {
    rows.push({
      k: 'error',
      title: `${unclosed.length} 处场景围栏未闭合`,
      note: `${unclosed.map((i) => i.message || '').filter(Boolean).join('；') || '先补齐闭合标记，定稿预检不通过'}（阻塞）`,
    });
  } else if (scenesCount === 0) {
    rows.push({ k: 'warn', title: '本章还没有场景围栏', note: '没有围栏就没有视角与在场，上下文装配与 POV 审计都用不上。' });
  } else {
    rows.push({
      k: 'ok',
      title: '场景围栏全部闭合',
      note: scenesCount > 0 ? `${scenesCount} 个场景，没有未闭合的标记。` : '没有未闭合的标记。',
    });
  }
  if (sheet && sheet.beats.length) {
    const todo = sheet.beats.filter((b) => b.status !== 'done' && b.status !== 'dropped');
    if (todo.length) {
      rows.push({
        k: 'warn',
        title: `有 ${todo.length} 拍还没写`,
        note: `${todo.slice(0, 3).map((b) => `${b.id} ${b.title}`).join('、')}${todo.length > 3 ? ' 等' : ''}。可以定稿，之后重开再补。`,
      });
    } else {
      rows.push({ k: 'ok', title: '节拍都已写出', note: `本章 ${sheet.beats.length} 拍全部完成。` });
    }
  }
  if (candidatesCount > 0) {
    rows.push({
      k: 'warn',
      title: `还有 ${candidatesCount} 份候选稿没裁决`,
      note: '候选稿在定稿后仍可采纳，但不会触发重新抽取。',
    });
  }
  if (!audit || !audit.ran) {
    rows.push({ k: 'warn', title: '还没做视角审计', note: '零费用，几秒钟。建议先审再定稿。' });
  } else if (audit.findings.length) {
    rows.push({
      k: 'warn',
      title: `视角审计有 ${audit.findings.length} 处发现`,
      note: '定稿不拦截，但建议先改掉（详见「场景与上下文」页签的审计卡）。',
    });
  } else {
    rows.push({ k: 'ok', title: '视角审计无发现', note: `本章账本覆盖 ${audit.coverage} 条事实。` });
  }
  return rows;
}

const IMPACT_TITLES: Array<{ key: keyof ReopenImpactPayload; title: string }> = [
  { key: 'patches', title: '已采纳的设定变更' },
  { key: 'hooks', title: '本章推进的伏笔' },
  { key: 'knowledge_events', title: '知识事件' },
  { key: 'timeline', title: '故事内时间点' },
  { key: 'beats_downstream', title: '下游节拍' },
  { key: 'derive_stale', title: '衍生物' },
];

/** 重开影响六类 → 有数据的行（走查 #15：只列有数据的那几类）。 */
export function impactRows(p: ReopenImpactPayload | null): CheckRow[] {
  if (!p) return [];
  const rows: CheckRow[] = [];
  for (const { key, title } of IMPACT_TITLES) {
    const value = p[key];
    if (key === 'patches') {
      const groups = value as ReopenImpactPayload['patches'];
      const applied = (groups && groups.applied) || [];
      const others = Object.entries(groups || {})
        .filter(([st]) => st !== 'applied')
        .reduce((acc, [, rows2]) => acc + rows2.length, 0);
      if (!applied.length && !others) continue;
      const head = applied[0];
      rows.push({
        k: 'warn',
        title: `${applied.length} 条已采纳的设定变更`,
        note: applied.length
          ? `${head ? `${kindLabel(head.kind)}：${(head.quote || '').slice(0, 40)}` : ''}${applied.length > 1 ? ` 等 ${applied.length} 条` : ''}${
              others ? `；另有 ${others} 条未采纳提案将标为作废` : '；重开后再定稿会重新抽取'
            }`
          : `${others} 条未采纳提案将标为作废`,
      });
      continue;
    }
    if (!Array.isArray(value) || !value.length) continue;
    if (key === 'hooks') {
      const hs = value as NonNullable<ReopenImpactPayload['hooks']>;
      const h0 = hs[0];
      rows.push({
        k: 'warn',
        title: `${hs.length} 条伏笔在本章有事件`,
        note: `${h0 ? `${h0.id} ${h0.title}（${(h0.actions_here || []).join('/')}）` : ''}${
          hs.length > 1 ? ` 等 ${hs.length} 条` : ''
        }。重开后这些事件仍在账本里，按需手工处理。`,
      });
    } else if (key === 'knowledge_events') {
      const ks = value as NonNullable<ReopenImpactPayload['knowledge_events']>;
      rows.push({
        k: 'warn',
        title: `${ks.length} 条知识事件`,
        note: `${ks[0] ? `${ks[0].holder || '?'} 在本章知道了某事实` : ''}${ks.length > 1 ? ` 等共 ${ks.length} 条` : ''}。事件不自动撤销。`,
      });
    } else if (key === 'timeline') {
      rows.push({ k: 'warn', title: `${value.length} 个故事内时间点`, note: '本章登记的时间点保留在时间线里。' });
    } else if (key === 'beats_downstream') {
      const bs = value as NonNullable<ReopenImpactPayload['beats_downstream']>;
      rows.push({
        k: 'warn',
        title: `${bs.length} 章的节拍表提到本章`,
        note: `${bs.map((b) => b.title || b.node).slice(0, 3).join('、')}${bs.length > 3 ? ' 等' : ''}。改正文后记得复核这些交接。`,
      });
    } else if (key === 'derive_stale') {
      rows.push({
        k: 'warn',
        title: `${value.length} 项衍生物将标为过期`,
        note: '不会自动重做（出图要花钱），需要时在「衍生」页签重新生成。',
      });
    }
  }
  if (!rows.length) rows.push({ k: 'ok', title: '没有发现下游影响', note: '重开只影响这一章本身。' });
  return rows;
}

// ── 页签骨架（F0 保留：tablist + 角标 + scene/derive 兜底） ─────────────

const TAB_LABELS: Record<BookTab, string> = {
  scene: '场景与上下文',
  codex: '设定',
  hooks: '伏笔',
  props: '提案',
  derive: '衍生',
};

export interface BookPanelOpts {
  tab: BookTab;
  locked: boolean;
  badge?: number;
  deriveStale?: boolean;
  onTab: (t: BookTab) => void;
}

function skeletonRows(n: number): HTMLElement[] {
  const widths = ['w45', 'w70', 'w90', 'w45'];
  const out: HTMLElement[] = [];
  for (let i = 0; i < n; i += 1) {
    // 沿外壳既有 shimmer（core.css 的 .skel-line），不另起骨架样式
    out.push(el('div', { className: `skel-line ${widths[i % widths.length]}`, 'aria-hidden': 'true' }));
  }
  return out;
}

function deriveBody(deriveStale: boolean): HTMLElement {
  const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS.derive });
  const empty = el('div', { className: 'bk-empty' });
  empty.appendChild(el('h2', {}, '衍生物只从定稿章长出来'));
  empty.appendChild(
    el(
      'p',
      {},
      '定稿之后才能拆镜、出关键帧。重开一章，它的衍生物会标为过期，但不会自动重做，因为出图要花钱。',
    ),
  );
  body.appendChild(empty);
  if (deriveStale) {
    body.appendChild(el('p', { className: 'bk-panel-note' }, '这一章重开过：已有的衍生物已标为过期。'));
  }
  return body;
}

function tabBody(tab: BookTab, locked: boolean, deriveStale: boolean): HTMLElement {
  if (tab === 'derive') return deriveBody(deriveStale);
  if (tab === 'scene') {
    // scene 页签由 book_desk 以 renderScenePanelBody 替换；这里给装载骨架兜底
    const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS.scene });
    const card = el('div', { className: 'bk-card' });
    card.appendChild(el('h3', {}, '将发给模型的上下文'));
    skeletonRows(4).forEach((s) => card.appendChild(s));
    body.appendChild(card);
    return body;
  }
  // codex / hooks / props：骨架占位，book_desk 随即以 renderPanelData 整体替换
  const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS[tab] });
  skeletonRows(4).forEach((s) => body.appendChild(s));
  void locked;
  return body;
}

export function renderBookPanel(host: HTMLElement, opts: BookPanelOpts): void {
  host.innerHTML = '';
  host.setAttribute('aria-label', '场景与设定');
  const tabs = el('div', { className: 'bk-tabs', role: 'tablist', 'aria-label': '侧面板页签' });
  const order: BookTab[] = ['scene', 'codex', 'hooks', 'props', 'derive'];
  const buttons: Record<string, HTMLElement> = {};
  order.forEach((t) => {
    const b = el('button', {
      className: 'bk-tab',
      role: 'tab',
      type: 'button',
      'data-tab': t,
    });
    b.setAttribute('aria-selected', t === opts.tab ? 'true' : 'false');
    b.tabIndex = t === opts.tab ? 0 : -1;
    b.appendChild(document.createTextNode(TAB_LABELS[t]));
    if (t === 'props' && opts.badge && opts.badge > 0) {
      b.appendChild(el('span', { className: 'bk-tab-n' }, String(opts.badge)));
    }
    b.addEventListener('click', () => {
      opts.onTab(t);
    });
    buttons[t] = b;
    tabs.appendChild(b);
  });
  tabs.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key !== 'ArrowLeft' && kev.key !== 'ArrowRight') return;
    kev.preventDefault();
    const i = order.indexOf(opts.tab);
    const next = kev.key === 'ArrowRight' ? (i + 1) % order.length : (i - 1 + order.length) % order.length;
    opts.onTab(order[next]);
    const nb = buttons[order[next]];
    if (nb) nb.focus();
  });
  host.appendChild(tabs);
  host.appendChild(tabBody(opts.tab, opts.locked, !!opts.deriveStale));
}

// ── 三页签数据面（body 由 book_desk 整体替换后调用） ────────────────────

export interface FaceStateBase {
  state: 'idle' | 'loading' | 'ok' | 'err';
  err: string;
}

export interface CodexFaceState extends FaceStateBase {
  cards: CodexCardView[];
  filter: string;
  picked: string;
  matrix: { on: boolean; state: 'idle' | 'loading' | 'ok' | 'err'; err: string } & {
    grid?: MatrixGrid;
  };
}

export interface MatrixGrid {
  chapters: Array<{ id: string; title: string }>;
  cols: Array<{ id: string; name: string }>;
  cells: Record<string, Record<string, string>>;
  currentNodeId: string;
}

/**
 * 出场矩阵折叠（02 §5.4 的客户端镜像）：三态互斥取最重（pov > present > mention）。
 * 当前章用场景围栏给精确的 pov/present；其余章只有别名命中数（≥1 → mention）——
 * C4 未暴露矩阵读面（见 04 §14.1 F2 偏离 #3）。
 */
export function buildMatrix(
  chapters: Array<{ id: string; title: string }>,
  characters: ReadonlyArray<{ id: string; name?: string }>,
  mentionsByNode: Record<string, Record<string, number>>,
  currentScenes: ReadonlyArray<{ attrs: Record<string, string> }>,
  currentNodeId: string,
): MatrixGrid {
  const cols = characters.map((c) => ({ id: c.id, name: c.name || c.id }));
  const colIds = new Set(cols.map((c) => c.id));
  const cells: Record<string, Record<string, string>> = {};
  for (const ch of chapters) {
    const row: Record<string, string> = {};
    const mentions = mentionsByNode[ch.id] || {};
    for (const id of Object.keys(mentions)) {
      if (colIds.has(id) && Number(mentions[id]) > 0) row[id] = 'mention';
    }
    if (ch.id === currentNodeId) {
      const presentIds: string[] = [];
      const povIds: string[] = [];
      for (const sc of currentScenes) {
        for (const p of (sc.attrs.present || '').split(/\s+/).filter(Boolean)) presentIds.push(p);
        const pov = (sc.attrs.pov || '').trim();
        if (pov) povIds.push(pov);
      }
      for (const id of presentIds) if (colIds.has(id)) row[id] = 'present';
      for (const id of povIds) if (colIds.has(id)) row[id] = 'pov';
    }
    cells[ch.id] = row;
  }
  return { chapters, cols, cells, currentNodeId };
}

export interface HooksFaceState extends FaceStateBase {
  data: HooksPayload | null;
}

export interface PropsFaceState extends FaceStateBase {
  locked: boolean;
  extracting: boolean;
  extractErr: string;
  proposals: ProposalView[];
}

export type PanelFaceState = {
  codex: CodexFaceState;
  hooks: HooksFaceState;
  props: PropsFaceState;
};

export interface PanelFaceActions {
  onCodexFilter: (t: string) => void;
  onPickEntity: (id: string) => void;
  onToggleMatrix: () => void;
  onEditEntity: (card: CodexCardView) => void;
  onEditHook: (hook: HookView) => void;
  onExempt: (hook: HookView, alert: HookAlertView) => void;
  onAdopt: (ids: string[]) => void;
  onDiscard: (ids: string[]) => void;
  onLocate: (p: ProposalView) => void;
  /** B1-S4：打开三栏对照裁决抽屉（由 book_desk 按点击懒加载 book_patch_drawer）。 */
  onOpenDrawer?: () => void;
  onFinalize: () => void;
  onRetryFace: (tab: 'codex' | 'hooks' | 'props') => void;
}

function faceHead(body: HTMLElement, tab: string, st: FaceStateBase, retry: () => void): boolean {
  // 返回 false = 已画出骨架/错误面，调用方直接返回
  if (st.state === 'loading' || st.state === 'idle') {
    skeletonRows(4).forEach((s) => body.appendChild(s));
    return false;
  }
  if (st.state === 'err') {
    const row = el('p', { className: 'bk-panel-note' }, `读取失败：${st.err || '未知错误'}`);
    const b = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
    b.addEventListener('click', retry);
    row.appendChild(b);
    body.appendChild(row);
    return false;
  }
  void tab;
  return true;
}

function codexFace(body: HTMLElement, st: CodexFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'codex', st, () => act.onRetryFace('codex'))) return;
  if (!st.cards.length) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '还没有设定'));
    empty.appendChild(
      el('p', {}, '定稿一章后，设定会从正文里长出来：角色、地点、物品、势力、设定、支线，逐条由你采纳。'),
    );
    body.appendChild(empty);
    return;
  }
  // 类型筛选（04 §4.4：全部 + 7 类，带计数）
  const filter = el('div', { className: 'bk-filter' });
  const counts: Record<string, number> = {};
  for (const c of st.cards) counts[c.type] = (counts[c.type] || 0) + 1;
  const chips: Array<[string, string, number]> = [['all', '全部', st.cards.length]];
  for (const t of CODEX_TYPES) chips.push([t, codexTypeLabel(t), counts[t] || 0]);
  for (const [v, label, n] of chips) {
    const chip = el('button', {
      className: 'bk-chip',
      type: 'button',
      'aria-pressed': st.filter === v ? 'true' : 'false',
    });
    chip.appendChild(document.createTextNode(`${label} ${n}`));
    chip.addEventListener('click', () => act.onCodexFilter(v));
    filter.appendChild(chip);
  }
  const matrixChip = el('button', {
    className: 'bk-chip',
    type: 'button',
    'aria-pressed': st.matrix.on ? 'true' : 'false',
    title: '章 × 角色：视角 / 在场 / 仅被提及（02 §5.4）',
  }, '出场矩阵');
  matrixChip.addEventListener('click', () => act.onToggleMatrix());
  filter.appendChild(matrixChip);
  body.appendChild(filter);

  if (st.matrix.on) {
    body.appendChild(matrixCard(st.matrix));
    return;
  }
  const shown = st.filter === 'all' ? st.cards : st.cards.filter((c) => c.type === st.filter);
  const list = el('div', { className: 'bk-card bk-flush' });
  for (const c of shown) {
    const row = el('button', {
      className: 'bk-row',
      type: 'button',
      'aria-pressed': st.picked === c.id ? 'true' : 'false',
    });
    row.appendChild(el('span', { className: 'bk-row-name' }, c.name || c.id));
    row.appendChild(el('span', { className: 'badge' }, `${codexTypeLabel(c.type)} · 重要度 ${c.importance ?? 3}`));
    const m = Number(c.mentions || 0);
    row.appendChild(el('span', { className: 'bk-row-n num' }, m ? `本章提及 ${m}` : ''));
    row.addEventListener('click', () => act.onPickEntity(c.id));
    list.appendChild(row);
  }
  body.appendChild(list);
  const picked = st.cards.find((c) => c.id === st.picked);
  if (picked) body.appendChild(entityCard(picked, act));
}

function matrixCard(m: CodexFaceState['matrix']): HTMLElement {
  const card = el('div', { className: 'bk-card bk-flush' });
  if (m.state === 'loading') {
    card.appendChild(el('p', { className: 'bk-panel-note' }, '正在按章统计出场（零费用，读本地正文）…'));
    return card;
  }
  if (m.state === 'err' || !m.grid) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, `矩阵统计失败：${m.err || '未知错误'}`));
    return card;
  }
  const g = m.grid;
  const table = el('table', { className: 'bk-matrix' });
  const caption = el('caption', { className: 'sr' }, '出场矩阵：每章谁是视角、谁在场、谁仅被提及');
  table.appendChild(caption);
  const thead = el('thead');
  const hr = el('tr');
  hr.appendChild(el('th', { scope: 'col' }, '章'));
  for (const col of g.cols) hr.appendChild(el('th', { scope: 'col' }, col.name));
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = el('tbody');
  const NAMES: Record<string, string> = { pov: '视角', present: '在场', mention: '被提及', '': '未出现' };
  for (const ch of g.chapters) {
    const tr = el('tr', { 'data-now': ch.id === g.currentNodeId ? '1' : '0' });
    tr.appendChild(el('th', { scope: 'row' }, ch.title));
    const cells = g.cells[ch.id] || {};
    for (const col of g.cols) {
      const v = cells[col.id] || '';
      const td = el('td');
      td.appendChild(
        el('i', { 'data-v': v, role: 'img', 'aria-label': `${col.name}：${NAMES[v] || '未出现'}` }),
      );
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  card.appendChild(table);
  card.appendChild(
    el('p', { className: 'bk-panel-note' }, '黑 = 视角 · 蓝灰 = 在场 · 浅灰 = 仅被提及；当前章加粗列。非当前章按别名命中近似（提及起判）.'),
  );
  return card;
}

function entityCard(c: CodexCardView, act: PanelFaceActions): HTMLElement {
  const card = el('div', { className: 'bk-card' });
  const head = el('div', { className: 'bk-ent-head' });
  head.appendChild(el('h3', {}, c.name || c.id));
  head.appendChild(el('span', { className: 'badge' }, `${codexTypeLabel(c.type)} · 重要度 ${c.importance ?? 3}`));
  card.appendChild(head);
  const kv = el('dl', { className: 'bk-kv' });
  const fields = c.fields || {};
  const keys = Object.keys(fields);
  if (keys.length) {
    for (const k of keys) {
      const v = fields[k] && fields[k].value;
      if (v === undefined || v === null || String(v) === '') continue;
      kv.appendChild(el('dt', {}, k));
      kv.appendChild(el('dd', {}, String(v)));
    }
  }
  if (c.lock_words && c.lock_words.length) {
    kv.appendChild(el('dt', {}, '禁写词'));
    kv.appendChild(el('dd', {}, c.lock_words.join('、')));
  }
  if (kv.childNodes.length) card.appendChild(kv);
  const progs = c.progressions || [];
  if (progs.length) {
    card.appendChild(el('h4', { className: 'bk-ent-sub' }, '按章状态'));
    for (const p of progs) {
      const row = el('div', { className: 'bk-prog' });
      row.appendChild(el('span', { className: 'bk-prog-v' }, `${p.field}：${p.value}`));
      row.appendChild(el('span', { className: 'bk-prog-at num' }, `${p.at} 起`));
      card.appendChild(row);
    }
  }
  if (c.body) card.appendChild(el('p', { className: 'bk-ent-body' }, c.body));
  const foot = el('div', { className: 'bk-panel-actions' });
  const edit = el('button', { className: 'btn btn-sm', type: 'button' }, '编辑');
  edit.addEventListener('click', () => act.onEditEntity(c));
  foot.appendChild(edit);
  for (const label of ['生成立绘', '发布为素材']) {
    const b = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, label);
    b.disabled = true;
    b.title = '随 IP 衍生批次（F3）开放';
    foot.appendChild(b);
  }
  card.appendChild(foot);
  return card;
}

function hooksFace(body: HTMLElement, st: HooksFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'hooks', st, () => act.onRetryFace('hooks'))) return;
  const data = st.data;
  if (!data || !data.hooks.length) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '还没有伏笔'));
    empty.appendChild(el('p', {}, '埋下的线、预计的回收章、逾期与豁免，都会在这里排队提醒你。'));
    body.appendChild(empty);
    return;
  }
  // ① 告警区（02 §4.3：逾期红条 + 豁免灰条；临近回收蓝条）
  const byId = new Map(data.hooks.map((h) => [h.id, h]));
  for (const a of data.alerts) {
    const hook = byId.get(a.hook_id);
    if (!hook) continue;
    const alert = el('div', {
      className: 'bk-alert',
      'data-k': a.code === 'HOOK_FORECAST' ? 'info' : 'err',
    });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, a.message));
    if (a.code === 'HOOK_OVERDUE') {
      grow.appendChild(
        el('span', { className: 'bk-alert-sub' }, '继续不推进会被标为疑似弃置（阈值以书级配置为准）。'),
      );
    }
    alert.appendChild(grow);
    if (a.code === 'HOOK_OVERDUE') {
      const b = el('button', { className: 'btn btn-sm', type: 'button' }, '这是故意的');
      b.title = `登记豁免（${exemptKey(hook.id, a.code)}），改文案、过章节都不会再提醒`;
      b.addEventListener('click', () => act.onExempt(hook, a));
      alert.appendChild(b);
    }
    body.appendChild(alert);
  }
  // 已豁免的逾期（告警列表已滤掉，这里按豁免键补灰条）
  for (const h of data.hooks) {
    if (h.derived === 'overdue' && isExempted(h, 'HOOK_OVERDUE')) {
      const alert = el('div', { className: 'bk-alert', 'data-k': 'muted' });
      const grow = el('div', { className: 'bk-alert-grow' });
      grow.appendChild(el('strong', {}, `「${h.title || h.id}」的逾期已豁免`));
      grow.appendChild(el('span', { className: 'bk-alert-sub' }, '你标记过这是故意的；改文案或过章节都不会再提醒。'));
      alert.appendChild(grow);
      body.appendChild(alert);
    }
  }
  // ② 时间带（SVG 手写，零依赖；04 §6.1）
  const touches: Record<string, number[]> = {};
  for (const h of data.hooks) {
    touches[h.id] = (h.events || [])
      .map((e) => Number(String(e.cursor || '0/0').split('/')[0]))
      .filter((n) => Number.isFinite(n));
  }
  body.appendChild(timelineCard(timelineLayout(data.hooks, data.cursor.chapter, touches)));
  // ③ 列表卡
  for (const h of data.hooks) {
    const card = el('div', { className: 'bk-card bk-flush bk-hook' });
    const head = el('div', { className: 'bk-hook-head' });
    head.appendChild(el('strong', {}, `${h.id} · ${h.title || h.id}`));
    const badge = hookStateBadge(h.derived);
    head.appendChild(el('span', { className: `badge${badge.tone ? ` badge-${badge.tone}` : ''}` }, badge.label));
    card.appendChild(head);
    card.appendChild(el('p', { className: 'bk-hook-line' }, hookCardLine(h)));
    if (h.implications) card.appendChild(el('p', { className: 'bk-hook-imp' }, `推论：${h.implications}`));
    const foot = el('div', { className: 'bk-panel-actions' });
    const edit = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '编辑');
    edit.addEventListener('click', () => act.onEditHook(h));
    foot.appendChild(edit);
    card.appendChild(foot);
    body.appendChild(card);
  }
}

function timelineCard(t: TimelineLayout): HTMLElement {
  const card = el('div', { className: 'bk-card' });
  const parts: string[] = [];
  const X = (c: number): string => (92 + ((c - 1) * (272 - 92)) / (t.maxChapter - 1 || 1)).toFixed(1);
  parts.push(`<line x1="92" y1="${t.axisY}" x2="272" y2="${t.axisY}" stroke="var(--line-2)"/>`);
  for (const c of t.ticks) {
    parts.push(`<line x1="${X(c)}" y1="${t.axisY}" x2="${X(c)}" y2="${t.axisY + 4}" stroke="var(--line-2)"/>`);
    parts.push(`<text x="${X(c)}" y="${t.axisY + 18}" text-anchor="middle">${c}</text>`);
  }
  parts.push(`<text x="84" y="${t.axisY + 18}" text-anchor="end">章</text>`);
  const nx = X(t.nowChapter);
  parts.push(`<line x1="${nx}" y1="8" x2="${nx}" y2="${t.axisY}" stroke="var(--ink-2)" stroke-dasharray="2 3"/>`);
  parts.push(`<text x="${nx}" y="${t.axisY + 34}" text-anchor="middle">现在</text>`);
  for (const r of t.rows) {
    parts.push(`<text x="84" y="${r.y + 9}" text-anchor="end">${escapeXml(r.title)}</text>`);
    parts.push(`<rect x="${r.x1.toFixed(1)}" y="${r.y}" width="${(r.x2 - r.x1).toFixed(1)}" height="10" rx="5" fill="${r.color}"/>`);
    for (const c of r.touches) {
      if (c < 1) continue;
      parts.push(`<circle cx="${X(Math.min(c, t.maxChapter))}" cy="${r.y + 5}" r="2.6" fill="var(--paper-1)" stroke="${r.color}"/>`);
    }
  }
  const svg = el('div', {});
  svg.innerHTML =
    `<svg class="bk-timeline" viewBox="0 0 280 ${t.axisY + 42}" role="img" aria-label="伏笔时间带：横轴是章，` +
    `每条是伏笔从埋设到预计回收的跨度，圆点是它被触碰的章">${parts.join('')}</svg>`;
  card.appendChild(svg);
  return card;
}

function escapeXml(s: string): string {
  return String(s).replace(/[<>&"]/g, (ch) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[ch] || ch);
}

function propsFace(body: HTMLElement, st: PropsFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'props', st, () => act.onRetryFace('props'))) return;
  if (st.extractErr) {
    // §七 提案错误列：抽取失败不阻塞「正文已定稿」的事实，如实说清楚
    const alert = el('div', { className: 'bk-alert', 'data-k': 'err' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, '抽取失败：正文已定稿，设定未更新'));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, `${st.extractErr}（重开→改正→再定稿可重新抽取；本批无独立重跑端点，见 04 §14.1）。`));
    alert.appendChild(grow);
    body.appendChild(alert);
  }
  if (st.extracting) {
    const card = el('div', { className: 'bk-card' });
    card.appendChild(el('p', { className: 'bk-panel-note' }, '抽取中：模型正在读这一章的正文…'));
    skeletonRows(3).forEach((s) => card.appendChild(s));
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, '用了 1 次 AI 调用。结果只是提案，不会自己写进设定。'),
    );
    body.appendChild(card);
    return;
  }
  if (!st.locked) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '定稿后自动抽取'));
    empty.appendChild(
      el(
        'p',
        {},
        '定稿这一章后，模型读一遍正文，提出设定变更、新角色、谁知道什么、伏笔推进，每条都附原句。你逐条采纳，它才会写进设定。',
      ),
    );
    const b = el('button', { className: 'btn btn-primary', type: 'button' }, '定稿这一章');
    b.addEventListener('click', () => act.onFinalize());
    const foot = el('div', { className: 'bk-empty-actions' });
    foot.appendChild(b);
    empty.appendChild(foot);
    body.appendChild(empty);
    return;
  }
  const pending = st.proposals.filter((p) => p.status === 'pending');
  const done = st.proposals.filter((p) => p.status !== 'pending');
  const high = highConfidenceIds(pending);
  if (pending.length) {
    const alert = el('div', { className: 'bk-alert', 'data-k': 'info' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, `${pending.length} 条待裁决`));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, '每条都能点回原句。正文改动后，旧提案自动作废。'));
    alert.appendChild(grow);
    body.appendChild(alert);
    // B1-S4：主按钮 —— 逐条看 `before → after` 对照并批量裁决（独立懒加载 chunk）
    const bar = el('div', { className: 'bk-panel-actions' });
    const open = el('button', { className: 'btn btn-sm btn-primary', type: 'button' }, '打开三栏对照裁决');
    open.title = '左看原句、中看旧状态→新提案、右看采纳后效果；批量出口只收高置信';
    open.addEventListener('click', () => act.onOpenDrawer?.());
    bar.appendChild(open);
    if (high.length > 1) {
      const b = el('button', { className: 'btn btn-sm', type: 'button' }, `采纳 ${high.length} 条高置信`);
      b.title = '批量采纳只收高置信；中置信留给你逐条裁决';
      b.addEventListener('click', () => act.onAdopt(high));
      bar.appendChild(b);
    }
    body.appendChild(bar);
    for (const p of pending) body.appendChild(proposalCard(p, act));
  } else if (!done.length) {
    const all = st.proposals.length;
    if (all) {
      body.appendChild(
        el('p', { className: 'bk-panel-note' }, `正文已改，${all} 条作废。重开改正文后再定稿一次，会重新抽取。`),
      );
    } else {
      body.appendChild(el('p', { className: 'bk-panel-note' }, '抽取完成，本章没有提出新提案。'));
    }
  } else {
    const alert = el('div', { className: 'bk-alert', 'data-k': 'ok' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, '全部裁决完毕'));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, '设定、伏笔和账本已更新，每一条都可回退。'));
    alert.appendChild(grow);
    body.appendChild(alert);
  }
  if (done.length) {
    const det = el('details', { className: 'bk-done' });
    det.appendChild(el('summary', {}, `已处理 ${done.length} 条`));
    for (const p of done) det.appendChild(proposalCard(p, act));
    body.appendChild(det);
  }
}

function proposalCard(p: ProposalView, act: PanelFaceActions): HTMLElement {
  const card = el('div', { className: 'bk-prop', 'data-status': p.status });
  const top = el('div', { className: 'bk-prop-top' });
  const conf = confBadge(p);
  top.appendChild(el('span', { className: `badge${conf.high ? ' badge-ok' : ''}` }, conf.label));
  top.appendChild(el('span', { className: 'badge' }, kindLabel(p.kind)));
  if (p.status === 'stale') top.appendChild(el('span', { className: 'badge badge-warn' }, '已作废'));
  else if (p.stale_reason) top.appendChild(el('span', { className: 'badge badge-warn' }, '已失效'));
  if (p.status === 'applied' || p.status === 'superseded') top.appendChild(el('span', { className: 'badge badge-ok' }, '已采纳'));
  if (p.status === 'rejected') top.appendChild(el('span', { className: 'badge' }, '已丢弃'));
  if (p.conflict) top.appendChild(el('span', { className: 'badge badge-err' }, '与当前设定冲突'));
  card.appendChild(top);
  card.appendChild(el('p', { className: 'bk-prop-t' }, proposalSummary(p)));
  // B1-S4：`before → after` 摘要一行（完整对照在「三栏对照裁决」抽屉）
  if (p.diff) card.appendChild(el('p', { className: 'bk-prop-diff' }, proposalDiffLine(p)));
  if (p.source && p.source.quote) {
    const quote = el('blockquote', { className: 'bk-prop-q' }, `「${p.source.quote}」`);
    card.appendChild(quote);
    const locate = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '定位');
    locate.title = p.status === 'stale' ? '原句可能已不在正文里' : '跳回正文中的原句';
    locate.addEventListener('click', () => act.onLocate(p));
    quote.appendChild(locate);
  }
  // B1-S4：stale 如实给可读原因（正文改 / 设定变），不只一句「已作废」
  if (p.status === 'stale' || p.stale_reason) {
    const why =
      p.status === 'stale'
        ? '正文已改，这条已作废。'
        : p.stale_reason === 'state_changed'
          ? '设定已变：这条的「旧状态」不再成立，不可采纳。'
          : '正文已改：原句可能已不在正文里，不可采纳。';
    card.appendChild(el('p', { className: 'bk-prop-stale' }, why));
  } else if (p.status === 'pending') {
    const foot = el('div', { className: 'bk-panel-actions' });
    const adopt = el('button', { className: 'btn btn-sm', type: 'button' }, '采纳');
    adopt.addEventListener('click', () => act.onAdopt([p.id]));
    const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃');
    drop.addEventListener('click', () => act.onDiscard([p.id]));
    foot.appendChild(adopt);
    foot.appendChild(drop);
    card.appendChild(foot);
  }
  return card;
}

/** 三页签分发入口：book_desk 在 renderBookPanel 之后以本函数替换 body。 */
export function renderPanelData(
  body: HTMLElement,
  tab: 'codex' | 'hooks' | 'props',
  st: PanelFaceState,
  act: PanelFaceActions,
): void {
  body.innerHTML = '';
  body.setAttribute('aria-label', TAB_LABELS[tab]);
  if (tab === 'codex') codexFace(body, st.codex, act);
  else if (tab === 'hooks') hooksFace(body, st.hooks, act);
  else propsFace(body, st.props, act);
}

// ── 视角审计卡（追加进 scene 页签；04 §4.3 / 02 §5.2） ──────────────────

export interface AuditState {
  running: boolean;
  ran: boolean;
  err: string;
  findings: PovFinding[];
  scenes: PovAuditPayload['scenes'];
  coverage: number;
}

export interface AuditActions {
  onAudit: () => void;
  onAuditLlm: () => void;
  onLocateLine: (line: number) => void;
}

export function renderAuditCard(body: HTMLElement, st: AuditState, act: AuditActions): void {
  const card = el('div', { className: 'bk-card bk-audit' });
  const head = el('div', { className: 'bk-ent-head' });
  head.appendChild(el('h3', {}, '视角审计'));
  if (st.ran && !st.err) {
    head.appendChild(
      el('span', { className: `badge${st.findings.length ? ' badge-warn' : ' badge-ok'}` },
        st.findings.length ? `${st.findings.length} 处发现` : '无发现'),
    );
  }
  card.appendChild(head);
  if (st.running) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, '审计中（读本地正文，零费用）…'));
    body.appendChild(card);
    return;
  }
  if (st.err) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, `审计失败：${st.err}`));
  } else if (st.ran) {
    const unprotected = (st.scenes || []).filter((s) => s.unprotected);
    if (st.findings.length) {
      for (const f of st.findings) {
        const row = el('div', { className: 'bk-audit-row' });
        row.appendChild(
          el('span', { className: `bk-audit-code${f.severity === 'error' ? ' bk-audit-err' : ''}` },
            `[${f.code}] 第 ${f.line} 行`),
        );
        row.appendChild(el('span', { className: 'bk-audit-cmt' }, `${f.comment}「${f.snippet}」`));
        const b = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '定位');
        b.addEventListener('click', () => act.onLocateLine(Number(f.line) || 1));
        row.appendChild(b);
        card.appendChild(row);
      }
    } else {
      card.appendChild(el('p', { className: 'bk-panel-note' }, '没有发现视角越界。'));
    }
    if (unprotected.length) {
      card.appendChild(
        el('p', { className: 'bk-panel-note' },
          `未设防：${unprotected.map((s) => s.sid).join('、')} 场景没有写 pov——这些场不做知识过滤。`),
      );
    }
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, `本章账本覆盖 ${st.coverage} 条事实。账本靠章后抽取→采纳养出来；越完整，知识类审计越有用。`),
    );
  } else {
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, '还没审计过。规则审计读本地正文，零费用、零调用。'),
    );
  }
  const foot = el('div', { className: 'bk-panel-actions' });
  const rerun = el('button', { className: 'btn btn-sm', type: 'button' }, st.ran ? '重新审计' : '视角审计');
  rerun.disabled = st.running;
  rerun.addEventListener('click', () => act.onAudit());
  foot.appendChild(rerun);
  const llm = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '让模型再审一遍');
  llm.disabled = st.running || !st.ran;
  llm.title = '将发起 1 次调用（计费）：只审规则判不了的那几类（A6/B4/C2/D 与 A5 确认）';
  llm.addEventListener('click', () => act.onAuditLlm());
  foot.appendChild(llm);
  foot.appendChild(el('span', { className: 'bk-cost-hint' }, '将发起 1 次调用'));
  card.appendChild(foot);
  body.appendChild(card);
}

// ── 对话框（#4 定稿前检查 / #5 重开影响分析 + 实体/伏笔编辑） ────────────

function dlgBackdrop(dialogHost: HTMLElement, title: string): HTMLDivElement {
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg',
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bk-dlg-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, title));
  backdrop.appendChild(dlg);
  dialogHost.innerHTML = '';
  dialogHost.appendChild(backdrop);
  const prevFocus = document.activeElement as HTMLElement | null;
  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Escape') {
      kev.preventDefault();
      close();
    } else if (kev.key === 'Tab') {
      const f = Array.from(
        dlg.querySelectorAll('button,input,select,textarea,[href]'),
      ).filter((x) => !(x as HTMLButtonElement).disabled && (x as HTMLElement).offsetParent !== null) as HTMLElement[];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      if (kev.shiftKey && i <= 0) {
        kev.preventDefault();
        f[f.length - 1].focus();
      } else if (!kev.shiftKey && (i < 0 || i === f.length - 1)) {
        kev.preventDefault();
        f[0].focus();
      }
    }
  });
  (dlg as unknown as { __close: () => void }).__close = close;
  return dlg;
}

function dlgClose(dlg: HTMLDivElement): void {
  (dlg as unknown as { __close?: () => void }).__close?.();
}

function checkRowEl(row: CheckRow): HTMLElement {
  const el2 = el('div', { className: 'bk-check', 'data-k': row.k });
  el2.appendChild(el('span', { className: 'bk-check-ico', 'aria-hidden': 'true' }, row.k === 'ok' ? '✓' : row.k === 'warn' ? '!' : '✕'));
  const t = el('div', { className: 'bk-check-t' });
  t.appendChild(el('strong', {}, row.title));
  if (row.note) t.appendChild(el('small', {}, row.note));
  el2.appendChild(t);
  return el2;
}

/** #4 定稿前检查（04 §4.5）：三态行 +「定稿会做三件事…」说明；阻塞时主按钮禁用。 */
export function openFinalizeDialog(
  dialogHost: HTMLElement,
  payload: { title: string; rows: CheckRow[]; busy?: boolean; onConfirm: () => void },
): void {
  const dlg = dlgBackdrop(dialogHost, payload.title);
  for (const row of payload.rows) dlg.appendChild(checkRowEl(row));
  dlg.appendChild(
    el(
      'p',
      { className: 'bk-dlg-note' },
      '定稿会做三件事：锁定正文、存一份快照、让模型读一遍正文并提出设定变更。最后一步用 1 次 AI 调用，结果只是提案。',
    ),
  );
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '再想想');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '定稿并锁定');
  const blocked = payload.rows.some((r) => r.k === 'error');
  if (blocked) {
    ok.disabled = true;
    ok.title = '预检有阻塞项（红叉行），处理后再定稿';
  }
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    dlgClose(dlg);
    payload.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）
}

/** #5 重开影响分析：GET reopen/impact 的六类 → 有数据的行；说明「重开前自动存快照」。 */
export function openReopenDialog(
  dialogHost: HTMLElement,
  payload: { title: string; rows: CheckRow[]; loading?: boolean; onConfirm: () => void },
): void {
  const dlg = dlgBackdrop(dialogHost, payload.title);
  dlg.appendChild(
    el('p', {}, '重开后这一章回到「修改中」。下面这些是从它长出来的，改了正文它们可能就不再成立：'),
  );
  if (payload.loading) {
    dlg.appendChild(el('p', { className: 'bk-dlg-note' }, '正在统计影响（零费用）…'));
  } else {
    for (const row of payload.rows) dlg.appendChild(checkRowEl(row));
  }
  dlg.appendChild(
    el('p', { className: 'bk-dlg-note' }, '重开前自动存快照。再定稿时只对改动的段落重新抽取。'),
  );
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '先不改');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '重开');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    dlgClose(dlg);
    payload.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

function textField(dlg: HTMLElement, id: string, label: string, value: string, hint: string, type = 'text'): void {
  const wrap = el('div', { className: 'bk-field' });
  const input = el('input', { className: 'input', id, type });
  input.value = value;
  wrap.appendChild(el('label', { for: id }, label));
  wrap.appendChild(input);
  wrap.appendChild(el('p', { className: 'hint' }, hint));
  dlg.appendChild(wrap);
}

function fieldVal(dlg: HTMLElement, id: string): string {
  const input = qs<HTMLInputElement>(`#${id}`, dlg);
  return input ? input.value.trim() : '';
}

/** 伏笔「编辑」→ hooks/save（请求不带 events——服务端保留既有事件）。 */
export function openHookEditDialog(
  dialogHost: HTMLElement,
  payload: { hook: HookView; onSave: (hook: Record<string, unknown>) => void },
): void {
  const h = payload.hook;
  const dlg = dlgBackdrop(dialogHost, `编辑伏笔 ${h.id}`);
  textField(dlg, 'bk-hk-title', '标题', h.title || '', '伏笔的名字（告警文案里显示）');
  textField(dlg, 'bk-hk-summary', '摘要', h.summary || '', '一句话说明这条线是什么');
  textField(dlg, 'bk-hk-target', '预计回收章', h.target_chapter_index === null || h.target_chapter_index === undefined ? '' : String(Number(h.target_chapter_index) + 1), '1 基章号（0 基 +1 显示）；留空 = 未设回收章', 'number');
  textField(dlg, 'bk-hk-trigger', '触发事件', h.trigger || '', '回收时会发生什么（CFPG trigger）');
  textField(dlg, 'bk-hk-imp', '推论', h.implications || '', '这条线索暗示的事实（Implications）');
  textField(dlg, 'bk-hk-linked', '关联实体', (h.linked_entities || []).join(' '), '空格分隔的实体 id');
  const stWrap = el('div', { className: 'bk-field' });
  const stSel = el('select', { className: 'input', id: 'bk-hk-status' });
  for (const [v, label] of [['open', '进行中'], ['resolved', '已回收'], ['dropped', '显式放弃']] as Array<[string, string]>) {
    const opt = el('option', { value: v }, label);
    if (h.status === v) opt.selected = true;
    stSel.appendChild(opt);
  }
  stWrap.appendChild(el('label', { for: 'bk-hk-status' }, '宿主状态'));
  stWrap.appendChild(stSel);
  stWrap.appendChild(el('p', { className: 'hint' }, 'dropped 压过一切自动判定；resolved 需通过五项校验，否则显示「回收存疑」。'));
  dlg.appendChild(stWrap);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    const targetRaw = fieldVal(dlg, 'bk-hk-target');
    const hook: Record<string, unknown> = {
      id: h.id,
      title: fieldVal(dlg, 'bk-hk-title') || h.id,
      summary: fieldVal(dlg, 'bk-hk-summary'),
      priority: Number(h.priority) || 2,
      status: (qs<HTMLSelectElement>('#bk-hk-status', dlg) as HTMLSelectElement).value,
      trigger: fieldVal(dlg, 'bk-hk-trigger'),
      implications: fieldVal(dlg, 'bk-hk-imp'),
      linked_entities: fieldVal(dlg, 'bk-hk-linked').split(/\s+/).filter(Boolean),
      exempt: h.exempt || [],
    };
    // planted / plot 原样带走：宿主记录的唯一真值不能在「编辑元数据」时丢掉；
    // events 故意不传（服务端保留既有事件列表，见 hooks_service.save_hook）。
    if (h.planted) hook.planted = h.planted;
    if (h.plot) hook.plot = h.plot;
    if (targetRaw) {
      const n = Number(targetRaw);
      if (Number.isFinite(n) && n >= 1) hook.target_chapter_index = n - 1;
    }
    dlgClose(dlg);
    payload.onSave(hook);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

/** 实体卡「编辑」→ codex/save（base_revision 乐观锁由 book_desk 传）；可删（codex/delete）。 */
export function openEntityEditDialog(
  dialogHost: HTMLElement,
  payload: { card: CodexCardView; onSave: (card: Record<string, unknown>) => void; onDelete?: () => void },
): void {
  const c = payload.card;
  const dlg = dlgBackdrop(dialogHost, `编辑 ${c.name || c.id}`);
  textField(dlg, 'bk-ent-name', '名称', c.name || '', '实体的正名（别名命中用它和别名表）');
  textField(dlg, 'bk-ent-alias', '别名', (c.aliases || []).join('、'), '逗号分隔；别名命中进上下文与审计');
  textField(dlg, 'bk-ent-imp', '重要度', String(c.importance ?? 3), '1（最重要）– 5；影响排序与降级顺序', 'number');
  textField(dlg, 'bk-ent-lock', '禁写词', (c.lock_words || []).join('、'), '这些词不允许出现在候选稿里（如未揭露的真名）');
  const bodyWrap = el('div', { className: 'bk-field' });
  const ta = el('textarea', { className: 'input', id: 'bk-ent-body', rows: '4' });
  ta.value = c.body || '';
  bodyWrap.appendChild(el('label', { for: 'bk-ent-body' }, '补充描述（AI 可见）'));
  bodyWrap.appendChild(ta);
  bodyWrap.appendChild(el('p', { className: 'hint' }, '自由正文；作者研究笔记请写在卡片的 notes，不进上下文。'));
  dlg.appendChild(bodyWrap);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  if (payload.onDelete) {
    // 两段式删除：第一下只arm（标签变「确认删除」），第二下才真删（防回车误触）
    const del = el('button', { className: 'btn btn-ghost', type: 'button' }, '删除这张卡');
    del.addEventListener('click', () => {
      if (del.dataset.armed === '1') {
        dlgClose(dlg);
        payload.onDelete?.();
        return;
      }
      del.dataset.armed = '1';
      del.textContent = '确认删除（不可撤销）';
      del.classList.remove('btn-ghost');
    });
    foot.appendChild(del);
  }
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存改动');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    // 只回传卡片的具名头键：GET 的 path / mentions 是读面字段，混进 card 会被
    // card_from_yaml 收进 extra 写进卡片 YAML（污染 round-trip）
    const impRaw = Number(fieldVal(dlg, 'bk-ent-imp'));
    const importance = Number.isFinite(impRaw) ? Math.max(1, Math.min(5, Math.round(impRaw))) : 3;
    const card: Record<string, unknown> = {
      id: c.id,
      type: c.type,
      name: fieldVal(dlg, 'bk-ent-name') || c.id,
      aliases: fieldVal(dlg, 'bk-ent-alias').split(/[、,，]/).map((s) => s.trim()).filter(Boolean),
      include: c.include,
      importance,
      lock_words: fieldVal(dlg, 'bk-ent-lock').split(/[、,，]/).map((s) => s.trim()).filter(Boolean),
      notes: c.notes || '',
      fields: c.fields || {},
      progressions: c.progressions || [],
      portraits: c.portraits || [],
      revision: Number(c.revision) || 0,
      body: (qs<HTMLTextAreaElement>('#bk-ent-body', dlg) as HTMLTextAreaElement).value,
    };
    dlgClose(dlg);
    payload.onSave(card);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

export { dlgClose };
