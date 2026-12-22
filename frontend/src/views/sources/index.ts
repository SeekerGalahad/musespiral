/**
 * `#sources` 源中枢现代 TS 主视图（Strangler Fig 迁移 + v1.5 Schema 驱动插件化）：
 * - 非破坏式接管 `#view-sources`（旧壳子节点加 `.ms-src2-legacy-hidden` 隐藏，`?legacy_sources=1` 或 `destroy()` 原样恢复）
 * - 独立懒 chunk（经 `d1_panels.ts` 按需加载，不进首屏 `app.js`）
 * - 使用 `/api/materials/facets` + `/api/sources/schema` 驱动源卡片能力徽标与动态连接器目录
 * - 支持 `#sources?add=<type_id>&preset=<preset_id>` 深链自动打开对应连接器添加弹窗
 */

import { isAbortError } from '../../core/api';
import { askDialogPrompt } from '../../core/dialogs';
import { escHtml, showToast } from '../../core/dom';
import { on as sseOn, type SseHandler } from '../../core/sse';
import { createSourcesApiClient, type SourceItem, type SourcesApiClient } from './api';
import { createSourceModals, type SourceModalsHandle } from './modals';
import { DEFAULT_BUILTIN_SCHEMAS, renderCapabilityBadges, resolveConnectorSpec } from './schema_form';
import { createUnifiedSearch, openReaderWeb, type UnifiedSearchController, type UnifiedSearchResult } from './search';
import {
  isSourcesRefreshJob,
  parseSourcesHash,
  SourcesStore,
  SRC_TYPES,
  srcGives,
  srcInScope,
  srcStatusText,
  type SourceAddType,
  type SourceScope,
} from './store';
import './sources.css';

export type SourcesSseSubscribe = <T = Record<string, unknown>>(
  eventType: string,
  handler: SseHandler<T>,
) => () => void;

export interface SourcesViewDeps {
  api?: SourcesApiClient;
  sseOn?: SourcesSseSubscribe;
  sseDebounceMs?: number;
}

export interface SourcesViewHandle {
  readonly root: HTMLElement;
  readonly store: SourcesStore;
  refresh(opts?: { invalidate?: boolean }): Promise<void>;
  destroy(): void;
}

let activeHandle: SourcesViewHandle | null = null;
let activeHost: HTMLElement | null = null;
let activePendingRefresh = false;

const HTTP_URL_RE = /^https?:\/\//i;

function isHostVisible(host: HTMLElement): boolean {
  if (!host.isConnected) return false;
  if (host.hidden) return false;
  if (host.style.display === 'none') return false;
  return true;
}

function syncSourcesNavBadge(downCount: number): void {
  if (typeof document === 'undefined') return;
  const el = document.getElementById('nav-badge-sources');
  if (!el) return;
  el.hidden = !(downCount > 0);
  el.textContent = downCount > 0 ? String(downCount) : '';
}

export function unmountSourcesView(): void {
  if (activeHandle) {
    activeHandle.destroy();
    activeHandle = null;
    activeHost = null;
  }
}

export function mountSourcesView(
  hostArg?: HTMLElement | null,
  deps: SourcesViewDeps = {},
): SourcesViewHandle | null {
  if (typeof document === 'undefined') return null;
  const host = hostArg ?? document.getElementById('view-sources');
  if (!host) return null;

  if (activeHandle && activeHost === host && activeHandle.root.isConnected) {
    const needInvalidate = activePendingRefresh;
    activePendingRefresh = false;
    void activeHandle.refresh(needInvalidate ? { invalidate: true } : undefined);
    return activeHandle;
  }
  if (activeHandle) {
    activeHandle.destroy();
    activeHandle = null;
    activeHost = null;
  }

  // 非破坏式隐藏旧壳子节点（destroy() 时原样恢复）
  const hiddenLegacyNodes: HTMLElement[] = [];
  Array.from(host.children).forEach((child) => {
    const el = child as HTMLElement;
    if (el.getAttribute('data-ms-src2-root') === '1') return;
    if (!el.classList.contains('ms-src2-legacy-hidden')) {
      el.classList.add('ms-src2-legacy-hidden');
      hiddenLegacyNodes.push(el);
    }
  });

  const api = deps.api ?? createSourcesApiClient();
  const subscribeSse: SourcesSseSubscribe = deps.sseOn ?? sseOn;
  const sseDebounceMs = Math.max(0, deps.sseDebounceMs ?? 300);
  const store = new SourcesStore();

  const root = document.createElement('div');
  root.className = 'ms-src2';
  root.setAttribute('data-ms-src2-root', '1');
  root.innerHTML =
    `<header class="ms-src2-head">` +
    `<div class="ms-src2-head-l"><h1 class="ms-src2-h1">源中枢</h1><span class="ms-src2-sub">每个接上的源都会把内容送进素材库</span></div>` +
    `<div class="ms-src2-acts">` +
    `<button type="button" class="btn btn-ghost" data-s2-top="verify-all">验证全部</button>` +
    `<button type="button" class="btn" data-s2-top="add">+ 添加源</button>` +
    `<button type="button" class="btn btn-primary" data-s2-top="ingest-all">刷新全部</button>` +
    `</div>` +
    `</header>` +
    `<div class="ms-src2-body"><div class="ms-src2-inner">` +
    `<div class="ms-src2-stats" data-s2-stats></div>` +
    `<section class="ms-src2-banner" data-s2-guide hidden>` +
    `<div class="ms-src2-chain"><a class="ms-src2-node is-here" href="#sources">① 接源</a><span>→</span><a class="ms-src2-node" href="#material">② 攒素材</a><span>→</span><a class="ms-src2-node" href="#compose">③ 写成稿</a></div>` +
    `<p class="ms-src2-hint">三步走：接上源 → 素材库攒素材 → 创作工坊写成稿。第一篇成稿出现前，这里会一直亮着。</p>` +
    `</section>` +
    `<section class="ms-src2-banner" data-s2-pipeline>` +
    `<div class="ms-src2-chain"><span class="ms-src2-node is-here">源中枢 · 输入</span><span>→</span><a class="ms-src2-node" href="#material">素材库 · 汇集</a><span>→</span><a class="ms-src2-node" href="#compose">创作工坊 · 处理</a><span>→</span><a class="ms-src2-node" href="#publish">发布中心 · 输出</a></div>` +
    `<button type="button" class="btn btn-ghost" data-s2-top="fold-pl">精简</button>` +
    `</section>` +
    `<section aria-label="统一搜索">` +
    `<div class="ms-src2-search-box">` +
    `<input id="src2-q" class="ms-src2-search-in" type="search" placeholder="搜书名、作者，或粘贴网址直接阅读（按 / 聚焦）" data-s2-q autocomplete="off">` +
    `<div class="ms-src2-acts">` +
    `<button type="button" class="chip is-active" data-s2-smode="parallel">并行 · 快</button>` +
    `<button type="button" class="chip" data-s2-smode="serial">串行 · 观察</button>` +
    `<button type="button" class="btn btn-primary" data-s2-top="search-go">搜索</button>` +
    `<button type="button" class="btn btn-ghost" data-s2-top="search-clear" hidden>✕</button>` +
    `</div>` +
    `</div>` +
    `<div class="ms-src2-eng" data-s2-eng></div>` +
    `</section>` +
    `<div data-s2-overview>` +
    `<section>` +
    `<div class="ms-src2-sec-h"><h2>我的源 <span class="ms-src2-hint" data-s2-mine-sub></span></h2><div class="ms-src2-acts" data-s2-filters></div></div>` +
    `<div data-s2-mine></div>` +
    `</section>` +
    `<section style="margin-top:16px">` +
    `<div class="ms-src2-sec-h"><h2>还能接什么</h2><span class="ms-src2-hint">每种连接器只需要你告诉它一件事：去哪里取。</span></div>` +
    `<div class="ms-src2-cat-grid" data-s2-cat></div>` +
    `</section>` +
    `</div>` +
    `<section data-s2-results hidden aria-live="polite"></section>` +
    `</div></div>`;

  host.appendChild(root);

  const statsEl = root.querySelector<HTMLElement>('[data-s2-stats]')!;
  const guideEl = root.querySelector<HTMLElement>('[data-s2-guide]')!;
  const foldPlBtn = root.querySelector<HTMLButtonElement>('[data-s2-top="fold-pl"]')!;
  const qInput = root.querySelector<HTMLInputElement>('[data-s2-q]')!;
  const qClearBtn = root.querySelector<HTMLButtonElement>('[data-s2-top="search-clear"]')!;
  const engEl = root.querySelector<HTMLElement>('[data-s2-eng]')!;
  const overviewEl = root.querySelector<HTMLElement>('[data-s2-overview]')!;
  const mineSubEl = root.querySelector<HTMLElement>('[data-s2-mine-sub]')!;
  const filtersEl = root.querySelector<HTMLElement>('[data-s2-filters]')!;
  const mineEl = root.querySelector<HTMLElement>('[data-s2-mine]')!;
  const catEl = root.querySelector<HTMLElement>('[data-s2-cat]')!;
  const resultsEl = root.querySelector<HTMLElement>('[data-s2-results]')!;

  let destroyed = false;
  let searchDeb: ReturnType<typeof setTimeout> | null = null;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;
  let lastSearchRes: UnifiedSearchResult | null = null;

  const loadAll = async (force = false): Promise<void> => {
    if (!force && store.isFresh()) return;
    store.patch({ loading: store.getSnapshot().sources.length === 0, error: '' });
    try {
      const schemaPromise = typeof api.getSchema === 'function'
        ? api.getSchema({ abortKey: 'src2:schema' }).catch(() => null)
        : Promise.resolve(null);
      const [srcRes, schemaRes, facets, artRes, engRes] = await Promise.all([
        api.listSources({ abortKey: 'src2:list' }),
        schemaPromise,
        api.getFacetsSummary({ abortKey: 'src2:facets' }).catch(() => store.getSnapshot().facets),
        api.getArticlesCount({ abortKey: 'src2:arts' }),
        api.getEngineStatus({ abortKey: 'src2:eng' }).catch(() => ({ ok: false })),
      ]);
      if (destroyed) return;
      store.markFresh();
      store.patch({
        sources: srcRes.list,
        schemas: schemaRes && schemaRes.types.length ? schemaRes.types : store.getSnapshot().schemas,
        sourceCounts: srcRes.counts,
        facets,
        engine: engRes,
        articlesLoaded: artRes.loaded,
        articlesCount: artRes.count,
        loading: false,
        error: '',
      });
    } catch (err) {
      if (destroyed || isAbortError(err)) return;
      store.patch({
        loading: false,
        error: err instanceof Error ? err.message : '服务未响应',
      });
    }
  };

  const handleToggleEnabled = async (id: string, nextEnabled: boolean): Promise<void> => {
    try {
      await api.toggleEnabled(id, nextEnabled);
      showToast(nextEnabled ? '源已启用（进采集循环）' : '源已停用（素材保留）', 'ok');
      await loadAll(true);
    } catch (err) {
      showToast(`启停失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const handleVerifyOne = async (id: string): Promise<void> => {
    try {
      const res = await api.verifySource(id);
      const ok = res.health?.status === 'ok';
      showToast(`「${id}」探测：${ok ? '正常' : '异常或未配置'}`, ok ? 'ok' : 'err');
      await loadAll(true);
    } catch (err) {
      showToast(`验证失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  };

  const handleIngest = async (sourceId?: string): Promise<void> => {
    if (sourceId) store.setBusy(sourceId, true);
    try {
      const res = await api.triggerIngest(sourceId);
      showToast(res.job_id ? `采集任务已入队（${res.job_id}）` : '采集任务已提交', 'ok');
      window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'sources' } }));
      await loadAll(true);
    } catch (err) {
      showToast(`刷新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      if (sourceId) store.setBusy(sourceId, false);
    }
  };

  const modals: SourceModalsHandle = createSourceModals(root, {
    api,
    getSources: () => store.getSnapshot().sources,
    getSchemas: () => store.getSnapshot().schemas,
    onChanged: async () => {
      await loadAll(true);
      window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'sources' } }));
    },
    onToggleEnabled: handleToggleEnabled,
    onVerify: handleVerifyOne,
  });

  const renderEngineLine = (): void => {
    const snap = store.getSnapshot();
    if (lastSearchRes && (lastSearchRes.engineOff || lastSearchRes.booksFail)) {
      engEl.innerHTML =
        `<span class="ms-src2-dot is-warn"></span>` +
        `<span>${lastSearchRes.engineOff ? '上次搜索：bookengine 未启动，书籍腿不可用（素材/网页不受影响）' : `上次书籍搜索失败：${escHtml(lastSearchRes.booksFail)}`}</span>`;
      return;
    }
    const eng = snap.engine;
    if (!eng) {
      engEl.innerHTML = '<span class="ms-src2-dot"></span><span>正在检测 bookengine…</span>';
      return;
    }
    if (eng.ok) {
      engEl.innerHTML =
        `<span class="ms-src2-dot ${eng.mock ? 'is-warn' : 'is-ok'}"></span>` +
        `<span>${eng.mock ? '书籍搜索处于体验模式（Mock 书源）' : `bookengine 在线 · ${escHtml(eng.version || '引擎')} · ${(eng.sources_loaded || 0).toLocaleString('zh-CN')} 个书源可搜`}</span>`;
    } else {
      engEl.innerHTML =
        `<span class="ms-src2-dot is-warn"></span>` +
        `<span>书籍搜索暂不可用：bookengine 未启动（素材和网页搜索不受影响）。</span>`;
    }
  };

  const searchCtrl: UnifiedSearchController = createUnifiedSearch(resultsEl, api, (active, res) => {
    lastSearchRes = res;
    overviewEl.hidden = active;
    qClearBtn.hidden = !active;
    renderEngineLine();
  });

  const renderSourceCard = (s: SourceItem): string => {
    const snap = store.getSnapshot();
    const spec = resolveConnectorSpec(snap.schemas, s.type);
    const meta = SRC_TYPES[s.type] ?? { name: s.type, gets: '内容', net: false, mtype: '', hint: '' };
    const typeName = spec?.name || meta.name;
    const gets = spec?.gets || meta.gets;
    const isNet = spec ? spec.net : meta.net;
    const off = s.enabled === false;
    const h = s.health?.status || 'unknown';
    const down = !off && h === 'down';
    const busy = Boolean(snap.busyIds[s.id]);
    const count = snap.facets.bySource[s.id] ?? snap.sourceCounts[s.id] ?? 0;

    const acts = off
      ? `<button type="button" class="btn" data-s2-card-act="enable" data-sid="${escHtml(s.id)}">启用</button>`
      : `<button type="button" class="btn" data-s2-card-act="refresh" data-sid="${escHtml(s.id)}"${busy ? ' disabled' : ''}>${busy ? '处理中…' : '刷新'}</button>` +
        (s.type === 'booksource'
          ? `<button type="button" class="btn" data-s2-card-act="focus-search">去搜索</button>`
          : `<a class="btn btn-ghost" href="#material?src=${encodeURIComponent(s.id)}">看素材 →</a>`);

    return (
      `<article class="ms-src2-card${off ? ' is-off' : ''}" data-s2-card="${escHtml(s.id)}">` +
      `<div class="ms-src2-card-top">` +
      `<div>` +
      `<h3 class="ms-src2-card-name">${escHtml(s.label || s.id)}</h3>` +
      `<div class="ms-src2-card-meta">` +
      `<span class="ms-src2-dot ${off ? '' : h === 'ok' ? 'is-ok' : h === 'down' ? 'is-down' : 'is-warn'}"></span>` +
      `<span>${escHtml(srcStatusText(s))}</span>·<span>${escHtml(typeName)}</span>` +
      `<span class="badge">${isNet ? '会访问外网' : '只在本机'}</span>` +
      renderCapabilityBadges(spec?.capabilities) +
      `</div>` +
      `</div>` +
      `<button type="button" class="btn btn-ghost" data-s2-card-act="drawer" data-sid="${escHtml(s.id)}" aria-label="设置">⚙</button>` +
      `</div>` +
      `<p class="ms-src2-io">读 <b>${escHtml(srcGives(s, snap.schemas))}</b> → 得 <b>${escHtml(gets)}</b></p>` +
      (down ? `<div class="ms-src2-err">${escHtml(s.health?.last_error || '连接失败，点击设置验证原因')}</div>` : '') +
      `<div class="ms-src2-kv-row">` +
      `<span>素材 <b>${count}</b></span>` +
      `<span>上次刷新 ${escHtml(s.health?.last_refresh || s.health?.last_ok || '从未')}</span>` +
      `</div>` +
      `<div class="ms-src2-acts">${acts}</div>` +
      `</article>`
    );
  };

  const renderFromSnapshot = (): void => {
    const snap = store.getSnapshot();
    const list = snap.sources;
    const on = list.filter((s) => s.enabled !== false);
    const bad = on.filter((s) => s.health?.status === 'down').length;
    const unk = on.filter((s) => (s.health?.status || 'unknown') === 'unknown').length;

    syncSourcesNavBadge(bad);

    if (list.length > 0) {
      let sh = `<span class="ms-src2-chip">${on.length}/${list.length} 个源在用</span>`;
      if (bad > 0) {
        sh += `<button type="button" class="ms-src2-chip is-bad" data-s2-scope="attention">${bad} 个需要处理 →</button>`;
      } else if (unk > 0) {
        sh += `<span class="ms-src2-chip"><span class="ms-src2-dot is-warn"></span>${unk} 个还没验证</span>`;
      } else {
        sh += `<span class="ms-src2-chip"><span class="ms-src2-dot is-ok"></span>全部正常</span>`;
      }
      sh += `<span class="ms-src2-chip">素材库 <b>${snap.facets.total}</b> 条</span>`;
      if (snap.facets.unread > 0) {
        sh += `<a class="ms-src2-chip" href="#material?tab=unread">未读 <b>${snap.facets.unread}</b> →</a>`;
      }
      statsEl.innerHTML = sh;
    } else {
      statsEl.innerHTML = '';
    }

    guideEl.hidden = !(snap.articlesLoaded && snap.articlesCount === 0);
    foldPlBtn.textContent = snap.pipelineFolded ? '展开说明' : '精简';

    const curMode = searchCtrl.getMode();
    root.querySelectorAll<HTMLElement>('[data-s2-smode]').forEach((b) => {
      b.classList.toggle('is-active', b.getAttribute('data-s2-smode') === curMode);
    });

    renderEngineLine();

    const shown = list.filter((s) => srcInScope(s, snap.scope, snap.schemas));
    mineSubEl.textContent = list.length
      ? `${list.length} 个${snap.scope !== 'all' ? `，当前显示 ${shown.length} 个` : ''}`
      : '';

    if (list.length > 6) {
      filtersEl.innerHTML = (
        [
          ['all', '全部'],
          ['local', '只在本机'],
          ['net', '会访问外网'],
          ['attention', '需要处理'],
        ] as const
      )
        .map(
          ([k, lbl]) =>
            `<button type="button" class="chip${snap.scope === k ? ' is-active' : ''}" data-s2-scope="${k}">${lbl}</button>`,
        )
        .join('');
    } else {
      filtersEl.innerHTML = '';
    }

    if (snap.loading && list.length === 0) {
      mineEl.innerHTML = '<p class="ms-src2-hint">正在读取源清单…</p>';
    } else if (snap.error && list.length === 0) {
      mineEl.innerHTML =
        `<div class="ms-src2-err" role="alert">` +
        `源清单加载失败：${escHtml(snap.error)}。` +
        `<button type="button" class="btn" data-s2-top="retry-list" style="margin-left:8px">重试</button>` +
        `</div>`;
    } else if (list.length === 0) {
      mineEl.innerHTML =
        `<div class="ms-src2-empty">` +
        `<p><b>还没有接上任何源</b></p>` +
        `<p class="ms-src2-hint">从下方挑一种连接器，告诉它去哪里取内容，点「刷新」后素材就会进入素材库。</p>` +
        `<button type="button" class="btn btn-primary" data-s2-add-type="rss" style="margin-top:8px">+ 添加源</button>` +
        `</div>`;
    } else if (shown.length === 0) {
      mineEl.innerHTML =
        `<div class="ms-src2-empty">` +
        `<p>这个范围内没有源。</p>` +
        `<button type="button" class="btn" data-s2-scope="all">看全部源</button>` +
        `</div>`;
    } else {
      mineEl.innerHTML = `<div class="ms-src2-grid">${shown.map(renderSourceCard).join('')}</div>`;
    }

    // Dynamic catalogue ("还能接什么"): special entries (web, booksource) + addable connector schemas
    const schemas = snap.schemas.length ? snap.schemas : DEFAULT_BUILTIN_SCHEMAS;
    const findExistingForSpec = (typeId: string, aliases: readonly string[] = []): SourceItem | undefined =>
      list.find((s) => s.type === typeId || aliases.includes(s.type));

    const specialTiles = (['web', 'booksource'] as const).map((t) => {
      const meta = SRC_TYPES[t];
      const existing = list.find((s) => s.type === t);
      const act =
        t === 'web'
          ? `<button type="button" class="btn" data-s2-cat-act="web">读一篇网页</button>`
          : existing
            ? `<button type="button" class="btn" data-s2-card-act="focus-search">去搜索</button><a class="btn btn-ghost" href="#books?tab=subs">管理</a>`
            : `<a class="btn" href="#books?tab=subs">去订阅</a>`;
      return (
        `<article class="ms-src2-tile">` +
        `<div class="ms-src2-tile-top"><span>${escHtml(meta.name)}</span>${existing ? '<span class="badge pass">已接</span>' : ''}<span class="badge">${meta.net ? '外网' : '本机'}</span></div>` +
        `<p class="ms-src2-hint">${escHtml(meta.hint)}</p>` +
        `<div class="ms-src2-acts">${act}</div>` +
        `</article>`
      );
    });

    const schemaTiles = schemas
      .filter((item) => item.addable !== false)
      .map((item) => {
        const existing = findExistingForSpec(item.type_id, item.aliases);
        const act = existing
          ? `<button type="button" class="btn btn-ghost" data-s2-card-act="drawer" data-sid="${escHtml(existing.id)}">查看</button>` +
            `<button type="button" class="btn" data-s2-add-type="${escHtml(item.type_id)}">再接一个</button>`
          : `<button type="button" class="btn" data-s2-add-type="${escHtml(item.type_id)}">接上</button>`;
        return (
          `<article class="ms-src2-tile">` +
          `<div class="ms-src2-tile-top"><span>${escHtml(item.name)}</span>${existing ? '<span class="badge pass">已接</span>' : ''}<span class="badge">${item.net ? '外网' : '本机'}</span>${renderCapabilityBadges(item.capabilities)}</div>` +
          `<p class="ms-src2-hint">${escHtml(item.hint)}</p>` +
          `<div class="ms-src2-acts">${act}</div>` +
          `</article>`
        );
      });

    catEl.innerHTML = [...specialTiles, ...schemaTiles].join('');
  };

  const unsubscribe = store.subscribe(renderFromSnapshot);

  const onRootClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement | null;
    if (!target) return;

    if (searchCtrl.isActive() && resultsEl.contains(target) && searchCtrl.handleClick(target)) {
      if (!searchCtrl.isActive()) qInput.value = '';
      return;
    }

    const scopeBtn = target.closest<HTMLElement>('[data-s2-scope]');
    if (scopeBtn) {
      store.patch({ scope: scopeBtn.getAttribute('data-s2-scope') as SourceScope });
      return;
    }

    const smodeBtn = target.closest<HTMLElement>('[data-s2-smode]');
    if (smodeBtn) {
      searchCtrl.setMode(smodeBtn.getAttribute('data-s2-smode') as 'parallel' | 'serial');
      renderFromSnapshot();
      return;
    }

    const addTypeBtn = target.closest<HTMLElement>('[data-s2-add-type]');
    if (addTypeBtn) {
      modals.openAddModal(addTypeBtn.getAttribute('data-s2-add-type') as SourceAddType);
      return;
    }

    if (target.closest('[data-s2-cat-act="web"]')) {
      void askDialogPrompt({
        title: '打开网页阅读',
        placeholder: '粘贴完整文章网页地址',
        hint: '输入完整的 HTTP/HTTPS 网页地址',
        confirmText: '打开阅读',
        validate: (v) => (HTTP_URL_RE.test(v) ? null : '请输入有效的 HTTP/HTTPS 网页地址'),
      }).then((u) => {
        if (u) void openReaderWeb(u);
      });
      return;
    }

    const topAct = target.closest<HTMLElement>('[data-s2-top]')?.getAttribute('data-s2-top');
    if (topAct === 'add') {
      modals.openAddModal('rss');
      return;
    }
    if (topAct === 'retry-list') {
      void loadAll(true);
      return;
    }
    if (topAct === 'ingest-all') {
      void handleIngest('');
      return;
    }
    if (topAct === 'verify-all') {
      const list = store.getSnapshot().sources;
      void (async () => {
        let okc = 0;
        for (const s of list) {
          try {
            const res = await api.verifySource(s.id);
            if (res.health?.status === 'ok') okc += 1;
          } catch {
            // continue probing remaining sources
          }
        }
        await loadAll(true);
        showToast(`全部源探测完成：${okc}/${list.length} 正常`, 'ok');
      })();
      return;
    }
    if (topAct === 'fold-pl') {
      store.patch({ pipelineFolded: !store.getSnapshot().pipelineFolded });
      return;
    }
    if (topAct === 'search-go') {
      if (searchDeb) clearTimeout(searchDeb);
      void searchCtrl.search(qInput.value);
      return;
    }
    if (topAct === 'search-clear') {
      qInput.value = '';
      searchCtrl.clear();
      qInput.focus();
      return;
    }

    const cardActEl = target.closest<HTMLElement>('[data-s2-card-act]');
    if (cardActEl) {
      const act = cardActEl.getAttribute('data-s2-card-act');
      const sid = cardActEl.getAttribute('data-sid') || '';
      if (act === 'drawer' && sid) modals.openDrawer(sid);
      else if (act === 'enable' && sid) void handleToggleEnabled(sid, true);
      else if (act === 'refresh' && sid) void handleIngest(sid);
      else if (act === 'focus-search') qInput.focus();
      return;
    }

    const card = target.closest<HTMLElement>('[data-s2-card]');
    if (card && !target.closest('button,a')) {
      const sid = card.getAttribute('data-s2-card') || '';
      if (sid) modals.openDrawer(sid);
    }
  };

  const onQInput = (): void => {
    if (searchDeb) clearTimeout(searchDeb);
    const val = qInput.value.trim();
    if (!val) {
      searchCtrl.clear();
      return;
    }
    searchDeb = setTimeout(() => {
      void searchCtrl.search(qInput.value);
    }, 380);
  };

  const onKeydown = (ev: KeyboardEvent): void => {
    if (!isHostVisible(host) || ev.isComposing || ev.keyCode === 229) return;
    const t = ev.target as HTMLElement | null;
    const inEditable = Boolean(
      t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable),
    );
    if (ev.key === '/' && !ev.metaKey && !ev.ctrlKey && !ev.altKey && !inEditable) {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      qInput.focus();
      qInput.select();
      return;
    }
    if (ev.key === 'Escape') {
      if (modals.isAnyOpen()) {
        ev.preventDefault();
        modals.closeAll();
      } else if (searchCtrl.isActive()) {
        ev.preventDefault();
        qInput.value = '';
        searchCtrl.clear();
      }
    }
  };

  const scheduleSilentRefresh = (): void => {
    if (destroyed) return;
    if (!isHostVisible(host)) {
      activePendingRefresh = true;
      return;
    }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      sseTimer = null;
      if (destroyed || !isHostVisible(host)) return;
      void loadAll(true);
    }, sseDebounceMs);
  };

  const sseUnsubs: Array<() => void> = [
    subscribeSse('job.done', (data) => {
      if (isSourcesRefreshJob(data)) scheduleSilentRefresh();
    }),
  ];

  const applyHashIntent = (hash: string): void => {
    if (!hash.startsWith('#sources')) return;
    const parsed = parseSourcesHash(hash);
    if (parsed.scope !== 'all') store.patch({ scope: parsed.scope });
    if (parsed.q) {
      qInput.value = parsed.q;
      void searchCtrl.search(parsed.q);
    }
    if (parsed.add) {
      modals.openAddModal(parsed.add, parsed.preset);
    }
  };

  const onSourcesChanged = (): void => {
    scheduleSilentRefresh();
  };
  const onHashChange = (): void => {
    const h = window.location.hash;
    if (/[?&]legacy_sources=(1|true)\b/i.test(h)) {
      handle.destroy();
      return;
    }
    applyHashIntent(h);
  };

  root.addEventListener('click', onRootClick);
  qInput.addEventListener('input', onQInput);
  document.addEventListener('keydown', onKeydown, true);
  window.addEventListener('ms:sources-changed', onSourcesChanged);
  window.addEventListener('hashchange', onHashChange);

  const initHash = typeof window !== 'undefined' ? window.location.hash : '';
  renderFromSnapshot();
  applyHashIntent(initHash);
  void loadAll();

  const handle: SourcesViewHandle = {
    root,
    store,
    async refresh(opts) {
      await loadAll(Boolean(opts?.invalidate));
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      if (searchDeb) clearTimeout(searchDeb);
      if (sseTimer) clearTimeout(sseTimer);
      for (const unsub of sseUnsubs) unsub();
      unsubscribe();
      modals.destroy();
      searchCtrl.destroy();
      root.removeEventListener('click', onRootClick);
      qInput.removeEventListener('input', onQInput);
      document.removeEventListener('keydown', onKeydown, true);
      window.removeEventListener('ms:sources-changed', onSourcesChanged);
      window.removeEventListener('hashchange', onHashChange);
      root.remove();
      for (const el of hiddenLegacyNodes) {
        el.classList.remove('ms-src2-legacy-hidden');
      }
      if (activeHandle === handle) {
        activeHandle = null;
        activeHost = null;
        activePendingRefresh = false;
      }
    },
  };

  activeHandle = handle;
  activeHost = host;
  return handle;
}
