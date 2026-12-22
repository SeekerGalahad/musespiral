/**
 * #book 右栏三页签数据面分发与设定（codex）/ 伏笔（hooks）渲染。
 * 提案（props）数据面位于 book_panels_props.ts；body 由 book_desk 在
 * renderBookPanel 之后以 renderPanelData 整体替换。
 */

import {
  CODEX_TYPES,
  codexTypeLabel,
  exemptKey,
  hookCardLine,
  hookStateBadge,
  isExempted,
  timelineLayout,
} from './book_panels_pure';
import { propsFace } from './book_panels_props';
import { faceHead, TAB_LABELS } from './book_panels_shell';
import {
  el,
  type CodexCardView,
  type CodexFaceState,
  type HooksFaceState,
  type MatrixGrid,
  type PanelFaceActions,
  type PanelFaceState,
  type TimelineLayout,
} from './book_panels_types';

/**
 * 出场矩阵折叠（02 §5.4 的客户端镜像）：三态互斥取最重（pov > present > mention）。
 * 当前章用场景围栏给精确的 pov/present；其余章只有别名命中数（≥1 → mention）——
 * C4 未暴露矩阵读面（见 04 §14.1 F2 偏离 #3）。
 */
export function buildMatrix(
  chapters: Array<{ id: string; title: string }>,
  characters: ReadonlyArray<{ id: string; name?: string }>,
  mentionsByNode: Record<string, Record<string, number>>,
  currentScenes: ReadonlyArray<{ attrs: Record<string, string> }>,
  currentNodeId: string,
): MatrixGrid {
  const cols = characters.map((c) => ({ id: c.id, name: c.name || c.id }));
  const colIds = new Set(cols.map((c) => c.id));
  const cells: Record<string, Record<string, string>> = {};
  for (const ch of chapters) {
    const row: Record<string, string> = {};
    const mentions = mentionsByNode[ch.id] || {};
    for (const id of Object.keys(mentions)) {
      if (colIds.has(id) && Number(mentions[id]) > 0) row[id] = 'mention';
    }
    if (ch.id === currentNodeId) {
      const presentIds: string[] = [];
      const povIds: string[] = [];
      for (const sc of currentScenes) {
        for (const p of (sc.attrs.present || '').split(/\s+/).filter(Boolean)) presentIds.push(p);
        const pov = (sc.attrs.pov || '').trim();
        if (pov) povIds.push(pov);
      }
      for (const id of presentIds) if (colIds.has(id)) row[id] = 'present';
      for (const id of povIds) if (colIds.has(id)) row[id] = 'pov';
    }
    cells[ch.id] = row;
  }
  return { chapters, cols, cells, currentNodeId };
}

function codexFace(body: HTMLElement, st: CodexFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'codex', st, () => act.onRetryFace('codex'))) return;
  if (!st.cards.length) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '还没有设定'));
    empty.appendChild(
      el('p', {}, '定稿一章后，设定会从正文里长出来：角色、地点、物品、势力、设定、支线，逐条由你采纳。'),
    );
    body.appendChild(empty);
    return;
  }
  // 类型筛选（04 §4.4：全部 + 7 类，带计数）
  const filter = el('div', { className: 'bk-filter' });
  const counts: Record<string, number> = {};
  for (const c of st.cards) counts[c.type] = (counts[c.type] || 0) + 1;
  const chips: Array<[string, string, number]> = [['all', '全部', st.cards.length]];
  for (const t of CODEX_TYPES) if (counts[t] > 0) chips.push([t, codexTypeLabel(t), counts[t]]);
  for (const [v, label, n] of chips) {
    const chip = el('button', {
      className: 'bk-chip',
      type: 'button',
      'aria-pressed': st.filter === v ? 'true' : 'false',
    });
    chip.appendChild(document.createTextNode(`${label} ${n}`));
    chip.addEventListener('click', () => act.onCodexFilter(v));
    filter.appendChild(chip);
  }
  const matrixChip = el('button', {
    className: 'bk-chip',
    type: 'button',
    'aria-pressed': st.matrix.on ? 'true' : 'false',
    title: '章 × 角色：视角 / 在场 / 仅被提及（02 §5.4）',
  }, '出场矩阵');
  matrixChip.addEventListener('click', () => act.onToggleMatrix());
  filter.appendChild(matrixChip);
  body.appendChild(filter);

  if (st.matrix.on) {
    body.appendChild(matrixCard(st.matrix));
    return;
  }
  const shown = st.filter === 'all' ? st.cards : st.cards.filter((c) => c.type === st.filter);
  const list = el('div', { className: 'bk-card bk-flush' });
  for (const c of shown) {
    const row = el('button', {
      className: 'bk-row',
      type: 'button',
      'aria-pressed': st.picked === c.id ? 'true' : 'false',
    });
    row.appendChild(el('span', { className: 'bk-row-name' }, c.name || c.id));
    row.appendChild(el('span', { className: 'badge' }, `${codexTypeLabel(c.type)} · 重要度 ${c.importance ?? 3}`));
    const m = Number(c.mentions || 0);
    row.appendChild(el('span', { className: 'bk-row-n num' }, m ? `本章提及 ${m}` : ''));
    row.addEventListener('click', () => act.onPickEntity(c.id));
    list.appendChild(row);
  }
  body.appendChild(list);
  const picked = st.cards.find((c) => c.id === st.picked);
  if (picked) body.appendChild(entityCard(picked, act));
}

function matrixCard(m: CodexFaceState['matrix']): HTMLElement {
  const card = el('div', { className: 'bk-card bk-flush' });
  if (m.state === 'loading') {
    card.appendChild(el('p', { className: 'bk-panel-note' }, '正在按章统计出场（零费用，读本地正文）…'));
    return card;
  }
  if (m.state === 'err' || !m.grid) {
    card.appendChild(el('p', { className: 'bk-panel-note' }, `矩阵统计失败：${m.err || '未知错误'}`));
    return card;
  }
  const g = m.grid;
  const table = el('table', { className: 'bk-matrix' });
  const caption = el('caption', { className: 'sr' }, '出场矩阵：每章谁是视角、谁在场、谁仅被提及');
  table.appendChild(caption);
  const thead = el('thead');
  const hr = el('tr');
  hr.appendChild(el('th', { scope: 'col' }, '章'));
  for (const col of g.cols) hr.appendChild(el('th', { scope: 'col' }, col.name));
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = el('tbody');
  const NAMES: Record<string, string> = { pov: '视角', present: '在场', mention: '被提及', '': '未出现' };
  for (const ch of g.chapters) {
    const tr = el('tr', { 'data-now': ch.id === g.currentNodeId ? '1' : '0' });
    tr.appendChild(el('th', { scope: 'row' }, ch.title));
    const cells = g.cells[ch.id] || {};
    for (const col of g.cols) {
      const v = cells[col.id] || '';
      const td = el('td');
      td.appendChild(
        el('i', { 'data-v': v, role: 'img', 'aria-label': `${col.name}：${NAMES[v] || '未出现'}` }),
      );
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  card.appendChild(table);
  card.appendChild(
    el('p', { className: 'bk-panel-note' }, '朱砂 = 视角 · 黛青 = 在场 · 浅灰 = 仅被提及；当前章加粗列。非当前章按别名命中近似（提及起判）.'),
  );
  return card;
}

function entityCard(c: CodexCardView, act: PanelFaceActions): HTMLElement {
  const card = el('div', { className: 'bk-card' });
  const head = el('div', { className: 'bk-ent-head' });
  head.appendChild(el('h3', {}, c.name || c.id));
  head.appendChild(el('span', { className: 'badge' }, `${codexTypeLabel(c.type)} · 重要度 ${c.importance ?? 3}`));
  card.appendChild(head);
  const kv = el('dl', { className: 'bk-kv' });
  const fields = c.fields || {};
  const keys = Object.keys(fields);
  if (keys.length) {
    for (const k of keys) {
      const v = fields[k] && fields[k].value;
      if (v === undefined || v === null || String(v) === '') continue;
      kv.appendChild(el('dt', {}, k));
      kv.appendChild(el('dd', {}, String(v)));
    }
  }
  if (c.lock_words && c.lock_words.length) {
    kv.appendChild(el('dt', {}, '禁写词'));
    kv.appendChild(el('dd', {}, c.lock_words.join('、')));
  }
  if (kv.childNodes.length) card.appendChild(kv);
  const progs = c.progressions || [];
  if (progs.length) {
    card.appendChild(el('h4', { className: 'bk-ent-sub' }, '按章状态'));
    for (const p of progs) {
      const row = el('div', { className: 'bk-prog' });
      row.appendChild(el('span', { className: 'bk-prog-v' }, `${p.field}：${p.value}`));
      row.appendChild(el('span', { className: 'bk-prog-at num' }, `${p.at} 起`));
      card.appendChild(row);
    }
  }
  if (c.body) card.appendChild(el('p', { className: 'bk-ent-body' }, c.body));
  const foot = el('div', { className: 'bk-panel-actions' });
  const edit = el('button', { className: 'btn btn-sm', type: 'button' }, '编辑');
  edit.addEventListener('click', () => act.onEditEntity(c));
  foot.appendChild(edit);
  const isLoc = c.type === 'location';
  const genBtn = el(
    'button',
    {
      className: 'btn btn-sm',
      type: 'button',
      title: isLoc
        ? '调用图像模型生成场景母图，采纳后自动绑定到设定卡供关键帧引用'
        : '调用图像模型生成角色/设定立绘，采纳后自动绑定到设定卡供关键帧引用',
    },
    isLoc ? '生成场景母图' : '生成立绘',
  );
  genBtn.disabled = !act.onGeneratePortrait;
  if (act.onGeneratePortrait) {
    genBtn.addEventListener('click', () => act.onGeneratePortrait?.(c));
  }
  foot.appendChild(genBtn);
  const pubBtn = el(
    'button',
    {
      className: 'btn btn-ghost btn-sm',
      type: 'button',
      title: '将本设定卡内容沉淀到素材库，便于在创作工坊跨项目复用',
    },
    '发布为素材',
  );
  pubBtn.disabled = !act.onPublishMaterial;
  if (act.onPublishMaterial) {
    pubBtn.addEventListener('click', () => act.onPublishMaterial?.(c));
  }
  foot.appendChild(pubBtn);
  card.appendChild(foot);
  return card;
}

function hooksFace(body: HTMLElement, st: HooksFaceState, act: PanelFaceActions): void {
  if (!faceHead(body, 'hooks', st, () => act.onRetryFace('hooks'))) return;
  const data = st.data;
  if (!data || !data.hooks.length) {
    const empty = el('div', { className: 'bk-empty' });
    empty.appendChild(el('h2', {}, '还没有伏笔'));
    empty.appendChild(el('p', {}, '埋下的线、预计的回收章、逾期与豁免，都会在这里排队提醒你。'));
    body.appendChild(empty);
    return;
  }
  // ① 告警区（02 §4.3：逾期红条 + 豁免灰条；临近回收蓝条）
  const byId = new Map(data.hooks.map((h) => [h.id, h]));
  for (const a of data.alerts) {
    const hook = byId.get(a.hook_id);
    if (!hook) continue;
    const alert = el('div', {
      className: 'bk-alert',
      'data-k': a.code === 'HOOK_FORECAST' ? 'info' : 'err',
    });
    const grow = el('div', { className: 'bk-alert-grow' });
    grow.appendChild(el('strong', {}, a.message));
    if (a.code === 'HOOK_OVERDUE') {
      grow.appendChild(
        el('span', { className: 'bk-alert-sub' }, '继续不推进会被标为疑似弃置（阈值以书级配置为准）。'),
      );
    }
    alert.appendChild(grow);
    if (a.code === 'HOOK_OVERDUE') {
      const b = el('button', { className: 'btn btn-sm', type: 'button' }, '这是故意的');
      b.title = `登记豁免（${exemptKey(hook.id, a.code)}），改文案、过章节都不会再提醒`;
      b.addEventListener('click', () => act.onExempt(hook, a));
      alert.appendChild(b);
    }
    body.appendChild(alert);
  }
  // 已豁免的逾期（告警列表已滤掉，这里按豁免键补灰条）
  for (const h of data.hooks) {
    if (h.derived === 'overdue' && isExempted(h, 'HOOK_OVERDUE')) {
      const alert = el('div', { className: 'bk-alert', 'data-k': 'muted' });
      const grow = el('div', { className: 'bk-alert-grow' });
      grow.appendChild(el('strong', {}, `「${h.title || h.id}」的逾期已豁免`));
      grow.appendChild(el('span', { className: 'bk-alert-sub' }, '你标记过这是故意的；改文案或过章节都不会再提醒。'));
      alert.appendChild(grow);
      body.appendChild(alert);
    }
  }
  // ② 时间带（SVG 手写，零依赖；04 §6.1）
  const touches: Record<string, number[]> = {};
  for (const h of data.hooks) {
    touches[h.id] = (h.events || [])
      .map((e) => Number(String(e.cursor || '0/0').split('/')[0]))
      .filter((n) => Number.isFinite(n));
  }
  body.appendChild(timelineCard(timelineLayout(data.hooks, data.cursor.chapter, touches)));
  // ③ 列表卡
  for (const h of data.hooks) {
    const card = el('div', { className: 'bk-card bk-hook' });
    const head = el('div', { className: 'bk-hook-head' });
    head.appendChild(el('strong', {}, `${h.id} · ${h.title || h.id}`));
    const badge = hookStateBadge(h.derived);
    head.appendChild(el('span', { className: `badge${badge.tone ? ` badge-${badge.tone}` : ''}` }, badge.label));
    card.appendChild(head);
    card.appendChild(el('p', { className: 'bk-hook-line' }, hookCardLine(h)));
    if (h.implications) card.appendChild(el('p', { className: 'bk-hook-imp' }, `推论：${h.implications}`));
    const foot = el('div', { className: 'bk-panel-actions' });
    const edit = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '编辑');
    edit.addEventListener('click', () => act.onEditHook(h));
    foot.appendChild(edit);
    card.appendChild(foot);
    body.appendChild(card);
  }
}

function timelineCard(t: TimelineLayout): HTMLElement {
  const card = el('div', { className: 'bk-card' });
  const parts: string[] = [];
  const X = (c: number): string => (92 + ((c - 1) * (272 - 92)) / (t.maxChapter - 1 || 1)).toFixed(1);
  parts.push(`<line x1="92" y1="${t.axisY}" x2="272" y2="${t.axisY}" stroke="var(--line-2)"/>`);
  for (const c of t.ticks) {
    parts.push(`<line x1="${X(c)}" y1="${t.axisY}" x2="${X(c)}" y2="${t.axisY + 4}" stroke="var(--line-2)"/>`);
    parts.push(`<text x="${X(c)}" y="${t.axisY + 18}" text-anchor="middle">${c}</text>`);
  }
  parts.push(`<text x="84" y="${t.axisY + 18}" text-anchor="end">章</text>`);
  const nx = X(t.nowChapter);
  parts.push(`<line x1="${nx}" y1="8" x2="${nx}" y2="${t.axisY}" stroke="var(--ink-2)" stroke-dasharray="2 3"/>`);
  parts.push(`<text x="${nx}" y="${t.axisY + 34}" text-anchor="middle">现在</text>`);
  for (const r of t.rows) {
    const shortTitle = r.title.length > 6 ? `${r.title.slice(0, 6)}…` : r.title;
    parts.push(`<text x="84" y="${r.y + 9}" text-anchor="end"><title>${escapeXml(r.title)}</title>${escapeXml(shortTitle)}</text>`);
    parts.push(`<rect x="${r.x1.toFixed(1)}" y="${r.y}" width="${(r.x2 - r.x1).toFixed(1)}" height="10" rx="5" fill="${r.color}"/>`);
    for (const c of r.touches) {
      if (c < 1) continue;
      parts.push(`<circle cx="${X(Math.min(c, t.maxChapter))}" cy="${r.y + 5}" r="2.6" fill="var(--paper-1)" stroke="${r.color}"/>`);
    }
  }
  const svg = el('div', {});
  svg.innerHTML =
    `<svg class="bk-timeline" viewBox="0 0 280 ${t.axisY + 42}" role="img" aria-label="伏笔时间带：横轴是章，` +
    `每条是伏笔从埋设到预计回收的跨度，圆点是它被触碰的章">${parts.join('')}</svg>`;
  card.appendChild(svg);
  return card;
}

function escapeXml(s: string): string {
  return String(s).replace(/[<>&"]/g, (ch) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[ch] || ch);
}

/** 三页签分发入口：book_desk 在 renderBookPanel 之后以本函数替换 body。 */
export function renderPanelData(
  body: HTMLElement,
  tab: 'codex' | 'hooks' | 'props',
  st: PanelFaceState,
  act: PanelFaceActions,
): void {
  body.innerHTML = '';
  body.setAttribute('aria-label', TAB_LABELS[tab]);
  if (tab === 'codex') codexFace(body, st.codex, act);
  else if (tab === 'hooks') hooksFace(body, st.hooks, act);
  else propsFace(body, st.props, act);
}
