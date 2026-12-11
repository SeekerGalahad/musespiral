/**
 * BUG-B2-1①/②/③ **行为断言**（缺口 #23）：`ArticleWorkbench.applyAnnotationSuggestion`
 * 的真实请求体、乐观锁推进与回灌回调，取代 `tests/test_wave_b2_contracts.py` 里原先的
 * 裸源码子串断言（`'confirm: true' in fn`）。
 *
 * 为什么可行（此前判为不可行的边界已被打开）：本方法在 vitest node 环境**整条可达**——
 * `@codemirror/*`（`../editor/annotations` 的 `annotationToHunkPatch`）在 node 可导入
 * （先例 `tests/editor.test.ts`），`postJSON` 走 `globalThis.fetch`（可 `vi.stubGlobal`），
 * `showToast` 在无 window 时静默返回。故 confirm:true 携带、body_sha256 推进、409 不吞错、
 * 世代号守卫四支都能以真行为锁住，不必再读源码字符串。
 *
 * 隔离：零 DOM、零真实网络（fetch 全替身）、零计费。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ArticleWorkbench } from '../article_workbench';
import type { EditorialAnnotation } from '../../editor/annotations';
import type { DraftGuard } from '../../core/draft_guard';
import type { ReactiveStore } from '../../core/store';

type Internal = {
  activePath: string;
  activeBaseSha: string;
  lastSyncedBody: string;
};

const BASE_SHA = 'a'.repeat(64);

function makeWorkbench(onBodySynced?: (body: string, sha: string) => void) {
  const store = {
    gen: 7,
    getState() {
      return { articleGen: store.gen };
    },
    bumpArticleGen() {
      store.gen += 1;
      return store.gen;
    },
  };
  const guard = { remove: async (_k: string) => {}, refreshIndicator: () => {} };
  const wb = new ArticleWorkbench({
    store: store as unknown as ReactiveStore,
    guard: guard as unknown as DraftGuard,
    rootName: 'demo',
    onBodySynced,
  });
  const internal = wb as unknown as Internal;
  internal.activePath = 'demo.md';
  internal.activeBaseSha = BASE_SHA;
  return { wb, store, internal };
}

function logAnno(overrides: Record<string, unknown> = {}): EditorialAnnotation {
  return {
    id: 'a1',
    line_start: 3,
    line_end: 3,
    suggested_replacement: '改后的那一行',
    ...overrides,
  } as unknown as EditorialAnnotation;
}

function jsonResponse(status: number, body: Record<string, unknown>): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe('applyAnnotationSuggestion 真行为（BUG-B2-1①/②/③，#23）', () => {
  it('请求携带 confirm:true + editorial/hunks + base_sha256，并推进乐观锁与回灌正文', async () => {
    const synced: Array<[string, string]> = [];
    const { wb, internal } = makeWorkbench((b, s) => synced.push([b, s]));
    const calls: Array<[RequestInfo | URL, RequestInit | undefined]> = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (u: RequestInfo | URL, init?: RequestInit) => {
        calls.push([u, init]);
        return jsonResponse(200, { ok: true, body: '新正文', body_sha256: 'b'.repeat(64) });
      }),
    );

    const ok = await wb.applyAnnotationSuggestion(logAnno());
    expect(ok).toBe(true);
    // ① 真请求体：confirm:true 与 editorial/hunks 同处一个对象字面量
    expect(String(calls[0][0])).toBe('/api/article/apply');
    const sent = JSON.parse(String(calls[0][1]?.body)) as Record<string, unknown>;
    expect(sent).toMatchObject({
      confirm: true, article: 'demo.md', source: 'editorial', scope: 'hunks', base_sha256: BASE_SHA,
    });
    expect(sent.hunks).toHaveLength(1);
    expect((sent.hunks as Array<Record<string, unknown>>)[0]).toMatchObject({
      old_start: 2, old_end: 3, new_lines: ['改后的那一行'],
    });
    // ② 乐观锁推进 + ③ onBodySynced 回灌（classic CM5/textarea 据此同步）
    expect(internal.activeBaseSha).toBe('b'.repeat(64));
    expect(internal.lastSyncedBody).toBe('新正文');
    expect(synced).toEqual([['新正文', 'b'.repeat(64)]]);
  });

  it('409 乐观锁冲突：不静默覆写、不抛穿，返回 false', async () => {
    const { wb, internal } = makeWorkbench();
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(409, { ok: false, error: '正文已变更' })));
    const ok = await wb.applyAnnotationSuggestion(logAnno());
    expect(ok).toBe(false);
    // 未推进乐观锁、未回灌
    expect(internal.activeBaseSha).toBe(BASE_SHA);
    expect(internal.lastSyncedBody).toBe('');
  });

  it('提交期间切文章（世代号推进）→ 提交成功但不同步/不推进（Q2 守卫）', async () => {
    const synced: Array<[string, string]> = [];
    const { wb, store, internal } = makeWorkbench((b, s) => synced.push([b, s]));
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        store.gen += 1; // 请求在途期间用户切了文章
        return jsonResponse(200, { ok: true, body: 'X', body_sha256: 'c'.repeat(64) });
      }),
    );
    const ok = await wb.applyAnnotationSuggestion(logAnno());
    expect(ok).toBe(true);
    expect(internal.activeBaseSha).toBe(BASE_SHA); // 未推进
    expect(internal.lastSyncedBody).toBe(''); // 未回灌
    expect(synced).toEqual([]);
  });

  it('无 activePath 或无 suggested_replacement → 直接 false，零请求', async () => {
    const { wb, internal } = makeWorkbench();
    const spy = vi.fn();
    vi.stubGlobal('fetch', spy);
    internal.activePath = '';
    expect(await wb.applyAnnotationSuggestion(logAnno())).toBe(false);
    internal.activePath = 'demo.md';
    expect(await wb.applyAnnotationSuggestion(logAnno({ suggested_replacement: '' }))).toBe(false);
    expect(spy).not.toHaveBeenCalled();
  });
});
