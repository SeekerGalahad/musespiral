/**
 * B3-S2 `#design` 多模工作台壳（正典=musespiral-WaveB3-视觉多页图卡与媒体工作台-详细设计
 * -2026-12-07 §3.5.2 / §四 B3-S2）。
 *
 * 100% Vite 懒加载块（`views_registry.loadDesignWorkbench()` 动态 import）。**零改动**
 * `views/design.js`（37,618B 冻结）与 `ui.views/design.html`：多模壳在
 * `#view-design .view-head` 之后就地插入——`single` 模式原样展示既有 `.dv-layout`
 * （单图 SVG 编辑器 100% 行为不变），其余模式只隐藏它并挂载各自面板。
 *
 * 兄弟块分工（守单文件 ≤400 行，总览 §四.2）：
 *  - `design_style_lock.ts`：`style_lock` 纯函数 + 双读面/写面 + 锚点条 DOM；
 *  - `design_cover_cropper.ts`：`crop` 面板（多比例焦点裁切，复用既有 cover-cropper）；
 *  - 本块：五模式切换条 + 面板宿主 + 面板注册表（B3-S3 / B3-S4 经此接入）。
 */
import { escHtml } from '../core/dom';
import { mountCoverCropper } from './design_cover_cropper';
import {
  bindStyleLockBar,
  currentDesignArticle,
  loadStyleLock,
  renderStyleLockBar,
  type StyleLock,
} from './design_style_lock';
import './design_workbench.css';

export * from './design_style_lock';

export type DesignMode = 'single' | 'crop' | 'deck' | 'video' | 'compare' | 'dna';

export interface DesignModeSpec {
  readonly id: DesignMode;
  readonly label: string;
}

/** 六模式切换条（顺序即界面顺序；single 恒为默认）。 */
export const DESIGN_MODES: readonly DesignModeSpec[] = Object.freeze([
  { id: 'single', label: '单图编辑' },
  { id: 'crop', label: '多比例裁切' },
  { id: 'deck', label: '多页图卡' },
  { id: 'video', label: '讲解视频' },
  { id: 'compare', label: '多图对比' },
  { id: 'dna', label: '风格基因库' },
]);

export const isDesignMode = (v: unknown): v is DesignMode =>
  DESIGN_MODES.some((m) => m.id === v);

/** 未知/空值回落 `single`（默认模式，原编辑器零回归）。 */
export const resolveDesignMode = (v: unknown): DesignMode => (isDesignMode(v) ? v : 'single');

/** 未注册面板时的如实说明（不画假数据）。 */
export const PANEL_PENDING_TEXT =
  '该工作台随后续切片接入：本模式的面板由同一 Wave 的后续切片注册（registerDesignPanel）。';

// ── 面板注册表（B3-S3 / B3-S4 经此接入，不改壳）─────────────────────────

export interface DesignPanelHandle {
  refresh?: () => Promise<void>;
  destroy?: () => void;
}

export type DesignPanelFactory = (host: HTMLElement) => DesignPanelHandle | void;

const panelFactories = new Map<DesignMode, DesignPanelFactory>();

export function registerDesignPanel(mode: DesignMode, factory: DesignPanelFactory): void {
  panelFactories.set(mode, factory);
}

/** 测试/走查用：当前已注册的模式（`crop` 恒在，壳装载时注册）。 */
export const registeredPanelModes = (): DesignMode[] => Array.from(panelFactories.keys());

const q = <T extends Element = HTMLElement>(sel: string): T | null =>
  typeof document === 'undefined' ? null : document.querySelector<T>(sel);

/**
 * 面板惰性装载（B3-S3）：`deck` / `compare` 各自是独立 Vite chunk，壳装载时只登记工厂，
 * 进该模式才 `import()`——首屏与 `design_workbench` 块都不背它们的字节。块到达前的
 * `refresh`/`destroy` 排队到真实句柄（不丢调用），装载失败如实写一行中文。
 */
function lazyPanel<T extends DesignPanelHandle>(
  host: HTMLElement,
  load: () => Promise<(h: HTMLElement) => T>,
): DesignPanelHandle {
  let real: T | null = null;
  let disposed = false;
  void load()
    .then((mount) => {
      if (!disposed) real = mount(host);
    })
    .catch((err: unknown) => {
      host.innerHTML =
        `<p class="action-hint">面板装载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
    });
  return {
    refresh: () => (real?.refresh ? real.refresh() : Promise.resolve()),
    destroy: () => {
      disposed = true;
      real?.destroy?.();
    },
  };
}

registerDesignPanel('crop', (host) => mountCoverCropper(host, { getArticle: currentDesignArticle }));

// B3-S3：小红书多页图卡网格 + CSS Grid 多图对比情绪板（各自独立懒加载 chunk）
registerDesignPanel('deck', (host) =>
  lazyPanel(host, () =>
    import('./design_deck_grid').then((m) => (h) => m.mountDeckGrid(h, {
      getArticle: currentDesignArticle,
    })),
  ));

registerDesignPanel('compare', (host) =>
  lazyPanel(host, () =>
    import('./design_compare_grid').then((m) => (h) => m.mountCompareGrid(h, {
      getArticle: currentDesignArticle,
      getTreeRef: currentDesignPreviewRef,
    })),
  ));

/**
 * 从 classic 图生抽屉实例的 `result()` 取「当前会话预览根」：素材 id 优先（12 位小写 hex，
 * 采纳后以素材为根），其次预览 id（16 位小写 hex）；形状非法 → ''（loadCompareItems 再校验，
 * 空串即不发请求）。纯函数，vitest 可锁。
 */
export function previewRefOf(result: unknown): string {
  if (!result || typeof result !== 'object') return '';
  const r = result as Record<string, unknown>;
  const mat = String(r.material_id ?? '').trim();
  if (/^[0-9a-f]{12}$/.test(mat)) return mat;
  const pid = String(r.preview_id ?? '').trim();
  if (/^[0-9a-f]{16}$/.test(pid)) return pid;
  return '';
}

/**
 * `#design` 当前会话预览根 provider（B3-S3 判例：Compare Grid 版本树缺 provider 恒空）。
 * 现役唯一可得「当前会话预览 id」的来源是 classic `imagegen.js` 的 MG 抽屉实例——
 * `#mg-drawer` 元素上的 `_i`，其 `result()` 返回当前选中节点（含 `preview_id` /
 * `material_id`）。无抽屉（未在 `#design` 生成过图）→ ''，该路如实留空不编造数据面。
 */
export function currentDesignPreviewRef(): string {
  if (typeof document === 'undefined') return '';
  const drawer = document.getElementById('mg-drawer') as
    (HTMLElement & { _i?: { result?: () => unknown } }) | null;
  try {
    return previewRefOf(drawer?._i?.result?.());
  } catch {
    return '';
  }
}

// B3-S4：讲解视频试片工作台（独立懒加载 chunk；模型/请求面在 design_video_model）
registerDesignPanel('video', (host) =>
  lazyPanel(host, () =>
    import('./design_video_panel').then((m) => (h) => m.mountVideoPanel(h, {
      getArticle: currentDesignArticle,
    })),
  ));

// 轨道 C1：跨作品风格基因库与一致性资产锁面板（独立懒加载 chunk）
registerDesignPanel('dna', (host) =>
  lazyPanel(host, () =>
    import('./design_dna_panel').then((m) => (h) => m.mountStyleDnaPanel(h, {
      getArticle: currentDesignArticle,
    })),
  ));

// ── 挂载 ──────────────────────────────────────────────────────────────

export interface DesignWorkbenchHandle {
  setMode: (mode: DesignMode) => void;
  refresh: () => Promise<void>;
  destroy: () => void;
}

const NOOP_HANDLE: DesignWorkbenchHandle = {
  setMode: () => {},
  refresh: async () => {},
  destroy: () => {},
};

let mounted: DesignWorkbenchHandle | null = null;
let mountedLegacy = false;

/**
 * 挂载 `#design` 多模壳：模式条 + 风格锚点条 + 面板宿主。
 * **严格幂等**：`ms:view-enter` 反复触发只刷新数据，不重复注入 DOM；
 * 若 `?legacy_design=1` 状态发生切换则先销毁再按目标形态重挂。
 */
export function mountDesignWorkbench(): DesignWorkbenchHandle {
  const legacy = typeof window !== 'undefined' && window.location.hash.includes('legacy_design=1');
  if (mounted) {
    if (mountedLegacy !== legacy) mounted.destroy();
    else {
      void mounted.refresh();
      return mounted;
    }
  }
  const view = q<HTMLElement>('#view-design');
  const layout = q<HTMLElement>('#view-design .dv-layout');
  if (!view || !layout) return NOOP_HANDLE;

  if (!legacy) view.setAttribute('data-dv-wb-v2', '1');

  const tabs = document.createElement('div');
  tabs.id = 'dv-mode-tabs';
  tabs.className = 'dv-wb-tabs';
  tabs.setAttribute('role', 'tablist');
  tabs.setAttribute('aria-label', '设计工作台模式');
  tabs.innerHTML = DESIGN_MODES
    .map((m) => `<button type="button" class="dv-wb-tab" role="tab" aria-selected="false" data-dv-mode="${m.id}">${escHtml(m.label)}</button>`)
    .join('');

  const lockBar = renderStyleLockBar();
  const host = document.createElement('div');
  host.id = 'dv-wb-host';
  host.className = 'dv-wb-panels';
  host.hidden = true;

  const head = q<HTMLElement>('#view-design .view-head');
  const headActions = head?.querySelector<HTMLElement>('.action-row') ?? null;
  if (!legacy && head && headActions) {
    head.insertBefore(tabs, headActions);
    head.insertAdjacentElement('afterend', lockBar);
  } else if (head) {
    head.insertAdjacentElement('afterend', tabs);
    tabs.insertAdjacentElement('afterend', lockBar);
  } else {
    view.prepend(tabs);
    tabs.insertAdjacentElement('afterend', lockBar);
  }
  lockBar.insertAdjacentElement('afterend', host);

  const styleBar = bindStyleLockBar(lockBar);
  const panelHosts = new Map<DesignMode, HTMLElement>();
  const panelHandles = new Map<DesignMode, DesignPanelHandle>();
  let active: DesignMode = 'single';

  const openPanel = (mode: DesignMode): void => {
    let ph = panelHosts.get(mode);
    if (!ph) {
      ph = document.createElement('section');
      ph.className = 'dv-wb-panel';
      ph.setAttribute('data-dv-panel', mode);
      host.appendChild(ph);
      panelHosts.set(mode, ph);
    }
    for (const [m, node] of panelHosts) node.hidden = m !== mode;
    const factory = panelFactories.get(mode);
    if (!factory) {
      ph.innerHTML = `<div class="empty dv-wb-empty"><div class="empty-title">该工作台随后续切片接入</div>`
        + `<div class="empty-text">${escHtml(PANEL_PENDING_TEXT)}</div></div>`;
      return;
    }
    if (panelHandles.has(mode)) return;
    ph.innerHTML = '';
    try {
      const h = factory(ph);
      panelHandles.set(mode, h && typeof h === 'object' ? h : {});
    } catch (err) {
      ph.innerHTML = `<p class="action-hint">面板装载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
    }
  };

  const setMode = (mode: DesignMode): void => {
    active = resolveDesignMode(mode);
    view.setAttribute('data-dv-active-mode', active);
    for (const btn of Array.from(tabs.querySelectorAll<HTMLElement>('[data-dv-mode]'))) {
      const on = btn.getAttribute('data-dv-mode') === active;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    }
    layout.hidden = active !== 'single';
    host.hidden = active === 'single';
    if (active !== 'single') openPanel(active);
  };

  tabs.addEventListener('click', (ev) => {
    const btn = (ev.target as Element | null)?.closest('[data-dv-mode]');
    if (btn) setMode(resolveDesignMode(btn.getAttribute('data-dv-mode')));
  });

  // 换文章：锚点条与本面板各自重读（面板契约只要求可选 refresh）
  const onArticleChange = (): void => {
    void styleBar.refresh();
    void panelHandles.get(active)?.refresh?.();
  };
  q<HTMLSelectElement>('#dv-art')?.addEventListener('change', onArticleChange);

  const tabFromHash = (): DesignMode | null => {
    if (typeof window === 'undefined') return null;
    const qIdx = window.location.hash.indexOf('?');
    if (qIdx < 0) return null;
    const tab = new URLSearchParams(window.location.hash.slice(qIdx + 1)).get('tab');
    return isDesignMode(tab) ? tab : null;
  };

  const handle: DesignWorkbenchHandle = {
    setMode,
    refresh: async () => {
      const hashTab = tabFromHash();
      if (hashTab && hashTab !== active) setMode(hashTab);
      await styleBar.refresh();
      if (active !== 'single') openPanel(active);
    },
    destroy: () => {
      mounted = null;
      q<HTMLSelectElement>('#dv-art')?.removeEventListener('change', onArticleChange);
      for (const h of panelHandles.values()) h?.destroy?.();
      panelHandles.clear();
      panelHosts.clear();
      styleBar.destroy();
      host.remove();
      lockBar.remove();
      tabs.remove();
      view.removeAttribute('data-dv-wb-v2');
      view.removeAttribute('data-dv-active-mode');
      layout.hidden = false;
    },
  };
  mounted = handle;
  mountedLegacy = legacy;
  setMode(tabFromHash() ?? 'single');
  void styleBar.refresh();
  return handle;
}

/** 测试用：清空单例（等价 destroy，但不碰 DOM）。 */
export const resetDesignWorkbench = (): void => {
  mounted = null;
  mountedLegacy = false;
};

export type { StyleLock };
export { loadStyleLock };
