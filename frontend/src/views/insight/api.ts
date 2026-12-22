/**
 * `#insight`（洞察）类型化 API 客户端。
 * 统一收口统计、平台、文章队列、轻量素材（slim=1）、源列表、会话、任务、健康、
 * 选题雷达、写作节奏、数据回采与极速启动端点。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface InsightPlatformStats {
  publishes?: number;
  drafts?: number;
  recent?: Array<{
    ts?: string;
    action?: string;
    title?: string;
    article?: string;
  }>;
}

export interface InsightRecentRow {
  ts?: string;
  action?: string;
  reads?: number;
  shares?: number;
  stats?: {
    reads?: number;
    zaikan?: number;
    shares?: number;
  };
}

export interface InsightStatsPayload {
  total_publish?: number;
  total_reads?: number;
  by_platform?: Record<string, InsightPlatformStats>;
  recent?: InsightRecentRow[];
}

export interface InsightPlatformItem {
  code: string;
  name?: string;
}

export interface InsightArticleItem {
  path: string;
  status?: string;
  checks?: { fail?: number; warn?: number };
  flags?: { published?: boolean };
}

export interface InsightMaterialItem {
  id: string;
  title?: string;
  score?: number | null;
  drafted?: boolean;
  path?: string;
  origin?: { source_id?: string; uri?: string };
  triage?: { starred?: boolean };
}

export interface InsightSourceItem {
  id: string;
  label?: string;
}

export interface InsightJobItem {
  id: string;
  kind?: string;
  status?: string;
  created?: string;
  phase?: string;
  error?: string;
  partial?: Array<{ kind?: string; text?: string }>;
  result?: {
    blocks?: Array<{ id: string; kind?: string; text?: string }>;
    round?: number;
  };
}

export interface InsightHealthPayload {
  credentials?: { configured?: boolean; accounts?: number };
  ai?: { configured?: boolean; model?: string };
  imagehost?: { default?: string; hosts?: string[] };
  cookies?: Record<string, boolean>;
  jobs?: { queued?: number; running?: number };
  disk_free_gb?: number;
}

export interface RadarCandidate {
  title: string;
  kind?: string;
  score?: number;
  reasons?: string[];
  refs?: { material_id?: string; url?: string; path?: string };
  excluded?: { similarity?: number; matched_title?: string } | null;
  ai_angle?: string;
}

export interface RadarSnapshot {
  generated_at?: string;
  ai_enhanced_n?: number;
  inputs?: { down_sources?: string[] };
  candidates?: RadarCandidate[];
}

export interface WritingDailyPoint {
  date: string;
  chars_added: number;
  sessions?: number;
}

export interface WritingStatsPayload {
  empty?: boolean;
  daily?: WritingDailyPoint[];
  streak?: { current?: number; longest?: number };
  weekly?: { written?: number; target?: number; pct?: number };
}

export interface InsightApiClient {
  getStats(opts?: RequestOptions): Promise<InsightStatsPayload>;
  getPlatforms(opts?: RequestOptions): Promise<InsightPlatformItem[]>;
  getArticles(root?: string, opts?: RequestOptions): Promise<InsightArticleItem[]>;
  getSlimMaterials(limit?: number, sort?: string, opts?: RequestOptions): Promise<InsightMaterialItem[]>;
  getSources(opts?: RequestOptions): Promise<InsightSourceItem[]>;
  getComposeSessions(opts?: RequestOptions): Promise<Array<{ slug: string }>>;
  getJobs(opts?: RequestOptions): Promise<InsightJobItem[]>;
  getHealth(opts?: RequestOptions): Promise<InsightHealthPayload>;
  getRadar(opts?: RequestOptions): Promise<RadarSnapshot | null>;
  getWritingStats(opts?: RequestOptions): Promise<WritingStatsPayload | null>;
  syncStats(): Promise<{ job_id: string }>;
  createComposeSession(slug: string, title: string): Promise<unknown>;
  addComposeSource(slug: string, path: string): Promise<unknown>;
  generateCompose(slug: string): Promise<{ job_id: string }>;
  decideComposeBlock(slug: string, round: number, block: string, action: string): Promise<unknown>;
  adoptCompose(slug: string): Promise<{ article?: string }>;
  getJob(jobId: string): Promise<InsightJobItem>;
}

export const defaultInsightApi: InsightApiClient = {
  getStats(opts) {
    return getJSON<InsightStatsPayload>('/api/stats', opts);
  },

  async getPlatforms(opts) {
    const d = await getJSON<InsightPlatformItem[]>('/api/platforms', opts);
    return Array.isArray(d) ? d : [];
  },

  async getArticles(root = '', opts) {
    const qs = root ? `?root=${encodeURIComponent(root)}` : '';
    const d = await getJSON<{ articles?: InsightArticleItem[] }>(`/api/articles${qs}`, opts);
    return Array.isArray(d.articles) ? d.articles : [];
  },

  async getSlimMaterials(limit = 200, sort = 'recent', opts) {
    const d = await getJSON<{ items?: InsightMaterialItem[] }>(
      `/api/materials?limit=${limit}&sort=${encodeURIComponent(sort)}&slim=1`,
      opts,
    );
    return Array.isArray(d.items) ? d.items : [];
  },

  async getSources(opts) {
    const d = await getJSON<{ list?: InsightSourceItem[]; sources?: InsightSourceItem[] }>(
      '/api/sources',
      opts,
    );
    const list = d.list ?? d.sources;
    return Array.isArray(list) ? list : [];
  },

  async getComposeSessions(opts) {
    const d = await getJSON<{ sessions?: Array<{ slug: string }> }>('/api/compose', opts);
    return Array.isArray(d.sessions) ? d.sessions : [];
  },

  async getJobs(opts) {
    const d = await getJSON<{ jobs?: InsightJobItem[] }>('/api/jobs', opts);
    return Array.isArray(d.jobs) ? d.jobs : [];
  },

  getHealth(opts) {
    return getJSON<InsightHealthPayload>('/api/health', opts);
  },

  async getRadar(opts) {
    const d = await getJSON<{ snapshot?: RadarSnapshot | null }>('/api/topic_radar', opts);
    return d.snapshot ?? null;
  },

  async getWritingStats(opts) {
    try {
      return await getJSON<WritingStatsPayload>('/api/writing_stats', opts);
    } catch {
      return null;
    }
  },

  syncStats() {
    return postJSON<{ job_id: string }>('/api/action/sync_stats', { confirm: true });
  },

  createComposeSession(slug, title) {
    return postJSON('/api/compose/new', { slug, title, confirm: true });
  },

  addComposeSource(slug, path) {
    return postJSON('/api/compose/add', { slug, path, confirm: true });
  },

  generateCompose(slug) {
    return postJSON<{ job_id: string }>('/api/compose/generate', { slug, confirm: true });
  },

  decideComposeBlock(slug, round, block, action) {
    return postJSON('/api/compose/decide', { slug, round, block, action, confirm: true });
  },

  adoptCompose(slug) {
    return postJSON<{ article?: string }>('/api/compose/adopt', { slug, confirm: true });
  },

  getJob(jobId) {
    return getJSON<InsightJobItem>(`/api/jobs/${encodeURIComponent(jobId)}`);
  },
};
