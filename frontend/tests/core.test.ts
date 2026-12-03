import { describe, expect, it, vi } from 'vitest';

import { AbortRegistry, ApiError, getJSON, postJSON } from '../src/core/api';
import { escHtml } from '../src/core/dom';
import {
  createDraftGuard,
  DB_NAME,
  EMERG_PREFIX,
  makeArticleDraftKey,
  makeDesignDraftKey,
} from '../src/core/draft_guard';
import { parseHash, SerializedRouter } from '../src/core/router';
import { SseClient } from '../src/core/sse';
import { ReactiveStore } from '../src/core/store';

function createMemoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear() {
      map.clear();
    },
    getItem(key: string) {
      return map.has(key) ? (map.get(key) ?? null) : null;
    },
    key(index: number) {
      return Array.from(map.keys())[index] ?? null;
    },
    removeItem(key: string) {
      map.delete(key);
    },
    setItem(key: string, value: string) {
      map.set(key, String(value));
    },
  };
}

describe('TS Core: api.ts', () => {
  it('aborts superseded requests with the same key and prefix', () => {
    const reg = new AbortRegistry();
    const s1 = reg.acquire('view:article:load');
    const s2 = reg.acquire('view:article:load');
    expect(s1.aborted).toBe(true);
    expect(s2.aborted).toBe(false);

    const s3 = reg.acquire('view:article:annot');
    expect(reg.abortPrefix('view:article:')).toBe(2);
    expect(s2.aborted).toBe(true);
    expect(s3.aborted).toBe(true);
  });

  it('surfaces HTTP 409 conflict as ApiError with payload', async () => {
    const mockFetch = vi.fn(async () =>
      new Response(JSON.stringify({ ok: false, error: 'sha mismatch' }), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      }),
    ) as unknown as typeof fetch;

    await expect(
      postJSON('/api/article/apply', { scope: 'hunks' }, { fetchImpl: mockFetch }),
    ).rejects.toSatisfy((err: unknown) => err instanceof ApiError && err.status === 409);
  });

  it('parses successful JSON responses', async () => {
    const mockFetch = vi.fn(async () =>
      new Response(JSON.stringify({ ok: true, items: [1, 2] }), { status: 200 }),
    ) as unknown as typeof fetch;
    const data = await getJSON<{ ok: boolean; items: number[] }>('/api/articles', {
      fetchImpl: mockFetch,
    });
    expect(data.items).toEqual([1, 2]);
  });
});

describe('TS Core: store.ts & router.ts', () => {
  it('bumps viewGen and articleGen monotonically and notifies subscribers', () => {
    const store = new ReactiveStore();
    const seen: string[] = [];
    const unsub = store.subscribeKey('view', (v) => seen.push(v));

    expect(store.bumpViewGen('article')).toBe(1);
    expect(store.bumpArticleGen('2026-12/demo.md', 'abc')).toBe(1);
    expect(store.getState().articlePath).toBe('2026-12/demo.md');
    expect(seen).toEqual(['article']);
    unsub();
  });

  it('serializes navigation and parses query parameters', async () => {
    const parsed = parseHash('#article?path=demo.md&tab=diff');
    expect(parsed.view).toBe('article');
    expect(parsed.params.get('path')).toBe('demo.md');

    const store = new ReactiveStore();
    const router = new SerializedRouter(store, null);
    const order: string[] = [];
    router.onChange(async (m) => {
      order.push(`${m.view}:${m.viewGen}`);
    });

    await Promise.all([router.navigate('#article?path=a.md'), router.navigate('#design')]);
    expect(order).toEqual(['article:1', 'design:2']);
  });
});

describe('TS Core: draft_guard.ts (Q4 frozen contract)', () => {
  it('uses frozen DB_NAME, EMERG_PREFIX, and flushes shadow synchronously', async () => {
    expect(DB_NAME).toBe('musespiral_studio_drafts_v1');
    expect(EMERG_PREFIX).toBe('ms.draft.emerg.');
    expect(makeArticleDraftKey('root', 'a.md')).toBe('article:root:a.md');
    expect(makeDesignDraftKey('root', 'a.md', 'cover')).toBe('design:root:a.md:cover');

    const storage = createMemoryStorage();
    const guard = createDraftGuard({ indexedDB: null, localStorage: storage, window: null, document: null });

    let dirty = true;
    const key = makeArticleDraftKey('root', 'demo.md');
    const unreg = guard.register('article:cm6', {
      category: 'editor',
      label: 'demo.md',
      isDirty: () => dirty,
      flush: () => {
        guard.flushDraft(key, {
          key,
          kind: 'article',
          root: 'root',
          path: 'demo.md',
          content: '# Draft Content',
          baseHash: 'sha1',
          baseLength: 10,
        }, true);
      },
    });

    expect(guard.hasDirty()).toBe(true);
    guard.flushAll();

    const shadow = guard.readShadow(key);
    expect(shadow).not.toBeNull();
    expect(shadow?.content).toBe('# Draft Content');
    expect(shadow?.schemaVersion).toBe(1);

    const loaded = await guard.get(key);
    expect(loaded?.content).toBe('# Draft Content');

    await guard.remove(key);
    expect(guard.readShadow(key)).toBeNull();
    dirty = false;
    expect(guard.hasDirty()).toBe(false);
    unreg();
  });
});

describe('TS Core: sse.ts & dom.ts', () => {
  it('falls back to polling when EventSource is unavailable and resolves terminal waitForJob', async () => {
    const mockFetch = vi.fn(async () =>
      new Response(JSON.stringify({ job: { id: 'j1', status: 'done', result: { ok: true } } }), {
        status: 200,
      }),
    ) as unknown as typeof fetch;

    const client = new SseClient({ fetchImpl: mockFetch, fallbackPollMs: 60_000 });
    client.connect();
    expect(client.status()).toBe('polling_fallback');

    const job = await client.waitForJob('j1');
    expect(job.status).toBe('done');
    client.disconnect();
  });

  it('escapes HTML meta characters safely', () => {
    expect(escHtml('<script>"x"&\'y\'</script>')).toBe(
      '&lt;script&gt;&quot;x&quot;&amp;&#39;y&#39;&lt;/script&gt;',
    );
  });
});
