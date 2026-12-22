/**
 * `#books` 书籍视图强类型 API 客户端（零外部依赖，复用 core/api 取消与轮询原语）。
 */

import { getJSON, postJSON, waitForJob, type RequestOptions } from '../../core/api';

export interface BookEngineStatus {
  status: 'ok' | 'mock' | 'absent' | string;
  version?: string;
  mock?: boolean;
  error?: string;
  sources_count?: number;
}

export interface BookSearchItem {
  name: string;
  author?: string;
  bookUrl: string;
  sourceUrl: string;
  sourceName?: string;
  coverUrl?: string;
  intro?: string;
  kind?: string;
  latestChapterTitle?: string;
  wordCount?: string | number;
}

export interface BookSearchResult {
  items: BookSearchItem[];
  total: number;
  searched?: number;
}

export interface BookChapter {
  index?: number;
  title: string;
  url: string;
  isVolume?: boolean;
}

export interface BookInfo {
  name?: string;
  author?: string;
  sourceName?: string;
  sourceUrl?: string;
  bookUrl?: string;
  coverUrl?: string;
  intro?: string;
  kind?: string;
  latestChapterTitle?: string;
  wordCount?: string | number;
  status?: string;
}

export interface BookJobStep {
  step?: string;
  title?: string;
  status?: string;
  detail?: string;
}

export interface BookJobStatus {
  id?: string;
  status: string;
  phase?: string;
  error?: string;
  result?: Record<string, unknown>;
}

export interface LocalBookItem {
  id: string;
  title: string;
  author?: string;
  path?: string;
  chapters?: number;
  chars?: number;
  charset?: string;
  structure?: string;
  added_at?: string;
  size_bytes?: number;
}

export interface BookSourceSub {
  url: string;
  name?: string;
  count?: number;
  enabled?: boolean;
  update_interval_h?: number;
  silent_update?: boolean;
  last_updated?: string;
  last_error?: string;
}

export interface ImportPreviewItem {
  bookSourceUrl: string;
  bookSourceName?: string;
  bookSourceGroup?: string;
  status?: 'new' | 'update' | 'same' | string;
  enabled?: boolean;
  version?: string | number;
  lastUpdateTime?: number;
  comment?: string;
  selected?: boolean;
}

export interface ImportPreviewResult {
  ok?: boolean;
  items?: ImportPreviewItem[];
  sources?: ImportPreviewItem[];
  kind?: string;
  is_book_source?: boolean;
  warning?: string;
  counts?: { new?: number; update?: number; same?: number; total?: number };
}

export interface ImportApplyResult {
  ok?: boolean;
  added?: number;
  updated?: number;
  skipped?: number;
  total?: number;
}

export interface BooksApiClient {
  getEngineStatus(opts?: RequestOptions): Promise<BookEngineStatus>;
  enableDemoMode(opts?: RequestOptions): Promise<{ ok?: boolean; status?: string }>;
  searchBooks(key: string, opts?: RequestOptions): Promise<BookSearchResult>;
  getBookInfo(sourceUrl: string, bookUrl: string, opts?: RequestOptions): Promise<BookInfo>;
  getBookToc(sourceUrl: string, bookUrl: string, opts?: RequestOptions): Promise<{ chapters: BookChapter[] }>;
  importChaptersToMaterials(
    payload: {
      sourceUrl: string;
      bookUrl: string;
      book: { name: string; author?: string; sourceName?: string };
      chapters: Array<{ title: string; url: string }>;
      digest: boolean;
      mode?: 'bundle';
    },
    opts?: RequestOptions,
  ): Promise<{ ok?: boolean; job_id: string }>;
  exportBookTxt(
    payload: {
      sourceUrl: string;
      bookUrl: string;
      book: { name: string; author?: string };
      chapters?: Array<{ title: string; url: string }>;
      register_local: boolean;
    },
    opts?: RequestOptions,
  ): Promise<{ ok?: boolean; job_id: string }>;
  getJob(jobId: string, opts?: RequestOptions): Promise<BookJobStatus>;
  waitJob(jobId: string): Promise<Record<string, unknown>>;
  getAgentRunSteps(runId: string, opts?: RequestOptions): Promise<BookJobStep[]>;
  cancelJob(jobId: string, opts?: RequestOptions): Promise<{ ok?: boolean }>;
  listLocalBooks(opts?: RequestOptions): Promise<{ books: LocalBookItem[] }>;
  addLocalBook(path: string, opts?: RequestOptions): Promise<{ ok?: boolean; book?: LocalBookItem }>;
  removeLocalBook(id: string, opts?: RequestOptions): Promise<{ ok?: boolean }>;
  listSubs(opts?: RequestOptions): Promise<{ subs: BookSourceSub[] }>;
  addSub(
    payload: { url: string; update_interval_h: number; silent_update: boolean },
    opts?: RequestOptions,
  ): Promise<{ ok?: boolean }>;
  deleteSub(url: string, opts?: RequestOptions): Promise<{ ok?: boolean }>;
  refreshSub(url: string, opts?: RequestOptions): Promise<{ ok?: boolean; count?: number }>;
  previewImportSources(
    payload: { text_or_url: string; keep_name: boolean; keep_group: boolean; keep_enable: boolean },
    opts?: RequestOptions,
  ): Promise<ImportPreviewResult>;
  applyImportSources(
    payload: {
      text_or_url: string;
      selections: Array<{ bookSourceUrl: string; selected: boolean }>;
      keep_name: boolean;
      keep_group: boolean;
      keep_enable: boolean;
    },
    opts?: RequestOptions,
  ): Promise<ImportApplyResult>;
}

export function createBooksApiClient(): BooksApiClient {
  return {
    getEngineStatus(opts) {
      return getJSON<BookEngineStatus>('/api/booksource/engine', opts);
    },

    enableDemoMode(opts) {
      return postJSON<{ ok?: boolean; status?: string }>(
        '/api/action/bookengine_demo',
        { confirm: true, mode: 'on' },
        opts,
      );
    },

    async searchBooks(key, opts) {
      const start = await postJSON<{ ok?: boolean; job_id?: string; items?: BookSearchItem[]; total?: number }>(
        '/api/book/search',
        { confirm: true, key },
        opts,
      );
      if (start.job_id) {
        const job = await waitForJob(start.job_id);
        if (String(job.status ?? '') === 'failed') {
          throw new Error(String(job.error ?? '书籍搜索失败'));
        }
        const res = (job.result ?? {}) as Record<string, unknown>;
        const items = Array.isArray(res.items) ? (res.items as BookSearchItem[]) : [];
        return {
          items,
          total: Number(res.total ?? items.length) || items.length,
          searched: typeof res.searched === 'number' ? res.searched : undefined,
        };
      }
      const items = Array.isArray(start.items) ? start.items : [];
      return { items, total: Number(start.total ?? items.length) || items.length };
    },

    getBookInfo(sourceUrl, bookUrl, opts) {
      const qs = `sourceUrl=${encodeURIComponent(sourceUrl)}&bookUrl=${encodeURIComponent(bookUrl)}`;
      return getJSON<BookInfo>(`/api/book/info?${qs}`, opts);
    },

    async getBookToc(sourceUrl, bookUrl, opts) {
      const qs = `sourceUrl=${encodeURIComponent(sourceUrl)}&bookUrl=${encodeURIComponent(bookUrl)}`;
      const res = await getJSON<{ chapters?: BookChapter[]; items?: BookChapter[] }>(`/api/book/toc?${qs}`, opts);
      return { chapters: Array.isArray(res.chapters) ? res.chapters : Array.isArray(res.items) ? res.items : [] };
    },

    importChaptersToMaterials(payload, opts) {
      return postJSON<{ ok?: boolean; job_id: string }>(
        '/api/materials/from-chapters',
        { confirm: true, ...payload },
        opts,
      );
    },

    exportBookTxt(payload, opts) {
      return postJSON<{ ok?: boolean; job_id: string }>(
        '/api/book/export_txt',
        { confirm: true, ...payload },
        opts,
      );
    },

    getJob(jobId, opts) {
      return getJSON<BookJobStatus>(`/api/jobs/${encodeURIComponent(jobId)}`, opts);
    },

    waitJob(jobId) {
      return waitForJob(jobId);
    },

    async getAgentRunSteps(runId, opts) {
      const res = await getJSON<{ steps?: BookJobStep[]; run?: { steps?: BookJobStep[] } }>(
        `/api/agent/runs?id=${encodeURIComponent(runId)}`,
        opts,
      );
      if (Array.isArray(res.steps)) return res.steps;
      if (Array.isArray(res.run?.steps)) return res.run.steps;
      return [];
    },

    cancelJob(jobId, opts) {
      return postJSON<{ ok?: boolean }>('/api/jobs/cancel', { job_id: jobId, confirm: true }, opts);
    },

    async listLocalBooks(opts) {
      const res = await getJSON<{ books?: LocalBookItem[] }>('/api/localbook/list', opts);
      return { books: Array.isArray(res.books) ? res.books : [] };
    },

    addLocalBook(path, opts) {
      return postJSON<{ ok?: boolean; book?: LocalBookItem }>(
        '/api/localbook/add',
        { path, confirm: true },
        opts,
      );
    },

    removeLocalBook(id, opts) {
      return postJSON<{ ok?: boolean }>('/api/localbook/remove', { id, confirm: true }, opts);
    },

    async listSubs(opts) {
      const res = await getJSON<{ subs?: BookSourceSub[]; items?: BookSourceSub[] }>('/api/booksource/subs', opts);
      return { subs: Array.isArray(res.subs) ? res.subs : Array.isArray(res.items) ? res.items : [] };
    },

    addSub(payload, opts) {
      return postJSON<{ ok?: boolean }>('/api/booksource/subs/add', { confirm: true, ...payload }, opts);
    },

    deleteSub(url, opts) {
      return postJSON<{ ok?: boolean }>('/api/booksource/subs/del', { confirm: true, url }, opts);
    },

    refreshSub(url, opts) {
      return postJSON<{ ok?: boolean; count?: number }>('/api/booksource/refresh', { confirm: true, url }, opts);
    },

    previewImportSources(payload, opts) {
      return postJSON<ImportPreviewResult>('/api/booksource/import', { confirm: true, ...payload }, opts);
    },

    applyImportSources(payload, opts) {
      return postJSON<ImportApplyResult>('/api/booksource/import_apply', { confirm: true, ...payload }, opts);
    },
  };
}
