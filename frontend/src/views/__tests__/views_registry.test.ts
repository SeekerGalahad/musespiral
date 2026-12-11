/**
 * B2-S3 `#compose` / `#publish` 懒加载入口（views_registry）——判例回归：
 *
 * ① `loadColumnComposeFocus(view)` 必须**每次调用都执行** `mountColumnFocus(view)`
 *    ——曾把 mount 塞进被记忆化的 promise 内部，第二次传另一 view 命中缓存 →
 *    该视图入口永不执行（`#publish` 就绪徽标永不挂载）；
 * ② `memoLoader` 装载失败即清缓存、下次重新装载（丢失的 chunk 可重取）。
 *
 * vitest node 环境、无 jsdom：`column_compose_focus` 用 mock 提供可观察的 mount。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { memoLoader } from '../views_registry';

const h = vi.hoisted(() => ({ mount: vi.fn() }));

vi.mock('../column_compose_focus', () => ({ mountColumnFocus: h.mount }));

const freshRegistry = async (): Promise<typeof import('../views_registry')> => {
  vi.resetModules();
  return import('../views_registry');
};

describe('loadColumnComposeFocus：挂载在被缓存 promise 之外（#12）', () => {
  beforeEach(() => h.mount.mockClear());

  it('逐次传入不同 view 都执行一次 mount（不被缓存吞掉）', async () => {
    const reg = await freshRegistry();
    await reg.loadColumnComposeFocus('compose');
    await reg.loadColumnComposeFocus('publish');
    await reg.loadColumnComposeFocus('compose');
    expect(h.mount.mock.calls.map((c) => c[0])).toEqual(['compose', 'publish', 'compose']);
  });

  it('第二次传另一 view 仍执行（坏在旧实现：直接返回旧 promise）', async () => {
    const reg = await freshRegistry();
    await reg.loadColumnComposeFocus('compose');
    const before = h.mount.mock.calls.length;
    await reg.loadColumnComposeFocus('publish');
    expect(h.mount.mock.calls.length).toBe(before + 1);
    expect(h.mount).toHaveBeenLastCalledWith('publish');
  });
});

describe('memoLoader：失败清缓存、成功不重复（#15）', () => {
  it('装载失败清缓存 → 下次重新装载（可重试）', async () => {
    let calls = 0;
    const load = vi.fn(() => {
      calls += 1;
      return calls === 1 ? Promise.reject(new Error('boom')) : Promise.resolve('ok');
    });
    const memoized = memoLoader(load);
    await expect(memoized()).rejects.toThrow('boom');
    await expect(memoized()).resolves.toBe('ok');
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('装载成功即缓存 → 不重复装载', async () => {
    const load = vi.fn(() => Promise.resolve('ok'));
    const memoized = memoLoader(load);
    await memoized();
    await memoized();
    expect(load).toHaveBeenCalledTimes(1);
  });
});
