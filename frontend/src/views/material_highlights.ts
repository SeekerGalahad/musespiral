/**
 * P2-1 文内 Highlight 前端面（懒加载 chunk：由 d1_panels / material_books_panel 动态
 * import，绝不进首屏 app.js）。core/*（api/tray/toast）一律函数内动态 import；静态
 * 导入仅本组件 css 与同目录纯模型 material_highlights_model（纯函数在模型文件、
 * vitest 直测；只被本懒 chunk 引用——app.js 0 B，同 design_*_model 先例）。
 * 正典=素材架构 P2 详细设计 §3.2（划词浮动条/安全 mark/卡片动作全套）。
 */
import './material_highlights.css';
import {
  addHighlightToTray,
  HL_COLORS, MIN_SELECTION_CP, addHighlightPayload, highlightCitationToken,
  normalizeTextNewlines, resolveMarkRange, splitSegments, trayInputForHighlight,
  type HighlightRow, type HighlightsDeps, type HighlightsHandle, type MarkRange, type SelectionCapture,
} from './material_highlights_model';

export type { HighlightsDeps, HighlightsHandle } from './material_highlights_model';
// ── DOM 采集与安全 mark 渲染（TreeWalker；正文零 innerHTML 拼接）──

type DocLike = { createTreeWalker?: (n: Node, what: number) => { nextNode: () => Node | null }; createTextNode?: (t: string) => Node };

function textNodes(root: Node): Text[] {
  const doc = (typeof document !== 'undefined' ? document : null) as unknown as DocLike | null;
  if (!doc?.createTreeWalker) return [];
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  const out: Text[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) out.push(n as Text);
  return out;
}

function domPointToCp(nodes: Text[], point: Node, offset: number): number | null {
  let base = 0;
  for (const n of nodes) {
    if (n === point) return base + Array.from(n.data.slice(0, Math.min(offset, n.data.length))).length;
    base += Array.from(n.data).length;
  }
  return null;
}

/** 缺省选区采集：宿主内 Range → 码点区间 + 前后 64 字上下文快照。 */
export function captureDomSelection(host: HTMLElement): SelectionCapture | null {
  if (typeof window === 'undefined' || typeof window.getSelection !== 'function') return null;
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  if (!host.contains(range.commonAncestorContainer)) return null;
  const nodes = textNodes(host);
  const start = domPointToCp(nodes, range.startContainer, range.startOffset);
  const end = domPointToCp(nodes, range.endContainer, range.endOffset);
  const quote = normalizeTextNewlines(range.toString() ?? '').trim();
  if (start === null || end === null || start >= end) return null;
  if (Array.from(quote).length < MIN_SELECTION_CP) return null;
  const full = normalizeTextNewlines(nodes.map((n) => n.data).join(''));
  return { quote, start, end, context_prefix: full.slice(Math.max(0, start - 64), start),
    context_suffix: full.slice(end, end + 64) };
}

/** 幂等渲染：先解既有 mark，再按区间重包（正文只用 createElement/mark）。 */
export function renderBodyMarks(host: HTMLElement, rows: HighlightRow[]): void {
  const doc = (typeof document !== 'undefined' ? document : null) as unknown as DocLike | null;
  for (const m of host.querySelectorAll('mark[data-hl-id]')) {
    m.parentNode?.replaceChild(doc?.createTextNode?.(m.textContent ?? '') ?? m, m);
  }
  if (typeof host.normalize === 'function') host.normalize();
  const nodes = textNodes(host);
  if (!nodes.length) return;
  const hostText = nodes.map((n) => n.data).join('');
  const marks = rows.map((hl) => resolveMarkRange(hostText, hl)).filter((m): m is MarkRange => m !== null);
  splitSegments(nodes.map((n) => n.data), marks).forEach((segments, i) => {
    if (!segments.some((seg) => seg.hlId)) return;
    const frag = document.createDocumentFragment();
    for (const seg of segments) {
      if (!seg.hlId) { frag.appendChild(document.createTextNode(seg.text)); continue; }
      const mark = document.createElement('mark');
      mark.setAttribute('data-hl-id', seg.hlId);
      const color = marks.find((m) => m.hlId === seg.hlId)?.color;
      if (color) mark.className = `hl-mark hl-${color}`;
      mark.textContent = seg.text;
      frag.appendChild(mark);
    }
    (nodes[i].parentNode ?? host).replaceChild(frag, nodes[i]);
  });
}

const esc = (s: unknown): string =>
  String(s ?? '').replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);

const CARD_ACTS = [['cite', '📋 引文'], ['tray', '🧺 进创作篮'], ['spark', '⚡ 升为灵感'], ['del', '🗑 删除']];

// ── 挂载（浮动条 + 卡片区 + 事件委托）────────────────────────

export function mountMaterialHighlights(
  bodyHost: HTMLElement, listHost: HTMLElement, deps: HighlightsDeps,
): HighlightsHandle {
  let destroyed = false;
  let color = 'amber';
  let rows: HighlightRow[] = [];
  let capture: SelectionCapture | null = null;
  let bar: HTMLElement | null = null;
  const get = deps.fetchImpl ?? (async (p: string) => (await import('../core/api')).getJSON(p));
  const post = deps.postImpl ?? (async (p: string, b: unknown) => (await import('../core/api')).postJSON(p, b));
  const copy = deps.copyImpl ?? (async (t: string) => {
    try { await navigator.clipboard?.writeText(t); return true; } catch { return false; }
  });
  const trayAdd = deps.trayAddImpl
    ?? (async (input: Record<string, unknown>) => addHighlightToTray(input));
  const toast = async (msg: string, kind: 'ok' | 'err'): Promise<void> => {
    try { (await import('../core/dom')).showToast(msg, kind); } catch { /* 垫片环境静默 */ }
  };  const select = deps.selectionImpl ?? captureDomSelection;
  const hideBar = (): void => { bar?.remove(); bar = null; capture = null; };

  const showBar = (): void => {
    const cap = select(bodyHost);
    if (!cap || destroyed) { hideBar(); return; }
    hideBar();               // 先清旧条（hideBar 会清 capture），再落新选区快照
    capture = cap;
    bar = document.createElement('div');
    bar.className = 'hl-float';
    const dot = (c: string): string => `<button type="button" class="hl-dot hl-${c}${c === color ? ' on' : ''}" data-hl-color="${c}"></button>`;
    bar.innerHTML = HL_COLORS.map(dot).join('') +
      '<button type="button" class="hl-float-btn" data-hl-act="add">高亮</button>' +
      '<button type="button" class="hl-float-btn" data-hl-act="add_note">高亮并批注</button>';
    bodyHost.appendChild(bar);
  };

  const submitAdd = async (withNote: boolean): Promise<void> => {
    const cap = capture;
    const id = deps.materialId();
    if (!id || !cap) return;
    hideBar();
    try {
      const res = (await post('/api/materials/highlights', addHighlightPayload(id, cap, color))) as
        { ok?: boolean; highlight?: HighlightRow };
      if (res?.ok !== true) throw new Error('保存失败');
      await refresh();
      if (withNote && res.highlight) {
        (listHost.querySelector(`[data-hl-note="${res.highlight.id}"]`) as HTMLElement | null)?.focus?.();
      }
      void toast('已加入高亮', 'ok');
    } catch (err) {
      void toast(`高亮失败：${(err as Error).message}`, 'err');
    }
  };
  const onBarClick = (ev: Event): void => {
    const t = ev.target as HTMLElement | null;
    const dotColor = t?.getAttribute?.('data-hl-color') ?? '';
    if ((HL_COLORS as readonly string[]).includes(dotColor)) {
      color = dotColor;
      bar?.querySelectorAll?.('button').forEach((b) => b.classList?.remove?.('on'));
      t?.classList?.add?.('on');
    } else if (t?.getAttribute?.('data-hl-act') === 'add') void submitAdd(false);
    else if (t?.getAttribute?.('data-hl-act') === 'add_note') void submitAdd(true);
  };

  const renderList = (): void => {
    const cards = rows.map((hl) =>
      `<article class="hl-card hl-${esc(hl.color || 'amber')}" data-hl-card="${esc(hl.id)}">` +
      (hl.anchored === false ? '<span class="hl-drift">原文已变动 · 保留摘录快照</span>' : '') +
      `<blockquote class="hl-quote">${esc(hl.quote)}</blockquote>` +
      `<input class="hl-note" data-hl-note="${esc(hl.id)}" value="${esc(hl.note || '')}" placeholder="批注（失焦保存）">` +
      `<div class="hl-actions">${CARD_ACTS.map(([a, label]) =>
        `<button type="button" data-hl-act="${a}" data-hl-id="${esc(hl.id)}">${label}</button>`).join('')}</div>` +
      '</article>').join('');
    listHost.innerHTML = `<div class="hl-head">✨ 高亮 (${rows.length})</div>${cards}`;
  };

  const saveNote = async (input: HTMLElement): Promise<void> => {
    const id = deps.materialId();
    const hlId = input.getAttribute?.('data-hl-note') ?? '';
    const row = rows.find((r) => r.id === hlId);
    const value = String((input as HTMLInputElement).value ?? '');
    if (!id || !row || value === (row.note ?? '')) return;

    try {
      await post('/api/materials/highlights', { confirm: true, action: 'update',
        material_id: id, highlight_id: hlId, note: value });
      row.note = value;
      void toast('批注已保存', 'ok');
    } catch (err) {
      void toast(`批注保存失败：${(err as Error).message}`, 'err');
    }
  };

  const onCardClick = async (ev: Event): Promise<void> => {
    const btn = (ev.target as HTMLElement | null)?.closest?.('[data-hl-act]') as HTMLElement | null;
    const act = btn?.getAttribute?.('data-hl-act') ?? '';
    const id = deps.materialId();
    const hlId = btn?.getAttribute?.('data-hl-id') ?? '';
    const row = rows.find((r) => r.id === hlId);
    if (!btn || !id || !row) return;
    if (act === 'cite') {
      const ok = await copy(highlightCitationToken(id, hlId));
      void toast(ok ? '引文已复制' : '复制失败', ok ? 'ok' : 'err');
    } else if (act === 'tray') {
      trayAdd(trayInputForHighlight(id, row, deps.parentTitle?.() ?? ''));
      void toast('已放入创作篮', 'ok');
    } else if (act === 'spark') {
      try {
        const res = (await post('/api/materials/highlights', { confirm: true, action: 'promote_spark',
          material_id: id, highlight_id: hlId })) as { dedup?: boolean };
        void toast(res?.dedup ? '灵感已存在（幂等跳过）' : '已升为灵感', 'ok');
      } catch (err) {
        void toast(`升灵感失败：${(err as Error).message}`, 'err');
      }
    } else if (act === 'del') {
      // 两步确认态（自定义，禁 window.confirm）：首点武装，再点执行
      if (btn.getAttribute('data-armed') !== '1') {
        btn.setAttribute('data-armed', '1');
        btn.textContent = '❗ 确认删除';
        return;
      }
      try {
        await post('/api/materials/highlights', { confirm: true, action: 'delete',
          material_id: id, highlight_id: hlId });
        void toast('已删除', 'ok');
        await refresh();
      } catch (err) {
        void toast(`删除失败：${(err as Error).message}`, 'err');
      }
    }
  };

  const onNoteBlur = (ev: Event): void => {
    const input = (ev.target as HTMLElement | null)?.closest?.('[data-hl-note]') as HTMLElement | null;
    if (input) void saveNote(input);
  };

  const refresh = async (): Promise<void> => {
    const id = deps.materialId();
    if (destroyed || !id) { rows = []; renderList(); return; }
    try {
      const res = (await get(`/api/materials/highlights?id=${encodeURIComponent(id)}`)) as { highlights?: HighlightRow[] };
      rows = res?.highlights ?? [];
    } catch { rows = []; }
    renderList();
    try { renderBodyMarks(bodyHost, rows); } catch { /* 正文重排竞态不阻断卡片面 */ }
  };

  for (const ev of ['mouseup', 'keyup'] as const) bodyHost.addEventListener(ev, showBar);
  bodyHost.addEventListener('click', onBarClick);
  listHost.addEventListener('click', (ev) => void onCardClick(ev));
  listHost.addEventListener('focusout', onNoteBlur);
  void refresh();
  return { refresh, destroy: () => {
    destroyed = true;
    hideBar();
    for (const ev of ['mouseup', 'keyup'] as const) bodyHost.removeEventListener(ev, showBar);
    bodyHost.removeEventListener('click', onBarClick);
    listHost.innerHTML = '';
  } };
}
