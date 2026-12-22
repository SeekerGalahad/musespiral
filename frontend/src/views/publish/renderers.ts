/**
 * `#publish` 视图纯渲染模板（publish/index.ts 内部拆分）。
 */

import { escHtml } from '../../core/dom';
import type { ArticleCheckDetail, BatchActionResponse, PublishArticle } from './api';
import { renderDerivativesBar } from './derivatives_bar';
import {
  cardStatus,
  conversionPct,
  coverAssetUrl,
  coverHref,
  editorialHref,
  formatMetaSummary,
  pubCounts,
  readinessOf,
  STAGE_LABELS,
  type PublishFilter,
} from './store';

export const PUBLISH_SHELL_HTML = `
  <div class="ms-pub2-cmd">
    <div class="ms-pub2-cmd-l">
      <span class="ms-pub2-scope">发布队列</span>
      <span class="ms-pub2-sub" data-pub-sub>加载中…</span>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-kbd title="发布中心快捷键 (?)">?</button>
    </div>
    <div class="ms-pub2-omni">
      <span class="ms-pub2-omni-ico" aria-hidden="true">⌕</span>
      <input class="ms-pub2-search" type="search" data-pub-search placeholder="搜索文章标题或路径…（按 / 聚焦）" autocomplete="off" aria-label="搜索发布队列">
      <button class="ms-pub2-search-clear" type="button" data-pub-search-clear hidden title="清空搜索">✕</button>
    </div>
    <div class="ms-pub2-cmd-r">
      <button class="btn" type="button" data-pub-plan title="排期周历：计划 / 已交付 / 已发布 三态口径">排期周历</button>
      <button class="btn btn-primary" type="button" data-pub-import-toggle>+ 导入 / 抓取 ▾</button>
      <div class="ms-pub2-import-pop" data-pub-import-pop hidden>
        <button type="button" data-pub-import-md>↑ 导入本地 .md 文件（支持拖入）</button>
        <button type="button" data-pub-import-fetch>🔗 从微信 URL 抓取</button>
      </div>
      <input type="file" hidden multiple accept=".md,.markdown" data-pub-file-in>
    </div>
  </div>
  <div class="ms-pub2-pipeline" data-pub-funnel aria-label="发布流水线筛选"></div>
  <div class="ms-pub2-subbar">
    <div class="ms-pub2-subbar-l">
      <label class="ms-pub2-sel-all-lbl">
        <input type="checkbox" class="ms-pub2-chk" data-pub-sel-all aria-label="全选当前筛选文章">
        <span>全选</span>
      </label>
      <div class="ms-pub2-mode" data-pub-view role="group" aria-label="视图切换">
        <button class="chip is-active" type="button" data-pview="grid" title="卡片网格">网格</button>
        <button class="chip" type="button" data-pview="list" title="单行列表">列表</button>
      </div>
    </div>
    <div class="ms-pub2-subbar-r">
      <select class="input ms-pub2-sort" data-pub-sort aria-label="排序方式">
        <option value="default">默认队列</option>
        <option value="fail">问题优先 (FAIL↓)</option>
        <option value="date">最新日期</option>
        <option value="chars">字数最多</option>
      </select>
      <span class="ms-pub2-pos" data-pub-pos>—</span>
    </div>
  </div>
  <div class="ms-pub2-drop" data-pub-drop>
    <div class="ms-pub2-stage" data-pub-stage>
      <div class="ms-pub2-batch-result" data-pub-batch-result hidden></div>
      <div class="ms-pub2-grid" data-pub-grid></div>
      <div class="ms-pub2-rows" data-pub-rows hidden></div>
      <div class="ms-pub2-empty" data-pub-empty hidden>
        <div class="ms-pub2-empty-title" data-pub-empty-title>暂无文章</div>
        <div class="ms-pub2-empty-text" data-pub-empty-text>工作目录下还没有文章。拖入 .md 文件自动创建，或用 musespiral notes draft 生成待审文章。</div>
        <button class="btn btn-primary" type="button" data-pub-empty-act>刷新队列</button>
      </div>
    </div>
    <aside class="ms-pub2-inspector" data-pub-inspector aria-label="文章快览" hidden></aside>
    <div class="ms-pub2-drop-overlay" data-pub-overlay hidden>
      <div class="ms-pub2-drop-title">松开鼠标，创建文章</div>
      <div class="ms-pub2-drop-sub">支持拖入一个或多个 .md 文件</div>
    </div>
  </div>
  <div class="ms-pub2-batch-bar" data-pub-batch-bar hidden>
    <span><b data-pub-batch-n>0</b> 篇已选</span>
    <button class="btn btn-sm" type="button" data-pub-batch-check>批量检查</button>
    <button class="btn btn-sm btn-primary" type="button" data-pub-batch-pack>批量打包</button>
    <button class="btn btn-sm btn-ghost" type="button" data-pub-batch-clear>清空</button>
  </div>
`;

export function renderPipelineHtml(
  counts: ReturnType<typeof pubCounts>,
  filter: PublishFilter,
): string {
  const pendConv = conversionPct(counts.pending, counts.draft + counts.pending);
  const revConv = conversionPct(counts.reviewed, counts.pending + counts.reviewed);
  const pubConv = conversionPct(counts.published, counts.all);

  const stageBtn = (
    key: PublishFilter,
    label: string,
    count: number,
    rate = '',
    extraCls = '',
  ): string =>
    `<button class="ms-pub2-pstage${filter === key ? ' is-active' : ''}${extraCls ? ` ${extraCls}` : ''}" type="button" data-pub-filter="${key}">
      <span>${label}</span>
      <span class="ms-pub2-pstage-n">${count}</span>
      ${rate ? `<span class="ms-pub2-pstage-rate">${escHtml(rate)}</span>` : ''}
    </button>`;

  return [
    stageBtn('all', '全部', counts.all),
    '<span class="ms-pub2-psep" aria-hidden="true"></span>',
    stageBtn('draft', '草稿', counts.draft),
    '<span class="ms-pub2-parrow" aria-hidden="true">›</span>',
    stageBtn('pending', '待审', counts.pending, pendConv),
    '<span class="ms-pub2-parrow" aria-hidden="true">›</span>',
    stageBtn('reviewed', '已审', counts.reviewed, revConv),
    '<span class="ms-pub2-parrow" aria-hidden="true">›</span>',
    stageBtn('published', '已发布', counts.published, pubConv),
    '<span class="ms-pub2-psep" aria-hidden="true"></span>',
    stageBtn('fail', '⚠ 有问题', counts.fail, '', 'is-fail'),
  ].join('');
}

export function renderCheckPillHtml(a: PublishArticle): string {
  const c = a.checks ?? {};
  const fail = Number(c.fail ?? 0);
  const warn = Number(c.warn ?? 0);
  const ready = readinessOf(c);
  if (fail > 0) {
    const label = `FAIL ${fail}${warn > 0 ? ` · WARN ${warn}` : ''}`;
    return `<span class="ms-pub2-ready is-blocked ms-pub2-fail-link" role="link" tabindex="0" data-pub-checks="${escHtml(a.path)}" title="${escHtml(ready.title)}">${label}</span>`;
  }
  if (warn > 0) {
    return `<span class="ms-pub2-ready is-warn" title="${escHtml(ready.title)}">WARN ${warn} · 待复核</span>`;
  }
  return `<span class="ms-pub2-ready is-ready" title="${escHtml(ready.title)}">✓ 就绪</span>`;
}

export interface ItemRenderFlags {
  isSel: boolean;
  isCur: boolean;
  isInsp: boolean;
}

export function renderCardHtml(a: PublishArticle, idx: number, flags: ItemRenderFlags): string {
  const st = cardStatus(a);
  const title = a.title || a.path;
  const coverUrl = coverAssetUrl(a.path, a.cover);
  return `<article class="ms-pub2-card${flags.isSel ? ' is-selected' : ''}${flags.isCur ? ' is-cursor' : ''}${flags.isInsp ? ' is-inspected' : ''}" data-stage="${st}" data-pub-card="${escHtml(a.path)}" data-pub-idx="${idx}">
    ${coverUrl ? `<div class="ms-pub2-cover"><img class="ms-pub2-cover-img" src="${escHtml(coverUrl)}" alt="" loading="lazy"></div>` : ''}
    <div class="ms-pub2-card-top">
      <div class="ms-pub2-card-top-l">
        <input type="checkbox" class="ms-pub2-chk" data-pub-pick="${escHtml(a.path)}"${flags.isSel ? ' checked' : ''} aria-label="选中 ${escHtml(title)}">
        <span class="badge stamp ${st}">${STAGE_LABELS[st]}</span>
      </div>
      ${a.date ? `<span class="ms-pub2-card-date">${escHtml(a.date)}</span>` : ''}
    </div>
    <div class="ms-pub2-card-body">
      <h3 class="ms-pub2-card-title">${escHtml(title)}</h3>
      <div class="ms-pub2-meta">${escHtml(formatMetaSummary(a))}</div>
      <div class="ms-pub2-checks">${renderCheckPillHtml(a)}</div>
      ${renderDerivativesBar(a.path, a.derivatives, true)}
    </div>
    <div class="ms-pub2-card-foot">
      <div class="ms-pub2-actions">
        <a class="btn btn-sm" href="${escHtml(coverHref(a.path))}" data-pub-stop>封面</a>
        <button class="btn btn-sm" type="button" data-pub-fb="${escHtml(a.path)}" data-pub-fb-title="${escHtml(title)}" data-pub-stop>→ 素材库</button>
      </div>
      <a class="ms-pub2-editorial" href="${escHtml(editorialHref(a.path))}" data-pub-stop>同屏审改 →</a>
    </div>
  </article>`;
}

export function renderRowHtml(a: PublishArticle, idx: number, flags: ItemRenderFlags): string {
  const st = cardStatus(a);
  const title = a.title || a.path;
  return `<div class="ms-pub2-row${flags.isSel ? ' is-selected' : ''}${flags.isCur ? ' is-cursor' : ''}${flags.isInsp ? ' is-inspected' : ''}" data-pub-card="${escHtml(a.path)}" data-pub-idx="${idx}">
    <input type="checkbox" class="ms-pub2-chk" data-pub-pick="${escHtml(a.path)}"${flags.isSel ? ' checked' : ''} aria-label="选中 ${escHtml(title)}">
    <span class="badge stamp ${st}">${STAGE_LABELS[st]}</span>
    <div class="ms-pub2-row-main">
      <div class="ms-pub2-row-title">${escHtml(title)}</div>
      <div class="ms-pub2-row-path">${escHtml(a.path)} · ${escHtml(formatMetaSummary(a))}</div>
    </div>
    <div class="ms-pub2-checks">${renderCheckPillHtml(a)}</div>
    <div class="ms-pub2-row-date">${escHtml(a.date || '—')}</div>
    <div class="ms-pub2-actions" style="justify-content:flex-end">
      <a class="btn btn-sm" href="${escHtml(coverHref(a.path))}" data-pub-stop>封面</a>
      <button class="btn btn-sm" type="button" data-pub-fb="${escHtml(a.path)}" data-pub-fb-title="${escHtml(title)}" data-pub-stop>→ 素材库</button>
      <a class="ms-pub2-editorial" href="${escHtml(editorialHref(a.path))}" data-pub-stop>审改 →</a>
    </div>
  </div>`;
}

export interface InspectorRenderState {
  loading: boolean;
  error: string;
  checks: ArticleCheckDetail[];
  excerpt: string;
}

export function renderInspectorHtml(art: PublishArticle, state: InspectorRenderState): string {
  const st = cardStatus(art);
  const title = art.title || art.path;
  const passCount = Number(art.checks?.pass ?? 0);
  const issuesHtml = state.loading
    ? '<div class="ms-pub2-issue-row">加载详情检查中…</div>'
    : state.error
      ? `<div class="ms-pub2-issue-row is-fail">加载详情失败：${escHtml(state.error)}</div>`
      : state.checks.filter((c) => c.level === 'FAIL' || c.level === 'WARN').length
        ? state.checks
            .filter((c) => c.level === 'FAIL' || c.level === 'WARN')
            .map((c) => {
              const msg = String(c.message || '');
              const isCover = /封面|cover/i.test(msg);
              const fixHref = isCover ? coverHref(art.path) : editorialHref(art.path);
              const fixLabel = isCover ? '去设封面 →' : '去审改 →';
              return `<div class="ms-pub2-issue-row ${c.level === 'FAIL' ? 'is-fail' : 'is-warn'}" style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span>${escHtml(c.level || '')} · ${escHtml(msg)}</span><a class="btn btn-sm btn-ghost" href="${escHtml(fixHref)}" style="flex:none">${fixLabel}</a></div>`;
            })
            .join('')
        : `<div class="ms-pub2-issue-row is-pass">全部 ${passCount} 项规则通过，可直接打包或创建草稿。</div>`;

  const excerptHtml = state.loading
    ? '读取正文预览中…'
    : state.error
      ? '正文暂不可用，请打开同屏审改查看。'
      : state.excerpt || '（正文为空）';

  return `
    <div class="ms-pub2-insp-head">
      <div class="ms-pub2-insp-top">
        <div>
          <h3 class="ms-pub2-insp-title">${escHtml(title)}</h3>
          <div class="ms-pub2-insp-path">${escHtml(art.path)}</div>
        </div>
        <button class="btn btn-ghost btn-sm" type="button" data-pub-insp-close aria-label="关闭快览">✕</button>
      </div>
      <div class="ms-pub2-insp-meta">
        <span class="badge stamp ${st}">${STAGE_LABELS[st]}</span>
        <span>${art.date ? `${escHtml(art.date)} · ` : ''}${escHtml(formatMetaSummary(art))}</span>
      </div>
      <div class="ms-pub2-insp-acts">
        <a class="btn btn-sm btn-primary" href="${escHtml(editorialHref(art.path))}">打开同屏审改 →</a>
        <button class="btn btn-sm" type="button" data-pub-rich-copy="${escHtml(art.path)}">📋 复制富文本</button>
        <a class="btn btn-sm" href="${escHtml(coverHref(art.path))}">视觉封面</a>
        <button class="btn btn-sm" type="button" data-pub-podcast="${escHtml(art.path)}" data-pub-podcast-title="${escHtml(title)}">🎙 播客</button>
        <button class="btn btn-sm" type="button" data-pub-essay="${escHtml(art.path)}">📄 交互长文</button>
        <button class="btn btn-sm" type="button" data-pub-fb="${escHtml(art.path)}" data-pub-fb-title="${escHtml(title)}">→ 素材库</button>
      </div>
    </div>
    <div class="ms-pub2-insp-body">
      <div class="ms-pub2-insp-box">
        <div class="ms-pub2-insp-box-head">
          <span class="ms-pub2-insp-label">多模态衍生品矩阵（点击生成或更新）</span>
        </div>
        ${renderDerivativesBar(art.path, art.derivatives, false)}
      </div>
      <div class="ms-pub2-insp-box">
        <div class="ms-pub2-insp-box-head">
          <span class="ms-pub2-insp-label">质量门检查（PASS ${passCount}）</span>
          ${renderCheckPillHtml(art)}
        </div>
        ${issuesHtml}
      </div>
      <div>
        <div class="ms-pub2-insp-label" style="margin-bottom:6px">正文摘录预览</div>
        <pre class="ms-pub2-insp-preview">${escHtml(excerptHtml)}</pre>
      </div>
    </div>
  `;
}

export function renderBatchResultHtml(
  kind: 'check' | 'pack',
  res: BatchActionResponse,
  platform?: string,
): string {
  const rows = Array.isArray(res.rows) ? res.rows : [];
  const totals = res.totals ?? {};
  const title =
    kind === 'check'
      ? `批量检查结果（共 ${totals.n ?? rows.length} 篇 · 失败 ${totals.fail ?? 0} · 通过 ${totals.clean ?? 0}）`
      : `批量打包结果 · ${platform || ''}（共 ${totals.n ?? rows.length} 项 · 成功 ${totals.ok ?? 0} · 错误 ${totals.error ?? 0}）`;
  const trHtml = rows
    .map((r) => {
      const platTag = (r as { platform?: string }).platform;
      const baseLabel = r.title || r.path || '—';
      const label = kind === 'pack' && platTag ? `${baseLabel} · ${platTag}` : baseLabel;
      const statusText =
        kind === 'check'
          ? r.error
            ? `错误：${r.error}`
            : (r.fail ?? 0) > 0
              ? `FAIL ${r.fail}${r.warn ? ` / WARN ${r.warn}` : ''}${r.first_fail ? `（${r.first_fail}）` : ''}`
              : r.warn
                ? `WARN ${r.warn}`
                : '通过'
          : r.error
            ? `失败：${r.error}`
            : r.dir || r.output || r.status || '完成';
      return `<tr><td>${escHtml(label)}</td><td>${escHtml(statusText)}</td></tr>`;
    })
    .join('');
  return `
    <div class="ms-pub2-modal-head">
      <strong>${escHtml(title)}</strong>
      <button class="btn btn-ghost btn-sm" type="button" data-pub-batch-close>关闭</button>
    </div>
    <table class="ms-pub2-batch-table">
      <thead><tr><th>文章</th><th>结果</th></tr></thead>
      <tbody>${trHtml || '<tr><td colspan="2">无返回条目</td></tr>'}</tbody>
    </table>
  `;
}
