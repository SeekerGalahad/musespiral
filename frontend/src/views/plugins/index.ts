/**
 * `#plugins`（插件中心）现代化 TypeScript 入口视图。
 *
 * Strangler Fig 接管契约：
 * - 非破坏式隐藏 `#view-plugins` 旧壳子节点（`.ms-pg2-legacy-hidden`），`destroy()` 完整还原；
 * - 完整承载三子态：`#plugins` 清单、`#plugins?d=<id>` 详情（manifest 即 UI）、
 *   `#plugins?new=1[&seed=<id>]` 新建流水线（保存前四规则静态契约校验阻止非法请求）；
 * - 支持 `?legacy_plugins=1` 同页一键回退旧壳。
 */

import './plugins.css';
import { escHtml, showToast } from '../../core/dom';
import {
  defaultPluginsApi,
  type PluginCheckResponse,
  type PluginEntry,
  type PluginManifest,
  type PluginsApiClient,
  type SkippedPlugin,
} from './api';
import {
  buildOrderedDraftNodes,
  highlightManifestJson,
  parsePluginsHash,
  PG_KINDS,
  PG_PERM,
  pluginDesc,
  pluginDescBrief,
  pluginIoRows,
  pluginIoSummary,
  pluginName,
  slugifyPipelineName,
  validatePipelineChain,
} from './store';

export interface PluginsViewController {
  refresh(force?: boolean): Promise<void>;
  destroy(): void;
}

let activeController: PluginsViewController | null = null;

export function mountPluginsView(
  api: PluginsApiClient = defaultPluginsApi,
): PluginsViewController | null {
  if (typeof document === 'undefined') return null;
  const host = document.getElementById('view-plugins');
  if (!host) return null;

  if (activeController) {
    void activeController.refresh(false);
    return activeController;
  }

  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.classList.contains('amb') || el.classList.contains('ms-pg2')) continue;
    el.classList.add('ms-pg2-legacy-hidden');
    legacyHidden.push(el);
  }

  const root = document.createElement('div');
  root.className = 'ms-pg2';
  host.appendChild(root);

  let list: PluginEntry[] = [];
  let skipped: SkippedPlugin[] = [];
  let byId: Record<string, PluginManifest> = {};
  let loadErr = '';
  let filterKind = '';
  let depChecks: Record<string, PluginCheckResponse> = {};
  let buildOrder: string[] = [];
  let loaded = false;
  let abortCtrl: AbortController | null = null;

  async function loadPlugins(force = false): Promise<void> {
    if (loaded && !force) return;
    abortCtrl?.abort();
    abortCtrl = new AbortController();
    const signal = abortCtrl.signal;
    try {
      const res = await api.list({ signal });
      if (signal.aborted) return;
      list = Array.isArray(res?.plugins) ? res.plugins : [];
      skipped = Array.isArray(res?.skipped) ? res.skipped : [];
      byId = {};
      for (const it of list) {
        if (it?.manifest?.id) byId[it.manifest.id] = it.manifest;
      }
      loadErr = '';
      loaded = true;
    } catch (err) {
      if (signal.aborted) return;
      list = [];
      skipped = [];
      byId = {};
      loadErr = err instanceof Error ? err.message : String(err);
      showToast(`加载插件清单失败：${loadErr}`, 'err');
    }
  }

  function renderListView(): void {
    const counts: Record<string, number> = { all: list.length };
    for (const it of list) {
      const k = it.manifest.kind;
      counts[k] = (counts[k] ?? 0) + 1;
    }
    const chips = (['all', 'source', 'process', 'sink'] as const)
      .map((k) => {
        const val = k === 'all' ? '' : k;
        return `<button class="chip${filterKind === val ? ' is-active' : ''}" type="button" data-pg-kind="${val}">${k === 'all' ? '全部' : PG_KINDS[k]} <span class="chip-count">${counts[k] ?? 0}</span></button>`;
      })
      .join('');

    const filtered = list.filter((it) => !filterKind || it.manifest.kind === filterKind);
    const sub = `已装 ${list.length} 个${skipped.length ? ` · 跳过 ${skipped.length} 个（未过契约门）` : ' · 全部过契约门'}`;

    const cardsHtml = filtered
      .map((it) => {
        const m = it.manifest;
        const kindLabel = PG_KINDS[m.kind] || m.kind;
        const srcBadge = it.source === 'user' ? '用户装' : '内置';
        return `<article class="ms-pg2-card" data-pg-open="${escHtml(m.id)}" tabindex="0" role="button">
          <div class="ms-pg2-card-top">
            <div>
              <span class="ms-pg2-name">${escHtml(pluginName(m))}</span>
              <span class="ms-pg2-vendor">${escHtml(m.id)} · v${escHtml(m.version || '0.0.0')} · ${srcBadge}</span>
            </div>
            <span class="badge ${m.uses_ai ? 'running' : 'pass'}">${m.uses_ai ? 'AI' : '就绪'}</span>
          </div>
          <p class="ms-pg2-desc" title="${escHtml(pluginDesc(m))}">${escHtml(pluginDescBrief(m))}</p>
          <div class="ms-pg2-foot">
            <span class="badge queued">${escHtml(kindLabel)}</span>
            <span class="ms-pg2-io">${escHtml(pluginIoSummary(m))}</span>
          </div>
        </article>`;
      })
      .join('');

    let emptyHtml = '';
    if (!list.length) {
      const msg = loadErr
        ? `插件清单加载失败：${loadErr}（服务异常或端点不可达）`
        : skipped.length
          ? `有 ${skipped.length} 个目录未过契约门：${skipped.map((s) => `${String(s.dir || '').split('/').pop() || '（目录）'}——${s.reason || ''}`).join('；')}`
          : '把插件目录放进插件区（manifest.json 六必需键齐全）后点「重扫」；详情页由 manifest 自动生成。';
      emptyHtml = `<div class="empty">
        <div class="empty-title">暂无可用插件</div>
        <div class="empty-text">${escHtml(msg)}</div>
        <div style="display:flex;gap:8px;justify-content:center;margin-top:8px">
          <button class="btn" type="button" data-pg-rescan>重扫目录</button>
          <button class="btn btn-primary" type="button" data-pg-new>新建流水线</button>
        </div>
      </div>`;
    } else if (!filtered.length) {
      emptyHtml = '<p class="action-hint">当前分类下暂无插件。</p>';
    }

    root.innerHTML = `
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">插件中心</h1>
          <p class="ms-pg2-sub">${escHtml(sub)}</p>
        </div>
        <div style="display:flex;gap:8px;align-items:center">
          <a class="btn" href="#plugin-run">流水线列表</a>
          <button class="btn" type="button" data-pg-rescan>重扫</button>
          <button class="btn btn-primary" type="button" data-pg-new>+ 新建流水线</button>
        </div>
      </div>
      <div class="chips">${chips}</div>
      ${filtered.length ? `<div class="ms-pg2-grid">${cardsHtml}</div>` : emptyHtml}
    `;
  }

  function renderDetailView(id: string): void {
    const m = byId[id];
    if (!m) {
      renderListView();
      return;
    }
    const kindLabel = PG_KINDS[m.kind] || m.kind;
    const ioRows = pluginIoRows(m);
    const ioHtml = ioRows.length
      ? ioRows
          .map(
            (r) =>
              `<tr><td><code>${escHtml(r.name)}</code></td><td><code>${escHtml(r.type)}</code></td><td>${escHtml(r.note)}</td></tr>`,
          )
          .join('')
      : '<tr><td colspan="3" class="action-hint">无端口声明</td></tr>';

    const perms = Array.isArray(m.permissions) ? m.permissions : [];
    const capsHtml = perms.length
      ? perms
          .map(
            (p) =>
              `<div class="ms-pg2-cap">${PG_PERM[p] ? '✓' : '⚠'} <code>${escHtml(p)}</code>${PG_PERM[p] ? `（${escHtml(PG_PERM[p])}）` : ''}</div>`,
          )
          .join('')
      : '<p class="action-hint">无权限声明</p>';

    const chk = depChecks[id];
    const depsList = chk?.deps ?? null;
    const reqs = Array.isArray(m.requires) ? m.requires : [];
    const depsHtml = reqs.length
      ? reqs
          .map((r) => {
            const matched = depsList?.find((x) => r === x.cmd || r.startsWith(x.cmd));
            const [cls, txt] = !depsList
              ? ['queued', '待检查']
              : matched?.found
                ? ['pass', matched.path || '已就绪']
                : ['fail', '未找到'];
            return `<div class="ms-pg2-srow"><span><code>${escHtml(r)}</code></span><span class="badge ${cls}">${escHtml(txt)}</span></div>`;
          })
          .join('')
      : '<p class="action-hint">无外部依赖声明</p>';

    root.innerHTML = `
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">${escHtml(pluginName(m))}</h1>
          <p class="ms-pg2-sub">${escHtml(m.id)} · v${escHtml(m.version || '0.0.0')} · ${escHtml(kindLabel)}${m.uses_ai ? ' · AI' : ''}</p>
        </div>
        <div style="display:flex;gap:8px">
          <button class="btn" type="button" data-pg-back>← 返回清单</button>
          <button class="btn btn-primary" type="button" data-pg-to-build="${escHtml(m.id)}">▶ 用它建流水线</button>
        </div>
      </div>

      <div class="ms-pg2-detail">
        <div style="display:flex;flex-direction:column;gap:14px">
          <div class="ms-pg2-panel">
            <p style="margin:0;font-size:14px;line-height:1.6">${escHtml(pluginDesc(m) || '（manifest 未带描述）')}</p>
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:14px">输入 / 输出契约</h3>
            <table class="ms-pg2-table">
              <thead><tr><th>名称</th><th>类型</th><th>说明</th></tr></thead>
              <tbody>${ioHtml}</tbody>
            </table>
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:14px">manifest.json</h3>
            <pre class="ms-pg2-manifest">${highlightManifestJson(JSON.stringify(m, null, 2), escHtml)}</pre>
          </div>
        </div>

        <aside style="display:flex;flex-direction:column;gap:12px">
          <div class="ms-pg2-panel">
            <div class="ms-pg2-srow"><span>版本</span><span>${escHtml(m.version || '—')}</span></div>
            <div class="ms-pg2-srow"><span>类型</span><span>${escHtml(kindLabel)}</span></div>
            <div class="ms-pg2-srow"><span>运行时</span><span>${escHtml(m.runtime?.type || '—')}</span></div>
            <div class="ms-pg2-srow"><span>入口</span><code>${escHtml(m.runtime?.entry || '—')}</code></div>
            ${m.runtime?.timeout_s ? `<div class="ms-pg2-srow"><span>超时</span><span>${escHtml(String(m.runtime.timeout_s))}s</span></div>` : ''}
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:13px">权限声明</h3>
            ${capsHtml}
          </div>
          <div class="ms-pg2-panel">
            <h3 style="margin:0;font-size:13px">依赖检查</h3>
            ${depsHtml}
            <button class="btn btn-sm" type="button" data-pg-check="${escHtml(m.id)}">重查依赖</button>
          </div>
        </aside>
      </div>
    `;
  }

  function renderBuildView(): void {
    const draftNodes = buildOrderedDraftNodes(buildOrder, byId);
    const errs = validatePipelineChain(draftNodes);
    const prevName = root.querySelector<HTMLInputElement>('[data-pg-build-name]')?.value ?? '';

    const stepsHtml = (
      [
        ['source', '1', '选输入'],
        ['process', '2', '选处理（可多选，按点击顺序串联）'],
        ['sink', '3', '选输出'],
      ] as const
    )
      .map(([kind, num, label]) => {
        const subset = list.filter((it) => it.manifest.kind === kind);
        const picks = subset.length
          ? subset
              .map((it) => {
                const m = it.manifest;
                const on = buildOrder.includes(m.id);
                return `<button class="ms-pg2-pick${on ? ' is-on' : ''}" type="button" data-pg-pick="${escHtml(m.id)}">
                  <div>
                    <div class="ms-pg2-name">${escHtml(pluginName(m))}</div>
                    <div class="ms-pg2-io">${escHtml(pluginIoSummary(m))}</div>
                  </div>
                  <span>${on ? '✓' : '+'}</span>
                </button>`;
              })
              .join('')
          : '<p class="action-hint">暂无此类插件</p>';
        return `<div class="ms-pg2-panel">
          <div style="display:flex;align-items:center;gap:8px">
            <span class="badge">${num}</span>
            <strong>${label}</strong>
            <span class="action-hint">kind=${kind}</span>
          </div>
          <div class="ms-pg2-picks">${picks}</div>
        </div>`;
      })
      .join('');

    const compatText = errs.length
      ? `契约未满足：${errs.join('；')} —— 修正后再保存（保存按钮已锁定）。`
      : '契约校验通过：各节点必需输入端口均已由更早节点的输出供给。';

    root.innerHTML = `
      <div class="ms-pg2-head">
        <div>
          <h1 class="ms-pg2-title">新建流水线</h1>
          <p class="ms-pg2-sub">按顺序挑节点：一个输入 → 若干处理 → 一个输出；保存前做静态契约校验</p>
        </div>
        <button class="btn" type="button" data-pg-back>← 返回清单</button>
      </div>
      <div class="ms-pg2-steps">${stepsHtml}</div>
      <div class="ms-pg2-compat${errs.length ? ' is-err' : ''}">${escHtml(compatText)}</div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
        <input class="input" style="flex:1;min-width:220px" placeholder="流水线名称（缺省自动生成 id）" value="${escHtml(prevName)}" data-pg-build-name />
        <button class="btn" type="button" data-pg-back>取消</button>
        <button class="btn btn-primary" type="button" data-pg-save ${errs.length ? 'disabled' : ''}>保存并打开流水线</button>
      </div>
    `;
  }

  async function renderFromHash(forceLoad = false): Promise<void> {
    await loadPlugins(forceLoad);
    const hp = parsePluginsHash(window.location.hash);
    if (hp.mode === 'build') {
      if (hp.seed && byId[hp.seed] && !buildOrder.includes(hp.seed)) {
        buildOrder = [hp.seed];
      } else if (!hp.seed && !buildOrder.length) {
        buildOrder = [];
      }
      renderBuildView();
      return;
    }
    if (hp.mode === 'detail' && hp.detailId) {
      renderDetailView(hp.detailId);
      return;
    }
    renderListView();
  }

  async function handleRescan(): Promise<void> {
    try {
      await api.refresh();
    } catch (err) {
      showToast(`重扫端点异常，改用清单直读：${err instanceof Error ? err.message : String(err)}`, 'info');
    }
    await loadPlugins(true);
    renderListView();
    showToast(
      `已重扫插件目录：已装 ${list.length} 个${skipped.length ? ` · 跳过 ${skipped.length} 个` : ''}`,
      skipped.length ? 'info' : 'ok',
    );
  }

  async function handleCheckDeps(id: string): Promise<void> {
    try {
      depChecks[id] = await api.checkDeps(id);
    } catch (err) {
      depChecks[id] = { deps: [], err: err instanceof Error ? err.message : String(err) };
      showToast(`依赖检查失败：${depChecks[id].err}`, 'info');
    }
    renderDetailView(id);
  }

  async function handleSavePipeline(): Promise<void> {
    const draftNodes = buildOrderedDraftNodes(buildOrder, byId);
    const errs = validatePipelineChain(draftNodes);
    if (errs.length) {
      showToast(`契约校验未过：${errs[0]}`, 'err');
      return;
    }
    const name = root.querySelector<HTMLInputElement>('[data-pg-build-name]')?.value.trim() ?? '';
    const pid = slugifyPipelineName(name);
    const saveBtn = root.querySelector<HTMLButtonElement>('[data-pg-save]');
    if (saveBtn) saveBtn.disabled = true;
    try {
      await api.createPipeline({
        id: pid,
        name: name || pid,
        nodes: draftNodes.map((n) => ({ id: n.id, plugin: n.id })),
      });
      showToast(`流水线已保存：${pid}`, 'ok');
      buildOrder = [];
      window.location.hash = `#plugin-pipeline?id=${encodeURIComponent(pid)}`;
    } catch (err) {
      showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  const onClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement;

    const kindBtn = target.closest<HTMLButtonElement>('[data-pg-kind]');
    if (kindBtn) {
      filterKind = kindBtn.dataset.pgKind || '';
      renderListView();
      return;
    }

    const openCard = target.closest<HTMLElement>('[data-pg-open]');
    if (openCard) {
      const id = openCard.dataset.pgOpen || '';
      if (id) window.location.hash = `#plugins?d=${encodeURIComponent(id)}`;
      return;
    }

    if (target.closest('[data-pg-rescan]')) {
      void handleRescan();
      return;
    }

    if (target.closest('[data-pg-new]')) {
      buildOrder = [];
      window.location.hash = '#plugins?new=1';
      return;
    }

    if (target.closest('[data-pg-back]')) {
      window.location.hash = '#plugins';
      return;
    }

    const chkBtn = target.closest<HTMLButtonElement>('[data-pg-check]');
    if (chkBtn) {
      const id = chkBtn.dataset.pgCheck || '';
      if (id) void handleCheckDeps(id);
      return;
    }

    const toBuildBtn = target.closest<HTMLButtonElement>('[data-pg-to-build]');
    if (toBuildBtn) {
      const id = toBuildBtn.dataset.pgToBuild || '';
      buildOrder = id ? [id] : [];
      window.location.hash = `#plugins?new=1&seed=${encodeURIComponent(id)}`;
      return;
    }

    const pickBtn = target.closest<HTMLButtonElement>('[data-pg-pick]');
    if (pickBtn) {
      const id = pickBtn.dataset.pgPick || '';
      if (!id) return;
      const idx = buildOrder.indexOf(id);
      if (idx >= 0) buildOrder.splice(idx, 1);
      else buildOrder.push(id);
      renderBuildView();
      return;
    }

    if (target.closest('[data-pg-save]')) {
      void handleSavePipeline();
    }
  };

  const onKeyDown = (ev: KeyboardEvent): void => {
    if (ev.isComposing || (ev as unknown as { keyCode?: number }).keyCode === 229) return;
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const card = (ev.target as HTMLElement)?.closest?.<HTMLElement>('[data-pg-open]');
    if (card) {
      ev.preventDefault();
      const id = card.dataset.pgOpen || '';
      if (id) window.location.hash = `#plugins?d=${encodeURIComponent(id)}`;
    }
  };

  const onHashChange = (): void => {
    if (/[?&]legacy_plugins=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    if (!host.hidden) {
      void renderFromHash(false);
    }
  };

  const onViewEnter = (ev: Event): void => {
    if (/[?&]legacy_plugins=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    const detail = (ev as CustomEvent<{ view?: string }>).detail;
    if (detail?.view === 'plugins') {
      void renderFromHash(false);
    }
  };

  const onPluginsChanged = (): void => {
    void renderFromHash(true);
  };

  root.addEventListener('click', onClick);
  root.addEventListener('keydown', onKeyDown);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:view-enter', onViewEnter);
  window.addEventListener('ms:plugins-changed', onPluginsChanged);

  const controller: PluginsViewController = {
    refresh: renderFromHash,
    destroy() {
      abortCtrl?.abort();
      root.removeEventListener('click', onClick);
      root.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:view-enter', onViewEnter);
      window.removeEventListener('ms:plugins-changed', onPluginsChanged);
      root.remove();
      for (const el of legacyHidden) {
        el.classList.remove('ms-pg2-legacy-hidden');
      }
      if (activeController === controller) {
        activeController = null;
      }
    },
  };

  activeController = controller;
  void renderFromHash(true);
  return controller;
}

export default mountPluginsView;
