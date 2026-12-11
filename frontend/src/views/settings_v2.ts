/**
 * Studio 2.0 Phase 1 · `#settings` 设置控制台 2.0 外壳（Lane 2 / S3，正典 §4.2）。
 *
 * 左侧六分区导航 + 右侧宽幅单栏画布（`max-width: 860px`）。经典 `.set-grid`
 * 只加 `.ms-set2-hidden` 隐藏、不销毁——双轨回滚零风险（core.js 0 字节）。
 * 分区实现全部是独立 Vite 懒 chunk（`settings_v2_ai` / `settings_v2_sections`）。
 *
 * 接线（2026-12-11 Wave E 验收修复收口）：`main.ts` 的 settings 视图分派 +
 * `d1_panels.loadSettingsV2` 不变；「移动端传书与碎片捕获」抽屉按设计 §3.1
 * 经 `loadD1Panels().then(m => m.loadLanDropDrawer())` 按需装载（见下
 * `defaultLoadLanDrop`），挂载点在分区 3「知识库与外部桥接」。
 *
 * Wave D-1 无损承接：`#voice-distill-host` 与 `#backup-host` 以「租约」移入新分区，
 * 分区切走/控制台销毁时原样放回经典网格原位（经典入口绝不失效）。
 */
import { getJSON, postJSON } from '../core/api';
import { showToast } from '../core/dom';
import {
  defaultStorage,
  normalizeSectionId,
  once,
  readStoredSection,
  SETTINGS_SECTIONS,
  storeSection,
  type CaptureDrawerModule,
  type LegacyHostLease,
  type PanelHandle,
  type SettingsAiModule,
  type SettingsMountDeps,
  type SettingsPanelCtx,
  type SettingsPayload,
  type SettingsSectionId,
  type SettingsSectionsModule,
  type SettingsV2Handle,
  type VoiceDistillModule,
} from './settings_v2_contract';
import { btn, el, msgOf, openModal } from './settings_v2_dom';
import './settings_v2.css';

export * from './settings_v2_contract';

const defaultLoadAi = once(() => import('./settings_v2_ai'));
const defaultLoadSections = once(() => import('./settings_v2_sections'));
const defaultLoadVoice = once((): Promise<VoiceDistillModule> => import('./voice_distill_panel'));
const defaultLoadBackup = once(() => import('./backup_badge'));
// Wave E（设计 §3.1 capture_drawer 行）：桌面设置入口按需装载移动配对抽屉。
// 直接动态 import d1_panels 枢纽——与 views_registry.loadD1Panels 的 memoLoader
// 装载同一模块（ESM 模块缓存去重），且不扩大 app.js 入口 chunk 的导出面
// （静态 import 会让 Rollup 把 loadD1Panels 加进出面导出 → +8B，违反 D-1 的
// 「app.js 增量严格 0 B」）。挂点=分区 3「知识库与外部桥接」。
const defaultLoadLanDrop = once((): Promise<CaptureDrawerModule> =>
  import('./d1_panels').then((hub) => hub.loadLanDropDrawer()));

let liveHost: HTMLElement | null = null;
let liveHandle: SettingsV2Handle | null = null;

/**
 * 经典 Wave D-1 宿主租约：记下原位（父节点 + 后继兄弟），`release()` 原样放回。
 * 宿主不存在时给一个空 div（分区仍可渲染，只是没有经典内容可承接）。
 */
function makeLease(id: string): LegacyHostLease {
  const legacy = typeof document !== 'undefined' && typeof document.getElementById === 'function'
    ? document.getElementById(id)
    : null;
  if (!legacy) return { node: el('div', 'ms-set2-host'), release: () => undefined };
  const parent = legacy.parentElement;
  const next = legacy.nextSibling;
  return {
    node: legacy,
    release: () => {
      if (parent && next && next.parentElement === parent) parent.insertBefore(legacy, next);
      else if (parent) parent.append(legacy);
    },
  };
}

/** 挂载（幂等：同一宿主再次调用 = 刷新当前分区，不重复建根）。 */
export function mountSettingsV2(
  host?: HTMLElement | null,
  deps: SettingsMountDeps = {},
): SettingsV2Handle {
  const sceneHost = host
    ?? (typeof document !== 'undefined' ? document.getElementById('view-settings') : null);
  if (liveHost && liveHandle && liveHost === sceneHost && liveHandle.root.isConnected) {
    void liveHandle.refresh();
    return liveHandle;
  }

  const storage = deps.storage !== undefined ? deps.storage : defaultStorage();
  const loadAi = deps.loadAi ?? defaultLoadAi;
  const loadSections = deps.loadSections ?? defaultLoadSections;
  const loadVoice = deps.loadVoice ?? defaultLoadVoice;
  const loadBackup = deps.loadBackup ?? defaultLoadBackup;
  const loadLanDrop = deps.loadLanDrop ?? defaultLoadLanDrop;

  const grid = sceneHost && typeof sceneHost.querySelector === 'function'
    ? sceneHost.querySelector<HTMLElement>('.set-grid')
    : null;
  grid?.classList.add('ms-set2-hidden');

  const root = el('div', 'ms-set2');
  root.setAttribute('data-ms-set2', '1');
  const nav = el('nav', 'ms-set2-nav');
  nav.setAttribute('role', 'tablist');
  const panel = el('div', 'ms-set2-panel');
  const canvas = el('div', 'ms-set2-canvas');
  canvas.append(panel);
  root.append(nav, canvas);

  const target = sceneHost ?? el('div', 'ms-set2-detached');
  const anchor = grid?.parentElement ?? target;
  if (grid && anchor) anchor.insertBefore(root, grid);
  else target.append(root);

  let active: SettingsSectionId = 'ai';
  let panelHandle: PanelHandle | null = null;
  let closed = false;
  const buttons = new Map<SettingsSectionId, HTMLButtonElement>();

  const ctx: SettingsPanelCtx = {
    getSettings: () => getJSON<SettingsPayload>('/api/settings'),
    postSettingsAi: (body) =>
      postJSON<Record<string, unknown>>('/api/settings/ai', { confirm: true, ...body }),
    api: {
      getJSON: <T>(path: string) => getJSON<T>(path),
      postJSON: <T>(path: string, body?: unknown) => postJSON<T>(path, body),
    },
    toast: (message, kind) => showToast(message, kind),
    openModal: (opts) => openModal(panel, opts),
    adoptLegacy: makeLease,
    loaders: { voiceDistill: loadVoice, backupBadge: loadBackup, lanDropDrawer: loadLanDrop },
  };

  async function show(id: SettingsSectionId): Promise<void> {
    const nextId = normalizeSectionId(id);
    active = nextId;
    for (const [sid, button] of buttons) {
      button.setAttribute('aria-selected', sid === nextId ? 'true' : 'false');
    }
    storeSection(nextId, storage);
    panelHandle?.destroy();
    panelHandle = null;
    panel.replaceChildren(el('p', 'ms-set2-loading', '正在装载…'));
    try {
      if (nextId === 'ai') {
        const mod: SettingsAiModule = await loadAi();
        if (closed || active !== nextId) return;
        panel.replaceChildren();
        panelHandle = mod.mountSettingsAiSection(panel, ctx);
      } else {
        const mod: SettingsSectionsModule = await loadSections();
        if (closed || active !== nextId) return;
        panel.replaceChildren();
        panelHandle = mod.mountSettingsSection(nextId, panel, ctx);
      }
    } catch (err) {
      if (closed || active !== nextId) return;
      panel.replaceChildren(el('p', 'ms-set2-error', `分区装载失败：${msgOf(err)}`));
    }
  }

  for (const meta of SETTINGS_SECTIONS) {
    const button = btn('ms-set2-navbtn', meta.label);
    button.setAttribute('role', 'tab');
    button.setAttribute('data-ms-set2-nav', meta.id);
    button.setAttribute('aria-selected', 'false');
    button.append(el('span', 'ms-set2-nav-hint', meta.hint));
    button.addEventListener('click', () => {
      void show(meta.id);
    });
    nav.append(button);
    buttons.set(meta.id, button);
  }

  const handle: SettingsV2Handle = {
    root,
    section: () => active,
    show,
    refresh: () => show(active),
    destroy: () => {
      if (closed) return;
      closed = true;
      panelHandle?.destroy();
      panelHandle = null;
      root.remove();
      grid?.classList.remove('ms-set2-hidden');
      if (liveHandle === handle) {
        liveHandle = null;
        liveHost = null;
      }
    },
  };
  liveHost = sceneHost;
  liveHandle = handle;
  void show(readStoredSection(storage));
  return handle;
}
