/**
 * 素材架构 P2（2026-12-11）经典壳接线（懒加载 chunk，由 `material_books_panel.ts`
 * 动态 import；`app.js` 与经典壳 `assets/**` 严格 `+0 B`——本文件不在其中）。
 *
 * 三处接线（正典=《musespiral-素材架构P2-Highlight与证据矩阵-详细设计-2026-12-10》
 * §3.1.2）：
 *  1. 详情抽屉正文区挂文内 Highlight（划词浮动条 + 高亮卡片区，`material_highlights`）；
 *  2. 多选栏「📊 对比矩阵」按钮（2–7 条有正文素材时启用，`evidence_matrix_modal`）；
 *  3. 左轨密度栏「✨ 全部高亮」快捷入口（跨素材精选 `GET ?all=1`）。
 *
 * DOM 观察只用**不会自触发**的锚点（`#mat-drawer` 的 `hidden`、`#mat-drawer-title`
 * 的 childList、`#sel-bar`/`#sel-n`），避免 `renderBodyMarks` 改正文又触发观察的活锁。
 */

import { getJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';

type HighlightsMod = typeof import('./material_highlights');
type MatrixMod = typeof import('./evidence_matrix_modal');

interface ClassicState {
  msel?: string[];
  mats?: Array<{ id: string; title?: string; type?: string }>;
  mdrawer?: string;
  mdrawerData?: { material?: { id?: string; title?: string } };
}

interface HighlightItem {
  id: string;
  quote?: string;
  note?: string;
  color?: string;
  anchored?: boolean;
  material_id?: string;
  material_title?: string;
  material_deleted?: boolean;
}

const readState = (): ClassicState => ((window as unknown as { state?: ClassicState }).state ?? {});

const currentMid = (): string | null => {
  const s = readState();
  return s.mdrawerData?.material?.id ?? s.mdrawer ?? null;
};

/** 有正文面的素材类型（矩阵/高亮只对有文本可锚的素材有意义）。 */
const TEXTUAL_TYPES = new Set(['text', 'derived', 'crawled', 'link']);

/** 纯函数：从经典壳多选与素材表筛出「有正文面」的素材 id（保序去重）。 */
export function textualSelection(state: ClassicState): string[] {
  const byId = new Map((state.mats ?? []).map((m) => [m.id, m.type ?? 'text']));
  const out: string[] = [];
  for (const id of state.msel ?? []) {
    if (!id || out.includes(id)) continue;
    if (TEXTUAL_TYPES.has(String(byId.get(id) ?? 'text'))) out.push(id);
  }
  return out;
}

export const MATRIX_MIN = 2;
export const MATRIX_MAX = 7;

let mounted = false;

/** 经典壳挂载入口（`#material` 视图，panel 动态 import 后调用）：幂等。 */
export function mountHighlightsAndMatrixFromClassicShell(): void {
  if (mounted) return;
  const drawer = document.getElementById('mat-drawer');
  const body = document.getElementById('mat-drawer-body');
  if (!drawer || !body) return; // 经典壳未就绪 → 等下次注入
  mounted = true;
  void Promise.all([import('./material_highlights'), import('./evidence_matrix_modal')])
    .then(([hl, mx]) => {
      mountDrawerHighlights(body, drawer, hl);
      injectMatrixButton(mx);
      injectAllHighlightsChip();
    })
    .catch(() => undefined);
}

// ── 1) 详情抽屉：划词浮动条 + 高亮卡片区 ─────────────────────────────

export function mountDrawerHighlights(body: HTMLElement, drawer: HTMLElement, mod: HighlightsMod): void {
  let list = drawer.querySelector<HTMLElement>('#mat-hl-list');
  if (!list) {
    list = document.createElement('section');
    list.id = 'mat-hl-list';
    list.className = 'hl-list-host';
    body.insertAdjacentElement('afterend', list);
  }
  const handle = mod.mountMaterialHighlights(body, list, {
    materialId: currentMid,
    parentTitle: () => String(readState().mdrawerData?.material?.title ?? ''),
  });
  const refresh = (): void => {
    if (currentMid()) void handle.refresh();
  };
  new MutationObserver(refresh).observe(drawer, { attributes: true, attributeFilter: ['hidden'] });
  const title = document.getElementById('mat-drawer-title');
  if (title) new MutationObserver(refresh).observe(title, { childList: true, characterData: true, subtree: true });
}

// ── 2) 多选栏：「📊 对比矩阵」 ───────────────────────────────────

export function injectMatrixButton(mod: MatrixMod): void {
  const selBar = document.getElementById('sel-bar');
  if (!selBar || document.getElementById('mat-sel-matrix')) return;
  const btn = document.createElement('button');
  btn.id = 'mat-sel-matrix';
  btn.type = 'button';
  btn.className = 'btn';
  btn.textContent = '📊 对比矩阵';
  const anchor = document.getElementById('sel-clear') ?? document.getElementById('syn-btn');
  if (anchor) selBar.insertBefore(btn, anchor);
  else selBar.append(btn);

  const slot = document.createElement('div');
  slot.id = 'mat-matrix-slot';
  slot.hidden = true;
  selBar.insertAdjacentElement('afterend', slot);

  const sync = (): void => {
    const n = textualSelection(readState()).length;
    btn.disabled = n < MATRIX_MIN || n > MATRIX_MAX;
    btn.title = btn.disabled
      ? `需 ${MATRIX_MIN}–${MATRIX_MAX} 条有正文素材（当前 ${n} 条）`
      : `对已选 ${n} 条素材建对比矩阵`;
  };
  btn.addEventListener('click', () => {
    const ids = textualSelection(readState()).slice(0, MATRIX_MAX);
    if (ids.length < MATRIX_MIN) return;
    slot.hidden = false;
    slot.replaceChildren();
    showToast(`已选 ${ids.length} 条素材，填写主题与提问列后生成`, 'info');
    mod.mountEvidenceMatrixModal(slot, { materialIds: ids });
  });
  const n = document.getElementById('sel-n');
  new MutationObserver(sync).observe(selBar, { attributes: true, attributeFilter: ['hidden'] });
  if (n) new MutationObserver(sync).observe(n, { childList: true, characterData: true, subtree: true });
  sync();
}

// ── 3) 密度栏：「✨ 全部高亮」跨素材精选 ──────────────────────────

export function injectAllHighlightsChip(): void {
  const dens = document.getElementById('mat-dens');
  if (!dens || document.getElementById('mat-hl-all')) return;
  const chip = document.createElement('button');
  chip.id = 'mat-hl-all';
  chip.type = 'button';
  chip.className = 'chip';
  chip.title = '跨素材高亮精选（按更新时间倒序）';
  chip.textContent = '✨ 全部高亮';

  const host = document.createElement('div');
  host.id = 'mat-hl-all-host';
  host.className = 'hl-all-host';
  host.hidden = true;
  const list = document.getElementById('mat-list');
  (list ?? dens).insertAdjacentElement('afterend', host);

  chip.addEventListener('click', () => {
    const show = host.hidden;
    host.hidden = !show;
    chip.classList.toggle('is-active', show);
    if (show) void renderAllHighlights(host);
  });
  dens.append(chip);
}

export async function renderAllHighlights(host: HTMLElement): Promise<void> {
  host.innerHTML = '<p class="action-hint">加载高亮精选…</p>';
  try {
    const res = await getJSON<{ items?: HighlightItem[] }>('/api/materials/highlights?all=1&limit=50');
    const items = res.items ?? [];
    if (!items.length) {
      host.innerHTML = '<p class="action-hint">还没有任何高亮。打开素材详情、选中正文划词即可高亮。</p>';
      return;
    }
    host.innerHTML =
      `<div class="hl-all-head">✨ 全部高亮 (${items.length})</div>` +
      items
        .map(
          (h) =>
            `<article class="hl-card hl-${escHtml(h.color || 'amber')}">` +
            `<blockquote class="hl-quote">${escHtml(h.quote)}</blockquote>` +
            (h.note ? `<div class="hl-note-text">${escHtml(h.note)}</div>` : '') +
            `<div class="hl-src">${escHtml(h.material_title || h.material_id || '')}` +
            `${h.material_deleted ? ' · 素材已删除' : ''}` +
            `${h.anchored === false ? ' · 原文已变动' : ''}</div>` +
            `</article>`,
        )
        .join('');
  } catch (err) {
    host.innerHTML = `<p class="action-hint">高亮精选加载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
  }
}
