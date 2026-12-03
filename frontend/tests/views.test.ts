import { describe, expect, it, vi } from 'vitest';
import { distBridge } from '../src/main';
import {
  STUDIO_VIEWS,
  getViewDescriptor,
  listViewIds,
  loadFeedbackPanel,
  loadMultimodalPanel,
} from '../src/views/views_registry';

const EXPECTED_13_VIEWS = [
  'article',
  'books',
  'compose',
  'design',
  'insight',
  'material',
  'plugin-run',
  'plugins',
  'prompts',
  'publish',
  'reader',
  'settings',
  'sources',
];

function mockFetch(responseBody: Record<string, unknown> = { ok: true }) {
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    return new Response(JSON.stringify(responseBody), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as unknown as typeof fetch;
}

describe('B1-3 views registry & Wave 4/5 lazy triggers', () => {
  it('registers all 13 Studio views with stable hash & section contracts', () => {
    expect(distBridge.version).toBe('b1-3');
    expect(listViewIds().slice().sort()).toEqual(EXPECTED_13_VIEWS);
    for (const v of STUDIO_VIEWS) {
      expect(v.hash).toBe(`#${v.id}`);
      expect(v.sectionId).toBe(`view-${v.id}`);
      expect(getViewDescriptor(v.id)).toEqual(v);
    }
  });

  it('lazy-loads multimodal panel and sends confirm:true on Wave 4/5 write actions', async () => {
    const mod = await loadMultimodalPanel();
    const fetchImpl = mockFetch({ ok: true, citations: [], slides: [], exists: true });

    await mod.fetchCitations('2026-12/demo.md', { fetchImpl });
    expect((fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe(
      '/api/article/citations?article=2026-12%2Fdemo.md',
    );

    await mod.fetchEditorialLatest('2026-12/demo.md', { fetchImpl });
    expect((fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[1][0]).toBe(
      '/api/editorial/latest?article=2026-12%2Fdemo.md',
    );

    await mod.startEditorialReview('2026-12/demo.md', { roles: ['fact_checker'] }, { fetchImpl });
    const edCall = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[2];
    expect(edCall[0]).toBe('/api/action/editorial_review');
    expect(JSON.parse(String(edCall[1]?.body))).toMatchObject({
      confirm: true,
      article: '2026-12/demo.md',
      roles: ['fact_checker'],
    });

    await mod.resolveEditorialAnnotation('2026-12/demo.md', 'ann-1', 'accepted', { fetchImpl });
    const resCall = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[3];
    expect(resCall[0]).toBe('/api/editorial/resolve');
    expect(JSON.parse(String(resCall[1]?.body))).toMatchObject({
      confirm: true,
      article: '2026-12/demo.md',
      id: 'ann-1',
      resolution: 'accepted',
    });

    await mod.fetchXhsDeck('2026-12/demo.md', { fetchImpl });
    await mod.buildXhsDeck('2026-12/demo.md', { mode: 'deterministic' }, { fetchImpl });
    await mod.renderXhsDeck('2026-12/demo.md', { ratio: '3:4' }, { fetchImpl });
    await mod.renderXhsSlide('2026-12/demo.md', 's1', {}, { fetchImpl });

    await mod.fetchVideoStatus('2026-12/demo.md', { fetchImpl });
    await mod.startVideoRender('2026-12/demo.md', { ratio: '16:9' }, { fetchImpl });
    await mod.attachVideoToArticle('2026-12/demo.md', {}, { fetchImpl });

    const calls = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls;
    expect(calls[5][0]).toBe('/api/xhs_deck/build');
    expect(calls[6][0]).toBe('/api/xhs_deck/render');
    expect(calls[7][0]).toBe('/api/xhs_deck/render_slide');
    expect(calls[9][0]).toBe('/api/action/video_render');
    expect(calls[10][0]).toBe('/api/video/attach');
    for (const idx of [5, 6, 7, 9, 10]) {
      expect(JSON.parse(String(calls[idx][1]?.body)).confirm).toBe(true);
    }
  });

  it('lazy-loads feedback panel and posts confirm:true to /api/feedback/import', async () => {
    const mod = await loadFeedbackPanel();
    const fetchImpl = mockFetch({ ok: true, imported: 3 });

    const res = await mod.importAudienceFeedback(
      { text: '读者评论A\n读者评论B', platform: 'wechat', format: 'text' },
      { fetchImpl },
    );
    expect(res.ok).toBe(true);
    const [url, init] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/feedback/import');
    expect(JSON.parse(String(init?.body))).toMatchObject({
      confirm: true,
      platform: 'wechat',
      format: 'text',
    });
  });
});
