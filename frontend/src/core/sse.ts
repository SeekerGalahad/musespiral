/**
 * B2 SSE 实时事件客户端单例（`/api/events`）。
 *
 * 设计正典：docs/项目方案/musespiral/musespiral-AB演进-02-TierB1前端现代化与MCP枢纽设计-2026-12-03.md §2.5 / §4 Q2
 *
 * 核心保障：
 *  - 单一 `EventSource('/api/events')` 连接，按事件名精确匹配、前缀通配（如 `job.*`）或 `*` 派发；
 *  - 维护 `lastEventId` 与 `resyncGen`：收到 `system.resync_required` 时递增 `resyncGen`，
 *    供调用方丢弃过期快照并触发全量同步（Q2 回调守卫）；
 *  - 连续 3 次 `onerror`（或宿主环境不支持 `EventSource`）自动切换 `polling_fallback`（2000ms
 *    轮询 `/api/jobs`），并每 30 秒尝试一次 SSE 恢复；
 *  - `waitForJob(id)` 签名不变：先查一次 `/api/jobs/<id>` 防竞态，未终态时订阅 SSE 终态事件，
 *    在 `polling_fallback` 态自动退回 800ms 轮询。
 */

export type SseStatus = 'connected' | 'reconnecting' | 'polling_fallback';

export interface SseEventEnvelope<T = Record<string, unknown>> {
  id: number;
  type: string;
  data: T;
}

export type SseHandler<T = Record<string, unknown>> = (
  data: T,
  envelope: SseEventEnvelope<T>,
) => void;

export type StatusHandler = (status: SseStatus) => void;

export interface SseClientOptions {
  url?: string;
  maxConsecutiveErrors?: number;
  fallbackPollMs?: number;
  recoveryIntervalMs?: number;
  fetchImpl?: typeof fetch;
}

const KNOWN_EVENTS: readonly string[] = [
  'job.created',
  'job.started',
  'job.phase',
  'job.partial',
  'job.done',
  'job.failed',
  'job.cancelled',
  'media.progress',
  'media.done',
  'media.failed',
  'media.cancelled',
  'media.tree_updated',
  'editorial.chunk',
  'editorial.reviewer_done',
  'editorial.done',
  'ai.stream_delta',
  'ai.stream_done',
  'system.resync_required',
];

const TERMINAL_JOB_STATUSES = new Set(['done', 'failed']);

export class SseClient {
  private readonly baseUrl: string;
  private readonly maxErrors: number;
  private readonly fallbackPollMs: number;
  private readonly recoveryIntervalMs: number;
  private readonly fetchImpl: typeof fetch;

  private es: EventSource | null = null;
  private currentStatus: SseStatus = 'reconnecting';
  private consecutiveErrors = 0;
  private lastEventId = 0;
  private resyncGen = 0;
  private closed = false;

  private pollTimer: ReturnType<typeof setInterval> | null = null;
  private recoveryTimer: ReturnType<typeof setInterval> | null = null;

  private readonly listeners = new Map<string, Set<SseHandler>>();
  private readonly statusListeners = new Set<StatusHandler>();
  private readonly boundTypes = new Set<string>();

  constructor(opts: SseClientOptions = {}) {
    this.baseUrl = opts.url ?? '/api/events';
    this.maxErrors = opts.maxConsecutiveErrors ?? 3;
    this.fallbackPollMs = opts.fallbackPollMs ?? 2000;
    this.recoveryIntervalMs = opts.recoveryIntervalMs ?? 30_000;
    this.fetchImpl = opts.fetchImpl ?? globalThis.fetch.bind(globalThis);
  }

  status(): SseStatus {
    return this.currentStatus;
  }

  getLastEventId(): number {
    return this.lastEventId;
  }

  getResyncGen(): number {
    return this.resyncGen;
  }

  on<T = Record<string, unknown>>(eventType: string, handler: SseHandler<T>): () => void {
    let bucket = this.listeners.get(eventType);
    if (!bucket) {
      bucket = new Set();
      this.listeners.set(eventType, bucket);
    }
    bucket.add(handler as SseHandler);

    if (
      this.es &&
      eventType !== '*' &&
      !eventType.endsWith('.*') &&
      !this.boundTypes.has(eventType)
    ) {
      this.bindEventType(this.es, eventType);
    }

    return () => {
      bucket?.delete(handler as SseHandler);
      if (bucket && bucket.size === 0) {
        this.listeners.delete(eventType);
      }
    };
  }

  onStatus(handler: StatusHandler): () => void {
    this.statusListeners.add(handler);
    return () => {
      this.statusListeners.delete(handler);
    };
  }

  connect(): void {
    this.closed = false;
    if (this.es) return;
    if (typeof EventSource === 'undefined') {
      this.enterPollingFallback();
      return;
    }
    this.openEventSource();
  }

  disconnect(): void {
    this.closed = true;
    this.closeEventSource();
    this.stopPollingFallback();
  }

  private setStatus(next: SseStatus): void {
    if (this.currentStatus === next) return;
    this.currentStatus = next;
    for (const fn of this.statusListeners) {
      try {
        fn(next);
      } catch {
        // 隔离订阅方异常
      }
    }
  }

  private buildUrl(): string {
    if (this.lastEventId > 0) {
      const sep = this.baseUrl.includes('?') ? '&' : '?';
      return `${this.baseUrl}${sep}last_event_id=${this.lastEventId}`;
    }
    return this.baseUrl;
  }

  private openEventSource(): void {
    this.closeEventSource();
    this.boundTypes.clear();
    this.setStatus('reconnecting');

    const es = new EventSource(this.buildUrl());
    this.es = es;

    es.onopen = () => {
      this.consecutiveErrors = 0;
      this.stopPollingFallback();
      this.setStatus('connected');
    };

    es.onerror = () => {
      if (this.closed) return;
      this.consecutiveErrors += 1;
      if (this.consecutiveErrors >= this.maxErrors) {
        this.enterPollingFallback();
      } else {
        this.setStatus('reconnecting');
      }
    };

    for (const type of KNOWN_EVENTS) {
      this.bindEventType(es, type);
    }
    for (const type of this.listeners.keys()) {
      if (type !== '*' && !type.endsWith('.*') && !this.boundTypes.has(type)) {
        this.bindEventType(es, type);
      }
    }
  }

  private bindEventType(es: EventSource, eventType: string): void {
    this.boundTypes.add(eventType);
    es.addEventListener(eventType, (raw: Event) => {
      const msg = raw as MessageEvent<string>;
      const parsedId = msg.lastEventId ? Number.parseInt(msg.lastEventId, 10) : 0;
      if (Number.isFinite(parsedId) && parsedId > this.lastEventId) {
        this.lastEventId = parsedId;
      }
      let data: Record<string, unknown> = {};
      try {
        const parsed = JSON.parse(msg.data);
        if (parsed && typeof parsed === 'object') {
          data = parsed as Record<string, unknown>;
        }
      } catch {
        data = { raw: msg.data };
      }
      if (eventType === 'system.resync_required') {
        this.resyncGen += 1;
      }
      this.dispatch({ id: parsedId || this.lastEventId, type: eventType, data });
    });
  }

  private dispatch(envelope: SseEventEnvelope): void {
    const exact = this.listeners.get(envelope.type);
    const topic = envelope.type.split('.')[0];
    const wildcardTopic = this.listeners.get(`${topic}.*`);
    const wildcardAll = this.listeners.get('*');

    for (const bucket of [exact, wildcardTopic, wildcardAll]) {
      if (!bucket) continue;
      for (const fn of bucket) {
        try {
          fn(envelope.data, envelope);
        } catch {
          // 单订阅方异常不阻断总线派发
        }
      }
    }
  }

  private closeEventSource(): void {
    if (this.es) {
      this.es.close();
      this.es = null;
    }
    this.boundTypes.clear();
  }

  private enterPollingFallback(): void {
    this.closeEventSource();
    this.setStatus('polling_fallback');

    if (this.pollTimer === null) {
      this.pollTimer = setInterval(() => {
        void this.pollJobsOnce();
      }, this.fallbackPollMs);
    }
    if (this.recoveryTimer === null && typeof EventSource !== 'undefined') {
      this.recoveryTimer = setInterval(() => {
        if (!this.closed && this.currentStatus === 'polling_fallback') {
          this.consecutiveErrors = 0;
          this.openEventSource();
        }
      }, this.recoveryIntervalMs);
    }
  }

  private stopPollingFallback(): void {
    if (this.pollTimer !== null) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
    if (this.recoveryTimer !== null) {
      clearInterval(this.recoveryTimer);
      this.recoveryTimer = null;
    }
  }

  private async pollJobsOnce(): Promise<void> {
    if (this.closed) return;
    try {
      const resp = await this.fetchImpl('/api/jobs', { cache: 'no-store' });
      if (!resp.ok) return;
      const body = (await resp.json()) as { jobs?: Array<Record<string, unknown>> };
      if (Array.isArray(body.jobs)) {
        this.dispatch({
          id: this.lastEventId,
          type: 'job.sync',
          data: { jobs: body.jobs },
        });
      }
    } catch {
      // 网络暂不可用，等下轮心跳
    }
  }

  /**
   * 等待指定 job 进入终态（done / failed）：
   * 先查一次 `/api/jobs/<id>` 防竞态；未终态时订阅 SSE 终态事件，
   * 若处于或转入 `polling_fallback` 态则自动退回 800ms 轮询。
   */
  async waitForJob(
    jobId: string,
    opts: { pollMs?: number; signal?: AbortSignal } = {},
  ): Promise<Record<string, unknown>> {
    const pollMs = opts.pollMs ?? 800;
    const fetchJob = async (): Promise<Record<string, unknown>> => {
      const resp = await this.fetchImpl(`/api/jobs/${encodeURIComponent(jobId)}`, {
        cache: 'no-store',
        signal: opts.signal,
      });
      if (!resp.ok) {
        throw new Error(`查询任务失败 (${resp.status})`);
      }
      const data = (await resp.json()) as Record<string, unknown>;
      return (data.job as Record<string, unknown> | undefined) ?? data;
    };

    const initial = await fetchJob();
    if (TERMINAL_JOB_STATUSES.has(String(initial.status ?? ''))) {
      return initial;
    }

    return new Promise<Record<string, unknown>>((resolve, reject) => {
      let settled = false;
      let timer: ReturnType<typeof setInterval> | null = null;

      const cleanup = () => {
        if (timer !== null) {
          clearInterval(timer);
          timer = null;
        }
        unsubDone();
        unsubFailed();
        unsubResync();
        unsubStatus();
        opts.signal?.removeEventListener('abort', onAbort);
      };

      const finish = (job: Record<string, unknown>) => {
        if (settled) return;
        settled = true;
        cleanup();
        resolve(job);
      };

      const fail = (err: unknown) => {
        if (settled) return;
        settled = true;
        cleanup();
        reject(err);
      };

      const onAbort = () => fail(new DOMException('Aborted', 'AbortError'));
      opts.signal?.addEventListener('abort', onAbort, { once: true });

      const checkNow = async () => {
        try {
          const latest = await fetchJob();
          if (TERMINAL_JOB_STATUSES.has(String(latest.status ?? ''))) {
            finish(latest);
          }
        } catch (err) {
          if (opts.signal?.aborted) fail(err);
        }
      };

      const ensureFallbackPolling = () => {
        if (timer === null && !settled) {
          timer = setInterval(() => {
            void checkNow();
          }, pollMs);
        }
      };

      const onTerminalEvent = (data: Record<string, unknown>) => {
        if (String(data.job_id ?? '') === jobId) {
          void checkNow();
        }
      };

      const unsubDone = this.on('job.done', onTerminalEvent);
      const unsubFailed = this.on('job.failed', onTerminalEvent);
      const unsubResync = this.on('system.resync_required', () => {
        void checkNow();
      });
      const unsubStatus = this.onStatus((s) => {
        if (s === 'polling_fallback') {
          ensureFallbackPolling();
        } else if (s === 'connected' && timer !== null) {
          clearInterval(timer);
          timer = null;
          void checkNow();
        }
      });

      if (this.currentStatus === 'polling_fallback') {
        ensureFallbackPolling();
      }
    });
  }
}

const _defaultClient = new SseClient();

export function connect(): void {
  _defaultClient.connect();
}

export function disconnect(): void {
  _defaultClient.disconnect();
}

export function on<T = Record<string, unknown>>(
  eventType: string,
  handler: SseHandler<T>,
): () => void {
  return _defaultClient.on(eventType, handler);
}

export function onStatus(handler: StatusHandler): () => void {
  return _defaultClient.onStatus(handler);
}

export function status(): SseStatus {
  return _defaultClient.status();
}

export function getLastEventId(): number {
  return _defaultClient.getLastEventId();
}

export function getResyncGen(): number {
  return _defaultClient.getResyncGen();
}

export function waitForJob(
  jobId: string,
  opts?: { pollMs?: number; signal?: AbortSignal },
): Promise<Record<string, unknown>> {
  return _defaultClient.waitForJob(jobId, opts);
}

export default _defaultClient;
