/**
 * `#books` 书源导入弹窗（二级懒加载 chunk：`import('./import_modal')`）：
 * - 三输入方式：粘贴 JSON / URL 拉取 / 本地文件读取
 * - URL 去重分组 + 多版本展开
 * - 三轴筛选：状态（全部/新增/更新/未变）、分组、关键词
 * - 全部已是最新折叠汇总提示、非 bookSource 只读警示
 * - 30px 固定行高虚拟滚动（3,906+ 书源下 DOM 节点恒定 < 60 行）
 */

import { escHtml, showToast } from '../../core/dom';
import type { BooksApiClient, ImportPreviewItem } from './api';

export const IMPORT_ROW_HEIGHT = 30;
export const IMPORT_OVERSCAN = 8;

export interface VirtualWindow {
  start: number;
  end: number;
  padTop: number;
  padBottom: number;
}

/** 计算固定行高虚拟滚动可见窗口（纯函数，单测锁 3,906+ 行 DOM 上限）。 */
export function calcVirtualWindow(
  total: number,
  scrollTop: number,
  viewportHeight: number,
  rowHeight = IMPORT_ROW_HEIGHT,
  overscan = IMPORT_OVERSCAN,
): VirtualWindow {
  if (total <= 0) return { start: 0, end: 0, padTop: 0, padBottom: 0 };
  const safeVp = Math.max(rowHeight, viewportHeight || 360);
  const safeTop = Math.max(0, scrollTop || 0);
  const firstVisible = Math.floor(safeTop / rowHeight);
  const visibleCount = Math.ceil(safeVp / rowHeight);
  const start = Math.max(0, firstVisible - overscan);
  const end = Math.min(total, firstVisible + visibleCount + overscan);
  return {
    start,
    end,
    padTop: start * rowHeight,
    padBottom: Math.max(0, (total - end) * rowHeight),
  };
}

export interface GroupedImportRow {
  primary: ImportPreviewItem;
  duplicates: ImportPreviewItem[];
}

/** 按 `bookSourceUrl` 去重分组（保留首条为主行，其余同 URL 归入 `duplicates` 可展开）。 */
export function groupImportRows(items: readonly ImportPreviewItem[]): GroupedImportRow[] {
  const byUrl = new Map<string, GroupedImportRow>();
  const out: GroupedImportRow[] = [];
  for (const item of items) {
    const url = String(item.bookSourceUrl || '').trim();
    if (!url) continue;
    const existing = byUrl.get(url);
    if (existing) {
      existing.duplicates.push(item);
    } else {
      const row: GroupedImportRow = { primary: item, duplicates: [] };
      byUrl.set(url, row);
      out.push(row);
    }
  }
  return out;
}

export interface ImportFilterState {
  status: 'all' | 'new' | 'update' | 'same';
  group: string;
  keyword: string;
}

/** 三轴筛选（状态 / 分组 / 关键词）。 */
export function filterImportGroups(
  groups: readonly GroupedImportRow[],
  filter: ImportFilterState,
): GroupedImportRow[] {
  const kw = filter.keyword.trim().toLowerCase();
  const grp = filter.group.trim();
  return groups.filter((g) => {
    const it = g.primary;
    if (filter.status !== 'all' && (it.status || 'new') !== filter.status) return false;
    if (grp && String(it.bookSourceGroup || '') !== grp) return false;
    if (kw) {
      const hay = `${it.bookSourceName || ''} ${it.bookSourceUrl || ''} ${it.bookSourceGroup || ''}`.toLowerCase();
      if (!hay.includes(kw)) return false;
    }
    return true;
  });
}

export interface ImportModalHandle {
  open(): void;
  close(): void;
  destroy(): void;
}

export function createImportModal(
  host: HTMLElement,
  api: BooksApiClient,
  onImported: () => void,
): ImportModalHandle {
  let disposed = false;
  let inputTab: 'paste' | 'url' | 'file' = 'paste';
  let rawInput = '';
  let keepName = true;
  let keepGroup = true;
  let keepEnable = true;

  let groups: GroupedImportRow[] = [];
  let selectedUrls = new Set<string>();
  let expandedDupUrls = new Set<string>();
  let filter: ImportFilterState = { status: 'all', group: '', keyword: '' };
  let nonBookSourceWarning = '';
  let previewLoaded = false;
  let allLatestCollapsed = false;

  const overlay = document.createElement('div');
  overlay.className = 'ms-bk2-modal-ov';
  overlay.hidden = true;
  overlay.innerHTML =
    `<div class="ms-bk2-modal" role="dialog" aria-modal="true" aria-label="导入书源">` +
    `<header class="ms-bk2-modal-h">` +
    `<h3>导入书源</h3>` +
    `<button type="button" class="btn btn-ghost" data-im-act="close" aria-label="关闭">✕</button>` +
    `</header>` +
    `<div class="ms-bk2-modal-b">` +
    `<div class="ms-bk2-im-tabs" role="tablist">` +
    `<button type="button" class="chip is-active" data-im-tab="paste">粘贴 JSON</button>` +
    `<button type="button" class="chip" data-im-tab="url">URL 拉取</button>` +
    `<button type="button" class="chip" data-im-tab="file">本地文件</button>` +
    `</div>` +
    `<div data-im-input-area></div>` +
    `<div class="ms-bk2-opts">` +
    `<label class="ms-bk2-chk"><input type="checkbox" checked data-im-opt="keep_name"> 保留原名称</label>` +
    `<label class="ms-bk2-chk"><input type="checkbox" checked data-im-opt="keep_group"> 保留原分组</label>` +
    `<label class="ms-bk2-chk"><input type="checkbox" checked data-im-opt="keep_enable"> 保留启用状态</label>` +
    `<button type="button" class="btn btn-primary" data-im-act="preview">解析预览</button>` +
    `</div>` +
    `<div data-im-preview-area hidden></div>` +
    `</div>` +
    `<footer class="ms-bk2-modal-f">` +
    `<span class="ms-bk2-hint" data-im-summary></span>` +
    `<div class="ms-bk2-acts">` +
    `<button type="button" class="btn" data-im-act="close">取消</button>` +
    `<button type="button" class="btn btn-primary" data-im-act="apply" disabled>确认导入</button>` +
    `</div>` +
    `</footer>` +
    `</div>`;

  host.appendChild(overlay);

  const inputArea = overlay.querySelector<HTMLElement>('[data-im-input-area]')!;
  const previewArea = overlay.querySelector<HTMLElement>('[data-im-preview-area]')!;
  const summaryEl = overlay.querySelector<HTMLElement>('[data-im-summary]')!;
  const applyBtn = overlay.querySelector<HTMLButtonElement>('[data-im-act="apply"]')!;

  let filteredFlatRows: Array<{ item: ImportPreviewItem; isDup: boolean; dupCount: number }> = [];
  let vScrollEl: HTMLElement | null = null;

  const rebuildFlatRows = (): void => {
    const matched = filterImportGroups(groups, filter);
    const flat: Array<{ item: ImportPreviewItem; isDup: boolean; dupCount: number }> = [];
    for (const g of matched) {
      flat.push({ item: g.primary, isDup: false, dupCount: g.duplicates.length });
      if (g.duplicates.length > 0 && expandedDupUrls.has(g.primary.bookSourceUrl)) {
        for (const dup of g.duplicates) {
          flat.push({ item: dup, isDup: true, dupCount: 0 });
        }
      }
    }
    filteredFlatRows = flat;
  };

  const renderVirtualRows = (): void => {
    if (!vScrollEl) return;
    const inner = vScrollEl.querySelector<HTMLElement>('[data-im-vinner]');
    if (!inner) return;
    const win = calcVirtualWindow(
      filteredFlatRows.length,
      vScrollEl.scrollTop,
      vScrollEl.clientHeight || 360,
    );
    const slice = filteredFlatRows.slice(win.start, win.end);
    const rowsHtml = slice
      .map((row) => {
        const it = row.item;
        const url = it.bookSourceUrl;
        const checked = !row.isDup && selectedUrls.has(url);
        const st = it.status || 'new';
        const stLabel = st === 'update' ? '更新' : st === 'same' ? '未变' : '新增';
        const dupBtn =
          !row.isDup && row.dupCount > 0
            ? `<button type="button" class="ms-bk2-dup-btn" data-im-dup="${escHtml(url)}">${expandedDupUrls.has(url) ? '收起' : `+${row.dupCount} 重复`}</button>`
            : '';
        return (
          `<div class="ms-bk2-im-row${row.isDup ? ' is-dup' : ''}" style="height:${IMPORT_ROW_HEIGHT}px">` +
          (row.isDup
            ? `<span class="ms-bk2-im-dup-indent">↳</span>`
            : `<input type="checkbox" data-im-sel="${escHtml(url)}"${checked ? ' checked' : ''}>`) +
          `<span class="badge ms-bk2-st-${escHtml(st)}">${stLabel}</span>` +
          `<span class="ms-bk2-im-name" title="${escHtml(it.bookSourceName || url)}">${escHtml(it.bookSourceName || url)}</span>` +
          `<span class="ms-bk2-im-grp">${escHtml(it.bookSourceGroup || '')}</span>` +
          `${dupBtn}` +
          `</div>`
        );
      })
      .join('');

    inner.style.paddingTop = `${win.padTop}px`;
    inner.style.paddingBottom = `${win.padBottom}px`;
    inner.innerHTML = rowsHtml || '<div class="ms-bk2-hint" style="padding:8px">无匹配书源</div>';
  };

  const renderInputArea = (): void => {
    overlay.querySelectorAll<HTMLElement>('[data-im-tab]').forEach((b) => {
      b.classList.toggle('is-active', b.getAttribute('data-im-tab') === inputTab);
    });
    if (inputTab === 'paste') {
      inputArea.innerHTML = `<textarea class="input ms-bk2-im-ta" rows="4" data-im-raw placeholder="粘贴 Legado / bookSource JSON 数组或单条对象…">${escHtml(rawInput)}</textarea>`;
    } else if (inputTab === 'url') {
      inputArea.innerHTML = `<input class="input" type="url" data-im-raw placeholder="输入书源 JSON 地址（http(s)://…）" value="${escHtml(rawInput)}">`;
    } else {
      inputArea.innerHTML = `<input class="input" type="file" accept=".json,.txt" data-im-file>`;
    }
  };

  const renderPreview = (): void => {
    if (!previewLoaded) {
      previewArea.hidden = true;
      summaryEl.textContent = '';
      applyBtn.disabled = true;
      return;
    }
    previewArea.hidden = false;

    if (nonBookSourceWarning) {
      previewArea.innerHTML = `<div class="ms-bk2-err" role="alert">⚠ ${escHtml(nonBookSourceWarning)}（只读预览，禁止导入）</div>`;
      summaryEl.textContent = '非合法书源格式';
      applyBtn.disabled = true;
      return;
    }

    const allGroups = Array.from(
      new Set(groups.map((g) => String(g.primary.bookSourceGroup || '')).filter(Boolean)),
    ).sort();

    rebuildFlatRows();
    summaryEl.textContent = `共 ${groups.length} 条去重书源 · 当前筛选 ${filteredFlatRows.length} 行 · 已选 ${selectedUrls.size} 条`;
    applyBtn.disabled = selectedUrls.size === 0;

    if (allLatestCollapsed) {
      previewArea.innerHTML =
        `<div class="ms-bk2-hint">` +
        `全部 ${groups.length} 条书源均与本地一致（已是最新）。` +
        `<button type="button" class="btn btn-ghost" data-im-act="expand-latest">仍要展开查看</button>` +
        `</div>`;
      return;
    }

    previewArea.innerHTML =
      `<div class="ms-bk2-im-filters">` +
      `<div class="ms-bk2-acts">` +
      `{STATUS_BTNS}` +
      `</div>` +
      `<select class="input ms-bk2-sel" data-im-fgrp aria-label="按分组筛选">` +
      `<option value="">全部分组</option>` +
      allGroups.map((g) => `<option value="${escHtml(g)}"${filter.group === g ? ' selected' : ''}>${escHtml(g)}</option>`).join('') +
      `</select>` +
      `<input class="input" type="search" data-im-fkw placeholder="搜名称 / URL…" value="${escHtml(filter.keyword)}" aria-label="搜索书源">` +
      `<button type="button" class="chip" data-im-act="sel-all-vis">全选当前</button>` +
      `<button type="button" class="chip" data-im-act="sel-none-vis">清空当前</button>` +
      `</div>` +
      `<div class="ms-bk2-im-vscroll" data-im-vscroll><div data-im-vinner></div></div>`;

    const stBtns = (
      [
        ['all', '全部'],
        ['new', '新增'],
        ['update', '更新'],
        ['same', '未变'],
      ] as const
    )
      .map(
        ([k, lbl]) =>
          `<button type="button" class="chip${filter.status === k ? ' is-active' : ''}" data-im-fst="${k}">${lbl}</button>`,
      )
      .join('');
    previewArea.innerHTML = previewArea.innerHTML.replace('{STATUS_BTNS}', stBtns);

    vScrollEl = previewArea.querySelector<HTMLElement>('[data-im-vscroll]');
    vScrollEl?.addEventListener('scroll', renderVirtualRows, { passive: true });
    renderVirtualRows();
  };

  const doPreview = async (): Promise<void> => {
    const raw = rawInput.trim();
    if (!raw) {
      showToast('请先输入书源 JSON、URL 或选择本地文件', 'err');
      return;
    }
    const btn = overlay.querySelector<HTMLButtonElement>('[data-im-act="preview"]');
    if (btn) btn.disabled = true;
    try {
      const res = await api.previewImportSources({
        text_or_url: raw,
        keep_name: keepName,
        keep_group: keepGroup,
        keep_enable: keepEnable,
      });
      if (disposed) return;
      previewLoaded = true;
      if (res.is_book_source === false || res.warning) {
        nonBookSourceWarning = res.warning || '检测到非 bookSource 结构数据，不支持写入书源库';
        groups = [];
        selectedUrls = new Set();
        allLatestCollapsed = false;
      } else {
        nonBookSourceWarning = '';
        const list = res.items ?? res.sources ?? [];
        groups = groupImportRows(list);
        selectedUrls = new Set(
          groups
            .filter((g) => g.primary.selected !== false && g.primary.status !== 'same')
            .map((g) => g.primary.bookSourceUrl),
        );
        allLatestCollapsed = groups.length > 0 && groups.every((g) => g.primary.status === 'same');
      }
      expandedDupUrls = new Set();
      filter = { status: 'all', group: '', keyword: '' };
      renderPreview();
    } catch (err) {
      showToast(`解析失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  };

  const doApply = async (): Promise<void> => {
    if (selectedUrls.size === 0) return;
    applyBtn.disabled = true;
    try {
      const selections = Array.from(selectedUrls).map((bookSourceUrl) => ({
        bookSourceUrl,
        selected: true,
      }));
      const res = await api.applyImportSources({
        text_or_url: rawInput.trim(),
        selections,
        keep_name: keepName,
        keep_group: keepGroup,
        keep_enable: keepEnable,
      });
      if (disposed) return;
      showToast(
        `书源导入完成：新增 ${res.added ?? 0}，更新 ${res.updated ?? 0}，跳过 ${res.skipped ?? 0}`,
        'ok',
      );
      close();
      onImported();
    } catch (err) {
      showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      applyBtn.disabled = false;
    }
  };

  const open = (): void => {
    overlay.hidden = false;
    previewLoaded = false;
    renderInputArea();
    renderPreview();
  };

  const close = (): void => {
    overlay.hidden = true;
  };

  const onClick = (ev: MouseEvent): void => {
    if (ev.target === overlay) {
      close();
      return;
    }
    const t = ev.target as HTMLElement | null;
    if (!t) return;

    const tabBtn = t.closest<HTMLElement>('[data-im-tab]');
    if (tabBtn) {
      inputTab = tabBtn.getAttribute('data-im-tab') as 'paste' | 'url' | 'file';
      rawInput = '';
      renderInputArea();
      return;
    }

    const act = t.closest<HTMLElement>('[data-im-act]')?.getAttribute('data-im-act');
    if (act === 'close') {
      close();
      return;
    }
    if (act === 'preview') {
      void doPreview();
      return;
    }
    if (act === 'apply') {
      void doApply();
      return;
    }
    if (act === 'expand-latest') {
      allLatestCollapsed = false;
      renderPreview();
      return;
    }
    if (act === 'sel-all-vis') {
      for (const r of filteredFlatRows) {
        if (!r.isDup) selectedUrls.add(r.item.bookSourceUrl);
      }
      renderPreview();
      return;
    }
    if (act === 'sel-none-vis') {
      for (const r of filteredFlatRows) {
        if (!r.isDup) selectedUrls.delete(r.item.bookSourceUrl);
      }
      renderPreview();
      return;
    }

    const stBtn = t.closest<HTMLElement>('[data-im-fst]');
    if (stBtn) {
      filter.status = stBtn.getAttribute('data-im-fst') as ImportFilterState['status'];
      renderPreview();
      return;
    }

    const dupBtn = t.closest<HTMLElement>('[data-im-dup]');
    if (dupBtn) {
      const url = dupBtn.getAttribute('data-im-dup') || '';
      if (expandedDupUrls.has(url)) expandedDupUrls.delete(url);
      else expandedDupUrls.add(url);
      rebuildFlatRows();
      renderVirtualRows();
    }
  };

  const onInput = (ev: Event): void => {
    const el = ev.target as HTMLInputElement | HTMLTextAreaElement | null;
    if (!el) return;
    if (el.hasAttribute('data-im-raw')) {
      rawInput = el.value;
    } else if (el.hasAttribute('data-im-fkw')) {
      filter.keyword = el.value;
      rebuildFlatRows();
      renderVirtualRows();
      summaryEl.textContent = `共 ${groups.length} 条去重书源 · 当前筛选 ${filteredFlatRows.length} 行 · 已选 ${selectedUrls.size} 条`;
    }
  };

  const onChange = (ev: Event): void => {
    const el = ev.target as HTMLInputElement | HTMLSelectElement | null;
    if (!el) return;
    if (el.hasAttribute('data-im-opt')) {
      const k = el.getAttribute('data-im-opt');
      const checked = (el as HTMLInputElement).checked;
      if (k === 'keep_name') keepName = checked;
      else if (k === 'keep_group') keepGroup = checked;
      else if (k === 'keep_enable') keepEnable = checked;
      return;
    }
    if (el.hasAttribute('data-im-fgrp')) {
      filter.group = el.value;
      renderPreview();
      return;
    }
    if (el.hasAttribute('data-im-sel')) {
      const url = el.getAttribute('data-im-sel') || '';
      if ((el as HTMLInputElement).checked) selectedUrls.add(url);
      else selectedUrls.delete(url);
      summaryEl.textContent = `共 ${groups.length} 条去重书源 · 当前筛选 ${filteredFlatRows.length} 行 · 已选 ${selectedUrls.size} 条`;
      applyBtn.disabled = selectedUrls.size === 0;
      return;
    }
    if (el.hasAttribute('data-im-file')) {
      const file = (el as HTMLInputElement).files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        rawInput = String(reader.result || '');
        showToast(`已读取文件：${file.name}`, 'ok');
      };
      reader.readAsText(file);
    }
  };

  overlay.addEventListener('click', onClick);
  overlay.addEventListener('input', onInput);
  overlay.addEventListener('change', onChange);

  return {
    open,
    close,
    destroy() {
      disposed = true;
      overlay.removeEventListener('click', onClick);
      overlay.removeEventListener('input', onInput);
      overlay.removeEventListener('change', onChange);
      overlay.remove();
    },
  };
}
