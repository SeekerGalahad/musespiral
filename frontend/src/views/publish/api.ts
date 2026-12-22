/**
 * `#publish`（发布中心）类型化 API 客户端。
 * 统一收口文章队列、详情/正文快览、URL 抓取、拖拽落盘、排期周历、反哺素材库与批量检查/打包端点。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface PublishChecks {
  fail?: number;
  warn?: number;
  pass?: number;
}

export interface PublishFlags {
  published?: boolean;
  pack?: boolean;
  review?: boolean;
  variants?: string[];
}

export interface PublishMedia {
  video?: boolean;
  images?: number;
}

export type DerivativeCarrier = 'essay' | 'xhs' | 'podcast' | 'video' | 'pack';
export type DerivativeStatus = 'none' | 'synced' | 'stale';

export interface DerivativeInfo {
  status: DerivativeStatus;
  [key: string]: unknown;
}

export type ArticleDerivatives = Partial<Record<DerivativeCarrier, DerivativeInfo>>;

export interface PodcastTurn {
  speaker: 'host' | 'guest' | string;
  text: string;
  pause_ms?: number;
}

export interface PublishArticle {
  path: string;
  title?: string;
  date?: string;
  chars?: number;
  status?: string;
  cover?: string;
  checks?: PublishChecks;
  flags?: PublishFlags;
  media?: PublishMedia;
  derivatives?: ArticleDerivatives;
}

export interface ArticleCheckDetail {
  level?: 'FAIL' | 'WARN' | 'PASS' | string;
  message?: string;
}

export interface ArticleDetailPayload {
  title?: string;
  status?: string;
  checks?: ArticleCheckDetail[];
  renderable?: boolean;
  meta?: Record<string, unknown>;
}

export interface BatchResultRow {
  path?: string;
  title?: string;
  ok?: boolean;
  fail?: number;
  warn?: number;
  pass?: number;
  first_fail?: string;
  dir?: string;
  output?: string;
  error?: string;
  message?: string;
  status?: string;
}

export interface BatchResultTotals {
  n?: number;
  fail?: number;
  warn?: number;
  clean?: number;
  ok?: number;
  error?: number;
}

export interface BatchActionResponse {
  rows?: BatchResultRow[];
  totals?: BatchResultTotals;
}

export interface FeedbackMaterialResponse {
  id?: string;
  dedup?: boolean;
  material?: { id?: string };
}

export interface PublishJobStatus {
  id: string;
  status: 'queued' | 'running' | 'done' | 'failed' | string;
  error?: string;
  result?: Record<string, unknown>;
}

export interface PodcastStatusPayload {
  ok?: boolean;
  has_script?: boolean;
  has_audio?: boolean;
  turns_count?: number;
  duration_s?: number;
  bytes?: number;
  mode?: string;
  host_voice?: string;
  guest_voice?: string;
  audio_rel?: string;
  transcript_rel?: string;
  turns?: PodcastTurn[];
}

export interface PublishApiClient {
  listArticles(root?: string, opts?: RequestOptions): Promise<PublishArticle[]>;
  getArticleDetail?(path: string, opts?: RequestOptions): Promise<ArticleDetailPayload>;
  getArticleBody?(path: string, opts?: RequestOptions): Promise<string>;
  fetchUrl(url: string): Promise<{ job_id: string }>;
  saveMarkdown(filename: string, content: string, overwrite?: boolean): Promise<{ article?: string; created?: boolean }>;
  getPlan(opts?: RequestOptions): Promise<{ text: string }>;
  feedbackToMaterial(body: {
    slug: string;
    mode: 'full' | 'excerpt' | 'distill';
    start_line?: number;
    end_line?: number;
  }): Promise<FeedbackMaterialResponse>;
  batchCheck(paths: string[]): Promise<BatchActionResponse>;
  batchPack(paths: string[], platform: string | string[]): Promise<BatchActionResponse>;
  getPodcastStatus?(article: string, opts?: RequestOptions): Promise<PodcastStatusPayload>;
  renderPodcast?(body: {
    article: string;
    mode?: 'ai' | 'deterministic';
    stage?: 'full' | 'script' | 'audio';
    turns?: PodcastTurn[];
  }): Promise<{ job_id: string }>;
  exportInteractiveEssay?(path: string): Promise<{ job_id: string }>;
  getJob(jobId: string): Promise<PublishJobStatus>;
}

export const defaultPublishApi: PublishApiClient = {
  async listArticles(root = '', opts) {
    const qs = root ? `?root=${encodeURIComponent(root)}` : '';
    const d = await getJSON<{ articles?: PublishArticle[] }>(`/api/articles${qs}`, opts);
    return Array.isArray(d.articles) ? d.articles : [];
  },

  getArticleDetail(path, opts) {
    return getJSON<ArticleDetailPayload>(`/api/article?path=${encodeURIComponent(path)}`, opts);
  },

  async getArticleBody(path, opts) {
    const d = await getJSON<{ content?: string }>(`/api/article/body?path=${encodeURIComponent(path)}`, opts);
    return String(d.content ?? '');
  },

  fetchUrl(url) {
    return postJSON<{ job_id: string }>('/api/action/fetch', { url, confirm: true });
  },

  saveMarkdown(filename, content, overwrite = false) {
    return postJSON<{ article?: string; created?: boolean }>('/api/article/import_local', {
      filename,
      content,
      overwrite,
      confirm: true,
    });
  },

  async getPlan(opts) {
    const d = await getJSON<{ text?: string }>('/api/plan', opts);
    return { text: String(d.text ?? '') };
  },

  feedbackToMaterial(body) {
    return postJSON<FeedbackMaterialResponse>('/api/materials/from-article', {
      ...body,
      confirm: true,
    });
  },

  batchCheck(paths) {
    return postJSON<BatchActionResponse>('/api/action/batch_check', {
      confirm: true,
      paths,
    });
  },

  batchPack(paths, platform) {
    if (Array.isArray(platform)) {
      return postJSON<BatchActionResponse>('/api/action/batch_pack', {
        confirm: true,
        paths,
        platforms: platform,
      });
    }
    return postJSON<BatchActionResponse>('/api/action/batch_pack', {
      confirm: true,
      paths,
      platform,
    });
  },

  getPodcastStatus(article, opts) {
    return getJSON<PodcastStatusPayload>(
      `/api/podcast/status?article=${encodeURIComponent(article)}`,
      opts,
    );
  },

  renderPodcast(body) {
    return postJSON<{ job_id: string }>('/api/action/podcast_render', {
      ...body,
      confirm: true,
    });
  },

  exportInteractiveEssay(path) {
    return postJSON<{ job_id: string }>('/api/action/pack', {
      path,
      platform: 'interactive_essay',
      confirm: true,
    });
  },

  getJob(jobId) {
    return getJSON<PublishJobStatus>(`/api/jobs/${encodeURIComponent(jobId)}`);
  },
};

export async function waitForPublishJob(
  api: PublishApiClient,
  jobId: string,
  maxPolls = 900,
): Promise<PublishJobStatus> {
  for (let i = 0; i < maxPolls; i += 1) {
    const j = await api.getJob(jobId);
    if (j.status === 'done' || j.status === 'failed') return j;
    await new Promise((resolve) => setTimeout(resolve, 800));
  }
  throw new Error('等待任务超时');
}
