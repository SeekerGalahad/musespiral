/**
 * `#reader`（阅读面板）类型化 API 客户端。
 * 统一收口网页抓取预览/采纳/待决、网络书与本地书详情/目录/章节/重解析/选章入库端点。
 */

import { getJSON, postJSON, type RequestOptions } from '../../core/api';

export interface ReaderBookInput {
  origin?: string;
  originName?: string;
  bookUrl?: string;
  id?: string;
  bookId?: string;
  name?: string;
  title?: string;
  author?: string;
  kind?: string;
  wordCount?: string;
  lastChapter?: string;
  intro?: string;
  localRule?: string;
}

export interface ReaderChapterItem {
  title?: string;
  url?: string;
  index?: number;
}

export interface NetworkBookInfoResponse {
  ok?: boolean;
  info?: {
    name?: string;
    author?: string;
    kind?: string;
    wordCount?: string;
    lastChapter?: string;
    intro?: string;
  };
  error?: string;
}

export interface LocalBookInfoResponse {
  ok?: boolean;
  error?: string;
  file_ok?: boolean;
  unstructured?: boolean;
  chapters?: number;
  book?: {
    id?: string;
    title?: string;
    author?: string;
    path?: string;
    charset?: string;
    chars?: number;
    rule?: string;
    rule_name?: string;
    structure?: string;
    chapters?: number;
  };
}

export interface ReaderTocResponse {
  status?: string;
  chapters?: ReaderChapterItem[];
}

export interface ReaderChapterResponse {
  ok?: boolean;
  status?: string;
  error?: string;
  title?: string;
  content?: string;
  truncated?: boolean;
  chars?: number;
}

export interface ReaderJobStatus {
  id: string;
  status: 'queued' | 'running' | 'done' | 'failed' | string;
  error?: string;
  result?: {
    mode?: string;
    title?: string;
    text?: string;
    word_count?: number;
    [k: string]: unknown;
  };
}

export interface ReaderApiClient {
  previewWeb(url: string): Promise<{ job_id: string }>;
  adoptWeb(body: {
    url: string;
    title: string;
    text: string;
    word_count: number;
  }): Promise<Record<string, unknown>>;
  sendWebToInbox(url: string): Promise<Record<string, unknown>>;
  getNetworkBookInfo(sourceUrl: string, bookUrl: string, opts?: RequestOptions): Promise<NetworkBookInfoResponse>;
  getLocalBookInfo(id: string, opts?: RequestOptions): Promise<LocalBookInfoResponse>;
  getNetworkToc(sourceUrl: string, bookUrl: string, opts?: RequestOptions): Promise<ReaderTocResponse>;
  getLocalToc(id: string, opts?: RequestOptions): Promise<ReaderTocResponse>;
  getNetworkChapter(sourceUrl: string, bookUrl: string, chapterUrl: string, opts?: RequestOptions): Promise<ReaderChapterResponse>;
  getLocalChapter(id: string, n: number, opts?: RequestOptions): Promise<ReaderChapterResponse>;
  reparseLocalBook(id: string, rule: string): Promise<LocalBookInfoResponse>;
  ingestLocalChapters(body: { id: string; chapters: number[]; book: { name: string } }): Promise<{ job_id: string }>;
  ingestNetworkChapters(body: {
    sourceUrl: string;
    bookUrl: string;
    book: { name: string; author: string };
    chapters: Array<{ url: string; index: number; title: string }>;
  }): Promise<{ job_id: string }>;
  getJob(jobId: string, opts?: RequestOptions): Promise<ReaderJobStatus>;
}

export const defaultReaderApi: ReaderApiClient = {
  previewWeb(url) {
    return postJSON<{ job_id: string }>('/api/ingest/clip', {
      action: 'preview',
      url,
      confirm: true,
    });
  },

  adoptWeb(body) {
    return postJSON<Record<string, unknown>>('/api/ingest/clip', {
      action: 'adopt',
      url: body.url,
      title: body.title,
      text: body.text,
      mode: 'crawled',
      confidence: 0.9,
      word_count: body.word_count,
      license: 'UNKNOWN',
      confirm: true,
    });
  },

  sendWebToInbox(url) {
    return postJSON<Record<string, unknown>>('/api/ingest/crawl', {
      url,
      confirm: true,
    });
  },

  getNetworkBookInfo(sourceUrl, bookUrl, opts) {
    return getJSON<NetworkBookInfoResponse>(
      `/api/book/info?sourceUrl=${encodeURIComponent(sourceUrl)}&bookUrl=${encodeURIComponent(bookUrl)}`,
      opts,
    );
  },

  getLocalBookInfo(id, opts) {
    return getJSON<LocalBookInfoResponse>(
      `/api/localbook/info?id=${encodeURIComponent(id)}`,
      opts,
    );
  },

  getNetworkToc(sourceUrl, bookUrl, opts) {
    return getJSON<ReaderTocResponse>(
      `/api/book/toc?sourceUrl=${encodeURIComponent(sourceUrl)}&bookUrl=${encodeURIComponent(bookUrl)}`,
      opts,
    );
  },

  getLocalToc(id, opts) {
    return getJSON<ReaderTocResponse>(
      `/api/localbook/toc?id=${encodeURIComponent(id)}`,
      opts,
    );
  },

  getNetworkChapter(sourceUrl, bookUrl, chapterUrl, opts) {
    return getJSON<ReaderChapterResponse>(
      `/api/book/chapter?sourceUrl=${encodeURIComponent(sourceUrl)}&bookUrl=${encodeURIComponent(bookUrl)}&chapterUrl=${encodeURIComponent(chapterUrl)}`,
      opts,
    );
  },

  getLocalChapter(id, n, opts) {
    return getJSON<ReaderChapterResponse>(
      `/api/localbook/chapter?id=${encodeURIComponent(id)}&n=${encodeURIComponent(String(n))}`,
      opts,
    );
  },

  reparseLocalBook(id, rule) {
    return postJSON<LocalBookInfoResponse>('/api/localbook/reparse', {
      id,
      rule,
      confirm: true,
    });
  },

  ingestLocalChapters(body) {
    return postJSON<{ job_id: string }>('/api/materials/from-local-chapters', {
      confirm: true,
      id: body.id,
      chapters: body.chapters,
      book: body.book,
    });
  },

  ingestNetworkChapters(body) {
    return postJSON<{ job_id: string }>('/api/materials/from-chapters', {
      confirm: true,
      sourceUrl: body.sourceUrl,
      bookUrl: body.bookUrl,
      book: body.book,
      chapters: body.chapters,
      digest: false,
    });
  },

  getJob(jobId, opts) {
    return getJSON<ReaderJobStatus>(`/api/jobs/${encodeURIComponent(jobId)}`, opts);
  },
};

export async function waitForReaderJob(
  api: ReaderApiClient,
  jobId: string,
  signal?: AbortSignal,
  maxPolls = 180,
): Promise<ReaderJobStatus> {
  for (let i = 0; i < maxPolls; i += 1) {
    if (signal?.aborted) throw new Error('已取消');
    const j = await api.getJob(jobId, { signal });
    if (j.status === 'done' || j.status === 'failed') return j;
    await new Promise((resolve) => setTimeout(resolve, 600));
  }
  throw new Error('等待阅读任务超时');
}
