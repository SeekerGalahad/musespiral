/**
 * `#books` 书籍详情与原生工作流操作栏（零 MutationObserver 补丁）：
 * - 并行拉取 `GET /api/book/info` + `GET /api/book/toc`
 * - 按卷分组目录 + 关键词筛选（不破坏已选集）+ 快捷勾选（全选 / 前5 / 前10 / 区间 / 清空）
 * - AI 摘要开关持久化（`localStorage['musespiral-book-digest']`）
 * - 整书聚合包模式（`>30` 章或勾选即 `mode: 'bundle', digest: false`）
 * - 原生工作流按钮：📥 收入素材库（含步级进度与协作取消）、📚 加入本地书架、⬇ 导出整本 TXT、
 *   🔬 送入拆书实验室、🧺 放入创作篮
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import { on as sseOn, type SseHandler } from '../../core/sse';
import { stagingTray } from '../../core/staging_tray';
import type { BookChapter, BookInfo, BookJobStep, BooksApiClient } from './api';
import {
  deterministicCoverGradient,
  filterChapters,
  formatBookEngineError,
  groupChaptersByVolume,
  selectChapterPreset,
  shouldUseBundleMode,
} from './store';

const DIGEST_STORAGE_KEY = 'musespiral-book-digest';

export interface BookDetailTarget {
  sourceUrl: string;
  bookUrl: string;
  name: string;
}

export interface BookDetailDeps {
  api: BooksApiClient;
  onBack: () => void;
  onOpenDeconstruct: (target: BookDetailTarget) => void;
  onLocalShelfUpdated: () => void;
  sseOn?: <T = Record<string, unknown>>(eventType: string, handler: SseHandler<T>) => () => void;
}

export interface BookDetailHandle {
  load(target: BookDetailTarget): Promise<void>;
  getSelectedCount(): number;
  destroy(): void;
}

function readDigestPref(): boolean {
  try {
    return localStorage.getItem(DIGEST_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

function writeDigestPref(on: boolean): void {
  try {
    localStorage.setItem(DIGEST_STORAGE_KEY, on ? '1' : '0');
  } catch {
    // ignore storage quota/sandbox error
  }
}

export function createBookDetail(container: HTMLElement, deps: BookDetailDeps): BookDetailHandle {
  const subscribeSse = deps.sseOn ?? sseOn;
  let disposed = false;
  let target: BookDetailTarget | null = null;
  let info: BookInfo | null = null;
  let chapters: BookChapter[] = [];
  let selected = new Set<number>();
  let collapsedVolumes = new Set<string>();
  let filterQuery = '';
  let digestEnabled = readDigestPref();
  let bundleChecked = false;
  let loading = false;
  let errorMsg = '';

  let activeJobId = '';
  let activeJobKind = '';
  let activeJobPhase = '';
  let activeSteps: BookJobStep[] = [];
  let exportDownloadUrl = '';
  let sseUnsub: (() => void) | null = null;

  const stopJobTracking = (): void => {
    sseUnsub?.();
    sseUnsub = null;
  };

  const getSelectedChapters = (): Array<{ title: string; url: string }> => {
    const out: Array<{ title: string; url: string }> = [];
    chapters.forEach((ch, idx) => {
      if (selected.has(idx) && ch.url) {
        out.push({ title: ch.title || `第 ${idx + 1} 章`, url: ch.url });
      }
    });
    return out;
  };

  const renderProgressBlock = (): string => {
    if (!activeJobId && !exportDownloadUrl) return '';
    const stepsHtml = activeSteps.length
      ? `<div class="ms-bk2-steps">${activeSteps
          .map(
            (s, i) =>
              `<div class="ms-bk2-step is-${escHtml(s.status || 'pending')}">` +
              `<span>[${i + 1}/${activeSteps.length}] ${escHtml(s.title || s.step || '步骤')}</span>` +
              (s.detail ? `<span class="ms-bk2-step-d">${escHtml(s.detail)}</span>` : '') +
              `</div>`,
          )
          .join('')}</div>`
      : '';
    const dlHtml = exportDownloadUrl
      ? `<a class="btn btn-primary" href="${escHtml(exportDownloadUrl)}" download>⬇ 下载导出的 TXT</a>`
      : '';
    const cancelHtml = activeJobId
      ? `<button type="button" class="btn btn-ghost is-danger" data-bk2-det="cancel-job">取消任务</button>`
      : '';
    return (
      `<div class="ms-bk2-jobbar">` +
      `<div class="ms-bk2-jobbar-top">` +
      `<span>${activeJobId ? `后台任务运行中（${escHtml(activeJobKind)}）${activeJobPhase ? ` · ${escHtml(activeJobPhase)}` : ''}` : '导出已完成'}</span>` +
      `<div class="ms-bk2-acts">${dlHtml}${cancelHtml}</div>` +
      `</div>` +
      `${stepsHtml}` +
      `</div>`
    );
  };

  const render = (): void => {
    if (disposed) return;
    if (!target) {
      container.innerHTML = '';
      return;
    }

    const backBar =
      `<div class="ms-bk2-det-top">` +
      `<button type="button" class="btn" data-bk2-det="back">← 返回搜索</button>` +
      `<span class="ms-bk2-det-src">${escHtml(info?.sourceName || target.sourceUrl)}</span>` +
      `</div>`;

    if (loading) {
      container.innerHTML = `${backBar}<div class="ms-bk2-hint">正在加载《${escHtml(target.name || '书籍')}》详情与目录…</div>`;
      return;
    }
    if (errorMsg) {
      container.innerHTML =
        `${backBar}<div class="ms-bk2-err" role="alert">` +
        `<p>加载失败：${escHtml(errorMsg)}</p>` +
        `<button type="button" class="btn" data-bk2-det="retry">重试</button>` +
        `</div>`;
      return;
    }

    const title = info?.name || target.name || '未命名书籍';
    const author = info?.author || '未知作者';
    const useBundle = shouldUseBundleMode(selected.size, bundleChecked);
    const selectableTotal = chapters.filter((c) => !c.isVolume && Boolean(c.url)).length;

    const groups = groupChaptersByVolume(chapters);
    const tocHtml = groups
      .map((g) => {
        const matched = filterChapters(g.chapters, filterQuery);
        if (filterQuery && matched.length === 0) return '';
        const collapsed = collapsedVolumes.has(g.name);
        const rowsHtml = collapsed
          ? ''
          : `<div class="ms-bk2-ch-grid">${matched
              .map((ch) => {
                const isSel = selected.has(ch.idx);
                return (
                  `<label class="ms-bk2-ch${isSel ? ' is-sel' : ''}">` +
                  `<input type="checkbox" data-bk2-ch="${ch.idx}"${isSel ? ' checked' : ''}>` +
                  `<span class="ms-bk2-ch-t" title="${escHtml(ch.title)}">${escHtml(ch.title)}</span>` +
                  `</label>`
                );
              })
              .join('')}</div>`;
        return (
          `<section class="ms-bk2-vol">` +
          `<button type="button" class="ms-bk2-vol-h" data-bk2-vol="${escHtml(g.name)}">` +
          `<span>${collapsed ? '▸' : '▾'} ${escHtml(g.name)}</span>` +
          `<span class="ms-bk2-vol-n">${matched.length} 章</span>` +
          `</button>` +
          `${rowsHtml}` +
          `</section>`
        );
      })
      .join('');

    const coverGrad = deterministicCoverGradient(target.bookUrl || title);
    const coverHtml = info?.coverUrl
      ? `<img class="ms-bk2-det-cover" src="${escHtml(info.coverUrl)}" alt="${escHtml(title)}" loading="lazy">`
      : `<div class="ms-bk2-det-cover is-gen" style="background:${coverGrad}">${escHtml(title.slice(0, 8))}</div>`;

    container.innerHTML =
      `${backBar}` +
      `<div class="ms-bk2-det-hero">` +
      `${coverHtml}` +
      `<div class="ms-bk2-det-meta">` +
      `<h2 class="ms-bk2-det-title">${escHtml(title)}</h2>` +
      `<div class="ms-bk2-det-sub">` +
      `<span>作者：${escHtml(author)}</span>` +
      (info?.kind ? `<span>分类：${escHtml(info.kind)}</span>` : '') +
      (info?.wordCount ? `<span>字数：${escHtml(String(info.wordCount))}</span>` : '') +
      `<span>共 ${selectableTotal} 章</span>` +
      `</div>` +
      (info?.intro ? `<p class="ms-bk2-det-intro">${escHtml(info.intro)}</p>` : '') +
      `<div class="ms-bk2-wfbar">` +
      `<button type="button" class="btn btn-primary" data-bk2-det="import-mat"${selected.size === 0 || Boolean(activeJobId) ? ' disabled' : ''}>📥 收入素材库（${selected.size} 章）</button>` +
      `<button type="button" class="btn" data-bk2-det="add-local"${Boolean(activeJobId) ? ' disabled' : ''}>📚 加入本地书架</button>` +
      `<button type="button" class="btn" data-bk2-det="export-txt"${Boolean(activeJobId) ? ' disabled' : ''}>⬇ 导出整本 TXT</button>` +
      `<button type="button" class="btn" data-bk2-det="decon">送入拆书实验室</button>` +
      `<button type="button" class="btn" data-bk2-det="tray"${selected.size === 0 ? ' disabled' : ''}>🧺 放入创作篮</button>` +
      `</div>` +
      `<div class="ms-bk2-opts">` +
      `<label class="ms-bk2-chk"><input type="checkbox" data-bk2-opt="bundle"${useBundle ? ' checked' : ''}> 整书聚合包模式（>30 章自动启用，免逐章碎片化）</label>` +
      `<label class="ms-bk2-chk"><input type="checkbox" data-bk2-opt="digest"${digestEnabled && !useBundle ? ' checked' : ''}${useBundle ? ' disabled' : ''}> 入库时生成 AI 摘要${useBundle ? '（聚合包模式自动关闭）' : ''}</label>` +
      `</div>` +
      `</div>` +
      `</div>` +
      `${renderProgressBlock()}` +
      `<div class="ms-bk2-toc-bar">` +
      `<div class="ms-bk2-acts">` +
      `<button type="button" class="chip" data-bk2-sel="all">全选</button>` +
      `<button type="button" class="chip" data-bk2-sel="l5">前 5 章</button>` +
      `<button type="button" class="chip" data-bk2-sel="l10">前 10 章</button>` +
      `<button type="button" class="chip" data-bk2-sel="none">清空</button>` +
      `<span class="ms-bk2-range">` +
      `<input type="number" class="input ms-bk2-r-in" min="1" placeholder="起" data-bk2-r-start aria-label="起始章">` +
      `<span>–</span>` +
      `<input type="number" class="input ms-bk2-r-in" min="1" placeholder="止" data-bk2-r-end aria-label="结束章">` +
      `<button type="button" class="chip" data-bk2-sel="range">按区间选</button>` +
      `</span>` +
      `</div>` +
      `<input type="search" class="input ms-bk2-toc-filter" placeholder="筛选章节标题（保留已选）…" value="${escHtml(filterQuery)}" data-bk2-toc-filter aria-label="筛选章节">` +
      `</div>` +
      `<div class="ms-bk2-toc">${tocHtml || '<div class="ms-bk2-hint">没有匹配的章节</div>'}</div>`;
  };

  const trackBackgroundJob = async (
    jobId: string,
    kindLabel: string,
    onDone: (job: Record<string, unknown>) => void,
  ): Promise<void> => {
    stopJobTracking();
    activeJobId = jobId;
    activeJobKind = kindLabel;
    activeJobPhase = '排队中…';
    activeSteps = [];
    render();

    sseUnsub = subscribeSse<Record<string, unknown>>('job.phase', (data) => {
      if (disposed || String(data.job_id ?? '') !== jobId) return;
      activeJobPhase = String(data.phase ?? '');
      render();
    });

    try {
      const job = await deps.api.waitJob(jobId);
      if (disposed) return;
      stopJobTracking();
      activeJobId = '';
      if (String(job.status ?? '') === 'failed') {
        showToast(`${kindLabel}失败：${formatBookEngineError(job.error)}`, 'err');
      } else {
        onDone(job);
      }
    } catch (err) {
      if (!disposed) {
        stopJobTracking();
        activeJobId = '';
        showToast(`${kindLabel}异常：${formatBookEngineError(err)}`, 'err');
      }
    } finally {
      if (!disposed) render();
    }
  };

  const onClick = (ev: MouseEvent): void => {
    const el = ev.target as HTMLElement | null;
    if (!el || !target) return;

    const detAct = el.closest<HTMLElement>('[data-bk2-det]')?.getAttribute('data-bk2-det');
    if (detAct === 'back') {
      deps.onBack();
      return;
    }
    if (detAct === 'retry') {
      void load(target);
      return;
    }
    if (detAct === 'decon') {
      deps.onOpenDeconstruct({
        sourceUrl: target.sourceUrl,
        bookUrl: target.bookUrl,
        name: info?.name || target.name,
      });
      return;
    }
    if (detAct === 'tray') {
      const chosen = getSelectedChapters();
      if (!chosen.length) return;
      const bookName = info?.name || target.name || '未命名书籍';
      const added = stagingTray.addMany(
        chosen.map((ch, idx) => ({
          id: `bookch:${target!.bookUrl}:${idx}:${ch.title}`,
          kind: 'chapter' as const,
          title: `${bookName} · ${ch.title}`,
          subtitle: info?.author || info?.sourceName || '书源章节',
          ref: {
            sourceUrl: target!.sourceUrl,
            bookUrl: target!.bookUrl,
            bookName,
            chapterTitle: ch.title,
            chapterUrl: ch.url,
          },
        })),
      );
      showToast(`已将 ${chosen.length} 章放入创作篮（新增 ${added} 项）`, 'ok');
      return;
    }
    if (detAct === 'import-mat') {
      const chosen = getSelectedChapters();
      if (!chosen.length) {
        showToast('请先选择至少 1 个章节', 'err');
        return;
      }
      const useBundle = shouldUseBundleMode(chosen.length, bundleChecked);
      void deps.api
        .importChaptersToMaterials({
          sourceUrl: target.sourceUrl,
          bookUrl: target.bookUrl,
          book: {
            name: info?.name || target.name || '未命名书籍',
            author: info?.author,
            sourceName: info?.sourceName,
          },
          chapters: chosen,
          digest: useBundle ? false : digestEnabled,
          ...(useBundle ? { mode: 'bundle' as const } : {}),
        })
        .then((res) => {
          showToast(useBundle ? '整书聚合包入库任务已提交' : '章节入库任务已提交', 'ok');
          return trackBackgroundJob(res.job_id, '取文入素材库', () => {
            showToast('章节已收入素材库', 'ok');
            window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'books' } }));
          });
        })
        .catch((err) => {
          showToast(`提交失败：${formatBookEngineError(err)}`, 'err');
        });
      return;
    }
    if (detAct === 'add-local' || detAct === 'export-txt') {
      const registerLocal = detAct === 'add-local';
      const chosen = getSelectedChapters();
      exportDownloadUrl = '';
      void deps.api
        .exportBookTxt({
          sourceUrl: target.sourceUrl,
          bookUrl: target.bookUrl,
          book: { name: info?.name || target.name || '未命名书籍', author: info?.author },
          ...(chosen.length > 0 && chosen.length < chapters.length ? { chapters: chosen } : {}),
          register_local: registerLocal,
        })
        .then((res) => {
          showToast(registerLocal ? '正在导出并注册到本地书架…' : '正在导出整本 TXT…', 'ok');
          return trackBackgroundJob(res.job_id, registerLocal ? '加入本地书架' : '导出整本 TXT', (job) => {
            const result = (job.result ?? {}) as Record<string, unknown>;
            const dl =
              String(result.download_url ?? '') ||
              (result.localbook_id ? `/api/book/export/file?id=${encodeURIComponent(String(result.localbook_id))}` : '');
            if (dl) exportDownloadUrl = dl;
            if (registerLocal) {
              deps.onLocalShelfUpdated();
              showToast('已加入本地书架', 'ok');
            } else {
              showToast('整本 TXT 导出完成', 'ok');
            }
          });
        })
        .catch((err) => {
          showToast(`导出失败：${formatBookEngineError(err)}`, 'err');
        });
      return;
    }
    if (detAct === 'cancel-job' && activeJobId) {
      void deps.api
        .cancelJob(activeJobId)
        .then(() => {
          showToast('已发送取消请求', 'ok');
        })
        .catch((err) => {
          showToast(`取消失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        });
      return;
    }

    const selPreset = el.closest<HTMLElement>('[data-bk2-sel]')?.getAttribute('data-bk2-sel');
    if (selPreset) {
      if (selPreset === 'range') {
        const s = Number(container.querySelector<HTMLInputElement>('[data-bk2-r-start]')?.value || '1');
        const e = Number(container.querySelector<HTMLInputElement>('[data-bk2-r-end]')?.value || String(chapters.length));
        selected = selectChapterPreset(chapters, 'range', { start: s, end: e });
      } else {
        selected = selectChapterPreset(chapters, selPreset as 'all' | 'l5' | 'l10' | 'none');
      }
      render();
      return;
    }

    const volBtn = el.closest<HTMLElement>('[data-bk2-vol]');
    if (volBtn) {
      const name = volBtn.getAttribute('data-bk2-vol') || '';
      if (collapsedVolumes.has(name)) collapsedVolumes.delete(name);
      else collapsedVolumes.add(name);
      render();
    }
  };

  const onChange = (ev: Event): void => {
    const el = ev.target as HTMLInputElement | null;
    if (!el) return;
    if (el.hasAttribute('data-bk2-ch')) {
      const idx = Number(el.getAttribute('data-bk2-ch'));
      if (Number.isInteger(idx)) {
        if (el.checked) selected.add(idx);
        else selected.delete(idx);
        render();
      }
      return;
    }
    const opt = el.getAttribute('data-bk2-opt');
    if (opt === 'bundle') {
      bundleChecked = el.checked;
      render();
    } else if (opt === 'digest') {
      digestEnabled = el.checked;
      writeDigestPref(digestEnabled);
      render();
    }
  };

  const onInput = (ev: Event): void => {
    const el = ev.target as HTMLInputElement | null;
    if (!el || !el.hasAttribute('data-bk2-toc-filter')) return;
    filterQuery = el.value;
    render();
  };

  container.addEventListener('click', onClick);
  container.addEventListener('change', onChange);
  container.addEventListener('input', onInput);

  const load = async (next: BookDetailTarget): Promise<void> => {
    stopJobTracking();
    target = next;
    info = null;
    chapters = [];
    selected = new Set<number>();
    collapsedVolumes = new Set<string>();
    filterQuery = '';
    bundleChecked = false;
    exportDownloadUrl = '';
    activeJobId = '';
    loading = true;
    errorMsg = '';
    render();

    try {
      const [bookInfo, tocRes] = await Promise.all([
        deps.api.getBookInfo(next.sourceUrl, next.bookUrl, { abortKey: 'bk2:info' }),
        deps.api.getBookToc(next.sourceUrl, next.bookUrl, { abortKey: 'bk2:toc' }),
      ]);
      if (disposed) return;
      info = bookInfo;
      chapters = tocRes.chapters || [];
      selected = selectChapterPreset(chapters, 'l5');
      loading = false;
      render();
    } catch (err) {
      if (disposed || isAbortError(err)) return;
      loading = false;
      errorMsg = formatBookEngineError(err);
      render();
    }
  };

  return {
    load,
    getSelectedCount: () => selected.size,
    destroy() {
      disposed = true;
      stopJobTracking();
      container.removeEventListener('click', onClick);
      container.removeEventListener('change', onChange);
      container.removeEventListener('input', onInput);
      container.innerHTML = '';
    },
  };
}
