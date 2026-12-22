/**
 * `#compose` 右栏审查与协同台（协调器，子面板已拆分至 sidebar_novel / sidebar_outline / sidebar_dual_visual）。
 */

import type { ComposeApiClient, ComposeSessionDetail } from './api';
import { createDualVisualPanes } from './sidebar_dual_visual';
import { createNovelPane } from './sidebar_novel';
import { createOutlinePane } from './sidebar_outline';
import { computeRoundDiff, type RightTab } from './store';

export interface RightSidebarDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  getRound: () => number;
  getEpoch: () => number;
  isDisposed: () => boolean;
  getSelectedBlock: () => string;
  setRound: (r: number) => void;
  onReload: (slug: string) => Promise<void>;
  onGenerate: (btn: HTMLButtonElement) => Promise<void>;
  onAdopt: () => Promise<void>;
  onOpenIllustration: () => void;
}

export interface RightSidebarController {
  render(): void;
  getResurfaceHost(): HTMLElement;
  hasUnsavedDraft(): boolean;
  destroy(): void;
}

export function createRightSidebar(
  host: HTMLElement,
  deps: RightSidebarDeps,
): RightSidebarController {
  let rightTab: RightTab = 'outline';

  host.innerHTML =
    `<div class="ms-cm2-rhead">` +
    `<div class="ms-cm2-rhead-top">` +
    `<div class="ms-cm2-seg" data-r-mode></div>` +
    `<span class="badge queued tnum" data-r-status>创作中</span>` +
    `</div>` +
    `<div class="chips ms-cm2-rounds" data-r-rounds></div>` +
    `<div class="ms-cm2-diff-bar" data-r-diff></div>` +
    `<div class="ms-cm2-rhead-fb" style="display:flex;flex-direction:column;gap:6px;margin-top:4px">` +
    `<textarea class="input" data-r-feedback rows="2" placeholder="本轮改写要求（选填，如：展开案例、补足细节）" style="resize:vertical;min-height:46px;font-size:12px"></textarea>` +
    `<div style="display:flex;align-items:center;gap:6px">` +
    `<select class="input" data-r-target aria-label="目标字数" style="height:28px;font-size:12px;flex:1">` +
    `<option value="0">篇幅：默认</option>` +
    `<option value="1200">篇幅：约 1,200 字</option>` +
    `<option value="1800">篇幅：约 1,800 字</option>` +
    `<option value="2500">篇幅：约 2,500 字</option>` +
    `</select>` +
    `</div>` +
    `</div>` +
    `<div class="ms-cm2-rhead-acts">` +
    `<button type="button" class="btn btn-sm" data-r-gen>🔄 按反馈再生成</button>` +
    `<button type="button" class="btn btn-primary btn-sm" data-r-adopt>✓ 采纳入稿</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-cm2-rtabs" data-r-tabs role="tablist"></div>` +
    `<div class="ms-cm2-rbody">` +
    `<div class="ms-cm2-rpane" data-r-pane="outline">` +
    `<div class="ms-cm2-panel-sec">` +
    `<div class="ms-cm2-sec-head"><span>📋 大纲 · 逐节裁决再展开</span><button type="button" class="btn btn-sm" data-ol-gen>🔄 生成大纲</button></div>` +
    `<div data-ol-list></div>` +
    `<p class="ms-cm2-hint" data-ol-note></p>` +
    `<button type="button" class="btn btn-primary btn-sm" data-ol-expand-all>🚀 展开已裁决节</button>` +
    `</div>` +
    `<div class="ms-cm2-panel-sec" data-r-rolling></div>` +
    `</div>` +
    `<div class="ms-cm2-rpane" data-r-pane="novel" hidden>` +
    `<div data-r-novel></div>` +
    `<div class="ms-cm2-panel-sec" data-r-rel><div class="ms-cm2-sec-head"><span>🕸 人物关系力导向图</span></div><div data-r-rel-body></div></div>` +
    `<div class="ms-cm2-panel-sec" data-r-fore><div class="ms-cm2-sec-head"><span>📌 伏笔账本</span></div><div data-r-fore-body></div></div>` +
    `</div>` +
    `<div class="ms-cm2-rpane" data-r-pane="dual" hidden>` +
    `<div class="ms-cm2-panel-sec" data-dual-body></div>` +
    `</div>` +
    `<div class="ms-cm2-rpane" data-r-pane="visual" hidden>` +
    `<div class="ms-cm2-panel-sec">` +
    `<div class="ms-cm2-sec-head"><span>🖼 正稿插图</span><code class="platform-code" data-r-illus-target>落点 末块</code></div>` +
    `<p class="ms-cm2-hint">生成图片追加至当前选中块末尾，仍参与三态裁决。</p>` +
    `<button type="button" class="btn btn-sm" data-r-illus-btn>生成图片</button>` +
    `</div>` +
    `<div class="ms-cm2-panel-sec" data-cv-body></div>` +
    `<div data-r-resurface></div>` +
    `</div>` +
    `</div>`;

  const modeEl = host.querySelector<HTMLElement>('[data-r-mode]')!;
  const statusEl = host.querySelector<HTMLElement>('[data-r-status]')!;
  const roundsEl = host.querySelector<HTMLElement>('[data-r-rounds]')!;
  const diffEl = host.querySelector<HTMLElement>('[data-r-diff]')!;
  const genBtn = host.querySelector<HTMLButtonElement>('[data-r-gen]')!;
  const adoptBtn = host.querySelector<HTMLButtonElement>('[data-r-adopt]')!;
  const tabsEl = host.querySelector<HTMLElement>('[data-r-tabs]')!;
  const panes = Array.from(host.querySelectorAll<HTMLElement>('[data-r-pane]'));
  const illusTargetEl = host.querySelector<HTMLElement>('[data-r-illus-target]')!;
  const illusBtn = host.querySelector<HTMLButtonElement>('[data-r-illus-btn]')!;
  const resurfaceHost = host.querySelector<HTMLElement>('[data-r-resurface]')!;

  const novelPane = createNovelPane(
    host.querySelector<HTMLElement>('[data-r-novel]')!,
    host.querySelector<HTMLElement>('[data-r-rel-body]')!,
    host.querySelector<HTMLElement>('[data-r-fore-body]')!,
    { api: deps.api, getDetail: deps.getDetail, getSlug: deps.getSlug, onReload: deps.onReload },
  );

  const outlinePane = createOutlinePane(
    host.querySelector<HTMLElement>('[data-ol-list]')!,
    host.querySelector<HTMLElement>('[data-ol-note]')!,
    host.querySelector<HTMLButtonElement>('[data-ol-gen]')!,
    host.querySelector<HTMLButtonElement>('[data-ol-expand-all]')!,
    host.querySelector<HTMLElement>('[data-r-rolling]')!,
    {
      api: deps.api,
      getDetail: deps.getDetail,
      getSlug: deps.getSlug,
      getEpoch: deps.getEpoch,
      isDisposed: deps.isDisposed,
      onReload: deps.onReload,
    },
  );

  const dualVisual = createDualVisualPanes(
    host.querySelector<HTMLElement>('[data-dual-body]')!,
    host.querySelector<HTMLElement>('[data-cv-body]')!,
    {
      api: deps.api,
      getDetail: deps.getDetail,
      getSlug: deps.getSlug,
      isDisposed: deps.isDisposed,
      onReload: deps.onReload,
    },
  );

  const syncTabs = (d: ComposeSessionDetail | null): void => {
    const isNovel = d?.kind === 'novel';
    if (!isNovel && rightTab === 'novel') rightTab = 'outline';

    const items: Array<[RightTab, string]> = [
      ['outline', '大纲摘要'],
      ...(isNovel ? ([['novel', '设定集']] as Array<[RightTab, string]>) : []),
      ['dual', '双档案'],
      ['visual', '视觉浮现'],
    ];
    tabsEl.innerHTML = items
      .map(
        ([k, lbl]) =>
          `<button type="button" role="tab" class="ms-cm2-rtab${rightTab === k ? ' is-active' : ''}" data-r-tab="${k}" aria-selected="${rightTab === k ? 'true' : 'false'}">${lbl}</button>`,
      )
      .join('');

    for (const p of panes) {
      p.hidden = p.getAttribute('data-r-pane') !== rightTab;
    }

    if (rightTab === 'dual') dualVisual.onDualActivated();
    if (rightTab === 'visual') dualVisual.onVisualActivated();
  };

  const renderHead = (d: ComposeSessionDetail | null): void => {
    const isNovel = d?.kind === 'novel';
    modeEl.innerHTML =
      `<button type="button" class="${!isNovel ? 'is-active' : ''}" data-cn="k:article">📝 文章</button>` +
      `<button type="button" class="${isNovel ? 'is-active' : ''}" data-cn="k:novel">📖 小说</button>`;

    const composing = d?.status === 'composing';
    statusEl.textContent = !d ? '未选会话' : composing ? '创作中' : '✓ 已采纳封版';
    statusEl.className = `badge tnum ${composing ? 'running' : 'done'}`;

    const rounds = d?.rounds ?? [];
    const curR = deps.getRound();
    roundsEl.innerHTML = rounds.length
      ? rounds
          .map(
            (r) =>
              `<button type="button" class="chip${r.n === curR ? ' is-active' : ''}" data-cm2-round="${r.n}">` +
              `第 ${r.n} 轮<span class="chip-count tnum">${(r.decisions ?? []).length}/${r.blocks.length}</span></button>`,
          )
          .join('')
      : `<span class="ms-cm2-hint">尚无生成轮次</span>`;

    const diff = computeRoundDiff(d);
    if (!diff) {
      diffEl.innerHTML = `<span class="ms-cm2-hint">${
        rounds.length ? '首轮草稿（再生成后显示按块对照）' : '点击下方「按反馈再生成」生成首轮草稿'
      }</span>`;
    } else {
      const adds = diff.rows.filter((x) => x.kind === 'add').length;
      const chgs = diff.rows.filter((x) => x.kind === 'chg').length;
      const dels = diff.rows.filter((x) => x.kind === 'del').length;
      diffEl.innerHTML = diff.rows.length
        ? `<span class="tnum">第${diff.prevN}↔${diff.lastN}轮：</span>` +
          `<span class="ms-cm2-diffrow add tnum">+${adds} 新</span>` +
          `<span class="ms-cm2-diffrow chg tnum">~${chgs} 改</span>` +
          `<span class="ms-cm2-diffrow del tnum">-${dels} 弃</span>`
        : `<span class="ms-cm2-hint">第${diff.prevN}↔${diff.lastN}轮块集一致</span>`;
    }

    genBtn.disabled = !composing;
    adoptBtn.disabled = !(composing && rounds.length > 0);
    illusBtn.disabled = !composing;
    const selBlk = deps.getSelectedBlock();
    illusTargetEl.textContent = selBlk ? `落点 ${selBlk}` : '落点 末块';
  };

  genBtn.addEventListener('click', () => void deps.onGenerate(genBtn));
  adoptBtn.addEventListener('click', () => void deps.onAdopt());
  illusBtn.addEventListener('click', () => deps.onOpenIllustration());

  tabsEl.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-r-tab]');
    const next = btn?.getAttribute('data-r-tab') as RightTab | null;
    if (next && next !== rightTab) {
      rightTab = next;
      syncTabs(deps.getDetail());
    }
  });

  roundsEl.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-cm2-round]');
    const n = Number(btn?.getAttribute('data-cm2-round'));
    if (n > 0) deps.setRound(n);
  });

  modeEl.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>('[data-cn]');
    if (btn) void novelPane.handleCommand(btn);
  });

  return {
    render(): void {
      const d = deps.getDetail();
      dualVisual.onDetailUpdated(d, rightTab === 'visual');
      renderHead(d);
      syncTabs(d);
      novelPane.render(d);
      outlinePane.render(d);
    },
    getResurfaceHost(): HTMLElement {
      return resurfaceHost;
    },
    hasUnsavedDraft(): boolean {
      return novelPane.isEditing() || outlinePane.isEditing();
    },
    destroy(): void {
      dualVisual.destroy();
    },
  };
}
