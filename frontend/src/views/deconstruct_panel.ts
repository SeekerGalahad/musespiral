/**
 * 拆书实验室 · #books 内「拆书」面板懒加载块（编排门面，Wave 3 ≤ 500L 治理）。
 *
 * 子模块分工：
 *   - `deconstruct_helpers.ts` 类型、纯函数与 API 封装（re-export 保持零破坏）
 *   - `deconstruct_render.ts`  各段静态骨架与 HTML 渲染器
 *   - `deconstruct_panel.ts`   `mountDeconstructPanel` 状态机与交互接线
 */

import { isAbortError } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { buildWorkflowHash } from '../core/workflow_context';
import {
  findActiveDeconstructJob,
  mountProgressPanel,
  type ProgressPanelHandle,
} from './deconstruct_progress';
import {
  bibleStatusLabel,
  collectBeats,
  confirmGate,
  discardRequest,
  extractDeconstructPrefillFromHash,
  keptBeats,
  localBooksRequest,
  overviewRequest,
  planBudgetWarning,
  planHeadline,
  planRequest,
  runDetailRequest,
  runRequest,
  saveTemplateRequest,
  storyBibleRunRequest,
  templateNameValid,
  type BeatRow,
  type DeconstructMode,
  type DeconstructMountOptions,
  type DeconstructPanelHandle,
  type PlanResult,
  type RunDetail,
} from './deconstruct_helpers';
import {
  DECON_MODES,
  DECON_PANEL_SHELL_HTML,
  SOURCE_KINDS,
  mountBibleSection,
  renderBookengineSourceHtml,
  renderLocalBooksSourceHtml,
  renderPlanHtml,
  renderRangeControlsHtml,
  renderResultHtml,
  renderSaveHtml,
  renderTemplatesHtml,
} from './deconstruct_render';
import './deconstruct_panel.css';

export * from './deconstruct_helpers';

/** 挂载三模式拆书工作台到 `#books` 内的 `#bk-deconstruct`。宿主非空且为空容器时自绘。 */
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
    mode: DeconstructMode;
    sourceUrl: string;
    bookUrl: string;
    bookId: string;
    maxChapters?: number;
    chapterStart?: number;
    chapterEnd?: number;
    pauseAfterResolve: boolean;
    incremental: boolean;
    plan: PlanResult | null;
    runId: string;
    detail: RunDetail | null;
    dropped: Set<string>;
  } = {
    sourceKind: initialKind,
    mode: prefill?.mode ?? 'classic',
    sourceUrl: prefill?.sourceUrl ?? '',
    bookUrl: prefill?.bookUrl ?? '',
    bookId: prefill?.localBookId ?? '',
    pauseAfterResolve: true,
    incremental: true,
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

  let progressHandle: ProgressPanelHandle | null = null;
  let disposed = false;

  host.classList.add('bk-decon');
  host.innerHTML = DECON_PANEL_SHELL_HTML;

  const q = <T extends Element = HTMLElement>(sel: string): T | null =>
    host.querySelector<T>(sel);
  const modeTabs = q('#dc-mode-tabs');
  const modeHint = q('#dc-mode-hint');
  const srcTabs = q('#dc-src-tabs');
  const srcBody = q('#dc-src-body');
  const rangeBody = q('#dc-range-body');
  const planSec = q('#dc-plan-sec');
  const planBody = q('#dc-plan-body');
  const runSec = q('#dc-run-sec');
  const runBody = q('#dc-run-body');
  const resultSec = q('#dc-result-sec');
  const resultBody = q('#dc-result-body');
  const saveSec = q('#dc-save-sec');
  const saveBody = q('#dc-save-body');
  const tplBody = q('#dc-tpl-body');

  function renderModeTabs(): void {
    if (modeTabs) {
      modeTabs.innerHTML = DECON_MODES.map(
        (m) =>
          `<button class="tab${state.mode === m.id ? ' is-active' : ''}" role="tab" ` +
          `aria-selected="${state.mode === m.id}" data-dcmode="${m.id}" type="button">${m.label}</button>`,
      ).join('');
    }
    if (modeHint) {
      modeHint.textContent = DECON_MODES.find((m) => m.id === state.mode)?.hint ?? '';
    }
    renderRangeControls();
  }

  function renderRangeControls(): void {
    if (!rangeBody) return;
    const parsePos = (v: string): number | undefined => {
      const n = Number(v.trim());
      return Number.isInteger(n) && n > 0 ? n : undefined;
    };
    rangeBody.innerHTML = renderRangeControlsHtml(state);
    q<HTMLInputElement>('#dc-max-ch')?.addEventListener('input', (e) => { state.maxChapters = parsePos((e.target as HTMLInputElement).value); });
    q<HTMLInputElement>('#dc-ch-start')?.addEventListener('input', (e) => { state.chapterStart = parsePos((e.target as HTMLInputElement).value); });
    q<HTMLInputElement>('#dc-ch-end')?.addEventListener('input', (e) => { state.chapterEnd = parsePos((e.target as HTMLInputElement).value); });
    q<HTMLInputElement>('#dc-pause-resolve')?.addEventListener('change', (e) => { state.pauseAfterResolve = (e.target as HTMLInputElement).checked; });
    q<HTMLInputElement>('#dc-incremental')?.addEventListener('change', (e) => { state.incremental = (e.target as HTMLInputElement).checked; });
  }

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
      srcBody.innerHTML = renderBookengineSourceHtml(state.sourceUrl, state.bookUrl);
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
          srcBody.innerHTML = renderLocalBooksSourceHtml(books);
          if (!books.length) return;
          const sel = q<HTMLSelectElement>('#dc-book-sel');
          if (sel) {
            if (state.bookId && books.some((b) => b.id === state.bookId)) sel.value = state.bookId;
            else state.bookId = sel.value;
            sel.addEventListener('change', () => (state.bookId = sel.value));
          }
          q('#dc-plan-btn')?.addEventListener('click', makePlan);
          if (pendingAutoPlan && state.bookId) {
            pendingAutoPlan = false;
            makePlan();
          }
        })
        .catch((err) => {
          if (disposed || isAbortError(err)) return;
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

  function openBibleByHash(bookHash: string): void {
    const bibleStage = q('#dc-bible-stage') || q('#dc-bible-body');
    if (!bibleStage || !bookHash) return;
    const input = q<HTMLInputElement>('#dc-bible-hash');
    if (input) input.value = bookHash;
    const sel = q<HTMLSelectElement>('#dc-bible-list');
    if (sel && Array.from(sel.options).some((o) => o.value === bookHash)) sel.value = bookHash;
    void import('./story_bible_view')
      .then((m) => m.mountStoryBibleView(bibleStage, { bookHash }))
      .catch((err: unknown) => showToast(err instanceof Error ? err.message : String(err), 'err'));
  }

  function showPlan(plan: PlanResult): void {
    state.plan = plan;
    state.runId = plan.run_id || '';
    if (!planBody || !planSec || !saveSec) return;
    planSec.hidden = false;
    runSec!.hidden = true;
    resultSec!.hidden = true;
    saveSec.hidden = true;
    planBody.innerHTML = renderPlanHtml(plan);
    const runBtn = q<HTMLButtonElement>('#dc-run-btn');
    if (runBtn) runBtn.onclick = () => void doRun(plan);
    const discardBtn = q<HTMLButtonElement>('#dc-discard-plan');
    if (discardBtn) {
      discardBtn.hidden = (plan.mode || state.mode) === 'story_bible' || !plan.run_id;
      discardBtn.onclick = () => {
        if (!plan.run_id) {
          state.plan = null;
          planSec!.hidden = true;
          return;
        }
        void discardRequest(plan.run_id).catch(() => {}).finally(() => {
          state.plan = null;
          state.runId = '';
          planSec!.hidden = true;
        });
      };
    }
  }

  function makePlan(): void {
    const btn = q<HTMLButtonElement>('#dc-plan-btn');
    if (btn) btn.disabled = true;
    planRequest({
      sourceKind: state.sourceKind,
      mode: state.mode,
      sourceUrl: state.sourceUrl,
      bookUrl: state.bookUrl,
      bookId: state.bookId,
      maxChapters: state.mode === 'classic' ? state.maxChapters : undefined,
      chapterStart: state.mode !== 'classic' ? state.chapterStart : undefined,
      chapterEnd: state.mode !== 'classic' ? state.chapterEnd : undefined,
      pauseAfterResolve: state.mode === 'story_bible' ? state.pauseAfterResolve : undefined,
      incremental: state.mode === 'story_bible' ? state.incremental : undefined,
    })
      .then((plan) => {
        if (disposed) return;
        if (btn) btn.disabled = false;
        showPlan(plan);
      })
      .catch((err) => {
        if (btn) btn.disabled = false;
        if (isAbortError(err)) return;
        showToast(err instanceof Error ? err.message : String(err), 'err');
      });
  }

  function attachProgress(
    jobId: string,
    mode: string,
    runId: string,
    bookHashHint: string,
    initialProgress?: Record<string, unknown>,
  ): void {
    if (!runSec || !runBody) return;
    runSec.hidden = false;
    progressHandle?.destroy();
    progressHandle = mountProgressPanel(runBody, {
      jobId,
      mode,
      bookHash: bookHashHint,
      initialProgress: initialProgress as Record<string, never> | undefined,
      onCancel: () => confirmGate('取消拆书任务', '确认取消当前拆书任务？（已完成章节/账本缓存会保留）', '确认取消'),
      onSettled: (job) => {
        if (disposed) return;
        progressHandle = null;
        const status = String(job.status ?? '');
        if (status !== 'done') {
          const msg = status === 'cancelled'
            ? '任务已取消（已完成章账本缓存已保留，可随时续跑）'
            : String(job.error ?? (job.result as Record<string, unknown> | undefined)?.notes ?? '拆解失败');
          runBody.innerHTML = `<p class="bk-decon-err" role="alert">${escHtml(msg)}</p>`;
          return;
        }
        if (mode === 'story_bible') {
          const bHash = String(bookHashHint || (job.result as Record<string, unknown> | undefined)?.book_hash || '');
          runBody.innerHTML = '<p class="bk-decon-note">逆向设定集阶段完成，正在打开六栏浏览器…</p>';
          if (bHash) openBibleByHash(bHash);
          return;
        }
        if (runId) {
          runBody.innerHTML = '<p class="bk-decon-note">拆解完成，载入结果…</p>';
          void loadResult(runId);
        }
      },
      onError: (err) => {
        if (disposed) return;
        progressHandle = null;
        runBody.innerHTML = `<p class="bk-decon-err" role="alert">${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      },
    });
  }

  async function doRun(plan: PlanResult): Promise<void> {
    const effectiveMode = plan.mode || state.mode;
    const warn = planBudgetWarning(plan);
    const ok = await confirmGate(
      '确认拆解并计费',
      `${planHeadline(plan)}${warn ? `\n⚠ ${warn}` : ''}\n确认发起？`,
      '开始拆解',
    );
    if (!ok || !runSec || !runBody) return;
    runSec.hidden = false;
    resultSec!.hidden = true;
    saveSec!.hidden = true;
    runBody.innerHTML = '<p class="bk-decon-note">已提交，等待执行…</p>';
    try {
      const started = effectiveMode === 'story_bible'
        ? await storyBibleRunRequest({
            sourceKind: state.sourceKind,
            mode: 'story_bible',
            sourceUrl: state.sourceUrl,
            bookUrl: state.bookUrl,
            bookId: state.bookId,
            chapterStart: state.chapterStart,
            chapterEnd: state.chapterEnd,
            pauseAfterResolve: state.pauseAfterResolve,
            incremental: state.incremental,
          })
        : await runRequest(plan.run_id);
      const bHash = String(started.book_hash || plan.book_hash || '');
      attachProgress(started.job_id, effectiveMode, plan.run_id, bHash);
    } catch (err) {
      runBody.innerHTML = `<p class="bk-decon-err" role="alert">${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
    }
  }

  function resumeActiveJob(): void {
    void findActiveDeconstructJob().then((job) => {
      if (disposed || !job || !job.id) return;
      const args = (job.args as Record<string, unknown> | undefined) || {};
      const mode = String(job.kind) === 'fiction_story_bible' ? 'story_bible' : 'funnel';
      attachProgress(
        String(job.id),
        mode,
        String(args.run_id || ''),
        String(args.book_hash || ''),
        job.progress as Record<string, unknown> | undefined,
      );
    });
  }

  async function loadResult(runId: string): Promise<void> {
    const detail = await runDetailRequest(runId);
    if (disposed) return;
    state.detail = detail;
    if (!resultBody || !resultSec || !saveSec) return;
    resultSec.hidden = false;
    saveSec.hidden = false;
    resultBody.innerHTML = renderResultHtml(detail);
    const beats = (detail.beats_candidate && detail.beats_candidate.length)
      ? detail.beats_candidate
      : collectBeats(detail.chapters || []);
    if (saveBody) {
      const label = (state.detail?.run.source?.label as string) || '';
      saveBody.innerHTML = renderSaveHtml(beats, label, runId);
      saveBody.querySelectorAll<HTMLInputElement>('.dc-keep').forEach((cb) => {
        cb.addEventListener('change', () => {
          const key = cb.getAttribute('data-bkey') || '';
          if (cb.checked) state.dropped.delete(key);
          else state.dropped.add(key);
        });
      });
      q('#dc-save-btn')?.addEventListener('click', () => void doSave(beats, runId));
    }
    runSec!.hidden = true;
    void refreshTemplates();
    resumeActiveJob();
  }

  async function doSave(allBeats: BeatRow[], runId: string): Promise<void> {
    const name = (q<HTMLInputElement>('#dc-tpl-name')?.value || '').trim();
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
      tplBody.innerHTML = renderTemplatesHtml((ov && ov.templates) || []);
    } catch (err) {
      if (!disposed && !isAbortError(err)) {
        tplBody.innerHTML = `<p class="bk-decon-err">模板列表读取失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
      }
    }
  }

  modeTabs?.addEventListener('click', (e) => {
    const t = (e.target as HTMLElement).closest('[data-dcmode]');
    if (!t) return;
    const mode = t.getAttribute('data-dcmode') as DeconstructMode;
    if (mode !== state.mode) {
      state.mode = mode;
      state.plan = null;
      if (planSec) planSec.hidden = true;
      renderModeTabs();
    }
  });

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

  renderModeTabs();
  renderSourceTabs();
  renderSourceBody();
  void refreshTemplates();
  resumeActiveJob();

  mountBibleSection(host, {
    isDisposed: () => disposed,
    bibleStatusLabel,
    onOpen: openBibleByHash,
  });

  return {
    refresh: () => void refreshTemplates(),
    destroy: () => {
      disposed = true;
      progressHandle?.destroy();
      progressHandle = null;
      host.innerHTML = '';
    },
  };
}
