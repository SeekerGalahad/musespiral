/**
 * B3-S3 `#design` 小红书 3:4 多页图卡 CSS Grid 网格（正典=WaveB3 设计 2026-12-07
 * §3.5.3-2 / §四 B3-S3）。
 *
 * 同屏网格是**纯 CSS Grid**（`.dv-dg-grid`=`repeat(auto-fill,minmax(220px,1fr))`），
 * 不引第三方拖拽/网格库、零 Canvas。图卡读写不重写：复用兄弟懒加载块
 * `multimodal_panel.ts` 的 `fetchXhsDeck`/`buildXhsDeck`/`renderXhsDeck`/`renderXhsSlide`。
 *
 * 大图懒加载（本切片硬性点）：每卡先只渲占位，`IntersectionObserver`（rootMargin
 * 240px）滚到近视口才回填 `<img src>`——N 张卡不同时发 N 个请求；无 IO（老引擎/测试）
 * 立即回填属确定性降级。裂图一次性 error 兜底。懒加载器 export 给对比台复用。
 * 单卡局部重绘：只对目标 `slide_id` 发 `POST /api/xhs_deck/render_slide`，成功后只就地
 * 补丁该卡 DOM（版本徽章 + 图片换 `?v=<新版本>`），其余卡不重跑；409 中文提示。
 */
import { ApiError, isAbortError, type RequestOptions } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import {
  buildXhsDeck, fetchXhsDeck, renderXhsDeck, renderXhsSlide,
} from './multimodal_panel';
import { deckBuildParams, loadStyleLock } from './design_style_lock';
// 纯视图模型（#27 拆分至 design_deck_model.ts）；import + re-export 保消费面
// （design_compare_grid.ts / design_grids.test.ts 等兄弟块零改动）。
import {
  DECK_HARD_MAX_FALLBACK,
  buildSlideUpdates,
  deckGridSummary,
  num,
  parseOverflowIssues,
  toDeckCards,
} from './design_deck_model';
import type { DeckCard, DeckGridPayload } from './design_deck_model';
export {
  DECK_HARD_MAX_FALLBACK,
  buildSlideUpdates,
  deckGridSummary,
  parseOverflowIssues,
  toDeckCards,
};
export type { DeckCard, DeckGridPayload, DeckGridSummary, DeckOverflowIssue } from './design_deck_model';

/** 卡片最小宽度（与 CSS `minmax(220px,1fr)` 同口径）。 */
export const DECK_MIN_CARD_PX = 220;
/** 懒加载属性名（data 与测试共用同一常量）。 */
export const LAZY_ATTR = 'data-dg-lazy';

export interface DeckGridOptions { getArticle: () => string }
export interface DeckGridHandle { refresh: () => Promise<void>; destroy: () => void }
export interface LazyImagesHandle { disconnect: () => void }

/** 生成/重建大纲时把**系列风格锚点**带入 deck build（#27 最小真贯通：重建不丢锚点）。
 *  缺省无锁 → `{}`（服务端 `style_lock=None` 读作「沿用旧锁」，不误清）。 */
export function deckOutlineParams(
  lock: import('./design_style_lock').StyleLock | null | undefined,
): Record<string, unknown> {
  return deckBuildParams(lock);
}

/** 单卡局部重绘（`updates` 只走服务端白名单字段 title/subtitle/body/bullets/...）。 */
export const redrawSlide = (
  article: string, slideId: string, updates: Record<string, unknown>, opts: RequestOptions = {},
): Promise<Record<string, unknown>> => renderXhsSlide(article, slideId, { updates }, opts);

/** 读面窄包装：保留 B3-S1 新字段 `overflow_issues` 类型。 */
export const loadDeckGrid = (
  article: string, opts: RequestOptions = {},
): Promise<DeckGridPayload> => fetchXhsDeck(article, opts) as unknown as Promise<DeckGridPayload>;

// ── 大图懒加载（IntersectionObserver；无 IO 确定性降级）──────────────────

/** 立即回填一张图的真 URL 并挂一次性 error 兜底（幂等：已回填的图无该属性）。 */
export function revealImage(img: HTMLImageElement, failAlt = '图片加载失败'): void {
  const src = img.getAttribute(LAZY_ATTR) || '';
  img.removeAttribute(LAZY_ATTR);
  img.addEventListener('error', () => {
    img.classList.add('is-broken');
    img.setAttribute('alt', failAlt);
  }, { once: true });
  if (src) img.src = src;
}

/** 给容器内所有懒图装视口观察器；返回句柄供重渲染/销毁时断开。 */
export function attachLazyImages(
  root: HTMLElement, opts: { rootMargin?: string; failAlt?: string } = {},
): LazyImagesHandle {
  const imgs = Array.from(root.querySelectorAll<HTMLImageElement>(`img[${LAZY_ATTR}]`));
  const failAlt = opts.failAlt ?? '图片加载失败';
  const IO = (globalThis as { IntersectionObserver?: typeof IntersectionObserver }).IntersectionObserver;
  if (typeof IO !== 'function') { // 老引擎/无 DOM：全部立即回填（确定性降级）
    for (const img of imgs) revealImage(img, failAlt);
    return { disconnect: () => {} };
  }
  const io = new IO((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      revealImage(entry.target as HTMLImageElement, failAlt);
      io.unobserve(entry.target);
    }
  }, { rootMargin: opts.rootMargin ?? '240px 0px' });
  for (const img of imgs) io.observe(img);
  return { disconnect: () => io.disconnect() };
}

// ── 面板 ──────────────────────────────────────────────────────────────

function cardHtml(card: DeckCard): string {
  const sid = escHtml(card.slideId);
  const thumb = card.pngUrl
    ? `<img ${LAZY_ATTR}="${escHtml(card.pngUrl)}" alt="${escHtml(card.title)}" decoding="async">`
    : '<div class="dv-dg-nopng">尚未渲染 PNG</div>';
  const warn = card.overflowWarn
    ? `<span class="badge warn dv-dg-warn" title="${escHtml(card.overflowReason || '估算超安全区')}">溢出</span>`
    : '';
  return `<figure class="dv-dg-card" data-dg-card="${sid}">
      <div class="dv-dg-thumb">${thumb}<span class="dv-dg-ver">v${card.version}</span>${warn}</div>
      <figcaption class="dv-dg-body">
        <b class="dv-dg-title">${escHtml(card.title)}</b>
        <div class="action-row dv-dg-acts">
          <button class="btn btn-ghost" type="button" data-dg-toggle="${sid}">✎ 编辑</button>
          <button class="btn" type="button" data-dg-redraw="${sid}">↻ 局部重绘</button>
        </div>
        <div class="dv-dg-editor" data-dg-editor="${sid}" hidden>
          <label class="dv-wb-field"><span>标题</span>
            <input class="input" data-dg-field="title" value="${escHtml(card.title)}"></label>
          <label class="dv-wb-field"><span>要点（每行一条）</span>
            <textarea class="input" rows="3" data-dg-field="bullets">${escHtml(card.bullets.join('\n'))}</textarea></label>
          <div class="action-row">
            <button class="btn btn-primary" type="button" data-dg-apply="${sid}">保存并重绘</button>
            <button class="btn btn-ghost" type="button" data-dg-cancel="${sid}">取消</button>
          </div>
        </div>
      </figcaption></figure>`;
}

export function mountDeckGrid(host: HTMLElement, opts: DeckGridOptions): DeckGridHandle {
  host.innerHTML = `<div class="dv-dg">
      <div class="action-row dv-dg-bar">
        <span class="dv-dg-status" data-dg="status">读取中…</span>
        <label class="dv-dg-toggle"><input type="checkbox" data-dg="safe"> 安全区参考线</label>
        <button class="btn" type="button" data-dg="outline">生成/重建大纲</button>
        <button class="btn btn-primary" type="button" data-dg="render">批量渲染 3:4</button>
        <button class="btn btn-ghost" type="button" data-dg="refresh" style="margin-left:auto">刷新</button>
      </div>
      <p class="action-hint dv-dg-hint" data-dg="hint"></p>
      <div class="dv-dg-grid" data-dg="grid"></div>
    </div>`;

  const el = <T extends Element = HTMLElement>(key: string): T | null =>
    host.querySelector<T>(`[data-dg="${key}"]`);
  const statusEl = el('status');
  const hintEl = el('hint');
  const gridEl = el('grid');
  const safeEl = el<HTMLInputElement>('safe');
  const btns = { outline: el<HTMLButtonElement>('outline'), render: el<HTMLButtonElement>('render') };
  let destroyed = false;
  let lazy: LazyImagesHandle | null = null;
  let busy = false;

  const setStatus = (text: string): void => { if (statusEl) statusEl.textContent = text; };
  /** 卡片节点（按 slide_id；同屏 ≤ 十几张，线性找即可）。 */
  const findCard = (slideId: string): HTMLElement | null =>
    Array.from(gridEl?.querySelectorAll<HTMLElement>('[data-dg-card]') ?? [])
      .find((n) => n.getAttribute('data-dg-card') === slideId) ?? null;
  const editorOf = (slideId: string): HTMLElement | null =>
    findCard(slideId)?.querySelector<HTMLElement>('[data-dg-editor]') ?? null;

  const render = (payload: DeckGridPayload): void => {
    if (!gridEl) return;
    const summary = deckGridSummary(payload);
    setStatus(`${summary.count} 张图卡 · ${summary.issueCount} 条溢出预检告警`);
    if (hintEl) {
      hintEl.textContent = summary.hint;
      hintEl.classList.toggle('is-warn', summary.overflow);
    }
    const cards = toDeckCards(payload);
    gridEl.innerHTML = cards.length
      ? cards.map(cardHtml).join('')
      : '<div class="empty dv-wb-empty"><div class="empty-title">还没有多页图卡</div>'
        + '<div class="empty-text">点上方「生成/重建大纲」按文章 H2 拆卡，再「批量渲染 3:4」出图。</div></div>';
    lazy?.disconnect();
    lazy = attachLazyImages(gridEl);
  };

  const refresh = async (): Promise<void> => {
    const article = opts.getArticle();
    if (!article) {
      setStatus('先选择文章（右上文章下拉）');
      if (gridEl) gridEl.innerHTML = '';
      return;
    }
    setStatus('读取图卡…');
    try {
      const payload = await loadDeckGrid(article);
      if (!destroyed) render(payload);
    } catch (err) {
      if (isAbortError(err)) return;
      setStatus(`加载失败：${err instanceof Error ? err.message : String(err)}`);
    }
  };

  /** 只就地改这一张卡：版本徽章 + 图片 URL + 溢出徽章，其余卡零触碰。 */
  const patchCard = (slideId: string, res: Record<string, unknown>): void => {
    const card = findCard(slideId);
    if (!card) return;
    const verEl = card.querySelector<HTMLElement>('.dv-dg-ver');
    if (verEl) verEl.textContent = `v${num(res.version, 1)}`;
    const thumb = card.querySelector<HTMLElement>('.dv-dg-thumb');
    const pngUrl = String(res.png_url ?? '');
    if (thumb && pngUrl) {
      thumb.querySelector('.dv-dg-nopng')?.remove();
      let img = thumb.querySelector<HTMLImageElement>('img');
      if (!img) {
        img = document.createElement('img');
        img.decoding = 'async';
        thumb.insertBefore(img, thumb.firstChild);
      }
      img.removeAttribute(LAZY_ATTR);
      img.src = pngUrl;
    }
    const on = res.overflow_warn === true;
    const badge = card.querySelector<HTMLElement>('.dv-dg-warn');
    if (on && !badge) {
      const node = document.createElement('span');
      node.className = 'badge warn dv-dg-warn';
      node.textContent = '溢出';
      thumb?.appendChild(node);
    } else if (!on && badge) {
      badge.remove();
    }
  };

  const redraw = async (
    slideId: string, updates: Record<string, unknown>, btn: HTMLButtonElement | null,
  ): Promise<void> => {
    const article = opts.getArticle();
    if (!article) return showToast('先选择文章（右上文章下拉）', 'err');
    if (btn) btn.disabled = true;
    try {
      const res = await redrawSlide(article, slideId, updates);
      if (destroyed) return;
      patchCard(slideId, res);
      showToast(`单卡 ${slideId} 已重绘（v${String(res.version ?? '?')}）`, 'ok');
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(
        err instanceof ApiError && err.status === 409
          ? `该文章正在批量渲染，请稍候再试局部重绘（${msg}）`
          : `局部重绘失败：${msg}`,
        'err',
      );
    } finally {
      if (btn) btn.disabled = false;
    }
  };

  /** 顶部大纲/批量渲染：互相串行（批量在跑时不许再点出第二个）。 */
  const runDeckAction = async (kind: 'outline' | 'render'): Promise<void> => {
    if (busy) return;
    const article = opts.getArticle();
    if (!article) return showToast('先选择文章（右上文章下拉）', 'err');
    busy = true;
    const btn = btns[kind];
    if (btn) btn.disabled = true;
    setStatus(kind === 'outline' ? '正在按 H2 拆卡…' : '正在批量渲染 3:4 图卡…');
    try {
      if (kind === 'outline') {
        // #27：把系列风格锚点（theme/style_lock）带入重建，避免设计稿侧锚点在 deck 侧丢失
        const { lock } = await loadStyleLock(article);
        await buildXhsDeck(article, { mode: 'deterministic', ...deckOutlineParams(lock) });
      } else await renderXhsDeck(article, { wait: true });
      await refresh();
      showToast(kind === 'outline' ? '图卡大纲已生成（可再批量渲染）' : '图卡批量渲染完成', 'ok');
    } catch (err) {
      const verb = kind === 'outline' ? '生成大纲' : '批量渲染';
      showToast(`${verb}失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      busy = false;
      if (btn) btn.disabled = false;
    }
  };

  const onClick = async (ev: Event): Promise<void> => {
    const target = ev.target as Element | null;
    if (!target) return;
    const closest = <T extends Element = HTMLElement>(name: string): T | null =>
      target.closest<T>(`[${name}]`);
    const top = closest('data-dg')?.getAttribute('data-dg');
    if (top === 'outline' || top === 'render') return runDeckAction(top);
    if (top === 'refresh') {
      if (busy) return;
      busy = true;
      try { await refresh(); } finally { busy = false; }
      return;
    }
    const toggle = closest('data-dg-toggle');
    if (toggle) {
      const editor = editorOf(toggle.getAttribute('data-dg-toggle') || '');
      if (editor) editor.hidden = !editor.hidden;
      return;
    }
    const cancel = closest('data-dg-cancel');
    if (cancel) {
      const editor = editorOf(cancel.getAttribute('data-dg-cancel') || '');
      if (editor) editor.hidden = true;
      return;
    }
    const apply = closest<HTMLButtonElement>('data-dg-apply');
    if (apply) {
      const sid = apply.getAttribute('data-dg-apply') || '';
      const editor = editorOf(sid);
      return redraw(sid, buildSlideUpdates({
        title: editor?.querySelector<HTMLInputElement>('[data-dg-field="title"]')?.value ?? '',
        bulletsText:
          editor?.querySelector<HTMLTextAreaElement>('[data-dg-field="bullets"]')?.value ?? '',
      }), apply);
    }
    const again = closest<HTMLButtonElement>('data-dg-redraw');
    if (again) {
      // 「↻ 局部重绘」不改内容：服务端 updates 为空即按现有卡重画一次
      return redraw(again.getAttribute('data-dg-redraw') || '', {}, again);
    }
  };

  host.addEventListener('click', (ev) => void onClick(ev));
  safeEl?.addEventListener('change', () =>
    gridEl?.classList.toggle('is-safe', safeEl.checked === true));
  void refresh();

  return {
    refresh,
    destroy: () => {
      destroyed = true;
      lazy?.disconnect();
      lazy = null;
      host.innerHTML = '';
    },
  };
}
