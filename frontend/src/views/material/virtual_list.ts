/**
 * `#material` 固定行高 + 多列定高网格虚拟滚动器（方案 B §4.3.B）：
 * - 列表态（columns=1）：`ROW_HEIGHT = 64px` 恒定行高
 * - 卡片/画廊态（columns=3|2|1）：按「定高网格行」虚拟切片，开闭悬浮抽屉列数零重排、DOM < 400
 * - 尾栏集成键集游标续载（加载下 40 条）、`> 200` 条收窄引导与快捷 `↑ 回顶`
 */

export const ROW_HEIGHT = 64;
export const CARD_ROW_HEIGHT = 180; // 168px 卡片 + 12px 行间距
export const GALLERY_ROW_HEIGHT = 224;
export const DEFAULT_OVERSCAN = 6;
export const LOAD_MORE_THRESHOLD_ROWS = 4;

export interface VirtualWindow {
  start: number;
  end: number;
  offsetY: number;
  totalHeight: number;
  nearBottom: boolean;
}

/** 纯窗口计算函数（支持列表行或网格行，供 Vitest 直接锁定边界）。 */
export function computeVirtualWindow(
  totalCount: number,
  scrollTop: number,
  viewportHeight: number,
  rowHeight = ROW_HEIGHT,
  overscan = DEFAULT_OVERSCAN,
): VirtualWindow {
  const safeTotal = Math.max(0, Math.floor(totalCount));
  const safeHeight = Math.max(rowHeight, viewportHeight || rowHeight * 10);
  const safeScroll = Math.max(0, scrollTop || 0);
  const totalHeight = safeTotal * rowHeight;

  if (safeTotal === 0) {
    return { start: 0, end: 0, offsetY: 0, totalHeight: 0, nearBottom: false };
  }

  const firstVisible = Math.floor(safeScroll / rowHeight);
  const visibleCount = Math.ceil(safeHeight / rowHeight);
  const start = Math.max(0, firstVisible - overscan);
  const end = Math.min(safeTotal, firstVisible + visibleCount + overscan);
  const offsetY = start * rowHeight;
  const remainingPx = totalHeight - (safeScroll + safeHeight);
  const nearBottom = remainingPx <= rowHeight * LOAD_MORE_THRESHOLD_ROWS;

  return { start, end, offsetY, totalHeight, nearBottom };
}

/** 按容器宽计算网格列数（保证卡片最小可读宽，且恒定不随抽屉重排）。 */
export function resolveGridColumns(width: number, mode: 'compact' | 'card' | 'gallery'): number {
  if (mode === 'compact') return 1;
  if (mode === 'gallery') {
    if (width >= 1060) return 4;
    if (width >= 720) return 3;
    if (width >= 440) return 2;
    return 1;
  }
  if (width >= 820) return 3;
  if (width >= 520) return 2;
  return 1;
}

export interface VirtualListMeta {
  hasMore?: boolean;
  loadingMore?: boolean;
  total?: number;
  mode?: 'compact' | 'card' | 'gallery';
  rowHeight?: number;
}

export interface VirtualListOptions<T> {
  container: HTMLElement;
  rowHeight?: number;
  overscan?: number;
  renderRow: (entry: T, index: number) => string;
  onLoadMore?: () => void;
}

export interface VirtualListHandle<T> {
  setItems(items: T[], meta?: VirtualListMeta): void;
  scrollToIndex(index: number): void;
  refresh(): void;
  getWindow(): VirtualWindow;
  destroy(): void;
}

export function createVirtualList<T>(opts: VirtualListOptions<T>): VirtualListHandle<T> {
  let rowHeight = opts.rowHeight ?? ROW_HEIGHT;
  const overscan = opts.overscan ?? DEFAULT_OVERSCAN;
  const container = opts.container;
  container.classList.add('ms-mat2-vlist');

  const spacer = document.createElement('div');
  spacer.className = 'ms-mat2-vspacer';
  const viewport = document.createElement('div');
  viewport.className = 'ms-mat2-vport';
  spacer.appendChild(viewport);

  const footer = document.createElement('div');
  footer.className = 'ms-mat2-vfoot';
  footer.hidden = true;

  container.replaceChildren(spacer, footer);

  let items: T[] = [];
  let hasMore = false;
  let loadingMore = false;
  let totalCount = 0;
  let viewMode: 'compact' | 'card' | 'gallery' = 'compact';
  let rafId = 0;
  let lastWin: VirtualWindow = { start: 0, end: 0, offsetY: 0, totalHeight: 0, nearBottom: false };
  let destroyed = false;

  const currentCols = (): number => {
    const w = container.clientWidth || 960;
    return resolveGridColumns(w, viewMode);
  };

  const paint = (): void => {
    if (destroyed) return;
    const cols = currentCols();
    const effRowHeight = viewMode === 'card' ? CARD_ROW_HEIGHT : viewMode === 'gallery' ? GALLERY_ROW_HEIGHT : rowHeight;
    const totalRows = Math.ceil(items.length / cols);
    const vh = container.clientHeight || 680;
    const win = computeVirtualWindow(totalRows, container.scrollTop, vh, effRowHeight, overscan);
    lastWin = win;
    spacer.style.height = `${win.totalHeight}px`;
    viewport.style.transform = `translateY(${win.offsetY}px)`;
    viewport.classList.toggle('is-grid', cols > 1);

    const sliceHtml: string[] = [];
    for (let r = win.start; r < win.end; r += 1) {
      if (cols === 1) {
        sliceHtml.push(opts.renderRow(items[r], r));
      } else {
        const rowCells: string[] = [];
        for (let c = 0; c < cols; c += 1) {
          const idx = r * cols + c;
          if (idx < items.length) rowCells.push(opts.renderRow(items[idx], idx));
        }
        sliceHtml.push(
          `<div class="ms-mat2-grid-row ms-mat2-grid-${viewMode}" style="--cols:${cols}">${rowCells.join('')}</div>`,
        );
      }
    }
    viewport.innerHTML = sliceHtml.join('');

    const totalDisplay = Math.max(items.length, totalCount);
    const narrowTip =
      totalDisplay > 200 ? ' · 范围超过 200 条，建议用 / 搜索或左轨分域收敛' : '';

    if (loadingMore) {
      footer.hidden = false;
      footer.innerHTML = `<span>正在加载下 40 条（已载 ${items.length} / ${totalDisplay}）…</span>`;
    } else if (hasMore || items.length > 12) {
      footer.hidden = false;
      footer.innerHTML =
        `<span class="ms-mat2-foot-info">已载 ${items.length} / ${totalDisplay} 条（键集游标）${narrowTip}</span>` +
        `<span class="ms-mat2-foot-acts">` +
        (hasMore ? `<button type="button" class="btn" data-m2-loadmore="1">加载下 40 条</button>` : '') +
        `<button type="button" class="btn btn-ghost" data-m2-scrolltop="1">↑ 回顶</button>` +
        `</span>`;
    } else {
      footer.hidden = true;
      footer.textContent = '';
    }

    if (win.nearBottom && hasMore && !loadingMore && opts.onLoadMore) {
      opts.onLoadMore();
    }
  };

  const onScroll = (): void => {
    if (rafId) return;
    if (typeof requestAnimationFrame === 'function') {
      rafId = requestAnimationFrame(() => {
        rafId = 0;
        paint();
      });
    } else {
      paint();
    }
  };

  const onFooterClick = (ev: Event): void => {
    const t = ev.target as HTMLElement | null;
    if (t?.closest?.('[data-m2-loadmore]') && hasMore && !loadingMore && opts.onLoadMore) {
      opts.onLoadMore();
    } else if (t?.closest?.('[data-m2-scrolltop]')) {
      container.scrollTop = 0;
      paint();
    }
  };

  container.addEventListener('scroll', onScroll, { passive: true });
  footer.addEventListener('click', onFooterClick);

  return {
    setItems(nextItems, meta) {
      items = nextItems;
      hasMore = Boolean(meta?.hasMore);
      loadingMore = Boolean(meta?.loadingMore);
      totalCount = Number(meta?.total ?? nextItems.length);
      if (meta?.mode) viewMode = meta.mode;
      if (meta?.rowHeight) rowHeight = meta.rowHeight;
      paint();
    },
    scrollToIndex(index: number) {
      const cols = currentCols();
      const effRowHeight = viewMode === 'card' ? CARD_ROW_HEIGHT : viewMode === 'gallery' ? GALLERY_ROW_HEIGHT : rowHeight;
      const clamped = Math.max(0, Math.min(index, Math.max(0, items.length - 1)));
      container.scrollTop = Math.floor(clamped / cols) * effRowHeight;
      paint();
    },
    refresh() {
      paint();
    },
    getWindow() {
      return lastWin;
    },
    destroy() {
      destroyed = true;
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId);
      container.removeEventListener('scroll', onScroll);
      footer.removeEventListener('click', onFooterClick);
      container.replaceChildren();
    },
  };
}
