/**
 * #book 右栏面板类型定义与 DOM 窄包装（从 book_panels.ts 拆出）。
 * 本模块仅对 book_desk 做 type-only 导入，不产生任何运行时静态依赖，
 * 保持 04 §6.1 独立 chunk 体积门。
 */

import { el as elBase } from '../core/dom';
import type { BookTab } from './book_desk';

/** dom.el 的窄包装（语义同 core/dom.el / book_desk.el）。 */
export function el<K extends keyof HTMLElementTagNameMap>(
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

export interface CheckRow {
  k: 'ok' | 'warn' | 'error';
  title: string;
  note: string;
}

export interface BookPanelOpts {
  tab: BookTab;
  locked: boolean;
  badge?: number;
  deriveStale?: boolean;
  onTab: (t: BookTab) => void;
}

export interface FaceStateBase {
  state: 'idle' | 'loading' | 'ok' | 'err';
  err: string;
}

export interface MatrixGrid {
  chapters: Array<{ id: string; title: string }>;
  cols: Array<{ id: string; name: string }>;
  cells: Record<string, Record<string, string>>;
  currentNodeId: string;
}

export interface CodexFaceState extends FaceStateBase {
  cards: CodexCardView[];
  filter: string;
  picked: string;
  matrix: { on: boolean; state: 'idle' | 'loading' | 'ok' | 'err'; err: string } & {
    grid?: MatrixGrid;
  };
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
  onGeneratePortrait?: (card: CodexCardView) => void;
  onPublishMaterial?: (card: CodexCardView) => void;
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
