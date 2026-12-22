/**
 * B2-S2 `#article` 同屏审改三栏工作台（正典=WaveB2 §3.5.2，≤380 行）。
 *
 * 100% Vite 懒加载块：`main.ts` 只经 `views_registry.loadColumnWorkbench()` 动态 import，
 * `dist/app.js` 零静态增量。**禁止编辑** article.html / article.js：一切 DOM 都在既有
 * 锚点上就地增强，原 `#detail-tabs [data-tab]` / `#wb-rbody [data-panel]` 100% 保留。
 *
 * ① `ArticleEditorAdapter`——CM6 / CM5 / textarea 三形态统一读写（§2.2 风险 2：任何写回
 *    都同步三侧）；② 右栏 4 组渐进披露聚焦条（审改/预览/引文/质检与导出）＋原 10-Tab 可折叠；
 * ③ 实时 Slop 仪表盘（防抖 1,200ms / 手动点击 → POST /api/article/slop-check，命中可跳行）；
 * ④ Per-Hunk 行内微调——脏态一律「写入编辑器」防 409，干净态才带 `base_sha256` 落盘。
 *
 * 纯函数正典在本文件（`frontend/src/views/__tests__/column_workbench.test.ts` 锁行为）。
 */
import { ApiError, postJSON, type RequestOptions } from '../core/api';
import { sha256Hex } from '../core/draft_guard';
import { studioStore } from '../core/store';
import { articleWorkbench } from './article_workbench';
import { mountColumnCitations } from './column_citations';
import { mountWorkbenchPanels } from './column_workbench_panels';
import './column_workbench.css';

// ── 编辑器适配器（CM6 / CM5 / textarea 三形态）────────────────────────

/** `window.__mdpubEditor.cm`（CodeMirror 5 实例）用到的方法子集。 */
export interface Cm5Handle {
  getValue(): string; setValue(text: string): void;
  replaceSelection(text: string, collapse?: string): void;
  setCursor(pos: { line: number; ch: number }): void;
  scrollIntoView(pos: { line: number; ch: number }, margin?: number): void;
  lastLine(): number;
}
export interface EditorWorld {
  textarea?: HTMLTextAreaElement | null;
  cm5?: Cm5Handle | null;
  cm6?: { getValue(): string; setValueExternal(t: string): void;
    insertAtCursor(t: string): void; jumpToLine(line1: number): void } | null;
  markDirty?: (text: string) => void;
  /** 无脏回灌 CM5（走 `editor.js::activate` 设 `edProg=true`，不触发 `edit-area` input）。 */
  resyncCm5?: () => void;
  /** 内部写回守卫：置 `S.internalWrite=true`，非标脏写回时保住 `state.saveSt`。 */
  withInternalWrite?: (fn: () => void, preserveSaveSt?: boolean) => void;
}

/** 取当前编辑器世界快照（每次重读——绝不缓存另一侧的旧句柄）。 */
export function readEditorWorld(w: Window | undefined = typeof window === 'undefined' ? undefined : window): EditorWorld {
  if (!w) return { textarea: null, cm5: null, cm6: null };
  const g = w as unknown as {
    __mdpubEditor?: { cm?: Cm5Handle | null; activate?: (ta?: HTMLTextAreaElement | null) => void };
    __mdpubArtApply?: { _session?: { internalWrite?: boolean } };
    state?: { saveSt?: string }; updateStatusbar?: () => void;
  };
  const textarea = (w.document.getElementById('edit-area') as HTMLTextAreaElement | null) ?? null;
  return {
    textarea, cm5: g.__mdpubEditor?.cm ?? null, cm6: articleWorkbench.getShell(),
    resyncCm5: g.__mdpubEditor?.activate && textarea ? () => { g.__mdpubEditor?.activate?.(textarea); } : undefined,
    withInternalWrite: (fn, preserveSaveSt = true) => {
      const sess = g.__mdpubArtApply?._session, prev = g.state?.saveSt;
      if (sess) sess.internalWrite = true;
      try { fn(); } finally {
        if (sess) sess.internalWrite = false;
        if (preserveSaveSt && g.state && prev !== undefined) { g.state.saveSt = prev; g.updateStatusbar?.(); }
      }
    },
    markDirty: () => { if (g.state) g.state.saveSt = 'dirty'; g.updateStatusbar?.(); },
  };
}

/**
 * 统一编辑器适配器：读优先 CM6（挂载时它是唯一正文源）→ CM5 → textarea；
 * 写回三侧全同步，避免任一侧读到旧快照（§2.2 风险 2）。
 */
export class ArticleEditorAdapter {
  constructor(private readonly world: EditorWorld) {}

  static live(): ArticleEditorAdapter {
    return new ArticleEditorAdapter(readEditorWorld());
  }

  getValue(): string {
    if (this.world.cm6) return this.world.cm6.getValue();
    if (this.world.cm5) return this.world.cm5.getValue();
    return this.world.textarea?.value ?? '';
  }

  /** 写回正文。`markDirty=false`（默认）=外部同步/落盘回灌；`true`=用户可见改动待 ⌘S。 */
  setValue(text: string, opts: { markDirty?: boolean } = {}): void {
    const body = String(text ?? '');
    const { cm6, cm5, textarea, resyncCm5, withInternalWrite } = this.world;
    const write = (): void => {
      cm6?.setValueExternal(body);
      if (textarea && textarea.value !== body) textarea.value = body;
      if (cm5 && cm5.getValue() !== body) {
        if (!opts.markDirty && resyncCm5 && textarea) resyncCm5();
        else cm5.setValue(body);
      }
    };
    if (withInternalWrite) withInternalWrite(write, !opts.markDirty);
    else write();
    if (opts.markDirty) this.world.markDirty?.(body);
  }

  insertAtCursor(token: string): boolean {
    const text = String(token ?? '');
    if (!text) return false;
    const { cm6, cm5, textarea } = this.world;
    if (cm6) {
      cm6.insertAtCursor(text);
      this.syncSnapshotsFromCm6();
      return true;
    }
    if (cm5) {
      cm5.replaceSelection(text, 'end');
      if (textarea) textarea.value = cm5.getValue();
      this.world.markDirty?.(cm5.getValue());
      return true;
    }
    if (!textarea) return false;
    const from = textarea.selectionStart ?? textarea.value.length;
    const to = textarea.selectionEnd ?? from;
    textarea.value = textarea.value.slice(0, from) + text + textarea.value.slice(to);
    textarea.selectionStart = textarea.selectionEnd = from + text.length;
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  }

  jumpToLine(line1Based: number): boolean {
    const line = Math.max(1, Math.floor(line1Based));
    const { cm6, cm5, textarea } = this.world;
    if (cm6) {
      cm6.jumpToLine(line);
      return true;
    }
    if (cm5) {
      const ln = Math.max(0, Math.min(line - 1, cm5.lastLine()));
      cm5.scrollIntoView({ line: ln, ch: 0 }, 90);
      cm5.setCursor({ line: ln, ch: 0 });
      return true;
    }
    if (!textarea) return false;
    const lineHeight = parseFloat(getComputedStyle(textarea).lineHeight) || 20;
    textarea.scrollTop = Math.max(0, (line - 2) * lineHeight);
    return true;
  }

  /** CM6 挂载期间把它的 doc 回灌给 classic 快照（CM6 是权威源）。 */
  private syncSnapshotsFromCm6(): void {
    const body = this.world.cm6?.getValue() ?? '';
    if (this.world.textarea) this.world.textarea.value = body;
    if (this.world.cm5 && this.world.cm5.getValue() !== body) this.world.cm5.setValue(body);
    this.world.markDirty?.(body);
  }
}

// ── Slop 仪表盘 ─────────────────────────────────────────────────────

export interface SlopHit { line: number; term: string; category: string; snippet?: string }
export interface SlopReport {
  score: number;
  grade: 'CLEAN' | 'MILD' | 'SLOP';
  threshold: number;
  hits: SlopHit[];
  banned: Array<{ line: number; word: string }>;
}
export const GRADE_CLASS: Record<string, string> = { CLEAN: 'pass', MILD: 'warn', SLOP: 'fail' };

/** `POST /api/article/slop-check` → 5 维得分 + 行级命中（零 LLM，正文可未保存）。 */
export async function requestSlopCheck(
  content: string, article: string, opts: RequestOptions = {},
): Promise<SlopReport> {
  const res = await postJSON<{
    score?: number; grade?: string; threshold?: number;
    hits?: SlopHit[]; banned_hits?: Array<{ line: number; word: string }>;
  }>('/api/article/slop-check', { confirm: true, article: article || undefined, content },
  { abortKey: 'article:slop-check', ...opts });
  const grade = String(res.grade ?? 'CLEAN');
  return {
    score: Number(res.score ?? 0),
    grade: (grade === 'MILD' || grade === 'SLOP' ? grade : 'CLEAN') as SlopReport['grade'],
    threshold: Number(res.threshold ?? 60),
    hits: Array.isArray(res.hits) ? res.hits.filter((h) => h && h.line > 0) : [],
    banned: Array.isArray(res.banned_hits) ? res.banned_hits.filter((b) => b && b.line > 0) : [],
  };
}

/** 命中行去重升序（违禁词行与 slop 命中行同列展示）。 */
export function hitLines(report: SlopReport | null): number[] {
  if (!report) return [];
  return Array.from(new Set([
    ...report.hits.map((h) => h.line), ...report.banned.map((b) => b.line),
  ])).sort((a, b) => a - b);
}

export const slopPillText = (r: SlopReport | null): string => (r ? `Slop ${r.score}` : 'Slop 检测');

// ── Per-Hunk 行内微调 ────────────────────────────────────────────────

/** 一屏的 Hunk 视图（与 `article-apply.js` 的 S.hunks 同形：0-based 半开区间）。 */
export interface HunkView {
  index: number;
  kind: 'replace' | 'insert' | 'delete';
  oldStart: number;
  oldEnd: number;
  newLines: string[];
  status: 'pending' | 'accepted' | 'rejected';
}
export interface HunkPatch { old_start: number; old_end: number; new_lines: string[] }

/** 脏缓冲判定（与 classic 状态机同源：`state.saveSt`）。 */
export const isDirtyBuffer = (saveSt: string | null | undefined): boolean =>
  saveSt === 'dirty' || saveSt === 'saving';

/** 行内微调后的新行（整块替换，不做 trim；末尾换行不产生空行）。 */
export function applyInlineEdit(hunk: HunkView, draftText: string): HunkView {
  const lines = String(draftText ?? '').replace(/\r\n/g, '\n').split('\n');
  if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
  return { ...hunk, newLines: lines, status: 'accepted' };
}

/** 已采纳 Hunk → apply 载荷（升序、互不重叠，同后端契约）。 */
export function acceptedPatchPayload(hunks: readonly HunkView[]): HunkPatch[] {
  const patches = hunks.filter((h) => h.status === 'accepted')
    .map((h) => ({ old_start: h.oldStart, old_end: h.oldEnd, new_lines: [...h.newLines] }))
    .sort((a, b) => a.old_start - b.old_start || a.old_end - b.old_end);
  for (let i = 1; i < patches.length; i += 1) {
    const prev = patches[i - 1], cur = patches[i];
    if (cur.old_start < prev.old_end) {
      throw new Error(`Hunk 重叠：[${prev.old_start}, ${prev.old_end}) 与 [${cur.old_start}, ${cur.old_end})`);
    }
  }
  return patches;
}

/** 单块顺序拼接（脏态「写入编辑器」出口：可 ⌘Z 整体撤销）。 */
export function mergeAcceptedHunks(baseText: string, hunks: readonly HunkView[]): string {
  const patches = acceptedPatchPayload(hunks);
  if (!patches.length) return baseText;
  const trailing = baseText.endsWith('\n');
  const lines = String(baseText ?? '').replace(/\r\n/g, '\n').split('\n');
  if (trailing) lines.pop();
  const out: string[] = [];
  let cursor = 0;
  for (const p of patches) {
    while (cursor < p.old_start && cursor < lines.length) out.push(lines[cursor++]);
    out.push(...p.new_lines);
    cursor = p.old_end;
  }
  while (cursor < lines.length) out.push(lines[cursor++]);
  return out.join('\n') + (trailing && out.length ? '\n' : '');
}

export type PerHunkRoute = 'editor' | 'disk' | 'recompute';

/**
 * 脏态 / 干净态分流（§2.2 风险 4）：脏缓冲 → 只写编辑器（可 ⌘Z，防 409）；
 * 行号来源已陈旧（stale）→ 拒绝盲写并引导重算（**永不静默覆写**）；
 * 干净态且有采纳 → 带 `base_sha256` 落盘（409 由调用方如实提示）。
 */
export function perHunkRoute(opts: { saveSt?: string | null; accepted: number; stale?: boolean; source?: string | null }): PerHunkRoute {
  if (opts.stale) return 'recompute';
  if (isDirtyBuffer(opts.saveSt) || opts.source === 'draft') return 'editor';
  return opts.accepted > 0 ? 'disk' : 'editor';
}

/** 落盘应用（干净态）：`base_sha256` 缺省时按当前正文现算；409 不吞；`draft` 禁落盘。 */
export interface ApplyHunksOptions {
  article: string; baseText?: string; baseSha?: string;
  hunks: readonly HunkView[]; source?: string; fetchImpl?: typeof fetch;
}
export async function applyHunksToDisk(opts: ApplyHunksOptions): Promise<{ applied: number; body?: string; bodySha?: string }> {
  if (opts.source === 'draft') throw new Error('本地草稿恢复仅支持写入编辑器，禁止直接落盘');
  const hunks = acceptedPatchPayload(opts.hunks);
  if (!hunks.length) throw new Error('请至少采纳 1 个改动块');
  const sha = opts.baseSha || (await sha256Hex(opts.baseText ?? ''));
  const res = await postJSON<{ applied?: number; body?: string; body_sha256?: string }>(
    '/api/article/apply',
    { confirm: true, article: opts.article, source: opts.source || 'annotated', scope: 'hunks', base_sha256: sha, hunks },
    { abortKey: `article:apply:${opts.article}`, fetchImpl: opts.fetchImpl },
  );
  return { applied: Number(res.applied ?? 0), body: res.body, bodySha: res.body_sha256 };
}

/** 落盘后推进会话与 workbench 基准（防第 2 次微调撞 409，并平移后续 hunk 行号）。 */
export function advanceDiskBaseline(
  sess: { baseText?: string; baseSha256?: string; hunks?: HunkView[] } | undefined,
  body: string, bodySha?: string, applied?: HunkView,
): void {
  if (sess) {
    sess.baseText = body;
    if (bodySha) sess.baseSha256 = bodySha;
    const delta = applied ? applied.newLines.length - (applied.oldEnd - applied.oldStart) : 0;
    if (applied && delta !== 0 && Array.isArray(sess.hunks)) {
      for (const h of sess.hunks) {
        if (h.index !== applied.index && h.oldStart >= applied.oldEnd) { h.oldStart += delta; h.oldEnd += delta; }
      }
    }
  }
  articleWorkbench.lastSyncedBody = body;
  const wb = articleWorkbench as unknown as { activeBaseSha?: string; activeBaseLength?: number };
  if (bodySha) { wb.activeBaseSha = bodySha; studioStore.setState({ articleBaseSha: bodySha }); }
  wb.activeBaseLength = body.length;
}

/** 「仅按此条改写」请求体（B2-S1 后端收 annotation_ids + overwrite，缺省不动旧行为）。 */
export function annotateOneBody(article: string, annotationId: string): Record<string, unknown> {
  return { confirm: true, article, annotation_ids: [annotationId], overwrite: true };
}

export { enrichEditorAiBody, installEditorAiContextBridge } from './column_workbench_panels';

// ── 右栏 4 组渐进披露聚焦条 ──────────────────────────────────────────

export type FocusGroup = 'editorial' | 'preview' | 'citations' | 'quality';
export interface FocusGroupSpec { id: FocusGroup; label: string; /** 落到的原 `data-tab`（必须已存在）。 */ tab: string }

/** 4 组胶囊 → 原 10-Tab 映射（引文组落 `edit`：左栏素材池在那里可见）。 */
export const FOCUS_GROUPS: readonly FocusGroupSpec[] = Object.freeze([
  { id: 'editorial', label: '💬 审改', tab: 'editorial' },
  { id: 'preview', label: '👁 预览', tab: 'preview' },
  { id: 'citations', label: '🔗 引文', tab: 'edit' },
  { id: 'quality', label: '⚙ 质检与导出', tab: 'actions' },
]);

/** 当前 tab → 聚焦组（无归属时 null，胶囊全不亮）。 */
export function groupForTab(tab: string): FocusGroup | null {
  const t = String(tab ?? '');
  if (t === 'editorial' || t === 'diff') return 'editorial';
  if (t === 'preview' || t === 'variants' || t === 'review') return 'preview';
  if (t === 'edit') return 'citations';
  if (t === 'checks' || t === 'actions' || t === 'versions' || t === 'multimodal') return 'quality';
  return null;
}

const classicState = (): { tab?: string; saveSt?: string; detailPath?: string } => {
  if (typeof window === 'undefined') return {};
  return (window as unknown as { state?: { tab?: string; saveSt?: string; detailPath?: string } }).state ?? {};
};

export const currentTab = (): string => String(classicState().tab ?? '');
export const currentSaveSt = (): string => String(classicState().saveSt ?? '');
export const currentArticlePath = (): string =>
  String(classicState().detailPath ?? studioStore.getState().articlePath ?? '');

/** 世代号守卫：切换文章即作废旧异步写回。 */
export const generationGuard = (gen: number): boolean => gen === studioStore.getState().articleGen;

export const apiStatus = (err: unknown): number => (err instanceof ApiError ? err.status : 0);


// ── 挂载（DOM 面在 column_workbench_panels.ts / column_citations.ts，本块只做编排）──

export interface WorkbenchMountHandle {
  refresh: () => Promise<void>;
  destroy: () => void;
}

/**
 * 挂载 `#article` 同屏审改工作台：聚焦条 + Slop 仪表盘 + Per-Hunk 微调（panels 块）
 * 与左栏引文池（citations 块）。**严格幂等**：`ms:view-enter` 在切 tab / 改 hash 时
 * 会反复触发，重复调用只刷新数据，绝不重复注入 DOM（模块级单例 + 元素存在性双保险）。
 */
let mountedWorkbench: WorkbenchMountHandle | null = null;

export function mountColumnWorkbench(): WorkbenchMountHandle {
  if (mountedWorkbench && document.getElementById('col-focus-bar')) {
    void mountedWorkbench.refresh();
    return mountedWorkbench;
  }
  // 冷启动直达 `#article` 时 `bootDist()` 早于 `ensureView('article')` 注入骨架：
  // 此时 `#wb-right` 尚未入树，绝不缓存空壳句柄，等待随后的 `ms:view-enter` 真实挂载。
  if (typeof document !== 'undefined' && !document.getElementById('wb-right')) {
    return { refresh: async () => undefined, destroy: () => undefined };
  }
  const handle = mountWorkbenchPanels();
  const citations = mountColumnCitations({
    getPath: currentArticlePath,
    getAdapter: () => ArticleEditorAdapter.live(),
    onPoolChange: (groups) => {
      const badge = document.querySelector<HTMLElement>('[data-col-badge="citations"]');
      if (!badge) return;
      const n = groups.filter((g) => g.count > 0).length;
      badge.hidden = n === 0;
      badge.textContent = String(n);
    },
  });
  void citations.refresh();
  const workbench: WorkbenchMountHandle = {
    refresh: async () => {
      await Promise.all([citations.refresh(), handle.refresh()]);
    },
    destroy: () => {
      mountedWorkbench = null;
      citations.destroy();
      handle.destroy();
    },
  };
  mountedWorkbench = workbench;
  return workbench;
}

export { toggleAllTabs } from './column_workbench_panels';
