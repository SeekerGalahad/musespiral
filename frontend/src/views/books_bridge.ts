/**
 * `#books` 跨菜单工作流桥接块（懒加载，零膨胀经典 `books.html.js` / `books.css`）。
 *
 * 1. 在 `#bk-body` 顶部注入动作条 `#bk-wf-bar`：
 *    - ＋ 加入本地书架 / ⬇ 导出整本 TXT（调用 `POST /api/book/export_txt` + 下载 `/api/book/export/file?id=`）
 *    - 🔬 送入拆书实验室（`#books?tab=decon&sourceUrl=...&bookUrl=...&name=...`）
 *    - 🧺 放入创作篮
 * 2. 在 `#bk-opbar` 注入「整书聚合包（>30 章推荐，零 LLM）」开关；勾选该模式或已选 >30 章时，
 *    拦截默认 30 章上限提示，改发 `POST /api/materials/from-chapters { mode: "bundle", digest: false }`。
 */

import { postJSON, waitForJob } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray, type StagingTray, type TrayAddInput } from '../core/staging_tray';
import { buildWorkflowHash } from '../core/workflow_context';
import './books_bridge.css';

export interface ClassicBookState {
  bookUrl: string;
  sourceUrl: string;
  name: string;
  info?: { author?: string; name?: string; sourceName?: string } | null;
  toc: Array<{ url: string; index?: number; title?: string }>;
  sel: Record<string, boolean>;
}

function readClassicBK(): ClassicBookState | null {
  const bk = (window as unknown as { BK?: ClassicBookState }).BK;
  return bk && typeof bk === 'object' ? bk : null;
}

export function selectedChaptersFromBK(bk: ClassicBookState): Array<{ url: string; index: number; title: string }> {
  const out: Array<{ url: string; index: number; title: string }> = [];
  for (let i = 0; i < (bk.toc || []).length; i++) {
    const ch = bk.toc[i];
    if (bk.sel && bk.sel[ch.url]) {
      out.push({ url: ch.url, index: ch.index ?? i + 1, title: ch.title ?? `第${i + 1}章` });
    }
  }
  return out;
}

export function shouldUseBundleMode(selectedCount: number, bundleChecked: boolean): boolean {
  return bundleChecked || selectedCount > 30;
}

export function formatBookEngineError(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err);
  if (/bookengine|econnrefused|unavailable|离线|未启动/i.test(msg)) {
    return msg.includes('启动')
      ? msg
      : `本地书源引擎（bookengine）未启动或不可达，请先启动 bookengine 服务后重试（${msg}）`;
  }
  return msg;
}

export function buildTrayItemsFromBK(bk: ClassicBookState): TrayAddInput[] {
  const name = bk.info?.name || bk.name || '未命名书籍';
  const author = bk.info?.author || '';
  const sourceName = bk.info?.sourceName || '';
  const sel = selectedChaptersFromBK(bk);
  if (sel.length > 0) {
    return sel.map((ch) => ({
      id: `chapter:${bk.bookUrl}:${ch.index}`,
      kind: 'chapter' as const,
      title: `《${name}》第${ch.index}章 ${ch.title}`,
      subtitle: name,
      ref: {
        sourceUrl: bk.sourceUrl,
        bookUrl: bk.bookUrl,
        bookName: name,
        author,
        sourceName,
        chapter: ch,
      },
    }));
  }
  return [
    {
      id: `book:${bk.bookUrl}`,
      kind: 'book' as const,
      title: `《${name}》`,
      subtitle: `共 ${(bk.toc || []).length} 章`,
      ref: {
        sourceUrl: bk.sourceUrl,
        bookUrl: bk.bookUrl,
        author,
        sourceName,
        selectedCount: 0,
      },
    },
  ];
}

export function addBookSelectionToTray(
  bk: ClassicBookState,
  tray: StagingTray = stagingTray,
): { mode: 'chapters' | 'book'; count: number; bookName: string } {
  const bookName = bk.info?.name || bk.name || '未命名书籍';
  const items = buildTrayItemsFromBK(bk);
  if (items.length > 0 && items[0]?.kind === 'chapter') {
    tray.addMany(items);
    return { mode: 'chapters', count: items.length, bookName };
  }
  if (items[0]) {
    tray.add(items[0]);
  }
  return { mode: 'book', count: 1, bookName };
}

function triggerFileDownload(url: string, filename: string): void {
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => a.remove(), 100);
}

async function runBookExport(downloadAfter: boolean, statusEl: HTMLElement | null): Promise<void> {
  const bk = readClassicBK();
  if (!bk || !bk.sourceUrl || !bk.bookUrl) {
    showToast('当前未打开网络书籍详情', 'err');
    return;
  }
  const bookName = bk.info?.name || bk.name || '未命名书籍';
  const author = bk.info?.author || '';
  const selected = selectedChaptersFromBK(bk);
  if (statusEl) statusEl.textContent = '正在导出整书 TXT…';
  try {
    const res = await postJSON<{ ok: boolean; job_id?: string }>('/api/book/export_txt', {
      confirm: true,
      sourceUrl: bk.sourceUrl,
      bookUrl: bk.bookUrl,
      book: { name: bookName, author },
      ...(selected.length > 0 ? { chapters: selected } : {}),
      register_local: true,
    });
    if (!res.job_id) {
      showToast('导出任务未返回 job_id', 'err');
      if (statusEl) statusEl.textContent = '';
      return;
    }
    showToast(`已提交导出任务（${bookName}）`, 'info');
    const job = await waitForJob(res.job_id);
    const result = (job.result as Record<string, unknown>) || {};
    const localId = String(result.localbook_id || '');
    const dlUrl = String(result.download_url || (localId ? `/api/book/export/file?id=${encodeURIComponent(localId)}` : ''));
    if (statusEl) {
      statusEl.innerHTML = dlUrl
        ? `<span>已入本地书架</span> <a class="btn btn-ghost" href="${escHtml(dlUrl)}" download="${escHtml(bookName)}.txt">⬇ 下载 TXT</a>`
        : '<span>导出完成</span>';
    }
    showToast(`《${bookName}》已导出并注册到本地书架`, 'ok');
    if (downloadAfter && dlUrl) {
      triggerFileDownload(dlUrl, `${bookName}.txt`);
    }
  } catch (err) {
    const msg = formatBookEngineError(err);
    if (statusEl) statusEl.textContent = `导出失败：${msg}`;
    showToast(`导出失败：${msg}`, 'err');
  }
}

async function runBundleImport(bk: ClassicBookState, chapters: Array<{ url: string; index: number; title: string }>): Promise<void> {
  const bookName = bk.info?.name || bk.name || '未命名书籍';
  const author = bk.info?.author || '';
  showToast(`正在以整书聚合包入库（${chapters.length} 章，零 LLM）…`, 'info');
  try {
    const res = await postJSON<{ ok: boolean; job_id?: string }>('/api/materials/from-chapters', {
      confirm: true,
      sourceUrl: bk.sourceUrl,
      bookUrl: bk.bookUrl,
      book: { name: bookName, author, sourceName: bk.info?.sourceName || '' },
      chapters,
      digest: false,
      mode: 'bundle',
    });
    if (res.job_id) {
      await waitForJob(res.job_id);
      showToast(`《${bookName}》整书聚合包已入素材库（${chapters.length} 章）`, 'ok');
    }
  } catch (err) {
    showToast(`聚合包入库失败：${formatBookEngineError(err)}`, 'err');
  }
}

function injectBookWorkflowBar(): void {
  const body = document.getElementById('bk-body');
  if (!body || document.getElementById('bk-wf-bar')) return;

  const bar = document.createElement('div');
  bar.id = 'bk-wf-bar';
  bar.className = 'bk-wf-bar';
  bar.innerHTML =
    `<button class="btn" type="button" id="bk-wf-local">＋ 加入本地书架</button>` +
    `<button class="btn" type="button" id="bk-wf-txt">⬇ 导出整本 TXT</button>` +
    `<button class="btn btn-primary" type="button" id="bk-wf-decon">🔬 送入拆书实验室</button>` +
    `<button class="btn" type="button" id="bk-wf-tray">🧺 放入创作篮</button>` +
    `<span class="bk-wf-status" id="bk-wf-status"></span>`;

  body.insertBefore(bar, body.firstChild);
  const statusEl = bar.querySelector<HTMLElement>('#bk-wf-status');

  bar.querySelector('#bk-wf-local')?.addEventListener('click', () => {
    void runBookExport(false, statusEl);
  });

  bar.querySelector('#bk-wf-txt')?.addEventListener('click', () => {
    void runBookExport(true, statusEl);
  });

  bar.querySelector('#bk-wf-decon')?.addEventListener('click', () => {
    const bk = readClassicBK();
    if (!bk || !bk.sourceUrl || !bk.bookUrl) {
      showToast('当前未打开网络书籍详情', 'err');
      return;
    }
    window.location.hash = buildWorkflowHash('books', {
      tab: 'decon',
      sourceUrl: bk.sourceUrl,
      bookUrl: bk.bookUrl,
      name: bk.info?.name || bk.name || '',
    });
  });

  bar.querySelector('#bk-wf-tray')?.addEventListener('click', () => {
    const bk = readClassicBK();
    if (!bk || !bk.bookUrl) {
      showToast('当前未打开书籍详情', 'err');
      return;
    }
    const res = addBookSelectionToTray(bk);
    if (res.mode === 'chapters') {
      showToast(`已将《${res.bookName}》的 ${res.count} 章放入创作篮`, 'ok');
    } else {
      showToast(`已放入创作篮：《${res.bookName}》`, 'ok');
    }
  });
}

function injectBundleOption(): void {
  const opbar = document.getElementById('bk-opbar');
  const importBtn = document.getElementById('bk-import-btn');
  if (!opbar || !importBtn || document.getElementById('bk-bundle-toggle')) return;

  const lbl = document.createElement('label');
  lbl.className = 'bk-bundle-label';
  lbl.title = '整书聚合包模式：零 LLM、单条主记录入库，支持最多 2000 章';
  lbl.innerHTML = `<input type="checkbox" id="bk-bundle-toggle"> 整书聚合包（>30 章推荐，零 LLM）`;
  opbar.insertBefore(lbl, importBtn);

  // Capture-phase intercept so >30 chapters or explicit bundle mode bypasses classic 30-chapter cap
  importBtn.addEventListener(
    'click',
    (e) => {
      const bk = readClassicBK();
      if (!bk) return;
      const chapters = selectedChaptersFromBK(bk);
      const toggle = document.getElementById('bk-bundle-toggle') as HTMLInputElement | null;
      if (!chapters.length) return;
      if (shouldUseBundleMode(chapters.length, Boolean(toggle?.checked))) {
        e.stopImmediatePropagation();
        e.preventDefault();
        void runBundleImport(bk, chapters);
      }
    },
    true,
  );
}

let mounted = false;

export function mountBooksBridge(): void {
  if (mounted) {
    injectBookWorkflowBar();
    injectBundleOption();
    return;
  }
  mounted = true;
  injectBookWorkflowBar();
  injectBundleOption();

  const view = document.getElementById('view-books');
  if (view && typeof MutationObserver !== 'undefined') {
    const obs = new MutationObserver(() => {
      injectBookWorkflowBar();
      injectBundleOption();
    });
    obs.observe(view, { childList: true, subtree: true });
  }
}
