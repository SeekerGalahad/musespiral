/**
 * B2-S2 `#article` 同屏审改工作台 DOM 面板层（右栏聚焦条 / Slop 胶囊 / Per-Hunk 微调 / 血统条）。
 */
import { isAbortError, postJSON, waitForJob } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { studioStore } from '../core/store';
import {
  ArticleEditorAdapter, FOCUS_GROUPS, GRADE_CLASS, advanceDiskBaseline, annotateOneBody, applyHunksToDisk, applyInlineEdit,
  currentArticlePath, currentSaveSt, generationGuard, groupForTab, hitLines, isDirtyBuffer, mergeAcceptedHunks,
  perHunkRoute, requestSlopCheck, slopPillText, type HunkView, type SlopReport,
} from './column_workbench';
import { installEditorAiContextBridge } from './column_editor_ai_bridge';

export { enrichEditorAiBody, installEditorAiContextBridge } from './column_editor_ai_bridge';

const q = <T extends Element = HTMLElement>(sel: string): T | null => document.querySelector<T>(sel);
const mkBtn = (cls: string, text: string, id?: string): HTMLButtonElement => {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = cls;
  b.textContent = text;
  if (id) b.id = id;
  return b;
};

/** 单条批注改写 job 终态 → 是否可打开 Diff（纯函数，vitest 锁两分支）。 */
export function annotateRewriteOutcome(
  job: Record<string, unknown> | null,
): { ok: boolean; message: string } {
  if (!job) return { ok: false, message: '改写未返回任务 id（无产物可审）' };
  if (String(job.status ?? '') === 'failed') {
    return { ok: false, message: `改写失败：${String(job.error ?? '未知错误')}` };
  }
  return { ok: true, message: '已按此条批注改写完成（Diff 面板逐块审校）' };
}

export interface WorkbenchPanelsHandle { refresh: () => Promise<void>; destroy: () => void; }

/** 原 10-Tab 条整体折叠（只隐藏既有按钮，不删 DOM——`test_studio_ui` 零回归）。 */
export function toggleAllTabs(): boolean {
  const bar = q('#detail-tabs');
  if (!bar) return false;
  const next = bar.getAttribute('data-col-collapsed') !== '1';
  bar.setAttribute('data-col-collapsed', next ? '1' : '0');
  return next;
}

export const shouldReportSlopError = (err: unknown): boolean => !isAbortError(err);

interface Session {
  hunks?: HunkView[]; baseText?: string; baseSha256?: string; path?: string; source?: string; stale?: boolean;
}

const session = (): Session | undefined =>
  (window as unknown as { __mdpubArtApply?: { _session?: Session } }).__mdpubArtApply?._session;

/** 挂载右栏聚焦条 + Slop 仪表盘 + Per-Hunk 微调 + 暖纸全视口工作台收口。幂等。 */
export function mountWorkbenchPanels(): WorkbenchPanelsHandle {
  const existing = q('#col-focus-bar');
  if (existing) return { refresh: async () => undefined, destroy: () => undefined };
  const viewEl = q('#view-article');
  const headEl = q('#view-article .detail-head');
  const backLink = q('#back-link');
  const right = q('#wb-right');
  const tabs = q('#detail-tabs');
  const status = q('.ed-status');
  const cleanups: Array<() => void> = [];

  // ⓪ 全视口暖纸工作台壳体 + 单行 48px Command Header 收口（保留原 DOM ID 与 href）
  if (viewEl) {
    viewEl.setAttribute('data-col-wb-v2', '1');
    cleanups.push(() => viewEl.removeAttribute('data-col-wb-v2'));
  }
  if (headEl && backLink && backLink.parentElement !== headEl) {
    const origParent = backLink.parentElement;
    const origNext = backLink.nextSibling;
    headEl.insertBefore(backLink, headEl.firstChild);
    cleanups.push(() => {
      if (origParent && origParent.isConnected) origParent.insertBefore(backLink, origNext);
    });
  }
  let slop: SlopReport | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let resurfaceHandle: { destroy: () => void } | null = null;
  let provHandle: { destroy: () => void } | null = null;
  let provTicket = 0;
  let lastPath = currentArticlePath();
  const clearProv = (): void => {
    provTicket += 1;
    provHandle?.destroy();
    provHandle = null;
    q('#col-provenance-host')?.replaceChildren();
  };

  // ① 聚焦条（#wb-right 顶部）：4 颗胶囊 + 「全部页签」折叠开关
  if (right) {
    const bar = document.createElement('div');
    bar.className = 'col-focus-bar';
    bar.id = 'col-focus-bar';
    bar.setAttribute('role', 'tablist');
    bar.innerHTML = FOCUS_GROUPS.map((g) =>
      `<button class="col-focus-pill" type="button" role="tab" data-col-focus="${g.id}" aria-selected="false">${escHtml(g.label)}<span class="badge queued" data-col-badge="${g.id}" hidden>0</span></button>`).join('')
      + '<button class="col-focus-more" type="button" id="col-focus-more" title="展开/折叠全部原页签">全部页签 ▸</button>';
    right.insertBefore(bar, right.firstChild);
    cleanups.push(() => bar.remove());
    // P1-1 写作期主动浮现：懒挂右栏（动态 import，零进首屏；destroy 时拆除）
    void import('./material_resurface').then((mod) => {
      if (!right.isConnected || resurfaceHandle) return;
      const world = () => {
        const w = window as unknown as { __mdpubEditor?: { cm?: { getValue(): string; replaceSelection(t: string, c?: string): void } } };
        return w;
      };
      const boundIds = (): string[] => {
        const st = (window as unknown as { state?: { csd?: { materials?: Array<{ id?: string }> } } }).state;
        return (st?.csd?.materials ?? []).map((m) => String(m?.id ?? '')).filter(Boolean);
      };
      resurfaceHandle = mod.mountMaterialResurface(right, {
        getText: () => ArticleEditorAdapter.live().getValue() || null,
        getCursorOffset: () => {
          const w = world();
          const shell = (w as unknown as { __mdpubEditor?: { cm?: unknown } }).__mdpubEditor?.cm as { getCursor?: () => { anchor: number } } | undefined;
          const cur = shell?.getCursor?.();
          if (typeof cur?.anchor === 'number') return cur.anchor;
          const ta = q<HTMLTextAreaElement>('#edit-area');
          return ta?.selectionStart ?? ArticleEditorAdapter.live().getValue().length;
        },
        insertAtCursor: (token) => ArticleEditorAdapter.live().insertAtCursor(token),
        boundIds,
      });
    }).catch(() => undefined);
    cleanups.push(() => resurfaceHandle?.destroy());
  }

  // ② 状态条 Slop 胶囊 + 血统按钮（插在「保存正文」之前，不破坏既有按钮）
  if (status) {
    const anchor = status.querySelector('#edit-save-btn');
    const pill = mkBtn('badge queued col-slop-pill', 'Slop 检测', 'col-slop-pill');
    const prov = mkBtn('btn', '查血统', 'col-provenance-btn');
    const provHost = document.createElement('div');
    provHost.id = 'col-provenance-host';
    status.insertBefore(pill, anchor);
    status.insertBefore(prov, anchor);
    status.insertAdjacentElement('afterend', provHost);
    cleanups.push(() => { clearProv(); pill.remove(); prov.remove(); provHost.remove(); });
  }

  // ③ 命中列表（点胶囊展开；每条可跳行）
  const hits = document.createElement('div');
  hits.className = 'col-slop-hits';
  hits.id = 'col-slop-hits';
  hits.hidden = true;
  (status?.parentElement ?? right)?.appendChild(hits);
  cleanups.push(() => hits.remove());

  const syncTitleTooltip = (): void => {
    const titleEl = q('#detail-title');
    if (titleEl && titleEl.textContent) titleEl.setAttribute('title', titleEl.textContent.trim());
  };

  const paint = (): void => {
    syncTitleTooltip();
    const active = groupForTab(String((window as unknown as { state?: { tab?: string } }).state?.tab ?? ''));
    q('#col-focus-bar')?.querySelectorAll<HTMLElement>('[data-col-focus]').forEach((el) => {
      const on = el.dataset.colFocus === active;
      el.classList.toggle('is-active', on);
      el.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    const pill = q('#col-slop-pill');
    if (pill) {
      pill.textContent = slopPillText(slop);
      pill.className = `badge ${slop ? GRADE_CLASS[slop.grade] : 'queued'} col-slop-pill`;
      pill.title = slop
        ? `${slop.grade} · 阈值 ${slop.threshold} · ${hitLines(slop).length} 行命中`
        : '实时 AI 味检测（零 LLM）';
    }
    const badge = q('[data-col-badge="editorial"]');
    if (badge && slop) {
      const n = hitLines(slop).length;
      badge.hidden = n === 0;
      badge.textContent = String(n);
    }
  };

  const renderHits = (): void => {
    if (!slop) { hits.hidden = true; return; }
    const rows = [
      ...slop.hits.map((h) => ({ line: h.line, text: `${h.term}（${h.category}）${h.snippet ? ` · ${h.snippet}` : ''}` })),
      ...slop.banned.map((b) => ({ line: b.line, text: `违禁词「${b.word}」` })),
    ].sort((a, b) => a.line - b.line);
    hits.innerHTML = rows.length
      ? rows.map((r) => `<button class="col-slop-hit" type="button" data-col-line="${r.line}"><b>第 ${r.line} 行</b><span>${escHtml(r.text)}</span></button>`).join('')
      : '<p class="action-hint">未命中：本篇 AI 味与违禁词均干净。</p>';
  };

  const runSlop = async (): Promise<void> => {
    const gen = studioStore.getState().articleGen; // 世代号：切文章后作废旧回包（Q2 守卫）
    const content = ArticleEditorAdapter.live().getValue();
    if (!content.trim()) return;
    try {
      const report = await requestSlopCheck(content, currentArticlePath());
      if (!generationGuard(gen)) return; // 期间已切换文章 → 丢弃过时报告，不污染新篇面板
      slop = report;
      paint();
      renderHits();
    } catch (err) {
      if (shouldReportSlopError(err)) showToast(`Slop 检测失败：${(err as Error).message}`, 'info');
    }
  };

  // ④ 编辑防抖 1,200ms → 实时 Slop（任一编辑器形态的输入都触发）
  const schedule = (): void => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void runSlop(), 1200);
  };
  const ta = q<HTMLTextAreaElement>('#edit-area');
  if (ta) {
    ta.addEventListener('input', schedule);
    cleanups.push(() => ta.removeEventListener('input', schedule));
  }
  const cm6host = q('#ed-cm6-host');
  if (cm6host) {
    // CM6 挂载期间它的 doc 不经 #edit-area 的 input 事件 → 盯子树 + 属性（hidden 切换）
    const mo = new MutationObserver(schedule);
    mo.observe(cm6host, { childList: true, subtree: true, characterData: true, attributes: true });
    cleanups.push(() => mo.disconnect());
  }

  // ⑤ Per-Hunk 微调：Diff 卡片注入「✎ 微调」→ 就地 textarea → 采纳（脏态只写编辑器）
  const hunkOf = (card: HTMLElement): HunkView | null => {
    const idx = Number(card.dataset.dhIdx ?? card.querySelector<HTMLElement>('[data-dh-idx]')?.dataset.dhIdx ?? -1);
    const hunk = session()?.hunks?.[idx];
    return hunk ? { ...hunk } : null;
  };

  const openHunkEditor = (btn: HTMLElement): void => {
    const card = btn.closest<HTMLElement>('.dh-card, [data-hid]');
    if (!card) return;
    const hunk = hunkOf(card);
    if (!hunk) return showToast('Diff 会话已关闭，请重新发起审校', 'info');
    if (card.querySelector('.col-hunk-edit')) return;
    const box = document.createElement('div');
    box.className = 'col-hunk-edit';
    box.innerHTML =
      `<textarea class="input col-hunk-ta" rows="${Math.max(2, hunk.newLines.length)}" aria-label="Hunk 微调">${escHtml(hunk.newLines.join('\n'))}</textarea>`
      + '<div class="col-hunk-ops"><button class="btn btn-ghost" type="button" data-col-hunk-cancel>取消</button>'
      + '<button class="btn btn-primary" type="button" data-col-hunk-save>采纳微调</button></div>';
    card.querySelector('.dh-body')?.after(box);
    box.querySelector<HTMLTextAreaElement>('textarea')?.focus();
  };

  const commitHunkEditor = async (btn: HTMLElement): Promise<void> => {
    const box = btn.closest<HTMLElement>('.col-hunk-edit');
    const card = box?.closest<HTMLElement>('.dh-card, [data-hid]');
    if (!box || !card) return;
    const hunk = hunkOf(card);
    if (!hunk) return showToast('Diff 会话已关闭，请重新发起审校', 'info');
    const edited = applyInlineEdit(hunk, box.querySelector<HTMLTextAreaElement>('textarea')?.value ?? '');
    const s = session();
    if (s?.hunks) s.hunks[edited.index] = edited; // 就地采纳（diff 面板同步）
    const stale = Boolean(s?.stale);
    const route = perHunkRoute({ saveSt: currentSaveSt(), accepted: 1, stale, source: s?.source });
    box.remove();
    if (route === 'recompute') {
      showToast('行号已失效（正文变动）→ 请在 Diff 面板点「基于最新正文重算」后再微调', 'info');
      return;
    }
    if (route === 'editor') {
      const adapter = ArticleEditorAdapter.live();
      adapter.setValue(mergeAcceptedHunks(adapter.getValue(), [edited]), { markDirty: true });
      showToast(isDirtyBuffer(currentSaveSt())
        ? '已写入编辑器（脏缓冲，按 ⌘S 保存；可 ⌘Z 撤销）' : '已写入编辑器（可 ⌘Z 撤销）', 'ok');
      return;
    }
    try {
      const res = await applyHunksToDisk({
        article: String(s?.path ?? currentArticlePath()),
        baseText: s?.baseText, baseSha: s?.baseSha256, source: s?.source, hunks: [edited],
      });
      if (typeof res.body === 'string') {
        advanceDiskBaseline(s, res.body, res.bodySha, edited);
        ArticleEditorAdapter.live().setValue(res.body);
      }
      showToast(`已落盘 ${res.applied} 处微调（原稿已备份）`, 'ok');
    } catch (err) {
      const st = (err as { status?: number }).status;
      const msg = st === 409 ? '正文已变化 → 请在 Diff 面板点「基于最新正文重算」' : (err as Error).message;
      showToast(`应用失败：${msg}`, 'err');
    }
  };

  // ⑥ 单条批注「仅按此条改写」：监听 #annot-list，为每条人工批注追加按钮
  const annotList = q('#annot-list');
  const annotPopulation = (): void => {
    annotList?.querySelectorAll<HTMLElement>('.annot-row').forEach((row) => {
      if (row.querySelector('[data-col-annot-one]')) return;
      const ops = row.querySelector('.annot-ops');
      if (!ops) return;
      const id = row.querySelector<HTMLElement>('[data-annot-del]')?.dataset.annotDel ?? '';
      const btn = mkBtn('btn btn-ghost', '仅按此条改写');
      btn.dataset.colAnnotOne = '1';
      btn.title = '只按这一条批注发起 AI 改写（overwrite，生成 .annotated.md 预览）';
      if (id) btn.dataset.colAnnotId = id;
      ops.appendChild(btn);
    });
  };
  if (annotList) {
    const annotMo = new MutationObserver(annotPopulation);
    annotMo.observe(annotList, { childList: true, subtree: true });
    cleanups.push(() => annotMo.disconnect());
    annotPopulation();
  }

  const rewriteOneAnnotation = async (id: string): Promise<void> => {
    const article = currentArticlePath();
    if (!article || !id) return;
    try {
      // `/api/action/annotate_rewrite` 走 `_submit()` 只回 `{job_id}`；`.annotated.md` 尚
      // 未生成——必须等 job 终态再开 Diff（classic `article.js` 同流程用 `await
      // waitForJob(d.job_id)`），否则 Diff 面板 GET 产物 404（B2-S2 判例 P1）。
      const res = await postJSON<{ job_id?: string }>(
        '/api/action/annotate_rewrite', annotateOneBody(article, id),
        { abortKey: `article:annot-one:${article}` },
      );
      const jobId = String(res?.job_id ?? '');
      const job = jobId ? await waitForJob(jobId) : null;
      const outcome = annotateRewriteOutcome(job);
      if (!outcome.ok) {
        showToast(outcome.message, 'err');
        return;
      }
      // 设计 §3.5.2④：改写完成后自动打开 Diff 面板逐块审校
      const artApply = (window as unknown as { __mdpubArtApply?: { open?: (s: string) => void } }).__mdpubArtApply;
      artApply?.open?.('annotated');
      showToast(outcome.message, 'ok');
    } catch (err) {
      showToast(`单条改写提交失败：${(err as Error).message}`, 'err');
    }
  };

  // ⑦ 每帧 Hunk 卡渲染后补按钮（MutationObserver，只增不删原按钮）
  const stage = q('#art-diff-stage');
  const injectEditButtons = (): void => {
    stage?.querySelectorAll<HTMLElement>('.dh-card').forEach((card) => {
      if (card.querySelector('[data-col-hunk-edit]')) return;
      const host = card.querySelector('.dh-head');
      if (!host) return;
      const btn = mkBtn('btn btn-ghost dh-btn', '✎ 微调');
      btn.dataset.colHunkEdit = '1';
      btn.title = '就地编辑本块新行后采纳';
      const idx = card.querySelector<HTMLElement>('[data-dh-idx]')?.dataset.dhIdx;
      if (idx) btn.dataset.dhIdx = idx;
      host.appendChild(btn);
    });
  };
  if (stage) {
    const stageMo = new MutationObserver(injectEditButtons);
    stageMo.observe(stage, { childList: true, subtree: true });
    cleanups.push(() => stageMo.disconnect());
  }

  const onClick = (ev: Event): void => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    if (t.closest('[data-col-hunk-cancel]')) { t.closest('.col-hunk-edit')?.remove(); return; }
    const pill = t.closest<HTMLElement>('[data-col-focus]');
    if (pill) {
      const spec = FOCUS_GROUPS.find((g) => g.id === pill.dataset.colFocus);
      const setTab = (window as unknown as { setTab?: (tab: string, hash?: boolean) => void }).setTab;
      if (spec?.tab && typeof setTab === 'function') setTab(spec.tab, true);
      paint();
      return;
    }
    if (t.closest('#col-focus-more')) {
      const more = q('#col-focus-more');
      if (more) more.textContent = toggleAllTabs() ? '全部页签 ▸' : '全部页签 ▾';
      return;
    }
    if (t.closest('#col-slop-pill')) {
      if (!slop) void runSlop();
      hits.hidden = !hits.hidden;
      renderHits();
      return;
    }
    if (t.closest('#col-provenance-btn')) {
      const article = currentArticlePath();
      const host = q('#col-provenance-host');
      if (!host) return;
      clearProv();
      if (!article) { host.textContent = '请先打开一篇文章'; return; }
      const ticket = ++provTicket;
      void import('./provenance_card').then((mod) => {
        if (ticket !== provTicket || !host.isConnected) return;
        provHandle = mod.mountProvenanceCard(host, { targetType: 'article', target: article });
      });
      return;
    }
    const hit = t.closest<HTMLElement>('[data-col-line]');
    if (hit) { ArticleEditorAdapter.live().jumpToLine(Number(hit.dataset.colLine ?? 0)); return; }
    const one = t.closest<HTMLElement>('[data-col-annot-one]');
    if (one) { void rewriteOneAnnotation(one.dataset.colAnnotId ?? ''); return; }
    const edit = t.closest<HTMLElement>('[data-col-hunk-edit]');
    if (edit) { openHunkEditor(edit); return; }
    const save = t.closest<HTMLElement>('[data-col-hunk-save]');
    if (save) void commitHunkEditor(save);
  };
  document.addEventListener('click', onClick);
  cleanups.push(() => { document.removeEventListener('click', onClick); if (timer) clearTimeout(timer); });

  const onHash = (): void => {
    const nextPath = currentArticlePath();
    if (nextPath !== lastPath) { lastPath = nextPath; clearProv(); }
    paint();
  };
  window.addEventListener('hashchange', onHash);
  cleanups.push(() => window.removeEventListener('hashchange', onHash));
  cleanups.push(installEditorAiContextBridge(currentArticlePath));
  paint();
  void runSlop();
  // 默认折叠旧 10-Tab（消除双层页签噪音），点击「全部页签 ▸」随时展开；DOM 100% 保留
  tabs?.setAttribute('data-col-collapsed', '1');

  return {
    refresh: async () => { lastPath = currentArticlePath(); clearProv(); await runSlop(); },
    destroy: () => { for (const fn of cleanups) fn(); cleanups.length = 0; },
  };
}
