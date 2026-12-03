/**
 * B1-2 串行化 Hash 路由与世代令牌（Doc 02 §1.2 / §4 Q2 & Q5）。
 *
 * - 侧栏点击、命令面板跳转与浏览器 hashchange 统一收口到串行队列；
 * - 每次路由切换单调递增 store.viewGen，防止慢视图渲染覆盖当前视图；
 * - renderView() 禁止反向修改 location.hash，避免路由死循环。
 */

import { abortRegistry } from './api';
import { ReactiveStore, studioStore } from './store';

export interface RouteMatch {
  view: string;
  params: URLSearchParams;
  raw: string;
  viewGen: number;
}

export type RouteHandler = (match: RouteMatch) => void | Promise<void>;

export function parseHash(rawHash: string): Omit<RouteMatch, 'viewGen'> {
  const cleaned = String(rawHash ?? '').replace(/^#/, '');
  const qIdx = cleaned.indexOf('?');
  const viewPart = qIdx >= 0 ? cleaned.slice(0, qIdx) : cleaned;
  const queryPart = qIdx >= 0 ? cleaned.slice(qIdx + 1) : '';
  return {
    view: viewPart || 'publish',
    params: new URLSearchParams(queryPart),
    raw: cleaned,
  };
}

export class SerializedRouter {
  private readonly store: ReactiveStore;
  private readonly win: Window | null;
  private readonly handlers = new Set<RouteHandler>();
  private queue: Promise<RouteMatch> = Promise.resolve({
    view: 'publish',
    params: new URLSearchParams(),
    raw: '',
    viewGen: 0,
  });
  private started = false;
  private dispatching = false;
  private readonly onHashChangeBound: () => void;

  constructor(store: ReactiveStore = studioStore, win: Window | null = typeof window !== 'undefined' ? window : null) {
    this.store = store;
    this.win = win;
    this.onHashChangeBound = () => {
      if (this.dispatching) return;
      const hash = this.win?.location?.hash ?? '';
      void this.enqueue(hash, false);
    };
  }

  current(): RouteMatch {
    const raw = this.win?.location?.hash ?? '';
    const parsed = parseHash(raw);
    return { ...parsed, viewGen: this.store.getState().viewGen };
  }

  navigate(targetHash: string): Promise<RouteMatch> {
    if (this.dispatching) {
      // Q5 并发边界：禁止在路由渲染回调内反向改写 hash 触发循环
      return Promise.resolve(this.current());
    }
    const normalized = targetHash.startsWith('#') ? targetHash : `#${targetHash}`;
    return this.enqueue(normalized, true);
  }

  onChange(fn: RouteHandler): () => void {
    this.handlers.add(fn);
    return () => {
      this.handlers.delete(fn);
    };
  }

  start(): void {
    if (this.started || !this.win) return;
    this.started = true;
    this.win.addEventListener('hashchange', this.onHashChangeBound);
  }

  stop(): void {
    if (!this.started || !this.win) return;
    this.started = false;
    this.win.removeEventListener('hashchange', this.onHashChangeBound);
  }

  private enqueue(rawHash: string, updateLocation: boolean): Promise<RouteMatch> {
    const next = this.queue.then(async () => {
      const parsed = parseHash(rawHash);
      const prevView = this.store.getState().view;
      if (prevView && prevView !== parsed.view) {
        abortRegistry.abortPrefix(`view:${prevView}:`);
      }

      if (updateLocation && this.win?.location) {
        const expected = `#${parsed.raw}`;
        if (this.win.location.hash !== expected) {
          this.dispatching = true;
          try {
            this.win.location.hash = expected;
          } finally {
            this.dispatching = false;
          }
        }
      }

      const viewGen = this.store.bumpViewGen(parsed.view);
      const match: RouteMatch = { ...parsed, viewGen };

      this.dispatching = true;
      try {
        for (const fn of this.handlers) {
          try {
            await fn(match);
          } catch {
            // 单监听器异常不阻塞路由串行链
          }
        }
      } finally {
        this.dispatching = false;
      }
      return match;
    });

    this.queue = next.catch(() => this.current());
    return next;
  }
}

export const router = new SerializedRouter();
export default router;
