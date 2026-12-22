import { describe, expect, it, vi } from 'vitest';
import {
  DERIVATIVE_CARRIERS,
  formatCarrierDetail,
  renderDerivativesBar,
} from '../src/views/publish/derivatives_bar';
import {
  collectPodcastTurns,
  renderPodcastScriptEditor,
} from '../src/views/publish/podcast_editor';
import { copyArticleRichHtml } from '../src/views/publish/rich_copy';
import { renderChapterHealthHtml } from '../src/views/book_health_check';

describe('Phase 5B UI components (pure Node)', () => {
  it('renders 5-carrier derivatives bar with none/synced/stale states', () => {
    expect(DERIVATIVE_CARRIERS.map((c) => c.key)).toEqual([
      'essay',
      'xhs',
      'podcast',
      'video',
      'pack',
    ]);
    const html = renderDerivativesBar('articles/demo.md', {
      essay: { status: 'synced' },
      xhs: { status: 'stale', slides_n: 8 },
      podcast: { status: 'synced', duration_s: 120 },
      video: { status: 'none' },
      pack: { status: 'synced', platforms: ['zhihu', 'juejin'] },
    });
    expect(html).toContain('data-deriv-carrier="essay"');
    expect(html).toContain('data-deriv-carrier="xhs"');
    expect(html).toContain('is-synced');
    expect(html).toContain('is-stale');
    expect(html).toContain('is-none');
    expect(formatCarrierDetail('xhs', { status: 'stale', slides_n: 8 })).toContain('8 张图卡');
    expect(formatCarrierDetail('pack', { status: 'synced', platforms: ['zhihu', 'juejin'] })).toContain(
      'zhihu/juejin',
    );
  });

  it('renders podcast script editor and collects normalized turns', () => {
    const html = renderPodcastScriptEditor([
      { speaker: 'host', text: '开场白 <script>', pause_ms: 350 },
      { speaker: 'guest', text: '追问一句', pause_ms: 500 },
    ]);
    expect(html).toContain('共 <b>2</b> 轮对谈');
    expect(html).toContain('&lt;script&gt;');
    expect(html).not.toContain('<script>');

    // Minimal ParentNode stub for collectPodcastTurns
    const makeRow = (speaker: string, text: string, pause: string) => ({
      querySelector: (sel: string) => {
        if (sel === '[data-pod-speaker]') return { value: speaker };
        if (sel === '[data-pod-text]') return { value: text };
        if (sel === '[data-pod-pause]') return { value: pause };
        return null;
      },
    });
    const rootStub = {
      querySelectorAll: () => [
        makeRow('host', '  修改后的开场白  ', '400'),
        makeRow('guest', '   ', '300'), // empty turn filtered out
        makeRow('guest', '追问', '9999'), // clamped to 3000
      ],
    } as unknown as ParentNode;

    expect(collectPodcastTurns(rootStub)).toEqual([
      { speaker: 'host', text: '修改后的开场白', pause_ms: 400 },
      { speaker: 'guest', text: '追问', pause_ms: 3000 },
    ]);
  });

  it('copies article rich html via /api/article/html using ClipboardItem', async () => {
    const writeMock = vi.fn().mockResolvedValue(undefined);
    class FakeClipboardItem {
      data: Record<string, Blob>;
      constructor(data: Record<string, Blob>) {
        this.data = data;
      }
    }
    vi.stubGlobal('ClipboardItem', FakeClipboardItem);
    vi.stubGlobal('navigator', { clipboard: { write: writeMock } });
    vi.stubGlobal('document', {
      createElement: () => ({ innerHTML: '', innerText: '标题 正文', textContent: '标题 正文' }),
      getElementById: () => null,
    });

    const fakeFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '<section><h1>标题</h1><p>正文</p></section>',
    } as unknown as Response);

    const ok = await copyArticleRichHtml('articles/demo.md', fakeFetch);
    expect(ok).toBe(true);
    expect(fakeFetch).toHaveBeenCalledWith('/api/article/html?path=articles%2Fdemo.md');
    expect(writeMock).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });

  it('renders chapter health drawer content with XSS escaping', () => {
    const html = renderChapterHealthHtml({
      consistency_alerts: [
        {
          entity_name: '<script>x</script>',
          kind: 'deceased_reappear',
          severity: 'warn',
          message: '设定冲突提示',
        },
      ],
      hook_reminders: [
        {
          id: 'h1',
          title: '古镜伏笔',
          status: 'open',
          overdue_chapters: 8,
          mentioned_in_chapter: true,
          severity: 'warn',
        },
      ],
      new_entities: [{ name: '沈清歌', count: 3, sample: '沈清歌说道' }],
      summary: { healthy: false },
    });
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;script&gt;x&lt;/script&gt;');
    expect(html).toContain('古镜伏笔');
    expect(html).toContain('沈清歌');
  });
});
