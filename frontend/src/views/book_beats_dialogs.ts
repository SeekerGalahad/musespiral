/**
 * book_beats 右栏场景面板与对话框（从 book_beats.ts 拆出，Wave 3 ≤ 500L 治理）。
 */

import { el as elBase, qs } from '../core/dom';
import {
  budgetPct,
  layerName,
  layerNote,
  slopBadge,
  sumLayerChars,
  type ChecksView,
  type ContextView,
  type ContractReport,
  type SceneSpanView,
} from './book_beats_model';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 右栏「场景与上下文」页签（04 §4.4 首行：场景卡/预算条/分层清单/已隔离/按钮） ──

export interface ScenePanelState {
  scenes: SceneSpanView[];
  currentSid: string;
  ctx: ContextView | null;
  ctxState: 'loading' | 'ok' | 'err';
  ctxError: string;
}

export interface ScenePanelActions {
  onEditScene: (scene: SceneSpanView) => void;
  onRefreshContext: () => void;
  onShowFullPrompt: () => void;
}

/** 页签体整体重绘（book_desk 在 renderBookPanel 之后以本函数替换 scene 页签内容）。 */
export function renderScenePanelBody(
  body: HTMLElement,
  st: ScenePanelState,
  actions: ScenePanelActions,
): void {
  body.innerHTML = '';
  body.setAttribute('aria-label', '场景与上下文');
  const scene = st.scenes.find((s) => s.sid === st.currentSid) || null;

  const card = el('div', { className: 'bk-card bk-scene-card' });
  card.appendChild(el('h3', {}, scene ? `场景 ${scene.sid}${scene.attrs.title ? ` · ${scene.attrs.title}` : ''}` : '场景'));
  if (!scene) {
    card.appendChild(
      el(
        'p',
        { className: 'bk-panel-note' },
        '本章还没有场景围栏（<!-- ms:scene s01 … -->）。围栏给出视角与在场，是上下文装配与 POV 防火墙的判据。',
      ),
    );
  } else {
    const kv = el('dl', { className: 'bk-kv' });
    const rows: Array<[string, string]> = [
      ['视角', scene.attrs.pov || '—'],
      ['在场', scene.attrs.present || '—'],
      ['地点', scene.attrs.place || '—'],
      ['时间', scene.attrs.time || '—'],
    ];
    for (const [k, v] of rows) {
      kv.appendChild(el('dt', {}, k));
      kv.appendChild(el('dd', {}, v));
    }
    card.appendChild(kv);
    const edit = el('button', { className: 'btn btn-sm', type: 'button' }, '编辑');
    edit.title = '改的是正文里的场景围栏行，改完照常自动保存';
    edit.addEventListener('click', () => actions.onEditScene(scene));
    card.appendChild(edit);
  }
  body.appendChild(card);

  const prev = el('div', { className: 'bk-card' });
  prev.appendChild(el('h3', {}, '将发给模型的上下文'));
  if (st.ctxState === 'loading') {
    for (const s of ['w45', 'w70', 'w90', 'w45']) {
      prev.appendChild(el('div', { className: `skel-line ${s}`, 'aria-hidden': 'true' }));
    }
    body.appendChild(prev);
    return;
  }
  if (st.ctxState === 'err') {
    const row = el('p', { className: 'bk-panel-note' }, `预览失败：${st.ctxError || '未知错误'}（不影响写作）`);
    const retry = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
    retry.addEventListener('click', () => actions.onRefreshContext());
    row.appendChild(retry);
    prev.appendChild(row);
    body.appendChild(prev);
    return;
  }
  const ctx = st.ctx;
  if (!ctx) {
    prev.appendChild(el('p', { className: 'bk-panel-note' }, '还没有预览数据。'));
    body.appendChild(prev);
    return;
  }
  const rows = ctx.manifest.layers || [];
  const used = sumLayerChars(rows);
  const budget = Number(ctx.manifest.budget) || 0;
  const pct = budgetPct(used, budget);
  const barwrap = el('div', { className: 'bk-budget' });
  const bar = el('div', {
    className: 'bar',
    role: 'img',
    'aria-label': `上下文已用 ${used.toLocaleString('zh-CN')} 字，预算 ${budget.toLocaleString('zh-CN')} 字`,
  });
  bar.appendChild(el('span', { style: `width:${pct}%` }));
  barwrap.appendChild(bar);
  barwrap.appendChild(
    el('span', { className: 'bk-budget-n num' }, `${used.toLocaleString('zh-CN')} / ${budget.toLocaleString('zh-CN')} 字`),
  );
  if (ctx.manifest.overflow) {
    barwrap.appendChild(el('span', { className: 'badge badge-warn' }, '超预算：弹性层已压到最低'));
  }
  prev.appendChild(barwrap);
  const list = el('ul', { className: 'bk-layer-list' });
  for (const row of rows) {
    const li = el('li', { className: 'bk-layer-row' });
    li.appendChild(el('span', { className: 'bk-layer-name' }, layerName(row.name)));
    li.appendChild(el('span', { className: 'bk-layer-used num' }, `${Number(row.used).toLocaleString('zh-CN')} 字`));
    li.appendChild(el('span', { className: 'bk-layer-note' }, layerNote(row.name, row, ctx.manifest.layer_status[row.name])));
    list.appendChild(li);
  }
  prev.appendChild(list);
  const excluded = ctx.manifest.excluded_secrets || {};
  const exclCount = Number(excluded.count) || 0;
  if (exclCount > 0) {
    const holders = Array.isArray(excluded.holders) ? excluded.holders.filter(Boolean) : [];
    prev.appendChild(
      el(
        'p',
        { className: 'bk-panel-note' },
        `因视角被隔离：${exclCount} 条${holders.length ? `（${holders.join('、')}知道，但这一场的视角不知道）` : ''}`,
      ),
    );
  }
  const foot = el('div', { className: 'bk-panel-actions' });
  const refresh = el('button', { className: 'btn btn-sm', type: 'button' }, '刷新预览');
  refresh.addEventListener('click', () => actions.onRefreshContext());
  const full = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '看完整提示词');
  full.addEventListener('click', () => actions.onShowFullPrompt());
  foot.appendChild(refresh);
  foot.appendChild(full);
  prev.appendChild(foot);
  body.appendChild(prev);
}

// ── 对话框（渲染进 book_desk 的 hosts.dialog；焦点默认落在安全项） ──────

function dlgBackdrop(dialogHost: HTMLElement, title: string, wide: boolean): HTMLDivElement {
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: `bk-dlg${wide ? ' bk-dlg-wide' : ''}`,
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bk-dlg-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, title));
  backdrop.appendChild(dlg);
  dialogHost.innerHTML = '';
  dialogHost.appendChild(backdrop);
  const prevFocus = document.activeElement as HTMLElement | null;
  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Escape') {
      kev.preventDefault();
      close();
    } else if (kev.key === 'Tab') {
      const f = Array.from(
        dlg.querySelectorAll('button,input,select,textarea,[href]'),
      ).filter((x) => !(x as HTMLButtonElement).disabled && (x as HTMLElement).offsetParent !== null) as HTMLElement[];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      if (kev.shiftKey && i <= 0) {
        kev.preventDefault();
        f[f.length - 1].focus();
      } else if (!kev.shiftKey && (i < 0 || i === f.length - 1)) {
        kev.preventDefault();
        f[0].focus();
      }
    }
  });
  dlg.dataset.close = '1';
  (dlg as unknown as { __close: () => void }).__close = close;
  return dlg;
}

export function dlgClose(dlg: HTMLDivElement): void {
  (dlg as unknown as { __close?: () => void }).__close?.();
}

/** 对照采纳宽对话框：左「现在（上一段结尾）」右「采纳后新增一段」(<ins>)。 */
export function openAdoptDialog(
  dialogHost: HTMLElement,
  payload: {
    bid: string;
    leftText: string;
    candText: string;
    report: ContractReport;
    checks: ChecksView;
    onConfirm: () => void;
  },
): void {
  const dlg = dlgBackdrop(dialogHost, `对照采纳 · ${payload.bid}`, true);
  const cols = el('div', { className: 'bk-adopt-cols' });
  const left = el('div', { className: 'bk-adopt-col' });
  left.appendChild(el('h3', {}, '现在（上一段结尾）'));
  left.appendChild(el('pre', { className: 'bk-adopt-pre' }, payload.leftText));
  const right = el('div', { className: 'bk-adopt-col' });
  right.appendChild(el('h3', {}, '采纳后新增一段'));
  const pre2 = el('pre', { className: 'bk-adopt-pre' });
  pre2.appendChild(el('ins', {}, payload.candText));
  right.appendChild(pre2);
  cols.appendChild(left);
  cols.appendChild(right);
  dlg.appendChild(cols);
  const line = el('p', { className: 'bk-adopt-checks' });
  line.appendChild(
    document.createTextNode(
      payload.report.ok
        ? `契约检查 ${payload.report.passed}/${payload.report.total} 通过 · ${slopBadge(payload.checks)}`
        : `契约检查 ${payload.report.passed}/${payload.report.total}：${payload.report.fails.join('；')}`,
    ),
  );
  dlg.appendChild(line);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '再想想');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '采纳这一段');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    dlgClose(dlg);
    payload.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

/** 「看完整提示词」只读弹层：原样显示将发送的上下文文本。 */
export function openFullPromptDialog(dialogHost: HTMLElement, text: string): void {
  const dlg = dlgBackdrop(dialogHost, '看完整提示词', true);
  dlg.appendChild(
    el('p', { className: 'bk-prompt-note' }, '下面是把这一场的设定与已写正文原样发给模型的内容（扩写请求的第 ① 节；每次扩写照此发送）。'),
  );
  dlg.appendChild(el('pre', { className: 'bk-prompt-pre' }, text));
  const foot = el('div', { className: 'bk-dlg-foot' });
  const close = el('button', { className: 'btn', type: 'button' }, '关闭');
  close.addEventListener('click', () => dlgClose(dlg));
  foot.appendChild(close);
  dlg.appendChild(foot);
  close.focus();
}

/** 场景卡「编辑」：改的是围栏行；attrs 之外的键原样保留。 */
export function openSceneEditDialog(
  dialogHost: HTMLElement,
  payload: {
    scene: SceneSpanView;
    onConfirm: (sid: string, attrs: Record<string, string>) => void;
  },
): void {
  const dlg = dlgBackdrop(dialogHost, `编辑场景 ${payload.scene.sid}`, false);
  const fields: Array<{ key: string; label: string; hint: string }> = [
    { key: 'pov', label: '视角', hint: '实体 id（如 lin_wan）；也是 POV 防火墙的判据' },
    { key: 'present', label: '在场', hint: '空格分隔的实体 id 列表' },
    { key: 'place', label: '地点', hint: '地点实体 id' },
    { key: 'time', label: '时间', hint: '故事内时间标记（自由文本）' },
  ];
  for (const f of fields) {
    const wrap = el('div', { className: 'bk-field' });
    const input = el('input', { className: 'input', id: `bk-scene-${f.key}`, type: 'text' });
    input.value = payload.scene.attrs[f.key] || '';
    wrap.appendChild(el('label', { for: `bk-scene-${f.key}` }, f.label));
    wrap.appendChild(input);
    wrap.appendChild(el('p', { className: 'hint' }, f.hint));
    dlg.appendChild(wrap);
  }
  dlg.appendChild(el('p', { className: 'hint' }, '改动写回场景围栏行（正文里的 <!-- ms:scene … -->），随后照常自动保存。'));
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存改动');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    const attrs: Record<string, string> = { ...payload.scene.attrs };
    for (const f of fields) {
      const input = qs<HTMLInputElement>(`#bk-scene-${f.key}`, dlg);
      const v = (input && input.value ? input.value : '').trim();
      if (v) attrs[f.key] = v;
      else delete attrs[f.key];
    }
    dlgClose(dlg);
    payload.onConfirm(payload.scene.sid, attrs);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}
