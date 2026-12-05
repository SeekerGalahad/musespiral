import { describe, expect, it, vi } from 'vitest';
import { distBridge } from '../src/main';
import {
  STUDIO_VIEWS,
  getViewDescriptor,
  listViewIds,
  loadBookDesk,
  loadFeedbackPanel,
  loadMultimodalPanel,
} from '../src/views/views_registry';

const EXPECTED_14_VIEWS = [
  'article',
  'book',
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
  it('registers all 14 Studio views with stable hash & section contracts', () => {
    expect(distBridge.version).toBe('b1-3');
    expect(listViewIds().slice().sort()).toEqual(EXPECTED_14_VIEWS);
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

describe('0.9.1 编审载荷 / 来源披露 / 媒体地址修复', () => {
  it('normalizeEditorial 读后端嵌套形态（editorial 子对象）', async () => {
    const mod = await loadMultimodalPanel();
    // 真实记录形态：annotations / slop_score / role_status 都在 editorial 里。
    // 0.9.0 按顶层读 → 批注恒为空、界面谎报「本轮编审未发现问题」。
    const payload = {
      ok: true,
      exists: true,
      stale: false,
      current_body_sha256: 'abc',
      editorial: {
        annotations: [
          { id: 'a1', role: 'style_editor', line_start: 3, line_end: 3, comment: '口语化' },
        ],
        slop_score: 42,
        role_status: { style_editor: { status: 'done', source: 'deterministic', count: 1 } },
      },
    };
    const ed = mod.normalizeEditorial(payload);
    expect(ed.annotations.map((a) => a.id)).toEqual(['a1']);
    expect(ed.slopScore).toBe(42);
    expect(Object.keys(ed.roleStatus)).toEqual(['style_editor']);
    // 顶层平铺形态仍兼容；空载荷不炸
    expect(mod.normalizeEditorial({ ok: true, annotations: [], slop_score: null }).slopScore).toBeNull();
    expect(mod.normalizeEditorial(null).annotations).toEqual([]);
  });

  it('summarizeEditorialRun 披露规则检查 / 未走 AI', async () => {
    const mod = await loadMultimodalPanel();
    const degraded = mod.summarizeEditorialRun({
      fact_checker: { status: 'done', source: 'deterministic', count: 0 },
      devils_advocate: { status: 'skipped_no_ai', source: 'none', count: 0 },
      style_editor: { status: 'done', source: 'deterministic', count: 1 },
    });
    expect(degraded.degraded).toBe(true);
    expect(degraded.label).toContain('规则检查');
    expect(degraded.label).toContain('未走 AI');
    expect(degraded.text).not.toContain('对抗编审已完成');

    const real = mod.summarizeEditorialRun({
      style_editor: { status: 'done', source: 'llm', count: 2 },
    });
    expect(real.degraded).toBe(false);
    expect(real.text).toContain('对抗编审已完成');
    expect(mod.summarizeEditorialRun({}).degraded).toBe(false);
  });

  it('mediaUrl 走 /media/<rel>（含中文与子目录）', async () => {
    const mod = await loadMultimodalPanel();
    expect(mod.mediaUrl('2026-12/demo.xhs_deck/slides/s01.png')).toBe(
      '/media/2026-12/demo.xhs_deck/slides/s01.png',
    );
    expect(mod.mediaUrl('素材/讲解视频.mp4')).toBe(
      `/media/${encodeURIComponent('素材')}/${encodeURIComponent('讲解视频.mp4')}`,
    );
    expect(mod.mediaUrl('/leading/slash.mp4')).toBe('/media/leading/slash.mp4');
  });
});

describe('Tier C F0 #book registry & lazy loader', () => {
  it('registers the book view (transform group, lazy chunk contract)', () => {
    const v = getViewDescriptor('book');
    expect(v).toBeDefined();
    expect(v?.hash).toBe('#book');
    expect(v?.sectionId).toBe('view-book');
    expect(v?.group).toBe('transform');
    expect(v?.esmFeatures).toContain('draft-guard');
    expect(v?.esmFeatures).toContain('sse-jobs');
  });

  it('exposes loadBookDesk through the dist bridge (cached promise)', async () => {
    expect(typeof distBridge.loadBookDesk).toBe('function');
    expect(typeof distBridge.views.loadBookDesk).toBe('function');
    const mod = await loadBookDesk();
    expect(typeof mod.mountBookDesk).toBe('function');
    expect(typeof mod.parseBookRoute).toBe('function');
    const again = await loadBookDesk();
    expect(again).toBe(mod);
  });
});

