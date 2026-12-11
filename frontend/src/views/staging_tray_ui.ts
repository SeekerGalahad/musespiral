/**
 * 全局顶栏「🧺 创作篮」弹层懒加载 UI。
 * 仅在用户点击 `#tray-btn` 时由 `main.ts` 动态 `import()` 装载。
 */

import { getJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { TRAY_MAX_ITEMS, stagingTray, type TrayItem, type TrayItemKind } from '../core/staging_tray';
import { buildWorkflowHash } from '../core/workflow_context';
import './staging_tray.css';

const KIND_LABELS: Record<TrayItemKind, string> = {
  material: '素材',
  book: '书籍',
  chapter: '章节',
  prompt: '提示词',
  article: '文章',
};

const KIND_ORDER: TrayItemKind[] = ['material', 'book', 'chapter', 'prompt', 'article'];

export function groupTrayItems(items: TrayItem[]): Array<{ kind: TrayItemKind; label: string; items: TrayItem[] }> {
  const map = new Map<TrayItemKind, TrayItem[]>();
  for (const it of items) {
    const arr = map.get(it.kind) ?? [];
    arr.push(it);
    map.set(it.kind, arr);
  }
  return KIND_ORDER.filter((k) => (map.get(k)?.length ?? 0) > 0).map((k) => ({
    kind: k,
    label: KIND_LABELS[k],
    items: map.get(k) ?? [],
  }));
}

interface PipelineSummary {
  id: string;
  name?: string;
  description?: string;
}

/** P2-2：篮内去重父素材 id（普通 material 取 ref.materialId；highlight 子项取
 *  ref.material_id——`trayInputForHighlight` 的形状；非素材类条目忽略）。 */
export function collectTrayMaterialIds(items: TrayItem[]): string[] {
  const out: string[] = [];
  for (const it of items) {
    const ref = it.ref ?? {};
    const sub = String(ref.sub_kind ?? '');
    const mid = sub === 'highlight' ? String(ref.material_id ?? '') : String(ref.materialId ?? ref.material_id ?? '');
    if (mid && !out.includes(mid)) out.push(mid);
  }
  return out;
}

export function renderTrayPopover(pop: HTMLElement, onClose: () => void): void {
  const items = stagingTray.list();
  const groups = groupTrayItems(items);

  const bodyHtml = !items.length
    ? '<div class="tray-empty">创作篮为空。可在「书籍 / 素材库」中将素材或整书放入创作篮，跨视图一键投喂。</div>'
    : groups
        .map(
          (g) =>
            `<div class="tray-group-h">${escHtml(g.label)} (${g.items.length})</div>` +
            g.items
              .map(
                (it) =>
                  `<div class="tray-item" data-tray-id="${escHtml(it.id)}">` +
                  `<div class="tray-item-main">` +
                  `<div class="tray-item-title" title="${escHtml(it.title)}">${escHtml(it.title)}</div>` +
                  (it.subtitle ? `<div class="tray-item-sub">${escHtml(it.subtitle)}</div>` : '') +
                  `</div>` +
                  `<button class="btn btn-ghost btn-icon" type="button" data-tray-rm="${escHtml(it.id)}" aria-label="移出">✕</button>` +
                  `</div>`,
              )
              .join(''),
        )
        .join('');

  const dis = items.length ? '' : ' disabled';
  const matrixIds = collectTrayMaterialIds(items);
  const matrixDis = matrixIds.length >= 2 ? '' : ' disabled';
  const fullBadge = items.length >= TRAY_MAX_ITEMS
    ? `<span class="tray-full-badge" title="已满 ${TRAY_MAX_ITEMS} 条，最旧一条会被移出">已满</span>`
    : '';
  pop.innerHTML =
    `<div class="tray-head"><span class="tray-head-title"><b>🧺 创作篮 (${items.length})</b>${fullBadge}</span>` +
    `<button class="btn btn-ghost" type="button" id="tray-clear-btn"${dis}>清空</button></div>` +
    `<div class="tray-list">${bodyHtml}</div>` +
    `<div id="tray-pipe-slot" hidden></div>` +
    `<div class="tray-ctas">` +
    `<button class="btn btn-primary" type="button" data-tray-go="compose"${dis}>✍ 送入创作工坊</button>` +
    `<button class="btn" type="button" data-tray-go="pipeline"${dis}>⚡ 送入流水线</button>` +
    `<button class="btn" type="button" data-tray-go="matrix"${matrixDis} title="对篮内去重素材建多源证据对比矩阵（需 ≥2 条）">📊 对比矩阵</button>` +
    `<button class="btn" type="button" data-tray-go="design"${dis}>🎨 送入视觉编辑</button>` +
    `<button class="btn" type="button" data-tray-go="book"${dis}>📖 送入书稿参考</button>` +
    `</div>`;

  pop.querySelector('#tray-clear-btn')?.addEventListener('click', () => {
    stagingTray.clear();
    renderTrayPopover(pop, onClose);
    showToast('创作篮已清空', 'info');
  });

  pop.querySelectorAll<HTMLButtonElement>('[data-tray-rm]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const id = btn.getAttribute('data-tray-rm') ?? '';
      stagingTray.remove(id);
      renderTrayPopover(pop, onClose);
    });
  });

  pop.querySelectorAll<HTMLButtonElement>('[data-tray-go]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.getAttribute('data-tray-go');
      if (target === 'compose') {
        onClose();
        window.location.hash = buildWorkflowHash('compose', { from: 'tray' });
      } else if (target === 'design') {
        onClose();
        window.location.hash = buildWorkflowHash('design', { from: 'tray' });
      } else if (target === 'book') {
        onClose();
        window.location.hash = buildWorkflowHash('book', { from: 'tray' });
      } else if (target === 'pipeline') {
        void openPipelinePicker(pop, onClose);
      } else if (target === 'matrix') {
        void openMatrixDrawer(pop, matrixIds);
      }
    });
  });
}

/** P2-2：篮内去重素材（2–7 条）→ 懒加载证据矩阵配置抽屉（复用弹层插槽）。 */
async function openMatrixDrawer(pop: HTMLElement, materialIds: string[]): Promise<void> {
  const slot = pop.querySelector<HTMLElement>('#tray-pipe-slot');
  if (!slot) return;
  slot.hidden = false;
  const ids = materialIds.slice(0, 7);
  if (ids.length < 2) {
    slot.innerHTML = '<div class="tray-pipe-pick">至少需要 2 条素材才能建对比矩阵。</div>';
    return;
  }
  slot.innerHTML = '<div class="tray-pipe-pick">正在打开对比矩阵配置…</div>';
  try {
    const { mountEvidenceMatrixModal } = await import('./evidence_matrix_modal');
    slot.replaceChildren();
    mountEvidenceMatrixModal(slot, { materialIds: ids });
  } catch (err) {
    slot.innerHTML = `<div class="tray-pipe-pick">打开失败：${escHtml(err instanceof Error ? err.message : String(err))}</div>`;
  }
}

async function openPipelinePicker(pop: HTMLElement, onClose: () => void): Promise<void> {
  const slot = pop.querySelector<HTMLElement>('#tray-pipe-slot');
  if (!slot) return;
  slot.hidden = false;
  slot.innerHTML = '<div class="tray-pipe-pick">正在加载可用流水线…</div>';
  try {
    const res = await getJSON<{ pipelines?: PipelineSummary[] }>('/api/pipelines');
    const pipes = res.pipelines ?? [];
    if (!pipes.length) {
      slot.innerHTML = '<div class="tray-pipe-pick">暂无已保存流水线，请先在「插件/流水线」中创建。</div>';
      return;
    }
    slot.innerHTML =
      `<div class="tray-pipe-pick"><b>选择目标流水线</b><div class="tray-pipe-list">` +
      pipes
        .map(
          (p) =>
            `<button class="btn btn-ghost" type="button" data-pick-pipe="${escHtml(p.id)}">⚡ ${escHtml(p.name || p.id)}</button>`,
        )
        .join('') +
      `</div></div>`;
    slot.querySelectorAll<HTMLButtonElement>('[data-pick-pipe]').forEach((b) => {
      b.addEventListener('click', () => {
        const pid = b.getAttribute('data-pick-pipe') ?? '';
        onClose();
        window.location.hash = buildWorkflowHash('plugin-run', { id: pid, from: 'tray' });
      });
    });
  } catch (err) {
    slot.innerHTML = `<div class="tray-pipe-pick">加载失败：${escHtml(err instanceof Error ? err.message : String(err))}</div>`;
  }
}

let boundCloseHandlers = false;

export function toggleTrayPopover(): void {
  const pop = document.getElementById('tray-pop');
  const wrap = document.getElementById('tray-wrap');
  if (!pop || !wrap) return;

  const close = (): void => {
    pop.hidden = true;
  };

  if (!pop.hidden) {
    close();
    return;
  }

  renderTrayPopover(pop, close);
  pop.hidden = false;

  if (!boundCloseHandlers) {
    boundCloseHandlers = true;
    document.addEventListener('click', (e) => {
      if (!pop.hidden && !wrap.contains(e.target as Node)) close();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !pop.hidden) close();
    });
    stagingTray.subscribe(() => {
      if (!pop.hidden) renderTrayPopover(pop, close);
    });
  }
}
