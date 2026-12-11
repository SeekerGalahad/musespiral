/**
 * Studio 2.0 Phase 1 · 「人话画布」节点卡渲染（Lane 3 / S4，正典 §4.2-2③）。
 *
 * 从 `pipeline_preflight.ts` 拆出的纯渲染域（正典单文件 ≤300 行；与
 * `material_pipeline_picker.ts` 同款拆分先例）。输入是预检载荷的
 * `nodes_display`（display_title / plain_desc / uses_ai / ports_raw），
 * 输出「人话标题 + 算力徽章」节点卡；端口契约只在「工程详情」开启时出现。
 *
 * 全部动态文本走 `textContent`（零 innerHTML 注入）。纯函数 + 一个写 DOM 的
 * `renderNodeCards`；不持有状态、不发请求。
 */
import type { PlxEl, RecipesDoc } from './pipeline_recipes_view';
import type { PreflightNode, PreflightPayload } from './pipeline_preflight_types';

export interface NodeStatus {
  status?: string;
}

const STATUS_TEXT: Record<string, string> = {
  ok: '完成',
  failed: '失败',
  cancelled: '已取消',
  running: '运行中',
};

export function nodeStatusText(step?: NodeStatus | null): string {
  const st = String(step?.status ?? '');
  return STATUS_TEXT[st] ?? '';
}

function mk(doc: RecipesDoc, tag: string, cls = '', text = ''): PlxEl {
  const node = doc.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
}

export function nodeCostLabel(node: PreflightNode): string {
  return node.uses_ai ? 'AI 推理' : '本地免费';
}

/** 单个节点卡（status 来自经典运行态 PR.steps，驱动「完成/失败」小字）。 */
export function renderNodeCard(
  doc: RecipesDoc,
  node: PreflightNode,
  detailOpen: boolean,
  statusText = '',
): PlxEl {
  const li = mk(doc, 'li', `ms-plx-node ${node.uses_ai ? 'is-ai' : 'is-local'}`);
  li.appendChild(mk(doc, 'span', 'ms-plx-node-no', String(node.step_no)));
  const body = mk(doc, 'div', 'ms-plx-node-body');

  const title = mk(doc, 'p', 'ms-plx-node-title', String(node.display_title || node.plugin_id));
  title.appendChild(
    mk(doc, 'span', `ms-plx-chip ${node.uses_ai ? 'is-ai' : 'is-local'}`, nodeCostLabel(node)),
  );
  if (statusText) title.appendChild(mk(doc, 'span', 'ms-plx-chip is-quiet', statusText));
  body.appendChild(title);

  if (node.plain_desc) body.appendChild(mk(doc, 'p', 'ms-plx-node-desc', String(node.plain_desc)));
  if (node.accepts_summary) {
    body.appendChild(mk(doc, 'p', 'ms-plx-node-accepts', `输入：${node.accepts_summary}`));
  }
  if (detailOpen) {
    body.appendChild(
      mk(doc, 'p', 'ms-plx-ports', `${node.plugin_id} · ${String(node.ports_raw ?? '')}`),
    );
    if (node.uses_ai) {
      body.appendChild(
        mk(doc, 'p', 'ms-plx-node-accepts', `调用档案：${node.routed_profile || '（默认档案）'}`),
      );
    }
  }
  li.appendChild(body);
  return li;
}

/** 整条链的人话卡（替换经典节点条；状态徽章随经典运行态刷新）。 */
export function renderNodeCards(
  doc: RecipesDoc,
  flow: PlxEl,
  payload: PreflightPayload,
  detailOpen: boolean,
  onToggleDetail: () => void,
  statusOf: (id: string) => string = () => '',
): PlxEl | null {
  const nodes = payload.nodes_display ?? [];
  if (!nodes.length) return null;
  const wrap = mk(doc, 'div', 'ms-plx-nodes-wrap');
  wrap.setAttribute('data-ms-plx-nodes', '1');

  const bar = mk(doc, 'div', 'ms-plx-eng-bar');
  const eng = mk(doc, 'button', 'btn btn-ghost ms-plx-eng', detailOpen ? '工程详情 ▲' : '工程详情 ▼');
  eng.setAttribute('type', 'button');
  eng.setAttribute('data-plx-eng', '1');
  eng.addEventListener('click', onToggleDetail);
  bar.appendChild(eng);
  wrap.appendChild(bar);

  const list = mk(doc, 'ol', 'ms-plx-nodes');
  for (const node of nodes) {
    list.appendChild(renderNodeCard(doc, node, detailOpen, statusOf(String(node.id))));
  }
  wrap.appendChild(list);

  while (flow.firstChild) flow.removeChild(flow.firstChild);
  flow.appendChild(wrap);
  return wrap;
}
