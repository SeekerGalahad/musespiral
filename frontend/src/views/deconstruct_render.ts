/**
 * 拆书实验室视图 HTML 片段渲染器（从 deconstruct_panel.ts 拆出，Wave 3 ≤ 500L 治理）。
 */

import { escHtml } from '../core/dom';
import { renderQuotaPlanCard } from './deconstruct_progress';
import {
  defaultTemplateName,
  hooksLine,
  planBudgetWarning,
  planHeadline,
  purposeLabel,
  structureHint,
  tensionPoints,
  type BeatRow,
  type DeconstructMode,
  type PlanResult,
  type RunDetail,
  type TemplateMeta,
} from './deconstruct_helpers';

export const SOURCE_KINDS: Array<{ id: 'bookengine' | 'local'; label: string }> = [
  { id: 'bookengine', label: '网络书源' },
  { id: 'local', label: '本地书架' },
];

export const DECON_MODES: Array<{ id: DeconstructMode; label: string; hint: string }> = [
  { id: 'classic', label: '经典拆拍（1–30章）', hint: '逐章抽取节拍、张力与钩子，适合首卷精拆存模板' },
  { id: 'funnel', label: '漏斗全书（骨架报告）', hint: '四级混合算力漏斗，提炼全书单元节奏与候选节拍表' },
  { id: 'story_bible', label: '逆向设定集（StoryBible）', hint: '全量账本抽取 + 实体消歧 + 六栏设定集与 2D 情节矩阵' },
];

export const DECON_PANEL_SHELL_HTML = `
    <div class="bk-decon-sec" id="dc-src-sec">
      <h3 class="bk-decon-h">① 来源与模式</h3>
      <div class="bk-decon-tabs" id="dc-mode-tabs" role="tablist" aria-label="拆书模式"></div>
      <p class="bk-decon-note" id="dc-mode-hint"></p>
      <div class="bk-decon-tabs" id="dc-src-tabs" role="tablist" aria-label="书籍来源"></div>
      <div id="dc-src-body"></div>
      <div id="dc-range-body" class="bk-decon-range"></div>
    </div>
    <div class="bk-decon-sec" id="dc-plan-sec" hidden>
      <h3 class="bk-decon-h">② 计划预览</h3>
      <div id="dc-plan-body"></div>
      <p class="bk-decon-note">先看计划再付费——确认后才发起调用。</p>
      <div class="action-row">
        <button class="btn btn-primary" id="dc-run-btn" type="button">确认并开始拆解</button>
        <button class="btn btn-ghost" id="dc-discard-plan" type="button">放弃计划</button>
      </div>
    </div>
    <div class="bk-decon-sec" id="dc-run-sec" hidden>
      <h3 class="bk-decon-h">③ 执行与进度</h3>
      <div id="dc-run-body"><p class="bk-decon-note">运行中…</p></div>
    </div>
    <div class="bk-decon-sec" id="dc-result-sec" hidden>
      <h3 class="bk-decon-h">④ 结果预览</h3>
      <div id="dc-result-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-save-sec" hidden>
      <h3 class="bk-decon-h">⑤ 存为模板</h3>
      <div id="dc-save-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-tpl-sec">
      <h3 class="bk-decon-h">已有模板</h3>
      <div id="dc-tpl-body"></div>
    </div>
    <div class="bk-decon-sec" id="dc-bible-sec"><h3 class="bk-decon-h">⑥ 逆向设定集</h3><div id="dc-bible-body"></div></div>`;

export function renderPlanHtml(plan: PlanResult): string {
  const hint = structureHint(plan);
  const warn = planBudgetWarning(plan);
  const samplingHtml = plan.sampling
    ? `<p class="bk-decon-note">分层采样：黄金 ${plan.sampling.gold_chapters ?? 0} · 峰值 ${plan.sampling.peak_chapters ?? 0} · 单元 ${plan.sampling.raptor_arcs ?? 0}</p>`
    : '';
  const incHtml =
    (plan.skipped_chapters ?? 0) > 0
      ? `<p class="bk-decon-note">增量追更：跳过 ${plan.skipped_chapters} 章未变旧章，仅抽 ${plan.delta_chapters ?? 0} 章（新增 ${plan.added_chapters ?? 0} / 修改 ${plan.modified_chapters ?? 0}），预计节省 ${Math.round((plan.estimated_saved_ratio || 0) * 100)}% Phase 1 抽取</p>`
      : '';
  return (
    `<p class="bk-decon-head">${escHtml(planHeadline(plan))}</p>` +
    renderQuotaPlanCard(plan) +
    incHtml +
    samplingHtml +
    `<p class="bk-decon-note${hint.ok ? '' : ' bk-decon-warn'}">${escHtml(hint.text)}</p>` +
    (warn ? `<p class="bk-decon-err" role="alert">预算预警：${escHtml(warn)}</p>` : '')
  );
}

export function renderResultHtml(detail: RunDetail): string {
  const chapters = detail.chapters || [];
  const reportHtml = detail.report
    ? `<article class="bk-decon-chapter"><h4 class="bk-decon-ch-title">全书漏斗拆解报告</h4><pre class="bk-decon-report">${escHtml(detail.report)}</pre></article>`
    : '';
  const done = chapters.filter((c) => c.status === 'done');
  if (!done.length && !reportHtml) {
    return '<p class="bk-decon-err">没有可预览的章节（全部 failed/skipped）。诊断件留在 _deconstruct/ 下。</p>';
  }
  return reportHtml + done
    .map((ch) => {
      const beats = (ch.beats || [])
        .map(
          (b) =>
            `<li class="bk-decon-beat"><span class="bk-decon-purp">${escHtml(purposeLabel(String(b.purpose || '')))}</span>` +
            `<span class="bk-decon-beat-sum">${escHtml(String(b.summary || b.title || ''))}</span>` +
            `<span class="bk-decon-beat-ch">${Number(b.target_chars) || 0} 字</span></li>`,
        )
        .join('');
      const mapSummary = ch.map_card?.summary
        ? `<p class="bk-decon-note">${escHtml(ch.map_card.summary)}${ch.map_card.conflict_type ? ` · 冲突：${escHtml(ch.map_card.conflict_type)}` : ''}</p>`
        : '';
      const tension = tensionPoints((ch.rhythm || {}).tension, 240, 40);
      const ratio = Number((ch.structure || {}).dialogue_ratio) || 0;
      return (
        `<article class="bk-decon-chapter">` +
        `<h4 class="bk-decon-ch-title">${Number(ch.index) || 0}. ${escHtml(String(ch.title || ''))}` +
        `<span class="bk-decon-ch-meta">${Number(ch.chars) || 0} 字 · 对话 ${(ratio * 100).toFixed(0)}%</span></h4>` +
        (tension
          ? `<svg class="bk-decon-spark" viewBox="0 0 240 40" preserveAspectRatio="none" role="img" aria-label="张力曲线">` +
            `<polyline points="${tension}" fill="none" stroke="currentColor" stroke-width="1.5"></polyline></svg>`
          : '') +
        mapSummary +
        (beats ? `<ol class="bk-decon-beats">${beats}</ol>` : (mapSummary ? '' : '<p class="bk-decon-note">本章无节拍。</p>')) +
        `<p class="bk-decon-note">钩子：${escHtml(hooksLine(ch.hooks))}</p>` +
        `</article>`
      );
    })
    .join('');
}

export function renderSaveHtml(beats: BeatRow[], label: string, runId: string): string {
  if (!beats.length) {
    return '<p class="bk-decon-note">没有可存的节拍（先跑出 done 章节）。</p>';
  }
  const defaultName = defaultTemplateName(label, runId);
  return (
    '<label class="bk-decon-field">模板名（小写字母/数字/连字符，只增不改）' +
    `<input class="input" id="dc-tpl-name" value="${escHtml(defaultName)}" aria-label="模板名"></label>` +
    '<p class="bk-decon-note">取消勾选即从模板里删掉这一拍。</p>' +
    '<ol class="bk-decon-beats bk-decon-pick">' +
    beats
      .map((b, i) => {
        const key = String(b.id || `#${i}`);
        return (
          `<li class="bk-decon-beat"><label><input type="checkbox" class="dc-keep" checked ` +
          `data-bkey="${escHtml(key)}"> ${escHtml(purposeLabel(String(b.purpose || '')))} · ` +
          `${escHtml(String(b.summary || b.title || ''))} · ${Number(b.target_chars) || 0} 字</label></li>`
        );
      })
      .join('') +
    '</ol><div class="action-row"><button class="btn btn-primary" id="dc-save-btn" type="button">存为模板</button></div>'
  );
}

export function renderTemplatesHtml(tpls: TemplateMeta[]): string {
  return tpls.length
    ? '<ol class="bk-decon-tpls">' +
      tpls
        .map(
          (t) =>
            `<li><b>${escHtml(t.name)}</b> · ${Number(t.beats) || 0} 拍` +
            `${t.source?.label ? ` · 拆自 ${escHtml(t.source.label)}` : ''}</li>`,
        )
        .join('') +
      '</ol>'
    : '<p class="bk-decon-note">还没有模板。拆完一次后可在此「存为模板」。</p>';
}

export function renderRangeControlsHtml(state: {
  mode: DeconstructMode;
  maxChapters?: number;
  chapterStart?: number;
  chapterEnd?: number;
  pauseAfterResolve: boolean;
  incremental: boolean;
}): string {
  if (state.mode === 'classic') {
    return (
      `<label class="bk-decon-field">拆解章数上限（1–30，默认 10）` +
      `<input class="input" id="dc-max-ch" type="number" min="1" max="30" placeholder="10" value="${state.maxChapters ?? ''}"></label>`
    );
  }
  const pauseHtml =
    state.mode === 'story_bible'
      ? `<label class="bk-decon-field"><input type="checkbox" id="dc-pause-resolve"${state.pauseAfterResolve ? ' checked' : ''}> 消歧后暂停供人工校对（推荐）</label>` +
        `<label class="bk-decon-field"><input type="checkbox" id="dc-incremental"${state.incremental ? ' checked' : ''}> 增量追更模式（跳过未变旧章，仅抽新增/修改章）</label>`
      : '';
  return (
    `<div class="action-row">` +
    `<label class="bk-decon-field">起始章（可选）<input class="input" id="dc-ch-start" type="number" min="1" placeholder="1" value="${state.chapterStart ?? ''}"></label>` +
    `<label class="bk-decon-field">结束章（可选）<input class="input" id="dc-ch-end" type="number" min="1" placeholder="全书" value="${state.chapterEnd ?? ''}"></label>` +
    `</div>${pauseHtml}`
  );
}

export function mountBibleSection(
  host: HTMLElement,
  opts: {
    isDisposed: () => boolean;
    bibleStatusLabel: (s: string | undefined) => string;
    onOpen: (hash: string) => void;
  },
): void {
  const bibleBody = host.querySelector<HTMLElement>('#dc-bible-body');
  if (!bibleBody) return;
  bibleBody.innerHTML =
    '<div id="dc-bible-history"></div>' +
    '<label class="bk-decon-field">设定集 book_hash（16 位 hex，plan 返回的）' +
    '<input class="input" id="dc-bible-hash" placeholder="a1b2c3d4e5f60718" aria-label="设定集 book_hash"></label>' +
    '<div class="action-row"><button class="btn btn-primary" id="dc-bible-open" type="button">打开逆向设定集（6 栏）</button></div>' +
    '<div id="dc-bible-stage"></div>';
  host.querySelector('#dc-bible-open')?.addEventListener('click', () => {
    const hash = (host.querySelector<HTMLInputElement>('#dc-bible-hash')?.value || '').trim().toLowerCase();
    opts.onOpen(hash);
  });
  void import('./story_bible_model')
    .then((m) => m.listBiblesRequest())
    .then((res) => {
      if (opts.isDisposed()) return;
      const hist = host.querySelector('#dc-bible-history');
      const items = (res && res.items) || [];
      if (!hist || !items.length) return;
      hist.innerHTML =
        '<label class="bk-decon-field">历史逆向设定集' +
        '<select class="input" id="dc-bible-list" aria-label="选择历史设定集">' +
        '<option value="">— 选择已有设定集 —</option>' +
        items
          .map(
            (b) =>
              `<option value="${escHtml(b.book_hash)}">${escHtml(b.book_title || b.book_hash)}` +
              `（${escHtml(opts.bibleStatusLabel(b.status))} · ${Number(b.cards_count) || 0} 卡）</option>`,
          )
          .join('') +
        '</select></label>';
      host.querySelector<HTMLSelectElement>('#dc-bible-list')?.addEventListener('change', (e) => {
        const hash = (e.target as HTMLSelectElement).value.trim().toLowerCase();
        if (hash) opts.onOpen(hash);
      });
    })
    .catch(() => {});
}

export function renderBookengineSourceHtml(sourceUrl: string, bookUrl: string): string {
  return `
        <label class="bk-decon-field">源地址（sourceUrl）
          <input class="input" id="dc-source-url" placeholder="http(s)://…" value="${escHtml(sourceUrl)}" aria-label="源地址"></label>
        <label class="bk-decon-field">书籍地址（bookUrl）
          <input class="input" id="dc-book-url" placeholder="http(s)://…" value="${escHtml(bookUrl)}" aria-label="书籍地址"></label>
        <div class="action-row"><button class="btn btn-primary" id="dc-plan-btn" type="button">生成零费用计划</button></div>`;
}

export function renderLocalBooksSourceHtml(books: Array<{ id: string; title?: string; chapters?: number; structure?: string }>): string {
  if (!books.length) {
    return (
      '<div class="empty"><div class="empty-title">书架还没有书</div>' +
      '<div class="empty-text">先去「书籍」视图导入本地 TXT（/api/localbook/add），再回来拆。</div>' +
      '<div class="action-row empty-actions"><a class="btn" href="#books?tab=local">去导入本地书</a></div></div>'
    );
  }
  return (
    '<label class="bk-decon-field">选一本书' +
    '<select class="input" id="dc-book-sel" aria-label="选择本地书">' +
    books
      .map(
        (b) =>
          `<option value="${escHtml(b.id)}">${escHtml(b.title || b.id)}` +
          `（${b.structure === 'fixed' ? '未识别结构' : `${Number(b.chapters) || 0} 章`}）</option>`,
      )
      .join('') +
    '</select></label>' +
    '<div class="action-row"><button class="btn btn-primary" id="dc-plan-btn" type="button">生成零费用计划</button></div>'
  );
}


