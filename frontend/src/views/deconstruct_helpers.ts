/**
 * 拆书实验室纯函数、类型与网络请求封装（从 deconstruct_panel.ts 拆出，Wave 3 ≤ 500L 治理）。
 * 纯函数正典通过 deconstruct_panel.ts re-export 给 frontend/tests/deconstruct_panel.test.ts 锁行为。
 */

import { getJSON, postJSON, type RequestOptions } from '../core/api';
import { parseWorkflowHash } from '../core/workflow_context';
import type { QuotaPlan } from './deconstruct_progress';

// ── 后端返回形状（拆书 §3.2 / §5.1；只声明用到的字段） ──────────────

export interface PlanRow {
  index: number;
  title?: string;
  chars?: number;
}

export type DeconstructMode = 'classic' | 'funnel' | 'story_bible';

export interface PlanCostSummary {
  local_calls?: number;
  cloud_calls?: number;
  estimated_cost_cny?: number;
  budget_ok?: boolean;
  budget_warning?: string | null;
}

export interface PlanResult {
  ok: boolean;
  run_id: string;
  mode?: DeconstructMode;
  book_hash?: string;
  book_title?: string;
  structure: string; // chapters | fallback_chunks
  notes?: string;
  chapters: number;
  chapters_total?: number;
  calls: number;
  estimated_calls?: number;
  cached_ledgers?: number;
  cached_chapters?: number;
  incremental?: boolean;
  skipped_chapters?: number;
  added_chapters?: number;
  modified_chapters?: number;
  delta_chapters?: number;
  estimated_saved_ratio?: number;
  chars_total: number;
  chapter_rows?: PlanRow[];
  sampling?: { gold_chapters?: number; peak_chapters?: number; body_chapters?: number; raptor_arcs?: number };
  cost_plan?: PlanCostSummary;
  quota_plan?: QuotaPlan;
  budget_ok?: boolean;
  budget_warning?: string | null;
  status?: string;
}

export interface BeatRow {
  id?: string;
  purpose?: string;
  summary?: string;
  target_chars?: number;
  title?: string;
  goal?: string;
  conflict?: string;
  outcome?: string;
  [key: string]: unknown;
}

export interface ChapterJson {
  index: number;
  title?: string;
  chars?: number;
  tier?: string;
  tension_score?: number;
  status?: string; // done | failed | skipped
  structure?: { dialogue_ratio?: number; paragraph_count?: number; scene_count?: number };
  rhythm?: { tension?: number[]; tension_basis?: string };
  hooks?: Array<{ type?: string }>;
  beats?: BeatRow[];
  map_card?: { summary?: string; conflict_type?: string; end_hook?: string; characters?: string[] };
}

export interface RunRow {
  run_id: string;
  mode?: DeconstructMode;
  book_hash?: string;
  status: string;
  source?: { kind?: string; label?: string };
  chapters?: number;
  planned_calls?: number;
  calls?: number;
  structure?: string;
  notes?: string;
  counts?: { done?: number; failed?: number; skipped?: number };
  error?: string;
}

export interface RunDetail {
  ok: boolean;
  run: RunRow;
  chapters: ChapterJson[];
  report?: string;
  beats_candidate?: BeatRow[];
}

export interface TemplateMeta {
  name: string;
  beats?: number;
  created_at?: string;
  source?: { label?: string };
}

export interface Overview {
  ok: boolean;
  runs: RunRow[];
  templates: TemplateMeta[];
}

export interface LocalBook {
  id: string;
  title?: string;
  chapters?: number;
  chars?: number;
  structure?: string;
}

export interface LocalBookList {
  ok: boolean;
  books: LocalBook[];
}

export interface DeconstructPanelHandle {
  refresh(): void;
  destroy(): void;
}

export interface DeconstructPrefill {
  sourceKind?: 'bookengine' | 'local';
  mode?: DeconstructMode;
  sourceUrl?: string;
  bookUrl?: string;
  localBookId?: string;
  label?: string;
  autoPlan?: boolean;
}

export interface DeconstructMountOptions {
  prefill?: DeconstructPrefill;
}

// ── 纯函数（vitest 锁行为） ────────────────────────────────────────

const TEMPLATE_NAME_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;

export function templateNameValid(name: string): boolean {
  return TEMPLATE_NAME_RE.test((name || '').trim());
}

export interface PlanInputState {
  sourceKind: 'bookengine' | 'local';
  mode?: DeconstructMode;
  sourceUrl?: string;
  bookUrl?: string;
  bookId?: string;
  maxChapters?: number;
  chapterStart?: number;
  chapterEnd?: number;
  pauseAfterResolve?: boolean;
  incremental?: boolean;
}

/** 来源选择状态 → plan 请求载荷（二选一：bookengine 需 sourceUrl+bookUrl；local 需 bookId；三模式兼容）。 */
export function buildPlanPayload(state: PlanInputState): Record<string, unknown> {
  const payload: Record<string, unknown> = { confirm: true, source: state.sourceKind };
  if (state.mode) payload.mode = state.mode;
  if (state.sourceKind === 'bookengine') {
    const su = (state.sourceUrl || '').trim();
    const bu = (state.bookUrl || '').trim();
    if (!su || !bu) throw new Error('书源拆解需要源地址与书籍地址（缺一即没有书）');
    payload.sourceUrl = su;
    payload.bookUrl = bu;
  } else {
    const id = (state.bookId || '').trim();
    if (!id) throw new Error('本地拆解需要从书架选一本书');
    payload.book_id = id;
  }
  if (typeof state.maxChapters === 'number' && state.maxChapters > 0) {
    payload.max_chapters = state.maxChapters;
  }
  if (typeof state.chapterStart === 'number' && state.chapterStart > 0) {
    payload.chapter_start = state.chapterStart;
  }
  if (typeof state.chapterEnd === 'number' && state.chapterEnd > 0) {
    payload.chapter_end = state.chapterEnd;
  }
  if (state.mode === 'story_bible' && typeof state.pauseAfterResolve === 'boolean') {
    payload.pause_after_resolve = state.pauseAfterResolve;
  }
  if (state.mode === 'story_bible' && typeof state.incremental === 'boolean') {
    payload.incremental = state.incremental;
  }
  return payload;
}

export function buildStoryBibleRunPayload(state: PlanInputState): Record<string, unknown> {
  return buildPlanPayload({ ...state, mode: 'story_bible' });
}

export function planBudgetWarning(plan: Pick<PlanResult, 'budget_warning' | 'cost_plan'>): string {
  const direct = String(plan.budget_warning || '').trim();
  if (direct) return direct;
  return String(plan.cost_plan?.budget_warning || '').trim();
}

export function planHeadline(plan: Pick<PlanResult, 'chapters' | 'calls' | 'estimated_calls'>): string {
  const calls = typeof plan.calls === 'number' ? plan.calls : Number(plan.estimated_calls) || 0;
  return `将拆 ${Number(plan.chapters) || 0} 章 · 预计 ${calls} 次 LLM 调用`;
}

export function structureHint(plan: Pick<PlanResult, 'structure' | 'notes'>): {
  ok: boolean;
  text: string;
} {
  if (plan.structure === 'chapters') {
    return { ok: true, text: '章节结构已识别，节拍边界可按章对齐。' };
  }
  const note = (plan.notes || '').trim();
  return {
    ok: false,
    text: note || '未识别章节结构，已按定长切块——节拍边界不可靠，模板质量自行判断。',
  };
}

const PURPOSE_LABELS: Record<string, string> = {
  hook: '钩子',
  setup: '铺陈',
  turn: '转折',
  escalate: '升级',
  reveal: '揭示',
  climax: '高潮',
  cool_down: '回落',
  transition: '过渡',
  payoff: '回收',
};

export function purposeLabel(purpose: string): string {
  return PURPOSE_LABELS[purpose] || purpose || '（未知）';
}

const HOOK_LABELS: Record<string, string> = {
  mystery: '悬念',
  threat: '威胁',
  promise: '承诺',
  other: '其他',
};

export function hookLabel(type: string): string {
  return HOOK_LABELS[type] || type || '其他';
}

export function hooksLine(hooks: Array<{ type?: string }> | undefined): string {
  const counts: Record<string, number> = {};
  for (const h of hooks || []) {
    const t = String((h && h.type) || 'other');
    counts[t] = (counts[t] || 0) + 1;
  }
  const parts = Object.keys(counts)
    .sort((a, b) => (counts[b] || 0) - (counts[a] || 0))
    .map((t) => `${hookLabel(t)} ${counts[t]}`);
  return parts.length ? parts.join(' · ') : '无钩子';
}

export function tensionPoints(values: number[] | undefined, w: number, h: number): string {
  const vals = (values || []).map((v) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0));
  if (vals.length < 2 || w <= 0 || h <= 0) return '';
  const n = vals.length;
  return vals
    .map((v, i) => {
      const x = Math.round((i / (n - 1)) * w * 100) / 100;
      const y = Math.round((1 - v) * h * 100) / 100;
      return `${x},${y}`;
    })
    .join(' ');
}

export function keptBeats(beats: BeatRow[], dropped: Set<string>): BeatRow[] {
  const keep: BeatRow[] = [];
  beats.forEach((b, i) => {
    const key = String(b.id || `#${i}`);
    if (!dropped.has(key)) keep.push(b);
  });
  return keep;
}

export function collectBeats(chapters: ChapterJson[]): BeatRow[] {
  const out: BeatRow[] = [];
  const done = (chapters || []).filter((c) => c.status === 'done');
  done.sort((a, b) => Number(a.index || 0) - Number(b.index || 0));
  for (const ch of done) for (const b of ch.beats || []) out.push(b);
  return out;
}

export function defaultTemplateName(label: string, runId: string): string {
  const base = String(label || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  if (base && TEMPLATE_NAME_RE.test(base)) return base;
  const tail = String(runId || '').slice(-6).toLowerCase();
  return `decon-${tail || 'template'}`;
}

export function extractDeconstructPrefillFromHash(hash?: string): DeconstructPrefill | undefined {
  const ctx = parseWorkflowHash(hash);
  if (ctx.localBookId) {
    return { sourceKind: 'local', localBookId: ctx.localBookId, label: ctx.name || ctx.title };
  }
  if (ctx.sourceUrl || ctx.bookUrl) {
    return {
      sourceKind: 'bookengine',
      sourceUrl: ctx.sourceUrl || '',
      bookUrl: ctx.bookUrl || '',
      label: ctx.name || ctx.title,
    };
  }
  return undefined;
}

export function bibleStatusLabel(status: string | undefined): string {
  const map: Record<string, string> = {
    ready: '已完成',
    awaiting_review: '待校对',
    running: '运行中',
    planned: '仅计划未跑',
    cancelled: '已取消',
    failed: '失败',
  };
  const key = String(status || '').trim().toLowerCase();
  return map[key] || String(status || '未知');
}

// ── 网络动作（显式 confirm；薄封装便于桩测） ─────────────────────────

export function planRequest(
  state: Parameters<typeof buildPlanPayload>[0],
  opts?: RequestOptions,
): Promise<PlanResult> {
  return postJSON<PlanResult>('/api/deconstruct/plan', buildPlanPayload(state), opts);
}

export function runRequest(
  runId: string,
  opts?: RequestOptions,
): Promise<{ ok: boolean; run_id: string; job_id: string; book_hash?: string }> {
  return postJSON('/api/deconstruct/run', { confirm: true, run_id: runId }, opts);
}

export function storyBibleRunRequest(
  state: PlanInputState,
  opts?: RequestOptions,
): Promise<{ ok: boolean; run_id: string; job_id: string; book_hash?: string }> {
  return postJSON('/api/deconstruct/run', buildStoryBibleRunPayload(state), opts);
}

export function saveTemplateRequest(
  body: { run_id: string; name: string; beats?: BeatRow[]; brief?: string },
  opts?: RequestOptions,
): Promise<{ ok: boolean; name: string; beats: number; preview?: BeatRow[] }> {
  return postJSON('/api/deconstruct/template/save', { confirm: true, ...body }, opts);
}

export function discardRequest(runId: string, opts?: RequestOptions): Promise<{ ok: boolean; status: string }> {
  return postJSON('/api/deconstruct/discard', { confirm: true, run_id: runId }, opts);
}

export function overviewRequest(opts?: RequestOptions): Promise<Overview> {
  return getJSON<Overview>('/api/deconstruct?limit=50', opts);
}

export function runDetailRequest(runId: string, opts?: RequestOptions): Promise<RunDetail> {
  return getJSON<RunDetail>(`/api/deconstruct?run=${encodeURIComponent(runId)}`, opts);
}

export function localBooksRequest(opts?: RequestOptions): Promise<LocalBookList> {
  return getJSON<LocalBookList>('/api/localbook/list', opts);
}

export function confirmGate(title: string, message: string, okText: string): Promise<boolean> {
  const w = window as unknown as {
    askConfirm?: (o: { title?: string; message?: string; confirmText?: string }) => Promise<boolean>;
  };
  if (typeof w.askConfirm === 'function') return w.askConfirm({ title, message, confirmText: okText });
  return Promise.resolve(true);
}
