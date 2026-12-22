/**
 * Studio 2.0 Phase 1 · 透明预检卡的**纯渲染域**（Lane 3 / S4，正典 §4.2-2①）。
 *
 * 从 `pipeline_preflight.ts` 拆出（正典单文件 ≤300 行；同 `material_pipeline_picker`
 * 拆分先例）。输入=预检载荷 + 交互回调，输出=预检卡子节点；不持有状态、
 * 不发请求、不读 localStorage——挂载与状态归 `pipeline_preflight.ts`。
 *
 * 全部动态文本走 `textContent`（零 innerHTML 注入）。
 */
import type { PlxEl, RecipesDoc } from './pipeline_recipes_view';
import {
  computeLabel,
  inputCheckLabel,
  routingTargetsLabel,
  type PreflightPayload,
} from './pipeline_preflight_types';

export function mk(doc: RecipesDoc, tag: string, cls = '', text = ''): PlxEl {
  const node = doc.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
}

export function button(
  doc: RecipesDoc,
  cls: string,
  text: string,
  attr: string,
  value: string,
): PlxEl {
  const btn = mk(doc, 'button', cls, text);
  btn.setAttribute('type', 'button');
  btn.setAttribute(attr, value);
  return btn;
}

/** 明细区：兼容/跳过逐条 + 执行说明（正典 §2.2 `input_check` 全字段）。 */
export function renderDetail(doc: RecipesDoc, pf: PreflightPayload): PlxEl {
  const box = mk(doc, 'div', 'ms-plx-pf-detail');
  const note = String(pf.input_check?.execution_note ?? '');
  if (note) box.appendChild(mk(doc, 'p', 'ms-plx-pf-note', note));
  for (const item of pf.input_check?.compatible ?? []) {
    const ext = item.ext ? `（${item.ext}）` : '';
    box.appendChild(mk(doc, 'p', 'ms-plx-pf-item is-compat', `✓ ${item.title || item.id}${ext}`));
  }
  for (const item of pf.input_check?.skipped ?? []) {
    box.appendChild(
      mk(doc, 'p', 'ms-plx-pf-item is-skip', `✕ ${item.title || item.id}：${item.reason ?? '不兼容'}`),
    );
  }
  return box;
}

export interface CardHandlers {
  onToggleDetail: () => void;
  onSwitchRecipe: (recipeId: string) => void;
  onClearBinding?: () => void;
}

export interface CardState {
  payload: PreflightPayload | null;
  boundCount: number;
  detailOpen: boolean;
}

/** 预检卡整卡渲染（清空宿主后重建；`payload=null` 是加载中态）。 */
export function renderPreflightCard(
  doc: RecipesDoc,
  card: PlxEl,
  state: CardState,
  handlers: CardHandlers,
): void {
  while (card.firstChild) card.removeChild(card.firstChild);
  card.className = 'ms-plx-pf';
  const pf = state.payload;
  if (!pf) {
    card.classList.add('is-off');
    card.appendChild(mk(doc, 'p', 'ms-plx-note', '正在做运行前预检…'));
    return;
  }
  if (!pf.can_run) card.classList.add('is-blocked');

  const head = mk(doc, 'div', 'ms-plx-pf-head');
  head.appendChild(mk(doc, 'span', 'ms-plx-pf-title', '运行前透明预检'));
  head.appendChild(
    mk(
      doc,
      'span',
      `ms-plx-pf-state ${pf.can_run ? 'is-ok' : 'is-blocked'}`,
      pf.can_run ? '✓ 可以运行' : '⚠ 暂不可运行',
    ),
  );
  card.appendChild(head);

  if (state.boundCount > 0) {
    const tether = mk(doc, 'div', 'ms-plx-pf-acts');
    tether.appendChild(mk(doc, 'span', 'ms-plx-pf-facts', `已绑定上游素材 ${state.boundCount} 项`));
    const clear = button(doc, 'btn btn-ghost', '清除绑定', 'data-pf-clear', '1');
    if (handlers.onClearBinding) clear.addEventListener('click', handlers.onClearBinding);
    tether.appendChild(clear);
    card.appendChild(tether);
  }

  if (!pf.can_run && pf.block_reason) {
    card.appendChild(mk(doc, 'p', 'ms-plx-pf-block', String(pf.block_reason)));
  }
  const checkLabel = inputCheckLabel(pf);
  if (checkLabel) card.appendChild(mk(doc, 'p', 'ms-plx-pf-label', checkLabel));
  card.appendChild(mk(doc, 'p', 'ms-plx-pf-facts', computeLabel(pf)));
  const targets = routingTargetsLabel(pf);
  if (targets) card.appendChild(mk(doc, 'p', 'ms-plx-pf-facts', targets));
  if (pf.compute?.uses_ai && pf.compute.ai_configured === false) {
    card.appendChild(
      mk(
        doc,
        'p',
        'ms-plx-pf-note',
        '文本对话模型尚未配置：可先去 #settings 配置，或接受插件自身的确定性降级路径。',
      ),
    );  }
  if (pf.safety?.note) card.appendChild(mk(doc, 'p', 'ms-plx-pf-note', String(pf.safety.note)));

  const acts = mk(doc, 'div', 'ms-plx-pf-acts');
  const detailBtn = button(
    doc,
    'btn btn-ghost',
    state.detailOpen ? '收起核对明细' : '核对输入明细',
    'data-pf-detail',
    '1',
  );
  detailBtn.addEventListener('click', handlers.onToggleDetail);
  acts.appendChild(detailBtn);
  for (const rid of (pf.suggested_recipes ?? []).slice(0, 3)) {
    const sw = button(doc, 'btn', `改用「${rid}」`, 'data-pf-switch', rid);
    sw.addEventListener('click', () => handlers.onSwitchRecipe(rid));
    acts.appendChild(sw);
  }
  card.appendChild(acts);

  if (state.detailOpen) card.appendChild(renderDetail(doc, pf));
}
