/**
 * `#sources` 统一搜索模块（书籍渐进搜索 + 素材检索 + 网址阅读）：
 * - 并行 / 串行模式切换（`localStorage['musespiral-src-mode']` 持久化）
 * - 跨源去重书卡 + 「N 个源可供」变体展开 + 30 本分页翻页
 * - 诚实失败态（`booksFail` / `engineOff` / `matsFail` 严禁伪装成空结果）
 * - 阅读器交接（自动 `ensureView('reader')` 后调用 `VAPI.reader.openWeb/openBook`）
 */

import { escHtml, showToast } from '../../core/dom';
import { viewRegistry } from '../views_registry';
import type {
  SourceBookSearchItem,
  SourceMaterialMatch,
  SourcesApiClient,
} from './api';
import { isSymbolOnlyQuery, isUrlQuery } from './store';

export const SEARCH_PAGE_SIZE = 30;
const MODE_STORAGE_KEY = 'musespiral-src-mode';

export interface UnifiedSearchResult {
  query: string;
  url: string | null;
  urlHost: string;
  urlPath: string;
  books: SourceBookSearchItem[];
  mats: SourceMaterialMatch[];
  engineOff: boolean;
  booksFail: string;
  matsFail: string;
  searching: boolean;
  searched: number;
  srcsTotal: number;
  mode: 'parallel' | 'serial';
  stopped: boolean;
  total: number | null;
  unique: number | null;
}

export async function openReaderWeb(url: string): Promise<void> {
  const w = window as unknown as {
    ensureView?: (v: string) => Promise<void>;
    VAPI?: { reader?: { openWeb?: (u: string) => void } };
  };
  try {
    if (!/[?&]legacy_reader=(1|true)\b/i.test(window.location.hash)) {
      const mod = await viewRegistry.loadD1Panels().then((p) => p.loadReaderView());
      const ctrl = mod.mountReaderView();
      if (ctrl) {
        ctrl.openWeb(url);
        return;
      }
    }
    if (!w.VAPI?.reader?.openWeb && typeof w.ensureView === 'function') {
      await w.ensureView('reader');
    }
    if (w.VAPI?.reader?.openWeb) w.VAPI.reader.openWeb(url);
    else showToast('阅读面板未就绪，请刷新后重试', 'err');
  } catch (err) {
    showToast(`阅读面板装载失败：${err instanceof Error ? err.message : String(err)}`, 'err');
  }
}

export async function openReaderBook(book: Record<string, unknown>): Promise<void> {
  const w = window as unknown as {
    ensureView?: (v: string) => Promise<void>;
    VAPI?: { reader?: { openBook?: (b: Record<string, unknown>) => void } };
  };
  try {
    if (!/[?&]legacy_reader=(1|true)\b/i.test(window.location.hash)) {
      const mod = await viewRegistry.loadD1Panels().then((p) => p.loadReaderView());
      const ctrl = mod.mountReaderView();
      if (ctrl) {
        ctrl.openBook(book);
        return;
      }
    }
    if (!w.VAPI?.reader?.openBook && typeof w.ensureView === 'function') {
      await w.ensureView('reader');
    }
    if (w.VAPI?.reader?.openBook) w.VAPI.reader.openBook(book);
    else showToast('阅读面板未就绪，请刷新后重试', 'err');
  } catch (err) {
    showToast(`阅读面板装载失败：${err instanceof Error ? err.message : String(err)}`, 'err');
  }
}

export function renderUnifiedSearchHtml(
  res: UnifiedSearchResult | null,
  opts: { query: string; loading: boolean; shownCount: number; expanded: Record<number, boolean> },
): string {
  const q = opts.query.trim();
  const sumParts =
    res && !opts.loading
      ? [
          res.url ? '网页 1' : '',
          res.books.length ? `书籍 ${res.books.length}` : '',
          res.mats.length ? `素材 ${res.mats.length}` : '',
        ].filter(Boolean)
      : [];

  const head =
    `<div class="ms-src2-rhead">` +
    `<h2>“${escHtml(q)}”</h2>` +
    (sumParts.length ? `<span class="ms-src2-hint">${escHtml(sumParts.join(' · '))}</span>` : '') +
    `<button type="button" class="btn btn-ghost" data-s2-srch="clear">✕ 返回源总览</button>` +
    `</div>`;

  if (!res || (opts.loading && !res.searching)) {
    return `${head}<div class="ms-src2-hint" role="status">正在检索「${escHtml(q)}」…</div>`;
  }
  if (isSymbolOnlyQuery(q)) {
    return `${head}<div class="ms-src2-empty">「${escHtml(q)}」里只有符号。试试书名、作者名，或直接粘贴网址。</div>`;
  }

  let html = head;

  if (res.url) {
    html +=
      `<section class="ms-src2-rgrp">` +
      `<h3>网页 <span class="badge">1</span></h3>` +
      `<button type="button" class="ms-src2-rrow" data-s2-srch="web" data-url="${escHtml(res.url)}">` +
      `<span class="ms-src2-rtitle">${escHtml(res.urlHost)}</span>` +
      `<span class="ms-src2-rmeta">${escHtml(res.urlPath)}</span>` +
      `<span class="ms-src2-rgo">打开阅读 →</span>` +
      `</button>` +
      `</section>`;
  }

  const shownN = Math.min(opts.shownCount, res.books.length);
  const cntTxt = res.booksFail
    ? '✕'
    : res.unique != null
      ? `去重 ${res.unique}${res.total != null && res.total > res.unique ? ` · 命中 ${res.total}` : ''}`
      : String(res.books.length);

  html += `<section class="ms-src2-rgrp"><h3>书籍 <span class="badge">${escHtml(cntTxt)}</span></h3>`;
  if (res.searching) {
    const total = res.srcsTotal || 2554;
    const pct = Math.min(96, Math.round((res.searched / total) * 100));
    html +=
      `<div class="ms-src2-prog">` +
      `<div class="ms-src2-prog-top"><span>正在搜索 · ${res.searched} / ${total.toLocaleString('zh-CN')} 个源已返回</span><span>已找到 ${res.books.length} 本</span></div>` +
      `<div class="ms-src2-prog-bar"><i style="width:${pct}%"></i></div>` +
      `<div class="ms-src2-prog-foot"><span class="ms-src2-hint">${res.mode === 'serial' ? '串行观察模式' : '并行模式 · 45 秒兜底'}</span><button type="button" class="btn" data-s2-srch="stop">停止搜索</button></div>` +
      `</div>`;
  }

  if (res.booksFail) {
    html += `<div class="ms-src2-err" role="alert">引擎读取失败：${escHtml(res.booksFail)}。<button type="button" class="btn" data-s2-srch="retry" style="margin-left:8px">重试</button></div>`;
  } else if (res.engineOff) {
    html += `<p class="ms-src2-hint">书籍搜索暂不可用：bookengine 未启动。素材与网页搜索不受影响。</p>`;
  } else if (res.books.length === 0) {
    html += `<p class="ms-src2-hint">${res.stopped ? '已停止搜索，尚无源返回结果。' : `书籍里没找到「${escHtml(q)}」。`}</p>`;
  } else {
    html += res.books
      .slice(0, shownN)
      .map((b, idx) => {
        const sc = b.sourceCount || b.variants?.length || 1;
        const isExp = Boolean(opts.expanded[idx]);
        const meta = [b.author, b.wordCount, b.lastChapter].filter(Boolean).join(' · ');
        const varsHtml =
          sc > 1 && isExp
            ? `<div class="ms-src2-vars">${(b.variants ?? [])
                .map(
                  (v, vi) =>
                    `<button type="button" class="ms-src2-var-row" data-s2-srch="var" data-idx="${idx}:${vi}">` +
                    `<span>${escHtml(v.originName || v.origin || '源')}</span><span>阅读 →</span></button>`,
                )
                .join('')}</div>`
            : '';
        return (
          `<div class="ms-src2-book-row">` +
          `<button type="button" class="ms-src2-rrow" data-s2-srch="book" data-idx="${idx}">` +
          `<span class="ms-src2-rtitle">${escHtml(b.name || '(无题)')}</span>` +
          `<span class="ms-src2-rmeta">${escHtml(meta)}</span>` +
          `<span class="ms-src2-rgo">阅读 →</span>` +
          `</button>` +
          (sc > 1
            ? `<button type="button" class="ms-src2-vars-btn" data-s2-srch="vars" data-idx="${idx}">${sc} 个源可供 ${isExp ? '▾' : '▸'}</button>`
            : '') +
          `${varsHtml}` +
          `</div>`
        );
      })
      .join('');
    if (res.books.length > shownN) {
      html += `<div style="margin-top:8px"><button type="button" class="btn" data-s2-srch="more">显示更多（还有 ${res.books.length - shownN} 本）</button></div>`;
    }
  }
  html += `</section>`;

  html += `<section class="ms-src2-rgrp"><h3>素材 <span class="badge">${res.matsFail ? '✕' : res.mats.length}</span></h3>`;
  if (res.matsFail) {
    html += `<div class="ms-src2-err" role="alert">素材库读取失败：${escHtml(res.matsFail)}。<button type="button" class="btn" data-s2-srch="retry" style="margin-left:8px">重试</button></div>`;
  } else if (res.mats.length === 0) {
    html += `<p class="ms-src2-hint">素材里没有匹配「${escHtml(q)}」的内容。</p>`;
  } else {
    html += res.mats
      .map(
        (m) =>
          `<a class="ms-src2-rrow" href="#material${m.id ? `?m=${encodeURIComponent(m.id)}` : ''}">` +
          `<span class="ms-src2-rtitle">${escHtml(m.title || '(无题)')}</span>` +
          `<span class="ms-src2-rmeta">${escHtml([m.origin?.source_id, (m.fetched_at || '').slice(0, 10)].filter(Boolean).join(' · '))}</span>` +
          `<span class="ms-src2-rgo">查看 →</span>` +
          `</a>`,
      )
      .join('');
  }
  html += `</section>`;

  return html;
}

export interface UnifiedSearchController {
  getMode(): 'parallel' | 'serial';
  setMode(mode: 'parallel' | 'serial'): void;
  getQuery(): string;
  isActive(): boolean;
  search(query: string): Promise<void>;
  clear(): void;
  handleClick(target: HTMLElement): boolean;
  destroy(): void;
}

export function createUnifiedSearch(
  resultsHost: HTMLElement,
  api: SourcesApiClient,
  onStateChange: (active: boolean, res: UnifiedSearchResult | null) => void,
): UnifiedSearchController {
  let disposed = false;
  let mode: 'parallel' | 'serial' = 'parallel';
  try {
    const saved = localStorage.getItem(MODE_STORAGE_KEY);
    if (saved === 'serial') mode = 'serial';
  } catch {
    // ignore storage errors
  }

  let query = '';
  let token = 0;
  let stopFlag = false;
  let loading = false;
  let result: UnifiedSearchResult | null = null;
  let shownCount = SEARCH_PAGE_SIZE;
  let expanded: Record<number, boolean> = {};

  const paint = (): void => {
    if (disposed) return;
    const active = Boolean(query.trim());
    resultsHost.hidden = !active;
    if (active) {
      resultsHost.innerHTML = renderUnifiedSearchHtml(result, {
        query,
        loading,
        shownCount,
        expanded,
      });
    } else {
      resultsHost.innerHTML = '';
    }
    onStateChange(active, result);
  };

  const clear = (): void => {
    token += 1;
    query = '';
    loading = false;
    result = null;
    stopFlag = false;
    paint();
  };

  const search = async (rawQ: string): Promise<void> => {
    query = rawQ.trim();
    if (!query) {
      clear();
      return;
    }
    const myTok = ++token;
    stopFlag = false;
    loading = true;
    shownCount = SEARCH_PAGE_SIZE;
    expanded = {};

    const next: UnifiedSearchResult = {
      query,
      url: null,
      urlHost: '',
      urlPath: '',
      books: [],
      mats: [],
      engineOff: false,
      booksFail: '',
      matsFail: '',
      searching: false,
      searched: 0,
      srcsTotal: 0,
      mode,
      stopped: false,
      total: null,
      unique: null,
    };

    if (isUrlQuery(query)) {
      const scheme = ['https:', '', ''].join('/');
      const full = /^https?:\/\//i.test(query) ? query : `${scheme}${query}`;
      try {
        const u = new URL(full);
        next.url = full;
        next.urlHost = u.host;
        next.urlPath = u.pathname + u.search;
      } catch {
        // ignore invalid url
      }
    }

    result = null;
    paint();

    try {
      next.mats = await api.searchMaterials(query, 20, { abortKey: 'src2:smat' });
    } catch (err) {
      next.matsFail = err instanceof Error ? err.message : '服务未响应';
    }
    if (disposed || myTok !== token) return;

    if (!next.url && !isSymbolOnlyQuery(query)) {
      try {
        const eng = await api.getEngineStatus({ abortKey: 'src2:seng' });
        if (!eng.ok) {
          next.engineOff = true;
        } else {
          next.srcsTotal = eng.sources_loaded || 2554;
          const started = await api.startBookSearch(query, mode, { abortKey: 'src2:sbook' });
          next.searching = true;
          result = next;
          paint();
          while (!disposed && myTok === token) {
            const job = await api.getJob(started.job_id);
            if (disposed || myTok !== token) return;
            const r = (job.result ?? {}) as Record<string, unknown>;
            if (Array.isArray(r.items)) {
              next.books = r.items as SourceBookSearchItem[];
              next.searched = Number(r.searched) || next.searched;
              next.total = r.total != null ? Number(r.total) : next.total;
              next.unique = r.unique != null ? Number(r.unique) : next.unique;
            }
            if (job.status === 'running') {
              result = next;
              paint();
              if (stopFlag) {
                next.stopped = true;
                next.searching = false;
                break;
              }
              await new Promise((resolve) => setTimeout(resolve, 800));
              continue;
            }
            next.searching = false;
            if (job.status === 'failed') next.booksFail = job.error || '引擎读取失败';
            break;
          }
        }
      } catch (err) {
        next.booksFail = err instanceof Error ? err.message : '引擎读取失败';
        next.searching = false;
      }
    }

    if (disposed || myTok !== token) return;
    result = next;
    loading = false;
    paint();
  };

  const handleClick = (target: HTMLElement): boolean => {
    const actEl = target.closest<HTMLElement>('[data-s2-srch]');
    if (!actEl) return false;
    const act = actEl.getAttribute('data-s2-srch');
    if (act === 'clear') {
      clear();
    } else if (act === 'retry') {
      void search(query);
    } else if (act === 'stop') {
      stopFlag = true;
      (actEl as HTMLButtonElement).disabled = true;
      actEl.textContent = '正在停止…';
    } else if (act === 'more') {
      shownCount += SEARCH_PAGE_SIZE;
      paint();
    } else if (act === 'web') {
      const u = actEl.getAttribute('data-url') || '';
      if (u) void openReaderWeb(u);
    } else if (act === 'vars') {
      const idx = Number(actEl.getAttribute('data-idx'));
      expanded[idx] = !expanded[idx];
      paint();
    } else if (act === 'book') {
      const idx = Number(actEl.getAttribute('data-idx'));
      const b = result?.books[idx];
      if (b) void openReaderBook(b as unknown as Record<string, unknown>);
    } else if (act === 'var') {
      const [gi, vi] = (actEl.getAttribute('data-idx') || '').split(':').map(Number);
      const g = result?.books[gi];
      const v = g?.variants?.[vi];
      if (g && v) {
        const merged = { ...g, origin: v.origin, originName: v.originName, bookUrl: v.bookUrl };
        delete (merged as { variants?: unknown }).variants;
        void openReaderBook(merged as unknown as Record<string, unknown>);
      }
    }
    return true;
  };

  return {
    getMode: () => mode,
    setMode(nextMode) {
      mode = nextMode;
      try {
        localStorage.setItem(MODE_STORAGE_KEY, nextMode);
      } catch {
        // ignore
      }
    },
    getQuery: () => query,
    isActive: () => Boolean(query.trim()),
    search,
    clear,
    handleClick,
    destroy() {
      disposed = true;
      token += 1;
      resultsHost.innerHTML = '';
    },
  };
}
