/**
 * B1-2 统一请求层与 AbortController 注册表（Doc 02 §1.2 / §4 Q2）。
 *
 * - 统一 fetch 封装（request / getJSON / postJSON）与类型化 ApiError（保留 409 等状态码）
 * - AbortController 注册表：按 key（如 'article:load'、'view:article'）自动取消过期在途请求
 * - waitForJob(id) 委托 sse.ts 单例，签名保持 Promise<Record<string, unknown>> 不变
 */

import { waitForJob as sseWaitForJob } from './sse';

export class ApiError extends Error {
  readonly status: number;
  readonly payload: Record<string, unknown>;

  constructor(message: string, status: number, payload: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
  }
}

export interface RequestOptions {
  signal?: AbortSignal;
  abortKey?: string;
  headers?: Record<string, string>;
  fetchImpl?: typeof fetch;
}

/**
 * 被 AbortController 打断的请求（0.9.1 判例）：abortKey 注册表按 key 取消「过期在途请求」
 * 是**正常竞态**（面板挂载与 SSE `*.done` 各触发一次 refresh 即会撞上），不是失败——
 * 调用方应静默忽略，别把「signal is aborted without reason」当错误往界面上贴。
 */
export function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  if ((err as { name?: unknown }).name === 'AbortError') return true;
  const code = (err as { code?: unknown }).code;
  return typeof code === 'number' && code === 20; // DOMException.ABORT_ERR（老引擎）
}

export class AbortRegistry {
  private readonly controllers = new Map<string, AbortController>();

  acquire(key: string, externalSignal?: AbortSignal): AbortSignal {
    this.abort(key);
    const ctrl = new AbortController();
    this.controllers.set(key, ctrl);

    if (externalSignal) {
      if (externalSignal.aborted) {
        ctrl.abort(externalSignal.reason);
      } else {
        externalSignal.addEventListener('abort', () => ctrl.abort(externalSignal.reason), {
          once: true,
        });
      }
    }
    return ctrl.signal;
  }

  release(key: string, signal?: AbortSignal): void {
    const existing = this.controllers.get(key);
    if (!existing) return;
    if (!signal || existing.signal === signal) {
      this.controllers.delete(key);
    }
  }

  abort(key: string): boolean {
    const existing = this.controllers.get(key);
    if (!existing) return false;
    this.controllers.delete(key);
    existing.abort();
    return true;
  }

  abortPrefix(prefix: string): number {
    let count = 0;
    for (const key of Array.from(this.controllers.keys())) {
      if (key.startsWith(prefix)) {
        if (this.abort(key)) count += 1;
      }
    }
    return count;
  }

  abortAll(): number {
    let count = 0;
    for (const key of Array.from(this.controllers.keys())) {
      if (this.abort(key)) count += 1;
    }
    return count;
  }

  size(): number {
    return this.controllers.size;
  }
}

export const abortRegistry = new AbortRegistry();

export async function request<T = Record<string, unknown>>(
  method: string,
  path: string,
  body?: unknown,
  opts: RequestOptions = {},
): Promise<T> {
  const fetchFn = opts.fetchImpl ?? globalThis.fetch.bind(globalThis);
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  let serialized: string | undefined;
  if (body !== undefined) {
    headers['Content-Type'] = headers['Content-Type'] ?? 'application/json';
    serialized = JSON.stringify(body);
  }

  const signal = opts.abortKey
    ? abortRegistry.acquire(opts.abortKey, opts.signal)
    : opts.signal;

  try {
    const res = await fetchFn(path, {
      method,
      headers,
      body: serialized,
      signal,
    });
    let data: Record<string, unknown> = {};
    try {
      const parsed: unknown = await res.json();
      if (parsed && typeof parsed === 'object') {
        data = parsed as Record<string, unknown>;
      }
    } catch {
      data = {};
    }
    if (!res.ok) {
      const msg = String(data.error ?? data.message ?? `HTTP ${res.status}`);
      throw new ApiError(msg, res.status, data);
    }
    if (data.ok === false) {
      const msg = String(data.error ?? data.message ?? '操作失败');
      throw new ApiError(msg, res.status, data);
    }
    return data as T;
  } finally {
    if (opts.abortKey) {
      abortRegistry.release(opts.abortKey, signal);
    }
  }
}

export function getJSON<T = Record<string, unknown>>(
  path: string,
  opts?: RequestOptions,
): Promise<T> {
  return request<T>('GET', path, undefined, opts);
}

export function postJSON<T = Record<string, unknown>>(
  path: string,
  body?: unknown,
  opts?: RequestOptions,
): Promise<T> {
  return request<T>('POST', path, body, opts);
}

export function waitForJob(
  jobId: string,
  opts?: { pollMs?: number; signal?: AbortSignal },
): Promise<Record<string, unknown>> {
  return sseWaitForJob(jobId, opts);
}
