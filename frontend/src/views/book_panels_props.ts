/**
 * #book 右栏「提案 props」数据面（从 book_panels_faces.ts 拆出，保持单文件 <= 400 行）。
 */

import {
  confBadge,
  highConfidenceIds,
  kindLabel,
  proposalDiffLine,
  proposalSummary,
} from './book_panels_pure';
import { faceHead, skeletonRows } from './book_panels_shell';
import {
  el,
  type PanelFaceActions,
  type ProposalView,
  type PropsFaceState,
} from './book_panels_types';

export function propsFace(body: HTMLElement, st: PropsFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'props', st, () => act.onRetryFace('props'))) return;
  if (st.extractErr) {
    // §七 提案错误列：抽取失败不阻塞「正文已定稿」的事实，如实说清楚
    const alert = el('div', { className: 'bk-alert', 'data-k': 'err' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, '抽取失败：正文已定稿，设定未更新'));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, `${st.extractErr}（重开→改正→再定稿可重新抽取；本批无独立重跑端点，见 04 §14.1）。`));
    alert.appendChild(grow);
    body.appendChild(alert);
  }
  if (st.extracting) {
    const card = el('div', { className: 'bk-card' });
    card.appendChild(el('p', { className: 'bk-panel-note' }, '抽取中：模型正在读这一章的正文…'));
    skeletonRows(3).forEach((s) => card.appendChild(s));
    card.appendChild(
      el('p', { className: 'bk-panel-note' }, '用了 1 次 AI 调用。结果只是提案，不会自己写进设定。'),
    );
    body.appendChild(card);
    return;
  }
  if (!st.locked) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '定稿后自动抽取'));
    empty.appendChild(
      el(
        'p',
        {},
        '定稿这一章后，模型读一遍正文，提出设定变更、新角色、谁知道什么、伏笔推进，每条都附原句。你逐条采纳，它才会写进设定。',
      ),
    );
    const b = el('button', { className: 'btn btn-primary', type: 'button' }, '定稿这一章');
    b.addEventListener('click', () => act.onFinalize());
    const foot = el('div', { className: 'bk-empty-actions' });
    foot.appendChild(b);
    empty.appendChild(foot);
    body.appendChild(empty);
    return;
  }
  const pending = st.proposals.filter((p) => p.status === 'pending');
  const done = st.proposals.filter((p) => p.status !== 'pending');
  const high = highConfidenceIds(pending);
  if (pending.length) {
    const alert = el('div', { className: 'bk-alert', 'data-k': 'info' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, `${pending.length} 条待裁决`));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, '每条都能点回原句。正文改动后，旧提案自动作废。'));
    alert.appendChild(grow);
    body.appendChild(alert);
    // B1-S4：主按钮 —— 逐条看 `before → after` 对照并批量裁决（独立懒加载 chunk）
    const bar = el('div', { className: 'bk-panel-actions' });
    const open = el('button', { className: 'btn btn-sm btn-primary', type: 'button' }, '打开三栏对照裁决');
    open.title = '左看原句、中看旧状态→新提案、右看采纳后效果；批量出口只收高置信';
    open.addEventListener('click', () => act.onOpenDrawer?.());
    bar.appendChild(open);
    if (high.length > 1) {
      const b = el('button', { className: 'btn btn-sm', type: 'button' }, `采纳 ${high.length} 条高置信`);
      b.title = '批量采纳只收高置信；中置信留给你逐条裁决';
      b.addEventListener('click', () => act.onAdopt(high));
      bar.appendChild(b);
    }
    body.appendChild(bar);
    for (const p of pending) body.appendChild(proposalCard(p, act));
  } else if (!done.length) {
    const all = st.proposals.length;
    if (all) {
      body.appendChild(
        el('p', { className: 'bk-panel-note' }, `正文已改，${all} 条作废。重开改正文后再定稿一次，会重新抽取。`),
      );
    } else {
      body.appendChild(el('p', { className: 'bk-panel-note' }, '抽取完成，本章没有提出新提案。'));
    }
  } else {
    const alert = el('div', { className: 'bk-alert', 'data-k': 'ok' });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, '全部裁决完毕'));
    grow.appendChild(el('span', { className: 'bk-alert-sub' }, '设定、伏笔和账本已更新，每一条都可回退。'));
    alert.appendChild(grow);
    body.appendChild(alert);
  }
  if (done.length) {
    const det = el('details', { className: 'bk-done' });
    det.appendChild(el('summary', {}, `已处理 ${done.length} 条`));
    for (const p of done) det.appendChild(proposalCard(p, act));
    body.appendChild(det);
  }
}

function proposalCard(p: ProposalView, act: PanelFaceActions): HTMLElement {
  const card = el('div', { className: 'bk-prop', 'data-status': p.status });
  const top = el('div', { className: 'bk-prop-top' });
  const conf = confBadge(p);
  top.appendChild(el('span', { className: `badge${conf.high ? ' badge-ok' : ''}` }, conf.label));
  top.appendChild(el('span', { className: 'badge' }, kindLabel(p.kind)));
  if (p.status === 'stale') top.appendChild(el('span', { className: 'badge badge-warn' }, '已作废'));
  else if (p.stale_reason) top.appendChild(el('span', { className: 'badge badge-warn' }, '已失效'));
  if (p.status === 'applied' || p.status === 'superseded') top.appendChild(el('span', { className: 'badge badge-ok' }, '已采纳'));
  if (p.status === 'rejected') top.appendChild(el('span', { className: 'badge' }, '已丢弃'));
  if (p.conflict) top.appendChild(el('span', { className: 'badge badge-err' }, '与当前设定冲突'));
  card.appendChild(top);
  card.appendChild(el('p', { className: 'bk-prop-t' }, proposalSummary(p)));
  // B1-S4：`before → after` 摘要一行（完整对照在「三栏对照裁决」抽屉）
  if (p.diff) card.appendChild(el('p', { className: 'bk-prop-diff' }, proposalDiffLine(p)));
  if (p.source && p.source.quote) {
    const quote = el('blockquote', { className: 'bk-prop-q' }, `「${p.source.quote}」`);
    card.appendChild(quote);
    const locate = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '定位');
    locate.title = p.status === 'stale' ? '原句可能已不在正文里' : '跳回正文中的原句';
    locate.addEventListener('click', () => act.onLocate(p));
    quote.appendChild(locate);
  }
  // B1-S4：stale 如实给可读原因（正文改 / 设定变），不只一句「已作废」
  if (p.status === 'stale' || p.stale_reason) {
    const why =
      p.status === 'stale'
        ? '正文已改，这条已作废。'
        : p.stale_reason === 'state_changed'
          ? '设定已变：这条的「旧状态」不再成立，不可采纳。'
          : '正文已改：原句可能已不在正文里，不可采纳。';
    card.appendChild(el('p', { className: 'bk-prop-stale' }, why));
  } else if (p.status === 'pending') {
    const foot = el('div', { className: 'bk-panel-actions' });
    const adopt = el('button', { className: 'btn btn-sm', type: 'button' }, '采纳');
    adopt.addEventListener('click', () => act.onAdopt([p.id]));
    const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃');
    drop.addEventListener('click', () => act.onDiscard([p.id]));
    foot.appendChild(adopt);
    foot.appendChild(drop);
    card.appendChild(foot);
  }
  return card;
}
