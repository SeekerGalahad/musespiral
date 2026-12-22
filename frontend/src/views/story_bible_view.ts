/**
 * 逆向设定集（Story Bible）· #books 内「拆书」面板懒加载块（SB-M3 + 出口 A 增量同步 + 出口 D 直通写作台）。
 *
 * 唯一挂载入口：`deconstruct_panel.ts` ⑥「逆向设定集」的一处 `import('./story_bible_view')`
 * ——本模块（+ `story_bible_model.ts`）是独立懒加载 Chunk；差异对比抽屉与写作台导入向导
 * 拆在二级懒加载块 `story_bible_bridge.ts`，`dist/app.js` 零字节增量（设计 C3）。
 */

import { showToast, escHtml } from '../core/dom';
import { isAbortError } from '../core/api';
import './story_bible_view.css';
import {
  adoptConfirmMessage,
  adoptRequest,
  buildMatrixSnapshot,
  cardRequest,
  chapterOfNodeId,
  chapterSpanLabel,
  columnSubtotals,
  filterColumnItems,
  libraryRequest,
  matrixRequest,
  resolutionCheck,
  resolutionRequest,
  resolveRequest,
  resumeConfirmMessage,
  retryFailedCardsRequest,
  scoreHeadline,
  selectionKey,
  usageHeadline,
  type AdoptStatusFilter,
  type BibleCardRow,
  type BibleLibrary,
} from './story_bible_model';

export interface StoryBibleMountOptions {
  bookHash: string;
  /** 点矩阵里的章节点时回跳（拆书面板未接本地书时缺省只提示章号）。 */
  onJumpChapter?: (chapter: number) => void;
}

export interface StoryBibleHandle {
  refresh(): void;
  destroy(): void;
}

const BOOK_HASH_RE = /^[0-9a-f]{16}$/;
const NOOP_HANDLE: StoryBibleHandle = { refresh: () => undefined, destroy: () => undefined };
const errText = (err: unknown): string => (err instanceof Error ? err.message : String(err));

function confirmGate(title: string, message: string, okText: string): Promise<boolean> {
  const w = window as unknown as {
    askConfirm?: (o: { title?: string; message?: string; confirmText?: string }) => Promise<boolean>;
  };
  if (typeof w.askConfirm === 'function') return w.askConfirm({ title, message, confirmText: okText });
  return Promise.resolve(true);
}

export function mountStoryBibleView(host: HTMLElement | null, opts: StoryBibleMountOptions): StoryBibleHandle {
  if (!host) return NOOP_HANDLE;
  if (!BOOK_HASH_RE.test(String(opts?.bookHash || ''))) {
    host.innerHTML = '<p class="sb-err">book_hash 非法：须 16 位小写 hex（取 plan 返回的 book_hash）。</p>';
    return NOOP_HANDLE;
  }
  const root = host;
  const bookHash = String(opts.bookHash);
  const picked = new Set<string>();
  let lib: BibleLibrary | null = null;
  let statusFilter: AdoptStatusFilter = 'all';
  let query = '';
  let disposed = false;

  root.classList.add('sb-view');
  root.innerHTML =
    '<div class="sb-head"><b>逆向设定集</b><span class="sb-badge" id="sb-status">读取中…</span></div>' +
    '<p class="sb-score" id="sb-score"></p><p class="sb-note" id="sb-counts"></p><p class="sb-note" id="sb-usage" hidden></p>' +
    '<div class="action-row"><button class="btn" id="sb-refresh" type="button">刷新</button>' +
    '<button class="btn" id="sb-resolve" type="button">消歧校正</button>' +
    '<button class="btn" id="sb-matrix" type="button">情节矩阵</button>' +
    '<button class="btn" id="sb-retry-failed" type="button" hidden>🔁 重试失败卡</button>' +
    '<button class="btn" id="sb-to-book" type="button">导入写作台…</button>' +
    '<button class="btn btn-primary" id="sb-adopt" type="button" disabled>勾选入库</button></div>' +
    '<div class="sb-toolbar"><div class="sb-pills" id="sb-pills"></div>' +
    '<input type="search" class="sb-search" id="sb-search" placeholder="筛选标题、定位或摘要…" aria-label="筛选设定卡"></div>' +
    '<div class="sb-cols" id="sb-cols"></div>' +
    '<div class="sb-bulk" id="sb-bulk" hidden></div>' +
    '<div class="sb-side" id="sb-side"></div>';

  const q = <T extends Element = HTMLElement>(sel: string): T | null => root.querySelector<T>(sel);
  const paint = (sel: string, html: string): void => { const node = q(sel); if (node) node.innerHTML = html; };
  const fail = (sel: string, what: string, err: unknown): void => {
    if (!disposed && !isAbortError(err)) paint(sel, `<p class="sb-err">${escHtml(`${what}失败：${errText(err)}`)}</p>`);
  };

  function rowMap(): Map<string, BibleCardRow> {
    const map = new Map<string, BibleCardRow>();
    for (const col of (lib && lib.columns) || []) {
      for (const row of col.items || []) {
        map.set(selectionKey(row.sub_type, row.item_id), row);
      }
    }
    return map;
  }

  function statusCounts(): { all: number; none: number; changed: number; synced: number } {
    const out = { all: 0, none: 0, changed: 0, synced: 0 };
    for (const col of (lib && lib.columns) || []) {
      for (const row of col.items || []) {
        out.all += 1;
        const st = row.adopt_status || 'none';
        if (st === 'synced') out.synced += 1;
        else if (st === 'changed') out.changed += 1;
        else out.none += 1;
      }
    }
    return out;
  }

  function paintAdoptAndBulk(): void {
    const map = rowMap();
    let changedPicked = 0;
    picked.forEach((k) => {
      if (map.get(k)?.adopt_status === 'changed') changedPicked += 1;
    });

    const btn = q<HTMLButtonElement>('#sb-adopt');
    if (btn) {
      btn.disabled = picked.size === 0;
      btn.textContent = picked.size
        ? (changedPicked ? `入素材库（${picked.size} · 含 ${changedPicked} 待同步）` : `入素材库（${picked.size}）`)
        : '勾选入库';
    }

    const bulk = q<HTMLElement>('#sb-bulk');
    if (!bulk) return;
    if (picked.size === 0) {
      bulk.hidden = true;
      bulk.innerHTML = '';
      return;
    }
    bulk.hidden = false;
    bulk.innerHTML =
      `<span class="sb-bulk-info">已选 <b>${picked.size}</b> 张` +
      (changedPicked ? `（含 <b class="sb-bulk-warn">${changedPicked}</b> 张待同步）` : '') +
      '</span>' +
      '<div class="sb-bulk-acts">' +
      `<button class="btn btn-primary" id="sb-bulk-adopt" type="button">${changedPicked ? '对比并同步素材库' : '入素材库'}</button>` +
      '<button class="btn" id="sb-bulk-book" type="button">导入写作台…</button>' +
      '<button class="btn" id="sb-bulk-clear" type="button">清空</button></div>';

    bulk.querySelector('#sb-bulk-adopt')?.addEventListener('click', () => void doAdopt(q<HTMLElement>('#sb-bulk-adopt')));
    bulk.querySelector('#sb-bulk-book')?.addEventListener('click', () => void openBookWizard(Array.from(picked), q<HTMLElement>('#sb-bulk-book')));
    bulk.querySelector('#sb-bulk-clear')?.addEventListener('click', () => {
      picked.clear();
      paintColumns();
    });
  }

  function paintPills(): void {
    const cnt = statusCounts();
    const defs: Array<{ id: AdoptStatusFilter; label: string; n: number }> = [
      { id: 'all', label: '全部', n: cnt.all },
      { id: 'none', label: '未入库', n: cnt.none },
      { id: 'changed', label: '待同步', n: cnt.changed },
      { id: 'synced', label: '已同步', n: cnt.synced },
    ];
    paint('#sb-pills', defs.map((d) =>
      `<button type="button" class="sb-filter-pill${statusFilter === d.id ? ' is-on' : ''}${d.id === 'changed' && d.n > 0 ? ' has-alert' : ''}" data-st="${d.id}">` +
      `${d.label}<span class="sb-pill-n">${d.n}</span></button>`,
    ).join(''));
    root.querySelectorAll<HTMLElement>('.sb-filter-pill').forEach((pill) => {
      pill.addEventListener('click', () => {
        statusFilter = (pill.getAttribute('data-st') as AdoptStatusFilter) || 'all';
        paintPills();
        paintColumns();
      });
    });
  }

  function paintColumns(): void {
    const cols = (lib && lib.columns) || [];
    paint('#sb-cols', cols.map((col) => {
      const visible = filterColumnItems(col.items || [], statusFilter, query);
      const visKeys = visible.map((r) => selectionKey(r.sub_type, r.item_id));
      const allVisPicked = visKeys.length > 0 && visKeys.every((k) => picked.has(k));
      return (
        `<section class="sb-col"><h4 class="sb-col-h"><span>${escHtml(col.label)}</span>` +
        `<span class="sb-n">${visible.length}${visible.length !== (col.items || []).length ? `/${(col.items || []).length}` : ''}</span>` +
        (visKeys.length
          ? `<button type="button" class="sb-col-all" data-col="${escHtml(col.id)}">${allVisPicked ? '取消' : '全选'}</button>`
          : '') +
        '</h4>' +
        (visible.length
          ? visible.map((row) => {
              const key = selectionKey(row.sub_type, row.item_id);
              const st = row.adopt_status || 'none';
              const badge = st === 'synced'
                ? '<span class="sb-st is-synced" title="已与素材库同步">已入库</span>'
                : st === 'changed'
                  ? `<button type="button" class="sb-st is-changed" data-diff="${escHtml(key)}" title="设定集已更新，点击对比差异">待同步</button>`
                  : '';
              return (
                `<div class="sb-card">` +
                `<input type="checkbox" class="sb-pick" data-key="${escHtml(key)}"${picked.has(key) ? ' checked' : ''} aria-label="${escHtml(row.label || row.item_id)}">` +
                `<span class="sb-card-b" data-sub="${escHtml(row.sub_type)}" data-id="${escHtml(row.item_id)}">` +
                `<b>${escHtml(row.label || row.item_id)}</b>` +
                `<span class="sb-meta">${escHtml(row.role)} · ${escHtml(chapterSpanLabel(row.evidence_chapters))}</span>` +
                `</span>${badge}</div>`
              );
            }).join('')
          : '<p class="sb-empty">本栏暂无匹配卡片</p>') +
        '</section>'
      );
    }).join(''));

    root.querySelectorAll<HTMLInputElement>('.sb-pick').forEach((box) => box.addEventListener('change', () => {
      const key = box.getAttribute('data-key') || '';
      if (box.checked) picked.add(key); else picked.delete(key);
      paintAdoptAndBulk();
    }));
    root.querySelectorAll<HTMLElement>('.sb-col-all').forEach((btn) => btn.addEventListener('click', () => {
      const colId = btn.getAttribute('data-col') || '';
      const col = cols.find((c) => c.id === colId);
      if (!col) return;
      const visKeys = filterColumnItems(col.items || [], statusFilter, query).map((r) => selectionKey(r.sub_type, r.item_id));
      const allSelected = visKeys.length > 0 && visKeys.every((k) => picked.has(k));
      for (const k of visKeys) {
        if (allSelected) picked.delete(k); else picked.add(k);
      }
      paintColumns();
    }));
    root.querySelectorAll<HTMLElement>('.sb-card-b').forEach((cell) => {
      cell.addEventListener('click', () => void showCard(cell));
    });
    root.querySelectorAll<HTMLElement>('.sb-st.is-changed').forEach((btn) => {
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const key = btn.getAttribute('data-diff') || '';
        if (key) void openDiffDrawer([key], btn);
      });
    });
    paintAdoptAndBulk();
  }

  function paintLibrary(): void {
    if (lib) {
      paint('#sb-status', escHtml(`${lib.book_title || bookHash} · ${lib.status}`));
      paint('#sb-score', escHtml(scoreHeadline(lib)));
      paint('#sb-counts', escHtml(columnSubtotals(lib).map((c) => `${c.label} ${c.count}`).join(' · ')));
      const usageEl = q('#sb-usage');
      const uText = usageHeadline(lib);
      if (usageEl) {
        usageEl.hidden = !uText;
        usageEl.textContent = uText;
      }
      const retryBtn = q<HTMLButtonElement>('#sb-retry-failed');
      const failedCount = Number(lib.scorecard?.failed_cards_count || 0);
      if (retryBtn) {
        retryBtn.hidden = failedCount <= 0;
        retryBtn.textContent = `🔁 重试失败卡（${failedCount}）`;
      }
    }
    paintPills();
    paintColumns();
  }

  async function refresh(): Promise<void> {
    try {
      lib = await libraryRequest(bookHash);
      if (!disposed) paintLibrary();
    } catch (err) {
      fail('#sb-side', '设定集读取', err);
    }
  }

  async function showCard(cell: HTMLElement): Promise<void> {
    const sub = cell.getAttribute('data-sub') || '';
    const id = cell.getAttribute('data-id') || '';
    paint('#sb-side', '<p class="sb-empty">读取卡片…</p>');
    try {
      const detail = await cardRequest(bookHash, sub, id);
      if (!disposed) {
        paint('#sb-side', `<h4 class="sb-side-h">${escHtml(`${sub} / ${id}`)}</h4>` +
          `<pre class="sb-yaml">${escHtml(detail.yaml || '（空卡）')}</pre>`);
      }
    } catch (err) {
      fail('#sb-side', '卡片读取', err);
    }
  }

  async function openResolution(): Promise<void> {
    paint('#sb-side', '<p class="sb-empty">读取消歧表…</p>');
    try {
      const res = await resolutionRequest(bookHash);
      if (disposed) return;
      paint('#sb-side', '<h4 class="sb-side-h">消歧校正（resolution_map.yaml）</h4>' +
        `<textarea class="sb-editor" id="sb-yaml" aria-label="消歧表 YAML">${escHtml(res.yaml)}</textarea>` +
        '<div class="action-row"><button class="btn" id="sb-save" type="button">保存</button>' +
        '<button class="btn btn-primary" id="sb-resume" type="button">保存并续跑 Phase 3/4</button></div>' +
        (res.exists ? '<p class="sb-note">保存前自动把旧表备份为 .bak.&lt;ts&gt;。</p>'
          : '<p class="sb-note">尚无消歧表：先跑到 awaiting_review（Phase 2 检查点）。</p>'));
      const save = async (resume: boolean): Promise<void> => {
        const text = q<HTMLTextAreaElement>('#sb-yaml')?.value ?? '';
        const check = resolutionCheck(text);
        if (!check.ok) {
          showToast(check.message, 'err');
          return;
        }
        if (resume && !(await confirmGate('续跑设定集流水线', resumeConfirmMessage(), '保存并续跑'))) return;
        try {
          const out = await resolveRequest(bookHash, text, resume);
          showToast(resume ? `已续跑（job ${String(out.job_id || '')}）` : '消歧表已保存（旧表留 .bak）', 'ok');
          if (resume) void refresh();
        } catch (err) {
          if (!isAbortError(err)) showToast(errText(err), 'err');
        }
      };
      q('#sb-save')?.addEventListener('click', () => void save(false));
      q('#sb-resume')?.addEventListener('click', () => void save(true));
    } catch (err) {
      fail('#sb-side', '消歧表读取', err);
    }
  }

  function openMatrix(): void {
    const hosts = document.createElement('div');
    hosts.className = 'sb-dlg-host';
    document.body.appendChild(hosts);
    void import('./book_plot_matrix')
      .then((m) => m.openPlotMatrix({
        dialog: hosts,
        slug: `bible:${bookHash}`,
        externalOnly: true,
        returnFocus: q<HTMLElement>('#sb-matrix'),
        onJumpNode: (nodeId) => {
          const chapter = chapterOfNodeId(nodeId);
          if (!chapter) return;
          if (opts.onJumpChapter) opts.onJumpChapter(chapter);
          else showToast(`设定集第 ${chapter} 章（本面板未接本地书，未跳转）`, 'info');
        },
        load: async () => buildMatrixSnapshot(await matrixRequest(bookHash)),
      }))
      .catch((err) => {
        hosts.remove();
        showToast(`情节矩阵装载失败：${errText(err)}`, 'err');
      });
  }

  async function openDiffDrawer(keys: string[], returnFocus?: HTMLElement | null): Promise<void> {
    try {
      const m = await import('./story_bible_bridge');
      await m.openAdoptDiffDrawer({
        bookHash,
        bookTitle: (lib && lib.book_title) || '',
        pickedKeys: keys,
        returnFocus,
        onDone: () => {
          for (const k of keys) picked.delete(k);
          void refresh();
        },
      });
    } catch (err) {
      if (!isAbortError(err)) showToast(`差异对比抽屉装载失败：${errText(err)}`, 'err');
    }
  }

  async function openBookWizard(keys: string[], returnFocus?: HTMLElement | null): Promise<void> {
    try {
      const m = await import('./story_bible_bridge');
      await m.openImportBookWizard({
        bookHash,
        bookTitle: (lib && lib.book_title) || '',
        pickedKeys: keys,
        returnFocus,
        onDone: () => {
          picked.clear();
          void refresh();
        },
      });
    } catch (err) {
      if (!isAbortError(err)) showToast(`写作台导入向导装载失败：${errText(err)}`, 'err');
    }
  }

  async function doAdopt(returnFocus?: HTMLElement | null): Promise<void> {
    if (!picked.size) return;
    const map = rowMap();
    const keys = Array.from(picked);
    const hasChanged = keys.some((k) => map.get(k)?.adopt_status === 'changed');
    if (hasChanged) {
      await openDiffDrawer(keys, returnFocus || q<HTMLElement>('#sb-adopt'));
      return;
    }
    const ok = await confirmGate('设定卡入库', adoptConfirmMessage(picked.size, (lib && lib.book_title) || ''), '入库');
    if (!ok) return;
    try {
      const out = await adoptRequest(bookHash, picked);
      const added = Number(out.added || 0);
      const skipped = Number(out.skipped || 0);
      picked.clear();
      await refresh();
      const summary = skipped ? `新增 ${added} · 已同步跳过 ${skipped}` : `新增 ${added}`;
      showToast(`素材同步完成（${summary}，集合 ${String(out.collection_id || '')}）`, 'ok');
    } catch (err) {
      if (!isAbortError(err)) showToast(errText(err), 'err');
    }
  }

  q('#sb-refresh')?.addEventListener('click', () => void refresh());
  q('#sb-retry-failed')?.addEventListener('click', () => {
    const failedCount = Number(lib?.scorecard?.failed_cards_count || 0);
    if (failedCount <= 0) return;
    const btn = q<HTMLButtonElement>('#sb-retry-failed');
    void confirmGate(
      '重试失败设定卡',
      `将仅对 ${failedCount} 张合成失败的设定卡重新运行 Phase 3/4（Phase 1 账本与已成功卡片零重跑），确认提交？`,
      '开始重试',
    ).then(async (ok) => {
      if (!ok) return;
      if (btn) btn.disabled = true;
      try {
        const out = await retryFailedCardsRequest(bookHash);
        showToast(`已提交失败卡重试（job ${String(out.job_id || '')}），稍后点刷新查看`, 'ok');
      } catch (err) {
        if (!isAbortError(err)) showToast(`失败卡重试提交失败：${errText(err)}`, 'err');
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  });
  q('#sb-resolve')?.addEventListener('click', () => void openResolution());
  q('#sb-matrix')?.addEventListener('click', openMatrix);
  q('#sb-to-book')?.addEventListener('click', () => {
    const keys = picked.size ? Array.from(picked) : Array.from(rowMap().keys());
    void openBookWizard(keys, q<HTMLElement>('#sb-to-book'));
  });
  q('#sb-adopt')?.addEventListener('click', () => void doAdopt(q<HTMLElement>('#sb-adopt')));
  q<HTMLInputElement>('#sb-search')?.addEventListener('input', (ev) => {
    query = (ev.target as HTMLInputElement).value;
    paintColumns();
  });

  void refresh();

  return {
    refresh: () => void refresh(),
    destroy: () => {
      disposed = true;
      root.innerHTML = '';
    },
  };
}
