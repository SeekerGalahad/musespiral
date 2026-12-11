/**
 * 拆书实验室 · #books 内「拆书」面板懒加载块（拆书设计 §2.1 完整闭环 / §7.1 M2）。
 *
 * 五段：① 来源（书源 / 本地书架）② 计划预览（N 章 / N 次调用 / 结构可靠性）
 * ③ 执行与进度（job 订阅）④ 结果预览（逐章节拍 + 张力曲线 + 钩子）
 * ⑤ 存为模板（改名 / 删不认同的拍）+ 模板列表。
 *
 * 不新建 Studio 视图（`#books` 内面板，`EXPECTED_VIEWS` 仍 14）；本块由壳层
 * `books.js` 经 `window.__msDist.loadDeconstructPanel` 懒加载，挂载到
 * `#bk-deconstruct`（与 multimodal_panel 同款挂载契约）。
 *
 * 后端（D1 已落地，契约 §3.32）：POST plan / run / template/save / discard +
 * GET /api/deconstruct。来源裁决（本波升级确认为 A）：本地拆解传 `book_id`
 * ——书先经 `/api/localbook/add` 入书架、再 `GET /api/localbook/list` 选书。
 * **不做浏览器文件上传、不造 root 内相对路径输入框**：拆解只读外部书、只写
 * `_deconstruct/`，对任何书目录零写入（设计 §1.2/§7.2 #9）。
 *
 * 计费闸：run 前必须在本面板明示「将发起 N 次调用」并走确认（askConfirm）。
 * 纯函数正典在本文件（frontend/tests/deconstruct_panel.test.ts 锁行为）。
 */

import { getJSON, isAbortError, postJSON, waitForJob, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { on as sseOn } from '../core/sse';
import { buildWorkflowHash, parseWorkflowHash } from '../core/workflow_context';
// 样式随块走（Vite cssCodeSplit → chunks/deconstruct_panel-<hash>.css，随面板懒加载）
import './deconstruct_panel.css';

// ── 后端返回形状（拆书 §3.2 / §5.1；只声明用到的字段） ──────────────

export interface PlanRow {
  index: number;
  title?: string;
  chars?: number;
}

export interface PlanResult {
  ok: boolean;
  run_id: string;
  structure: string; // chapters | fallback_chunks
  notes?: string;
  chapters: number;
  calls: number;
  chars_total: number;
  chapter_rows?: PlanRow[];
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
  status?: string; // done | failed | skipped
  structure?: { dialogue_ratio?: number; paragraph_count?: number; scene_count?: number };
  rhythm?: { tension?: number[]; tension_basis?: string };
  hooks?: Array<{ type?: string }>;
  beats?: BeatRow[];
}

export interface RunRow {
  run_id: string;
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

// ── 纯函数（vitest 锁行为） ────────────────────────────────────────

/** 模板名与后端同形态（`core/fiction` 的 `SLUG_RE`：`^[a-z0-9][a-z0-9_-]{0,63}$`）。 */
const TEMPLATE_NAME_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;

export function templateNameValid(name: string): boolean {
  return TEMPLATE_NAME_RE.test((name || '').trim());
}

/** 来源选择状态 → plan 请求载荷（二选一：bookengine 需 sourceUrl+bookUrl；local 需 bookId）。 */
export function buildPlanPayload(state: {
  sourceKind: 'bookengine' | 'local';
  sourceUrl?: string;
  bookUrl?: string;
  bookId?: string;
  maxChapters?: number;
}): Record<string, unknown> {
  const payload: Record<string, unknown> = { confirm: true, source: state.sourceKind };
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
  return payload;
}

/** 计划预览标题：将拆 N 章 / 预计 N 次调用。 */
export function planHeadline(plan: Pick<PlanResult, 'chapters' | 'calls'>): string {
  return `将拆 ${Number(plan.chapters) || 0} 章 · 预计 ${Number(plan.calls) || 0} 次 LLM 调用`;
}

/** 结构可靠性提示（§六）：fallback_chunks 如实标注「节拍边界不可靠」。 */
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

/** 九类节拍功能位的中文标签（与 `core/fiction/beats.py::PURPOSES` 同集合）。 */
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

/** 钩子四类中文（`core/fiction/deconstruct.py::HOOK_TYPES`）。 */
const HOOK_LABELS: Record<string, string> = {
  mystery: '悬念',
  threat: '威胁',
  promise: '承诺',
  other: '其他',
};

export function hookLabel(type: string): string {
  return HOOK_LABELS[type] || type || '其他';
}

/** 钩子分布一行（只统计 hooks 非空的类）。 */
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

/**
 * 张力曲线 → SVG polyline points（宽 w / 高 h，值域 0–1 归一）。
 * 纯函数：同一批张力值任意次调用逐字符相等（与后端确定性口径同纪律）。
 * 空数组返回空串（调用方据此不画 SVG）。
 */
export function tensionPoints(values: number[] | undefined, w: number, h: number): string {
  const vals = (values || []).map((v) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0));
  if (vals.length < 2 || w <= 0 || h <= 0) return '';
  const n = vals.length;
  return vals
    .map((v, i) => {
      const x = Math.round((i / (n - 1)) * w * 100) / 100;
      const y = Math.round((1 - v) * h * 100) / 100; // SVG y 轴向下，高分在上
      return `${x},${y}`;
    })
    .join(' ');
}

/** 删除不认同的拍：按 id 保留（id 缺省时按索引）。 */
export function keptBeats(beats: BeatRow[], dropped: Set<string>): BeatRow[] {
  const keep: BeatRow[] = [];
  beats.forEach((b, i) => {
    const key = String(b.id || `#${i}`);
    if (!dropped.has(key)) keep.push(b);
  });
  return keep;
}

/** 从全部 done 章的拍按章序拼接（模板缺省合并面；与后端 `_done_indexes` 同序）。 */
export function collectBeats(chapters: ChapterJson[]): BeatRow[] {
  const out: BeatRow[] = [];
  const done = (chapters || []).filter((c) => c.status === 'done');
  done.sort((a, b) => Number(a.index || 0) - Number(b.index || 0));
  for (const ch of done) for (const b of ch.beats || []) out.push(b);
  return out;
}

/** 默认模板名：来源标签 → slug 形态；非 ASCII（纯中文）回落 run 短段。 */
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

// ── 网络动作（显式 confirm；薄封装便于桩测） ─────────────────────────

export function planRequest(
  state: Parameters<typeof buildPlanPayload>[0],
  opts?: RequestOptions,
): Promise<PlanResult> {
  return postJSON<PlanResult>('/api/deconstruct/plan', buildPlanPayload(state), opts);
}

export function runRequest(runId: string, opts?: RequestOptions): Promise<{ ok: boolean; run_id: string; job_id: string }> {
  return postJSON('/api/deconstruct/run', { confirm: true, run_id: runId }, opts);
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

// ── 确认闸（复用壳层 askConfirm 弹层；缺省环境回落放行） ──────────────

function confirmGate(title: string, message: string, okText: string): Promise<boolean> {
  const w = window as unknown as {
    askConfirm?: (o: { title?: string; message?: string; confirmText?: string }) => Promise<boolean>;
  };
  if (typeof w.askConfirm === 'function') return w.askConfirm({ title, message, confirmText: okText });
  return Promise.resolve(true);
}

/** 面板挂载句柄（壳层缓存：只挂一次，refresh 重读模板列表）。 */
export interface DeconstructPanelHandle {
  refresh(): void;
  destroy(): void;
}

const SOURCE_KINDS: Array<{ id: 'bookengine' | 'local'; label: string }> = [
  { id: 'bookengine', label: '网络书源' },
  { id: 'local', label: '本地书架' },
];

/** 拆书面板预填参数（从 #books 详情或 #material 整书卡带入）。 */
export interface DeconstructPrefill {
  sourceKind?: 'bookengine' | 'local';
  sourceUrl?: string;
  bookUrl?: string;
  localBookId?: string;
  label?: string;
  autoPlan?: boolean;
}

export interface DeconstructMountOptions {
  prefill?: DeconstructPrefill;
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

/** 挂载五段面板到 `#books` 内的 `#bk-deconstruct`。宿主非空且为空容器时自绘。 */
export function mountDeconstructPanel(
  host: HTMLElement | null,
  opts?: DeconstructMountOptions,
): DeconstructPanelHandle {
  if (!host) return { refresh: () => {}, destroy: () => {} };

  const prefill = opts?.prefill ?? extractDeconstructPrefillFromHash();
  const initialKind: 'bookengine' | 'local' =
    prefill?.sourceKind ?? (prefill?.localBookId ? 'local' : 'bookengine');

  const state: {
    sourceKind: 'bookengine' | 'local';
    sourceUrl: string;
    bookUrl: string;
    bookId: string;
    plan: PlanResult | null;
    runId: string;
    detail: RunDetail | null;
    dropped: Set<string>;
  } = {
    sourceKind: initialKind,
    sourceUrl: prefill?.sourceUrl ?? '',
    bookUrl: prefill?.bookUrl ?? '',
    bookId: prefill?.localBookId ?? '',
    plan: null,
    runId: '',
    detail: null,
    dropped: new Set<string>(),
  };
  let pendingAutoPlan = Boolean(
    prefill &&
      prefill.autoPlan !== false &&
      ((initialKind === 'bookengine' && state.sourceUrl && state.bookUrl) ||
        (initialKind === 'local' && state.bookId)),
  );

  let phaseUnsub: (() => void) | null = null;
  let disposed = false;

  host.classList.add('bk-decon');
  host.innerHTML = `
    <div class="bk-decon-sec" id="dc-src-sec">
      <h3 class="bk-decon-h">① 来源</h3>
      <div class="bk-decon-tabs" id="dc-src-tabs" role="tablist"></div>
      <div id="dc-src-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-plan-sec" hidden>
      <h3 class="bk-decon-h">② 计划预览</h3>
      <div id="dc-plan-body"></div>
      <p class="bk-decon-note">先看计划再付费——确认后才发起调用。</p>
      <div class="action-row">
        <button class="btn btn-primary" id="dc-run-btn" type="button">确认并开始拆解</button>
        <button class="btn btn-ghost" id="dc-discard-plan" type="button">放弃计划</button>
      </div>
    </div>
    <div class="bk-decon-sec" id="dc-run-sec" hidden>
      <h3 class="bk-decon-h">③ 执行与进度</h3>
      <div id="dc-run-body"><p class="bk-decon-note">运行中…</p></div>
    </div>
    <div class="bk-decon-sec" id="dc-result-sec" hidden>
      <h3 class="bk-decon-h">④ 结果预览</h3>
      <div id="dc-result-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-save-sec" hidden>
      <h3 class="bk-decon-h">⑤ 存为模板</h3>
      <div id="dc-save-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-tpl-sec">
      <h3 class="bk-decon-h">已有模板</h3>
      <div id="dc-tpl-body"></div>
    </div>`;

  const q = <T extends Element = HTMLElement>(sel: string): T | null =>
    host.querySelector<T>(sel);
  const srcTabs = q('#dc-src-tabs');
  const srcBody = q('#dc-src-body');
  const planSec = q('#dc-plan-sec');
  const planBody = q('#dc-plan-body');
  const runSec = q('#dc-run-sec');
  const runBody = q('#dc-run-body');
  const resultSec = q('#dc-result-sec');
  const resultBody = q('#dc-result-body');
  const saveSec = q('#dc-save-sec');
  const saveBody = q('#dc-save-body');
  const tplBody = q('#dc-tpl-body');

  function renderSourceTabs(): void {
    if (!srcTabs) return;
    srcTabs.innerHTML = SOURCE_KINDS.map(
      (k) =>
        `<button class="tab${state.sourceKind === k.id ? ' is-active' : ''}" role="tab" ` +
        `aria-selected="${state.sourceKind === k.id}" data-dcsrc="${k.id}" type="button">${k.label}</button>`,
    ).join('');
  }

  function renderSourceBody(): void {
    if (!srcBody) return;
    if (state.sourceKind === 'bookengine') {
      srcBody.innerHTML = `
        <label class="bk-decon-field">源地址（sourceUrl）
          <input class="input" id="dc-source-url" placeholder="http(s)://…" value="${escHtml(state.sourceUrl)}" aria-label="源地址"></label>
        <label class="bk-decon-field">书籍地址（bookUrl）
          <input class="input" id="dc-book-url" placeholder="http(s)://…" value="${escHtml(state.bookUrl)}" aria-label="书籍地址"></label>
        <div class="action-row"><button class="btn btn-primary" id="dc-plan-btn" type="button">生成零费用计划</button></div>`;
      const su = q<HTMLInputElement>('#dc-source-url');
      const bu = q<HTMLInputElement>('#dc-book-url');
      su?.addEventListener('input', () => (state.sourceUrl = su.value));
      bu?.addEventListener('input', () => (state.bookUrl = bu.value));
    } else {
      srcBody.innerHTML = `<p class="bk-decon-note">读取书架…</p>`;
      void localBooksRequest()
        .then((list) => {
          if (disposed) return;
          const books = (list && list.books) || [];
          if (!books.length) {
            srcBody.innerHTML =
              '<div class="empty"><div class="empty-title">书架还没有书</div>' +
              '<div class="empty-text">先去「书籍」视图导入本地 TXT（/api/localbook/add），再回来拆。</div>' +
              '<div class="action-row empty-actions"><a class="btn" href="#books?tab=local">去导入本地书</a></div></div>';
            return;
          }
          srcBody.innerHTML =
            '<label class="bk-decon-field">选一本书' +
            '<select class="input" id="dc-book-sel" aria-label="选择本地书">' +
            books
              .map(
                (b) =>
                  `<option value="${escHtml(b.id)}">${escHtml(b.title || b.id)}` +
                  `（${b.structure === 'fixed' ? '未识别结构' : `${Number(b.chapters) || 0} 章`}）</option>`,
              )
              .join('') +
            '</select></label>' +
            '<div class="action-row"><button class="btn btn-primary" id="dc-plan-btn" type="button">生成零费用计划</button></div>';
          const sel = q<HTMLSelectElement>('#dc-book-sel');
          if (sel) {
            if (state.bookId && books.some((b) => b.id === state.bookId)) {
              sel.value = state.bookId;
            } else {
              state.bookId = sel.value;
            }
            sel.addEventListener('change', () => (state.bookId = sel.value));
          }
          q('#dc-plan-btn')?.addEventListener('click', makePlan);
          if (pendingAutoPlan && state.bookId) {
            pendingAutoPlan = false;
            makePlan();
          }
        })
        .catch((err) => {
          if (disposed) return;
          if (isAbortError(err)) return;
          srcBody.innerHTML = `<p class="bk-decon-err" role="alert">书架读取失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
        });
      return;
    }
    q('#dc-plan-btn')?.addEventListener('click', makePlan);
    if (pendingAutoPlan && state.sourceUrl && state.bookUrl) {
      pendingAutoPlan = false;
      makePlan();
    }
  }

  function showPlan(plan: PlanResult): void {
    state.plan = plan;
    state.runId = plan.run_id;
    if (!planBody || !planSec || !saveSec) return;
    planSec.hidden = false;
    runSec!.hidden = true;
    resultSec!.hidden = true;
    saveSec.hidden = true;
    const hint = structureHint(plan);
    planBody.innerHTML =
      `<p class="bk-decon-head">${escHtml(planHeadline(plan))}</p>` +
      `<p class="bk-decon-note">合计约 ${Number(plan.chars_total || 0).toLocaleString('zh-CN')} 字</p>` +
      `<p class="bk-decon-note${hint.ok ? '' : ' bk-decon-warn'}">${escHtml(hint.text)}</p>`;
    const runBtn = q<HTMLButtonElement>('#dc-run-btn');
    if (runBtn) runBtn.onclick = () => void doRun(plan);
    q('#dc-discard-plan')?.addEventListener('click', () => {
      void discardRequest(plan.run_id).catch(() => {}).finally(() => {
        state.plan = null;
        state.runId = '';
        planSec!.hidden = true;
      });
    });
  }

  function makePlan(): void {
    const btn = q<HTMLButtonElement>('#dc-plan-btn');
    if (btn) btn.disabled = true;
    planRequest({
      sourceKind: state.sourceKind,
      sourceUrl: state.sourceUrl,
      bookUrl: state.bookUrl,
      bookId: state.bookId,
    })
      .then((plan) => {
        if (disposed) return;
        showPlan(plan);
      })
      .catch((err) => {
        if (btn) btn.disabled = false;
        if (isAbortError(err)) return;
        showToast(err instanceof Error ? err.message : String(err), 'err');
      });
  }

  async function doRun(plan: PlanResult): Promise<void> {
    const ok = await confirmGate(
      '确认拆解并计费',
      `${planHeadline(plan)}\n模型逐章抽结构（每章一次，命中缓存零成本）。确认发起？`,
      '开始拆解',
    );
    if (!ok) return;
    if (!runSec || !runBody) return;
    runSec.hidden = false;
    resultSec!.hidden = true;
    saveSec!.hidden = true;
    runBody.innerHTML = '<div class="job-prog indet"><i></i></div><p class="bk-decon-note" id="dc-phase">已提交，等待执行…</p>';
    try {
      const started = await runRequest(plan.run_id);
      const phase = q('#dc-phase');
      phaseUnsub = sseOn<Record<string, unknown>>('job.phase', (data) => {
        if (String(data.job_id ?? '') !== started.job_id) return;
        const p = String(data.phase ?? '');
        if (phase && p) phase.textContent = p;
      });
      const job = await waitForJob(started.job_id);
      phaseUnsub?.();
      phaseUnsub = null;
      const status = String(job.status ?? '');
      if (status !== 'done') {
        const err = String(job.error ?? (job.result as Record<string, unknown> | undefined)?.notes ?? '拆解失败');
        runBody.innerHTML = `<p class="bk-decon-err" role="alert">${escHtml(err)}</p>`;
        return;
      }
      runBody.innerHTML = '<p class="bk-decon-note">拆解完成，载入结果…</p>';
      await loadResult(plan.run_id);
    } catch (err) {
      phaseUnsub?.();
      phaseUnsub = null;
      runBody.innerHTML = `<p class="bk-decon-err" role="alert">${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
    }
  }

  async function loadResult(runId: string): Promise<void> {
    const detail = await runDetailRequest(runId);
    if (disposed) return;
    state.detail = detail;
    if (!resultBody || !resultSec || !saveSec) return;
    resultSec.hidden = false;
    saveSec.hidden = false;
    renderResult(detail.chapters || []);
    renderSave(detail.chapters || [], runId);
    runSec!.hidden = true;
    void refreshTemplates();
  }

  function renderResult(chapters: ChapterJson[]): void {
    if (!resultBody) return;
    const done = (chapters || []).filter((c) => c.status === 'done');
    if (!done.length) {
      resultBody.innerHTML = '<p class="bk-decon-err">没有可预览的章节（全部 failed/skipped）。诊断件留在 _deconstruct/ 下。</p>';
      return;
    }
    resultBody.innerHTML = done
      .map((ch) => {
        const beats = (ch.beats || [])
          .map(
            (b) =>
              `<li class="bk-decon-beat"><span class="bk-decon-purp">${escHtml(purposeLabel(String(b.purpose || '')))}</span>` +
              `<span class="bk-decon-beat-sum">${escHtml(String(b.summary || b.title || ''))}</span>` +
              `<span class="bk-decon-beat-ch">${Number(b.target_chars) || 0} 字</span></li>`,
          )
          .join('');
        const tension = tensionPoints((ch.rhythm || {}).tension, 240, 40);
        const ratio = Number((ch.structure || {}).dialogue_ratio) || 0;
        return (
          `<article class="bk-decon-chapter">` +
          `<h4 class="bk-decon-ch-title">${Number(ch.index) || 0}. ${escHtml(String(ch.title || ''))}` +
          `<span class="bk-decon-ch-meta">${Number(ch.chars) || 0} 字 · 对话 ${(ratio * 100).toFixed(0)}%</span></h4>` +
          (tension
            ? `<svg class="bk-decon-spark" viewBox="0 0 240 40" preserveAspectRatio="none" role="img" aria-label="张力曲线">` +
              `<polyline points="${tension}" fill="none" stroke="currentColor" stroke-width="1.5"></polyline></svg>`
            : '') +
          (beats ? `<ol class="bk-decon-beats">${beats}</ol>` : '<p class="bk-decon-note">本章无节拍。</p>') +
          `<p class="bk-decon-note">钩子：${escHtml(hooksLine(ch.hooks))}</p>` +
          `</article>`
        );
      })
      .join('');
  }

  function renderSave(chapters: ChapterJson[], runId: string): void {
    if (!saveBody) return;
    const beats = collectBeats(chapters);
    if (!beats.length) {
      saveBody.innerHTML = '<p class="bk-decon-note">没有可存的节拍（先跑出 done 章节）。</p>';
      return;
    }
    const label = (state.detail?.run.source?.label as string) || '';
    const defaultName = defaultTemplateName(label, runId);
    saveBody.innerHTML =
      '<label class="bk-decon-field">模板名（小写字母/数字/连字符，只增不改）' +
      `<input class="input" id="dc-tpl-name" value="${escHtml(defaultName)}" aria-label="模板名"></label>` +
      '<p class="bk-decon-note">取消勾选即从模板里删掉这一拍。</p>' +
      '<ol class="bk-decon-beats bk-decon-pick">' +
      beats
        .map((b, i) => {
          const key = String(b.id || `#${i}`);
          return (
            `<li class="bk-decon-beat"><label><input type="checkbox" class="dc-keep" checked ` +
            `data-bkey="${escHtml(key)}"> ${escHtml(purposeLabel(String(b.purpose || '')))} · ` +
            `${escHtml(String(b.summary || b.title || ''))} · ${Number(b.target_chars) || 0} 字</label></li>`
          );
        })
        .join('') +
      '</ol><div class="action-row"><button class="btn btn-primary" id="dc-save-btn" type="button">存为模板</button></div>';
    saveBody.querySelectorAll<HTMLInputElement>('.dc-keep').forEach((cb) => {
      cb.addEventListener('change', () => {
        const key = cb.getAttribute('data-bkey') || '';
        if (cb.checked) state.dropped.delete(key);
        else state.dropped.add(key);
      });
    });
    q('#dc-save-btn')?.addEventListener('click', () => void doSave(beats, runId));
  }

  async function doSave(allBeats: BeatRow[], runId: string): Promise<void> {
    const nameInput = q<HTMLInputElement>('#dc-tpl-name');
    const name = (nameInput?.value || '').trim();
    if (!templateNameValid(name)) {
      showToast('模板名不合法（小写字母/数字/连字符开头，≤64）', 'err');
      return;
    }
    const beats = keptBeats(allBeats, state.dropped);
    if (!beats.length) {
      showToast('至少要保留一拍', 'err');
      return;
    }
    const btn = q<HTMLButtonElement>('#dc-save-btn');
    if (btn) btn.disabled = true;
    try {
      await saveTemplateRequest({ run_id: runId, name, beats });
      showToast(`模板已保存：${name}`, 'ok');
      state.dropped = new Set<string>();
      await refreshTemplates();
      if (saveBody) {
        const nextHash = buildWorkflowHash('book', { from: 'deconstruct', template: name });
        const cta = document.createElement('div');
        cta.className = 'action-row';
        cta.style.marginTop = '8px';
        cta.innerHTML = `<a class="btn btn-primary" href="${escHtml(nextHash)}">📖 用模板「${escHtml(name)}」写书稿 →</a>`;
        saveBody.appendChild(cta);
      }
    } catch (err) {
      if (!isAbortError(err)) showToast(err instanceof Error ? err.message : String(err), 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function refreshTemplates(): Promise<void> {
    if (!tplBody) return;
    try {
      const ov = await overviewRequest();
      if (disposed) return;
      const tpls = (ov && ov.templates) || [];
      tplBody.innerHTML = tpls.length
        ? '<ol class="bk-decon-tpls">' +
          tpls
            .map(
              (t) =>
                `<li><b>${escHtml(t.name)}</b> · ${Number(t.beats) || 0} 拍` +
                `${t.source?.label ? ` · 拆自 ${escHtml(t.source.label)}` : ''}</li>`,
            )
            .join('') +
          '</ol>'
        : '<p class="bk-decon-note">还没有模板。拆完一次后可在此「存为模板」。</p>';
    } catch (err) {
      if (!disposed && !isAbortError(err)) {
        tplBody.innerHTML = `<p class="bk-decon-err">模板列表读取失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      }
    }
  }

  // 事件：来源 tab 切换
  srcTabs?.addEventListener('click', (e) => {
    const t = (e.target as HTMLElement).closest('[data-dcsrc]');
    if (!t) return;
    const kind = t.getAttribute('data-dcsrc') as 'bookengine' | 'local';
    if (kind !== state.sourceKind) {
      state.sourceKind = kind;
      state.plan = null;
      if (planSec) planSec.hidden = true;
      renderSourceTabs();
      renderSourceBody();
    }
  });

  // 初始渲染
  renderSourceTabs();
  renderSourceBody();
  void refreshTemplates();

  return {
    refresh: () => void refreshTemplates(),
    destroy: () => {
      disposed = true;
      phaseUnsub?.();
      phaseUnsub = null;
      host.innerHTML = '';
    },
  };
}
