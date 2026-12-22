/**
 * Studio 2.0 Phase 1 · 设置控制台 2.0 的**契约与类型面**（Lane 2 / S3，正典 §4.2）。
 *
 * 六分区表、`ms:set2:` 分区记忆、`GET /api/settings` 的 §2.3 增量读面类型、
 * 分区面板接口与懒加载器契约。零 DOM、零网络——所有模块只 import 本文件的类型
 * （`import type` 不进运行依赖，chunk 图不被拉宽）。
 */

export type SettingsSectionId =
  | 'ai' | 'style' | 'knowledge' | 'publish' | 'maintain' | 'appearance';

export interface SettingsSectionMeta {
  readonly id: SettingsSectionId;
  readonly label: string;
  readonly hint: string;
}

/** 六分区（顺序即左栏顺序；`id` 与 `ms:set2:` 存储键共用）。 */
export const SETTINGS_SECTIONS: readonly SettingsSectionMeta[] = Object.freeze([
  { id: 'ai', label: 'AI 算力与预算', hint: '四类能力 · 场景路由 · 用量' },
  { id: 'style', label: '创作风格与提示词', hint: '风格资产 · 文风蒸馏 · 覆盖' },
  { id: 'knowledge', label: '知识库与外部桥接', hint: 'KB 子源 · MCP 配置' },
  { id: 'publish', label: '发布通道与图床', hint: '凭证 · 登录态 · 图床' },
  { id: 'maintain', label: '数据维护与灾备', hint: 'Git 灾备 · 向量索引' },
  { id: 'appearance', label: '外观与快捷键', hint: '三态主题 · 键位速查' },
]);

export const SECTION_STORAGE_KEY = 'ms:set2:section';

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

/** 任意输入 → 合法分区 id（未知回落 `ai`；不抛错）。 */
export function normalizeSectionId(raw: unknown): SettingsSectionId {
  const id = String(raw ?? '');
  return SETTINGS_SECTIONS.find((s) => s.id === id)?.id ?? 'ai';
}

export function readStoredSection(storage?: StorageLike | null): SettingsSectionId {
  try {
    return normalizeSectionId(storage?.getItem(SECTION_STORAGE_KEY));
  } catch {
    return 'ai';
  }
}

export function storeSection(id: SettingsSectionId, storage?: StorageLike | null): void {
  try {
    storage?.setItem(SECTION_STORAGE_KEY, id);
  } catch {
    /* 隐私模式/配额满：仅丢记忆，不影响切换 */
  }
}

export function defaultStorage(): StorageLike | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

// ── GET /api/settings 的 §2.3 增量形状（只列消费到的字段） ──────────────

export interface AiProfileView {
  base_url?: string;
  model?: string;
  has_key?: boolean;
  configured?: boolean;
  is_local?: boolean;
}

export interface RoutingGroupView {
  id: string;
  label: string;
  desc?: string;
  tasks: string[];
  current_profile?: string | null;
  mixed?: boolean;
}

export interface SettingsPayload {
  kb?: {
    root?: string;
    root_exists?: boolean;
    origin?: string;
    sources?: Array<{ key: string; label: string; relpath: string; exists?: boolean | null }>;
  };
  ai?: {
    profiles?: {
      default?: string | null;
      routing?: Record<string, string>;
      tasks?: string[];
      profiles?: Record<string, AiProfileView>;
      routing_groups?: RoutingGroupView[];
    };
    media?: { default?: string | null; profiles?: Record<string, AiProfileView> };
    style?: { content?: string; habits_count?: number };
    prompts?: { tasks?: string[]; overrides?: Record<string, string>; slots?: string[] };
  };
  tts?: { engine?: string; voices_count?: number; local_endpoint?: string | null };
  embedding?: { host?: string; model?: string; install_hint?: string };
  mcp_snippet?: { command?: string; args_readonly?: string[]; args_candidates?: string[] };
}

// ── 分区面板契约（ai / sections 两个懒 chunk 各自实现） ─────────────────

export interface PanelHandle {
  destroy(): void;
}

/** 经典 Wave D-1 宿主的租约：`release()` 把节点原样放回经典网格原位。 */
export interface LegacyHostLease {
  readonly node: HTMLElement;
  release(): void;
}

export interface VoiceDistillModule {
  mountVoiceDistill(host: HTMLElement): { destroy(): void };
}

export interface BackupBadgeModule {
  mountBackupBadge(host: HTMLElement): { destroy(): void };
}

/** Wave E 移动配对抽屉（懒 chunk `capture_drawer` 的结构面；真实导出同形）。 */
export interface CaptureDrawerModule {
  mountCaptureDrawer(host?: HTMLElement | null): { destroy(): void };
}

export interface SettingsAiModule {
  mountSettingsAiSection(host: HTMLElement, ctx: SettingsPanelCtx): PanelHandle;
}

export interface SettingsSectionsModule {
  mountSettingsSection(id: SettingsSectionId, host: HTMLElement, ctx: SettingsPanelCtx): PanelHandle;
}

export interface ModalHandle {
  readonly root: HTMLElement;
  close(): void;
}

export interface ModalOptions {
  title: string;
  confirmLabel: string;
  build(body: HTMLElement): void | (() => void);
  onConfirm(): void | Promise<void>;
  cancelLabel?: string;
}

export interface SettingsPanelCtx {
  getSettings(): Promise<SettingsPayload>;
  postSettingsAi(body: Record<string, unknown>): Promise<Record<string, unknown>>;
  api: {
    getJSON<T = Record<string, unknown>>(path: string): Promise<T>;
    postJSON<T = Record<string, unknown>>(path: string, body?: unknown): Promise<T>;
  };
  toast(message: string, kind?: 'info' | 'ok' | 'err'): void;
  openModal(opts: ModalOptions): ModalHandle;
  adoptLegacy(id: string): LegacyHostLease;
  loaders: {
    voiceDistill(): Promise<VoiceDistillModule>;
    backupBadge(): Promise<BackupBadgeModule>;
    /** Wave E：经 d1_panels 枢纽按需装载移动配对抽屉（设计 §3.1 capture_drawer 行）。 */
    lanDropDrawer(): Promise<CaptureDrawerModule>;
  };
}

/** 单个 Tab 渲染函数的运行环境（`settings_v2_ai*` 三个模块共用）。 */
export interface TabEnv {
  readonly ctx: SettingsPanelCtx;
  payload(): SettingsPayload | null;
  refresh(): Promise<void>;
  isClosed(): boolean;
}

/** 懒加载器缓存器：成功即缓存；失败清缓存可重试（与 views_registry.memoLoader 同判例）。 */
export const once = <T>(load: () => Promise<T>): (() => Promise<T>) => {
  let cached: Promise<T> | null = null;
  return () => (cached ??= load().catch((err: unknown) => {
    cached = null;
    throw err;
  }));
};

export interface SettingsMountDeps {
  loadAi?: () => Promise<SettingsAiModule>;
  loadSections?: () => Promise<SettingsSectionsModule>;
  loadVoice?: () => Promise<VoiceDistillModule>;
  loadBackup?: () => Promise<BackupBadgeModule>;
  loadLanDrop?: () => Promise<CaptureDrawerModule>;
  /** 系统健康 / Doctor 面板数据面（默认 GET /api/health?doctor=1；测试可注入）。 */
  fetchDoctorHealth?: () => Promise<Record<string, unknown>>;
  storage?: StorageLike | null;
}

export interface SettingsV2Handle {
  readonly root: HTMLElement;
  section(): SettingsSectionId;
  show(id: SettingsSectionId): Promise<void>;
  refresh(): Promise<void>;
  destroy(): void;
}
