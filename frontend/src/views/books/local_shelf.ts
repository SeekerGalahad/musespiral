/**
 * `#books` 本地书架模块（Local TXT Bookshelf）：
 * - 路径导入（POST /api/localbook/add）
 * - 确定性渐变封面、编码徽章（UTF/GB/Big5）、万字进位、诚实展示 `structure === 'fixed'`
 * - 点击打开阅读器（VAPI.reader.openBook，必要时先 ensureView('reader')）
 * - 直达「🔬 拆书」与确认移除
 */

import { askDialogConfirm } from '../../core/dialogs';
import { escHtml, showToast } from '../../core/dom';
import { viewRegistry } from '../views_registry';
import type { BooksApiClient, LocalBookItem } from './api';
import { deterministicCoverGradient, formatEncodingClass, formatWanChars } from './store';

export interface LocalShelfCallbacks {
  api: BooksApiClient;
  onRefresh: () => Promise<void>;
  onOpenDeconstruct: (book: LocalBookItem) => void;
}

function confirmRemove(title: string): Promise<boolean> {
  return askDialogConfirm({
    title: '从本地书架移除',
    message: `确定将《${title}》从书架移除？原始 TXT 文件不会被删除。`,
    confirmText: '移除',
  });
}

/** 打开 Studio 阅读器阅读本地 TXT 书；优先走现代 TS 阅读面板，支持 `?legacy_reader=1` 回退旧壳。 */
export async function openLocalBookInReader(book: LocalBookItem): Promise<void> {
  const w = window as unknown as {
    ensureView?: (view: string) => Promise<void>;
    VAPI?: { reader?: { openBook?: (opts: Record<string, unknown>) => void } };
  };
  const payload = {
    origin: `localbook:${book.id}`,
    id: book.id,
    bookId: book.id,
    title: book.title || book.id,
    name: book.title || book.id,
    author: book.author || '',
  };
  try {
    if (!/[?&]legacy_reader=(1|true)\b/i.test(window.location.hash)) {
      const mod = await viewRegistry.loadD1Panels().then((p) => p.loadReaderView());
      const ctrl = mod.mountReaderView();
      if (ctrl) {
        ctrl.openBook(payload);
        return;
      }
    }
    if (!w.VAPI?.reader?.openBook && typeof w.ensureView === 'function') {
      await w.ensureView('reader');
    }
    if (w.VAPI?.reader?.openBook) {
      w.VAPI.reader.openBook(payload);
    } else {
      showToast('阅读器模块未就绪，请刷新页面后重试', 'err');
    }
  } catch (err) {
    showToast(`打开阅读器失败：${err instanceof Error ? err.message : String(err)}`, 'err');
  }
}

export function renderLocalShelfHtml(
  books: readonly LocalBookItem[],
  state: { loading: boolean; error: string },
): string {
  const addBar =
    `<div class="ms-bk2-local-bar">` +
    `<input class="input ms-bk2-path-in" type="text" data-bk2-local-path placeholder="输入本地 TXT 绝对路径（如 /Users/.../novel.txt）" aria-label="本地 TXT 路径">` +
    `<button type="button" class="btn btn-primary" data-bk2-local-add>导入本地 TXT</button>` +
    `</div>`;

  if (state.loading && books.length === 0) {
    return `${addBar}<div class="ms-bk2-hint">正在读取本地书架…</div>`;
  }
  if (state.error && books.length === 0) {
    return (
      `${addBar}<div class="ms-bk2-err" role="alert">` +
      `<p>本地书架加载失败：${escHtml(state.error)}</p>` +
      `<button type="button" class="btn" data-bk2-local-retry>重试</button>` +
      `</div>`
    );
  }
  if (books.length === 0) {
    return (
      `${addBar}<div class="ms-bk2-empty">` +
      `<div class="ms-bk2-empty-t">本地书架还没有书</div>` +
      `<p class="ms-bk2-hint">可在上方粘贴本地 TXT 路径导入，或在「搜索找书」详情页点击「📚 加入本地书架」。</p>` +
      `</div>`
    );
  }

  const cards = books
    .map((b) => {
      const grad = deterministicCoverGradient(b.id);
      const encCls = formatEncodingClass(b.charset);
      const wan = formatWanChars(b.chars);
      const chapLabel = b.structure === 'fixed'
        ? '<span class="badge warn" title="未识别章节标题，已按定长分段">未识别章节结构</span>'
        : `<span class="badge">${Number(b.chapters) || 0} 章</span>`;
      const encBadge = b.charset
        ? `<span class="badge${encCls ? ` ${encCls}` : ''}">${escHtml(b.charset)}</span>`
        : '';

      return (
        `<article class="ms-bk2-lcard" data-bk2-lid="${escHtml(b.id)}">` +
        `<div class="ms-bk2-lcover" style="background:${grad}" data-bk2-local-act="read" data-lid="${escHtml(b.id)}" role="button" tabindex="0" title="点击阅读">` +
        `<span class="ms-bk2-lcover-t">${escHtml((b.title || b.id).slice(0, 12))}</span>` +
        `</div>` +
        `<div class="ms-bk2-lbody">` +
        `<h3 class="ms-bk2-ltitle" data-bk2-local-act="read" data-lid="${escHtml(b.id)}">${escHtml(b.title || b.id)}</h3>` +
        `<div class="ms-bk2-lmeta">${b.author ? `<span>${escHtml(b.author)}</span>` : ''}${wan ? `<span>${escHtml(wan)}</span>` : ''}</div>` +
        `<div class="ms-bk2-lbadges">${chapLabel}${encBadge}</div>` +
        `<div class="ms-bk2-lacts">` +
        `<button type="button" class="btn btn-primary" data-bk2-local-act="read" data-lid="${escHtml(b.id)}">阅读</button>` +
        `<button type="button" class="btn" data-bk2-local-act="decon" data-lid="${escHtml(b.id)}">拆书</button>` +
        `<button type="button" class="btn btn-ghost is-danger" data-bk2-local-act="remove" data-lid="${escHtml(b.id)}">移除</button>` +
        `</div>` +
        `</div>` +
        `</article>`
      );
    })
    .join('');

  return `${addBar}<div class="ms-bk2-lgrid">${cards}</div>`;
}

export async function handleLocalShelfAction(
  container: HTMLElement,
  target: HTMLElement,
  books: readonly LocalBookItem[],
  cb: LocalShelfCallbacks,
): Promise<boolean> {
  if (target.closest('[data-bk2-local-retry]')) {
    await cb.onRefresh();
    return true;
  }

  if (target.closest('[data-bk2-local-add]')) {
    const input = container.querySelector<HTMLInputElement>('[data-bk2-local-path]');
    const path = (input?.value || '').trim();
    if (!path) {
      showToast('请输入本地 TXT 文件路径', 'err');
      return true;
    }
    const btn = target.closest<HTMLButtonElement>('[data-bk2-local-add]');
    if (btn) btn.disabled = true;
    try {
      await cb.api.addLocalBook(path);
      if (input) input.value = '';
      showToast('已加入本地书架', 'ok');
      await cb.onRefresh();
    } catch (err) {
      showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
    return true;
  }

  const actEl = target.closest<HTMLElement>('[data-bk2-local-act]');
  if (!actEl) return false;
  const act = actEl.getAttribute('data-bk2-local-act');
  const id = actEl.getAttribute('data-lid') || '';
  const book = books.find((b) => b.id === id);
  if (!book) return true;

  if (act === 'read') {
    await openLocalBookInReader(book);
  } else if (act === 'decon') {
    cb.onOpenDeconstruct(book);
  } else if (act === 'remove') {
    const ok = await confirmRemove(book.title || book.id);
    if (!ok) return true;
    try {
      await cb.api.removeLocalBook(book.id);
      showToast('已从书架移除', 'ok');
      await cb.onRefresh();
    } catch (err) {
      showToast(`移除失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  }
  return true;
}
