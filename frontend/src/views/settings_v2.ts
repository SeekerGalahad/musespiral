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
import { btn, closeActiveModal, el, msgOf, openModal } from './settings_v2_dom';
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

  const legacyNodes: HTMLElement[] = [];
  const hideLegacy = (sel: string): HTMLElement | null => {
    const node = sceneHost && typeof sceneHost.querySelector === 'function'
      ? sceneHost.querySelector<HTMLElement>(sel)
      : null;
    if (node) {
      node.classList.add('ms-set2-hidden');
      legacyNodes.push(node);
    }
    return node;
  };
  hideLegacy('.amb-settings');
  hideLegacy('.view-head');
  const grid = hideLegacy('.set-grid');

  const root = el('div', 'ms-set2');
  root.setAttribute('data-ms-set2', '1');

  const head = el('header', 'ms-set2-head');
  const headLeft = el('div', 'ms-set2-head-left');
  headLeft.append(
    el('h1', 'ms-set2-title', '设置'),
    el('p', 'ms-set2-sub', 'AI 路由、文风资产、知识库与灾备控制台'),
  );
  const verifyBtn = btn('btn ms-set2-verify-btn', '验证状态');
  verifyBtn.setAttribute('title', '重新探测凭证、AI、图床与磁盘状态');
  head.append(headLeft, verifyBtn);

  const body = el('div', 'ms-set2-body');
  const nav = el('nav', 'ms-set2-nav');
  nav.setAttribute('role', 'tablist');
  const panel = el('div', 'ms-set2-panel');
  const canvas = el('div', 'ms-set2-canvas');
  canvas.append(panel);
  body.append(nav, canvas);
  root.append(head, body);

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

  verifyBtn.addEventListener('click', () => {
    verifyBtn.disabled = true;
    void getJSON<{
      credentials?: { error?: string; configured?: boolean; accounts?: number };
      ai?: { configured?: boolean; model?: string };
      imagehost?: { default?: string };
      disk_free_gb?: number;
    }>('/api/health')
      .then(async (h) => {
        if (closed) return;
        const c = h.credentials ?? {};
        const a = h.ai ?? {};
        const im = h.imagehost ?? {};
        const credTxt = c.error ? '不可读' : c.configured ? `${c.accounts ?? 0} 账号` : '未配置';
        const aiTxt = a.configured ? (a.model || '已配置') : '未配置';
        const diskTxt = h.disk_free_gb ?? '—';
        await show(active);
        if (closed) return;
        showToast(`验证完成：凭证 ${credTxt} · AI ${aiTxt} · 图床 ${im.default || 'local'} · 磁盘 ${diskTxt} GB`, 'ok');
      })
      .catch((err) => {
        if (closed) return;
        showToast(`验证失败：${msgOf(err)}`, 'err');
      })
      .finally(() => {
        if (!closed) verifyBtn.disabled = false;
      });
  });

  // ── 系统健康 / Doctor 折叠面板（ENG-04：展开即检，可点「重新检查」）──
  interface DoctorHealth {
    version?: string;
    jobs_backend?: string;
    dependencies?: Record<string, boolean>;
    credentials?: { configured?: boolean; accounts?: number; error?: string };
    ai?: { configured?: boolean; model?: string; error?: string };
    imagehost?: { default?: string; hosts?: string[]; error?: string };
    cookies?: Record<string, boolean>;
    disk_free_gb?: number;
    jobs?: { queued?: number; running?: number };
  }
  const DOCTOR_DEPS: ReadonlyArray<readonly [string, string]> = [
    ['ffmpeg', 'FFmpeg'], ['playwright', 'Playwright'], ['edge_tts', 'edge_tts'], ['pillow', 'Pillow'],
  ];
  const DOCTOR_COOKIES: ReadonlyArray<readonly [string, string]> = [
    ['channels', '视频号'], ['douyin', '抖音'], ['xhs', '小红书'], ['kuaishou', '快手'],
  ];
  const fetchDoctorHealth = deps.fetchDoctorHealth
    ?? (() => getJSON<Record<string, unknown>>('/api/health?doctor=1'));

  const doctor = el('details', 'ms-set2-doctor');
  doctor.setAttribute('data-ms-set2-doctor', '1');
  const doctorSummary = el('summary', 'ms-set2-doctor-summary');
  doctorSummary.append(
    el('span', 'ms-set2-doctor-title', '系统健康 / Doctor'),
    el('span', 'ms-set2-doctor-hint', 'jobs_backend · 依赖灯 · 状态灯'),
  );
  const doctorBody = el('div', 'ms-set2-doctor-body');
  const doctorRow = el('div', 'ms-set2-row');
  const doctorCheck = btn('btn ms-set2-doctor-check', '重新检查');
  const doctorStatus = el('span', 'ms-set2-note ms-set2-doctor-status', '展开后自动检查，也可点「重新检查」');
  doctorRow.append(doctorCheck, doctorStatus);
  const doctorTable = el('div', 'ms-set2-doctor-table');
  doctorBody.append(doctorRow, doctorTable);
  doctor.append(doctorSummary, doctorBody);
  canvas.insertBefore(doctor, panel);

  let doctorLoaded = false;
  const doctorDot = (state: 'ok' | 'miss' | 'warn' | 'err'): HTMLElement => {
    const cls = state === 'ok' ? 'ok' : state === 'err' ? 'down' : 'unknown';
    return el('span', `health-dot ${cls}`);
  };
  const renderDoctor = (h: DoctorHealth): void => {
    const table = el('table', 'ms-set2-table');
    const trh = el('tr');
    for (const title of ['检查项', '状态', '说明']) trh.append(el('th', 'nowrap', title));
    table.append(trh);
    const addRow = (label: string, state: 'ok' | 'miss' | 'warn' | 'err', detail: string): void => {
      const tr = el('tr');
      const stateCell = el('td', 'nowrap');
      const wrap = el('span', 'ms-set2-status');
      wrap.append(doctorDot(state), el('span', 'nowrap', state));
      stateCell.append(wrap);
      tr.append(el('td', 'nowrap', label), stateCell, el('td', 'nowrap ms-set2-url', detail));
      table.append(tr);
    };
    addRow('版本', 'ok', String(h.version ?? '—'));
    addRow('jobs_backend', 'ok', String(h.jobs_backend ?? 'sqlite'));
    const depsMap = h.dependencies ?? {};
    for (const [id, label] of DOCTOR_DEPS) {
      const ok = depsMap[id] === true;
      addRow(`依赖 · ${label}`, ok ? 'ok' : 'miss', ok ? '已就绪' : '未安装');
    }
    const c = h.credentials ?? {};
    addRow('凭证', c.error ? 'err' : c.configured ? 'ok' : 'miss',
      c.error ? '不可读' : c.configured ? `${Number(c.accounts ?? 0)} 个账号` : '未配置');
    const a = h.ai ?? {};
    addRow('AI 配置', a.error ? 'err' : a.configured ? 'ok' : 'miss',
      a.error ? '不可读' : a.configured ? String(a.model ?? '已配置') : '未配置');
    const ih = h.imagehost ?? {};
    addRow('图床', ih.error ? 'err' : 'ok', ih.error ? '不可读' : String(ih.default ?? 'local'));
    const ck = h.cookies ?? {};
    for (const [id, label] of DOCTOR_COOKIES) {
      const on = ck[id] === true;
      addRow(`登录态 · ${label}`, on ? 'ok' : 'miss', on ? '已登录' : '未登录');
    }
    const free = Number(h.disk_free_gb ?? NaN);
    addRow('磁盘', Number.isFinite(free) ? (free < 5 ? 'warn' : 'ok') : 'warn',
      Number.isFinite(free) ? `${free} GB` : '未知');
    const jobs = h.jobs ?? {};
    addRow('任务队列', 'ok', `queued ${Number(jobs.queued ?? 0)} / running ${Number(jobs.running ?? 0)}`);
    doctorTable.replaceChildren(table);
  };
  const loadDoctor = (): void => {
    doctorCheck.disabled = true;
    doctorStatus.textContent = '检查中…';
    void fetchDoctorHealth()
      .then((raw) => {
        if (closed) return;
        const h = raw as DoctorHealth;
        doctorLoaded = true;
        renderDoctor(h);
        doctorStatus.textContent =
          `HTTP 200 · 检查完成 · jobs_backend: ${String(h.jobs_backend ?? 'sqlite')}`;
      })
      .catch((err: unknown) => {
        if (closed) return;
        doctorStatus.textContent = `检查失败：${msgOf(err)}`;
        showToast(`系统健康检查失败：${msgOf(err)}`, 'err');
      })
      .finally(() => {
        if (!closed) doctorCheck.disabled = false;
      });
  };
  doctorCheck.addEventListener('click', () => { loadDoctor(); });
  doctor.addEventListener('toggle', () => {
    if (doctor.open && !doctorLoaded) loadDoctor();
  });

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
      closeActiveModal(panel);
      panelHandle?.destroy();
      panelHandle = null;
      root.remove();
      for (const node of legacyNodes) node.classList.remove('ms-set2-hidden');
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

/** 卸载当前挂载的设置控制台 2.0，恢复经典 .set-grid 可见（用于 ?legacy_settings=1 运行时切回）。 */
export function unmountSettingsV2(): void {
  liveHandle?.destroy();
  liveHandle = null;
  liveHost = null;
}
