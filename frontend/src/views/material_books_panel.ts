/**
 * `#material` 跨菜单工作流增强块（懒加载，零膨胀经典 `material-core.js` / `material.css`）：
 *
 * 1. 在 `#mat-dens` 追加第 4 枚 chip：`📚 整书`（`data-mdens="books"`），展示由 `GET /api/materials/books`
 *    驱动的可折叠书籍卡片，含 50 章/页分页展开与整书级快捷动作（拆书 / 创作工坊 / 流水线 / 创作篮）。
 * 2. 在 `#sel-bar` 多选栏追加 `⚡ 送入流水线` 与 `🧺 放入创作篮`。
 * 3. 书籍卡片级「⚡ 送入流水线」同样走同一弹窗（整书 `material_ids` 批量送）。
 *
 * 「送入流水线」弹窗（官方配方前置过滤 + 不兼容灰显）在 `material_pipeline_picker.ts`
 * ——原文件超 400 行门，按 Studio 2.0 Phase 1 正典 §4.2-6 拆至同级模块；
 * 本文件只保留兼容性判定谓词 `filterCompatiblePipelines` 与入口转调。
 */

import { getJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray } from '../core/staging_tray';
import { buildWorkflowHash } from '../core/workflow_context';
import { formatBookAuthor } from './material/sanitize';
import { openPipelinePicker } from './material_pipeline_picker';
import './material_books_panel.css';

export interface MaterialBookSummary {
  book_key: string;
  name: string;
  author?: string;
  source_name?: string;
  source_kind?: string;
  source_url?: string;
  book_url?: string;
  localbook_id?: string;
  chapter_count: number;
  distilled_count: number;
  bundle_id?: string;
  bundle_chapters_count?: number;
  material_ids: string[];
  updated_at?: string;
  deconstruct_run_id?: string;
}

export interface MaterialBookChapter {
  material_id?: string;
  chapter_index: number;
  chapter_title: string;
  distilled?: boolean;
  original_chars?: number;
  original_ref?: string;
  title?: string;
  excerpt?: string;
  starred?: boolean;
  read?: boolean;
}

export interface MaterialBooksResponse {
  ok: boolean;
  total_books: number;
  total_book_materials: number;
  books: MaterialBookSummary[];
  book?: MaterialBookSummary;
  chapters?: MaterialBookChapter[];
  pagination?: { page: number; page_size: number; total: number; pages: number };
}

export interface PipelineListEntry {
  id: string;
  name?: string;
  description?: string;
  nodes?: Array<{ id?: string; plugin?: string; kind?: string; inputs?: Record<string, unknown> }>;
}

interface ClassicState {
  mats?: Array<{ id: string; title?: string; type?: string; source_id?: string }>;
  /** 经典壳素材多选数组（Cmd/Ctrl+点卡片，`ui_src/views/material.js::selToggle` 维护）。
   *  2026-12-10 真浏览器走查判例：勿读 `state.sel`——那是文章编辑器文字选区
   *  （`article.js`），素材视图恒 null，误读会导致已选 N 条仍报「请先选择素材」。 */
  msel?: string[];
}

function readClassicState(): ClassicState {
  return ((window as unknown as { state?: ClassicState }).state) ?? {};
}

/** 单条流水线是否吃这些素材类型（类型级粗判，弹窗前置过滤用）。 */
export function isPipelineCompatibleWithTypes(
  pipeline: PipelineListEntry,
  materialTypes: string[],
): boolean {
  const types = new Set(materialTypes.map((t) => t.toLowerCase()));
  const hay = `${pipeline.id} ${pipeline.name ?? ''} ${pipeline.description ?? ''} ${(pipeline.nodes ?? []).map((n) => n.plugin ?? '').join(' ')}`.toLowerCase();
  if (types.size === 0) return true;
  if (types.has('video') && (hay.includes('video') || hay.includes('audio') || hay.includes('transcribe') || hay.includes('local-file'))) {
    return true;
  }
  if (types.has('image') && (hay.includes('image') || hay.includes('visual') || hay.includes('xhs') || hay.includes('ocr'))) {
    return true;
  }
  if ((types.has('text') || types.has('derived') || types.has('crawled') || types.has('link')) && (hay.includes('material') || hay.includes('article') || hay.includes('text') || hay.includes('summary'))) {
    return true;
  }
  return false;
}

/** 按所选素材类型（video/image/text/...）对流水线做兼容性排序与标注（纯函数，vitest 锁行为）。 */
export function filterCompatiblePipelines(
  pipelines: PipelineListEntry[],
  materialTypes: string[],
): Array<PipelineListEntry & { compatible: boolean }> {
  return pipelines
    .map((p) => ({ ...p, compatible: isPipelineCompatibleWithTypes(p, materialTypes) }))
    .sort((a, b) => Number(b.compatible) - Number(a.compatible));
}

/** 「⚡ 送入流水线」入口：弹窗本体在 `material_pipeline_picker.ts`（正典 §4.2-6）。 */
export function openMaterialPipelinePicker(materialIds: string[], materialTypes: string[] = []): void {
  openPipelinePicker(materialIds, materialTypes, isPipelineCompatibleWithTypes);
}

export function renderMaterialBookCard(book: MaterialBookSummary): string {
  const badges: string[] = [];
  if (book.source_name) badges.push(`<span class="badge">${escHtml(book.source_name)}</span>`);
  badges.push(`<span class="badge">${book.chapter_count} 章</span>`);
  if (book.distilled_count > 0) badges.push(`<span class="badge pass">已提炼 ${book.distilled_count}</span>`);
  if (book.bundle_id) badges.push(`<span class="badge">整书聚合包${book.bundle_chapters_count ? ` (${book.bundle_chapters_count}章)` : ''}</span>`);
  if (book.deconstruct_run_id) badges.push(`<span class="badge pass">已拆书</span>`);

  const authorLine = formatBookAuthor(book.author, book.source_name);

  return (
    `<article class="mat-book-card" data-book-key="${escHtml(book.book_key)}">` +
    `<div class="mat-book-head">` +
    `<div><h3 class="mat-book-title">📚 ${escHtml(book.name)}</h3>` +
    `<div class="mat-book-meta">${authorLine ? `<span>${escHtml(authorLine)}</span>` : ''}${badges.join('')}</div></div>` +
    `</div>` +
    `<div class="mat-book-acts">` +
    `<button class="btn" type="button" data-bk-act="expand">📖 展开章节</button>` +
    `<button class="btn" type="button" data-bk-act="decon">${book.deconstruct_run_id ? '查看拆书' : '拆书'}</button>` +
    `<button class="btn" type="button" data-bk-act="compose">✍ 送入创作工坊</button>` +
    `<button class="btn" type="button" data-bk-act="pipeline">⚡ 送入流水线</button>` +
    `<button class="btn" type="button" data-bk-act="tray">🧺 放入创作篮</button>` +
    `</div>` +
    `<div class="mat-book-chaps" data-bk-chaps hidden></div>` +
    `</article>`
  );
}

async function loadBookChapters(card: HTMLElement, bookKey: string, page = 1): Promise<void> {
  const slot = card.querySelector<HTMLElement>('[data-bk-chaps]');
  if (!slot) return;
  slot.hidden = false;
  slot.innerHTML = '<p class="action-hint">加载章节中…</p>';
  try {
    const res = await getJSON<MaterialBooksResponse>(
      `/api/materials/books?book=${encodeURIComponent(bookKey)}&page=${page}&page_size=50`,
    );
    const chaps = res.chapters ?? [];
    const pg = res.pagination ?? { page, page_size: 50, total: chaps.length, pages: 1 };
    if (!chaps.length) {
      slot.innerHTML = '<p class="action-hint">暂无章节记录。</p>';
      return;
    }
    const rows = chaps
      .map(
        (c) =>
          `<div class="mat-book-chap-row">` +
          `<span><b>#${c.chapter_index}</b> ${escHtml(c.chapter_title || c.title || '')}</span>` +
          `<span class="action-hint">${c.original_chars ? `${c.original_chars}字` : ''}${c.distilled ? ' · 已提炼' : ''}</span>` +
          `</div>`,
      )
      .join('');
    slot.innerHTML =
      `<div class="mat-book-chap-list">${rows}</div>` +
      `<div class="mat-book-pager">` +
      `<span>第 ${pg.page} / ${pg.pages} 页（共 ${pg.total} 章）</span>` +
      `<span style="display:flex;gap:6px">` +
      `<button class="btn btn-ghost" type="button" data-pg="${pg.page - 1}"${pg.page <= 1 ? ' disabled' : ''}>上一页</button>` +
      `<button class="btn btn-ghost" type="button" data-pg="${pg.page + 1}"${pg.page >= pg.pages ? ' disabled' : ''}>下一页</button>` +
      `</span></div>`;

    slot.querySelectorAll<HTMLButtonElement>('[data-pg]').forEach((b) => {
      b.addEventListener('click', () => {
        const nextPage = Number(b.getAttribute('data-pg') || '1');
        void loadBookChapters(card, bookKey, nextPage);
      });
    });
  } catch (err) {
    slot.innerHTML = `<p class="action-hint">章节加载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
  }
}

export async function renderMaterialBooksView(host: HTMLElement, query = ''): Promise<void> {
  host.innerHTML = '<p class="action-hint">正在聚合整书素材…</p>';
  try {
    const qs = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : '';
    const res = await getJSON<MaterialBooksResponse>(`/api/materials/books${qs}`);
    const books = res.books ?? [];
    if (!books.length) {
      host.innerHTML =
        `<div class="empty"><div class="empty-title">暂无书籍类素材</div>` +
        `<div class="empty-text">在「书籍」视图取文入库或使用整书聚合包后，此处会自动按书折叠聚合。</div>` +
        `<div class="action-row empty-actions"><a class="btn btn-primary" href="#books">去书籍视图</a></div></div>`;
      return;
    }
    host.innerHTML = books.map(renderMaterialBookCard).join('');
    const byKey = new Map(books.map((b) => [b.book_key, b]));

    host.querySelectorAll<HTMLElement>('.mat-book-card').forEach((card) => {
      const key = card.getAttribute('data-book-key') ?? '';
      const book = byKey.get(key);
      if (!book) return;
      card.querySelectorAll<HTMLButtonElement>('[data-bk-act]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const act = btn.getAttribute('data-bk-act');
          if (act === 'expand') {
            const slot = card.querySelector<HTMLElement>('[data-bk-chaps]');
            if (slot && !slot.hidden) {
              slot.hidden = true;
            } else {
              void loadBookChapters(card, key, 1);
            }
          } else if (act === 'decon') {
            window.location.hash = buildWorkflowHash('books', {
              tab: 'decon',
              ...(book.localbook_id
                ? { localBookId: book.localbook_id }
                : { sourceUrl: book.source_url, bookUrl: book.book_url }),
              name: book.name,
            });
          } else if (act === 'compose') {
            window.location.hash = buildWorkflowHash('compose', {
              from: 'book',
              book: book.book_key,
              title: book.name,
              mids: book.material_ids.slice(0, 20),
            });
          } else if (act === 'pipeline') {
            openMaterialPipelinePicker(book.material_ids, ['text']);
          } else if (act === 'tray') {
            stagingTray.add({
              id: `book:${book.book_key}`,
              kind: 'book',
              title: `《${book.name}》`,
              subtitle: `${book.chapter_count} 章${book.author ? ` · ${book.author}` : ''}`,
              ref: {
                bookKey: book.book_key,
                materialIds: book.material_ids,
                sourceUrl: book.source_url,
                bookUrl: book.book_url,
                localBookId: book.localbook_id,
              },
            });
            showToast(`已放入创作篮：《${book.name}》`, 'ok');
          }
        });
      });
    });
  } catch (err) {
    host.innerHTML = `<p class="action-hint">整书聚合加载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
  }
}

/** P1-2 预加工徽层：懒加载候选模块（接线段与幂等状态在 `material_enrich_badge.ts` 内）。 */
function injectEnrichBadge(): void {
  void import('./material_enrich_badge')
    .then((mod) => mod.mountMaterialEnrichBadgeFromClassicShell())
    .catch(() => undefined);
}

/** P2 高亮+矩阵接线：懒加载经典壳挂载模块（接线段在 `material_highlights_shell.ts` 内）。 */
function injectHighlightsAndMatrix(): void {
  void import('./material_highlights_shell')
    .then((mod) => mod.mountHighlightsAndMatrixFromClassicShell())
    .catch(() => undefined);
}

function injectDensityChipAndHost(): void {
  const dens = document.getElementById('mat-dens');
  const matList = document.getElementById('mat-list');
  if (!dens || !matList) return;

  let host = document.getElementById('mat-books-host');
  if (!host) {
    host = document.createElement('div');
    host.id = 'mat-books-host';
    host.className = 'mat-books-host';
    host.hidden = true;
    matList.insertAdjacentElement('afterend', host);
  }

  if (!dens.querySelector('[data-mdens="books"]')) {
    const btn = document.createElement('button');
    btn.className = 'chip';
    btn.setAttribute('data-mdens', 'books');
    btn.title = '按书折叠聚合，支持分页展开章节与整书级动作';
    btn.textContent = '📚 整书';
    dens.appendChild(btn);

    dens.addEventListener('click', (e) => {
      const chip = (e.target as HTMLElement).closest<HTMLElement>('[data-mdens]');
      if (!chip) return;
      const mode = chip.getAttribute('data-mdens');
      const booksHost = document.getElementById('mat-books-host');
      const listEl = document.getElementById('mat-list');
      const emptyEl = document.getElementById('mat-empty');
      if (!booksHost || !listEl) return;
      if (mode === 'books') {
        dens.querySelectorAll('.chip').forEach((c) => c.classList.toggle('is-active', c === chip));
        listEl.hidden = true;
        if (emptyEl) emptyEl.hidden = true;
        booksHost.hidden = false;
        const searchVal = (document.getElementById('mat-search') as HTMLInputElement | null)?.value ?? '';
        void renderMaterialBooksView(booksHost, searchVal);
      } else {
        booksHost.hidden = true;
        listEl.hidden = false;
      }
    });
  }
}

function injectSelectionBarActions(): void {
  const selBar = document.getElementById('sel-bar');
  if (!selBar || document.getElementById('mat-sel-pipe')) return;

  const pipeBtn = document.createElement('button');
  pipeBtn.id = 'mat-sel-pipe';
  pipeBtn.type = 'button';
  pipeBtn.className = 'btn';
  pipeBtn.textContent = '⚡ 送入流水线';

  const trayBtn = document.createElement('button');
  trayBtn.id = 'mat-sel-tray';
  trayBtn.type = 'button';
  trayBtn.className = 'btn';
  trayBtn.textContent = '🧺 放入创作篮';

  const clearBtn = document.getElementById('sel-clear');
  if (clearBtn) {
    selBar.insertBefore(pipeBtn, clearBtn);
    selBar.insertBefore(trayBtn, clearBtn);
  } else {
    selBar.appendChild(pipeBtn);
    selBar.appendChild(trayBtn);
  }

  pipeBtn.addEventListener('click', () => {
    const st = readClassicState();
    const ids = (st.msel ?? []).slice();
    const types = ids
      .map((id) => (st.mats ?? []).find((m) => m.id === id)?.type ?? 'text')
      .filter(Boolean);
    openMaterialPipelinePicker(ids, types);
  });

  trayBtn.addEventListener('click', () => {
    const st = readClassicState();
    const ids = (st.msel ?? []).slice();
    if (!ids.length) {
      showToast('请先选择素材', 'err');
      return;
    }
    const added = stagingTray.addMany(
      ids.map((id) => {
        const m = (st.mats ?? []).find((x) => x.id === id);
        return {
          id: `mat:${id}`,
          kind: 'material' as const,
          title: m?.title || id,
          subtitle: m?.type || 'material',
          ref: { materialId: id, mtype: m?.type || 'text' },
        };
      }),
    );
    showToast(`已将 ${ids.length} 条素材放入创作篮（新增 ${added} 条）`, 'ok');
  });
}

let mounted = false;

export function mountMaterialBooksPanel(): void {
  injectDensityChipAndHost();
  injectSelectionBarActions();
  injectEnrichBadge();
  injectHighlightsAndMatrix();
  if (mounted) return;
  mounted = true;

  const view = document.getElementById('view-material');
  if (view && typeof MutationObserver !== 'undefined') {
    const obs = new MutationObserver(() => {
      injectDensityChipAndHost();
      injectSelectionBarActions();
      injectEnrichBadge();
      injectHighlightsAndMatrix();
    });
    obs.observe(view, { childList: true, subtree: true });
  }
}
