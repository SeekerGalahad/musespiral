/**
 * Studio 2.0 Phase 1 · 流水线「运行前透明预检卡」（Lane 3 / S4，正典 §4.2-2①②）。
 *
 * 画布态（`#plugin-pipeline?id=<pid>` 别名入 `#plugin-run`）三件事：
 *  ① 把原单行蓝条升级为透明预检卡，消费 `GET /api/pipelines/preflight`：
 *     可展开核对兼容/跳过素材明细、AI 调用次数与目标档案、数据安全声明；
 *  ② 按 `can_run` 控制 `#pr-run-btn` 禁用态与非警示配色，0 兼容时列出
 *     `suggested_recipes` 一键切换；
 *  ③ 把画布节点重绘为「人话标题 + 算力徽章」，端口契约默认折叠进
 *     「工程详情」开关（渲染域在 `pipeline_node_cards.ts`）。
 *
 * 卡片本体渲染在 `pipeline_preflight_card.ts`、纯函数面在
 * `pipeline_preflight_types.ts`——本文件只做挂载/生命周期/取数。
 * 全部动态文本走 `textContent`（零 innerHTML 注入）。预检路由未接线（S5 之前）
 * 或后端不可用时静默退回经典画布，绝不阻断既有运行路径。
 * 接线归属 Integrator 收口单元：本文件只被 `pipeline_bridge.ts` 动态
 * `import('./pipeline_preflight')`（懒 chunk，`app.js` +0 B）。
 */
import { getJSON } from '../core/api';
import { renderNodeCards } from './pipeline_node_cards';
import { renderPreflightCard } from './pipeline_preflight_card';
import {
  pipelineIdFromHash,
  preflightPath,
  readDetailOpen,
  runButtonState,
  safeStorage,
  storeDetailOpen,
  type PreflightPayload,
  type PreflightStorage,
} from './pipeline_preflight_types';
import type { PlxEl, RecipesDoc } from './pipeline_recipes_view';
import './pipeline_ux.css';

export * from './pipeline_preflight_types';

export const PREFLIGHT_HOST_ID = 'ms-plx-pf';

export interface PreflightDeps {
  get?: (path: string) => Promise<unknown>;
  doc?: RecipesDoc;
  storage?: PreflightStorage | null;
  navigate?: (hash: string) => void;
  onClearBinding?: () => void;
  /** 经典运行态步骤（`PR.steps`）——节点卡「完成/失败」小字的来源。 */
  steps?: () => Array<{ step?: string; status?: string }>;
}

export interface PreflightHandle {
  refresh(materialIds?: string[]): void;
  destroy(): void;
}

interface ClassicPR {
  pipeId?: string;
  mode?: string;
  status?: string;
}

function readPR(): ClassicPR {
  if (typeof window === 'undefined') return {};
  return ((window as unknown as { PR?: ClassicPR }).PR ?? {}) as ClassicPR;
}

/** 挂载预检卡 + 人话节点卡。`materialIds` 为上游绑定素材（可空）。 */
export function mountPipelinePreflight(
  materialIds: string[] = [],
  deps: PreflightDeps = {},
): PreflightHandle | null {
  const doc = deps.doc ?? (document as unknown as RecipesDoc);
  const get = deps.get ?? ((path: string) => getJSON(path));
  const storage = deps.storage === undefined ? safeStorage() : deps.storage;
  const navigate =
    deps.navigate ??
    ((hash: string) => {
      if (typeof window !== 'undefined') window.location.hash = hash;
    });
  const stepsOf = deps.steps ?? defaultSteps;

  const flow = doc.getElementById('pr-flow');
  const parent = flow?.parentElement;
  if (!flow || !parent) return null;

  const card = doc.getElementById(PREFLIGHT_HOST_ID) ?? doc.createElement('section');
  if (!doc.getElementById(PREFLIGHT_HOST_ID)) {
    card.className = 'ms-plx-pf';
    card.setAttribute('id', PREFLIGHT_HOST_ID);
    parent.insertBefore(card, flow);
  }

  let ticket = 0;
  let payload: PreflightPayload | null = null;
  let bound = materialIds.filter(Boolean);
  let detailOpen = readDetailOpen(storage);
  let engOpen = detailOpen;
  let userToggledEng = false;
  let disposed = false;
  let rendering = false;

  const statusOf = (id: string): string => {
    const st = String(stepsOf().find((s) => String(s.step) === id)?.status ?? '');
    return st === 'ok' ? '完成' : st === 'failed' ? '失败' : st === 'cancelled' ? '已取消' : '';
  };

  const syncRunBtn = (): void => {
    const btn = doc.getElementById('pr-run-btn');
    if (!btn || !payload) return;
    // 运行中/排队中归经典壳管：预检不抢它的 disabled（防观察器把运行中的按钮放开）
    if (['running', 'queued'].includes(String(readPR().status ?? ''))) {
      btn.classList.remove('ms-plx-run-blocked');
      return;
    }
    const state = runButtonState(payload);
    if (state.disabled !== btn.disabled) btn.disabled = state.disabled;
    btn.classList.toggle('ms-plx-run-blocked', state.disabled);
    btn.setAttribute('title', state.title);
    // 文案随预检态切换；运行中/完成态由经典壳写回，只在文案仍是自家两值时改写
    if (btn.textContent === '运行' || btn.textContent === '暂不可运行') {
      btn.textContent = state.label;
    }
  };

  const renderCard = (): void => {
    renderPreflightCard(
      doc,
      card,
      { payload, boundCount: bound.length, detailOpen },
      {
        onToggleDetail: (): void => {
          detailOpen = !detailOpen;
          engOpen = detailOpen;
          userToggledEng = true;
          storeDetailOpen(detailOpen, storage);
          renderCard();
          applyNodes(true);
        },
        onSwitchRecipe: (rid: string): void => {
          navigate(`#plugin-run?id=${encodeURIComponent(rid)}`);
        },
        onClearBinding: (): void => {
          bound = [];
          deps.onClearBinding?.();
          refresh();
        },
      },
    );
  };

  const applyNodes = (force = false): void => {
    if (!payload?.nodes_display?.length || flow.hidden) return;
    if (flow.firstElementChild?.getAttribute('data-ms-plx-nodes') === '1' && !force) return;
    if (rendering) return; // 自家重绘触发的观察器回调，不再递归
    rendering = true;
    try {
      renderNodeCards(doc, flow, payload, engOpen, toggleEng, statusOf);
    } finally {
      rendering = false;
    }
  };

  const toggleEng = (): void => {
    engOpen = !engOpen;
    detailOpen = engOpen;
    userToggledEng = true;
    storeDetailOpen(engOpen, storage);
    renderCard();
    applyNodes(true);
  };

  // 清单态（经典壳把 #pr-flow 藏起）：预检卡一并收起——画布专属，不占首屏
  const syncVisibility = (): void => {
    card.hidden = flow.hidden;
  };

  const refresh = (mids?: string[]): void => {
    if (mids) bound = mids.filter(Boolean);
    const hash = typeof window === 'undefined' ? '' : window.location.hash;
    const pid = readPR().pipeId || pipelineIdFromHash(hash);
    if (!pid) return;
    const myTicket = ++ticket;
    void get(preflightPath(pid, bound))
      .then((raw) => {
        if (disposed || myTicket !== ticket) return; // 过期响应丢弃（§三 Q2 守卫）
        payload = (raw ?? {}) as PreflightPayload;
        if (!userToggledEng) {
          // 不可运行态默认展开下方工程/节点详情区，方便用户直接查看配置与选择文件
          engOpen = payload.can_run === false ? true : detailOpen;
        }
        renderCard();
        syncVisibility();
        syncRunBtn();
        applyNodes(true);
      })
      .catch(() => {
        if (disposed || myTicket !== ticket) return;
        // 预检路由尚未接线（S5 之前）或后端不可用：整卡退出，经典画布原样可用
        card.remove();
      });
  };

  renderCard();
  syncVisibility();
  refresh();

  // #pr-flow 每次经典 prPaint 重写 innerHTML / 翻转 hidden → 跟随重绘（自家根跳过，幂等）
  const Observer = (globalThis as { MutationObserver?: typeof MutationObserver }).MutationObserver;
  let observer: MutationObserver | null = null;
  if (Observer) {
    observer = new Observer(() => {
      if (disposed) return;
      syncVisibility();
      applyNodes();
      syncRunBtn();
    });
    observer.observe(flow as unknown as Node, {
      childList: true,
      attributes: true,
      attributeFilter: ['hidden'],
    });
  }

  return {
    refresh,
    destroy(): void {
      disposed = true;
      observer?.disconnect();
      card.remove();
    },
  };
}

function defaultSteps(): Array<{ step?: string; status?: string }> {
  const pr = (window as unknown as { PR?: { steps?: Array<{ step?: string; status?: string }> } }).PR;
  return pr?.steps ?? [];
}
