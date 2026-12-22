/**
 * `#plugin-run`（流水线运行与预检，含 `#plugin-pipeline` 别名）现代化 TypeScript 入口视图。
 *
 * Strangler Fig 接管契约：
 * - 非破坏式隐藏 `#view-plugin-run` 旧壳子节点（`.ms-pr2-legacy-hidden`），`destroy()` 完整还原；
 * - 零 MutationObserver：原生收口官方配方卡墙、上游素材/创作篮入站预填、透明预检卡、
 *   节点进度流、产物回流（存素材库/入创作篮）、AI 裁决（采纳/弃用/行内重生成）与转写逐段编辑/原声试听；
 * - 支持 `?legacy_plugin_run=1` 同页瞬时回退旧壳。
 */

import './plugin_run.css';
import { showToast } from '../../core/dom';
import { clearWorkflowParamsInUrl } from '../../core/workflow_context';
import { buildPipelineOverrides, type BoundPipelineInput } from '../pipeline_bridge';
import {
  defaultPluginRunApi,
  type PipelineDefResponse,
  type PipelineNodeDef,
  type PipelinePreflightResponse,
  type PipelineRangeItem,
  type PipelineRecipeItem,
  type PipelineRunResponse,
  type PipelineSegmentItem,
  type PipelineStepItem,
  type PipelineSummary,
  type PluginRunApiClient,
} from './api';
import { createPluginRunClickHandler, createPluginRunKeydownHandler } from './actions';
import { renderPickViewHtml } from './preflight_panel';
import { createRegenPoller, createRunPoller, renderCanvasViewHtml, resolveInboundBinding } from './runner';
import { aggregateVerdict, chainHasPortType, parsePluginRunHash } from './store';

export interface PluginRunViewController {
  refresh(force?: boolean): Promise<void>;
  destroy(): void;
}

let activeController: PluginRunViewController | null = null;

export function mountPluginRunView(
  api: PluginRunApiClient = defaultPluginRunApi,
): PluginRunViewController | null {
  if (typeof document === 'undefined') return null;
  const host = document.getElementById('view-plugin-run');
  if (!host) return null;

  if (activeController) {
    void activeController.refresh(false);
    return activeController;
  }

  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.classList.contains('amb') || el.classList.contains('ms-pr2')) continue;
    el.classList.add('ms-pr2-legacy-hidden');
    legacyHidden.push(el);
  }

  const root = document.createElement('div');
  root.className = 'ms-pr2';
  host.appendChild(root);

  const audio = document.createElement('audio');
  audio.hidden = true;
  root.appendChild(audio);

  const content = document.createElement('div');
  content.style.display = 'flex';
  content.style.flexDirection = 'column';
  content.style.gap = '16px';
  root.appendChild(content);

  // 状态
  let mode: 'pick' | 'pipe' | 'run' = 'pick';
  let pipeId = '';
  let def: PipelineDefResponse | null = null;
  let runId = '';
  let jobId = '';
  let status = '';
  let errorMsg = '';
  let steps: PipelineStepItem[] = [];
  let artifacts: Array<string | { name?: string; path?: string }> = [];
  let segs: PipelineSegmentItem[] | null = null;
  let ranges: PipelineRangeItem[] | null = null;
  let edits: Record<number, string> = {};
  let editIdx = -1;
  let rngDel: Record<number, boolean> = {};
  let rngAdd: Record<number, PipelineRangeItem> = {};
  let hasSegs = false;
  let hasArticle = false;
  let awStatus = '';
  let regenBusy = false;
  let regenOpen: '' | 'ks' | 'aw' = '';
  let pipes: PipelineSummary[] = [];
  let pipesErr = '';
  let recipes: PipelineRecipeItem[] = [];
  let preflight: PipelinePreflightResponse | null = null;
  let binding: BoundPipelineInput | null = null;
  let t0 = 0;

  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let regenTimer: ReturnType<typeof setInterval> | null = null;
  let abortCtrl: AbortController | null = null;

  function stopTimers(): void {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (regenTimer) {
      clearInterval(regenTimer);
      regenTimer = null;
    }
  }

  function applyRunVerdicts(d: PipelineRunResponse, extraNodes: PipelineNodeDef[] = []): void {
    const verdicts = d.ai_verdicts ?? {};
    awStatus = aggregateVerdict(verdicts, 'article');
    const pluginNodes: PipelineNodeDef[] = (d.plugins ?? []).map((p, i) => ({
      id: `p-${i}`,
      plugin: { outputs: p.outputs ?? {} },
    }));
    const allNodes = pluginNodes.concat(extraNodes);
    hasArticle = chainHasPortType(allNodes, 'article') || awStatus !== '';
    if (!hasSegs) hasSegs = chainHasPortType(allNodes, 'segments');
  }

  function clearRunState(): void {
    stopTimers();
    runId = '';
    jobId = '';
    steps = [];
    status = '';
    errorMsg = '';
    artifacts = [];
    segs = null;
    ranges = null;
    edits = {};
    editIdx = -1;
    rngDel = {};
    rngAdd = {};
    awStatus = '';
    regenBusy = false;
    regenOpen = '';
  }

  function renderPickView(): void {
    content.innerHTML = renderPickViewHtml({ recipes, pipes, pipesErr });
  }

  function renderCanvasView(): void {
    content.innerHTML = renderCanvasViewHtml({
      mode, pipeId, runId, def, steps, status, errorMsg, preflight, binding,
      artifacts, hasArticle, awStatus, hasSegs, segs, ranges, edits, editIdx,
      rngDel, rngAdd, regenOpen, regenBusy,
    });
  }

  function paint(): void {
    if (mode === 'pick') renderPickView();
    else renderCanvasView();
  }

  async function fetchSegments(force = false): Promise<void> {
    if (!runId || !hasSegs || (segs != null && !force)) return;
    try {
      const d = await api.getSegments(runId);
      segs = d.segments ?? [];
      ranges = d.ranges ?? [];
      paint();
    } catch {
      segs = null;
      ranges = null;
    }
  }

  async function fetchRunSnapshot(): Promise<PipelineRunResponse | null> {
    try {
      if (runId) return await api.getRun(runId);
      if (jobId) {
        const j = await api.getJob(jobId);
        return j.result ?? { status: j.status, error: j.error };
      }
    } catch {
      return null;
    }
    return null;
  }

  function startPolling(): void {
    stopTimers();
    pollTimer = createRunPoller({
      fetchSnapshot: fetchRunSnapshot,
      onTimeout: () => { stopTimers(); paint(); },
      onSnapshot: (d) => {
        status = d.status || 'running';
        if (d.steps) steps = d.steps;
        if (d.artifacts) artifacts = d.artifacts;
        errorMsg = d.error || '';
        applyRunVerdicts(d, def?.nodes ?? []);
        for (const s of steps) {
          if (s.t == null && t0) s.t = (Date.now() - t0) / 1000;
        }
        paint();
        if (['done', 'failed', 'cancelled'].includes(status)) {
          stopTimers();
          if (status === 'done') {
            showToast('流水线完成 · 产出见「产出物」', 'ok');
            if (hasSegs) void fetchSegments(true);
          } else {
            showToast(
              `流水线${status === 'cancelled' ? '已取消' : '失败'}${errorMsg ? `：${errorMsg}` : ''}`,
              status === 'cancelled' ? 'info' : 'err',
            );
          }
        }
      },
    });
  }

  async function loadPreflight(): Promise<void> {
    if (!pipeId) {
      preflight = null;
      return;
    }
    try {
      preflight = await api.getPreflight(pipeId, binding?.materialIds ?? []);
    } catch {
      preflight = null;
    }
    paint();
  }

  async function handleRun(): Promise<void> {
    if (!def?.nodes?.length) {
      showToast('流水线无节点可运行', 'info');
      return;
    }
    clearRunState();
    const overrides = binding?.materialIds.length
      ? buildPipelineOverrides(
          def.nodes.map((n) => ({
            id: n.id,
            plugin: typeof n.plugin === 'string' ? n.plugin : n.plugin?.id,
            kind: n.kind ?? (typeof n.plugin === 'object' ? n.plugin?.kind : undefined),
          })),
          binding.materialIds,
        )
      : undefined;
    try {
      const res = await api.runPipeline(pipeId, overrides);
      runId = res.run_id || '';
      jobId = res.job_id || '';
      status = 'running';
      t0 = Date.now();
      paint();
      startPolling();
    } catch (err) {
      showToast(`运行提交失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      paint();
    }
  }

  async function handleAdjudicate(action: 'adopt' | 'discard', step: 'ks' | 'aw', idx?: number): Promise<void> {
    if (!runId) return;
    try {
      const res = await api.adjudicate(runId, action, step, idx != null ? [idx] : null);
      showToast(`${action === 'adopt' ? '已采纳' : '已弃用'}（${res.changed ?? 0}/${res.total ?? 0} 项）`, 'ok');
      if (hasSegs) await fetchSegments(true);
      const snap = await fetchRunSnapshot();
      if (snap) applyRunVerdicts(snap, def?.nodes ?? []);
      paint();
    } catch (err) {
      showToast(`${action === 'adopt' ? '采纳' : '弃用'}失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }

  async function handleRegenSubmit(step: 'ks' | 'aw', feedback: string): Promise<void> {
    if (!runId || regenBusy) return;
    const what = step === 'ks' ? '切片' : '成稿';
    regenBusy = true;
    regenOpen = '';
    paint();
    try {
      const res = await api.regenerate(runId, step, feedback);
      const jid = res.job_id || '';
      showToast(`${what}重生成已提交…`, 'ok');
      if (!jid) {
        regenBusy = false;
        paint();
        return;
      }
      regenTimer = createRegenPoller({
        api,
        jobId: jid,
        what,
        onTimeout: () => {
          if (regenTimer) { clearInterval(regenTimer); regenTimer = null; }
          regenBusy = false;
          paint();
        },
        onFinished: async () => {
          if (regenTimer) { clearInterval(regenTimer); regenTimer = null; }
          regenBusy = false;
          const snap = await fetchRunSnapshot();
          if (snap) {
            status = snap.status || status;
            steps = snap.steps || steps;
            artifacts = snap.artifacts || artifacts;
            applyRunVerdicts(snap, def?.nodes ?? []);
          }
          if (hasSegs) await fetchSegments(true);
          paint();
        },
      });
    } catch (err) {
      showToast(`${what}重生成失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      regenBusy = false;
      paint();
    }
  }

  async function enterFromHash(): Promise<void> {
    stopTimers();
    abortCtrl?.abort();
    abortCtrl = new AbortController();
    const signal = abortCtrl.signal;

    const inbound = resolveInboundBinding();
    if (inbound) {
      binding = inbound;
      clearWorkflowParamsInUrl(['id']);
    }

    const hp = parsePluginRunHash(window.location.hash);
    mode = hp.mode;
    clearRunState();

    if (mode === 'run') {
      runId = hp.runId;
      pipeId = '';
      def = null;
      preflight = null;
      paint();
      const snap = await fetchRunSnapshot();
      if (signal.aborted) return;
      if (snap) {
        status = snap.status || '';
        steps = snap.steps || [];
        artifacts = snap.artifacts || [];
        errorMsg = snap.error || '';
        applyRunVerdicts(snap, []);
        paint();
        if (status === 'done' && hasSegs) await fetchSegments(true);
        else if (['running', 'queued'].includes(status)) startPolling();
      }
      return;
    }

    if (mode === 'pipe') {
      pipeId = hp.pipeId;
      try {
        def = await api.getPipeline(pipeId, { signal });
        if (signal.aborted) return;
        hasSegs = chainHasPortType(def?.nodes, 'segments');
        hasArticle = chainHasPortType(def?.nodes, 'article');
      } catch (err) {
        if (signal.aborted) return;
        def = null;
        showToast(`读取流水线失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      paint();
      await loadPreflight();
      return;
    }

    // pick mode
    pipeId = '';
    def = null;
    preflight = null;
    const [pRes, rRes] = await Promise.allSettled([
      api.listPipelines({ signal }),
      api.listRecipes({ signal }),
    ]);
    if (signal.aborted) return;
    if (pRes.status === 'fulfilled') {
      pipes = pRes.value;
      pipesErr = '';
    } else {
      pipes = [];
      pipesErr = pRes.reason instanceof Error ? pRes.reason.message : String(pRes.reason);
    }
    recipes = rRes.status === 'fulfilled' ? rRes.value : [];
    paint();
  }

  const onClick = createPluginRunClickHandler({
    root,
    audio,
    api,
    getPipeId: () => pipeId,
    getRunId: () => runId,
    getDef: () => def,
    getRecipes: () => recipes,
    getSegs: () => segs,
    getRanges: () => ranges,
    getEdits: () => edits,
    getRngDel: () => rngDel,
    getRngAdd: () => rngAdd,
    resetRangeChanges: () => {
      rngAdd = {};
      rngDel = {};
    },
    setEditIdx: (idx) => {
      editIdx = idx;
    },
    isRegenBusy: () => regenBusy,
    setRegenOpen: (v) => {
      regenOpen = v;
    },
    clearBinding: () => {
      binding = null;
    },
    clearRunState,
    paint,
    enterFromHash,
    loadPreflight,
    handleRun,
    handleAdjudicate,
    handleRegenSubmit,
  });

  const onKeyDown = createPluginRunKeydownHandler(root);

  const onHashChange = (): void => {
    if (/[?&]legacy_plugin_run=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    if (!host.hidden) {
      void enterFromHash();
    }
  };

  const onViewEnter = (ev: Event): void => {
    if (/[?&]legacy_plugin_run=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    const detail = (ev as CustomEvent<{ view?: string }>).detail;
    if (detail?.view === 'plugin-run') {
      void enterFromHash();
    }
  };

  const onPluginRunChanged = (): void => {
    void enterFromHash();
  };

  root.addEventListener('click', onClick);
  root.addEventListener('keydown', onKeyDown);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:view-enter', onViewEnter);
  window.addEventListener('ms:plugin-run-changed', onPluginRunChanged);

  const controller: PluginRunViewController = {
    refresh: enterFromHash,
    destroy() {
      stopTimers();
      abortCtrl?.abort();
      audio.pause();
      audio.src = '';
      root.removeEventListener('click', onClick);
      root.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:view-enter', onViewEnter);
      window.removeEventListener('ms:plugin-run-changed', onPluginRunChanged);
      root.remove();
      for (const el of legacyHidden) {
        el.classList.remove('ms-pr2-legacy-hidden');
      }
      if (activeController === controller) {
        activeController = null;
      }
    },
  };

  activeController = controller;
  void enterFromHash();
  return controller;
}

export default mountPluginRunView;
