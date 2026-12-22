/**
 * `#plugin-run` 入站绑定解析、画布视图拼装与作业轮询辅助模块。
 */

import { escHtml, showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import { parseWorkflowHash } from '../../core/workflow_context';
import type { BoundPipelineInput } from '../pipeline_bridge';
import type {
  PipelineDefResponse,
  PipelinePreflightResponse,
  PipelineRangeItem,
  PipelineRunResponse,
  PipelineSegmentItem,
  PipelineStepItem,
  PluginRunApiClient,
} from './api';
import { renderPreflightAndFlowHtml } from './preflight_panel';
import { renderOutputsHtml, renderSegmentsSectionHtml } from './verdict_panel';

export function resolveInboundBinding(): BoundPipelineInput | null {
  const ctx = parseWorkflowHash();
  if (ctx.view !== 'plugin-run' || !ctx.from) return null;
  if (ctx.from === 'material' && ctx.mids.length) {
    return { source: 'material', materialIds: ctx.mids, labels: ctx.mids };
  }
  if (ctx.from === 'tray') {
    const items = stagingTray.list();
    const mids: string[] = [];
    const labels: string[] = [];
    for (const it of items) {
      labels.push(it.title);
      const mid = it.ref.materialId;
      if (typeof mid === 'string' && mid) mids.push(mid);
      const arr = it.ref.materialIds;
      if (Array.isArray(arr)) {
        for (const x of arr) if (typeof x === 'string' && x) mids.push(x);
      }
    }
    if (mids.length || labels.length) {
      return { source: 'tray', materialIds: Array.from(new Set(mids)), labels };
    }
  }
  return null;
}

export interface CanvasViewParams {
  mode: 'pick' | 'pipe' | 'run';
  pipeId: string;
  runId: string;
  def: PipelineDefResponse | null;
  steps: PipelineStepItem[];
  status: string;
  errorMsg: string;
  preflight: PipelinePreflightResponse | null;
  binding: BoundPipelineInput | null;
  artifacts: Array<string | { name?: string; path?: string }>;
  hasArticle: boolean;
  awStatus: string;
  hasSegs: boolean;
  segs: PipelineSegmentItem[] | null;
  ranges: PipelineRangeItem[] | null;
  edits: Record<number, string>;
  editIdx: number;
  rngDel: Record<number, boolean>;
  rngAdd: Record<number, PipelineRangeItem>;
  regenOpen: '' | 'ks' | 'aw';
  regenBusy: boolean;
}

export function renderCanvasViewHtml(p: CanvasViewParams): string {
  const title = p.def?.name ? String(p.def.name) : '流水线画布';
  const sub = p.mode === 'run' ? `运行 ${p.runId}` : p.pipeId;
  const stText =
    ({ running: '运行中', done: '完成', failed: '失败', cancelled: '已取消' } as Record<string, string>)[
      p.status
    ] || '待运行';
  const stCls =
    ({ running: 'running', done: 'done', failed: 'failed' } as Record<string, string>)[p.status] ||
    'queued';

  const { bindHtml, pfHtml, nodesHtml, logsHtml, canRunBlocked, isRunning } = renderPreflightAndFlowHtml({
    def: p.def,
    steps: p.steps,
    status: p.status,
    errorMsg: p.errorMsg,
    preflight: p.preflight,
    binding: p.binding,
  });
  const outHtml = renderOutputsHtml({
    status: p.status,
    artifacts: p.artifacts,
    hasArticle: p.hasArticle,
    awStatus: p.awStatus,
    regenOpen: p.regenOpen,
    regenBusy: p.regenBusy,
  });
  const segsSection = renderSegmentsSectionHtml({
    hasSegs: p.hasSegs,
    hasArticle: p.hasArticle,
    segs: p.segs,
    ranges: p.ranges,
    edits: p.edits,
    editIdx: p.editIdx,
    rngDel: p.rngDel,
    rngAdd: p.rngAdd,
    regenOpen: p.regenOpen,
    regenBusy: p.regenBusy,
  });

  return `
    <div class="ms-pr2-head">
      <div>
        <h1 class="ms-pr2-title">${escHtml(title)} <span class="badge ${stCls}">${stText}</span></h1>
        <p class="ms-pr2-sub">${escHtml(sub)}</p>
      </div>
      <div style="display:flex;gap:8px;align-items:center">
        <button class="btn" type="button" data-pr-back-pick>← 流水线列表</button>
        <button class="btn" type="button" data-pr-reset>重置状态</button>
        ${
          p.mode === 'pipe'
            ? `<button class="btn btn-primary" type="button" data-pr-run ${isRunning || canRunBlocked ? 'disabled' : ''}>${canRunBlocked ? '暂不可运行' : isRunning ? '运行中…' : '运行'}</button>`
            : ''
        }
      </div>
    </div>
    ${bindHtml}
    ${pfHtml}
    <div class="ms-pr2-card">
      <h3 class="ms-pr2-card-title">节点执行流</h3>
      <div class="ms-pr2-flow">${nodesHtml}</div>
    </div>
    <div class="ms-pr2-panels">
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">运行日志</h3>
        <div>${logsHtml}</div>
      </div>
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">产出物</h3>
        <div>${outHtml}</div>
      </div>
    </div>
    ${segsSection}
  `;
}

export function createRunPoller(opts: {
  fetchSnapshot: () => Promise<PipelineRunResponse | null>;
  onSnapshot: (d: PipelineRunResponse) => void;
  onTimeout: () => void;
}): ReturnType<typeof setInterval> {
  let miss = 0;
  return setInterval(() => {
    void opts.fetchSnapshot().then((d) => {
      if (!d) {
        miss += 1;
        if (miss >= 10) {
          showToast('运行状态轮询超时，请稍后刷新查看', 'info');
          opts.onTimeout();
        }
        return;
      }
      miss = 0;
      opts.onSnapshot(d);
    });
  }, 800);
}

export function createRegenPoller(opts: {
  api: PluginRunApiClient;
  jobId: string;
  what: string;
  onFinished: (failed: boolean, error?: string) => Promise<void>;
  onTimeout: () => void;
}): ReturnType<typeof setInterval> {
  let miss = 0;
  return setInterval(() => {
    void opts.api
      .getJob(opts.jobId)
      .then(async (j) => {
        if (j.status === 'done' || j.status === 'failed') {
          showToast(
            j.status === 'failed'
              ? `${opts.what}重生成失败：${j.error || ''}`
              : `${opts.what}已重生成（旧版归档，新产物为 AI 建议待裁决）`,
            j.status === 'failed' ? 'err' : 'ok',
          );
          await opts.onFinished(j.status === 'failed', j.error);
        }
      })
      .catch(() => {
        miss += 1;
        if (miss >= 10) opts.onTimeout();
      });
  }, 800);
}
