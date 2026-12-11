/**
 * B1-S2 CM6 光标 → 跨场防抖调度器（Wave B-1 §3.5.2；book_desk 接线的纯逻辑内核）。
 *
 * vitest 为 node 环境、无 jsdom——只测纯调度逻辑（跨场才排程、同场/空档取消、
 * 冷却后只回调一次、cancel 生效）；真实 EditorView 的光标事件由 §八走查覆盖。
 *
 * 硬性点：光标频繁移动**不得**引发请求风暴——调度器把「每次移动」塌缩为
 * 「仅跨场且停顿 500ms 后回调一次」，然后由 book_desk 触发一次 loadContext。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  SCENE_SWITCH_DEBOUNCE_MS,
  createSceneSwitchScheduler,
  type SceneSwitchScheduler,
  type SceneSpanView,
} from '../src/views/book_surfacing';

function scene(sid: string, start: number, end: number): SceneSpanView {
  return { sid, start_line: start, end_line: end, attrs: {} };
}

const SCENES: SceneSpanView[] = [scene('s01', 1, 5), scene('s02', 6, 12), scene('s03', 20, 30)];

describe('createSceneSwitchScheduler（500ms 跨场防抖）', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  function build(cur: { sid: string }, switched: string[]): SceneSwitchScheduler {
    return createSceneSwitchScheduler({
      getScenes: () => SCENES,
      getCurrentSid: () => cur.sid,
      onSwitch: (sid) => switched.push(sid),
    });
  }

  it('does not schedule when the cursor stays inside the current scene', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(2);
    s.onCursorLine(4);
    expect(s.pending()).toBe(false);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS + 10);
    expect(switched).toEqual([]);
  });

  it('does not schedule when the line falls in a gap or outside all spans', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(13); // s02 与 s03 之间的空档
    s.onCursorLine(99);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS + 10);
    expect(switched).toEqual([]);
  });

  it('switches once the debounce elapses after crossing into another scene', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(9); // 命中 s02
    expect(s.pending()).toBe(true);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS - 1);
    expect(switched).toEqual([]); // 未到冷却不触发
    vi.advanceTimersByTime(1);
    expect(switched).toEqual(['s02']);
  });

  it('collapses rapid cross-scene movement into a single trailing switch (no request storm)', () => {
    // 模拟作者快速滚动：在 s01→s02→s03 之间连续跨越
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(9); // → s02（排程）
    vi.advanceTimersByTime(200);
    s.onCursorLine(25); // → s03（重置计时器）
    vi.advanceTimersByTime(200);
    s.onCursorLine(8); // → s02（再次重置）
    vi.advanceTimersByTime(200);
    expect(switched).toEqual([]);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS);
    expect(switched).toEqual(['s02']); // 仅最后一次落点触发一次
  });

  it('cancels a pending switch when the cursor returns to the current scene', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(9); // 排程 s02
    expect(s.pending()).toBe(true);
    s.onCursorLine(3); // 回到 s01 → 取消
    expect(s.pending()).toBe(false);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS + 10);
    expect(switched).toEqual([]);
  });

  it('cancel() drops a pending switch (chapter switch / destroy)', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = build(cur, switched);
    s.onCursorLine(25); // 排程 s03
    s.cancel();
    expect(s.pending()).toBe(false);
    vi.advanceTimersByTime(SCENE_SWITCH_DEBOUNCE_MS + 10);
    expect(switched).toEqual([]);
  });

  it('honours a custom delay override', () => {
    const cur = { sid: 's01' };
    const switched: string[] = [];
    const s = createSceneSwitchScheduler({
      getScenes: () => SCENES,
      getCurrentSid: () => cur.sid,
      onSwitch: (sid) => switched.push(sid),
      delayMs: 100,
    });
    s.onCursorLine(9);
    vi.advanceTimersByTime(99);
    expect(switched).toEqual([]);
    vi.advanceTimersByTime(1);
    expect(switched).toEqual(['s02']);
  });
});
