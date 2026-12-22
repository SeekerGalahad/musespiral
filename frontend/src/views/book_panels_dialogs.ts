/**
 * #book 右栏对话框（#4 定稿前检查 / #5 重开影响分析 + 伏笔/实体编辑）。
 * 对话框默认焦点落取消/安全项（04 §4.5 共同规则）。
 */

import { qs } from '../core/dom';
import {
  el,
  type CheckRow,
  type CodexCardView,
  type HookView,
} from './book_panels_types';

function dlgBackdrop(dialogHost: HTMLElement, title: string): HTMLDivElement {
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg',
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
  (dlg as unknown as { __close: () => void }).__close = close;
  return dlg;
}

export function dlgClose(dlg: HTMLDivElement): void {
  (dlg as unknown as { __close?: () => void }).__close?.();
}

function checkRowEl(row: CheckRow): HTMLElement {
  const el2 = el('div', { className: 'bk-check', 'data-k': row.k });
  el2.appendChild(el('span', { className: 'bk-check-ico', 'aria-hidden': 'true' }, row.k === 'ok' ? '✓' : row.k === 'warn' ? '!' : '✕'));
  const t = el('div', { className: 'bk-check-t' });
  t.appendChild(el('strong', {}, row.title));
  if (row.note) t.appendChild(el('small', {}, row.note));
  el2.appendChild(t);
  return el2;
}

/** #4 定稿前检查（04 §4.5）：三态行 +「定稿会做三件事…」说明；阻塞时主按钮禁用。 */
export function openFinalizeDialog(
  dialogHost: HTMLElement,
  payload: { title: string; rows: CheckRow[]; busy?: boolean; onConfirm: () => void },
): void {
  const dlg = dlgBackdrop(dialogHost, payload.title);
  for (const row of payload.rows) dlg.appendChild(checkRowEl(row));
  dlg.appendChild(
    el(
      'p',
      { className: 'bk-dlg-note' },
      '定稿会做三件事：锁定正文、存一份快照、让模型读一遍正文并提出设定变更。最后一步用 1 次 AI 调用，结果只是提案。',
    ),
  );
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '再想想');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '定稿并锁定');
  const blocked = payload.rows.some((r) => r.k === 'error');
  if (blocked) {
    ok.disabled = true;
    ok.title = '预检有阻塞项（红叉行），处理后再定稿';
  }
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    dlgClose(dlg);
    payload.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）
}

/** #5 重开影响分析：GET reopen/impact 的六类 → 有数据的行；说明「重开前自动存快照」。 */
export function openReopenDialog(
  dialogHost: HTMLElement,
  payload: { title: string; rows: CheckRow[]; loading?: boolean; onConfirm: () => void },
): void {
  const dlg = dlgBackdrop(dialogHost, payload.title);
  dlg.appendChild(
    el('p', {}, '重开后这一章回到「修改中」。下面这些是从它长出来的，改了正文它们可能就不再成立：'),
  );
  if (payload.loading) {
    dlg.appendChild(el('p', { className: 'bk-dlg-note' }, '正在统计影响（零费用）…'));
  } else {
    for (const row of payload.rows) dlg.appendChild(checkRowEl(row));
  }
  dlg.appendChild(
    el('p', { className: 'bk-dlg-note' }, '重开前自动存快照。再定稿时只对改动的段落重新抽取。'),
  );
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '先不改');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '重开');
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

function textField(dlg: HTMLElement, id: string, label: string, value: string, hint: string, type = 'text'): void {
  const wrap = el('div', { className: 'bk-field' });
  const input = el('input', { className: 'input', id, type });
  input.value = value;
  wrap.appendChild(el('label', { for: id }, label));
  wrap.appendChild(input);
  wrap.appendChild(el('p', { className: 'hint' }, hint));
  dlg.appendChild(wrap);
}

function fieldVal(dlg: HTMLElement, id: string): string {
  const input = qs<HTMLInputElement>(`#${id}`, dlg);
  return input ? input.value.trim() : '';
}

/** 伏笔「编辑」→ hooks/save（请求不带 events——服务端保留既有事件）。 */
export function openHookEditDialog(
  dialogHost: HTMLElement,
  payload: { hook: HookView; onSave: (hook: Record<string, unknown>) => void },
): void {
  const h = payload.hook;
  const dlg = dlgBackdrop(dialogHost, `编辑伏笔 ${h.id}`);
  textField(dlg, 'bk-hk-title', '标题', h.title || '', '伏笔的名字（告警文案里显示）');
  textField(dlg, 'bk-hk-summary', '摘要', h.summary || '', '一句话说明这条线是什么');
  textField(dlg, 'bk-hk-target', '预计回收章', h.target_chapter_index === null || h.target_chapter_index === undefined ? '' : String(Number(h.target_chapter_index) + 1), '1 基章号（0 基 +1 显示）；留空 = 未设回收章', 'number');
  textField(dlg, 'bk-hk-trigger', '触发事件', h.trigger || '', '回收时会发生什么（CFPG trigger）');
  textField(dlg, 'bk-hk-imp', '推论', h.implications || '', '这条线索暗示的事实（Implications）');
  textField(dlg, 'bk-hk-linked', '关联实体', (h.linked_entities || []).join(' '), '空格分隔的实体 id');
  const stWrap = el('div', { className: 'bk-field' });
  const stSel = el('select', { className: 'input', id: 'bk-hk-status' });
  for (const [v, label] of [['open', '进行中'], ['resolved', '已回收'], ['dropped', '显式放弃']] as Array<[string, string]>) {
    const opt = el('option', { value: v }, label);
    if (h.status === v) opt.selected = true;
    stSel.appendChild(opt);
  }
  stWrap.appendChild(el('label', { for: 'bk-hk-status' }, '宿主状态'));
  stWrap.appendChild(stSel);
  stWrap.appendChild(el('p', { className: 'hint' }, 'dropped 压过一切自动判定；resolved 需通过五项校验，否则显示「回收存疑」。'));
  dlg.appendChild(stWrap);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    const targetRaw = fieldVal(dlg, 'bk-hk-target');
    const hook: Record<string, unknown> = {
      id: h.id,
      title: fieldVal(dlg, 'bk-hk-title') || h.id,
      summary: fieldVal(dlg, 'bk-hk-summary'),
      priority: Number(h.priority) || 2,
      status: (qs<HTMLSelectElement>('#bk-hk-status', dlg) as HTMLSelectElement).value,
      trigger: fieldVal(dlg, 'bk-hk-trigger'),
      implications: fieldVal(dlg, 'bk-hk-imp'),
      linked_entities: fieldVal(dlg, 'bk-hk-linked').split(/\s+/).filter(Boolean),
      exempt: h.exempt || [],
    };
    // planted / plot 原样带走：宿主记录的唯一真值不能在「编辑元数据」时丢掉；
    // events 故意不传（服务端保留既有事件列表，见 hooks_service.save_hook）。
    if (h.planted) hook.planted = h.planted;
    if (h.plot) hook.plot = h.plot;
    if (targetRaw) {
      const n = Number(targetRaw);
      if (Number.isFinite(n) && n >= 1) hook.target_chapter_index = n - 1;
    }
    dlgClose(dlg);
    payload.onSave(hook);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

/** 实体卡「编辑」→ codex/save（base_revision 乐观锁由 book_desk 传）；可删（codex/delete）。 */
export function openEntityEditDialog(
  dialogHost: HTMLElement,
  payload: { card: CodexCardView; onSave: (card: Record<string, unknown>) => void; onDelete?: () => void },
): void {
  const c = payload.card;
  const dlg = dlgBackdrop(dialogHost, `编辑 ${c.name || c.id}`);
  textField(dlg, 'bk-ent-name', '名称', c.name || '', '实体的正名（别名命中用它和别名表）');
  textField(dlg, 'bk-ent-alias', '别名', (c.aliases || []).join('、'), '逗号分隔；别名命中进上下文与审计');
  textField(dlg, 'bk-ent-imp', '重要度', String(c.importance ?? 3), '1（最重要）– 5；影响排序与降级顺序', 'number');
  textField(dlg, 'bk-ent-lock', '禁写词', (c.lock_words || []).join('、'), '这些词不允许出现在候选稿里（如未揭露的真名）');
  const bodyWrap = el('div', { className: 'bk-field' });
  const ta = el('textarea', { className: 'input', id: 'bk-ent-body', rows: '4' });
  ta.value = c.body || '';
  bodyWrap.appendChild(el('label', { for: 'bk-ent-body' }, '补充描述（AI 可见）'));
  bodyWrap.appendChild(ta);
  bodyWrap.appendChild(el('p', { className: 'hint' }, '自由正文；作者研究笔记请写在卡片的 notes，不进上下文。'));
  dlg.appendChild(bodyWrap);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  if (payload.onDelete) {
    // 两段式删除：第一下只arm（标签变「确认删除」），第二下才真删（防回车误触）
    const del = el('button', { className: 'btn btn-ghost', type: 'button' }, '删除这张卡');
    del.addEventListener('click', () => {
      if (del.dataset.armed === '1') {
        dlgClose(dlg);
        payload.onDelete?.();
        return;
      }
      del.dataset.armed = '1';
      del.textContent = '确认删除（不可撤销）';
      del.classList.remove('btn-ghost');
    });
    foot.appendChild(del);
  }
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存改动');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    // 只回传卡片的具名头键：GET 的 path / mentions 是读面字段，混进 card 会被
    // card_from_yaml 收进 extra 写进卡片 YAML（污染 round-trip）
    const impRaw = Number(fieldVal(dlg, 'bk-ent-imp'));
    const importance = Number.isFinite(impRaw) ? Math.max(1, Math.min(5, Math.round(impRaw))) : 3;
    const card: Record<string, unknown> = {
      id: c.id,
      type: c.type,
      name: fieldVal(dlg, 'bk-ent-name') || c.id,
      aliases: fieldVal(dlg, 'bk-ent-alias').split(/[、,，]/).map((s) => s.trim()).filter(Boolean),
      include: c.include,
      importance,
      lock_words: fieldVal(dlg, 'bk-ent-lock').split(/[、,，]/).map((s) => s.trim()).filter(Boolean),
      notes: c.notes || '',
      fields: c.fields || {},
      progressions: c.progressions || [],
      portraits: c.portraits || [],
      revision: Number(c.revision) || 0,
      body: (qs<HTMLTextAreaElement>('#bk-ent-body', dlg) as HTMLTextAreaElement).value,
    };
    dlgClose(dlg);
    payload.onSave(card);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}
