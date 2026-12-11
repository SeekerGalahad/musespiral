/**
 * B3-S3 `#design` 多图对比 / 情绪板（正典=WaveB3 设计 2026-12-07 §3.5.3-3 / §四 B3-S3）。
 *
 * **严禁自定义无限画布引擎**：全部标准 CSS Grid（`.dv-cg-grid` =
 * `repeat(auto-fill, minmax(180px, 1fr))`）+ 状态筛选（Pin / Star），零 Canvas、零拖拽库。
 * 数据源三路合并（同 key 先到先得）：预览版本树 `GET /api/media/preview/tree?id=`、
 * 文章 Deck 已渲染图卡（`GET /api/xhs_deck`）、创作篮 `kind=material` 图片素材；
 * 交互：Pin（≤4 张，2-up / 4-up）、Star 筛选、就地修图（自动拼 `style_lock.prompt_prefix`
 * → `POST /api/action/edit_image`）、采纳（`POST /api/action/adopt_generated`，先确认）、入篮。
 * 纯转换器（树/Deck/篮 → 对比项、载荷构造、筛选/排序/汇总）与相关类型/常量已拆至
 * `design_compare_model.ts`，在此 re-export 保消费面零改动（守「单文件 ≤ 400 行」）。
 */
import { getJSON, postJSON, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray } from '../core/staging_tray';
import {
  LAZY_ATTR, attachLazyImages, loadDeckGrid, type LazyImagesHandle,
} from './design_deck_grid';
import { confirmGate } from './design_cover_geometry';
import { loadStyleLock, type StyleLock } from './design_style_lock';
// 纯视图模型（拆分至 design_compare_model.ts）；import + re-export 保消费面
// （design_grids.test.ts / design_workbench.ts 兄弟块零改动）。
import {
  COMPARE_PIN_MAX, PREVIEW_ID_RE, MATERIAL_ID_RE,
  buildAdoptRequest, buildEditRequest, buildTrayInput, compareSummary, composeEditPrompt,
  deckPayloadToItems, filterCompareItems, mergeCompareItems, pinColumnCount, togglePin,
  trayItemsToItems, treeNodesToItems, asStr, materialUrl,
} from './design_compare_model';
import type { CompareItem, CompareLoadInput } from './design_compare_model';
export {
  COMPARE_PIN_MAX, PREVIEW_ID_RE,
  buildAdoptRequest, buildEditRequest, buildTrayInput, compareSummary, composeEditPrompt,
  deckPayloadToItems, filterCompareItems, mergeCompareItems, pinColumnCount, togglePin,
  trayItemsToItems, treeNodesToItems,
};
export type {
  CompareItem, CompareSource, CompareGridSummary, CompareLoadInput, TrayInput,
} from './design_compare_model';

export interface CompareGridOptions { getArticle: () => string; getTreeRef?: () => string }
export interface CompareGridHandle { refresh: () => Promise<void>; destroy: () => void }

/** 三路读面并行装载（各自失败静默降级为空，界面照实给空态而非报错）。 */
export async function loadCompareItems(
  input: CompareLoadInput, opts: RequestOptions = {},
): Promise<CompareItem[]> {
  const ref = String(input.treeRef ?? '').trim();
  const treeP = ref && (PREVIEW_ID_RE.test(ref) || MATERIAL_ID_RE.test(ref))
    ? getJSON<Record<string, unknown>>(`/api/media/preview/tree?id=${encodeURIComponent(ref)}`, opts)
      .catch(() => null)
    : Promise.resolve(null);
  const deckP = input.article ? loadDeckGrid(input.article, opts).catch(() => null) : Promise.resolve(null);
  const [tree, deck] = await Promise.all([treeP, deckP]);
  const tray = stagingTray.list().map((it) => ({ kind: it.kind, title: it.title, ref: it.ref }));
  return mergeCompareItems(treeNodesToItems(tree), deckPayloadToItems(deck), trayItemsToItems(tray));
}

// ── 面板 ─────────────────────────────────────────────────────────────
const pinCellHtml = (it: CompareItem): string =>
  `<figure class="dv-cg-pin-cell" data-cg-pinitem="${escHtml(it.key)}"><img ${LAZY_ATTR}="${escHtml(it.imageUrl)}"`
  + ` alt="${escHtml(it.title)}" decoding="async"><figcaption>${escHtml(it.title)}</figcaption></figure>`;

function cellHtml(item: CompareItem, starred: boolean, pinned: boolean): string {
  const k = escHtml(item.key);
  const title = escHtml(item.title);
  const btn = (act: string, label: string, cls = 'btn'): string =>
    `<button class="${cls}" type="button" data-cg-${act}="${k}">${label}</button>`;
  const editRow = !item.editBase ? '' : `<span class="dv-cg-editrow" data-cg-editrow="${k}" hidden>
        <input class="input" data-cg-prompt placeholder="修图指令（自动拼已锁定的风格前缀）">
        ${btn('run', '执行', 'btn btn-primary')}</span>`;
  return `<figure class="dv-cg-cell${pinned ? ' is-pinned' : ''}${starred ? ' is-starred' : ''}" data-cg-item="${k}">
    <div class="dv-cg-thumb"><img ${LAZY_ATTR}="${escHtml(item.imageUrl)}" alt="${title}" decoding="async"></div>
    <figcaption class="dv-cg-meta">
      <span class="dv-cg-title" title="${title}">${title}</span>
      <span class="action-row dv-cg-acts">
        ${btn('pin', pinned ? '📌 已固定' : '📌 固定', 'btn btn-ghost')}
        ${btn('star', starred ? '★ 已标星' : '☆ 标星', 'btn btn-ghost')}
        ${item.editBase ? btn('edit', '✎ 修图') : ''}
        ${item.adoptable ? btn('adopt', '✓ 采纳', 'btn btn-primary') : ''}
        ${btn('tray', '🧺 入篮', 'btn btn-ghost')}
      </span>
      ${editRow}
    </figcaption></figure>`;
}

export function mountCompareGrid(host: HTMLElement, opts: CompareGridOptions): CompareGridHandle {
  host.innerHTML = `<div class="dv-cg">
      <div class="action-row dv-cg-bar">
        <span class="dv-cg-status" data-cg="status">读取中…</span>
        <label class="dv-cg-toggle"><input type="checkbox" data-cg="starred"> 仅看标星</label>
        <span class="dv-cg-up" role="group" aria-label="并排档位">
          <button class="chip is-active" type="button" data-cg-up="2">2-up</button>
          <button class="chip" type="button" data-cg-up="4">4-up</button>
        </span>
        <button class="btn btn-ghost" type="button" data-cg="refresh" style="margin-left:auto">刷新</button>
      </div>
      <p class="action-hint dv-cg-hint" data-cg="hint"></p>
      <section class="dv-cg-pinned" data-cg="pinned" hidden>
        <div class="dv-wb-cap">并排对比（最多 ${COMPARE_PIN_MAX} 张）</div>
        <div class="dv-cg-pin-grid" data-cg="pingrid"></div>
      </section>
      <div class="dv-cg-grid" data-cg="grid"></div>
    </div>`;

  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    host.querySelector<T>(`[data-cg="${key}"]`);
  const statusEl = el('status');
  const hintEl = el('hint');
  const gridEl = el('grid');
  const pinnedEl = el('pinned');
  const pinGridEl = el('pingrid');

  let items: CompareItem[] = [];
  let pinned: string[] = [];
  const starred = new Set<string>();
  let up: '2' | '4' = '2';
  let lock: StyleLock | null = null;
  let lazy: LazyImagesHandle[] = [];
  let destroyed = false;

  const byKey = (key: string): CompareItem | undefined => items.find((it) => it.key === key);
  const syncStatus = (): void => {
    if (!statusEl) return;
    const s = compareSummary(items, pinned, starred);
    statusEl.textContent = `${s.count} 张候选 · 固定 ${s.pinned} · 标星 ${s.starred}`;
  };

  const render = (): void => {
    if (!gridEl) return;
    const visible = filterCompareItems(items, {
      starredOnly: el<HTMLInputElement>('starred')?.checked === true, starred, pinned,
    });
    gridEl.innerHTML = visible.length
      ? visible.map((it) => cellHtml(it, starred.has(it.key), pinned.includes(it.key))).join('')
      : '<div class="empty dv-wb-empty"><div class="empty-title">没有可对比的图</div>'
        + `<div class="empty-text">${escHtml(compareSummary(items, pinned, starred).emptyHint)}</div></div>`;
    const chosen = pinned.map(byKey).filter((it): it is CompareItem => Boolean(it));
    const pinBox = pinnedEl && pinGridEl ? pinGridEl : null;
    if (pinnedEl && pinBox) {
      pinnedEl.hidden = chosen.length === 0;
      pinBox.style.setProperty('--dv-cg-cols', String(pinColumnCount(chosen.length, up)));
      pinBox.innerHTML = chosen.map(pinCellHtml).join('');
    }
    // 两个网格各自一个观察器（共享句柄会漏断其中一个：先 disconnect 旧的再装新的）
    for (const h of lazy) h.disconnect();
    lazy = [attachLazyImages(gridEl)];
    if (pinBox && chosen.length) lazy.push(attachLazyImages(pinBox));
  };

  const refresh = async (): Promise<void> => {
    const article = opts.getArticle();
    const none = { lock: null as StyleLock | null, source: 'none' as const };
    if (statusEl) statusEl.textContent = '读取对比素材…';
    try {
      const [next, lockState] = await Promise.all([
        loadCompareItems({ article, treeRef: opts.getTreeRef?.() ?? '' }),
        article ? loadStyleLock(article).catch(() => none) : Promise.resolve(none),
      ]);
      if (destroyed) return;
      [lock, items] = [lockState.lock, next];
      pinned = pinned.filter((k) => items.some((it) => it.key === k)); // 失效 Pin 自动摘除
      syncStatus();
      if (hintEl) {
        hintEl.textContent = lock?.prompt_prefix
          ? `已锁定风格前缀（修图自动拼接）：${lock.prompt_prefix}`
          : '未锁定风格前缀：修图只发你输入的指令。';
      }
      render();
    } catch (err) {
      if (!destroyed && statusEl) {
        statusEl.textContent = `加载失败：${err instanceof Error ? err.message : String(err)}`;
      }
    }
  };

  const runEdit = async (item: CompareItem, promptEl: HTMLInputElement | null): Promise<void> => {
    let body: Record<string, unknown>;
    try {
      body = buildEditRequest(item, composeEditPrompt(promptEl?.value ?? '', lock));
    } catch (err) {
      return showToast(err instanceof Error ? err.message : String(err), 'err');
    }
    if (promptEl) promptEl.disabled = true;
    try {
      const res = await postJSON<Record<string, unknown>>('/api/action/edit_image', body);
      const created = treeNodesToItems({ nodes: [{
        preview_id: res.preview_id, w: res.width, h: res.height, adopted: false,
        edit_instruction: res.edit_instruction ?? promptEl?.value ?? '',
      }] });
      if (!destroyed && created.length) {
        items = mergeCompareItems(created, items);
        render();
        syncStatus();
      }
      showToast('修图已生成新预览并并入网格', 'ok');
    } catch (err) {
      // MediaGenError → 200 {ok:false}（api 层抛 ApiError）：灰灯提示不算硬错
      showToast(`修图失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (promptEl) Object.assign(promptEl, { disabled: false, value: '' });
    }
  };

  const runAdopt = async (item: CompareItem): Promise<void> => {
    let body: Record<string, unknown>;
    try {
      body = buildAdoptRequest(item, item.title);
    } catch (err) {
      return showToast(err instanceof Error ? err.message : String(err), 'err');
    }
    if (!(await confirmGate('采纳为素材', `把「${item.title}」存入素材库（之后可随时删除）。`, '采纳'))) return;
    try {
      const res = await postJSON<Record<string, unknown>>('/api/action/adopt_generated', body);
      if (destroyed) return;
      const mid = asStr(res.id);
      const title = asStr((res.material as Record<string, unknown> | undefined)?.title);
      items = items.map((it) => (it.key === item.key ? {
        ...it, adopted: true, adoptable: '', title: title || it.title,
        editBase: mid || it.editBase, imageUrl: mid ? materialUrl(mid) : it.imageUrl,
      } : it));
      render();
      syncStatus();
      // warnings = 集合/标签等副作用未全部完成的如实披露（不静默吞掉）
      const warned = Array.isArray(res.warnings) && res.warnings.length > 0;
      showToast(warned ? '已入库（附带的集合/标签动作未全部完成）' : '已采纳进素材库', 'ok');
    } catch (err) {
      showToast(`采纳失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const onClick = async (ev: Event): Promise<void> => {
    const target = ev.target as Element | null;
    if (!target) return;
    const hit = <T extends Element = HTMLElement>(name: string): T | null =>
      target.closest<T>(`[${name}]`);
    const key = (name: string): string => hit(name)?.getAttribute(name) || '';
    const acts: Record<string, () => void | Promise<void>> = {
      'data-cg-up': () => {
        up = key('data-cg-up') === '4' ? '4' : '2';
        host.querySelectorAll<HTMLElement>('[data-cg-up]').forEach((b) => b.classList.toggle(
          'is-active', b.getAttribute('data-cg-up') === up));
        render();
      },
      'data-cg-pin': () => {
        const before = pinned.length;
        pinned = togglePin(pinned, key('data-cg-pin'));
        if (before === pinned.length && !pinned.includes(key('data-cg-pin'))) {
          showToast(`并排对比最多固定 ${COMPARE_PIN_MAX} 张，先摘一张再固定`, 'info');
        }
        render();
      },
      'data-cg-star': () => {
        if (!starred.delete(key('data-cg-star'))) starred.add(key('data-cg-star'));
        syncStatus();
        render();
      },
      'data-cg-edit': () => {
        const row = host.querySelector<HTMLElement>(`[data-cg-editrow="${CSS.escape(key('data-cg-edit'))}"]`);
        if (!row) return;
        row.hidden = !row.hidden;
        if (!row.hidden) row.querySelector<HTMLInputElement>('[data-cg-prompt]')?.focus();
      },
      'data-cg-run': () => {
        const item = byKey(key('data-cg-run'));
        const row = hit('data-cg-run')?.closest<HTMLElement>('[data-cg-editrow]');
        if (!item) return;
        return runEdit(item, row?.querySelector<HTMLInputElement>('[data-cg-prompt]') ?? null);
      },
      'data-cg-adopt': () => {
        const item = byKey(key('data-cg-adopt'));
        if (item) return runAdopt(item);
      },
      'data-cg-tray': () => {
        const item = byKey(key('data-cg-tray'));
        if (!item) return;
        const res = stagingTray.add(buildTrayInput(item));
        if (res.truncated) showToast('创作篮已满（最多 50 条），最旧一条已移出', 'info');
        else showToast(res.replaced ? '创作篮里已有该图，已刷新条目' : '已放入创作篮', 'ok');
      },
    };
    if (target.closest('[data-cg="refresh"]')) return refresh();
    const matched = Object.entries(acts).find(([attr]) => hit(attr));
    if (matched) await matched[1]();
  };

  host.addEventListener('click', (ev) => void onClick(ev));
  el<HTMLInputElement>('starred')?.addEventListener('change', render);
  void refresh();

  return {
    refresh,
    destroy: () => {
      destroyed = true;
      for (const h of lazy) h.disconnect();
      lazy = [];
      host.innerHTML = '';
    },
  };
}
