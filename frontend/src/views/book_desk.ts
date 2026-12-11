/**
 * Tier C F0：#book 三栏写作台懒加载块（Doc 04 §2.3–2.4 / §4.1、§4.3）。
 *
 * 冻结接缝（04 §2.4，壳 book.js 只喂 route/hosts/onRoute/msg，块不碰 hash、
 * 不调全局 toast、不在对话框宿主之外造浮层）：
 *   mountBookDesk(opts) → BookDeskHandle { open / refresh / isDirty / flushSave / destroy }
 *
 * F0 范围：编排 + 书稿树（book_tree.ts）+ CM6 编辑器（1,500ms 防抖自动保存、
 * ⌘S、409 冲突对话框、快照恢复、draftGuard 草稿）+ 右栏五页签骨架（book_panels.ts）。
 * 场景条 / 节拍条 / 候选稿 / 右栏数据面随 F1–F3 落地（04 §2.5 子轨表）。
 *
 * 双轨口径：路由解析/写回的正典纯函数在本文件（frontend/tests/book_desk.test.ts
 * 锁行为）；经典壳 book.js 因双轨边界无法 import 本模块，带等价的逐字段实现，
 * 由 tests/test_book_ui.py 的 node 垫片锁住同语义——两处改任一处必须同步。
 */

import { getJSON, postJSON, waitForJob, ApiError } from '../core/api';
import { draftGuard } from '../core/draft_guard';
import { on as sseOn } from '../core/sse';
import { el as elBase, qs } from '../core/dom';
import { applyExternalChange, type Cm6ShellHandle } from '../editor/cm6_shell';
import { paintBookTree, type BookTreeOpts } from './book_tree';
// book_derive 是独立懒加载块（04 §2.3 装载序：**点「衍生」页签才 import()**，只装载
// 一次）——值面在 ensureDerivePanel 里动态 import 取得；这里只留类型（import type
// 不进运行依赖，不把衍生块拖进 book_desk 块）。
import type { BookDeriveHandle } from './book_derive';
import type { AdoptOutcome, EnrichedProposalView } from './book_patch_drawer';
// book_panels 是独立 chunk（04 §6.1 体积门：book_desk 块 gzip ≤ 24,576B，超档时把
// 右栏页签拆成独立块并与本块同批装载）——值面在 mountBookDesk 里 await import 取得，
// 这里只留类型（import type 不进运行依赖）。
import type {
  AuditState,
  BookPanelOpts,
  CodexCardView,
  CodexFaceState,
  HookAlertView,
  HookView,
  HooksFaceState,
  PanelFaceActions,
  PanelFaceState,
  PovAuditPayload,
  ProposalView,
  PropsFaceState,
  ReopenImpactPayload,
} from './book_panels';
import {
  buildInsertHunk,
  contextPreviewText,
  contextTail,
  contractReport,
  countCharsStrip,
  expandGate,
  expandMaxFromBook,
  findAnchorLine,
  insertLineAfterAnchor,
  openAdoptDialog,
  openFullPromptDialog,
  openSceneEditDialog,
  paintBeatBar,
  paintBeatWork,
  paintSceneStrip,
  parseFenceLine,
  renderScenePanelBody,
  sceneBodyChars,
  serializeFenceLine,
  toggleExpandPick,
  type BeatIssueRow,
  type BeatSheetView,
  type BeatSpan,
  type BeatView,
  type CandidateView,
  type ContextView,
  type SceneSpanView,
} from './book_beats';

import {
  findSceneAtLine,
  createSceneSwitchScheduler,
  renderSurfacingPanel,
  surfacingFromContext,
  nextHookId,
  type SceneSwitchScheduler,
} from './book_surfacing';

// 样式随块走（04 §2.3）：Vite cssCodeSplit → chunks/book_desk-<hash>.css
import './book_desk.css';

/** dom.el 的窄包装：children 直接收 string（块内调用面更短）；语义同 core/dom.el。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}
export { el };

export type BookTab = 'scene' | 'codex' | 'hooks' | 'props' | 'derive';

export interface BookRoute {
  slug: string;
  node?: string;
  scene?: string;
  tab?: BookTab;
}

export const BOOK_TABS: readonly BookTab[] = ['scene', 'codex', 'hooks', 'props', 'derive'];

/** hash 参数（shell 已剥掉 `#book?` 前缀）→ 结构化路由；非法 tab 回落 scene。 */
export function parseBookRoute(params: URLSearchParams): BookRoute | null {
  const slug = (params.get('slug') || '').trim();
  if (!slug) return null;
  const rawTab = params.get('tab') || '';
  const tab = (BOOK_TABS as readonly string[]).includes(rawTab) ? (rawTab as BookTab) : 'scene';
  return {
    slug,
    node: params.get('node') || undefined,
    scene: params.get('scene') || undefined,
    tab,
  };
}

/** 结构化路由 → hash 参数串（不含 `#book?`）；缺省项不写进参数，刷新可复原。 */
export function serializeBookRoute(route: BookRoute): string {
  const p = new URLSearchParams();
  p.set('slug', route.slug);
  if (route.node) p.set('node', route.node);
  if (route.scene) p.set('scene', route.scene);
  if (route.tab && route.tab !== 'scene') p.set('tab', route.tab);
  return p.toString();
}

/** 离开当前写作上下文是否需要 flushSave：切出 #book 或换书都算；同书内换章由块内处理。 */
export function needsBookFlush(
  prev: { view: string; slug?: string } | null,
  next: { view: string; slug?: string } | null,
): boolean {
  if (!prev || prev.view !== 'book') return false;
  if (!next || next.view !== 'book') return true;
  return prev.slug !== next.slug;
}

// ── 服务端视图形状（01 §0.5 契约；C0/C1 落地后以真后端为准） ──

export interface BookTreeNode {
  id: string;
  kind: 'volume' | 'chapter';
  title: string;
  status: string;
  chars?: number;
  target_chars?: number;
  children?: BookTreeNode[];
}

export interface BookPreflightIssue {
  level: 'ok' | 'warn' | 'error';
  code?: string;
  msg?: string;
}

export interface BookViewPayload {
  book?: { slug?: string; title?: string; kind?: string; compile_profiles?: Record<string, string>; targets?: { total_chars?: number } };
  tree?: BookTreeNode[];
  stats?: { chars?: number; total_chars?: number; nodes?: Record<string, { chars?: number }> };
  preflight?: { compile?: BookPreflightIssue[] };
}

export interface ScenePayloadRow {
  sid: string;
  start_line: number;
  end_line: number;
  attrs: Record<string, string>;
}

export interface NodeViewPayload {
  node?: { id?: string; title?: string; status?: string; parent?: string };
  node_id?: string;
  meta?: { id?: string; title?: string; status?: string; target_chars?: number };
  text?: string;
  sha256?: string;
  chars?: number;
  target_chars?: number;
  scenes?: Array<ScenePayloadRow | Record<string, string>>;
  beats?: Record<string, { start_line: number; end_line: number }>;
  candidates?: CandidateView[];
  issues?: Array<{ code?: string; node_id?: string; message?: string; severity?: string }>;
}

export interface BookDeskOptions {
  route: BookRoute;
  hosts: {
    head: HTMLElement;
    tree: HTMLElement;
    editor: HTMLElement;
    panel: HTMLElement;
    msg: HTMLElement;
    dialog: HTMLElement;
  };
  onRoute: (patch: Partial<BookRoute>) => void;
  msg: (
    text: string,
    kind?: 'info' | 'ok' | 'err',
    action?: { label: string; run: () => void },
  ) => void;
}

export interface BookDeskHandle {
  open(patch: Partial<BookRoute>): Promise<void>;
  refresh(scope: 'tree' | 'node' | 'panel' | 'derive'): Promise<void>;
  isDirty(): boolean;
  flushSave(): Promise<boolean>;
  destroy(): void;
}

const STATUS_LABELS: Record<string, string> = {
  outline: '大纲',
  drafting: '写作中',
  revising: '修改中',
  locked: '已定稿',
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] || status;
}

export function fmtInt(n: number): string {
  return Number(n || 0).toLocaleString('zh-CN');
}

/**
 * B1-S2 一键设防的纯变换：把 `lineText` 围栏行的属性保留、置 `pov=<charId>` 后重新
 * 序列化（映 `scene.sid`）。**保留其余属性/顺序**、覆盖既有 `pov`（换视角即改）。
 * 返回值可被 `parseFenceLine` 逐字段往返读回。抽纯函数便于 vitest 锁（`quickSetPov`
 * 本体触碰 CM6 视图，DOM 由走查覆盖）。
 */
export function fenceLineWithPov(sid: string, lineText: string, charId: string): string {
  const attrs = { ...parseFenceLine(lineText).attrs, pov: charId };
  return serializeFenceLine(sid, attrs);
}

type Cm6Module = typeof import('../editor/cm6_shell');
let cachedCm6: Promise<Cm6Module> | null = null;
/** CM6 壳懒加载（独立 chunk；静态引用会把 @codemirror 拖进本块——绝不静态 import）。 */
function loadCm6Module(): Promise<Cm6Module> {
  if (!cachedCm6) {
    cachedCm6 = import('../editor/cm6_shell');
  }
  return cachedCm6;
}

type DeriveModule = typeof import('./book_derive');
let cachedDerive: Promise<DeriveModule> | null = null;
/** 衍生页签块懒加载（04 §2.3：点「衍生」页签才 import('./book_derive')，只装载一次；
 *  失败清缓存可重试，先例 views_registry::loadMultimodalPanel / loadBookDesk）。 */
function loadDeriveModule(): Promise<DeriveModule> {
  if (!cachedDerive) {
    cachedDerive = import('./book_derive');
    cachedDerive.catch(() => {
      cachedDerive = null;
    });
  }
  return cachedDerive;
}

const AUTO_SAVE_MS = 1500;

interface UndoEntry {
  doneLabel: string;
  inverse: () => Promise<unknown>;
}

export async function mountBookDesk(opts: BookDeskOptions): Promise<BookDeskHandle> {
  const { route, hosts, onRoute, msg } = opts;
  const slug = route.slug;

  // 独立块（与 book_desk 同批装载，views_registry Promise.all；04 §6.1 体积门拆分）。
  // 预加载已命中模块缓存，此处等同同步。
  const panels = await import('./book_panels');
  const {
    renderBookPanel,
    renderPanelData,
    renderAuditCard,
    auditToAnnotations,
    buildMatrix,
    exemptKey,
    finalizeCheckRows,
    findQuoteLine,
    impactRows,
    openEntityEditDialog,
    openFinalizeDialog,
    openHookEditDialog,
    openReopenDialog,
  } = panels;

  let book: BookViewPayload | null = null;
  let curNodeId = '';
  let curTitle = '';
  let curStatus = 'drafting';
  let baseSha = '';
  let curChars = 0;
  let curTarget = 0;
  let dirty = false;
  let conflictPending = false;
  let destroyed = false;
  let saveTimer: ReturnType<typeof setTimeout> | null = null;
  let saveChain: Promise<unknown> = Promise.resolve();
  let cm: Cm6ShellHandle | null = null;
  let editorHost: HTMLElement | null = null;
  let statusEl: HTMLElement | null = null;
  let stripEl: HTMLElement | null = null;
  let beatsBarEl: HTMLElement | null = null;
  let beatWorkEl: HTMLElement | null = null;
  let unregisterDirty: (() => void) | null = null;
  const unsubs: Array<() => void> = [];
  const undoStack: UndoEntry[] = [];
  // ── F1 状态：场景 / 节拍 / 候选稿 / 上下文预览 ──
  let scenes: SceneSpanView[] = [];
  let nvBeatSpans: Record<string, BeatSpan> = {};
  let curScene = '';
  let sheet: BeatSheetView | null = null;
  let sheetIssues: BeatIssueRow[] = [];
  let beatsCandidates: string[] = [];
  let candidates: CandidateView[] = [];
  let expandBid = '';
  let expandJobId = '';
  let beatsJobId = '';
  // ── B1-S3 状态：字数闸门上限 / 勾选拍 / 模板张力折线 / 超期伏笔节点集 ──
  let expandPicked: string[] = [];
  let tensionSpark: Node | null = null;
  let templatePicker: typeof import('./book_template_picker') | null = null;
  let ctx: ContextView | null = null;
  let ctxState: 'loading' | 'ok' | 'err' = 'loading';
  let ctxError = '';
  let ctxSeq = 0; // 上下文请求序号：防抖切场时旧响应直接丢弃，防竞态覆盖（B1-S2）
  const sceneSwitcher: SceneSwitchScheduler = createSceneSwitchScheduler({
    getScenes: () => scenes,
    getCurrentSid: () => curScene,
    onSwitch: (sid) => {
      if (destroyed || !scenes.some((s) => s.sid === sid)) return;
      curScene = sid;
      onRoute({ scene: sid });
      paintBeats();
      if ((route.tab || 'scene') === 'scene') void loadContext();
    },
  });
  // ── F2 状态：设定 / 伏笔 / 提案三页签 + POV 审计 + 定稿 / 重开 ──
  let nodeIssues: Array<{ code?: string; message?: string }> = [];
  const faces: PanelFaceState = {
    codex: { state: 'idle', err: '', cards: [], filter: 'all', picked: '', matrix: { on: false, state: 'idle', err: '' } },
    hooks: { state: 'idle', err: '', data: null },
    props: { state: 'idle', err: '', locked: false, extracting: false, extractErr: '', proposals: [] },
  };
  const facePending: Partial<Record<'codex' | 'hooks' | 'props', Promise<void>>> = {};
  let audit: AuditState = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
  let auditLlmJobId = '';
  let extractJobId = '';
  let deriveStale = false;
  let matrixToken = 0;
  // ── F3 状态：衍生块（懒加载，首次进「衍生」页签才装载）──
  let deriveHandle: BookDeriveHandle | null = null;
  let deriveLoading = false;
  let deriveErr = '';
  let deriveBadge = 0; // 未装载时 keyframe_ready 的待审帧累计（页签角标）

  function bookTitle(): string {
    return (book && book.book && book.book.title) || slug;
  }

  function findNode(id: string): { node: BookTreeNode; parent: BookTreeNode | null } | null {
    const nodes = (book && book.tree) || [];
    for (const vol of nodes) {
      if (vol.id === id) return { node: vol, parent: null };
      for (const ch of vol.children || []) {
        if (ch.id === id) return { node: ch, parent: vol };
      }
    }
    return null;
  }

  function flatChapters(): BookTreeNode[] {
    const out: BookTreeNode[] = [];
    for (const vol of (book && book.tree) || []) {
      if (vol.kind === 'chapter') out.push(vol);
      for (const ch of vol.children || []) out.push(ch);
    }
    return out;
  }

  /** 树节点 + 每节点字数（stats.nodes 是唯一字数字面；节点元数据本身不带 chars）。 */
  function treeNodesWithChars(): BookTreeNode[] {
    const statsNodes = (book && book.stats && book.stats.nodes) || {};
    const withChars = (n: BookTreeNode): BookTreeNode => ({
      ...n,
      chars: Number((statsNodes[n.id] && statsNodes[n.id].chars) || 0),
      children: (n.children || []).map(withChars),
    });
    return ((book && book.tree) || []).map(withChars);
  }

  async function loadBook(): Promise<BookViewPayload> {
    book = await getJSON<BookViewPayload>(`/api/book?slug=${encodeURIComponent(slug)}`);
    return book;
  }

  // ── 头部（hosts.head：壳持有静态返回/编译按钮，块只写 crumb 区） ──
  function paintHead(): void {
    const crumb = qs('#bk-crumb', hosts.head);
    if (!crumb) return;
    crumb.innerHTML = '';
    crumb.appendChild(el('span', { className: 'bk-crumb-book' }, `《${bookTitle()}》`));
    if (curTitle) crumb.appendChild(el('span', { className: 'bk-crumb-sep' }, ' / '));
    if (curTitle) crumb.appendChild(el('span', {}, curTitle));
    if (curTitle) {
      crumb.appendChild(
        el('span', { className: 'badge bk-st-badge', 'data-bkstatus': curStatus }, statusLabel(curStatus)),
      );
    }
    // F2 头部动作：定稿（未定稿时）/ 重开（已定稿时）——按钮在 ui.views/book.html 静态持有
    const fin = qs<HTMLButtonElement>('#bk-finalize-btn', hosts.head);
    if (fin) fin.hidden = curStatus === 'locked' || !curNodeId;
    const reop = qs<HTMLButtonElement>('#bk-reopen-btn', hosts.head);
    if (reop) reop.hidden = curStatus !== 'locked' || !curNodeId;
  }

  // ── 状态行（保存态 / 字数 / 草稿恢复行） ──
  function paintStatus(): void {
    if (!statusEl) return;
    statusEl.innerHTML = '';
    const save = el('span', { className: 'bk-savestate', 'data-dirty': dirty ? '1' : '0' });
    if (conflictPending) {
      save.appendChild(document.createTextNode('保存已暂停（这一章在别处被改过）'));
    } else if (dirty) {
      save.appendChild(document.createTextNode('有未保存修改'));
    } else {
      const t = new Date();
      const hh = String(t.getHours()).padStart(2, '0');
      const mm = String(t.getMinutes()).padStart(2, '0');
      save.appendChild(document.createTextNode(`已保存 ${hh}:${mm}`));
    }
    statusEl.appendChild(save);
    statusEl.appendChild(
      el(
        'span',
        { className: 'bk-status-chars num' },
        fmtInt(curChars) + (curTarget ? ` / ${fmtInt(curTarget)}` : '') + ' 字',
      ),
    );
    statusEl.appendChild(el('span', { className: 'bk-status-grow' }));
    // F2 视角审计：零费用走 GET pov/audit；模型二遍是计费 POST（按钮旁写明 1 次调用）
    const auditBox = el('span', { className: 'bk-status-audit' });
    const aBtn = el(
      'button',
      { className: 'btn btn-ghost btn-sm', type: 'button' },
      audit.running ? '审计中…' : audit.ran ? `视角审计 · ${audit.findings.length} 处` : '视角审计',
    );
    aBtn.disabled = audit.running || !curNodeId;
    aBtn.title = '零费用：读本地已保存正文做规则审计（零 LLM 调用）';
    aBtn.addEventListener('click', () => {
      void runPovAudit();
    });
    auditBox.appendChild(aBtn);
    const llmBtn = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '让模型再审一遍');
    llmBtn.disabled = audit.running || !audit.ran || !!auditLlmJobId || !curNodeId;
    llmBtn.title = '将发起 1 次调用（计费）：只审规则判不了的那几类（A6/B4/C2/D 与 A5 确认）';
    llmBtn.addEventListener('click', () => {
      void runPovAuditLlm();
    });
    auditBox.appendChild(llmBtn);
    auditBox.appendChild(el('span', { className: 'bk-cost-hint' }, '将发起 1 次调用'));
    statusEl.appendChild(auditBox);
    if (curStatus === 'locked') {
      statusEl.appendChild(el('span', { className: 'badge badge-ok' }, '已定稿 · 只读'));
    }
  }

  async function offerDraftRestore(diskSha: string): Promise<void> {
    const key = `book:${slug}:${curNodeId}`;
    let rec: Awaited<ReturnType<typeof draftGuard.get>> = null;
    try {
      rec = await draftGuard.get(key);
    } catch {
      return;
    }
    if (!rec || typeof rec.content !== 'string' || rec.baseHash !== diskSha) return;
    const cur = cm ? cm.getValue() : '';
    if (rec.content === cur) {
      void draftGuard.remove(key);
      return;
    }
    const row = el('div', { className: 'bk-draft-row', role: 'status' });
    const when = new Date(rec.updatedAt);
    const hh = String(when.getHours()).padStart(2, '0');
    const mm = String(when.getMinutes()).padStart(2, '0');
    row.appendChild(document.createTextNode(`有一份未保存的草稿（${hh}:${mm}）`));
    const recover = el('button', { className: 'btn btn-sm', type: 'button' }, '恢复');
    recover.addEventListener('click', () => {
      if (cm && rec) {
        cm.setValueExternal(rec.content);
        dirty = true;
        paintStatus();
        scheduleSave();
      }
      row.remove();
      void draftGuard.remove(key);
    });
    const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃');
    drop.addEventListener('click', () => {
      row.remove();
      void draftGuard.remove(key);
    });
    row.appendChild(recover);
    row.appendChild(drop);
    if (statusEl) statusEl.insertBefore(row, statusEl.firstChild);
  }

  // ── CM6 编辑器 ──
  async function remountEditor(text: string, readOnly: boolean): Promise<void> {
    const mod = await loadCm6Module();
    if (destroyed) return;
    if (cm) {
      cm.destroy();
      cm = null;
    }
    if (editorHost) editorHost.remove();
    editorHost = el('div', { className: 'bk-editor-host' });
    const clip = qs('.bk-editor-clip', hosts.editor);
    if (clip) clip.insertBefore(editorHost, clip.firstChild);
    cm = mod.mountCm6Shell({
      parent: editorHost,
      doc: text,
      readOnly,
      onUserChange: () => {
        if (destroyed) return;
        dirty = true;
        paintStatus();
        scheduleSave();
      },
      onSave: () => {
        void saveNow();
      },
      onCursorLineChange: (line1) => { if (!destroyed) sceneSwitcher.onCursorLine(line1); },
      // POV 批注 gutter 标记（行号位 !）：点击跳到该行并显示违规码与原因（04 §4.3）
      onSelectAnnotation: (ann) => {
        const line = Number((ann as unknown as { line_start?: number }).line_start) || 1;
        if (cm) cm.jumpToLine(line);
        msg(String(ann.comment || ''), 'info');
      },
    });
  }

  /** 节点载荷 → 本地场景/锚/候选状态（openNode 与轻量刷新共用）。 */
  function absorbNodePayload(nv: NodeViewPayload): void {
    scenes = [];
    for (const item of nv.scenes || []) {
      const row = item as ScenePayloadRow;
      if (row && typeof row.sid === 'string') {
        scenes.push({ sid: row.sid, start_line: Number(row.start_line) || 0, end_line: Number(row.end_line) || 0, attrs: row.attrs || {} });
      }
    }
    nvBeatSpans = {};
    for (const [aid, span] of Object.entries(nv.beats || {})) {
      nvBeatSpans[aid] = { start_line: Number(span.start_line) || 0, end_line: Number(span.end_line) || 0 };
    }
    candidates = Array.isArray(nv.candidates) ? nv.candidates : [];
    nodeIssues = Array.isArray(nv.issues)
      ? nv.issues.map((i) => ({ code: String(i.code || ''), message: String(i.message || '') }))
      : [];
    if (!scenes.some((s) => s.sid === curScene)) {
      curScene = scenes.length ? scenes[0].sid : '';
    }
  }

  async function openNode(nodeId: string): Promise<void> {
    const nv = await getJSON<NodeViewPayload>(
      `/api/book/node?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(nodeId)}`,
    );
    if (destroyed) return;
    sceneSwitcher.cancel();
    const meta = (nv.meta || {}) as { id?: string; title?: string; status?: string; target_chars?: number };
    curNodeId = String(nv.node_id || meta.id || nodeId);
    curTitle = String(meta.title || '');
    curStatus = String(meta.status || 'drafting');
    baseSha = String(nv.sha256 || '');
    curChars = countCharsStrip(String(nv.text || ''));
    curTarget = Number(meta.target_chars || 0);
    dirty = false;
    conflictPending = false;
    expandPicked = [];
    tensionSpark = null;
    deriveStale = false;
    // 换章后场景复位：route.scene 仍在本章 → 保留；否则落第一场
    const wanted = route.scene;
    curScene = wanted && (nv.scenes || []).some((s) => (s as ScenePayloadRow).sid === wanted)
      ? wanted
      : '';
    absorbNodePayload(nv);
    // 换章：三页签数据面与审计全部失效（下次切到该页签时重取，04 §4.4 待刷新口径）
    delete facePending.codex;
    delete facePending.hooks;
    delete facePending.props;
    faces.codex.state = 'idle';
    faces.hooks.state = 'idle';
    faces.props.state = 'idle';
    faces.props.extractErr = '';
    faces.props.extracting = false;
    faces.props.locked = curStatus === 'locked';
    faces.codex.matrix = { on: false, state: 'idle', err: '' };
    matrixToken += 1;
    audit = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
    paintHead();
    paintTree();
    await remountEditor(String(nv.text || ''), curStatus === 'locked');
    paintStatus();
    await offerDraftRestore(baseSha);
    registerDirtySource();
    paintBeats();
    if ((route.tab || 'scene') === 'scene') void loadContext();
    else paintPanel();
    // B1-S2/S3：预载 codex（POV 设防下拉）与 hooks（左树超期伏笔过滤 + 新建伏笔防覆盖 h001）
    if (faces.codex.state === 'idle') void loadFace('codex');
    if (faces.hooks.state === 'idle') void loadFace('hooks');
    if (route.node !== curNodeId) onRoute({ node: curNodeId });
  }

  // ── 保存管线（串行；1,500ms 防抖；409 → 暂停 + 对话框） ──
  function scheduleSave(): void {
    if (conflictPending) return;
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      saveTimer = null;
      void saveNow();
    }, AUTO_SAVE_MS);
  }

  async function saveNow(): Promise<boolean> {
    if (!cm || !curNodeId || conflictPending) return false;
    if (saveTimer) {
      clearTimeout(saveTimer);
      saveTimer = null;
    }
    const text = cm.getValue();
    const run = saveChain.then(async () => {
      try {
        const res = await postJSON<{ sha256?: string; chars?: number }>(
          '/api/book/node/save',
          { confirm: true, slug, node_id: curNodeId, text, base_sha256: baseSha },
        );
        if (destroyed) return false;
        baseSha = String(res.sha256 || baseSha);
        curChars = Number(res.chars || curChars);
        dirty = false;
        paintStatus();
        paintTree();
        return true;
      } catch (err) {
        if (destroyed) return false;
        if (err instanceof ApiError && err.status === 409) {
          conflictPending = true;
          dirty = true;
          paintStatus();
          const disk = (err.payload && (err.payload.disk as Record<string, unknown>)) || {};
          await openConflictDialog({
            chars: typeof disk.chars === 'number' ? disk.chars : undefined,
            updated_at: typeof disk.updated_at === 'string' ? disk.updated_at : undefined,
          });
          return false;
        }
        paintStatus();
        msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}（正文未丢，可重试）`, 'err');
        return false;
      }
    });
    saveChain = run.catch(() => undefined);
    return run;
  }

  async function writeDraft(): Promise<void> {
    if (!cm || !curNodeId) return;
    try {
      await draftGuard.put({
        key: `book:${slug}:${curNodeId}`,
        kind: 'book',
        root: slug,
        path: curNodeId,
        content: cm.getValue(),
        cursor: null,
        baseHash: baseSha,
        baseLength: baseSha.length,
        updatedAt: Date.now(),
      });
    } catch {
      /* 草稿写失败不阻塞离开（IndexedDB 不可用等）；正文仍在 CM6 里 */
    }
  }

  function registerDirtySource(): void {
    if (unregisterDirty) unregisterDirty();
    unregisterDirty = draftGuard.register(`book:${slug}:${curNodeId}`, {
      category: 'book',
      label: `《${bookTitle()}》${curTitle || curNodeId}`,
      isDirty: () => dirty || conflictPending,
      flush: () => {
        void saveNow();
      },
    });
  }

  // ── 409 冲突对话框（04 §4.5 #6：默认焦点「留在这里」；没有覆盖磁盘版按钮） ──
  async function openConflictDialog(diskInfo?: { chars?: number; updated_at?: string }): Promise<void> {
    const diskChars = diskInfo && diskInfo.chars ? fmtInt(diskInfo.chars) : '—';
    const diskAt = diskInfo && diskInfo.updated_at ? diskInfo.updated_at : '刚刚';
    const backdrop = el('div', { className: 'bk-dlg-backdrop' });
    const dlg = el('div', {
      className: 'bk-dlg',
      role: 'dialog',
      'aria-modal': 'true',
      'aria-labelledby': 'bk-dlg-title',
    });
    dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, '这一章在别处被改过了'));
    dlg.appendChild(
      el(
        'p',
        {},
        '你打开之后，这个文件又被改了一次，可能是外部编辑器，也可能是另一扇窗口。你正在编辑的内容还在，但没有直接覆盖上去。',
      ),
    );
    const kv = el('dl', { className: 'bk-kv' });
    kv.appendChild(el('dt', {}, '磁盘上的'));
    kv.appendChild(el('dd', {}, `${diskAt} · ${diskChars} 字`));
    kv.appendChild(el('dt', {}, '你的版本'));
    kv.appendChild(
      el('dd', {}, (dirty ? '还没保存 · ' : '') + fmtInt(cm ? cm.getValue().length : curChars) + ' 字'),
    );
    dlg.appendChild(kv);
    const foot = el('div', { className: 'bk-dlg-foot' });
    const stay = el('button', { className: 'btn', type: 'button' }, '留在这里');
    const reload = el('button', { className: 'btn btn-primary', type: 'button' }, '把我的版本存成快照，再加载磁盘版');
    foot.appendChild(stay);
    foot.appendChild(reload);
    dlg.appendChild(foot);
    backdrop.appendChild(dlg);
    hosts.dialog.innerHTML = '';
    hosts.dialog.appendChild(backdrop);

    stay.addEventListener('click', () => {
      backdrop.remove();
      stay.focus(); // 焦点回到触发路径（对话框由保存流打开，无独立触发元素）
    });
    reload.addEventListener('click', () => {
      void (async () => {
        try {
          await postJSON('/api/book/snapshot/create', {
            confirm: true,
            slug,
            node_id: curNodeId,
          });
          const nv = await getJSON<NodeViewPayload>(
            `/api/book/node?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(curNodeId)}`,
          );
          baseSha = String(nv.sha256 || '');
          curChars = Number(nv.chars || 0);
          conflictPending = false;
          dirty = false;
          if (cm) cm.setValueExternal(String(nv.text || ''));
          paintStatus();
          backdrop.remove();
          msg('已存快照并加载磁盘版', 'ok');
        } catch (err) {
          msg(`快照恢复失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
        }
      })();
    });
    stay.focus();
  }

  // ── 树操作（渲染在 book_tree.ts；操作回调在此收口） ──
  function panelOpts(): BookPanelOpts {
    return {
      tab: route.tab || 'scene',
      locked: curStatus === 'locked',
      badge: faces.props.proposals.filter((p) => p.status === 'pending').length,
      deriveStale,
      onTab: (t) => {
        // 页签切换 = 本块状态 + hash 写回双更新
        route.tab = t;
        onRoute({ tab: t });
        paintPanel();
        if (t === 'scene') void loadContext();
        // 04 §4.4 ←→ 切换页签：paintPanel 重建了 tablist，焦点需落回新选中页签
        // （否则方向键后焦点丢失到 body；§十② 键盘可达性）
        const btn = qs<HTMLElement>(`.bk-tab[data-tab="${t}"]`, hosts.panel);
        if (btn) setTimeout(() => btn.focus(), 0);
      },
    };
  }

  // ── F2 右栏三页签数据面（04 §4.4；后端 = C4 已落地面） ──────────────────

  async function loadFace(tab: 'codex' | 'hooks' | 'props'): Promise<void> {
    const f = faces[tab];
    if (f.state === 'loading' && facePending[tab]) return facePending[tab];
    if (f.state !== 'idle' || !curNodeId) return;
    const reqNode = curNodeId;
    f.state = 'loading';
    f.err = '';
    if ((route.tab || 'scene') === tab) paintPanel();
    let task!: Promise<void>;
    task = (async () => {
      try {
        if (tab === 'codex') {
          const r = await getJSON<{ cards?: CodexCardView[] }>(
            `/api/book/codex?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (destroyed || curNodeId !== reqNode) return;
          const cf = faces.codex;
          cf.cards = Array.isArray(r.cards) ? r.cards : [];
          if (!cf.picked || !cf.cards.some((c) => c.id === cf.picked)) {
            cf.picked = cf.cards.length ? cf.cards[0].id : '';
          }
        } else if (tab === 'hooks') {
          const r = await getJSON<HooksFaceState['data']>(
            `/api/book/hooks?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (destroyed || curNodeId !== reqNode) return;
          faces.hooks.data = r;
        } else {
          const r = await getJSON<{ proposals?: ProposalView[] }>(
            `/api/book/patches?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (destroyed || curNodeId !== reqNode) return;
          faces.props.proposals = Array.isArray(r.proposals) ? r.proposals : [];
          faces.props.locked = curStatus === 'locked';
        }
        f.state = 'ok';
      } catch (err) {
        if (destroyed || curNodeId !== reqNode) return;
        f.state = 'err';
        f.err = err instanceof Error ? err.message : '未知错误';
      } finally {
        if (facePending[tab] === task) delete facePending[tab];
      }
      if (!destroyed && curNodeId === reqNode) {
        paintPanel();
        if (tab === 'hooks') paintTree();
      }
    })();
    facePending[tab] = task;
    return task;
  }

  /** 三页签数据面 → PanelFaceActions（回调全在此收口，块不碰浮层之外的东西）。 */
  function panelFaceActions(): PanelFaceActions {
    return {
      onCodexFilter: (t) => {
        faces.codex.filter = t;
        paintPanel();
      },
      onPickEntity: (id) => {
        faces.codex.picked = id;
        paintPanel();
      },
      onToggleMatrix: () => {
        if (faces.codex.matrix.on) {
          faces.codex.matrix.on = false;
          matrixToken += 1;
          paintPanel();
        } else {
          void loadMatrix();
        }
      },
      onEditEntity: (card) => {
        openEntityEditDialog(hosts.dialog, {
          card,
          onSave: (data) => {
            void saveEntity(data);
          },
          onDelete: () => {
            void deleteEntity(card);
          },
        });
      },
      onEditHook: (hook) => {
        openHookEditDialog(hosts.dialog, {
          hook,
          onSave: (data) => {
            void saveHook(data);
          },
        });
      },
      onExempt: (hook, alert) => {
        void exemptHook(hook, alert);
      },
      onAdopt: (ids) => { void adoptProposals(ids); },
      onDiscard: (ids) => { void discardProposals(ids); },
      onLocate: (p) => { locateProposal(p); },
      onOpenDrawer: () => { void openPatchDrawer(); },
      onFinalize: () => {
        openFinalizeFlow();
      },
      onRetryFace: (tab) => {
        faces[tab].state = 'idle';
        void loadFace(tab);
      },
    };
  }

  function auditActions() {
    return {
      onAudit: () => {
        void runPovAudit();
      },
      onAuditLlm: () => {
        void runPovAuditLlm();
      },
      onLocateLine: (line: number) => {
        if (cm) cm.jumpToLine(line);
      },
    };
  }

  /** 出场矩阵：逐章取别名命中数（本地读、零 LLM），当前章以场景围栏给精确三态。 */
  async function loadMatrix(): Promise<void> {
    const m = faces.codex.matrix;
    const token = ++matrixToken;
    m.on = true;
    m.state = 'loading';
    m.err = '';
    delete m.grid;
    paintPanel();
    if (faces.codex.state !== 'ok') {
      faces.codex.state = 'idle';
      await loadFace('codex');
      if (token !== matrixToken || destroyed) return;
    }
    try {
      const chapters = flatChapters().map((n) => ({ id: n.id, title: n.title || n.id }));
      const chars = faces.codex.cards.filter((c) => c.type === 'character');
      const mentionsByNode: Record<string, Record<string, number>> = {};
      const queue = chapters.slice();
      const worker = async (): Promise<void> => {
        for (;;) {
          const ch = queue.shift();
          if (!ch || token !== matrixToken) return;
          try {
            const r = await getJSON<{ cards?: CodexCardView[] }>(
              `/api/book/codex?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(ch.id)}`,
            );
            const hits: Record<string, number> = {};
            for (const c of r.cards || []) {
              const n = Number(c.mentions);
              if (n > 0) hits[c.id] = n;
            }
            mentionsByNode[ch.id] = hits;
          } catch {
            mentionsByNode[ch.id] = {};
          }
        }
      };
      await Promise.all([worker(), worker(), worker(), worker()]);
      if (token !== matrixToken || destroyed) return;
      m.grid = buildMatrix(chapters, chars, mentionsByNode, scenes, curNodeId);
      m.state = 'ok';
    } catch (err) {
      if (destroyed) return;
      m.state = 'err';
      m.err = err instanceof Error ? err.message : '未知错误';
    }
    if (!destroyed) paintPanel();
  }

  // ── POV 审计（零费用 GET + 计费 LLM 二遍；批注进 CM6 gutter） ───────────

  async function runPovAudit(): Promise<void> {
    if (!curNodeId || audit.running) return;
    audit.running = true;
    audit.err = '';
    paintStatus();
    paintPanel();
    try {
      const r = await getJSON<PovAuditPayload>(
        `/api/book/pov/audit?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(curNodeId)}`,
      );
      if (destroyed) return;
      audit.findings = Array.isArray(r.annotations) ? r.annotations : [];
      audit.scenes = Array.isArray(r.scenes) ? r.scenes : [];
      audit.coverage = Number(r.ledger_coverage && r.ledger_coverage.facts) || 0;
      audit.ran = true;
      audit.err = '';
    } catch (err) {
      if (destroyed) return;
      audit.err = err instanceof Error ? err.message : '未知错误';
      audit.ran = false;
      audit.findings = [];
    }
    audit.running = false;
    if (!destroyed) {
      applyAuditAnnotations();
      paintStatus();
      paintPanel();
    }
  }

  /** 审计发现 → setAnnotations（红波浪 + 行号 !，行夹取到当前文档）。 */
  function applyAuditAnnotations(): void {
    if (!cm) return;
    const total = cm.view.state.doc.lines;
    const list = auditToAnnotations(audit.findings, total);
    cm.setAnnotations(list as unknown as Parameters<Cm6ShellHandle['setAnnotations']>[0]);
  }

  async function runPovAuditLlm(): Promise<void> {
    if (!curNodeId || auditLlmJobId || !audit.ran) return;
    try {
      const r = await postJSON<{ job_id?: string }>('/api/book/pov/audit_llm', {
        confirm: true,
        slug,
        node_id: curNodeId,
      });
      auditLlmJobId = String(r.job_id || '');
      paintStatus();
      paintPanel();
      const job = await waitForJob(auditLlmJobId);
      auditLlmJobId = '';
      if (destroyed) return;
      if (job.status === 'failed') {
        msg(`模型二遍失败：${String(job.error || '未知原因')}（第一遍规则结果仍在）`, 'err');
      } else {
        const res = (job.result || {}) as {
          annotations?: PovAuditPayload['annotations'];
          dropped_unanchored?: number;
        };
        const kept = Array.isArray(res.annotations) ? res.annotations : [];
        const seen = new Set(audit.findings.map((f) => `${f.code}|${f.line}|${f.snippet}`));
        for (const f of kept) {
          const key = `${f.code}|${f.line}|${f.snippet}`;
          if (!seen.has(key)) {
            seen.add(key);
            audit.findings.push(f);
          }
        }
        const dropped = Number(res.dropped_unanchored) || 0;
        msg(
          `模型二遍完成：新增 ${kept.length} 条${dropped ? `，${dropped} 条锚不上原文被丢弃` : ''}（已合并进 gutter）`,
          'ok',
        );
      }
      applyAuditAnnotations();
      paintStatus();
      paintPanel();
    } catch (err) {
      auditLlmJobId = '';
      paintStatus();
      if (destroyed) return;
      if (err instanceof ApiError && err.status === 409) {
        msg('该书已有正在执行的 POV 审计任务，等它完成后再试', 'err');
      } else {
        msg(`模型二遍发起失败：${err instanceof Error ? err.message : '未知错误'}（将重新发起 1 次调用）`, 'err');
      }
    }
  }

  // ── 定稿（04 §4.5 #4 / §4.6 B）与重开（#5） ────────────────────────────

  function openFinalizeFlow(): void {
    if (!curNodeId || curStatus === 'locked') return;
    const rows = finalizeCheckRows(
      nodeIssues,
      sheet ? { beats: sheet.beats.map((b) => ({ id: b.id, title: b.title, status: b.status })) } : null,
      candidates.length,
      audit.ran ? { ran: true, findings: audit.findings, coverage: audit.coverage } : null,
      scenes.length,
    );
    const label = curTitle ? `${curTitle}` : curNodeId;
    openFinalizeDialog(hosts.dialog, {
      title: `定稿前检查 · ${label}`,
      rows,
      onConfirm: () => {
        void doFinalize();
      },
    });
  }

  async function doFinalize(): Promise<void> {
    if (!curNodeId) return;
    if (dirty) {
      const ok = await saveNow();
      if (!ok && dirty) {
        msg('先解决保存，再定稿（抽取读的是磁盘上的正文）', 'err');
        return;
      }
    }
    try {
      const r = await postJSON<{ job_id?: string; extract_error?: string }>('/api/book/finalize', {
        confirm: true,
        slug,
        node_id: curNodeId,
      });
      if (destroyed) return;
      curStatus = 'locked';
      faces.props.locked = true;
      faces.props.extractErr = '';
      faces.props.extracting = !!r.job_id && !r.extract_error;
      if (r.extract_error) {
        faces.props.extractErr = String(r.extract_error);
        msg(`定稿完成，但抽取入队失败：${r.extract_error}（正文已锁定，设定未更新）`, 'err');
      }
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      paintHead();
      paintStatus();
      await remountEditor(cm ? cm.getValue() : '', true);
      await refreshTree();
      paintPanel();
      if (r.job_id && !r.extract_error) {
        extractJobId = String(r.job_id);
        msg('已定稿并锁定；模型正在读这一章，结果只产提案', 'ok');
        const job = await waitForJob(extractJobId);
        extractJobId = '';
        faces.props.extracting = false;
        if (destroyed) return;
        if (job.status === 'failed') {
          faces.props.extractErr = String(job.error || '两次输出都未通过解析或校验（原始输出已留存）');
          msg(`抽取失败：正文已定稿，设定未更新（${faces.props.extractErr}）`, 'err');
        } else {
          const n = Number(((job.result || {}) as { proposals?: number }).proposals) || 0;
          msg(n ? `抽取完成：${n} 条待裁决提案` : '抽取完成：本章没有提出新提案', 'ok');
        }
        faces.codex.state = 'idle';
        faces.hooks.state = 'idle';
        faces.props.state = 'idle';
        paintPanel();
      }
    } catch (err) {
      if (destroyed) return;
      faces.props.extracting = false;
      paintPanel();
      msg(`定稿失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function openReopenFlow(): void {
    if (!curNodeId || curStatus !== 'locked') return;
    const label = curTitle ? `${curTitle}` : curNodeId;
    const title = `重开 ${label}？`;
    const show = (rows: ReturnType<typeof impactRows>, loading: boolean): void => {
      openReopenDialog(hosts.dialog, {
        title,
        rows,
        loading,
        onConfirm: () => {
          void doReopen();
        },
      });
    };
    show([], true);
    void (async () => {
      try {
        const imp = await getJSON<ReopenImpactPayload>(
          `/api/book/reopen/impact?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(curNodeId)}`,
        );
        if (destroyed) return;
        show(impactRows(imp), false);
      } catch (err) {
        if (destroyed) return;
        msg(`影响分析失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    })();
  }

  async function doReopen(): Promise<void> {
    if (!curNodeId) return;
    try {
      const r = await postJSON<{ stale_proposals?: string[] }>('/api/book/reopen', {
        confirm: true,
        slug,
        node_id: curNodeId,
      });
      if (destroyed) return;
      const stale = Array.isArray(r.stale_proposals) ? r.stale_proposals : [];
      curStatus = 'revising';
      deriveStale = true;
      faces.props.locked = false;
      faces.props.extracting = false;
      faces.props.extractErr = '';
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      audit = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
      paintHead();
      paintStatus();
      await remountEditor(cm ? cm.getValue() : '', false);
      await refreshTree();
      paintPanel();
      msg(stale.length ? `已重开：${stale.length} 条提案随正文改动标为作废` : '已重开这一章（重开前已自动存快照）', 'ok');
    } catch (err) {
      if (destroyed) return;
      msg(`重开失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  // ── 提案采纳 / 丢弃 / 原句定位（04 §4.4 提案行、§4.6 B） ────────────────

  async function adoptProposals(ids: string[]): Promise<AdoptOutcome> {
    if (!ids.length) return { adopted: [], stale: [] };
    try {
      const r = await postJSON<{ adopted?: string[]; stale?: string[]; skipped?: string[] }>(
        '/api/book/patch/adopt',
        { confirm: true, slug, ids },
      );
      const adopted = Array.isArray(r.adopted) ? r.adopted : [];
      const stale = Array.isArray(r.stale) ? r.stale : [];
      msg(
        stale.length
          ? `已采纳 ${adopted.length} 条；${stale.length} 条双陈旧检查未过，已作废（请重新抽取）`
          : `已采纳 ${adopted.length} 条（每条都已留快照）`,
        stale.length ? 'err' : 'ok',
      );
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      await loadFace('props');
      if (!destroyed) paintPanel();
      return { adopted, stale, proposals: faces.props.proposals as EnrichedProposalView[] };
    } catch (err) {
      if (destroyed) return { adopted: [], stale: [] };
      msg(`采纳失败：${err instanceof Error ? err.message : '未知错误'}（设定未改）`, 'err');
      throw err; // B1-S4：抽屉据此标红并保留勾选（不谎报成功）
    }
  }

  async function discardProposals(ids: string[]): Promise<void> {
    if (!ids.length) return;
    try {
      await postJSON('/api/book/patch/discard', { confirm: true, slug, ids });
      msg(`已丢弃 ${ids.length} 条提案（设定未动）`, 'ok');
      faces.props.state = 'idle';
      paintPanel();
    } catch (err) {
      if (destroyed) return;
      msg(`丢弃失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      throw err;
    }
  }

  /** 提案原句「定位」：在当前正文里找原句并跳行；找不到（正文已改）如实提示。 */
  function locateProposal(p: ProposalView): void {
    if (!cm) return;
    const quote = p.source && p.source.quote ? p.source.quote : '';
    const line = findQuoteLine(docText(), quote);
    if (line === null) {
      msg('这条提案的原句已不在当前正文里（正文改过）；该条已不可采纳', 'err');
      return;
    }
    cm.jumpToLine(line);
  }

  /** B1-S4 三栏对照裁决抽屉：点亮才 import（独立 chunk）；采纳/丢弃回走 adoptProposals /
   *  discardProposals（confirm:true + 内联消息条），跳行只手动触发。按钮只在 props 数据面
   *  state==='ok' 时渲染，此处提案快照必然已就绪。 */
  async function openPatchDrawer(): Promise<void> {
    try {
      const mod = await import('./book_patch_drawer');
      if (!destroyed) mod.openPatchReviewDrawer({
        dialogHost: hosts.dialog, docText: docText(), proposals: faces.props.proposals,
        onAdopt: adoptProposals, onDiscard: discardProposals, onJumpLine: (l) => cm?.jumpToLine(l),
      });
    } catch (err) {
      msg(`裁决抽屉装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  // ── 伏笔豁免 / 编辑（hooks/save） ───────────────────────────────────────

  function hookSaveBody(hook: HookView, extra?: Record<string, unknown>): Record<string, unknown> {
    const body: Record<string, unknown> = {
      id: hook.id,
      title: hook.title,
      summary: hook.summary || '',
      priority: Number(hook.priority) || 2,
      status: hook.status,
      trigger: hook.trigger || '',
      implications: hook.implications || '',
      linked_entities: hook.linked_entities || [],
      plot: hook.plot || '',
      exempt: hook.exempt || [],
    };
    if (hook.planted) body.planted = hook.planted;
    if (hook.target_chapter_index !== null && hook.target_chapter_index !== undefined) {
      body.target_chapter_index = hook.target_chapter_index;
    }
    // 不传 events：服务端保留既有事件列表（hooks_service.save_hook 语义）
    return extra ? { ...body, ...extra } : body;
  }

  async function saveHook(data: Record<string, unknown>): Promise<void> {
    try {
      await postJSON('/api/book/hooks/save', { confirm: true, slug, hook: data });
      msg('已保存伏笔记录', 'ok');
      faces.hooks.state = 'idle';
      paintPanel();
    } catch (err) {
      if (destroyed) return;
      msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function exemptHook(hook: HookView, alert: HookAlertView): Promise<void> {
    const key = exemptKey(hook.id, alert.code);
    if ((hook.exempt || []).some((e) => e && e.key === key)) return;
    const body = hookSaveBody(hook, { exempt: [...(hook.exempt || []), { key, reason: '这是故意的' }] });
    try {
      await postJSON('/api/book/hooks/save', { confirm: true, slug, hook: body });
      msg('已豁免：这条不会再提醒（改文案、过章节都不复活）', 'ok');
      faces.hooks.state = 'idle';
      paintPanel();
    } catch (err) {
      if (destroyed) return;
      msg(`豁免失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  // ── 实体卡增改删（codex/save、codex/delete） ────────────────────────────

  async function saveEntity(data: Record<string, unknown>): Promise<void> {
    try {
      const revision = Number((data as { revision?: number }).revision) || 0;
      await postJSON('/api/book/codex/save', {
        confirm: true,
        slug,
        card: data,
        ...(revision > 0 ? { base_revision: revision } : {}),
      });
      msg('已保存实体卡', 'ok');
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      paintPanel();
    } catch (err) {
      if (destroyed) return;
      if (err instanceof ApiError && err.status === 409) {
        msg('这张卡在别处被改过（revision 过期）；已重新载入，请再改一次', 'err');
        faces.codex.state = 'idle';
        paintPanel();
      } else {
        msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    }
  }

  async function deleteEntity(card: CodexCardView): Promise<void> {
    try {
      await postJSON('/api/book/codex/delete', {
        confirm: true,
        slug,
        id: card.id,
        base_revision: Number(card.revision) || 0,
      });
      msg(`已删除「${card.name || card.id}」（删除前已留快照）`, 'ok');
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      paintPanel();
    } catch (err) {
      if (destroyed) return;
      msg(`删除失败：${err instanceof Error ? err.message : '未知错误'}（被引用或 revision 过期时会拒绝）`, 'err');
    }
  }

  /** B1-S3：超期伏笔的「埋设章」节点 id 集（hooks 的 planted_chapter_display 是 1 基章序）。 */
  function overdueNodeIdSet(): Set<string> {
    const chapters = flatChapters();
    const out = new Set<string>();
    for (const h of faces.hooks.data?.hooks || []) {
      const idx = Number(h.planted_chapter_display);
      const ch = Number.isFinite(idx) && idx >= 1 ? chapters[idx - 1] : undefined;
      if (h.derived === 'overdue' && ch) out.add(ch.id);
    }
    return out;
  }

  function paintTree(): void {
    if (!book) return;
    const treeOpts: BookTreeOpts = {
      bookTitle: bookTitle(),
      totalChars: Number((book.stats && book.stats.total_chars) || 0),
      totalTarget: Number((book.book && book.book.targets && book.book.targets.total_chars) || 0),
      nodes: treeNodesWithChars(),
      currentNodeId: curNodeId,
      onOpen: (id) => {
        void openChapter(id);
      },
      onMenuAction: (act, id) => {
        void treeAction(act, id);
      },
      onRename: (id, title) => {
        void renameNode(id, title);
      },
      // B1-S3：超期伏笔节点集（hooks 派生态 overdue 的埋设章）+ 双出口（编译走壳里的按钮）
      overdueNodeIds: overdueNodeIdSet(),
      deriveStale,
      onOpenCompile: () => {
        qs<HTMLButtonElement>('#bk-compile-btn', hosts.head)?.click();
      },
      onOpenDerive: () => {
        panelOpts().onTab('derive');
      },
    };
    paintBookTree(hosts.tree, treeOpts);
  }

  async function openChapter(id: string): Promise<void> {
    if (id === curNodeId) return;
    if (dirty) {
      const ok = await saveNow();
      if (!ok && dirty) {
        msg('这一章还有未保存的修改，先解决保存再换章', 'err');
        return;
      }
    }
    await openNode(id);
  }

  async function refreshTree(): Promise<void> {
    try {
      await loadBook();
      paintTree();
      paintHead();
    } catch (err) {
      msg(`树刷新失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function announceUndo(): void {
    const top = undoStack[undoStack.length - 1];
    if (!top) return;
    msg(top.doneLabel, 'ok', {
      label: '撤销',
      run: () => {
        void (async () => {
          const op = undoStack.pop();
          if (!op) return;
          try {
            await op.inverse();
            await loadBook();
            paintTree();
            announceUndo();
          } catch (err) {
            msg(`撤销失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
          }
        })();
      },
    });
  }

  function pushUndo(doneLabel: string, inverse: () => Promise<unknown>): void {
    undoStack.push({ doneLabel, inverse });
    if (undoStack.length > 20) undoStack.shift();
    announceUndo();
  }

  type TreeAct = 'up' | 'down' | 'new-after' | 'snapshot';

  async function treeAction(act: TreeAct, id: string): Promise<void> {
    const found = findNode(id);
    if (!found) return;
    const { node, parent } = found;
    try {
      if (act === 'up' || act === 'down') {
        if (!parent) return;
        const kids = parent.children || [];
        const idx = kids.findIndex((k) => k.id === id);
        const to = act === 'up' ? idx - 1 : idx + 1;
        if (to < 0 || to >= kids.length) return;
        await postJSON('/api/book/node/move', {
          confirm: true,
          slug,
          node_id: id,
          parent_id: parent.id,
          index: to,
        });
        await loadBook();
        paintTree();
        pushUndo(
          `已${act === 'up' ? '上移' : '下移'}「${node.title}」`,
          () =>
            postJSON('/api/book/node/move', {
              confirm: true,
              slug,
              node_id: id,
              parent_id: parent.id,
              index: idx,
            }),
        );
      } else if (act === 'new-after') {
        const kids = parent ? parent.children || [] : (book && book.tree) || [];
        const idx = kids.findIndex((k) => k.id === id);
        const res = await postJSON<{ node_id?: string; node?: { id?: string } }>('/api/book/node/create', {
          confirm: true,
          slug,
          parent_id: parent ? parent.id : '',
          kind: 'chapter',
          index: idx >= 0 ? idx + 1 : kids.length,
          title: '未命名章',
        });
        await loadBook();
        paintTree();
        const nid = res.node_id || (res.node && res.node.id) || '';
        if (nid) {
          pushUndo(`已新建一章（${nid}）`, () =>
            postJSON('/api/book/node/delete', { confirm: true, slug, node_id: nid }),
          );
          await openChapter(nid);
        }
      } else if (act === 'snapshot') {
        await postJSON('/api/book/snapshot/create', { confirm: true, slug, node_id: id });
        msg(`已为「${node.title}」存快照`, 'ok');
      }
      // rename 不走菜单：树行内就地输入（book_tree.ts 的 onRename）
    } catch (err) {
      msg(`操作失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function renameNode(id: string, title: string): Promise<void> {
    try {
      await postJSON('/api/book/node/update', { confirm: true, slug, node_id: id, patch: { title } });
      await loadBook();
      if (id === curNodeId) curTitle = title;
      paintTree();
      paintHead();
    } catch (err) {
      msg(`重命名失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function createFirstChapter(): Promise<void> {
    const nodes = (book && book.tree) || [];
    const vol = nodes.find((n) => n.kind === 'volume');
    try {
      const res = await postJSON<{ node_id?: string; node?: { id?: string } }>('/api/book/node/create', {
        confirm: true,
        slug,
        parent_id: vol ? vol.id : '',
        kind: 'chapter',
        title: '第一章',
      });
      await loadBook();
      paintTree();
      const nid = res.node_id || (res.node && res.node.id) || '';
      if (nid) await openChapter(nid);
    } catch (err) {
      msg(`新建章失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  // ── F1：场景条 / 节拍步进条 / 节拍工作区 / 上下文预览（04 §4.3 中栏、§4.4 scene 页签） ──

  function docText(): string {
    return cm ? cm.getValue() : '';
  }

  /** 当前场的节拍（锚落在本场围栏内的拍；本章无围栏 → 全部拍）。 */
  function sceneBeatsFor(): BeatView[] {
    if (!sheet) return [];
    const scene = scenes.find((s) => s.sid === curScene) || null;
    if (!scene) return scenes.length ? [] : sheet.beats;
    return sheet.beats.filter((b) => {
      const span = nvBeatSpans[b.id];
      if (!span) return false;
      const anchor0 = span.start_line - 1; // 锚行（0 基）
      return anchor0 >= scene.start_line - 1 && anchor0 <= scene.end_line - 1;
    });
  }

  function paintBeats(): void {
    if (!stripEl || !beatsBarEl || !beatWorkEl) return;
    const lockedNow = curStatus === 'locked';
    const text = docText();
    paintSceneStrip(
      stripEl,
      scenes,
      curScene,
      (scene) => sceneBodyChars(text, scene),
      (sid) => {
        pickScene(sid);
      },
    );
    paintBeatBar(
      beatsBarEl,
      {
        sheet,
        issues: sheetIssues,
        beatsCandidates,
        sceneBeats: sceneBeatsFor(),
        busyExpand: !!expandJobId,
        busyBeats: !!beatsJobId,
        locked: lockedNow,
        hasScenes: scenes.length > 0,
        expandMaxChars: expandMaxFromBook(book && book.book),
        expandPicked,
        tensionSpark,
      },
      {
        onGenerateBeats: () => {
          void generateBeats();
        },
        onBeatJump: (bid) => {
          jumpToBeat(bid);
        },
        onOpenTemplatePicker: () => { void openTemplatePickerDialog(); },
        onTogglePick: (bid) => {
          expandPicked = toggleExpandPick(expandPicked, bid);
          paintBeats();
        },
        onExpandPicked: () => { void startExpandPicked(); },
      },
    );
    paintBeatWork(
      beatWorkEl,
      {
        sheet,
        sceneBeats: sceneBeatsFor(),
        candidates,
        expandBid,
        busyExpand: !!expandJobId,
        locked: lockedNow,
        hasScenes: scenes.length > 0,
      },
      {
        onExpand: (bid) => {
          void startExpand(bid);
        },
        onCancelExpand: () => {
          void cancelExpand();
        },
        onAdopt: (cand) => {
          void adoptCandidate(cand);
        },
        onDiscard: (cand) => {
          void discardCandidate(cand);
        },
      },
    );
  }

  /** GET /api/book/beats → 节拍表 + issues + 候选表清单（轻量，不动正文）。 */
  async function reloadBeats(): Promise<void> {
    if (!curNodeId) return;
    try {
      const res = await getJSON<{
        sheet: BeatSheetView | null;
        issues: BeatIssueRow[];
        candidates: string[];
      }>(`/api/book/beats?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(curNodeId)}`);
      sheet = res.sheet || null;
      sheetIssues = Array.isArray(res.issues) ? res.issues : [];
      beatsCandidates = Array.isArray(res.candidates) ? res.candidates : [];
    } catch (err) {
      sheet = null;
      sheetIssues = [];
      beatsCandidates = [];
      msg(`节拍表读取失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
    paintBeats();
  }

  /**
   * 轻量节点刷新：只换场景/锚/候选（GET /api/book/node 的 candidates 是未裁决
   * 候选的正典读面——刷新后候选卡由此复原，04 §4.3 第 5 步）；不动编辑器。
   */
  async function reloadNodeExtras(): Promise<void> {
    if (!curNodeId || destroyed) return;
    try {
      const nv = await getJSON<NodeViewPayload>(
        `/api/book/node?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(curNodeId)}`,
      );
      if (destroyed) return;
      absorbNodePayload(nv);
    } catch {
      /* 增益读面：失败保留现有状态 */
    }
    await reloadBeats();
    paintStatus();
  }

  function jumpToBeat(bid: string): void {
    if (!cm) return;
    let line0 = findAnchorLine(docText(), bid);
    if (line0 === null && nvBeatSpans[bid]) line0 = nvBeatSpans[bid].start_line - 1;
    if (line0 === null || line0 < 0) {
      msg(`节拍 ${bid} 还没有在正文里放锚（<!-- ms:beat ${bid} -->）`, 'err');
      return;
    }
    cm.jumpToLine(line0 + 1);
    const beat = sheet?.beats.find((b) => b.id === bid);
    if (beat && beat.binding !== 'bound') {
      const card = qs(`.bk-ghost[data-bid="${bid}"]`, beatWorkEl || undefined);
      if (card) {
        card.scrollIntoView({ block: 'nearest' });
        const btn = qs<HTMLButtonElement>('button', card);
        if (btn) btn.focus();
      }
    }
  }

  function pickScene(sid: string): void {
    curScene = sid;
    onRoute({ scene: sid || undefined });
    const scene = scenes.find((s) => s.sid === sid);
    if (scene && cm) cm.jumpToLine(scene.start_line);
    paintBeats();
    if ((route.tab || 'scene') === 'scene') void loadContext();
  }

  /** B1-S2 一键设防：围栏回写 `pov=<charId>`（applyExternalChange 不进撤销栈）→ 立即落盘 → 重取上下文刷新设防盾。 */
  async function quickSetPov(scene: SceneSpanView, charId: string): Promise<void> {
    if (!cm || !charId) return;
    const doc = cm.view.state.doc;
    if (scene.start_line < 1 || scene.start_line > doc.lines) return;
    const line = doc.line(scene.start_line);
    const attrs = { ...parseFenceLine(line.text).attrs, pov: charId };
    applyExternalChange(cm.view, { from: line.from, to: line.to, insert: fenceLineWithPov(scene.sid, line.text, charId) }, { addToHistory: false });
    scene.attrs = attrs;
    dirty = true;
    paintStatus();
    paintBeats();
    const ok = await saveNow();
    if (destroyed || !ok) return;
    if ((route.tab || 'scene') === 'scene') await loadContext();
  }

  /** B1-S2「+ 新建伏笔」：先确保 hooks 已载入再算 nextHookId（绝不覆盖已有 h001）→ hooks/save。 */
  async function quickAddHook(): Promise<void> {
    if (faces.hooks.state !== 'ok' && curNodeId) {
      if (faces.hooks.state === 'err') faces.hooks.state = 'idle';
      await loadFace('hooks');
    }
    if (destroyed) return;
    if (faces.hooks.state !== 'ok') {
      msg('伏笔列表尚未载入，为避免覆盖已有编号请稍后重试', 'err');
      return;
    }
    const existing = (faces.hooks.data?.hooks || []).map((h) => h.id);
    openHookEditDialog(hosts.dialog, {
      hook: { id: nextHookId(existing), title: '', priority: 2, status: 'open', derived: 'planted' },
      onSave: (data) => { void saveHook(data); },
    });
  }

  /**
   * 右栏页签绘制：renderBookPanel 出骨架与两态；scene 用 F1 数据面 + F2 审计卡，
   * codex/hooks/props 用 F2 数据面（正文 §4.4）。数据面自身按需装载（state=idle）。
   */
  function paintPanel(): void {
    renderBookPanel(hosts.panel, panelOpts());
    const tab = (route.tab || 'scene') as string;
    const body = qs('[role="tabpanel"]', hosts.panel);
    if (!body) return;
    if (tab === 'scene') {
      if (faces.codex.state === 'idle' && curNodeId) void loadFace('codex');
      if (faces.hooks.state === 'idle' && curNodeId) void loadFace('hooks');
      // 既有 9 层明细收进折叠区，顶层改渲染「本场焦点」（业务在 book_surfacing.ts / B1-S2）
      const legacy = el('div', { className: 'bk-surf-legacy' });
      renderScenePanelBody(
        legacy,
        { scenes, currentSid: curScene, ctx, ctxState, ctxError },
        {
          onEditScene: (scene) => editScene(scene),
          onRefreshContext: () => { void loadContext(); },
          onShowFullPrompt: () => openFullPromptDialog(hosts.dialog, contextPreviewText(ctx ? ctx.layers : {})),
        },
      );
      renderAuditCard(legacy, audit, auditActions());
      renderSurfacingPanel(body, {
        scene: scenes.find((s) => s.sid === curScene) || null,
        surfacing: surfacingFromContext(ctx),
        characters: faces.codex.cards.filter((c) => c.type === 'character').map((c) => ({ id: c.id, name: c.name || c.id })),
        legacyDetailsNode: legacy,
        onQuickSetPov: (s, id) => { void quickSetPov(s, id); },
        onOpenHooks: () => panelOpts().onTab('hooks'),
        onQuickAddHook: () => { void quickAddHook(); },
        onOpenCodex: (entityId) => { faces.codex.picked = entityId; panelOpts().onTab('codex'); },
      });
      return;
    }
    if (tab === 'codex' || tab === 'hooks' || tab === 'props') {
      renderPanelData(body, tab, faces, panelFaceActions());
      if (faces[tab].state === 'idle') void loadFace(tab);
    }
    if (tab === 'derive') {
      // F3：衍生块只在此刻装载（04 §2.3 装载序）；未装载时留着 renderBookPanel 的
      // 骨架/空态，装载完成后由块接管 body（04 §2.4 块不碰壳 DOM 的接缝）。
      void ensureDerivePanel(body);
    }
    paintDeriveBadge();
  }

  /** F3：衍生块懒加载 + 挂载/换宿主（04 §2.3：只装载一次；04 §七：装载骨架 →
   *  未定稿空态 / 分镜表·审片·音色表）。装载失败不拖垮本体（先例 pmPart）。 */
  async function ensureDerivePanel(body: HTMLElement): Promise<void> {
    if (!slug) return;
    if (deriveHandle) {
      deriveHandle.attach(body);
      deriveHandle.setContext(curNodeId, curStatus === 'locked');
      await deriveHandle.refresh();
      return;
    }
    if (deriveLoading) return;
    deriveLoading = true;
    try {
      const mod = await loadDeriveModule();
      if (destroyed) return;
      deriveHandle = await mod.mountBookDerive({
        host: body,
        dialog: hosts.dialog,
        slug,
        nodeId: curNodeId,
        locked: curStatus === 'locked',
        msg: (text, kind, action) => {
          msg(text, kind, action);
        },
      });
      deriveBadge = 0;
      // 装载期间若又发生过 paintPanel（body 已被 renderBookPanel 重建），把块重绑到
      // 当前 tabpanel 并重绘，避免块画在被丢弃的旧宿主里。
      if ((route.tab || 'scene') === 'derive') {
        const now = qs<HTMLElement>('[role="tabpanel"]', hosts.panel);
        if (now && now !== body) {
          deriveHandle.attach(now);
          await deriveHandle.refresh();
        }
      }
    } catch (err) {
      if (destroyed) return;
      deriveErr = err instanceof Error ? err.message : '未知错误';
      const row = el('p', { className: 'bk-panel-note' }, `衍生块装载失败：${deriveErr}`);
      const retry = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
      retry.addEventListener('click', () => {
        deriveErr = '';
        deriveHandle = null;
        paintPanel();
      });
      row.appendChild(retry);
      body.appendChild(row);
    } finally {
      deriveLoading = false;
    }
  }

  /** F3：衍生页签角标 = 待审关键帧数（未装载时用 keyframe_ready 事件累计）。 */
  function paintDeriveBadge(): void {
    const tabBtn = qs('[data-tab="derive"]', hosts.panel);
    if (!tabBtn) return;
    const n = deriveHandle ? deriveHandle.pendingFrames() : deriveBadge;
    let badge = qs('.bk-tab-n', tabBtn);
    if (n > 0) {
      if (!badge) {
        badge = el('span', { className: 'bk-tab-n' }, '');
        tabBtn.appendChild(badge);
      }
      badge.textContent = String(n > 99 ? 99 : n);
    } else if (badge) {
      badge.remove();
    }
  }

  async function loadContext(): Promise<void> {
    if (!curNodeId) return;
    const seq = ++ctxSeq;
    ctxState = 'loading';
    ctxError = '';
    paintPanel();
    try {
      const q = new URLSearchParams({ slug, node: curNodeId });
      if (curScene) q.set('scene', curScene);
      const res = await getJSON<ContextView>(`/api/book/context?${q.toString()}`);
      if (seq !== ctxSeq || destroyed) return; // 过时响应（已切场/换章）直接丢弃
      ctx = res;
      ctxState = 'ok';
    } catch (err) {
      if (seq !== ctxSeq || destroyed) return;
      ctxState = 'err';
      ctxError = err instanceof Error ? err.message : '未知错误';
    }
    if (!destroyed) paintPanel();
  }

  function editScene(scene: SceneSpanView): void {
    openSceneEditDialog(hosts.dialog, {
      scene,
      onConfirm: (sid, attrs) => {
        if (!cm) return;
        const doc = cm.view.state.doc;
        if (scene.start_line < 1 || scene.start_line > doc.lines) return;
        const line = doc.line(scene.start_line);
        // 围栏行是元数据不是作者正文：走 applyExternalChange（不进撤销栈），随后照常自动保存
        applyExternalChange(
          cm.view,
          { from: line.from, to: line.to, insert: serializeFenceLine(sid, attrs) },
          { addToHistory: false },
        );
        scene.attrs = attrs;
        dirty = true;
        paintStatus();
        scheduleSave();
        paintBeats();
        if ((route.tab || 'scene') === 'scene') paintPanel();
      },
    });
  }

  /** AI 起节拍（1 次调用；有表时结果进候选区，不覆盖作者手写的表）。 */
  async function generateBeats(): Promise<void> {
    if (!curNodeId || beatsJobId || expandJobId || curStatus === 'locked') return;
    try {
      const res = await postJSON<{ job_id?: string }>('/api/book/beats/generate', {
        confirm: true,
        slug,
        node_id: curNodeId,
      });
      beatsJobId = String(res.job_id || '');
      paintBeats();
      const job = await waitForJob(beatsJobId);
      beatsJobId = '';
      if (destroyed) return;
      if (job.status === 'failed') {
        msg(`起节拍失败：${String(job.error || '两次输出都未通过解析或校验（原始输出已留存）')}`, 'err');
      } else {
        const r = (job.result || {}) as { beats?: number; candidate?: boolean };
        const n = Number(r.beats) || 0;
        msg(
          r.candidate
            ? `新节拍表（${n} 拍）已存入候选区，未覆盖现有表`
            : `已生成节拍表（${n} 拍）。待写拍在节拍条里，点「扩写这一拍」开始`,
          'ok',
        );
      }
      await reloadNodeExtras();
    } catch (err) {
      beatsJobId = '';
      paintBeats();
      if (destroyed) return;
      if (err instanceof ApiError && err.status === 409) {
        msg('该章已有正在执行的起节拍任务，等它完成后再试', 'err');
      } else {
        msg(`起节拍发起失败：${err instanceof Error ? err.message : '未知错误'}（可重试，将重新发起 1 次调用）`, 'err');
      }
    }
  }

  /** 按拍扩写（1 次调用 → job fiction_expand；同章单 job，409 语义）。 */
  async function startExpand(bid: string): Promise<void> {
    await runExpand([bid]);
  }

  /** B1-S3 多拍扩写：闸门在 paintBeatBar 已本地拦截（超限按钮 disabled），这里按同一口径
   *  复核一次，确保超限时零 POST（后端 400 仍是兜底）。 */
  async function startExpandPicked(): Promise<void> {
    if (!sheet) return;
    const gate = expandGate(sheet.beats, expandPicked, expandMaxFromBook(book && book.book));
    if (!gate.picked || gate.over) return;
    await runExpand([...expandPicked]);
  }

  /** B1-S3 懒加载拆书配方选择器（只在点击时 import('. /book_template_picker')，独立 chunk）。 */
  async function openTemplatePickerDialog(): Promise<void> {
    try {
      if (!templatePicker) templatePicker = await import('./book_template_picker');
      await templatePicker.openTemplatePickerDialog({
        dialogHost: hosts.dialog,
        hasExistingBeats: !!(sheet && sheet.beats.length),
        onApply: async (tplSheet, curve) => {
          await postJSON('/api/book/beats/save', { slug, node_id: curNodeId, sheet: tplSheet });
          tensionSpark = templatePicker?.renderTensionSparkline(curve) ?? null;
          expandPicked = [];
          await reloadBeats();
          msg('已灌入拆书配方节拍表（正文未改动）', 'ok');
        },
        onMsg: (text, kind) => msg(text, kind === 'ok' ? 'ok' : 'err'),
      });
    } catch (err) {
      msg(`配方选择器装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function runExpand(bids: string[]): Promise<void> {
    if (!curNodeId || !bids.length || expandJobId || beatsJobId || curStatus === 'locked') return;
    if (dirty) {
      const ok = await saveNow();
      if (!ok && dirty) {
        msg('先解决保存，再扩写（候选落位校验需要最新正文）', 'err');
        return;
      }
    }
    try {
      const res = await postJSON<{ job_id?: string }>('/api/book/expand', {
        confirm: true,
        slug,
        node_id: curNodeId,
        bids,
      });
      expandBid = bids.length === 1 ? bids[0] : bids.join(',');
      expandJobId = String(res.job_id || '');
      paintBeats();
      const job = await waitForJob(expandJobId);
      expandJobId = '';
      expandBid = '';
      if (destroyed) return;
      if (job.status === 'failed') {
        msg(`扩写失败：${String(job.error || '未知原因')}（可重试，将重新发起 1 次调用）`, 'err');
      } else {
        const r = (job.result || {}) as { note?: string; landed?: unknown[] };
        if (r.note) msg(String(r.note));
        else if (Array.isArray(r.landed) && r.landed.length) msg('扩写完成，候选稿已就绪，请对照后采纳', 'ok');
        else msg('扩写完成，但没有候选稿落盘（该拍可能因正文变化被跳过）', 'err');
      }
      await reloadNodeExtras();
    } catch (err) {
      expandJobId = '';
      expandBid = '';
      paintBeats();
      if (destroyed) return;
      if (err instanceof ApiError && err.status === 409) {
        msg('该章已有正在执行的扩写任务（同章一次一个），等它完成后再试', 'err');
      } else {
        msg(`扩写发起失败：${err instanceof Error ? err.message : '未知错误'}（可重试，将重新发起 1 次调用）`, 'err');
      }
    }
  }

  /** 取消 = 丢弃式：调用不中断、费用如实入账（文案逐字写明，04 §4.3 第 2 步）。 */
  async function cancelExpand(): Promise<void> {
    if (!expandJobId) return;
    try {
      await postJSON('/api/jobs/cancel', { job_id: expandJobId });
      msg('已请求取消：已发起的调用仍会计费，未开始的扩写会放弃');
    } catch (err) {
      msg(`取消失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  /** 丢弃候选稿（服务端动作：文件移入 discarded/，刷新不复活；正文与节拍表不动）。 */
  async function discardCandidate(cand: CandidateView): Promise<void> {
    try {
      await postJSON('/api/book/expand/discard', {
        confirm: true,
        slug,
        node_id: curNodeId,
        name: cand.name,
      });
      msg(`已丢弃 ${cand.bid} 的候选稿（正文与节拍表未动）`, 'ok');
      await reloadNodeExtras();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        msg('这份候选稿已经不存在（可能已被裁决）', 'err');
        await reloadNodeExtras();
        return;
      }
      msg(`丢弃失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  /** 对照采纳：宽对话框 → POST node/apply → applyExternalChange（不进撤销栈）。 */
  function adoptCandidate(cand: CandidateView): void {
    if (!cm || !curNodeId) return;
    void (async () => {
      if (dirty) {
        const ok = await saveNow();
        if (!ok && dirty) {
          msg('先解决保存，再采纳候选稿', 'err');
          return;
        }
      }
      const text = docText();
      const anchor = findAnchorLine(text, cand.bid);
      // 插入位 = 锚点行的**下一行**（01 §4.3：候选只插到节拍锚之后；findAnchorLine 返回锚
      // 行自身下标，直接用它会把候选插到锚之前 → 该拍仍为空、binding 不转 bound）
      const at = anchor === null ? insertLineAfterAnchor(nvBeatSpans, cand.bid) : anchor + 1;
      if (at === null || at < 0 || at > text.split('\n').length) {
        msg(
          `节拍 ${cand.bid} 还没有锚点行，无法定位插入位置；先在正文里放 <!-- ms:beat ${cand.bid} -->`,
          'err',
        );
        return;
      }
      openAdoptDialog(hosts.dialog, {
        bid: cand.bid,
        leftText: contextTail(text, at),
        candText: cand.text.trim(),
        report: contractReport(cand.checks),
        checks: cand.checks,
        onConfirm: () => {
          void doAdopt(cand, at);
        },
      });
    })();
  }

  async function doAdopt(cand: CandidateView, at: number): Promise<void> {
    const hunk = buildInsertHunk(cand.text, at);
    try {
      const res = await postJSON<{ sha256?: string }>('/api/book/node/apply', {
        confirm: true,
        slug,
        node_id: curNodeId,
        base_sha256: baseSha,
        hunks: [hunk],
      });
      // 采纳经 applyExternalChange 写入（不进 CM6 撤销栈，04 §4.3 第 4 步；⌘Z 一次
      // 撤销的是采纳前的用户编辑而不是这次采纳——走查 #11 的口径）
      if (cm) {
        const doc = cm.view.state.doc;
        const pos = at >= doc.lines ? doc.length : doc.line(Math.min(at + 1, doc.lines)).from;
        const insertText = hunk.new_lines.length ? `${hunk.new_lines.join('\n')}\n` : '';
        applyExternalChange(cm.view, { from: pos, to: pos, insert: insertText }, { addToHistory: false });
      }
      baseSha = String(res.sha256 || baseSha);
      dirty = false;
      paintStatus();
      // 收掉候选卡（契约 §3.29.2 注：采纳/拒绝后调 expand/discard）
      try {
        await postJSON('/api/book/expand/discard', { confirm: true, slug, node_id: curNodeId, name: cand.name });
      } catch (err) {
        msg(
          `候选卡收除失败：${err instanceof Error ? err.message : '未知错误'}；刷新后它会再出现，可再丢弃`,
          'err',
        );
      }
      await reloadNodeExtras();
      msg(`已采纳 ${cand.bid}（已自动存快照）`, 'ok');
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        msg('正文已被别处改过（base_sha256 过期），已重新载入；请重新对照后再采纳', 'err');
        await openNode(curNodeId);
        return;
      }
      msg(`采纳失败：${err instanceof Error ? err.message : '未知错误'}（候选稿保留，正文未动）`, 'err');
    }
  }


  // ── SSE（04 §五：块内统一注册、destroy 全部退订） ──
  unsubs.push(
    sseOn('book.node_changed', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== curNodeId) return;
      const sha = String(p.sha256 || '');
      if (sha && sha === baseSha) return;
      if (dirty || conflictPending) {
        conflictPending = true;
        paintStatus();
        void openConflictDialog();
      } else {
        void openNode(curNodeId);
      }
    }),
  );
  unsubs.push(
    sseOn('book.tree_changed', (p: Record<string, unknown>) => {
      if (p.slug !== slug) return;
      void refreshTree();
    }),
  );
  unsubs.push(
    sseOn('book.node_locked', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== curNodeId) return;
      curStatus = 'locked';
      faces.props.locked = true;
      faces.props.state = 'idle';
      paintHead();
      void remountEditor(cm ? cm.getValue() : '', true).then(() => {
        paintStatus();
        paintPanel();
      });
      void refreshTree();
    }),
  );
  unsubs.push(
    sseOn('book.node_reopened', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== curNodeId) return;
      curStatus = 'revising';
      deriveStale = true;
      faces.props.locked = false;
      faces.props.state = 'idle';
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      audit = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
      paintHead();
      void remountEditor(cm ? cm.getValue() : '', false).then(() => {
        paintStatus();
        paintPanel();
      });
      void refreshTree(); // 左树双出口 stale 徽标随 deriveStale 重绘
    }),
  );
  unsubs.push(
    // B1-S4 抽取完成 → props 角标重取（`fiction.extract_ready` 运行面不存在，信号 = job 终态）
    sseOn('job.*', (p: Record<string, unknown>) => {
      if (p.kind !== 'fiction_extract' || (p.status !== 'done' && p.status !== 'failed')) return;
      faces.props.state = 'idle';
      faces.props.extracting = false;
      paintPanel();
      void loadFace('props');
    }),
  );
  unsubs.push(
    // 候选先落盘再发事件（C3 Q4）：轻量刷新复原候选卡，不动编辑器
    sseOn('fiction.candidate_ready', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== curNodeId) return;
      void reloadNodeExtras();
    }),
  );
  unsubs.push(
    // 采纳一条提案（本块或 MCP 侧）→ 设定/伏笔/提案页签标记待刷新，切到即重取（04 §4.4）
    sseOn('fiction.patch_applied', (p: Record<string, unknown>) => {
      if (p.slug !== slug) return;
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      paintPanel();
    }),
  );
  unsubs.push(
    // 每镜关键帧落预览区（04 §五）：衍生块未装载时只累加页签角标（待审帧数）。
    sseOn('fiction.keyframe_ready', (p: Record<string, unknown>) => {
      if (p.slug !== slug) return;
      if (deriveHandle) deriveHandle.keyframeReady(p);
      else deriveBadge += 1;
      paintDeriveBadge();
    }),
  );
  unsubs.push(
    // 逐行/逐章合成完成（04 §4.6 D）：未装载时不打扰；已装载由块驱动进度条。
    sseOn('fiction.audiobook_progress', (p: Record<string, unknown>) => {
      if (p.slug !== slug) return;
      if (deriveHandle) deriveHandle.audiobookProgress(p);
    }),
  );

  // ── 编辑区静态骨架（场景条 / 节拍条 / 节拍工作区宿主 + 状态行） ──
  hosts.editor.innerHTML = '';
  const strip = el('div', { className: 'bk-scene-strip', hidden: true });
  const beatsBar = el('div', { className: 'bk-beats-bar', hidden: true });
  const beatWork = el('div', { className: 'bk-beat-work', hidden: true });
  const editorClip = el('div', { className: 'bk-editor-clip' });
  statusEl = el('div', { className: 'bk-editor-status' });
  hosts.editor.appendChild(strip);
  hosts.editor.appendChild(beatsBar);
  hosts.editor.appendChild(beatWork);
  hosts.editor.appendChild(editorClip);
  hosts.editor.appendChild(statusEl);
  hosts.dialog.innerHTML = '';
  stripEl = strip;
  beatsBarEl = beatsBar;
  beatWorkEl = beatWork;

  // F2 头部动作绑定（按钮静态在 ui.views/book.html；壳 book.js 不管这两颗）
  const finBtn = qs<HTMLButtonElement>('#bk-finalize-btn', hosts.head);
  if (finBtn) {
    finBtn.addEventListener('click', () => {
      openFinalizeFlow();
    });
  }
  const reopenBtn = qs<HTMLButtonElement>('#bk-reopen-btn', hosts.head);
  if (reopenBtn) {
    reopenBtn.addEventListener('click', () => {
      openReopenFlow();
    });
  }
  const plotBtn = qs<HTMLButtonElement>('#bk-plot-matrix', hosts.head);
  const onPlotMatrix = (): void => {
    void import('./book_plot_matrix').then((m) => m.openPlotMatrix({
      dialog: hosts.dialog, slug, returnFocus: plotBtn,
      onJumpNode: (id) => { void openNode(id); qs<HTMLElement>('#bk-editor')?.focus(); },
      load: async () => {
        if (destroyed) throw new Error('写作台已关闭');
        // 换章会再次进入写作台；后挂上的监听可能赶在 loadBook 之前被点到。
        if (!book) await loadBook();
        if (destroyed) throw new Error('写作台已关闭');
        if (faces.codex.state === 'err') faces.codex.state = 'idle';
        if (faces.hooks.state === 'err') faces.hooks.state = 'idle';
        if (faces.codex.state !== 'ok') await loadFace('codex');
        if (faces.hooks.state !== 'ok') await loadFace('hooks');
        if (destroyed) throw new Error('写作台已关闭');
        const chapters = flatChapters();
        const at = chapters.findIndex((n) => n.id === curNodeId);
        const warnings: string[] = [];
        if (chapters.length && faces.codex.state !== 'ok') warnings.push('人物与地点未载入，伏笔仍可用');
        if (chapters.length && faces.hooks.state !== 'ok') warnings.push('伏笔未载入，人物与地点仍可用');
        return {
          nodes: (book && book.tree) || [], cards: faces.codex.cards,
          hooks: (faces.hooks.data && faces.hooks.data.hooks) || [], scenes, currentNodeId: curNodeId,
          currentChapter: at >= 0 ? at + 1 : chapters.length, warnings,
        };
      },
    })).catch((err: unknown) => {
      if (!destroyed) msg(`情节矩阵装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    });
  };
  if (plotBtn) plotBtn.addEventListener('click', onPlotMatrix);

  // ── 进入：GET /api/book → 选章（route.node → stats.last_node_id → 第一章）→ GET /api/book/node ──
  await loadBook();
  paintTree();
  paintPanel();
  const chapters = flatChapters();
  let target = route.node || '';
  if (!target) {
    // 书稿总览无「最近编辑章」字段（书架 GET /api/books 才有 last_node_id）——缺省落第一章
    target = chapters.length ? chapters[0].id : '';
  }
  if (target && findNode(target)) {
    await openNode(target);
  } else {
    // 新书没有任何章：编辑区显示「新建第一章」引导（04 §2.2 / §七 状态矩阵）
    curNodeId = '';
    curTitle = '';
    dirty = false;
    conflictPending = false;
    paintHead();
    paintStatus();
    const guide = el('div', { className: 'bk-empty-editor' });
    guide.appendChild(el('p', {}, '这本书还没有任何一章。'));
    const mk = el('button', { className: 'btn btn-primary', type: 'button' }, '新建第一章');
    mk.addEventListener('click', () => {
      void createFirstChapter();
    });
    guide.appendChild(mk);
    editorClip.appendChild(guide);
  }

  // ── handle ──
  const handle: BookDeskHandle = {
    open: async (patch: Partial<BookRoute>) => {
      if (destroyed) return;
      if (patch.node && patch.node !== curNodeId) {
        await openChapter(patch.node);
        return;
      }
      if (patch.scene !== undefined) {
        if (patch.scene && patch.scene !== curScene) pickScene(patch.scene);
        return;
      }
      if (patch.tab) {
        route.tab = patch.tab;
        paintPanel();
        if (patch.tab === 'scene') void loadContext();
      }
    },
    refresh: async (scope) => {
      if (destroyed) return;
      if (scope === 'tree') await refreshTree();
      if (scope === 'node' && curNodeId) await openNode(curNodeId);
      if (scope === 'panel' || scope === 'derive') {
        if (scope === 'panel') {
          faces.codex.state = 'idle';
          faces.hooks.state = 'idle';
          faces.props.state = 'idle';
        }
        paintPanel();
        // 页签数据面：patch_applied 等事件后，场景页签的预览随账本变化重取
        if (scope === 'panel' && (route.tab || 'scene') === 'scene') void loadContext();
        // 衍生块已装载时，'derive' 作用域直接重取（章重开 → 标过期）
        if (scope === 'derive' && deriveHandle) void deriveHandle.refresh();
      }
    },
    isDirty: () => dirty || conflictPending,
    flushSave: async () => {
      if (conflictPending) {
        await writeDraft();
        return false;
      }
      if (!dirty) return true;
      const ok = await saveNow();
      if (!ok) await writeDraft();
      return ok;
    },
    destroy: () => {
      destroyed = true;
      plotBtn?.removeEventListener('click', onPlotMatrix);
      sceneSwitcher.cancel();
      if (saveTimer) clearTimeout(saveTimer);
      unsubs.splice(0).forEach((off) => off());
      if (unregisterDirty) unregisterDirty();
      if (deriveHandle) {
        deriveHandle.destroy();
        deriveHandle = null;
      }
      if (cm) {
        cm.destroy();
        cm = null;
      }
    },
  };
  return handle;
}
