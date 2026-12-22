/**
 * `#publish`（发布中心）现代化 TypeScript 入口视图。
 *
 * 纯渲染模板已拆分至 `renderers.ts`，本地导入/抓取流程拆分至 `import_flow.ts`。
 */

import './publish.css';
import { showToast } from '../../core/dom';
import { formatErrorMessage } from '../../core/error_map';
import * as sse from '../../core/sse';
import {
  defaultPublishApi,
  waitForPublishJob,
  type ArticleCheckDetail,
  type BatchActionResponse,
  type PublishApiClient,
  type PublishArticle,
} from './api';
import { runDroppedFilesFlow, runFetchUrlFlow } from './import_flow';
import {
  openBatchPackModal,
  openFeedbackModal,
  openFetchModal,
  openPlanModal,
  openPodcastModal,
  openPublishKbdModal,
} from './modals';
import {
  PUBLISH_SHELL_HTML,
  renderBatchResultHtml,
  renderCardHtml,
  renderInspectorHtml,
  renderPipelineHtml,
  renderRowHtml,
} from './renderers';
import { copyArticleRichHtml } from './rich_copy';
import {
  articleHref,
  buildPublishHash,
  cleanArticleExcerpt,
  editorialHref,
  parsePublishStateHash,
  pubCounts,
  queryAndSortArticles,
  stepGridCursor,
  type PublishFilter,
  type PublishSort,
  type PublishViewMode,
} from './store';

const SSE_PUBLISH_KINDS = new Set([
  'publish',
  'adapt',
  'pack',
  'batch_adapt',
  'fetch',
  'status',
  'pipeline',
  'podcast_render',
]);

export interface PublishViewController {
  refresh(force?: boolean): Promise<void>;
  destroy(): void;
}

let activeController: PublishViewController | null = null;

function readRootParam(): string {
  if (typeof window === 'undefined') return '';
  return new URLSearchParams(window.location.search).get('root') || '';
}

function updatePublishNavBadge(pendingCount: number): void {
  if (typeof document === 'undefined') return;
  const badge = document.getElementById('nav-badge-publish');
  if (!badge) return;
  badge.hidden = pendingCount <= 0;
  badge.textContent = pendingCount > 0 ? String(pendingCount) : '';
}

function isPublishVisible(host: HTMLElement): boolean {
  return !host.hidden;
}

function isOverlayOpen(): boolean {
  if (typeof document === 'undefined') return false;
  for (const id of ['cp', 'kbd-modal', 'modal', 'viewer', 'clip-form']) {
    const el = document.getElementById(id);
    if (el && !el.hidden) return true;
  }
  return Boolean(document.querySelector('.spark-ov, .ms-pub2-modal-ov'));
}

export function mountPublishView(
  api: PublishApiClient = defaultPublishApi,
): PublishViewController | null {
  if (typeof document === 'undefined') return null;
  const hostEl = document.getElementById('view-publish');
  if (!hostEl) return null;
  const host: HTMLElement = hostEl;

  if (activeController) {
    void activeController.refresh(false);
    return activeController;
  }

  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.classList.contains('amb') || el.classList.contains('ms-pub2')) continue;
    el.classList.add('ms-pub2-legacy-hidden');
    legacyHidden.push(el);
  }

  const legacyFetchInput = host.querySelector<HTMLElement>('#fetch-url');
  if (legacyFetchInput) {
    legacyFetchInput.dataset.msLegacyId = 'fetch-url';
    legacyFetchInput.removeAttribute('id');
  }

  const root = document.createElement('div');
  root.className = 'ms-pub2';
  root.setAttribute('data-ms-pub2-root', '1');
  root.innerHTML = PUBLISH_SHELL_HTML;
  host.appendChild(root);

  const initial = parsePublishStateHash(window.location.hash);
  let articles: PublishArticle[] = [];
  let loaded = false;
  let loadError = '';
  let filter: PublishFilter = initial.filter;
  let viewMode: PublishViewMode = initial.view;
  let query = initial.query;
  let sort: PublishSort = initial.sort;
  let cursor = -1;
  let inspectedPath: string | null = null;
  let inspectLoading = false;
  let inspectError = '';
  let inspectChecks: ArticleCheckDetail[] = [];
  let inspectExcerpt = '';
  let dirty = false;
  let dragDepth = 0;
  let listGen = 0;
  let inspectGen = 0;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;
  let abortCtrl: AbortController | null = null;
  let inspectAbort: AbortController | null = null;
  const selected = new Set<string>();

  const q = <T extends HTMLElement>(sel: string): T | null => root.querySelector<T>(sel);
  const currentList = (): PublishArticle[] => queryAndSortArticles(articles, filter, query, sort);

  function syncUrl(): void {
    const target = buildPublishHash(filter, viewMode, query, sort);
    if (window.location.hash !== target) {
      window.history.replaceState(null, '', target);
    }
  }

  function syncControls(): void {
    const searchInput = q<HTMLInputElement>('[data-pub-search]');
    const clearBtn = q<HTMLElement>('[data-pub-search-clear]');
    const sortSel = q<HTMLSelectElement>('[data-pub-sort]');
    if (searchInput && searchInput.value !== query) searchInput.value = query;
    if (clearBtn) clearBtn.hidden = !query;
    if (sortSel && sortSel.value !== sort) sortSel.value = sort;
  }

  function renderSubbar(list: readonly PublishArticle[]): void {
    root.querySelectorAll<HTMLButtonElement>('[data-pview]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.pview === viewMode);
    });
    const pos = q<HTMLElement>('[data-pub-pos]');
    if (pos) pos.textContent = loadError ? '加载异常' : `显示 ${list.length} / ${articles.length} 篇`;
    const selAll = q<HTMLInputElement>('[data-pub-sel-all]');
    if (selAll) {
      const selCount = list.filter((a) => selected.has(a.path)).length;
      selAll.checked = list.length > 0 && selCount === list.length;
      selAll.indeterminate = selCount > 0 && selCount < list.length;
    }
  }

  function renderBatchBar(): void {
    const bar = q<HTMLElement>('[data-pub-batch-bar]');
    const num = q<HTMLElement>('[data-pub-batch-n]');
    if (!bar || !num) return;
    num.textContent = String(selected.size);
    bar.hidden = selected.size === 0;
  }

  function renderInspector(): void {
    const el = q<HTMLElement>('[data-pub-inspector]');
    if (!el) return;
    const art = inspectedPath ? articles.find((a) => a.path === inspectedPath) : undefined;
    if (!art) {
      el.hidden = true;
      el.innerHTML = '';
      return;
    }
    el.hidden = false;
    el.innerHTML = renderInspectorHtml(art, {
      loading: inspectLoading,
      error: inspectError,
      checks: inspectChecks,
      excerpt: inspectExcerpt,
    });
  }

  async function openInspector(path: string): Promise<void> {
    inspectedPath = path;
    inspectLoading = Boolean(api.getArticleDetail || api.getArticleBody);
    inspectError = '';
    inspectChecks = [];
    inspectExcerpt = '';
    renderAll();

    if (!api.getArticleDetail && !api.getArticleBody) return;
    inspectAbort?.abort();
    inspectAbort = new AbortController();
    const signal = inspectAbort.signal;
    const gen = ++inspectGen;
    try {
      const [detail, body] = await Promise.all([
        api.getArticleDetail ? api.getArticleDetail(path, { signal }) : Promise.resolve(undefined),
        api.getArticleBody ? api.getArticleBody(path, { signal }) : Promise.resolve(''),
      ]);
      if (signal.aborted || gen !== inspectGen) return;
      inspectChecks = Array.isArray(detail?.checks) ? detail.checks : [];
      inspectExcerpt = cleanArticleExcerpt(body);
      inspectLoading = false;
      renderInspector();
    } catch (err) {
      if (signal.aborted || gen !== inspectGen) return;
      inspectLoading = false;
      inspectError = err instanceof Error ? err.message : String(err);
      renderInspector();
    }
  }

  function closeInspector(): void {
    inspectAbort?.abort();
    inspectGen += 1;
    inspectedPath = null;
    inspectLoading = false;
    inspectError = '';
    renderAll();
  }

  function updateCursorOnly(): void {
    root.querySelectorAll<HTMLElement>('[data-pub-idx]').forEach((el) => {
      el.classList.toggle('is-cursor', Number(el.dataset.pubIdx) === cursor);
    });
    root.querySelector<HTMLElement>(`[data-pub-idx="${cursor}"]`)?.scrollIntoView({ block: 'nearest' });
  }

  function gridColumnCount(): number {
    if (viewMode === 'list') return 1;
    const gridEl = q<HTMLElement>('[data-pub-grid]');
    if (!gridEl || typeof getComputedStyle !== 'function') return 1;
    return Math.max(1, getComputedStyle(gridEl).gridTemplateColumns.split(' ').filter(Boolean).length);
  }

  function renderBatchResult(kind: 'check' | 'pack', res: BatchActionResponse, platform?: string): void {
    const box = q<HTMLElement>('[data-pub-batch-result]');
    if (!box) return;
    box.innerHTML = renderBatchResultHtml(kind, res, platform);
    box.hidden = false;
  }

  function renderAll(): void {
    const counts = pubCounts(articles);
    updatePublishNavBadge(counts.pending);
    syncControls();
    const subEl = q<HTMLElement>('[data-pub-sub]');
    if (subEl) {
      subEl.textContent = loadError
        ? '加载失败'
        : `${counts.all} 篇 · ${counts.pending} 待审${counts.fail > 0 ? ` · ${counts.fail} 篇待修` : ''}`;
    }
    const funnelEl = q<HTMLElement>('[data-pub-funnel]');
    if (funnelEl) funnelEl.innerHTML = renderPipelineHtml(counts, filter);

    const list = currentList();
    if (cursor >= list.length) cursor = list.length - 1;
    renderSubbar(list);
    renderBatchBar();

    const gridEl = q<HTMLElement>('[data-pub-grid]');
    const rowsEl = q<HTMLElement>('[data-pub-rows]');
    const emptyEl = q<HTMLElement>('[data-pub-empty]');
    const emptyTitle = q<HTMLElement>('[data-pub-empty-title]');
    const emptyText = q<HTMLElement>('[data-pub-empty-text]');
    const emptyAct = q<HTMLButtonElement>('[data-pub-empty-act]');
    if (!gridEl || !rowsEl || !emptyEl) return;

    if (loadError || !list.length) {
      gridEl.hidden = true;
      rowsEl.hidden = true;
      emptyEl.hidden = false;
      const isFiltered = !loadError && (filter !== 'all' || Boolean(query.trim()));
      if (emptyTitle) emptyTitle.textContent = loadError ? '加载文章队列失败' : isFiltered ? '没有匹配的文章' : '暂无文章';
      if (emptyText) {
        emptyText.textContent = loadError
          ? `${loadError}（这不是空队列——请检查本地服务状态后重试）`
          : isFiltered
            ? '当前筛选或搜索条件下没有文章。可清除过滤查看全部队列，或拖入新的 .md 文件。'
            : '工作目录下还没有文章。拖入 .md 文件自动创建，或用 musespiral notes draft 生成待审文章。';
      }
      if (emptyAct) emptyAct.textContent = loadError ? '重试加载' : isFiltered ? '重置筛选' : '刷新队列';
      renderInspector();
      return;
    }

    emptyEl.hidden = true;
    const flagsFor = (a: PublishArticle, idx: number) => ({
      isSel: selected.has(a.path),
      isCur: idx === cursor,
      isInsp: inspectedPath === a.path,
    });
    if (viewMode === 'list') {
      gridEl.hidden = true;
      rowsEl.hidden = false;
      rowsEl.innerHTML = list.map((a, idx) => renderRowHtml(a, idx, flagsFor(a, idx))).join('');
    } else {
      rowsEl.hidden = true;
      gridEl.hidden = false;
      gridEl.innerHTML = list.map((a, idx) => renderCardHtml(a, idx, flagsFor(a, idx))).join('');
      gridEl.querySelectorAll<HTMLImageElement>('.ms-pub2-cover-img').forEach((img) => {
        img.addEventListener('error', () => img.closest('.ms-pub2-cover')?.remove(), { once: true });
      });
    }
    renderInspector();
  }

  async function refresh(force = true): Promise<void> {
    if (loaded && !force && !dirty) {
      renderAll();
      return;
    }
    dirty = false;
    abortCtrl?.abort();
    abortCtrl = new AbortController();
    const signal = abortCtrl.signal;
    const gen = ++listGen;
    try {
      const items = await api.listArticles(readRootParam(), { signal });
      if (signal.aborted || gen !== listGen) return;
      articles = items;
      loaded = true;
      loadError = '';
      const validPaths = new Set(items.map((x) => x.path));
      for (const p of Array.from(selected)) {
        if (!validPaths.has(p)) selected.delete(p);
      }
      if (inspectedPath && !validPaths.has(inspectedPath)) inspectedPath = null;
      renderAll();
    } catch (err) {
      if (signal.aborted || gen !== listGen) return;
      loadError = err instanceof Error ? err.message : String(err);
      renderAll();
    }
  }

  const handleFetchUrl = (url: string): Promise<void> =>
    runFetchUrlFlow(api, url, async () => {
      if (isPublishVisible(host)) await refresh(true);
      else dirty = true;
    });

  const handleDroppedFiles = (fileList: FileList | File[]): Promise<void> =>
    runDroppedFilesFlow(api, fileList, () => refresh(true));

  async function runBatchCheck(): Promise<void> {
    const paths = Array.from(selected);
    if (!paths.length) return;
    const btn = q<HTMLButtonElement>('[data-pub-batch-check]');
    if (btn) btn.disabled = true;
    try {
      const res = await api.batchCheck(paths);
      renderBatchResult('check', res);
      showToast(`批量检查完成（${paths.length} 篇）`, 'ok');
      await refresh(true);
    } catch (err) {
      showToast(`批量检查失败：${formatErrorMessage(err)}`, 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function runBatchPack(): void {
    const paths = Array.from(selected);
    if (!paths.length) return;
    openBatchPackModal(paths.length, async (platforms) => {
      const btn = q<HTMLButtonElement>('[data-pub-batch-pack]');
      if (btn) btn.disabled = true;
      const label = platforms.join(' / ');
      try {
        const res = await api.batchPack(paths, platforms);
        renderBatchResult('pack', res, label);
        showToast(`批量打包完成（${label}）`, 'ok');
        await refresh(true);
      } catch (err) {
        showToast(`批量打包失败：${formatErrorMessage(err)}`, 'err');
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  const onClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement;
    const importPop = q<HTMLElement>('[data-pub-import-pop]');
    if (!target.closest('[data-pub-import-toggle]') && !target.closest('[data-pub-import-pop]')) {
      if (importPop) importPop.hidden = true;
    }
    if (target.closest('[data-pub-import-toggle]')) {
      ev.stopPropagation();
      if (importPop) importPop.hidden = !importPop.hidden;
      return;
    }
    if (target.closest('[data-pub-import-md]')) {
      if (importPop) importPop.hidden = true;
      q<HTMLInputElement>('[data-pub-file-in]')?.click();
      return;
    }
    if (target.closest('[data-pub-import-fetch]')) {
      if (importPop) importPop.hidden = true;
      openFetchModal(handleFetchUrl);
      return;
    }
    if (target.closest('[data-pub-kbd]')) { openPublishKbdModal(); return; }
    if (target.closest('[data-pub-search-clear]')) {
      query = '';
      cursor = -1;
      syncUrl();
      renderAll();
      q<HTMLInputElement>('[data-pub-search]')?.focus();
      return;
    }
    const filterBtn = target.closest<HTMLElement>('[data-pub-filter]');
    if (filterBtn) {
      filter = (filterBtn.dataset.pubFilter as PublishFilter) || 'all';
      cursor = -1;
      syncUrl();
      renderAll();
      return;
    }
    const viewBtn = target.closest<HTMLElement>('[data-pview]');
    if (viewBtn) {
      viewMode = viewBtn.dataset.pview === 'list' ? 'list' : 'grid';
      syncUrl();
      renderAll();
      return;
    }
    if (target.closest('[data-pub-plan]')) { void openPlanModal(api); return; }
    if (target.closest('[data-pub-empty-act]')) {
      if (!loadError && (filter !== 'all' || query.trim())) {
        filter = 'all';
        query = '';
        syncUrl();
        renderAll();
      } else {
        void refresh(true);
      }
      return;
    }
    if (target.closest('[data-pub-insp-close]')) { closeInspector(); return; }
    if (target.closest('[data-pub-batch-check]')) { void runBatchCheck(); return; }
    if (target.closest('[data-pub-batch-pack]')) { runBatchPack(); return; }
    if (target.closest('[data-pub-batch-clear]')) { selected.clear(); renderAll(); return; }
    if (target.closest('[data-pub-batch-close]')) {
      const box = q<HTMLElement>('[data-pub-batch-result]');
      if (box) box.hidden = true;
      return;
    }
    const richBtn = target.closest<HTMLButtonElement>('[data-pub-rich-copy]');
    if (richBtn) {
      ev.stopPropagation();
      const path = richBtn.dataset.pubRichCopy || '';
      if (path) void copyArticleRichHtml(path);
      return;
    }
    const derivBtn = target.closest<HTMLButtonElement>('[data-deriv-carrier]');
    if (derivBtn) {
      ev.stopPropagation();
      const carrier = derivBtn.dataset.derivCarrier || '';
      const path = derivBtn.dataset.derivPath || '';
      const art = articles.find((a) => a.path === path);
      const title = art?.title || path;
      if (carrier === 'podcast') {
        void openPodcastModal(api, path, title);
      } else if (carrier === 'essay' && api.exportInteractiveEssay) {
        derivBtn.disabled = true;
        void api.exportInteractiveEssay(path)
          .then(({ job_id }) => waitForPublishJob(api, job_id))
          .then((job) => {
            if (job.status === 'failed') showToast(`导出失败：${job.error || '未知错误'}`, 'err');
            else { showToast('已导出可交互长文 HTML', 'ok'); void refresh(true); }
          })
          .catch((err: unknown) => showToast(`导出失败：${formatErrorMessage(err)}`, 'err'))
          .finally(() => { derivBtn.disabled = false; });
      } else if (carrier === 'pack') {
        openBatchPackModal(1, async (platforms) => {
          const label = platforms.join(' / ');
          try {
            const res = await api.batchPack([path], platforms);
            renderBatchResult('pack', res, label);
            showToast(`已打包 ${label}`, 'ok');
            await refresh(true);
          } catch (err) {
            showToast(`打包失败：${formatErrorMessage(err)}`, 'err');
          }
        });
      } else if (path) {
        window.location.hash = articleHref(path);
      }
      return;
    }
    const podBtn = target.closest<HTMLElement>('[data-pub-podcast]');
    if (podBtn) {
      ev.stopPropagation();
      void openPodcastModal(api, podBtn.dataset.pubPodcast || '', podBtn.dataset.pubPodcastTitle || '');
      return;
    }
    const essayBtn = target.closest<HTMLButtonElement>('[data-pub-essay]');
    if (essayBtn && api.exportInteractiveEssay) {
      ev.stopPropagation();
      const path = essayBtn.dataset.pubEssay || '';
      essayBtn.disabled = true;
      void api.exportInteractiveEssay(path)
        .then(({ job_id }) => waitForPublishJob(api, job_id))
        .then((job) => {
          if (job.status === 'failed') { showToast(`导出失败：${job.error || '未知错误'}`, 'err'); return; }
          const out = String((job.result as Record<string, unknown> | undefined)?.output || '');
          showToast(out ? `已导出交互长文：${out}` : '已导出可交互长文 HTML', 'ok');
        })
        .catch((err: unknown) => showToast(`导出失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => { essayBtn.disabled = false; });
      return;
    }
    const fbBtn = target.closest<HTMLElement>('[data-pub-fb]');
    if (fbBtn) {
      ev.stopPropagation();
      openFeedbackModal(api, fbBtn.dataset.pubFb || '', fbBtn.dataset.pubFbTitle || '');
      return;
    }
    const checksLink = target.closest<HTMLElement>('[data-pub-checks]');
    if (checksLink) {
      ev.stopPropagation();
      const path = checksLink.dataset.pubChecks || '';
      if (path) window.location.hash = articleHref(path, 'checks');
      return;
    }
    if (target.closest('[data-pub-pick]') || target.closest('[data-pub-stop]')) return;
    const card = target.closest<HTMLElement>('[data-pub-card]');
    if (card) {
      const path = card.dataset.pubCard || '';
      cursor = Number(card.dataset.pubIdx ?? -1);
      if (path) void openInspector(path);
    }
  };

  const onInput = (ev: Event): void => {
    const target = ev.target as HTMLElement;
    if (target.matches('[data-pub-search]')) {
      query = (target as HTMLInputElement).value;
      cursor = -1;
      syncUrl();
      renderAll();
    }
  };

  const onChange = (ev: Event): void => {
    const target = ev.target as HTMLElement;
    if (target.matches('[data-pub-sort]')) {
      sort = ((target as HTMLSelectElement).value as PublishSort) || 'default';
      cursor = -1;
      syncUrl();
      renderAll();
      return;
    }
    if (target.matches('[data-pub-sel-all]')) {
      const checked = (target as HTMLInputElement).checked;
      for (const a of currentList()) {
        if (checked) selected.add(a.path);
        else selected.delete(a.path);
      }
      renderAll();
      return;
    }
    if (target.matches('[data-pub-file-in]')) {
      const input = target as HTMLInputElement;
      if (input.files?.length) void handleDroppedFiles(input.files);
      input.value = '';
      return;
    }
    const pick = target.closest<HTMLInputElement>('[data-pub-pick]');
    if (!pick) return;
    const path = pick.dataset.pubPick || '';
    if (!path) return;
    if (pick.checked) selected.add(path);
    else selected.delete(path);
    renderBatchBar();
    pick.closest<HTMLElement>('[data-pub-card]')?.classList.toggle('is-selected', pick.checked);
    renderSubbar(currentList());
  };

  const onDocClick = (ev: MouseEvent): void => {
    if (!(ev.target instanceof Element)) return;
    const pop = q<HTMLElement>('[data-pub-import-pop]');
    if (pop && !pop.hidden && !ev.target.closest('[data-pub-import-pop]') && !ev.target.closest('[data-pub-import-toggle]')) {
      pop.hidden = true;
    }
  };

  const onKeydown = (ev: KeyboardEvent): void => {
    if (!isPublishVisible(host) || ev.isComposing || isOverlayOpen() || !(ev.target instanceof Element)) return;
    const inEditable = Boolean(ev.target.closest('input, textarea, select, button, [contenteditable]'));
    if (ev.key === '/' && !inEditable && !ev.metaKey && !ev.ctrlKey && !ev.altKey) {
      const searchInput = q<HTMLInputElement>('[data-pub-search]');
      if (searchInput) { ev.preventDefault(); searchInput.focus(); searchInput.select(); }
      return;
    }
    if (ev.key === 'Escape') {
      const importPop = q<HTMLElement>('[data-pub-import-pop]');
      if (importPop && !importPop.hidden) { importPop.hidden = true; return; }
      if (inspectedPath) { closeInspector(); return; }
      if (selected.size > 0 && !inEditable) { selected.clear(); renderAll(); }
      return;
    }
    if (inEditable) return;
    const list = currentList();
    if (!list.length) return;
    if (['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'j', 'k'].includes(ev.key)) {
      ev.preventDefault();
      cursor = stepGridCursor(cursor, list.length, ev.key, gridColumnCount());
      updateCursorOnly();
    } else if (ev.key === 'x' && cursor >= 0 && list[cursor]) {
      ev.preventDefault();
      const path = list[cursor].path;
      if (selected.has(path)) selected.delete(path);
      else selected.add(path);
      renderAll();
    } else if (ev.key === ' ' && cursor >= 0 && list[cursor]) {
      ev.preventDefault();
      const path = list[cursor].path;
      if (inspectedPath === path) closeInspector();
      else void openInspector(path);
    } else if (ev.key === 'Enter' && cursor >= 0 && list[cursor]) {
      ev.preventDefault();
      window.location.hash = editorialHref(list[cursor].path);
    }
  };

  const dropZone = q<HTMLElement>('[data-pub-drop]');
  const overlayEl = q<HTMLElement>('[data-pub-overlay]');
  const hasFiles = (ev: DragEvent): boolean =>
    Boolean(ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes('Files'));
  const onDragEnter = (ev: DragEvent): void => {
    if (!hasFiles(ev)) return;
    ev.preventDefault();
    dragDepth += 1;
    if (overlayEl) overlayEl.hidden = false;
  };
  const onDragOver = (ev: DragEvent): void => { if (hasFiles(ev)) ev.preventDefault(); };
  const onDragLeave = (ev: DragEvent): void => {
    if (!hasFiles(ev)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0 && overlayEl) overlayEl.hidden = true;
  };
  const onDrop = (ev: DragEvent): void => {
    if (!hasFiles(ev)) return;
    ev.preventDefault();
    dragDepth = 0;
    if (overlayEl) overlayEl.hidden = true;
    if (ev.dataTransfer?.files?.length) void handleDroppedFiles(ev.dataTransfer.files);
  };

  const scheduleRefresh = (): void => {
    if (!isPublishVisible(host)) { dirty = true; return; }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => { sseTimer = null; void refresh(true); }, 300);
  };

  const onHashChange = (): void => {
    if (/[?&]legacy_publish=(1|true)\b/i.test(window.location.hash)) { controller.destroy(); return; }
    if (!isPublishVisible(host)) return;
    const parsed = parsePublishStateHash(window.location.hash);
    if (parsed.filter !== filter || parsed.view !== viewMode || parsed.query !== query || parsed.sort !== sort) {
      filter = parsed.filter; viewMode = parsed.view; query = parsed.query; sort = parsed.sort;
      renderAll();
    }
    if (dirty) void refresh(true);
  };
  const onViewEnter = (ev: Event): void => {
    if (/[?&]legacy_publish=(1|true)\b/i.test(window.location.hash)) { controller.destroy(); return; }
    const detail = (ev as CustomEvent<{ view?: string }>).detail;
    if (detail?.view === 'publish') {
      const parsed = parsePublishStateHash(window.location.hash);
      filter = parsed.filter; viewMode = parsed.view; query = parsed.query; sort = parsed.sort;
      if (dirty || !loaded) void refresh(true);
      else renderAll();
    }
  };
  const unsubSse = sse.on('job.done', (data) => {
    const nested = data?.job && typeof data.job === 'object' ? (data.job as { kind?: string }) : null;
    const kind = String((data as { kind?: string } | null)?.kind ?? nested?.kind ?? '');
    if (!kind || SSE_PUBLISH_KINDS.has(kind)) scheduleRefresh();
  });

  root.addEventListener('click', onClick);
  root.addEventListener('input', onInput);
  root.addEventListener('change', onChange);
  dropZone?.addEventListener('dragenter', onDragEnter);
  dropZone?.addEventListener('dragover', onDragOver);
  dropZone?.addEventListener('dragleave', onDragLeave);
  dropZone?.addEventListener('drop', onDrop);
  document.addEventListener('click', onDocClick);
  document.addEventListener('keydown', onKeydown);
  window.addEventListener('ms:publish-changed', scheduleRefresh);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:view-enter', onViewEnter);

  const controller: PublishViewController = {
    refresh,
    destroy() {
      abortCtrl?.abort();
      inspectAbort?.abort();
      if (sseTimer) clearTimeout(sseTimer);
      unsubSse();
      root.removeEventListener('click', onClick);
      root.removeEventListener('input', onInput);
      root.removeEventListener('change', onChange);
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKeydown);
      window.removeEventListener('ms:publish-changed', scheduleRefresh);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:view-enter', onViewEnter);
      root.remove();
      if (legacyFetchInput && legacyFetchInput.dataset.msLegacyId === 'fetch-url') {
        legacyFetchInput.id = 'fetch-url';
        delete legacyFetchInput.dataset.msLegacyId;
      }
      for (const el of legacyHidden) el.classList.remove('ms-pub2-legacy-hidden');
      activeController = null;
    },
  };

  activeController = controller;
  renderAll();
  void refresh(true);
  return controller;
}

export default mountPublishView;
