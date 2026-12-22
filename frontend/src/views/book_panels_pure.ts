/**
 * #book 右栏面板纯函数（vitest 锁；口径对齐 TierC-02 §三/§四/§五）。
 * 零 DOM 依赖，可在 node 环境直接单测。
 */

import type {
  CheckRow,
  HookView,
  PovFinding,
  ProposalView,
  ReopenImpactPayload,
  TimelineLayout,
} from './book_panels_types';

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
  const axisY = Math.max(84, 16 + rows.length * 24 + 8);
  return {
    width: 280,
    axisY,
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
