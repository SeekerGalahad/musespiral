/**
 * B1-2 轻量响应式 Store（单一事实源，Doc 02 §1.2 / §4 Q1 & Q2）。
 *
 * - 全局 UI 态（当前视图、文章路径、viewGen / articleGen 世代号、SSE 连接态、
 *   活跃任务列表、3 栏工作台折叠态）由本模块唯一持有；
 * - 编辑器正文文本归 CM6 EditorState.doc 唯一持有，不在此复制第二份正文。
 */

import type { SseStatus } from './sse';

export interface ActiveJobSummary {
  id: string;
  kind?: string;
  status: string;
  phase?: string;
}

export interface StudioState {
  view: string;
  viewGen: number;
  articlePath: string;
  articleGen: number;
  articleBaseSha: string;
  sseStatus: SseStatus;
  activeJobs: ActiveJobSummary[];
  leftOpen: boolean;
  rightOpen: boolean;
  rightTab: string;
}

export type StoreListener = (
  next: Readonly<StudioState>,
  changedKeys: ReadonlySet<keyof StudioState>,
) => void;

const INITIAL_STATE: StudioState = {
  view: 'publish',
  viewGen: 0,
  articlePath: '',
  articleGen: 0,
  articleBaseSha: '',
  sseStatus: 'reconnecting',
  activeJobs: [],
  leftOpen: true,
  rightOpen: true,
  rightTab: 'preview',
};

export class ReactiveStore {
  private state: StudioState;
  private readonly listeners = new Set<StoreListener>();

  constructor(initial: Partial<StudioState> = {}) {
    this.state = { ...INITIAL_STATE, ...initial };
  }

  getState(): Readonly<StudioState> {
    return this.state;
  }

  setState(patch: Partial<StudioState>): Readonly<StudioState> {
    const changed = new Set<keyof StudioState>();
    const next: StudioState = { ...this.state };
    for (const key of Object.keys(patch) as Array<keyof StudioState>) {
      const value = patch[key];
      if (value !== undefined && !Object.is(this.state[key], value)) {
        (next as unknown as Record<string, unknown>)[key] = value;
        changed.add(key);
      }
    }
    if (changed.size === 0) {
      return this.state;
    }
    this.state = next;
    for (const fn of this.listeners) {
      try {
        fn(this.state, changed);
      } catch {
        // 单订阅方异常不阻断状态广播
      }
    }
    return this.state;
  }

  bumpViewGen(view: string): number {
    const nextGen = this.state.viewGen + 1;
    this.setState({ view, viewGen: nextGen });
    return nextGen;
  }

  bumpArticleGen(articlePath: string, baseSha = ''): number {
    const nextGen = this.state.articleGen + 1;
    this.setState({
      articlePath,
      articleGen: nextGen,
      articleBaseSha: baseSha,
    });
    return nextGen;
  }

  subscribe(fn: StoreListener): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  subscribeKey<K extends keyof StudioState>(
    key: K,
    fn: (value: StudioState[K], state: Readonly<StudioState>) => void,
  ): () => void {
    return this.subscribe((state, changed) => {
      if (changed.has(key)) {
        fn(state[key], state);
      }
    });
  }

  reset(initial: Partial<StudioState> = {}): void {
    this.state = { ...INITIAL_STATE, ...initial };
  }
}

export const studioStore = new ReactiveStore();
export default studioStore;
