/**
 * Studio 2.0 Phase 1 · 设置控制台 2.0 的**纯数据模型**（Lane 2 / S3）。
 *
 * 零 DOM、零网络：分区归属判定、档案 key 三态、预设变更预览、用量条、
 * KB 健康灯、MCP 命令串——全部可被 vitest 直接锁死（无 jsdom）。
 * 后端同语义事实源：`core/ai/routing_groups.py`（分组/预设 targets）、
 * `infra/ai/profiles._mask_profile`（key 三态口径）、`studio/health.py`。
 */
import type { AiProfileView, RoutingGroupView, SettingsPayload } from './settings_v2';

// ── 档案与 key 三态 ────────────────────────────────────────────────

export type ProfileState = 'miss' | 'free' | 'ok';

/** key 三态（与经典设置面同口径：本地端点免凭据 / 已配置 / 未配置）。 */
export function profileState(p: AiProfileView): ProfileState {
  if (p.has_key) return 'ok';
  const local = p.is_local === true || /localhost|127\.0\.0\.1/i.test(String(p.base_url ?? ''));
  return local ? 'free' : 'miss';
}

export const PROFILE_STATE_LABEL: Record<ProfileState, string> = {
  miss: '未配置',
  free: '免凭据·本地',
  ok: '已配置',
};

/** 判定明显不可达/测试占位端点（如 127.0.0.1:9 discard 端口、0.0.0.0、*.invalid 等，OPT-12）。 */
export function isPlaceholderEndpoint(baseUrl: unknown): boolean {
  const raw = String(baseUrl ?? '').trim();
  if (!raw) return false;
  return /^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):(?:0|1|7|9)(?:\/|$)/i.test(raw)
    || /^https?:\/\/(?:0\.0\.0\.0|(?:[^/]+\.)?invalid)(?:[:/]|$)/i.test(raw);
}

export interface ProfileRow {
  name: string;
  baseUrl: string;
  model: string;
  state: ProfileState;
  local: boolean;
  isDefault: boolean;
  stale: boolean;
}

export function profileRows(payload: SettingsPayload | null): ProfileRow[] {
  const ap = payload?.ai?.profiles;
  const profiles = ap?.profiles ?? {};
  return Object.keys(profiles).map((name) => {
    const p = profiles[name] ?? {};
    const baseUrl = String(p.base_url ?? '');
    return {
      name,
      baseUrl,
      model: String(p.model ?? ''),
      state: profileState(p),
      local: p.is_local === true,
      isDefault: name === ap?.default,
      stale: isPlaceholderEndpoint(baseUrl),
    };
  });
}

// ── 预设方案 → 变更预览（确认后才写盘，Q3 撤销隔离） ────────────────

export const PRESETS = [
  { id: 'local_hybrid', label: '本地免费 + 云端主笔' },
  { id: 'cloud_quality', label: '全部走主笔档案' },
] as const;

export const presetLabel = (id: string): string => PRESETS.find((p) => p.id === id)?.label ?? id;

/** 与 `core/ai/routing_groups.PRESETS.targets` 同表（后端为最终裁决；前端只渲染预览）。 */
export const PRESET_TARGETS: Record<string, Record<string, 'local' | 'cloud'>> = {
  local_hybrid: {
    writing_core: 'cloud', analysis_reduce: 'cloud', bulk_extract: 'local', fast_assist: 'local',
  },
  cloud_quality: {
    writing_core: 'cloud', analysis_reduce: 'cloud', bulk_extract: 'cloud', fast_assist: 'cloud',
  },
};

/** 与后端 `_pick` 同规则：默认档案落在该侧则用它，否则取名字序最小者（确定性）。 */
export function pickProfile(
  profiles: Record<string, AiProfileView>,
  local: boolean,
  defaultProfile?: string | null,
): string | null {
  const pool = Object.keys(profiles).filter((n) => (profiles[n]?.is_local === true) === local).sort();
  if (defaultProfile && pool.includes(defaultProfile)) return defaultProfile;
  return pool[0] ?? null;
}

export interface PresetPreviewRow {
  groupId: string;
  label: string;
  from: string;
  to: string;
  taskCount: number;
  changed: boolean;
}

export interface PresetPreview {
  presetId: string;
  rows: PresetPreviewRow[];
  routes: Record<string, string>;
  changedCount: number;
}

/**
 * 预设 → 变更预览（分组粒度，恰 4 组）。任一侧无可用档案时抛可读错误——
 * 绝不静默退化成「全走默认档案」骗用户（与后端 `build_preset_routes` 同承诺）。
 */
export function buildPresetPreview(
  presetId: string,
  groups: RoutingGroupView[],
  payload: SettingsPayload | null,
): PresetPreview {
  const targets = PRESET_TARGETS[presetId];
  if (!targets) throw new Error(`未知预设：${presetId}`);
  const ap = payload?.ai?.profiles;
  const profiles = ap?.profiles ?? {};
  const local = pickProfile(profiles, true, ap?.default);
  const cloud = pickProfile(profiles, false, ap?.default);
  // 预设要用的每一侧都必须有可用档案——缺哪侧就报哪侧，绝不静默降级（与后端同承诺）
  for (const side of new Set(Object.values(targets))) {
    if (!(side === 'local' ? local : cloud)) {
      throw new Error(
        `预设需要至少一个${side === 'local' ? '本机回环端点档案' : '主笔档案'}（当前无该侧可用档案）`,
      );
    }
  }
  const routes: Record<string, string> = {};
  const rows: PresetPreviewRow[] = [];
  for (const group of groups) {
    const side = targets[group.id] ?? targets.writing_core ?? 'cloud';
    const to = (side === 'local' ? local : cloud) as string;
    for (const task of group.tasks) routes[task] = to;
    const from = group.mixed ? '混合' : String(group.current_profile ?? '—');
    rows.push({
      groupId: group.id,
      label: group.label,
      from,
      to,
      taskCount: group.tasks.length,
      changed: from !== to,
    });
  }
  return { presetId, rows, routes, changedCount: rows.filter((r) => r.changed).length };
}

// ── 用量条（GET /api/ai/usage + /api/ai/budget） ────────────────────

export interface UsageBar { name: string; calls: number; pct: number }

/** 按「任务 · 档案」聚合近 N 日调用数 → 相对最大值百分比。 */
export function usageBars(rows: Array<Record<string, unknown>> | undefined, limit = 8): UsageBar[] {
  const by = new Map<string, number>();
  for (const row of rows ?? []) {
    const key = `${String(row.task ?? '')} · ${String(row.profile ?? '')}`;
    by.set(key, (by.get(key) ?? 0) + Number(row.calls ?? 0));
  }
  const pairs = [...by.entries()].sort((a, b) => b[1] - a[1]).slice(0, limit);
  const max = Math.max(1, ...pairs.map(([, n]) => n));
  return pairs.map(([name, calls]) => ({ name, calls, pct: Math.round((calls / max) * 100) }));
}

export const budgetText = (budget: Record<string, unknown> | undefined): string =>
  `日预算 ${budget?.daily_calls ?? '—'} 次 / ${budget?.daily_out_chars ?? '—'} 字`;

// ── KB 表与 MCP 卡片 ──────────────────────────────────────────────

export interface KbRow { key: string; label: string; relpath: string; state: string; missing: boolean }

export function kbRows(payload: SettingsPayload | null): KbRow[] {
  const kb = payload?.kb;
  return (kb?.sources ?? []).map((s) => {
    const missing = s.exists === false;
    const state = s.exists == null ? '未校验' : missing ? '缺失' : '就绪';
    return { key: String(s.key), label: String(s.label), relpath: String(s.relpath), state, missing };
  });
}

export function kbRootText(payload: SettingsPayload | null): string {
  const kb = payload?.kb;
  if (!kb?.root) return '未配置根目录';
  const origin = kb.origin === 'kb_sources.json' ? 'kb_sources.json'
    : kb.origin === 'kb_root.txt' ? 'kb_root.txt 回退 + 内置默认源表' : '内置默认源表';
  return `根：${kb.root}${kb.root_exists ? '' : '（不存在）'} · 来源：${origin}`;
}

export interface McpSnippetView { command: string; argsReadonly: string[]; argsCandidates: string[]; line: string }

export function mcpSnippet(payload: SettingsPayload | null): McpSnippetView {
  const raw = payload?.mcp_snippet;
  const command = String(raw?.command ?? 'musespiral');
  const argsReadonly = (raw?.args_readonly ?? ['mcp', 'serve', '--read-only']).map(String);
  const argsCandidates = (raw?.args_candidates ?? ['mcp', 'serve', '--allow-candidates']).map(String);
  return { command, argsReadonly, argsCandidates, line: [command, ...argsReadonly].join(' ') };
}

// ── 发布通道三态灯（GET /api/health） ────────────────────────────

export interface HealthView {
  credentials?: { configured?: boolean; accounts?: number; error?: string };
  imagehost?: { default?: string; hosts?: string[]; error?: string };
  cookies?: Record<string, boolean>;
  disk_free_gb?: number;
  ai?: { configured?: boolean; model?: string };
  dependencies?: Record<string, boolean>;
  jobs_backend?: string;
}

export interface HealthLight { label: string; state: 'ok' | 'warn' | 'miss' | 'err'; detail: string }

const COOKIE_LABELS: Record<string, string> = {
  channels: '视频号', douyin: '抖音', xhs: '小红书', kuaishou: '快手',
};

const DEP_LABELS: Record<string, string> = {
  ffmpeg: 'FFmpeg', playwright: 'Playwright', edge_tts: 'edge_tts', pillow: 'Pillow',
};

/** 发布通道三态灯：凭证 / 四平台登录态 / 图床 / 磁盘 / 可选重依赖体检（只读布尔与名称，零 secret）。 */
export function healthLights(health: HealthView | null): HealthLight[] {
  if (!health) return [{ label: '环境', state: 'err', detail: '健康数据读取失败' }];
  const creds = health.credentials ?? {};
  const lights: HealthLight[] = [{
    label: '发布凭证',
    state: creds.error ? 'err' : creds.configured ? 'ok' : 'miss',
    detail: creds.error ? '不可读' : creds.configured ? `${Number(creds.accounts ?? 0)} 个账号` : '未配置',
  }];
  const cookies = health.cookies ?? {};
  for (const [id, label] of Object.entries(COOKIE_LABELS)) {
    const on = cookies[id] === true;
    lights.push({ label: `${label}登录态`, state: on ? 'ok' : 'miss', detail: on ? '已登录' : '未登录' });
  }
  const ih = health.imagehost ?? {};
  lights.push({
    label: '图床',
    state: ih.error ? 'err' : 'ok',
    detail: ih.error ? '不可读' : String(ih.default ?? 'local'),
  });
  const free = Number(health.disk_free_gb ?? NaN);
  lights.push({
    label: '磁盘',
    state: Number.isFinite(free) ? (free < 5 ? 'warn' : 'ok') : 'warn',
    detail: Number.isFinite(free) ? `${free} GB` : '未知',
  });
  if (health.dependencies) {
    for (const [id, label] of Object.entries(DEP_LABELS)) {
      const ok = health.dependencies[id] === true;
      lights.push({ label, state: ok ? 'ok' : 'miss', detail: ok ? '已就绪' : '未安装' });
    }
  }
  if (health.jobs_backend) {
    lights.push({ label: '任务后端', state: 'ok', detail: String(health.jobs_backend) });
  }
  return lights;
}

// ── 外观三态 ─────────────────────────────────────────────────────

export const THEMES = [
  { id: 'light', label: '浅色' },
  { id: 'dark', label: '深色' },
  { id: 'auto', label: '跟随系统' },
] as const;

export type ThemeId = (typeof THEMES)[number]['id'];

export function normalizeTheme(raw: unknown): ThemeId {
  const id = String(raw ?? '');
  return THEMES.find((t) => t.id === id)?.id ?? 'auto';
}

/** 主题应用 = 写 localStorage「musespiral-theme」+ 设/摘 data-theme（与 core.js 同口径）。 */
export function applyThemeChoice(theme: ThemeId, doc?: Document | null, storage?: Storage | null): void {
  try {
    storage?.setItem('musespiral-theme', theme);
  } catch {
    /* 隐私模式：仅当次生效 */
  }
  const html = doc?.documentElement;
  if (!html) return;
  if (theme === 'auto') html.removeAttribute('data-theme');
  else html.setAttribute('data-theme', theme);
}

export const SHORTCUTS: readonly [string, string][] = Object.freeze([
  ['⌘K / Ctrl+K', '命令面板（文章/素材/命令混搜）'],
  ['⌘1-7', '按导航序切视图'],
  ['g 然后 s/m/c/p/i/,', '跳转 源/素材/工坊/发布/洞察/设置'],
  ['⌘⇧I', '灵感速记（任意视图）'],
  ['/', '聚焦当前视图搜索框'],
  ['?', '快捷键速查'],
  ['Esc', '逐层关闭浮层'],
] as const);
