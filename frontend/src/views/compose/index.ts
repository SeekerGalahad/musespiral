/**
 * `#compose`（创作工坊）现代 Vite + TypeScript 视图入口。
 *
 * Strangler Fig 迁移契约：
 * - 非破坏性接管 `#view-compose`（旧 DOM 仅挂 `.ms-cm2-legacy-hidden`）；
 * - 视口锁定全宽三栏（`data-ms-cm2-root="1"`）：48px 命令头 · 左素材/人设/真实预算 ·
 *   中克制分块三态裁决流 · 右固定动作头 + 3/4-Tab 协同台；
 * - 首屏自动落位活跃会话，切会话静默吞并 `AbortError` 并守卫未保存 `loc-*`/编辑态；
 * - 零 `MutationObserver`、零 `setInterval` 轮询；
 * - 智能组稿三步向导拆入二级懒加载 chunk `./smart_modal`；
 * - URL 含 `?legacy_compose=1` 时自动跳过现代接管，无缝回退旧壳。
 */

import { isAbortError } from '../../core/api';
import { escHtml, showToast } from '../../core/dom';
import * as sse from '../../core/sse';
import {
  type ComposeApiClient,
  type ComposeConflict,
  type ComposeSessionDetail,
  type ComposeSessionSummary,
  type DiscoverCandidate,
  defaultComposeApi,
  waitForComposeJob,
} from './api';
import { type BlocksController, createBlocksController } from './blocks';
import { type RightSidebarController, createRightSidebar } from './sidebars';
import { createSourcesController, type SourcesController } from './sources';
import {
  askComposeConfirm,
  type ComposeWorkCopy,
  composeModeOf,
  editorialHref,
  type MaterialMeta,
  parseComposeHash,
  pickInitialSessionSlug,
  slugifyTitle,
} from './store';
import './compose.css';

export interface ComposeViewHandle {
  refresh(opts?: { slug?: string; round?: number; force?: boolean }): Promise<void>;
  destroy(): void;
}

let activeHandle: ComposeViewHandle | null = null;

function toastWithAction(message: string, label: string, fn: () => void): void {
  const legacy = (window as unknown as {
    toast?: (m: string, k?: string, a?: { label: string; fn: () => void }) => void;
  }).toast;
  if (typeof legacy === 'function') legacy(message, 'success', { label, fn });
  else showToast(message, 'ok');
}

function updateNavComposeBadge(sessions: ComposeSessionSummary[]): void {
  const el = document.getElementById('nav-badge-compose');
  if (!el) return;
  const activeCount = sessions.filter((s) => s.status === 'composing').length;
  el.hidden = activeCount <= 0;
  el.textContent = activeCount > 0 ? String(activeCount) : '';
}

export function mountComposeView(
  hostOverride?: HTMLElement | null,
  api: ComposeApiClient = defaultComposeApi,
): ComposeViewHandle | null {
  if (typeof document === 'undefined') return null;
  const section = hostOverride ?? document.getElementById('view-compose');
  if (!section) return null;

  if (activeHandle && section.querySelector(':scope > .ms-cm2')) {
    const parsed = parseComposeHash(window.location.hash);
    void activeHandle.refresh({ slug: parsed.slug || undefined, round: parsed.round || undefined });
    return activeHandle;
  }

  // 非破坏性隐藏旧壳子元素
  Array.from(section.children).forEach((child) => {
    if (
      !child.classList.contains('ms-cm2') &&
      !child.classList.contains('amb') &&
      !child.classList.contains('wf-ctx-banner')
    ) {
      child.classList.add('ms-cm2-legacy-hidden');
    }
  });

  const root = document.createElement('div');
  root.className = 'ms-cm2';
  root.setAttribute('data-ms-cm2-root', '1');
  root.innerHTML =
    `<header class="ms-cm2-cmd">` +
    `<div class="ms-cm2-cmd-l">` +
    `<button type="button" class="btn btn-ghost btn-sm" data-cm2-left-tog title="折叠/展开素材池 ([)">☰</button>` +
    `<button type="button" class="ms-cm2-ses-btn" data-cm2-ses-btn aria-haspopup="true">` +
    `<span class="ms-cm2-dot" data-cm2-ses-dot></span>` +
    `<span class="ms-cm2-ses-name" data-cm2-ses-name>加载中…</span>` +
    `<span class="badge indigo" data-cm2-ses-kind hidden></span>` +
    `<span class="ms-cm2-caret">▾</span>` +
    `</button>` +
    `<span class="ms-cm2-cmd-meta tnum" data-cm2-sub>加载中…</span>` +
    `</div>` +
    `<div class="ms-cm2-cmd-r">` +
    `<button type="button" class="btn btn-ghost btn-sm" data-cm2-kbd title="快捷键速查 (?)">?</button>` +
    `<button type="button" class="btn btn-sm" data-cm2-new-open>＋ 新建会话</button>` +
    `<button type="button" class="btn btn-primary btn-sm" data-cm2-smart>✨ 智能组稿</button>` +
    `</div>` +
    `<div class="ms-cm2-pop ms-cm2-ses-pop" data-cm2-ses-pop hidden>` +
    `<input class="input" data-cm2-ses-q placeholder="筛选会话标题或 slug…" autocomplete="off">` +
    `<div class="ms-cm2-ses-list" data-cm2-sessions></div>` +
    `</div>` +
    `<div class="ms-cm2-pop ms-cm2-new-pop" data-cm2-new-pop hidden>` +
    `<div class="ms-cm2-sec-head"><span>新建创作会话</span></div>` +
    `<input class="input" data-cm2-new-title placeholder="标题（输入中文自动生成短名）">` +
    `<input class="input ms-cm2-mono" data-cm2-new-slug placeholder="短名 slug（可微调）">` +
    `<div class="ms-cm2-pop-acts">` +
    `<button type="button" class="btn btn-sm" data-cm2-new-cancel>取消</button>` +
    `<button type="button" class="btn btn-primary btn-sm" data-cm2-new-btn>创建并进入</button>` +
    `</div>` +
    `</div>` +
    `</header>` +
    `<div class="empty ms-cm2-empty" data-cm2-empty hidden>` +
    `<div class="empty-title">暂无创作会话</div>` +
    `<div class="empty-text">多素材入池 + 分块三态裁决 + 轮次迭代：用「✨ 智能组稿」三步向导，或右上新建空白会话。</div>` +
    `<div class="action-row">` +
    `<button type="button" class="btn btn-primary" data-cm2-empty-smart>✨ 智能组稿</button>` +
    `<button type="button" class="btn" data-cm2-empty-new>＋ 新建会话</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-cm2-grid" data-cm2-grid hidden>` +
    `<aside class="ms-cm2-left" aria-label="素材池与预算" data-cm2-left></aside>` +
    `<section class="ms-cm2-center" aria-label="分块裁决工作区">` +
    `<div class="ms-cm2-subbar" data-cm2-subbar></div>` +
    `<div class="ms-cm2-stream" data-cm2-blocks tabindex="-1"></div>` +
    `<div class="empty ms-cm2-blocks-empty" data-cm2-blocks-empty hidden>` +
    `<div class="empty-title">尚无 AI 草稿</div>` +
    `<div class="empty-text">左侧素材就绪后，点右栏「🔄 按反馈再生成」（快捷键 ⌘⏎ / Ctrl+⏎）。</div>` +
    `</div>` +
    `</section>` +
    `<aside class="ms-cm2-right" aria-label="大纲、设定与协作工具" data-cm2-right></aside>` +
    `</div>`;
  section.appendChild(root);

  const subEl = root.querySelector<HTMLElement>('[data-cm2-sub]')!;
  const leftTogBtn = root.querySelector<HTMLButtonElement>('[data-cm2-left-tog]')!;
  const sesBtn = root.querySelector<HTMLButtonElement>('[data-cm2-ses-btn]')!;
  const sesDotEl = root.querySelector<HTMLElement>('[data-cm2-ses-dot]')!;
  const sesNameEl = root.querySelector<HTMLElement>('[data-cm2-ses-name]')!;
  const sesKindEl = root.querySelector<HTMLElement>('[data-cm2-ses-kind]')!;
  const sesPopEl = root.querySelector<HTMLElement>('[data-cm2-ses-pop]')!;
  const sesFilterEl = root.querySelector<HTMLInputElement>('[data-cm2-ses-q]')!;
  const sessionsEl = root.querySelector<HTMLElement>('[data-cm2-sessions]')!;

  const kbdBtn = root.querySelector<HTMLButtonElement>('[data-cm2-kbd]')!;
  const newOpenBtn = root.querySelector<HTMLButtonElement>('[data-cm2-new-open]')!;
  const newPopEl = root.querySelector<HTMLElement>('[data-cm2-new-pop]')!;
  const newSlugInput = root.querySelector<HTMLInputElement>('[data-cm2-new-slug]')!;
  const newTitleInput = root.querySelector<HTMLInputElement>('[data-cm2-new-title]')!;
  const newCancelBtn = root.querySelector<HTMLButtonElement>('[data-cm2-new-cancel]')!;
  const newBtn = root.querySelector<HTMLButtonElement>('[data-cm2-new-btn]')!;
  const smartBtn = root.querySelector<HTMLButtonElement>('[data-cm2-smart]')!;

  const emptyEl = root.querySelector<HTMLElement>('[data-cm2-empty]')!;
  const emptySmartBtn = root.querySelector<HTMLButtonElement>('[data-cm2-empty-smart]')!;
  const emptyNewBtn = root.querySelector<HTMLButtonElement>('[data-cm2-empty-new]')!;
  const gridEl = root.querySelector<HTMLElement>('[data-cm2-grid]')!;
  const leftEl = root.querySelector<HTMLElement>('[data-cm2-left]')!;
  const subbarEl = root.querySelector<HTMLElement>('[data-cm2-subbar]')!;
  const blocksEl = root.querySelector<HTMLElement>('[data-cm2-blocks]')!;
  const blocksEmptyEl = root.querySelector<HTMLElement>('[data-cm2-blocks-empty]')!;
  const rightEl = root.querySelector<HTMLElement>('[data-cm2-right]')!;

  // 视图单一状态与世代令牌
  let disposed = false;
  let dirty = false;
  let sessionEpoch = 0;
  let leftCollapsed = false;
  let slugEditedManually = false;
  let sessions: ComposeSessionSummary[] = [];
  let detail: ComposeSessionDetail | null = null;
  let currentSlug = '';
  let pendingSlug = '';
  let currentRound = 0;
  let discoverList: DiscoverCandidate[] = [];
  let discoverLoaded = false;
  const knownSections: Record<string, string[]> = {};
  const pathByName: Record<string, string> = {};
  const metaMap = new Map<string, MaterialMeta>();
  let workCopy: ComposeWorkCopy | null = null;
  let selectedBlockId = '';
  let conflicts: ComposeConflict[] = [];
  let appliedConstraintIds: string[] = [];
  let resurfaceHandle: { destroy: () => void } | null = null;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;

  let sourcesCtrl: SourcesController;
  let blocksCtrl: BlocksController;
  let rightCtrl: RightSidebarController;

  const renderSessionList = (): void => {
    const q = (sesFilterEl.value || '').trim().toLowerCase();
    const filtered = sessions.filter(
      (s) =>
        !q ||
        (s.title || '').toLowerCase().includes(q) ||
        s.slug.toLowerCase().includes(q),
    );
    const composing = filtered.filter((s) => s.status === 'composing');
    const adopted = filtered.filter((s) => s.status !== 'composing');
    const renderOpt = (s: ComposeSessionSummary): string =>
      `<button type="button" class="ms-cm2-ses-opt${s.slug === currentSlug ? ' is-active' : ''}" data-cm2-sel="${escHtml(s.slug)}">` +
      `<span class="ms-cm2-ses-opt-l">` +
      `<span class="ms-cm2-dot${s.status === 'adopted' ? ' adopted' : ''}"></span>` +
      `<span class="ms-cm2-ses-opt-t">${escHtml(s.title || s.slug)}</span>` +
      `</span>` +
      `<span class="ms-cm2-ses-opt-m tnum">${s.kind === 'novel' ? '小说' : '文章'} · ${s.rounds ?? 0}轮</span>` +
      `</button>`;

    sessionsEl.innerHTML =
      (composing.length
        ? `<div class="ms-cm2-ses-grp">创作中 (${composing.length})</div>${composing.map(renderOpt).join('')}`
        : '') +
      (adopted.length
        ? `<div class="ms-cm2-ses-grp">已采纳封版 (${adopted.length})</div>${adopted.map(renderOpt).join('')}`
        : '') || `<p class="ms-cm2-hint" style="padding:10px;text-align:center">无匹配会话</p>`;
  };

  const paintAll = (): void => {
    if (disposed) return;
    updateNavComposeBadge(sessions);
    section.setAttribute('data-compose-mode', composeModeOf(detail?.kind));
    renderSessionList();

    emptyEl.hidden = sessions.length > 0;
    gridEl.hidden = !(detail && currentSlug);

    if (!detail) {
      sesDotEl.className = 'ms-cm2-dot';
      sesNameEl.textContent = sessions.length ? '选择会话…' : '暂无会话';
      sesKindEl.hidden = true;
      subEl.textContent = sessions.length
        ? `共 ${sessions.length} 个会话`
        : '点右上「✨ 智能组稿」或「＋ 新建会话」开启创作';
      rightCtrl.render();
      return;
    }

    const rounds = detail.rounds ?? [];
    if (!currentRound || !rounds.some((r) => r.n === currentRound)) {
      currentRound = rounds.length ? rounds[rounds.length - 1].n : 0;
    }

    sesDotEl.className = `ms-cm2-dot${detail.status === 'adopted' ? ' adopted' : ''}`;
    sesNameEl.textContent = detail.title || detail.slug;
    sesKindEl.hidden = false;
    sesKindEl.textContent = detail.kind === 'novel' ? '📖 小说' : '📝 文章';
    subEl.textContent =
      `${detail.status === 'composing' ? '创作中' : '已封版'}` +
      ` · 素材 ${detail.sources.length} · 轮次 ${rounds.length}` +
      `${detail.final_article ? ` · 正稿 ${detail.final_article}` : ''}`;

    sourcesCtrl.render();
    blocksCtrl.render();
    rightCtrl.render();
  };

  const hasUnsavedChanges = (): boolean =>
    blocksCtrl.hasUnsavedDraft() || rightCtrl.hasUnsavedDraft();

  const reloadSession = async (slugToLoad = currentSlug): Promise<void> => {
    if (!slugToLoad) {
      detail = null;
      currentSlug = '';
      pendingSlug = '';
      currentRound = 0;
      workCopy = null;
      paintAll();
      return;
    }
    const switching = slugToLoad !== (pendingSlug || currentSlug);
    if (switching) {
      sessionEpoch += 1;
    }
    pendingSlug = slugToLoad;
    const reqEpoch = sessionEpoch;
    try {
      const nextDetail = await api.getSession(slugToLoad, { abortKey: 'cm2:detail' });
      if (disposed || reqEpoch !== sessionEpoch) return;
      pendingSlug = '';
      detail = nextDetail;
      const prevLoadedSlug = currentSlug;
      currentSlug = slugToLoad;
      // 仅当切换会话时清空工作副本；同会话重载交由 blocks.mergeWorkCopy 保护未落盘 loc-* 段
      if (slugToLoad !== prevLoadedSlug) {
        workCopy = null;
        selectedBlockId = '';
      }
      if (!disposed) paintAll();
    } catch (err) {
      if (isAbortError(err) || disposed || reqEpoch !== sessionEpoch) return;
      pendingSlug = '';
      detail = null;
      currentSlug = '';
      showToast(`加载会话失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      if (!disposed) paintAll();
    }
  };

  const switchSessionSafe = async (nextSlug: string): Promise<void> => {
    if (!nextSlug || nextSlug === (pendingSlug || currentSlug)) {
      sesPopEl.hidden = true;
      return;
    }
    if (hasUnsavedChanges()) {
      const ok = await askComposeConfirm({
        title: '未保存草稿提醒',
        message: '当前会话仍有行内编辑或未并入正式块的本地段，切换将丢弃未落盘内容，确认切换？',
        confirmText: '放弃并切换',
      });
      if (!ok) return;
    }
    sesPopEl.hidden = true;
    const targetHash = `#compose?s=${encodeURIComponent(nextSlug)}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
    await reloadSession(nextSlug);
  };

  const refresh = async (opts?: { slug?: string; round?: number; force?: boolean }): Promise<void> => {
    dirty = false;
    const reqList = api
      .listSessions({ abortKey: 'cm2:list' })
      .then((list) => {
        sessions = list;
      })
      .catch((err) => {
        if (!isAbortError(err)) {
          showToast(`加载创作会话失败：${err instanceof Error ? err.message : String(err)}`, 'err');
        }
      });

    const reqDiscover =
      !discoverLoaded || opts?.force
        ? api
            .listDiscover({ abortKey: 'cm2:discover' })
            .then((list) => {
              discoverList = list;
              discoverLoaded = true;
            })
            .catch(() => {
              discoverList = [];
            })
        : Promise.resolve();

    await Promise.all([reqList, reqDiscover]);
    if (disposed) return;

    const chosenSlug = pickInitialSessionSlug(sessions, opts?.slug ?? currentSlug);
    if (!opts?.slug && !currentSlug && chosenSlug && window.location.hash.startsWith('#compose')) {
      try {
        window.history?.replaceState?.(null, '', `#compose?s=${encodeURIComponent(chosenSlug)}`);
      } catch {
        /* ignore */
      }
    }
    if (opts?.round && opts.round > 0) currentRound = opts.round;
    await reloadSession(chosenSlug);
  };

  const onGenerate = async (btn: HTMLButtonElement): Promise<void> => {
    const slug = currentSlug;
    if (!slug) return;
    const epoch = sessionEpoch;
    const fbEl = rightEl.querySelector<HTMLTextAreaElement>('[data-r-feedback]');
    const targetEl = rightEl.querySelector<HTMLSelectElement>('[data-r-target]');
    const feedback = (fbEl?.value || '').trim() || undefined;
    const targetVal = Number(targetEl?.value || '0') || 0;
    const target_chars = targetVal > 0 ? targetVal : undefined;
    btn.disabled = true;
    workCopy = null;
    try {
      const started = await api.generateRound(slug, { feedback, target_chars });
      if (fbEl) fbEl.value = '';
      showToast('已入队（进度见右上任务中心）', 'ok');
      const job = await waitForComposeJob(api, started.job_id);
      if (disposed) return;
      if (job.status === 'failed') {
        showToast(`再生成失败：${job.error || '未知错误'}`, 'err');
      } else {
        const res = job.result ?? {};
        if (epoch === sessionEpoch) {
          conflicts = Array.isArray(res.conflicts) ? (res.conflicts as ComposeConflict[]) : [];
          appliedConstraintIds = Array.isArray(res.applied_constraint_ids)
            ? (res.applied_constraint_ids as string[])
            : [];
        }
        showToast('再生成完成', 'ok');
      }
      if (epoch === sessionEpoch) {
        await reloadSession(slug);
        if (detail?.rounds?.length) {
          currentRound = detail.rounds[detail.rounds.length - 1].n;
          paintAll();
        }
      }
    } catch (err) {
      if (!isAbortError(err)) {
        showToast(`再生成提交失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    } finally {
      btn.disabled = detail?.status !== 'composing';
    }
  };

  const onAdopt = async (): Promise<void> => {
    const slug = currentSlug;
    if (!slug) return;
    if (workCopy && workCopy.locN > 0) {
      const proceed = await askComposeConfirm({
        title: '存在未并入本地段',
        message: `当前尚有 ${workCopy.locN} 个本地新增/拆分段未并入正式块（不会随采纳入稿）。是否先取消并点「↑ 并入上块」，还是直接按已裁决正式块采纳？`,
        confirmText: '直接采纳入稿',
      });
      if (!proceed) return;
    } else {
      const ok = await askComposeConfirm({
        title: '采纳入稿',
        message: `本轮裁决合并入 draft.md，正稿 ${slug}.md 入文章队列（自动产出 habits 训练对）；采纳后会话封版不可再生成。`,
        confirmText: '采纳入稿',
      });
      if (!ok) return;
    }

    try {
      const res = await api.adoptSession(slug);
      const art = res.article || `${slug}.md`;
      const href = editorialHref(art);
      toastWithAction(
        `已入稿：${art}（habits 学习 ${res.habits_learned ?? 0} 对）`,
        '进入同屏审改台 →',
        () => {
          if (href) window.location.hash = href.slice(1);
        },
      );
      await refresh({ slug, force: true });
    } catch (err) {
      showToast(`采纳失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const onOpenIllustration = (): void => {
    if (detail?.status !== 'composing') {
      showToast('会话已采纳入稿，不能再插图', 'info');
      return;
    }
    const w = window as unknown as {
      mgLoad?: () => Promise<void>;
      MG?: {
        mountDrawer?: (o: {
          context: string;
          slim: boolean;
          onAdopt: (a: { id: string }) => Promise<void>;
        }) => void;
      };
    };
    if (typeof w.mgLoad !== 'function') {
      showToast('共享生图面板未就绪', 'info');
      return;
    }
    void w
      .mgLoad()
      .then(() => {
        w.MG?.mountDrawer?.({
          context: 'compose',
          slim: blocksCtrl.hasUnsavedDraft(),
          onAdopt: async (a: { id: string }) => {
            const targetPath = detail?.final_article || `${currentSlug}.compose/draft.md`;
            const res = await api.insertMedia(a.id, targetPath);
            blocksCtrl.insertIllustration(res.rel);
          },
        });
      })
      .catch((err: unknown) => {
        showToast(`生成面板加载失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      });
  };

  sourcesCtrl = createSourcesController(leftEl, {
    api,
    getDetail: () => detail,
    getSlug: () => currentSlug,
    getEpoch: () => sessionEpoch,
    isDisposed: () => disposed,
    getDiscoverList: () => discoverList,
    getMetaMap: () => metaMap,
    getKnownSections: () => knownSections,
    getPathByName: () => pathByName,
    onReload: (s) => reloadSession(s),
  });

  blocksCtrl = createBlocksController(blocksEl, subbarEl, blocksEmptyEl, {
    api,
    getDetail: () => detail,
    getSlug: () => currentSlug,
    getRound: () => currentRound,
    getEpoch: () => sessionEpoch,
    isDisposed: () => disposed,
    getWork: () => workCopy,
    setWork: (w) => {
      workCopy = w;
    },
    getSelectedBlock: () => selectedBlockId,
    setSelectedBlock: (id) => {
      selectedBlockId = id;
    },
    getConflicts: () => conflicts,
    getAppliedConstraintIds: () => appliedConstraintIds,
    onReload: (s) => reloadSession(s),
  });

  rightCtrl = createRightSidebar(rightEl, {
    api,
    getDetail: () => detail,
    getSlug: () => currentSlug,
    getRound: () => currentRound,
    getEpoch: () => sessionEpoch,
    isDisposed: () => disposed,
    getSelectedBlock: () => selectedBlockId,
    setRound: (r) => {
      currentRound = r;
      workCopy = null;
      paintAll();
    },
    onReload: (s) => reloadSession(s),
    onGenerate,
    onAdopt,
    onOpenIllustration,
  });

  // 原生挂接写作期主动浮现（material_resurface，放于右栏「视觉浮现」Tab 专用宿主页，无 MutationObserver）
  void import('../material_resurface')
    .then((mod) => {
      const resurfaceHost = rightCtrl.getResurfaceHost();
      if (disposed || !resurfaceHost.isConnected) return;
      resurfaceHandle = mod.mountMaterialResurface(resurfaceHost, {
        getText: () => blocksCtrl.getActiveTextarea()?.value ?? null,
        getCursorOffset: () => blocksCtrl.getActiveTextarea()?.selectionStart ?? 0,
        insertAtCursor: (token) => {
          const ta = blocksCtrl.getActiveTextarea();
          if (!ta) return false;
          const from = ta.selectionStart ?? ta.value.length;
          const to = ta.selectionEnd ?? from;
          ta.value = ta.value.slice(0, from) + token + ta.value.slice(to);
          ta.selectionStart = ta.selectionEnd = from + token.length;
          ta.dispatchEvent(new Event('input', { bubbles: true }));
          return true;
        },
        boundIds: () => (detail?.materials ?? []).map((m) => String(m?.id ?? '')).filter(Boolean),
      });
    })
    .catch(() => undefined);

  const openShortcutsModal = (): void => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="创作工坊快捷键">` +
      `<h3 class="modal-title">创作工坊快捷键</h3>` +
      `<div class="ms-cm2-kbd-grid">` +
      `<div><span>上下切换焦点块</span><kbd>J / K</kbd></div>` +
      `<div><span>保留当前焦点块</span><kbd>1</kbd></div>` +
      `<div><span>行内改写当前块</span><kbd>2 / E</kbd></div>` +
      `<div><span>丢弃当前焦点块</span><kbd>3 / D</kbd></div>` +
      `<div><span>保存行内编辑</span><kbd>⌘⏎ / Ctrl+S</kbd></div>` +
      `<div><span>按反馈再生成</span><kbd>⌘⏎</kbd></div>` +
      `<div><span>折叠左栏素材池</span><kbd>[</kbd></div>` +
      `</div>` +
      `<div class="modal-actions"><button type="button" class="btn btn-primary" data-cm2-kclose>知道了</button></div>` +
      `</div>`;
    document.body.appendChild(ov);
    const close = (): void => {
      document.removeEventListener('keydown', onEsc);
      ov.remove();
    };
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') close();
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => {
      if (e.target === ov) close();
    });
    ov.querySelector('[data-cm2-kclose]')?.addEventListener('click', close);
  };

  // ── 顶部事件绑定 ──
  const toggleLeftCol = (): void => {
    leftCollapsed = !leftCollapsed;
    if (leftCollapsed) gridEl.classList.add('is-left-collapsed');
    else gridEl.classList.remove('is-left-collapsed');
  };
  leftTogBtn.addEventListener('click', toggleLeftCol);

  sesBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    newPopEl.hidden = true;
    sesPopEl.hidden = !sesPopEl.hidden;
    if (!sesPopEl.hidden) sesFilterEl.focus();
  });
  sesFilterEl.addEventListener('input', renderSessionList);
  sessionsEl.addEventListener('click', (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-cm2-sel]');
    const slug = btn?.getAttribute('data-cm2-sel');
    if (slug) void switchSessionSafe(slug);
  });

  const openNewPop = (ev?: Event): void => {
    ev?.stopPropagation();
    sesPopEl.hidden = true;
    newPopEl.hidden = !newPopEl.hidden;
    if (!newPopEl.hidden) {
      slugEditedManually = false;
      newTitleInput.focus();
    }
  };
  newOpenBtn.addEventListener('click', openNewPop);
  emptyNewBtn.addEventListener('click', openNewPop);
  newCancelBtn.addEventListener('click', () => {
    newPopEl.hidden = true;
  });
  newTitleInput.addEventListener('input', () => {
    if (!slugEditedManually) {
      newSlugInput.value = newTitleInput.value.trim() ? slugifyTitle(newTitleInput.value) : '';
    }
  });
  newSlugInput.addEventListener('input', () => {
    slugEditedManually = newSlugInput.value.trim().length > 0;
  });

  const createSession = async (): Promise<void> => {
    const title = newTitleInput.value.trim();
    const slug = (newSlugInput.value.trim() || (title ? slugifyTitle(title) : '')).trim();
    if (!slug) {
      showToast('请输入标题或英文短名 slug', 'err');
      return;
    }
    newBtn.disabled = true;
    try {
      await api.createSession(slug, title || slug);
      newSlugInput.value = '';
      newTitleInput.value = '';
      slugEditedManually = false;
      newPopEl.hidden = true;
      showToast(`会话已建：${slug}`, 'ok');
      window.location.hash = `#compose?s=${encodeURIComponent(slug)}`;
      await refresh({ slug, force: true });
    } catch (err) {
      showToast(`建会话失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      newBtn.disabled = false;
    }
  };

  newBtn.addEventListener('click', () => void createSession());
  newTitleInput.addEventListener('keydown', (e) => {
    if (!e.isComposing && e.key === 'Enter') {
      e.preventDefault();
      void createSession();
    }
  });
  newSlugInput.addEventListener('keydown', (e) => {
    if (!e.isComposing && e.key === 'Enter') {
      e.preventDefault();
      void createSession();
    }
  });

  const openSmart = (): void => {
    void import('./smart_modal').then((mod) => {
      mod.openSmartComposeWizard({
        api,
        onCreated: (slug) => {
          window.location.hash = `#compose?s=${encodeURIComponent(slug)}`;
          void refresh({ slug, force: true });
        },
      });
    });
  };
  smartBtn.addEventListener('click', openSmart);
  emptySmartBtn.addEventListener('click', openSmart);
  kbdBtn.addEventListener('click', openShortcutsModal);

  const onDocClick = (ev: MouseEvent): void => {
    const t = ev.target as HTMLElement | null;
    if (!t) return;
    if (!sesPopEl.hidden && !t.closest('[data-cm2-ses-pop]') && !t.closest('[data-cm2-ses-btn]')) {
      sesPopEl.hidden = true;
    }
    if (
      !newPopEl.hidden &&
      !t.closest('[data-cm2-new-pop]') &&
      !t.closest('[data-cm2-new-open]') &&
      !t.closest('[data-cm2-empty-new]')
    ) {
      newPopEl.hidden = true;
    }
    if (!t.closest('[data-cm2-more]') && !t.closest('.ms-cm2-more-menu')) {
      blocksCtrl.closeMenus();
    }
  };
  document.addEventListener('click', onDocClick);

  // 键盘分诊流 + ⌘⏎ 再生成
  const onKeyDown = (e: KeyboardEvent): void => {
    if (e.isComposing || e.defaultPrevented || section.hidden) return;
    if (e.key === 'Escape') {
      sesPopEl.hidden = true;
      newPopEl.hidden = true;
      blocksCtrl.closeMenus();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      if (document.getElementById('ms-cm2-sc-overlay')) return;
      if (blocksCtrl.getActiveTextarea()) return;
      const genBtn = rightEl.querySelector<HTMLButtonElement>('[data-r-gen]');
      if (genBtn && !genBtn.disabled) {
        e.preventDefault();
        void onGenerate(genBtn);
      }
      return;
    }
    const t = e.target as HTMLElement | null;
    const tag = (t?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t?.isContentEditable) return;
    if (document.querySelector('.modal-overlay')) return;
    if (e.key === '[') {
      e.preventDefault();
      toggleLeftCol();
      return;
    }
    if (e.key === '?') {
      e.preventDefault();
      openShortcutsModal();
      return;
    }
    if (blocksCtrl.handleNavKey(e.key)) {
      e.preventDefault();
    }
  };
  document.addEventListener('keydown', onKeyDown);

  // Q4 退出防丢守卫
  const onBeforeUnload = (e: BeforeUnloadEvent): void => {
    if (hasUnsavedChanges()) {
      e.preventDefault();
      e.returnValue = '';
    }
  };
  if (typeof window.addEventListener === 'function') {
    window.addEventListener('beforeunload', onBeforeUnload);
  }

  // SSE + 刷新事件联动（300ms 防抖，隐藏态/行内编辑中仅标脏）
  const scheduleSync = (): void => {
    if (disposed) return;
    if (section.hidden || blocksCtrl.getActiveTextarea()) {
      dirty = true;
      return;
    }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      if (!disposed && !section.hidden && !blocksCtrl.getActiveTextarea()) {
        void refresh({ slug: currentSlug, force: true });
      }
    }, 300);
  };
  const onExternalChanged = (): void => scheduleSync();
  const onHashChange = (): void => {
    if (/[?&]legacy_compose=(1|true)\b/i.test(window.location.hash)) {
      handle.destroy();
      return;
    }
    if (section.hidden) return;
    const parsed = parseComposeHash(window.location.hash);
    const activeOrPending = pendingSlug || currentSlug;
    if (dirty || (parsed.slug && parsed.slug !== activeOrPending) || (parsed.round && parsed.round !== currentRound)) {
      void refresh({ slug: parsed.slug || activeOrPending, round: parsed.round || undefined });
    }
  };
  window.addEventListener('ms:compose-changed', onExternalChanged);
  window.addEventListener('hashchange', onHashChange);
  const offJobSse = sse.on('job.done', (data) => {
    const nested = data?.job && typeof data.job === 'object' ? (data.job as { kind?: string }) : null;
    const kind = String((data as { kind?: string } | null)?.kind ?? nested?.kind ?? '');
    if (kind === 'compose_generate') scheduleSync();
  });

  const handle: ComposeViewHandle = {
    refresh,
    destroy(): void {
      disposed = true;
      sessionEpoch += 1;
      if (sseTimer) clearTimeout(sseTimer);
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('ms:compose-changed', onExternalChanged);
      window.removeEventListener('hashchange', onHashChange);
      offJobSse();
      resurfaceHandle?.destroy();
      resurfaceHandle = null;
      sourcesCtrl.destroy();
      rightCtrl.destroy();
      root.remove();
      Array.from(section.children).forEach((c) => c.classList.remove('ms-cm2-legacy-hidden'));
      if (activeHandle === handle) activeHandle = null;
    },
  };

  activeHandle = handle;
  const initial = parseComposeHash(window.location.hash);
  void refresh({ slug: initial.slug || undefined, round: initial.round || undefined });
  return handle;
}
