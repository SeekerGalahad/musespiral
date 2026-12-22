/**
 * `#sources` 源中枢强类型 API 客户端（复用 `/api/materials/facets` 替代全量素材拉取，零瀑布流）。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface SourceHealth {
  status?: 'ok' | 'down' | 'unknown' | string;
  last_error?: string;
  last_refresh?: string;
  last_ok?: string;
}

export interface SourceAiConfig {
  profile?: string;
  model?: string;
  temperature?: number;
  prompt_override?: string;
}

export interface SourceItem {
  id: string;
  type: string;
  label?: string;
  enabled?: boolean;
  config?: Record<string, string | number | undefined>;
  subscriptions?: string[];
  health?: SourceHealth;
  ai_config?: SourceAiConfig;
}

export interface SourcesListResponse {
  list: SourceItem[];
  counts: Record<string, number>;
}

export interface SourcesFacetsSummary {
  total: number;
  unread: number;
  bySource: Record<string, number>;
}

export interface SourceEngineInfo {
  ok: boolean;
  mock?: boolean;
  version?: string;
  sources_loaded?: number;
}

export interface SourceBookVariant {
  origin?: string;
  originName?: string;
  bookUrl?: string;
}

export interface SourceBookSearchItem {
  name: string;
  author?: string;
  wordCount?: string | number;
  lastChapter?: string;
  origin?: string;
  originName?: string;
  bookUrl?: string;
  sourceUrl?: string;
  sourceCount?: number;
  variants?: SourceBookVariant[];
}

export interface SourceMaterialMatch {
  id?: string;
  title?: string;
  fetched_at?: string;
  origin?: { source_id?: string };
}

export interface SourcesApiClient {
  listSources(opts?: RequestOptions): Promise<SourcesListResponse>;
  getFacetsSummary(opts?: RequestOptions): Promise<SourcesFacetsSummary>;
  getArticlesCount(opts?: RequestOptions): Promise<{ loaded: boolean; count: number }>;
  getEngineStatus(opts?: RequestOptions): Promise<SourceEngineInfo>;
  getAiProfiles(opts?: RequestOptions): Promise<string[]>;
  toggleEnabled(id: string, enabled: boolean, opts?: RequestOptions): Promise<{ ok?: boolean }>;
  verifySource(id: string, opts?: RequestOptions): Promise<{ ok?: boolean; health?: SourceHealth }>;
  probeSource(
    type: string,
    config: Record<string, string | number>,
    opts?: RequestOptions,
  ): Promise<{ state?: string; detail?: string }>;
  saveSource(payload: Record<string, unknown>, opts?: RequestOptions): Promise<{ ok?: boolean; id?: string; source?: { id?: string } }>;
  triggerIngest(sourceId?: string, opts?: RequestOptions): Promise<{ ok?: boolean; job_id?: string }>;
  searchMaterials(q: string, limit?: number, opts?: RequestOptions): Promise<SourceMaterialMatch[]>;
  startBookSearch(key: string, mode: 'parallel' | 'serial', opts?: RequestOptions): Promise<{ job_id: string }>;
  getJob(jobId: string, opts?: RequestOptions): Promise<{ status?: string; error?: string; result?: Record<string, unknown> }>;
}

export function createSourcesApiClient(): SourcesApiClient {
  return {
    async listSources(opts) {
      const res = await getJSON<{ list?: SourceItem[]; sources?: SourceItem[]; counts?: Record<string, number> }>(
        '/api/sources',
        opts,
      );
      const list = Array.isArray(res.list) ? res.list : Array.isArray(res.sources) ? res.sources : [];
      return { list, counts: res.counts ?? {} };
    },

    async getFacetsSummary(opts) {
      const res = await getJSON<{
        total?: number;
        counts?: { unread?: number };
        sources?: Array<{ id?: string; count?: number }>;
      }>('/api/materials/facets', opts);
      const bySource: Record<string, number> = {};
      for (const row of res.sources ?? []) {
        if (row && row.id) bySource[row.id] = Number(row.count) || 0;
      }
      return {
        total: Number(res.total) || 0,
        unread: Number(res.counts?.unread) || 0,
        bySource,
      };
    },

    async getArticlesCount(opts) {
      try {
        const res = await getJSON<{ articles?: unknown[] }>('/api/articles', opts);
        return { loaded: true, count: Array.isArray(res.articles) ? res.articles.length : 0 };
      } catch {
        return { loaded: false, count: 0 };
      }
    },

    async getEngineStatus(opts) {
      const res = await getJSON<{ ok?: boolean; status?: string; mock?: boolean; version?: string; sources_loaded?: number }>(
        '/api/booksource/engine',
        opts,
      );
      return {
        ok: Boolean(res.ok || res.status === 'ok' || res.status === 'mock'),
        mock: Boolean(res.mock || res.status === 'mock'),
        version: res.version,
        sources_loaded: res.sources_loaded,
      };
    },

    async getAiProfiles(opts) {
      try {
        const res = await getJSON<{ ai?: { profiles?: { profiles?: Record<string, unknown> } } }>(
          '/api/settings',
          opts,
        );
        return Object.keys(res.ai?.profiles?.profiles ?? {});
      } catch {
        return [];
      }
    },

    toggleEnabled(id, enabled, opts) {
      return postJSON<{ ok?: boolean }>('/api/sources/enabled', { id, enabled, confirm: true }, opts);
    },

    verifySource(id, opts) {
      return postJSON<{ ok?: boolean; health?: SourceHealth }>('/api/sources/verify', { id, confirm: true }, opts);
    },

    probeSource(type, config, opts) {
      return postJSON<{ state?: string; detail?: string }>(
        '/api/sources/probe',
        { type, config, confirm: true },
        opts,
      );
    },

    saveSource(payload, opts) {
      return postJSON<{ ok?: boolean; id?: string; source?: { id?: string } }>(
        '/api/sources',
        { ...payload, confirm: true },
        opts,
      );
    },

    triggerIngest(sourceId, opts) {
      const body = sourceId ? { source_id: sourceId, confirm: true } : { all: true, confirm: true };
      return postJSON<{ ok?: boolean; job_id?: string }>('/api/action/ingest', body, opts);
    },

    async searchMaterials(q, limit = 20, opts) {
      const res = await getJSON<{ items?: SourceMaterialMatch[]; list?: SourceMaterialMatch[] }>(
        `/api/materials?q=${encodeURIComponent(q)}&limit=${limit}&slim=1`,
        opts,
      );
      const arr = Array.isArray(res.items) ? res.items : Array.isArray(res.list) ? res.list : [];
      return arr.slice(0, limit);
    },

    startBookSearch(key, mode, opts) {
      return postJSON<{ job_id: string }>('/api/book/search', { key, mode, confirm: true }, opts);
    },

    getJob(jobId, opts) {
      return getJSON<{ status?: string; error?: string; result?: Record<string, unknown> }>(
        `/api/jobs/${encodeURIComponent(jobId)}`,
        opts,
      );
    },
  };
}
