/**
 * `#prompts`（提示词中心）类型化 API 客户端。
 * 统一收口列表、详情、保存（新建/新版本）、删除、星标、回滚、AI 助手、导入/导出/种子与媒体档案设置。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface PromptSlotDef {
  label?: string;
  choices?: string[];
  hint?: string;
}

export interface PromptVersion {
  v: number;
  body: string;
  negative?: string;
  message?: string;
  saved_at?: string;
}

export interface PromptStats {
  previewed?: number;
  adopted?: number;
  last_used_at?: string;
  versions?: Record<string, { previewed?: number; adopted?: number }>;
}

export interface PromptListItem {
  id: string;
  kind?: string;
  title?: string;
  starred?: boolean;
  tags?: string[];
  version?: number;
  slots?: string[] | Record<string, PromptSlotDef>;
  excerpt?: string;
  stats?: PromptStats;
  updated_at?: string;
}

export interface PromptRecord {
  id: string;
  kind?: string;
  title?: string;
  starred?: boolean;
  tags?: string[];
  notes?: string;
  slots?: Record<string, PromptSlotDef>;
  params?: {
    size?: string;
    profile?: string;
  };
  versions?: PromptVersion[];
  source?: {
    origin?: string;
  };
  stats?: PromptStats;
  created_at?: string;
  updated_at?: string;
}

export interface PromptDetailResponse {
  record: PromptRecord;
  negative_policy?: {
    send?: boolean;
    hint?: string;
  };
}

export interface PromptSavePayload {
  id?: string;
  message?: string;
  origin?: string;
  title: string;
  body: string;
  negative: string;
  tags: string[];
  notes: string;
  params: {
    size?: string;
    profile?: string;
  };
}

export interface PromptSaveResponse {
  ok?: boolean;
  id: string;
  version: number;
  evicted?: number;
  error?: string;
}

export interface PromptRestoreResponse {
  ok?: boolean;
  version: number;
  evicted?: number;
  warnings?: string[];
  error?: string;
}

export interface PromptCopilotCandidate {
  title?: string;
  body?: string;
  negative?: string;
}

export interface PromptCopilotPayload {
  mode: 'compose' | 'refine';
  lang: 'zh' | 'en';
  idea?: string;
  prompt?: string;
  feedback?: string;
  profile?: string;
  reroll?: boolean;
}

export interface PromptCopilotResponse {
  ok?: boolean;
  candidates?: PromptCopilotCandidate[];
  critique?: string[];
  error?: string;
}

export interface PromptExportResponse {
  ok?: boolean;
  data?: {
    items?: unknown[];
    exported_at?: string;
  };
  error?: string;
}

export interface PromptImportResponse {
  ok?: boolean;
  imported?: number;
  skipped?: number;
  error?: string;
}

export interface PromptSeedResponse {
  ok?: boolean;
  added?: unknown[];
  error?: string;
}

export interface PromptsListQuery {
  kind?: string;
  starred?: boolean;
  tag?: string;
  q?: string;
}

export interface PromptsApiClient {
  list(query?: PromptsListQuery, opts?: RequestOptions): Promise<PromptListItem[]>;
  get(id: string, opts?: RequestOptions): Promise<PromptDetailResponse>;
  save(payload: PromptSavePayload): Promise<PromptSaveResponse>;
  remove(id: string): Promise<Record<string, unknown>>;
  star(id: string, starred: boolean): Promise<Record<string, unknown>>;
  restore(id: string, version: number): Promise<PromptRestoreResponse>;
  copilot(payload: PromptCopilotPayload): Promise<PromptCopilotResponse>;
  exportAll(): Promise<PromptExportResponse>;
  importItems(items: unknown[], onConflict: 'skip' | 'rename'): Promise<PromptImportResponse>;
  seed(): Promise<PromptSeedResponse>;
  getSettings(opts?: RequestOptions): Promise<Record<string, unknown>>;
}

export function buildPromptsListUrl(query: PromptsListQuery = {}): string {
  const sp = new URLSearchParams();
  sp.set('sort', 'updated');
  if (query.kind) sp.set('kind', query.kind);
  if (query.starred) sp.set('starred', '1');
  if (query.tag) sp.set('tag', query.tag);
  if (query.q && query.q.trim()) sp.set('q', query.q.trim());
  return `/api/prompts?${sp.toString()}`;
}

export const defaultPromptsApi: PromptsApiClient = {
  async list(query = {}, opts) {
    const data = await getJSON<{ items?: PromptListItem[] }>(buildPromptsListUrl(query), opts);
    return Array.isArray(data?.items) ? data.items : [];
  },

  get(id, opts) {
    return getJSON<PromptDetailResponse>(`/api/prompt?id=${encodeURIComponent(id)}`, opts);
  },

  save(payload) {
    const body: Record<string, unknown> = {
      confirm: true,
      title: payload.title,
      body: payload.body,
      negative: payload.negative,
      tags: payload.tags,
      notes: payload.notes,
      params: payload.params ?? {},
    };
    if (payload.id) {
      body.id = payload.id;
      body.message = payload.message || '手动修改';
    } else if (payload.origin) {
      body.origin = payload.origin;
    }
    return postJSON<PromptSaveResponse>('/api/action/prompt_save', body);
  },

  remove(id) {
    return postJSON<Record<string, unknown>>('/api/action/prompt_delete', {
      confirm: true,
      id,
    });
  },

  star(id, starred) {
    return postJSON<Record<string, unknown>>('/api/action/prompt_star', {
      confirm: true,
      id,
      starred,
    });
  },

  restore(id, version) {
    return postJSON<PromptRestoreResponse>('/api/action/prompt_restore', {
      confirm: true,
      id,
      version,
    });
  },

  copilot(payload) {
    return postJSON<PromptCopilotResponse>('/api/action/prompt_copilot', {
      confirm: true,
      ...payload,
    });
  },

  exportAll() {
    return getJSON<PromptExportResponse>('/api/prompts/export');
  },

  importItems(items, onConflict) {
    return postJSON<PromptImportResponse>('/api/action/prompt_import', {
      confirm: true,
      items,
      on_conflict: onConflict,
    });
  },

  seed() {
    return postJSON<PromptSeedResponse>('/api/action/prompt_seed', {
      confirm: true,
    });
  },

  getSettings(opts) {
    return getJSON<Record<string, unknown>>('/api/settings', opts);
  },
};
