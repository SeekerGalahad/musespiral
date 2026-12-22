/**
 * `#reader`（阅读面板）现代化 TypeScript 入口视图。
 *
 * Strangler Fig 接管契约：
 * - 非破坏式挂载在 `#view-reader`（打开时解除 `#view-reader` 的 `hidden`，关闭时复原）；
 * - 完整承接网页阅读（预览/采纳入库/待决区/复制/安全外链）与书籍阅读（网络书 & 本地 TXT 书
 *   详情懒加载/目录按需/换规则重解析/翻章/选章入素材库）；
 * - 写入素材后派发 `ms:materials-changed`（彻底取代旧版 `loadMaterials()` 全量拉取）；
 * - 注册 `window.VAPI.reader = { openWeb, openBook, close }`，兼容 `core.js` 路由切换收口；
 * - 路由切换（`hashchange`）与 `Escape` 自动收起，支持 `?legacy_reader=1` 一键回退。
 */

import './reader.css';
import { askDialogConfirm } from '../../core/dialogs';
import { escHtml, showToast } from '../../core/dom';
import {
  defaultReaderApi,
  waitForReaderJob,
  type ReaderApiClient,
  type ReaderBookInput,
  type ReaderChapterItem,
} from './api';
import {
  clampFontScale,
  deterministicCoverBg,
  estimateReadMinutes,
  extractLocalChapterNum,
  formatWanChars,
  isLocalBook,
  LOCAL_BOOK_RULES,
  localBookId,
  safeReaderUrl,
  sliceChaptersForIngest,
  splitParagraphs,
  urlHostOf,
  type ReaderIngestRange,
  type ReaderThemeMode,
} from './store';

export interface ReaderController {
  openWeb(url: string): void;
  openBook(book: ReaderBookInput): void;
  close(immediate?: boolean): void;
  destroy(): void;
}

let activeController: ReaderController | null = null;

function notifyMaterialsChanged(source: string): void {
  window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source } }));
}

function notifyQueued(jobId: string): void {
  const w = window as unknown as { queued?: (id: string) => void };
  if (typeof w.queued === 'function') w.queued(jobId);
  else showToast('已提交后台入库任务（进度见右上任务中心）', 'ok');
}

async function askReaderConfirm(title: string, message: string, confirmText: string): Promise<boolean> {
  return askDialogConfirm({ title, message, confirmText });
}

export function mountReaderView(
  api: ReaderApiClient = defaultReaderApi,
): ReaderController | null {
  if (typeof document === 'undefined') return null;
  if (activeController) return activeController;

  const host = document.getElementById('view-reader');
  if (!host) return null;

  // 非破坏式隐藏旧壳子元素
  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.hasAttribute('data-ms-rd2')) continue;
    el.classList.add('ms-rd2-legacy-hidden');
    legacyHidden.push(el);
  }

  const scrim = document.createElement('div');
  scrim.className = 'ms-rd2-scrim';
  scrim.setAttribute('data-ms-rd2', 'scrim');
  scrim.hidden = true;

  const pane = document.createElement('aside');
  pane.className = 'ms-rd2-pane';
  pane.setAttribute('data-ms-rd2', 'pane');
  pane.setAttribute('role', 'dialog');
  pane.setAttribute('aria-modal', 'true');
  pane.hidden = true;
  pane.innerHTML = `
    <div class="ms-rd2-head">
      <div class="ms-rd2-head-l">
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="back" hidden>← 目录</button>
        <h2 class="ms-rd2-title" data-rd2-title>阅读面板</h2>
      </div>
      <div class="ms-rd2-tools">
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="fs" data-d="-1" title="缩小字号">A-</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="fs" data-d="1" title="放大字号">A+</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="paper" title="纸白">白</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="sepia" title="护眼纸黄">黄</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="mode" data-v="night" title="夜间">夜</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="focus" title="宽屏专注">宽</button>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="close" aria-label="关闭">✕</button>
      </div>
    </div>
    <div class="ms-rd2-scroll" data-rd2-scroll></div>
    <div class="ms-rd2-foot" data-rd2-foot></div>
  `;

  const emptyCard = document.createElement('div');
  emptyCard.className = 'ms-rd2-empty';
  emptyCard.setAttribute('data-ms-rd2', 'empty');
  emptyCard.style.cssText = 'max-width:460px;margin:72px auto;padding:28px 24px;border:1px solid var(--line);border-radius:10px;background:var(--surface);text-align:center;';
  emptyCard.innerHTML = `
    <h2 style="margin:0 0 8px;font-size:18px;color:var(--ink);">尚未选择阅读对象</h2>
    <p style="margin:0 0 18px;font-size:13px;color:var(--ink-3);line-height:1.6;">阅读面板支持打开本地/网络书籍章节或网页正文。请先从书架或订阅源选择要阅读的内容。</p>
    <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
      <button class="btn btn-primary" type="button" data-rd2-nav="#books">前往书架</button>
      <button class="btn" type="button" data-rd2-nav="#sources">前往订阅源</button>
    </div>
  `;
  emptyCard.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement).closest<HTMLElement>('[data-rd2-nav]');
    const target = btn?.dataset.rd2Nav;
    if (target) window.location.hash = target;
  });

  host.appendChild(emptyCard);
  host.appendChild(scrim);
  host.appendChild(pane);

  const titleEl = pane.querySelector<HTMLElement>('[data-rd2-title]')!;
  const backBtn = pane.querySelector<HTMLButtonElement>('[data-rd2="back"]')!;
  const scrollEl = pane.querySelector<HTMLElement>('[data-rd2-scroll]')!;
  const footEl = pane.querySelector<HTMLElement>('[data-rd2-foot]')!;

  let paneKind: 'web' | 'book' | null = null;
  let fontScale = 1;
  let themeMode: ReaderThemeMode = 'paper';
  let focusMode = false;
  let webUrl = '';
  let webArticle: { title: string; text: string; chars: number; url: string } | null = null;
  let currentBook: ReaderBookInput | null = null;
  let chapters: ReaderChapterItem[] = [];
  let currentN = 1;
  let ingestRange: ReaderIngestRange = 'one';
  let inChapterView = false;
  let opener: HTMLElement | null = null;
  let abortCtrl: AbortController | null = null;
  let closeTimer: ReturnType<typeof setTimeout> | null = null;

  const applyTheme = (): void => {
    pane.dataset.mode = themeMode;
    pane.classList.toggle('is-focus', focusMode);
    pane.style.setProperty('--ms-rd2-scale', String(fontScale));
    backBtn.hidden = !(paneKind === 'book' && inChapterView);
  };

  const resetAbort = (): AbortSignal => {
    abortCtrl?.abort();
    abortCtrl = new AbortController();
    return abortCtrl.signal;
  };

  const showOpenFrame = (kind: 'web' | 'book', label: string): void => {
    if (closeTimer) {
      clearTimeout(closeTimer);
      closeTimer = null;
    }
    if (paneKind === null) {
      themeMode = document.documentElement.getAttribute('data-theme') === 'dark' ? 'night' : 'paper';
    }
    opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    paneKind = kind;
    inChapterView = false;
    emptyCard.hidden = true;
    host.hidden = false;
    scrim.hidden = false;
    pane.hidden = false;
    pane.setAttribute('aria-label', label);
    applyTheme();
    void pane.offsetWidth;
    pane.classList.add('is-open');
    pane.querySelector<HTMLButtonElement>('[data-rd2="close"]')?.focus();
  };

  const close = (immediate = false): void => {
    abortCtrl?.abort();
    abortCtrl = null;
    paneKind = null;
    inChapterView = false;
    pane.classList.remove('is-open');
    scrim.hidden = true;
    const hideAll = (): void => {
      pane.hidden = true;
      emptyCard.hidden = false;
      const onReaderRoute = (window.location.hash || '').split('?')[0] === '#reader';
      host.hidden = !onReaderRoute;
      scrollEl.innerHTML = '';
      footEl.innerHTML = '';
    };
    if (immediate) {
      if (closeTimer) clearTimeout(closeTimer);
      closeTimer = null;
      hideAll();
      return;
    }
    if (closeTimer) clearTimeout(closeTimer);
    closeTimer = setTimeout(() => {
      closeTimer = null;
      if (!paneKind) hideAll();
    }, 240);
    if (opener && document.contains(opener) && opener.offsetParent !== null) {
      opener.focus();
    }
  };

  // ── 网页阅读流 ──
  const openWeb = (rawUrl: string): void => {
    const safe = safeReaderUrl(rawUrl);
    if (!safe) {
      showToast('仅支持 http 或 https 网址阅读', 'err');
      return;
    }
    webUrl = safe;
    webArticle = null;
    titleEl.textContent = urlHostOf(safe) || '网页阅读';
    showOpenFrame('web', '网页阅读');

    const signal = resetAbort();
    scrollEl.innerHTML = `<div class="ms-rd2-article" role="status"><p class="ms-rd2-fetch">正在抓取并抽取网页正文（${escHtml(urlHostOf(safe))}）…</p></div>`;
    footEl.innerHTML = '';

    void (async () => {
      try {
        const started = await api.previewWeb(safe);
        const job = await waitForReaderJob(api, started.job_id, signal);
        if (signal.aborted || paneKind !== 'web') return;
        const r = job.result ?? {};
        if (job.status === 'failed') {
          renderWebState('fail', job.error || '读取失败');
        } else if (r.mode !== 'crawled' || !r.text) {
          renderWebState('empty', '');
        } else {
          const text = String(r.text);
          webArticle = {
            title: String(r.title || '(无题)'),
            text,
            chars: Number(r.word_count || text.length),
            url: safe,
          };
          titleEl.textContent = webArticle.title;
          renderWebArticle();
        }
      } catch (err) {
        if (signal.aborted || paneKind !== 'web') return;
        renderWebState('fail', err instanceof Error ? err.message : String(err));
      }
    })();
  };

  const renderWebState = (state: 'fail' | 'empty', errMsg: string): void => {
    const isFail = state === 'fail';
    scrollEl.innerHTML = `<div class="ms-rd2-state" role="${isFail ? 'alert' : 'status'}">
      <h2>${isFail ? '没能读出这个网页' : '这个网页里没找到正文'}</h2>
      <p class="ms-rd2-meta">${escHtml(isFail ? errMsg || '对方拒绝了请求（需要登录或防爬限制）。' : '可能是视频页、PDF，或需要登录才能看的内容。')}</p>
      <div style="display:flex;gap:8px;justify-content:center;margin-top:14px">
        <button class="btn" type="button" data-rd2="again">重试</button>
        <button class="btn" type="button" data-rd2="ext">打开原网页</button>
        <button class="btn btn-primary" type="button" data-rd2="inbox">存入待决区</button>
      </div>
    </div>`;
    footEl.innerHTML = '';
  };

  const renderWebArticle = (): void => {
    if (!webArticle) return;
    const hostLabel = urlHostOf(webArticle.url);
    const paras = splitParagraphs(webArticle.text, true)
      .map((p) => `<p class="ms-rd2-web-p">${escHtml(p)}</p>`)
      .join('');
    scrollEl.innerHTML = `<article class="ms-rd2-article">
      <div class="ms-rd2-kicker">
        <span>${escHtml(hostLabel)}</span>
        <button class="btn btn-sm btn-ghost" type="button" data-rd2="ext">打开原网页 ↗</button>
      </div>
      <h1>${escHtml(webArticle.title)}</h1>
      <p class="ms-rd2-meta">约 ${estimateReadMinutes(webArticle.chars)} 分钟 · 提取 ${webArticle.chars.toLocaleString('zh-CN')} 字</p>
      ${paras}
    </article>`;
    footEl.innerHTML = `
      <button class="btn btn-primary" type="button" data-rd2="save">存入素材库</button>
      <button class="btn" type="button" data-rd2="inbox">存入待决区</button>
      <button class="btn btn-ghost" type="button" data-rd2="copy">复制正文</button>
    `;
  };

  // ── 书籍阅读流（网络书 & 本地 TXT 书） ──
  const renderBookDetailFail = (book: ReaderBookInput, msg: string): void => {
    const name = book.name || book.title || '(无题)';
    scrollEl.innerHTML = `<div class="ms-rd2-body">
      <p class="ms-rd2-fetch is-err" role="alert">详情获取失败：${escHtml(msg)}</p>
      <button class="btn" type="button" data-rd2="retryinfo">重试获取</button>
      <div class="ms-rd2-bk-head" style="margin-top:14px">
        <span class="ms-rd2-cover" style="background:${deterministicCoverBg(name)}">${escHtml(name.slice(0, 2))}</span>
        <div class="ms-rd2-bk-info">
          <h1>${escHtml(name)}</h1>
          <p class="ms-rd2-meta">${escHtml([book.author, book.kind, book.wordCount].filter(Boolean).join(' · '))}</p>
        </div>
      </div>
    </div>`;
    footEl.innerHTML = '';
  };

  const renderLocalDetail = (book: ReaderBookInput): void => {
    const id = localBookId(book);
    const signal = resetAbort();
    inChapterView = false;
    applyTheme();
    scrollEl.innerHTML = '<div class="ms-rd2-body"><p class="ms-rd2-fetch" role="status">正在读取本地书元数据…</p></div>';
    footEl.innerHTML = '<span class="ms-rd2-meta">本地书只读取磁盘原文件，入素材库仅记摘录。</span>';

    void api
      .getLocalBookInfo(id, { signal })
      .then((d) => {
        if (signal.aborted || paneKind !== 'book') return;
        if (!d || d.ok === false || !d.book) {
          renderBookDetailFail(book, d?.error || '本地书不存在');
          return;
        }
        const bk = d.book;
        const un = Boolean(d.unstructured || bk.structure === 'fixed');
        const title = bk.title || book.name || book.title || id;
        currentBook = { ...book, name: title, author: bk.author || book.author, localRule: bk.rule || '' };
        titleEl.textContent = title;
        const bits = [
          '本地文件',
          un ? '未识别章节结构' : `${d.chapters ?? 0} 章`,
          bk.charset || '',
          formatWanChars(bk.chars),
          `规则 ${bk.rule_name || bk.rule || '—'}`,
        ].filter(Boolean);
        const ruleOpts = LOCAL_BOOK_RULES.map(
          (r) => `<option value="${r}"${r === (bk.rule || '') ? ' selected' : ''}>${r}</option>`,
        ).join('');
        scrollEl.innerHTML = `<div class="ms-rd2-body">
          ${d.file_ok === false ? `<p class="ms-rd2-fetch is-err" role="alert">原文件已不可读（可能被移动或删除）：${escHtml(bk.path || '')}</p>` : ''}
          <div class="ms-rd2-bk-head">
            <span class="ms-rd2-cover" style="background:${deterministicCoverBg(String(bk.id || id))}">${escHtml(title.slice(0, 2))}</span>
            <div class="ms-rd2-bk-info">
              <h1>${escHtml(title)}</h1>
              <p class="ms-rd2-meta">${escHtml(bits.join(' · '))}${bk.author ? `<br>作者：${escHtml(bk.author)}` : ''}</p>
              <p class="ms-rd2-path" title="${escHtml(bk.path || '')}">${escHtml(bk.path || '')}</p>
            </div>
          </div>
          ${un ? '<p class="ms-rd2-meta">未识别出章节标题（正文按定长切块），可换规则重解析或继续按块阅读。</p>' : ''}
          <div class="ms-rd2-sec-head">
            <h2>目录</h2>
            <div style="display:flex;gap:6px;align-items:center">
              <select class="input" data-rd2-rule aria-label="章节规则">${ruleOpts}</select>
              <button class="btn btn-sm" type="button" data-rd2="reparse">换规则重解析</button>
            </div>
          </div>
          <div class="ms-rd2-toc" data-rd2-toc>
            <button class="btn btn-primary" type="button" data-rd2="loadtoc">开始阅读 · 取目录</button>
          </div>
        </div>`;
      })
      .catch((err) => {
        if (signal.aborted || paneKind !== 'book') return;
        renderBookDetailFail(book, err instanceof Error ? err.message : String(err));
      });
  };

  const renderNetworkDetail = (book: ReaderBookInput): void => {
    const signal = resetAbort();
    const t0 = Date.now();
    inChapterView = false;
    applyTheme();
    const srcLabel = book.originName || book.origin || '源';
    scrollEl.innerHTML = `<div class="ms-rd2-body"><p class="ms-rd2-fetch" role="status">正在从「${escHtml(srcLabel)}」获取详情…</p></div>`;
    footEl.innerHTML = '<span class="ms-rd2-meta">详情获取后可按需取目录阅读。</span>';

    void api
      .getNetworkBookInfo(book.origin || '', book.bookUrl || '', { signal })
      .then((d) => {
        if (signal.aborted || paneKind !== 'book') return;
        const info = d?.ok && d.info ? d.info : null;
        if (!info) {
          renderBookDetailFail(book, d?.error || '该源未返回详情（可能规则失效或超时）');
          return;
        }
        const ms = Math.max(0, Date.now() - t0);
        const name = info.name || book.name || book.title || '(无题)';
        const merged: ReaderBookInput = {
          ...book,
          name,
          author: info.author || book.author,
          kind: info.kind || book.kind,
          wordCount: info.wordCount || book.wordCount,
          lastChapter: info.lastChapter || book.lastChapter,
          intro: info.intro || book.intro,
        };
        currentBook = merged;
        titleEl.textContent = name;
        scrollEl.innerHTML = `<div class="ms-rd2-body">
          <p class="ms-rd2-fetch">详情已获取（${(ms / 1000).toFixed(1)}s · 来自「${escHtml(srcLabel)}」）</p>
          <div class="ms-rd2-bk-head">
            <span class="ms-rd2-cover" style="background:${deterministicCoverBg(name)}">${escHtml(name.slice(0, 2))}</span>
            <div class="ms-rd2-bk-info">
              <h1>${escHtml(name)}</h1>
              <p class="ms-rd2-meta">${escHtml([merged.author, merged.kind, merged.wordCount].filter(Boolean).join(' · '))}${merged.lastChapter ? `<br>最新：${escHtml(merged.lastChapter)}` : ''}</p>
              <span class="badge">来源：${escHtml(srcLabel)}</span>
            </div>
          </div>
          ${merged.intro ? `<p class="ms-rd2-intro">${escHtml(merged.intro)}</p>` : ''}
          <div class="ms-rd2-sec-head"><h2>目录</h2><span class="ms-rd2-meta">按需拉取</span></div>
          <div class="ms-rd2-toc" data-rd2-toc>
            <button class="btn btn-primary" type="button" data-rd2="loadtoc">开始阅读 · 取目录</button>
          </div>
        </div>`;
        footEl.innerHTML = '<span class="ms-rd2-meta">点章节先读，再决定入不入素材库。</span>';
      })
      .catch((err) => {
        if (signal.aborted || paneKind !== 'book') return;
        renderBookDetailFail(book, err instanceof Error ? err.message : String(err));
      });
  };

  const renderBookDetail = (): void => {
    if (!currentBook) return;
    if (isLocalBook(currentBook)) renderLocalDetail(currentBook);
    else renderNetworkDetail(currentBook);
  };

  const loadToc = (): void => {
    if (!currentBook) return;
    const box = scrollEl.querySelector<HTMLElement>('[data-rd2-toc]');
    if (box) box.innerHTML = '<p class="ms-rd2-meta">正在取目录…</p>';
    const signal = resetAbort();
    const req = isLocalBook(currentBook)
      ? api.getLocalToc(localBookId(currentBook), { signal })
      : api.getNetworkToc(currentBook.origin || '', currentBook.bookUrl || '', { signal });

    void req
      .then((d) => {
        const bx = scrollEl.querySelector<HTMLElement>('[data-rd2-toc]');
        if (!bx || signal.aborted || paneKind !== 'book') return;
        if (!d || d.status === 'absent') {
          bx.innerHTML = '<p class="ms-rd2-meta">引擎未就绪，目录读取失败。<button class="btn btn-sm" type="button" data-rd2="loadtoc">重试</button></p>';
          return;
        }
        const list = (d.chapters ?? []).slice(0, 200);
        if (!list.length) {
          bx.innerHTML = '<p class="ms-rd2-meta">未解析出目录。</p>';
          return;
        }
        chapters = list;
        bx.innerHTML = list
          .map(
            (c, i) =>
              `<button class="ms-rd2-toc-btn" type="button" data-rd2="chapter" data-n="${i + 1}"><span class="ms-rd2-toc-n">${i + 1}</span><span>${escHtml(c.title || '(无题)')}</span></button>`,
          )
          .join('');
      })
      .catch((err) => {
        const bx = scrollEl.querySelector<HTMLElement>('[data-rd2-toc]');
        if (bx && !signal.aborted) {
          bx.innerHTML = `<p class="ms-rd2-meta">目录读取失败：${escHtml(err instanceof Error ? err.message : String(err))} <button class="btn btn-sm" type="button" data-rd2="loadtoc">重试</button></p>`;
        }
      });
  };

  const renderChapter = async (n: number): Promise<void> => {
    if (!currentBook) return;
    const ch = chapters[n - 1];
    if (!ch || !ch.url) {
      showToast('缺章节地址，请返回目录重选', 'err');
      return;
    }
    const signal = resetAbort();
    try {
      const d = isLocalBook(currentBook)
        ? await api.getLocalChapter(localBookId(currentBook), extractLocalChapterNum(ch, n), { signal })
        : await api.getNetworkChapter(currentBook.origin || '', currentBook.bookUrl || '', ch.url, { signal });
      if (signal.aborted || paneKind !== 'book') return;
      if (!d || d.ok === false || d.status === 'absent') {
        showToast(`取章失败：${d?.error || '引擎未就绪或原文件不可读'}`, 'err');
        return;
      }
      currentN = n;
      inChapterView = true;
      const chTitle = ch.title || d.title || `第 ${n} 章`;
      titleEl.textContent = chTitle;
      applyTheme();
      const paras = splitParagraphs(d.content || '', false)
        .map((p) => `<p class="ms-rd2-p">${escHtml(p)}</p>`)
        .join('');
      scrollEl.innerHTML = `<article class="ms-rd2-article">
        <p class="ms-rd2-kicker">${escHtml(`${currentBook.name || currentBook.title || ''} · 第 ${n} 章`)}</p>
        <h1>${escHtml(chTitle)}</h1>
        ${paras}
        ${d.truncated ? `<p class="ms-rd2-meta">正文过长，已截断至 ${(d.chars ?? 0).toLocaleString('zh-CN')} 字。</p>` : ''}
      </article>`;
      scrollEl.scrollTop = 0;
      footEl.innerHTML = `
        <button class="btn" type="button" data-rd2="prev"${n <= 1 ? ' disabled' : ''}>上一章</button>
        <button class="btn" type="button" data-rd2="next"${n >= chapters.length ? ' disabled' : ''}>下一章</button>
        <span class="ms-rd2-spacer"></span>
        <div class="ms-rd2-seg" role="group" aria-label="入库范围">
          <button type="button" data-rd2="range" data-v="one" aria-pressed="${ingestRange === 'one'}">本章</button>
          <button type="button" data-rd2="range" data-v="l5" aria-pressed="${ingestRange === 'l5'}">后 5 章</button>
          <button type="button" data-rd2="range" data-v="l10" aria-pressed="${ingestRange === 'l10'}">后 10 章</button>
        </div>
        <button class="btn btn-primary" type="button" data-rd2="ingest">选章入素材库</button>
      `;
    } catch (err) {
      if (!signal.aborted) {
        showToast(`取章失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    }
  };

  const openBook = (book: ReaderBookInput): void => {
    currentBook = { ...book };
    chapters = [];
    currentN = 1;
    ingestRange = 'one';
    titleEl.textContent = book.name || book.title || '书籍阅读';
    showOpenFrame('book', '书籍阅读');
    renderBookDetail();
  };

  // ── 交互委托 ──
  const onClick = (ev: MouseEvent): void => {
    const btn = (ev.target as HTMLElement).closest<HTMLElement>('[data-rd2]');
    if (!btn) return;
    const act = btn.dataset.rd2;

    if (act === 'close') {
      close();
      return;
    }
    if (act === 'back') {
      renderBookDetail();
      return;
    }
    if (act === 'fs') {
      fontScale = clampFontScale(fontScale, Number(btn.dataset.d || 0));
      applyTheme();
      return;
    }
    if (act === 'mode') {
      const m = btn.dataset.v;
      themeMode = m === 'sepia' || m === 'night' ? m : 'paper';
      applyTheme();
      return;
    }
    if (act === 'focus') {
      focusMode = !focusMode;
      applyTheme();
      return;
    }
    if (act === 'again' && webUrl) {
      openWeb(webUrl);
      return;
    }
    if (act === 'ext') {
      const safe = safeReaderUrl(webUrl);
      if (!safe) {
        showToast('非法的外部链接协议', 'err');
        return;
      }
      const win = window.open(safe, '_blank', 'noopener,noreferrer');
      if (!win) showToast('浏览器拦截了新窗口', 'info');
      return;
    }
    if (act === 'inbox' && webUrl) {
      void api
        .sendWebToInbox(webUrl)
        .then(() => {
          close();
          notifyMaterialsChanged('reader-inbox');
          showToast('已放入待决区，稍后在素材库确认', 'ok');
        })
        .catch((err) => showToast(`入待决区失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
      return;
    }
    if (act === 'save' && webArticle) {
      const art = webArticle;
      void (async () => {
        const ok = await askReaderConfirm(
          '存入素材库？',
          `「${art.title}」· 来自 ${urlHostOf(art.url)} · 约 ${art.chars} 字。存入后可在素材库复用。`,
          '存入',
        );
        if (!ok) return;
        try {
          await api.adoptWeb({
            url: art.url,
            title: art.title,
            text: art.text,
            word_count: art.chars,
          });
          close();
          notifyMaterialsChanged('reader-web-save');
          showToast('已存入素材库', 'ok');
        } catch (err) {
          showToast(`入库失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        }
      })();
      return;
    }
    if (act === 'copy' && webArticle) {
      const text = `${webArticle.title}\n\n${webArticle.text}`;
      if (navigator.clipboard?.writeText) {
        void navigator.clipboard
          .writeText(text)
          .then(() => showToast('已复制正文', 'ok'))
          .catch(() => showToast('复制失败：浏览器未授权', 'err'));
      } else {
        showToast('复制失败：浏览器不支持剪贴板 API', 'err');
      }
      return;
    }
    if (act === 'retryinfo') {
      renderBookDetail();
      return;
    }
    if (act === 'loadtoc') {
      loadToc();
      return;
    }
    if (act === 'chapter') {
      void renderChapter(Number(btn.dataset.n || 1));
      return;
    }
    if (act === 'prev') {
      void renderChapter(Math.max(1, currentN - 1));
      return;
    }
    if (act === 'next') {
      void renderChapter(Math.min(chapters.length || currentN + 1, currentN + 1));
      return;
    }
    if (act === 'range') {
      const v = btn.dataset.v;
      ingestRange = v === 'l5' || v === 'l10' ? v : 'one';
      pane.querySelectorAll<HTMLButtonElement>('[data-rd2="range"]').forEach((b) => {
        b.setAttribute('aria-pressed', String(b.dataset.v === ingestRange));
      });
      return;
    }
    if (act === 'reparse' && currentBook && isLocalBook(currentBook)) {
      const sel = scrollEl.querySelector<HTMLSelectElement>('[data-rd2-rule]');
      const rule = sel?.value || LOCAL_BOOK_RULES[0];
      void api
        .reparseLocalBook(localBookId(currentBook), rule)
        .then((d) => {
          const bk = d.book ?? {};
          showToast(
            `已按 ${bk.rule_name || rule} 重解析 · ${bk.structure === 'fixed' ? '未识别章节结构' : `${bk.chapters ?? 0} 章`}`,
            'ok',
          );
          chapters = [];
          renderBookDetail();
        })
        .catch((err) => showToast(`重解析失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
      return;
    }
    if (act === 'ingest' && currentBook) {
      const win = sliceChaptersForIngest(chapters, currentN, ingestRange);
      if (isLocalBook(currentBook)) {
        const nums = win
          .map((c, idx) => extractLocalChapterNum(c, currentN + idx))
          .filter((x) => x >= 1);
        if (!nums.length) {
          showToast('缺章节号，请回目录重选', 'err');
          return;
        }
        void api
          .ingestLocalChapters({
            id: localBookId(currentBook),
            chapters: nums,
            book: { name: currentBook.name || currentBook.title || '' },
          })
          .then((d) => {
            notifyQueued(d.job_id);
            notifyMaterialsChanged('reader-local-ingest');
            close();
          })
          .catch((err) => showToast(`提交失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
      } else {
        const list = win
          .filter((c) => Boolean(c.url))
          .map((c, idx) => ({
            url: String(c.url),
            index: currentN + idx,
            title: String(c.title || `第 ${currentN + idx} 章`),
          }));
        if (!list.length) {
          showToast('缺章节地址，请回目录重选', 'err');
          return;
        }
        void api
          .ingestNetworkChapters({
            sourceUrl: currentBook.origin || '',
            bookUrl: currentBook.bookUrl || '',
            book: { name: currentBook.name || currentBook.title || '', author: currentBook.author || '' },
            chapters: list,
          })
          .then((d) => {
            notifyQueued(d.job_id);
            notifyMaterialsChanged('reader-network-ingest');
            close();
          })
          .catch((err) => showToast(`提交失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
      }
    }
  };

  const onScrimClick = (): void => close();
  const onKeydown = (ev: KeyboardEvent): void => {
    if (ev.isComposing || !paneKind || pane.hidden) return;
    if (ev.key === 'Escape') {
      close();
    }
  };
  const onHashChange = (): void => {
    if (/[?&]legacy_reader=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    if (paneKind) close(true);
  };

  pane.addEventListener('click', onClick);
  scrim.addEventListener('click', onScrimClick);
  document.addEventListener('keydown', onKeydown);
  window.addEventListener('hashchange', onHashChange);

  const controller: ReaderController = {
    openWeb,
    openBook,
    close,
    destroy() {
      close(true);
      pane.removeEventListener('click', onClick);
      scrim.removeEventListener('click', onScrimClick);
      document.removeEventListener('keydown', onKeydown);
      window.removeEventListener('hashchange', onHashChange);
      emptyCard.remove();
      scrim.remove();
      pane.remove();
      for (const el of legacyHidden) {
        el.classList.remove('ms-rd2-legacy-hidden');
      }
      if (activeController === controller) {
        activeController = null;
      }
    },
  };

  // 注册到 window.VAPI.reader，保持与 core.js 跨视图收口契约兼容
  const w = window as unknown as {
    VAPI?: Record<string, unknown>;
  };
  if (w.VAPI && typeof w.VAPI === 'object') {
    w.VAPI.reader = { openWeb, openBook, close };
  }

  activeController = controller;
  return controller;
}

export default mountReaderView;
