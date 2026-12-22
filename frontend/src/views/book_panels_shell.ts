/**
 * #book 右栏页签骨架（tablist + 角标 + scene/derive 兜底）与视角审计卡。
 */

import type { BookTab } from './book_desk';
import {
  el,
  type AuditActions,
  type AuditState,
  type BookPanelOpts,
  type FaceStateBase,
} from './book_panels_types';

export const TAB_LABELS: Record<BookTab, string> = {
  scene: '本场',
  codex: '设定',
  hooks: '伏笔',
  props: '提案',
  derive: '衍生',
};

export function skeletonRows(n: number): HTMLElement[] {
  const widths = ['w45', 'w70', 'w90', 'w45'];
  const out: HTMLElement[] = [];
  for (let i = 0; i < n; i += 1) {
    // 沿外壳既有 shimmer（core.css 的 .skel-line），不另起骨架样式
    out.push(el('div', { className: `skel-line ${widths[i % widths.length]}`, 'aria-hidden': 'true' }));
  }
  return out;
}

export function faceHead(body: HTMLElement, tab: string, st: FaceStateBase, retry: () => void): boolean {
  // 返回 false = 已画出骨架/错误面，调用方直接返回
  if (st.state === 'loading' || st.state === 'idle') {
    skeletonRows(4).forEach((s) => body.appendChild(s));
    return false;
  }
  if (st.state === 'err') {
    const row = el('p', { className: 'bk-panel-note' }, `读取失败：${st.err || '未知错误'}`);
    const b = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
    b.addEventListener('click', retry);
    row.appendChild(b);
    body.appendChild(row);
    return false;
  }
  void tab;
  return true;
}

function deriveBody(deriveStale: boolean): HTMLElement {
  const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS.derive });
  const empty = el('div', { className: 'bk-empty' });
  empty.appendChild(el('h2', {}, '衍生物只从定稿章长出来'));
  empty.appendChild(
    el(
      'p',
      {},
      '定稿之后才能拆镜、出关键帧。重开一章，它的衍生物会标为过期，但不会自动重做，因为出图要花钱。',
    ),
  );
  body.appendChild(empty);
  if (deriveStale) {
    body.appendChild(el('p', { className: 'bk-panel-note' }, '这一章重开过：已有的衍生物已标为过期。'));
  }
  return body;
}

function tabBody(tab: BookTab, locked: boolean, deriveStale: boolean): HTMLElement {
  if (tab === 'derive') return deriveBody(deriveStale);
  if (tab === 'scene') {
    // scene 页签由 book_desk 以 renderScenePanelBody 替换；这里给装载骨架兜底
    const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS.scene });
    const card = el('div', { className: 'bk-card' });
    card.appendChild(el('h3', {}, '将发给模型的上下文'));
    skeletonRows(4).forEach((s) => card.appendChild(s));
    body.appendChild(card);
    return body;
  }
  // codex / hooks / props：骨架占位，book_desk 随即以 renderPanelData 整体替换
  const body = el('div', { className: 'bk-panel-body', role: 'tabpanel', 'aria-label': TAB_LABELS[tab] });
  skeletonRows(4).forEach((s) => body.appendChild(s));
  void locked;
  return body;
}

export function renderBookPanel(host: HTMLElement, opts: BookPanelOpts): void {
  // 重建 tablist 前记录焦点：若焦点在右栏页签上（点击、键盘 ←→ 或异步 loadFace/loadContext 二次重绘），
  // 挂载完成后恢复到当前选中页签，避免焦点掉到 BODY 导致键盘遍历中断，且不抢占编辑器焦点。
  const active = typeof document !== 'undefined' ? (document.activeElement as HTMLElement | null) : null;
  const hadTabFocus = !!(active && host.contains(active) && active.classList?.contains('bk-tab'));
  host.innerHTML = '';
  host.setAttribute('aria-label', '场景与设定');
  const tabs = el('div', { className: 'bk-tabs', role: 'tablist', 'aria-label': '侧面板页签' });
  const order: BookTab[] = ['scene', 'codex', 'hooks', 'props', 'derive'];
  const buttons: Record<string, HTMLElement> = {};
  order.forEach((t) => {
    const b = el('button', {
      className: 'bk-tab',
      role: 'tab',
      type: 'button',
      'data-tab': t,
    });
    b.setAttribute('aria-selected', t === opts.tab ? 'true' : 'false');
    b.tabIndex = t === opts.tab ? 0 : -1;
    b.appendChild(document.createTextNode(TAB_LABELS[t]));
    if (t === 'props' && opts.badge && opts.badge > 0) {
      b.appendChild(el('span', { className: 'bk-tab-n' }, String(opts.badge)));
    }
    b.addEventListener('click', () => {
      b.focus();
      opts.onTab(t);
    });
    buttons[t] = b;
    tabs.appendChild(b);
  });
  tabs.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key !== 'ArrowLeft' && kev.key !== 'ArrowRight') return;
    kev.preventDefault();
    const i = order.indexOf(opts.tab);
    const next = kev.key === 'ArrowRight' ? (i + 1) % order.length : (i - 1 + order.length) % order.length;
    opts.onTab(order[next]);
  });
  host.appendChild(tabs);
  host.appendChild(tabBody(opts.tab, opts.locked, !!opts.deriveStale));
  if (hadTabFocus) {
    buttons[opts.tab]?.focus();
  }
}

// ── 视角审计卡（追加进 scene 页签；04 §4.3 / 02 §5.2） ──────────────────

export function renderAuditCard(body: HTMLElement, st: AuditState, act: AuditActions): void {
  const card = el('div', { className: 'bk-card bk-audit' });
  const head = el('div', { className: 'bk-ent-head' });
  head.appendChild(el('h3', {}, '视角审计'));
  const unprotected = (st.scenes || []).filter((s) => s.unprotected);
  const noScenes = (st.scenes || []).length === 0;
  if (st.ran && !st.err) {
    let badgeCls = 'badge badge-ok';
    let badgeText = '无发现';
    if (st.findings.length) {
      badgeCls = 'badge badge-warn';
      badgeText = `${st.findings.length} 处发现`;
    } else if (noScenes || unprotected.length) {
      badgeCls = 'badge badge-warn';
      badgeText = '未设防';
    } else if (st.coverage === 0) {
      badgeCls = 'badge';
      badgeText = '无越界 · 账本 0 条';
    }
    head.appendChild(el('span', { className: badgeCls }, badgeText));
  }
  card.appendChild(head);
  if (st.running) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, '审计中（读本地正文，零费用）…'));
    body.appendChild(card);
    return;
  }
  if (st.err) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, `审计失败：${st.err}`));
  } else if (st.ran) {
    if (st.findings.length) {
      for (const f of st.findings) {
        const row = el('div', { className: 'bk-audit-row' });
        row.appendChild(
          el('span', { className: `bk-audit-code${f.severity === 'error' ? ' bk-audit-err' : ''}` },
            `[${f.code}] 第 ${f.line} 行`),
        );
        row.appendChild(el('span', { className: 'bk-audit-cmt' }, `${f.comment}「${f.snippet}」`));
        const b = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '定位');
        b.addEventListener('click', () => act.onLocateLine(Number(f.line) || 1));
        row.appendChild(b);
        card.appendChild(row);
      }
    } else if (noScenes) {
      card.appendChild(el('p', { className: 'bk-panel-note' }, '未设防：本章尚无闭合的场景围栏（<!-- ms:scene s01 pov=角色id --> … <!-- /ms:scene -->），无法执行视角越界检查。'));
    } else {
      card.appendChild(el('p', { className: 'bk-panel-note' }, '没有发现视角越界。'));
    }
    if (unprotected.length) {
      card.appendChild(
        el('p', { className: 'bk-panel-note' },
          `未设防：${unprotected.map((s) => s.sid).join('、')} 场景没有写 pov——这些场不做知识过滤。`),
      );
    }
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, `本章账本覆盖 ${st.coverage} 条事实。账本靠章后抽取→采纳养出来；越完整，知识类审计越有用。`),
    );
  } else {
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, '还没审计过。规则审计读本地正文，零费用、零调用。'),
    );
  }
  const foot = el('div', { className: 'bk-panel-actions' });
  const rerun = el('button', { className: 'btn btn-sm', type: 'button' }, st.ran ? '重新审计' : '视角审计');
  rerun.disabled = st.running;
  rerun.addEventListener('click', () => act.onAudit());
  foot.appendChild(rerun);
  const llm = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '让模型再审一遍');
  llm.disabled = st.running || !st.ran;
  llm.title = '将发起 1 次调用（计费）：只审规则判不了的那几类（A6/B4/C2/D 与 A5 确认）';
  llm.addEventListener('click', () => act.onAuditLlm());
  foot.appendChild(llm);
  foot.appendChild(el('span', { className: 'bk-cost-hint' }, '将发起 1 次调用'));
  card.appendChild(foot);
  body.appendChild(card);
}
