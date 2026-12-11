/**
 * `#plugin-run` 流水线双向总线桥接块（懒加载，零膨胀经典 `plugin-run.js`）：
 *
 * 1. 入站预填：从 `#material` 或全局创作篮跳入 `#plugin-run?id=...&from=material|tray` 时，
 *    展示「已绑定上游输入（N 项）」覆盖预览条，并在点击「运行」时将 `config_overrides`
 *    提交至 `POST /api/pipelines/run`。
 * 2. 产物回流：运行完成产生产出物或转写/成稿时，在 `#pr-out` 与 `#pr-segs-wrap`
 *    注入 `📥 存入素材库` 按钮，调用 `POST /api/pipelines/runs/save-material`。
 * 3. Studio 2.0 Phase 1（S4）按形态动态装载两块新 UI（懒 chunk，`app.js` +0 B）：
 *    清单态 → 官方配方卡墙；画布态 → 透明预检卡 + 人话节点卡。
 */

import { postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray, type StagingTray } from '../core/staging_tray';
import { clearWorkflowParamsInUrl, parseWorkflowHash } from '../core/workflow_context';
import './pipeline_bridge.css';

// 自持懒装载缓存（不 import views_registry 的 memoLoader——那会把入口 chunk 的模块
// 拖进共享 chunk，改变 app.js 字节；S5 收口以实测门为准）。
let recipesMod: Promise<typeof import('./pipeline_recipes_view')> | null = null;
type PreflightMod = typeof import('./pipeline_preflight');
let preflightMod: Promise<PreflightMod> | null = null;
const loadRecipesView = () => (recipesMod ??= import('./pipeline_recipes_view'));
const loadPreflightView = () => (preflightMod ??= import('./pipeline_preflight'));
export interface ClassicPRState {
  pipeId?: string;
  runId?: string;
  jobId?: string;
  status?: string;
  artifacts?: Array<string | { name?: string; path?: string }>;
  def?: { nodes?: Array<{ id: string; plugin?: string; kind?: string }> } | null;
  hasSegs?: boolean;
  hasArticle?: boolean;
}

function readClassicPR(): ClassicPRState | null {
  const pr = (window as unknown as { PR?: ClassicPRState }).PR;
  return pr && typeof pr === 'object' ? pr : null;
}

export interface BoundPipelineInput {
  source: string;
  materialIds: string[];
  labels: string[];
}

let activeBinding: BoundPipelineInput | null = null;

/** 为流水线首节点构造合法 `config_overrides`（纯函数，vitest 锁行为）。 */
export function buildPipelineOverrides(
  nodes: Array<{ id: string; plugin?: string; kind?: string }>,
  materialIds: string[],
): Record<string, Record<string, unknown>> {
  if (!nodes.length || !materialIds.length) return {};
  const sourceNode =
    nodes.find((n) => n.kind === 'source') ??
    nodes.find((n) => (n.plugin ?? '').includes('material') || (n.plugin ?? '').includes('input')) ??
    nodes[0];
  if (!sourceNode?.id) return {};
  return {
    [sourceNode.id]: {
      material_ids: materialIds,
    },
  };
}

export async function savePipelineOutputToMaterial(params: {
  run_id: string;
  artifact?: string;
  node_id?: string;
  port?: string;
  title?: string;
  tags?: string[];
}): Promise<{ ok: boolean; id: string; dedup?: boolean; title?: string }> {
  return postJSON('/api/pipelines/runs/save-material', { confirm: true, ...params });
}

export async function savePipelineOutputToTray(
  params: {
    run_id: string;
    pipe_id?: string;
    artifact?: string;
    node_id?: string;
    port?: string;
    fallbackTitle?: string;
    tags?: string[];
  },
  tray: StagingTray = stagingTray,
): Promise<{ id: string; title: string; dedup?: boolean; trayCount: number }> {
  const res = await savePipelineOutputToMaterial({
    run_id: params.run_id,
    ...(params.artifact ? { artifact: params.artifact } : {}),
    ...(params.node_id ? { node_id: params.node_id } : {}),
    ...(params.port ? { port: params.port } : {}),
    tags: params.tags ?? (params.pipe_id ? [`pipeline:${params.pipe_id}`] : []),
  });
  const title = res.title || params.fallbackTitle || params.artifact || params.port || '流水线产物';
  const ref: Record<string, unknown> = {
    materialId: res.id,
    runId: params.run_id,
    ...(params.pipe_id ? { pipeId: params.pipe_id } : {}),
    ...(params.artifact ? { artifact: params.artifact } : {}),
    ...(params.node_id ? { node_id: params.node_id } : {}),
    ...(params.port ? { port: params.port } : {}),
  };
  const added = tray.add({ id: `mat:${res.id}`, kind: 'material', title, subtitle: '流水线产物', ref });
  return { id: res.id, title, dedup: res.dedup, trayCount: added.count };
}

function resolveBindingFromUrl(): BoundPipelineInput | null {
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

function renderOverrideBanner(): void {
  const flow = document.getElementById('pr-flow');
  const existing = document.getElementById('pr-wf-override');
  if (!activeBinding || !flow) {
    existing?.remove();
    return;
  }
  const bar = existing ?? document.createElement('div');
  bar.id = 'pr-wf-override';
  bar.className = 'pr-wf-override';
  const count = activeBinding.materialIds.length || activeBinding.labels.length;
  bar.innerHTML =
    `<span>⚡ 已绑定上游输入（来自 ${escHtml(activeBinding.source === 'tray' ? '创作篮' : '素材库')} · <b>${count}</b> 项），点击「运行」将自动注入首节点配置</span>` +
    `<button class="btn btn-ghost" type="button" id="pr-wf-clear">清除绑定</button>`;
  if (!existing) {
    flow.insertAdjacentElement('beforebegin', bar);
  }
  bar.querySelector('#pr-wf-clear')?.addEventListener('click', () => {
    activeBinding = null;
    bar.remove();
  });
}

function bindRunOverrideInterceptor(): void {
  const btn = document.getElementById('pr-run-btn');
  if (!btn || btn.getAttribute('data-wf-bound') === '1') return;
  btn.setAttribute('data-wf-bound', '1');

  btn.addEventListener(
    'click',
    (e) => {
      if (!activeBinding || !activeBinding.materialIds.length) return;
      const pr = readClassicPR();
      const nodes = pr?.def?.nodes ?? [];
      if (!pr?.pipeId || !nodes.length) return;
      const overrides = buildPipelineOverrides(nodes, activeBinding.materialIds);
      if (!Object.keys(overrides).length) return;

      e.stopImmediatePropagation();
      e.preventDefault();
      (btn as HTMLButtonElement).disabled = true;
      void postJSON<{ run_id?: string; job_id?: string }>('/api/pipelines/run', {
        id: pr.pipeId,
        confirm: true,
        config_overrides: overrides,
      })
        .then((d) => {
          pr.runId = d.run_id || '';
          pr.jobId = d.job_id || '';
          pr.status = 'running';
          showToast(`流水线已带上游输入启动（${activeBinding?.materialIds.length ?? 0} 项）`, 'ok');
          const w = window as unknown as { prPaint?: () => void; prPoll?: () => void };
          w.prPaint?.();
          w.prPoll?.();
        })
        .catch((err) => {
          showToast(`运行提交失败：${err instanceof Error ? err.message : String(err)}`, 'err');
          (btn as HTMLButtonElement).disabled = false;
        });
    },
    true,
  );
}

function injectSaveMaterialButtons(): void {
  const pr = readClassicPR();
  if (!pr?.runId) return;

  const outEl = document.getElementById('pr-out');
  if (outEl && !outEl.querySelector('.pr-wf-savebar')) {
    const artifacts = (pr.artifacts ?? [])
      .map((a) => (typeof a === 'string' ? a : a.name || a.path || ''))
      .filter(Boolean);
    if (artifacts.length > 0) {
      const bar = document.createElement('div');
      bar.className = 'pr-wf-savebar';
      bar.innerHTML =
        `<span class="action-hint">产物回流：</span>` +
        artifacts
          .slice(0, 6)
          .map(
            (name) =>
              `<button class="btn" type="button" data-save-art="${escHtml(name)}">📥 存 ${escHtml(name)}</button>` +
              `<button class="btn" type="button" data-tray-art="${escHtml(name)}">🧺 放入创作篮</button>`,
          )
          .join('');
      outEl.insertBefore(bar, outEl.firstChild);
      bar.querySelectorAll<HTMLButtonElement>('[data-save-art]').forEach((b) => {
        b.addEventListener('click', () => {
          const art = b.getAttribute('data-save-art') ?? '';
          b.disabled = true;
          void savePipelineOutputToMaterial({
            run_id: pr.runId!,
            artifact: art,
            tags: pr.pipeId ? [`pipeline:${pr.pipeId}`] : [],
          })
            .then((res) => {
              showToast(res.dedup ? `该产物已在素材库中（${art}）` : `已存入素材库：${res.title || art}`, 'ok');
            })
            .catch((err) => {
              showToast(`存入素材库失败：${err instanceof Error ? err.message : String(err)}`, 'err');
            })
            .finally(() => {
              b.disabled = false;
            });
        });
      });
      bar.querySelectorAll<HTMLButtonElement>('[data-tray-art]').forEach((b) => {
        b.addEventListener('click', () => {
          const art = b.getAttribute('data-tray-art') ?? '';
          b.disabled = true;
          void savePipelineOutputToTray({
            run_id: pr.runId!,
            pipe_id: pr.pipeId,
            artifact: art,
            fallbackTitle: art,
          })
            .then((res) => {
              showToast(`已放入创作篮：${res.title}`, 'ok');
            })
            .catch((err) => {
              showToast(`放入创作篮失败：${err instanceof Error ? err.message : String(err)}`, 'err');
            })
            .finally(() => {
              b.disabled = false;
            });
        });
      });
    }
  }

  const segsWrap = document.getElementById('pr-segs-wrap');
  if (segsWrap && !segsWrap.hidden && !segsWrap.querySelector('#pr-wf-save-segs')) {
    const bar = document.createElement('div');
    bar.className = 'pr-wf-savebar';
    bar.id = 'pr-wf-save-segs';
    const port = pr.hasArticle ? 'article' : 'segments';
    const label = pr.hasArticle ? '成稿' : '转写/切片';
    bar.innerHTML =
      `<button class="btn btn-primary" type="button" id="pr-wf-save-inline">📥 将${label}存入素材库</button>` +
      `<button class="btn" type="button" id="pr-wf-tray-inline">🧺 放入创作篮</button>`;
    segsWrap.insertBefore(bar, segsWrap.firstChild);
    bar.querySelector<HTMLButtonElement>('#pr-wf-save-inline')?.addEventListener('click', (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const targetNode = (pr.def?.nodes ?? []).slice().reverse().find((n) => n.id)?.id ?? '';
      btn.disabled = true;
      void savePipelineOutputToMaterial({
        run_id: pr.runId!,
        node_id: targetNode,
        port,
        tags: pr.pipeId ? [`pipeline:${pr.pipeId}`] : [],
      })
        .then((res) => {
          showToast(res.dedup ? '该产出已在素材库中' : `已存入素材库：${res.title || label}`, 'ok');
        })
        .catch((err) => {
          showToast(`存入素材库失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        })
        .finally(() => {
          btn.disabled = false;
        });
    });
    bar.querySelector<HTMLButtonElement>('#pr-wf-tray-inline')?.addEventListener('click', (ev) => {
      const btn = ev.currentTarget as HTMLButtonElement;
      const targetNode = (pr.def?.nodes ?? []).slice().reverse().find((n) => n.id)?.id ?? '';
      btn.disabled = true;
      void savePipelineOutputToTray({
        run_id: pr.runId!,
        pipe_id: pr.pipeId,
        node_id: targetNode,
        port,
        fallbackTitle: label,
      })
        .then((res) => {
          showToast(`已放入创作篮：${res.title}`, 'ok');
        })
        .catch((err) => {
          showToast(`放入创作篮失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        })
        .finally(() => {
          btn.disabled = false;
        });
    });
  }
}

let observed = false;
// S4：配方墙只挂一次；预检卡按「流水线 id + 绑定 mids」重挂（切管线或换绑素材都要
// 换预检——2026-12-10 真浏览器走查判例：只看 id 会在「同配方重送不同素材」时留旧卡）
let recipesMounted = false, phase1Bound = false, preflightKey = '';
let preflightHandle: { destroy(): void } | null = null;

/** 清单态挂官方配方卡墙，画布态挂透明预检卡；失败静默（路由未接线时经典体验零回归）。 */
function mountPhase1Views(): void {
  const pick = document.getElementById('pr-pick');
  const flow = document.getElementById('pr-flow');
  if (!pick || !flow) return;
  if (!pick.hidden && !recipesMounted) {
    recipesMounted = true;
    void loadRecipesView().then((m) => m.mountPipelineRecipes()).catch(() => undefined);
  }
  const pid = flow.hidden ? '' : readClassicPR()?.pipeId ?? '';
  const mids = activeBinding?.materialIds ?? [];
  const key = pid ? pid + '|' + mids.join(',') : '';
  if (key && key !== preflightKey) {
    preflightKey = key;
    const mount = (m: PreflightMod): void => {
      preflightHandle?.destroy();
      preflightHandle = m.mountPipelinePreflight(mids);
    };
    void loadPreflightView().then(mount).catch(() => undefined);
  }
  if (phase1Bound || typeof MutationObserver === 'undefined') return;
  phase1Bound = true;
  // 两形态互斥切换由经典 prPaint 翻转 hidden 实现——每次翻转补齐对应块
  const obs = new MutationObserver(() => mountPhase1Views());
  obs.observe(pick, { attributes: true, attributeFilter: ['hidden'] });
  obs.observe(flow, { attributes: true, attributeFilter: ['hidden'] });
}

export function mountPipelineBridge(): void {
  const inbound = resolveBindingFromUrl();
  if (inbound) {
    activeBinding = inbound;
    clearWorkflowParamsInUrl(['id']);
  }
  renderOverrideBanner();
  bindRunOverrideInterceptor();
  injectSaveMaterialButtons();
  mountPhase1Views();
  if (observed) return;
  observed = true;
  const view = document.getElementById('view-plugin-run');
  if (!view || typeof MutationObserver === 'undefined') return;
  const obs = new MutationObserver(() => {
    bindRunOverrideInterceptor();
    injectSaveMaterialButtons();
  });
  obs.observe(view, { childList: true, subtree: true });
}
