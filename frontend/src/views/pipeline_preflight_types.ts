/**
 * Studio 2.0 Phase 1 · 运行前透明预检的**类型与纯函数面**（Lane 3 / S4，正典 §2.2/§4.2-2）。
 *
 * `GET /api/pipelines/preflight` 的载荷类型、输入/算力一行话、运行按钮语义、
 * 「工程详情」记忆键。零 DOM、零请求——挂载与渲染分居
 * `pipeline_preflight.ts`（预检卡）与 `pipeline_node_cards.ts`（人话节点卡）。
 */

export interface PreflightItem {
  id: string;
  title?: string;
  type?: string;
  ext?: string;
  reason?: string;
}

export interface PreflightNode {
  id: string;
  plugin_id: string;
  step_no: number;
  display_title: string;
  plain_desc?: string;
  accepts_summary?: string;
  uses_ai: boolean;
  routed_profile?: string | null;
  ports_raw?: string;
}

export interface PreflightPayload {
  ok?: boolean;
  pipeline_id?: string;
  pipeline_name?: string;
  can_run: boolean;
  block_reason?: string | null;
  input_check?: {
    total?: number;
    compatible?: PreflightItem[];
    skipped?: PreflightItem[];
    execution_note?: string;
  };
  compute?: {
    uses_ai?: boolean;
    ai_nodes_count?: number;
    estimated_llm_calls?: number;
    ai_configured?: boolean;
    routed_profiles?: Array<{ node: string; task?: string | null; profile?: string | null }>;
    label?: string;
  };
  safety?: {
    mutates_source_materials?: boolean;
    writes_preview_material?: boolean;
    output_scope?: string;
    note?: string;
  };
  nodes_display?: PreflightNode[];
  suggested_recipes?: string[];
}

export interface PreflightStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export const DETAIL_STORAGE_KEY = 'ms:plx:detail';

export function readDetailOpen(storage?: PreflightStorage | null): boolean {
  try {
    return storage?.getItem(DETAIL_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

export function storeDetailOpen(open: boolean, storage?: PreflightStorage | null): void {
  try {
    storage?.setItem(DETAIL_STORAGE_KEY, open ? '1' : '0');
  } catch {
    /* 隐私模式/配额满：仅丢记忆，不影响开关 */
  }
}

export function safeStorage(): PreflightStorage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

/** 预检 GET（`id` 必填，`mids` 逗号分隔可选——与载荷侧 `_query_str` 同形）。 */
export function preflightPath(pipelineId: string, materialIds: string[]): string {
  const base = `/api/pipelines/preflight?id=${encodeURIComponent(pipelineId)}`;
  const mids = materialIds.filter(Boolean);
  return mids.length ? `${base}&mids=${encodeURIComponent(mids.join(','))}` : base;
}

/** 输入分桶一行话（「绑定的 10 项素材中 1 项兼容 · 9 项跳过」）；can_run=false 且无绑定素材时返回空串，避免与阻断提示自相矛盾。 */
export function inputCheckLabel(pf: PreflightPayload): string {
  const total = Number(pf.input_check?.total ?? 0);
  if (!total) {
    return pf.can_run
      ? '未绑定上游素材（可直接运行；首节点使用节点配置里的本地文件）'
      : '';
  }
  const ok = pf.input_check?.compatible?.length ?? 0;
  return `绑定的 ${total} 项素材中 ${ok} 项兼容 · ${total - ok} 项跳过`;
}

/** 算力一行话（AI 节点数 / 目标档案 / 是否已配置）。 */
export function computeLabel(pf: PreflightPayload): string {
  const label = String(pf.compute?.label ?? '').trim();
  if (label) return label;
  if (!pf.compute?.uses_ai) return '纯本地处理 · 0 次大模型调用（免费）';
  return `含 ${pf.compute.ai_nodes_count ?? 0} 个 AI 节点`;
}

/** 目标档案一行话（正典 §2.2 `compute.routed_profiles`；非 AI 链返回空串）。 */
export function routingTargetsLabel(pf: PreflightPayload): string {
  const rows = pf.compute?.routed_profiles ?? [];
  if (!pf.compute?.uses_ai || !rows.length) return '';
  const parts = rows.map((r) => `${r.node} → ${r.profile || '默认档案'}`);
  return `目标档案：${parts.join(' · ')}`;
}

/** 运行按钮语义（禁用=预检不通过；文案与配色随之切换，非警示主色）。 */
export function runButtonState(pf: PreflightPayload | null): {
  disabled: boolean;
  label: string;
  title: string;
} {
  if (!pf) return { disabled: false, label: '运行', title: '运行这条流水线' };
  if (pf.can_run) {
    return { disabled: false, label: '运行', title: '运行前预检已通过：可以开始' };
  }
  const why = String(pf.block_reason ?? '预检未通过');
  return { disabled: true, label: '暂不可运行', title: `预检未通过：${why}` };
}

/** 画布 hash 里的流水线 id（`#plugin-run?id=<pid>`；`PR.pipeId` 缺席时兜底）。 */
export function pipelineIdFromHash(hash: string): string {
  const m = /[#?&]id=([^&]+)/.exec(hash);
  if (!m?.[1]) return '';
  try {
    return decodeURIComponent(m[1]);
  } catch {
    return m[1];
  }
}
