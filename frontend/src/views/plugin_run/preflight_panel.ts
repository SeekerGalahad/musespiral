/**
 * `#plugin-run` 场景配方选择与运行前预检/节点流纯渲染模块（Wave 3 拆出）。
 */

import { escHtml } from '../../core/dom';
import type { BoundPipelineInput } from '../pipeline_bridge';
import type {
  PipelineDefResponse,
  PipelineNodeManifest,
  PipelinePreflightResponse,
  PipelineRecipeItem,
  PipelineStepItem,
  PipelineSummary,
} from './api';
import { fmtSec } from './store';

export interface PickViewRenderState {
  recipes: PipelineRecipeItem[];
  pipes: PipelineSummary[];
  pipesErr: string;
}

export function renderPickViewHtml(st: PickViewRenderState): string {
  const { recipes, pipes, pipesErr } = st;
  const recipesHtml = recipes.length
    ? `<div class="ms-pr2-card">
          <div class="ms-pr2-card-head">
            <div>
              <h3 class="ms-pr2-card-title">官方推荐场景配方</h3>
              <p class="action-hint" style="margin:2px 0 0">选一个场景直接预检运行；「克隆微调」存出可改副本，不影响原配方</p>
            </div>
            <div style="display:flex;gap:8px">
              <a class="btn btn-sm" href="#plugins">🧩 插件与依赖管理</a>
              <a class="btn btn-sm btn-ghost" href="#plugins?new=1">自定义编排</a>
            </div>
          </div>
          <div class="ms-pr2-recipe-grid">
            ${recipes
              .map((r) => {
                const cost = r.uses_ai
                  ? `AI 推理 · ${r.ai_nodes_count ?? 0} 个 AI 节点`
                  : '本地免费 · 0 次大模型调用';
                const accepts =
                  (r.accepts_label || '').trim() ||
                  (r.accepts_material_types ?? []).join(' / ') ||
                  '通用输入';
                return `<article class="ms-pr2-recipe">
                  <strong>${escHtml(r.name || r.id)}</strong>
                  ${r.summary ? `<p class="action-hint" style="margin:0">${escHtml(r.summary)}</p>` : ''}
                  <div style="display:flex;gap:6px;flex-wrap:wrap">
                    <span class="badge ${r.uses_ai ? 'running' : 'pass'}">${escHtml(cost)}</span>
                    <span class="badge queued">${escHtml(accepts)}</span>
                  </div>
                  ${r.missing_plugins?.length ? `<p class="action-hint" style="color:var(--crimson,#c9452c);margin:0">缺少插件：${escHtml(r.missing_plugins.join('、'))}</p>` : ''}
                  <div style="display:flex;gap:8px;margin-top:auto">
                    <button class="btn btn-sm btn-primary" type="button" data-pr-open="${escHtml(r.id)}">打开预检</button>
                    <button class="btn btn-sm" type="button" data-pr-clone="${escHtml(r.id)}">克隆微调</button>
                  </div>
                </article>`;
              })
              .join('')}
          </div>
        </div>`
    : '';

  const pipesHtml = pipes.length
    ? `<div class="ms-pr2-pipe-list">
          ${pipes
            .map(
              (p) => `<button class="ms-pr2-pipe-btn" type="button" data-pr-open="${escHtml(p.id)}">
                <div>
                  <div style="font-weight:600;font-size:13px">${escHtml(p.name || p.id)}</div>
                  <div class="action-hint">${escHtml(p.id)} · ${(p.nodes ?? []).length} 节点</div>
                </div>
                <span>▶</span>
              </button>`,
            )
            .join('')}
        </div>`
    : pipesErr
      ? `<div class="empty"><div class="empty-title">流水线列表加载失败</div><div class="empty-text">${escHtml(pipesErr)}</div><button class="btn" type="button" data-pr-retry>重试</button></div>`
      : `<div class="empty"><div class="empty-title">暂无自定义流水线</div><div class="empty-text">到「插件中心」新建一条（输入 → 处理 → 输出），保存后在这里运行。</div><a class="btn btn-primary" href="#plugins?new=1">去新建</a></div>`;

  return `
      <div class="ms-pr2-head">
        <div>
          <h1 class="ms-pr2-title">流水线</h1>
          <p class="ms-pr2-sub">共 ${pipes.length} 条已存流水线</p>
        </div>
        <div style="display:flex;gap:8px">
          <a class="btn" href="#plugins">插件中心</a>
          <a class="btn btn-primary" href="#plugins?new=1">+ 新建流水线</a>
        </div>
      </div>
      ${recipesHtml}
      <div class="ms-pr2-card">
        <h3 class="ms-pr2-card-title">已存流水线</h3>
        ${pipesHtml}
      </div>
    `;
}

export interface PreflightAndFlowState {
  def: PipelineDefResponse | null;
  steps: PipelineStepItem[];
  status: string;
  errorMsg: string;
  preflight: PipelinePreflightResponse | null;
  binding: BoundPipelineInput | null;
}

export function renderPreflightAndFlowHtml(st: PreflightAndFlowState): {
  bindHtml: string;
  pfHtml: string;
  nodesHtml: string;
  logsHtml: string;
  canRunBlocked: boolean;
  isRunning: boolean;
} {
  const { def, steps, status, errorMsg, preflight, binding } = st;
  const canRunBlocked = preflight?.can_run === false;
  const isRunning = status === 'running' || status === 'queued';

  const bindHtml = binding
    ? `<div class="ms-pr2-banner">
          <span>⚡ 已绑定上游输入（来自 ${binding.source === 'tray' ? '创作篮' : '素材库'} · <strong>${binding.materialIds.length || binding.labels.length}</strong> 项），点击「运行」将自动注入首节点</span>
          <button class="btn btn-sm btn-ghost" type="button" data-pr-clear-bind>清除绑定</button>
        </div>`
    : '';

  const pfHtml = preflight
    ? `<div class="ms-pr2-preflight${canRunBlocked ? ' is-blocked' : ''}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <strong>${canRunBlocked ? '⚠ 预检提示：当前不可直接运行' : '✓ 运行前预检通过'}</strong>
            <span class="action-hint">
              ${preflight.compatible_count != null ? `兼容 ${preflight.compatible_count} 项` : ''}
              ${preflight.skipped_count ? ` · 跳过 ${preflight.skipped_count} 项` : ''}
              ${preflight.uses_ai ? ` · 预计 AI 调用 ${preflight.ai_calls_est ?? 1} 次${preflight.ai_profile ? `（${escHtml(preflight.ai_profile)}）` : ''}` : ' · 本地免费'}
            </span>
          </div>
          ${preflight.reason ? `<div class="action-hint">${escHtml(preflight.reason)}</div>` : ''}
          ${
            Array.isArray(preflight.suggested_recipes) && preflight.suggested_recipes.length
              ? `<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
                  <span class="action-hint">推荐切换配方：</span>
                  ${preflight.suggested_recipes
                    .map(
                      (s) =>
                        `<button class="btn btn-sm" type="button" data-pr-open="${escHtml(s.id)}">${escHtml(s.name || s.id)}</button>`,
                    )
                    .join('')}
                </div>`
              : ''
          }
        </div>`
    : '';

  const nodeList = def?.nodes?.length
    ? def.nodes.map((n) => {
        const m = typeof n.plugin === 'object' && n.plugin ? (n.plugin as PipelineNodeManifest) : null;
        const ins = Object.values(m?.inputs ?? {}).map((x) => x?.type).filter(Boolean).join('+') || '—';
        const outs = Object.values(m?.outputs ?? {}).map((x) => x?.type).filter(Boolean).join('+') || '—';
        return { id: n.id, ins, outs };
      })
    : steps.map((s) => ({ id: s.step, ins: '—', outs: '—' }));

  let seenFirstPending = false;
  const nodesHtml = nodeList.length
    ? nodeList
        .map((n, ix) => {
          const stepRec = steps.find((s) => s.step === n.id);
          let cls = 'ms-pr2-node';
          let label = '待运行';
          if (stepRec?.status === 'ok') {
            cls += ' is-done';
            label = '完成';
          } else if (stepRec?.status === 'failed') {
            cls += ' is-failed';
            label = '失败';
          } else if (stepRec?.status === 'cancelled') {
            label = '已取消';
          } else if (status === 'running' && !seenFirstPending) {
            cls += ' is-running';
            label = '运行中';
            seenFirstPending = true;
          }
          const arrow = ix < nodeList.length - 1 ? '<span class="action-hint">→</span>' : '';
          return `<div class="${cls}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
                <strong>${escHtml(n.id)}</strong>
                <span class="badge ${stepRec?.status === 'ok' ? 'pass' : stepRec?.status === 'failed' ? 'fail' : 'queued'}">${label}</span>
              </div>
              <span class="action-hint" style="font-size:11px">${escHtml(n.ins)} → ${escHtml(n.outs)}</span>
            </div>${arrow}`;
        })
        .join('')
    : '<p class="action-hint">尚无节点</p>';

  const logsHtml = steps.length
    ? steps
        .map((s, i) => {
          const cls = s.status === 'ok' ? 'ok' : s.status === 'failed' ? 'err' : '';
          const ts = s.t != null ? fmtSec(s.t) : String(i + 1).padStart(2, '0');
          return `<div class="ms-pr2-log-row ${cls}"><span>${ts}</span><span>[${escHtml(s.step)}] ${escHtml(s.detail || s.status || '…')}</span></div>`;
        })
        .join('') +
      (errorMsg ? `<div class="ms-pr2-log-row err"><span>!</span><span>${escHtml(errorMsg)}</span></div>` : '')
    : `<p class="action-hint">${isRunning ? '已提交，等待节点回报…' : '点击「运行」开始执行'}</p>`;

  return { bindHtml, pfHtml, nodesHtml, logsHtml, canRunBlocked, isRunning };
}
