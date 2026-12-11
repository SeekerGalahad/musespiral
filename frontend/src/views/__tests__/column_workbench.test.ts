/**
 * B2-S2 纯函数与状态机（WaveB2 §3.5.2–3.5.3 / §四 B2-S2 测试卡）。
 *
 * vitest node 环境、无 jsdom——只测纯函数与适配器对「假编辑器世界」的读写，
 * 三栏 DOM 由 §八 走查清单覆盖（同 book_patch_drawer.test.ts 的纪律）。
 *
 * 口径对齐后端：
 * - `requestSlopCheck` ↔ POST /api/article/slop-check（editor_context_service.slop_check_buffer：
 *   score / grade / threshold / hits[{line,term,category,snippet}] / banned_hits[{line,word}]）
 * - `acceptedPatchPayload` ↔ article_apply.apply_hunks（0-based 半开、升序不重叠、非空）
 * - `mergeAcceptedHunks` ↔ 同一拼接语义（保留末尾换行，脏态「写入编辑器」出口）
 * - `buildCitationPool` ↔ citation_service.resolve_article_citations + meta.sources
 * - `ArticleEditorAdapter` ↔ §2.2 风险 2 缓解：写回同步 CM6 + CM5 + EA.value
 */
import { describe, expect, it, vi } from 'vitest';

import {
  ArticleEditorAdapter,
  FOCUS_GROUPS,
  advanceDiskBaseline,
  annotateOneBody,
  acceptedPatchPayload,
  applyHunksToDisk,
  applyInlineEdit,
  currentArticlePath,
  enrichEditorAiBody,
  groupForTab,
  hitLines,
  isDirtyBuffer,
  mergeAcceptedHunks,
  perHunkRoute,
  readEditorWorld,
  installEditorAiContextBridge,
  generationGuard,
  requestSlopCheck,
  slopPillText,
  type Cm5Handle,
  type EditorWorld,
  type HunkView,
} from '../column_workbench';
import {
  buildCitationPool,
  citationCardHtml,
  createPopoverHover,
  fmtTimestamp,
  insertCitationToken,
  isSafeExternalUrl,
  parseCitationToken,
  tokenAtOffset,
  trayMaterialIds,
  viewportCoords,
} from '../column_citations';
import { shouldReportSlopError } from '../column_workbench_panels';
import { articleWorkbench } from '../article_workbench';
import type { ResolvedCitationItem } from '../multimodal_panel';
import {
  DEFAULT_PERSONA_ID,
  LOW_FREQ_DETAILS,
  composeModeOf,
  editorialHref,
  mountColumnFocus,
  personaOptions,
  shouldCollapseLowFreq,
} from '../column_compose_focus';
import { pathFromHash, readinessBadgeHtml, readinessOf } from '../column_publish_readiness';
import { studioStore } from '../../core/store';

type FetchFn = typeof fetch;
type Calls = Array<[RequestInfo | URL, RequestInit | undefined]>;

function mockFetch(body: Record<string, unknown> = { ok: true }, status = 200): FetchFn {
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  ) as unknown as FetchFn;
}

const callsOf = (fetchImpl: FetchFn): Calls =>
  (fetchImpl as unknown as { mock: { calls: Calls } }).mock.calls;

const sentBody = (fetchImpl: FetchFn, i = 0): Record<string, unknown> =>
  JSON.parse(String(callsOf(fetchImpl)[i]?.[1]?.body ?? '{}')) as Record<string, unknown>;

/** 无 DOM 的 textarea 桩（node 测试环境没有 document）。 */
function fakeTextarea(value: string): HTMLTextAreaElement {
  return {
    value,
    selectionStart: value.length,
    selectionEnd: value.length,
    dispatchEvent: () => true,
  } as unknown as HTMLTextAreaElement;
}

function fakeCm5(initial: string): Cm5Handle & { value: string } {
  const h = {
    value: initial,
    getValue: () => h.value,
    setValue: (t: string) => {
      h.value = t;
    },
    replaceSelection: (t: string) => {
      h.value += t;
    },
    setCursor: () => undefined,
    scrollIntoView: () => undefined,
    lastLine: () => h.value.split('\n').length - 1,
  };
  return h;
}

type FakeCm5 = ReturnType<typeof fakeCm5>;

interface FakeWorld {
  textarea: HTMLTextAreaElement | null;
  cm5: FakeCm5 | null;
  cm6: EditorWorld['cm6'];
  markDirty?: (text: string) => void;
  dirtyCalls: string[];
  cm6Value: { text: string };
}

function fakeWorld(over: Partial<FakeWorld> = {}): FakeWorld {
  const dirtyCalls: string[] = [];
  const cm6Value = { text: 'CM6 正文' };
  return {
    textarea: fakeTextarea('textarea 正文'),
    cm5: fakeCm5('CM5 正文'),
    cm6: {
      getValue: () => cm6Value.text,
      setValueExternal: (t: string) => {
        cm6Value.text = t;
      },
      insertAtCursor: (t: string) => {
        cm6Value.text += t;
      },
      jumpToLine: () => undefined,
    },
    markDirty: (t: string) => dirtyCalls.push(t),
    dirtyCalls,
    cm6Value,
    ...over,
  };
}

describe('ArticleEditorAdapter（§2.2 风险 2：CM5/CM6/textarea 不撕裂）', () => {
  it('读优先 CM6 → CM5 → textarea', () => {
    expect(new ArticleEditorAdapter(fakeWorld()).getValue()).toBe('CM6 正文');
    expect(new ArticleEditorAdapter(fakeWorld({ cm6: null })).getValue()).toBe('CM5 正文');
    expect(new ArticleEditorAdapter(fakeWorld({ cm6: null, cm5: null })).getValue()).toBe('textarea 正文');
  });

  it('setValue 写全三侧，干净写不标脏', () => {
    const w = fakeWorld();
    new ArticleEditorAdapter(w).setValue('统一正文');
    expect(w.cm6Value.text).toBe('统一正文');
    expect((w.cm5 as FakeCm5).value).toBe('统一正文');
    expect(w.textarea?.value).toBe('统一正文');
    expect(w.dirtyCalls).toHaveLength(0);
  });

  it('setValue({markDirty:true}) 同步标脏（用户可见改动待 ⌘S）', () => {
    const w = fakeWorld();
    new ArticleEditorAdapter(w).setValue('改后正文', { markDirty: true });
    expect(w.dirtyCalls).toEqual(['改后正文']);
  });

  it('insertAtCursor 在 CM6 挂载时把快照回灌 CM5 与 textarea', () => {
    const w = fakeWorld();
    expect(new ArticleEditorAdapter(w).insertAtCursor('[@m1]')).toBe(true);
    expect(w.cm6Value.text).toBe('CM6 正文[@m1]');
    expect((w.cm5 as FakeCm5).value).toBe('CM6 正文[@m1]');
    expect(w.textarea?.value).toBe('CM6 正文[@m1]');
  });

  it('无 CM6 时走 CM5 replaceSelection；只余 textarea 时拼到光标处', () => {
    const cm5World = fakeWorld({ cm6: null });
    expect(new ArticleEditorAdapter(cm5World).insertAtCursor('[@m2]')).toBe(true);
    expect((cm5World.cm5 as FakeCm5).value).toBe('CM5 正文[@m2]');

    const taWorld = fakeWorld({ cm6: null, cm5: null });
    const ta = fakeTextarea('ab');
    ta.selectionStart = 1;
    ta.selectionEnd = 1;
    taWorld.textarea = ta;
    expect(new ArticleEditorAdapter(taWorld).insertAtCursor('X')).toBe(true);
    expect(ta.value).toBe('aXb');
  });

  it('三形态全缺时返回 false（不谎报成功）', () => {
    const w = fakeWorld({ cm6: null, cm5: null, textarea: null });
    expect(new ArticleEditorAdapter(w).insertAtCursor('[@x]')).toBe(false);
    expect(new ArticleEditorAdapter(w).jumpToLine(3)).toBe(false);
  });

  it('jumpToLine 走 CM5 时钳制到 lastLine（越界不崩）', () => {
    const w = fakeWorld({ cm6: null });
    expect(new ArticleEditorAdapter(w).jumpToLine(999)).toBe(true);
    expect((w.cm5 as FakeCm5).value).toBe('CM5 正文');
  });
});

describe('generationGuard（切换文章作废旧异步回包，Q2）', () => {
  it('仅当传入世代号等于当前 articleGen 才放行', () => {
    const before = studioStore.getState().articleGen;
    expect(generationGuard(before)).toBe(true);
    expect(generationGuard(before + 1)).toBe(false);
    const next = studioStore.bumpArticleGen('/tmp/switch.md');
    expect(next).toBe(before + 1);
    expect(generationGuard(before)).toBe(false); // 旧世代作废：面板丢弃过时回包
    expect(generationGuard(next)).toBe(true);
    studioStore.reset({ articleGen: before }); // 复原单例，避免污染其他用例
  });
});

describe('4 组聚焦条与原 10-Tab 的映射', () => {
  it('恰 4 组，且各自落到 article.html 已存在的 data-tab', () => {
    expect(FOCUS_GROUPS.map((g) => g.id)).toEqual(['editorial', 'preview', 'citations', 'quality']);
    const existing = ['edit', 'preview', 'checks', 'diff', 'review', 'variants', 'versions', 'editorial', 'multimodal', 'actions'];
    for (const g of FOCUS_GROUPS) expect(existing).toContain(g.tab);
  });

  it('groupForTab 覆盖原 10-Tab 分组，未知 tab → null', () => {
    expect(groupForTab('editorial')).toBe('editorial');
    expect(groupForTab('diff')).toBe('editorial');
    expect(groupForTab('preview')).toBe('preview');
    expect(groupForTab('variants')).toBe('preview');
    expect(groupForTab('review')).toBe('preview');
    expect(groupForTab('edit')).toBe('citations');
    for (const t of ['checks', 'actions', 'versions', 'multimodal']) expect(groupForTab(t)).toBe('quality');
    expect(groupForTab('nonexistent')).toBeNull();
    expect(groupForTab('')).toBeNull();
  });

  it('currentArticlePath 在无 classic state 时回落 store（不抛）', () => {
    expect(typeof currentArticlePath()).toBe('string');
  });
});

describe('实时 Slop 仪表盘（POST /api/article/slop-check）', () => {
  it('载荷带 confirm:true 与正文；响应按后端形状归一（脏行剔除）', async () => {
    const fetchImpl = mockFetch({
      ok: true, score: 72, grade: 'SLOP', threshold: 60,
      hits: [{ line: 3, term: '赋能', category: 'blacklist', snippet: '赋能生态' }, { line: 0, term: '坏行', category: 'x' }],
      banned_hits: [{ line: 9, word: '顶尖' }],
    });
    const report = await requestSlopCheck('正文', '2026-12/demo.md', { fetchImpl });
    expect(report.grade).toBe('SLOP');
    expect(report.score).toBe(72);
    expect(report.hits.map((h) => h.line)).toEqual([3]);
    expect(report.banned).toEqual([{ line: 9, word: '顶尖' }]);
    expect(callsOf(fetchImpl)[0][0]).toBe('/api/article/slop-check');
    expect(sentBody(fetchImpl)).toMatchObject({ confirm: true, article: '2026-12/demo.md', content: '正文' });
  });

  it('grade 越界回落 CLEAN；hitLines 去重升序；slopPillText 两态', async () => {
    const fetchImpl = mockFetch({ ok: true, score: 5, grade: 'weird', hits: [{ line: 2 }, { line: 2 }], banned_hits: [{ line: 1 }] });
    const report = await requestSlopCheck('x', '', { fetchImpl });
    expect(report.grade).toBe('CLEAN');
    expect(hitLines(report)).toEqual([1, 2]);
    expect(slopPillText(report)).toBe('Slop 5');
    expect(slopPillText(null)).toBe('Slop 检测');
    expect(sentBody(fetchImpl).article).toBeUndefined();
  });
});

const hunk = (over: Partial<HunkView> = {}): HunkView => ({
  index: 0, kind: 'replace', oldStart: 1, oldEnd: 2, newLines: ['新行'], status: 'pending', ...over,
});

describe('Per-Hunk 行内微调与脏态分流', () => {
  it('applyInlineEdit 整块替换、末尾换行不产生空行、置 accepted', () => {
    const edited = applyInlineEdit(hunk(), 'a\nb\n');
    expect(edited.newLines).toEqual(['a', 'b']);
    expect(edited.status).toBe('accepted');
    expect(edited.oldStart).toBe(1);
    expect(applyInlineEdit(hunk(), '单行').newLines).toEqual(['单行']);
  });

  it('acceptedPatchPayload 只收 accepted、升序、重叠即抛', () => {
    expect(acceptedPatchPayload([
      hunk({ index: 1, oldStart: 5, oldEnd: 6, status: 'accepted' }),
      hunk({ index: 0, oldStart: 1, oldEnd: 2, status: 'accepted' }),
      hunk({ index: 2, oldStart: 8, oldEnd: 9, status: 'rejected' }),
    ])).toEqual([
      { old_start: 1, old_end: 2, new_lines: ['新行'] },
      { old_start: 5, old_end: 6, new_lines: ['新行'] },
    ]);
    expect(() => acceptedPatchPayload([
      hunk({ index: 0, oldStart: 1, oldEnd: 4, status: 'accepted' }),
      hunk({ index: 1, oldStart: 3, oldEnd: 5, status: 'accepted' }),
    ])).toThrow(/重叠/);
    expect(acceptedPatchPayload([])).toEqual([]);
  });

  it('mergeAcceptedHunks 按块拼接并保留末尾换行', () => {
    const merged = mergeAcceptedHunks('l0\nl1\nl2\nl3\n', [
      hunk({ index: 0, oldStart: 1, oldEnd: 2, newLines: ['X'], status: 'accepted' }),
      hunk({ index: 1, oldStart: 3, oldEnd: 3, newLines: ['Y'], status: 'accepted' }),
    ]);
    expect(merged).toBe('l0\nX\nl2\nY\nl3\n');
    expect(mergeAcceptedHunks('原样', [])).toBe('原样');
  });

  it('perHunkRoute：脏态 → 编辑器；陈旧 → 引导重算（不盲写）；干净且有采纳 → 落盘', () => {
    expect(perHunkRoute({ saveSt: 'dirty', accepted: 3 })).toBe('editor');
    expect(perHunkRoute({ saveSt: 'saving', accepted: 3 })).toBe('editor');
    // stale 优先于脏态：行号已失效，脏态写编辑器同样是写错位置 → 一致要求重算
    expect(perHunkRoute({ saveSt: 'saved', accepted: 2, stale: true })).toBe('recompute');
    expect(perHunkRoute({ saveSt: 'dirty', accepted: 2, stale: true })).toBe('recompute');
    expect(perHunkRoute({ saveSt: 'saved', accepted: 0 })).toBe('editor');
    expect(perHunkRoute({ saveSt: 'saved', accepted: 2 })).toBe('disk');
    expect(isDirtyBuffer('dirty')).toBe(true);
    expect(isDirtyBuffer('saving')).toBe(true);
    expect(isDirtyBuffer('saved')).toBe(false);
    expect(isDirtyBuffer(undefined)).toBe(false);
  });

  it('applyHunksToDisk：无采纳直接抛；base_sha256 现算；409 不吞', async () => {
    await expect(applyHunksToDisk({ article: 'a.md', hunks: [] })).rejects.toThrow(/至少采纳/);

    const okFetch = mockFetch({ ok: true, applied: 1, body: '新正文', body_sha256: 'sha-new' });
    const res = await applyHunksToDisk({
      article: 'a.md', baseText: '旧\n正文\n', hunks: [hunk({ status: 'accepted' })], fetchImpl: okFetch,
    });
    expect(res).toEqual({ applied: 1, body: '新正文', bodySha: 'sha-new' });
    const body = sentBody(okFetch);
    expect(body).toMatchObject({ confirm: true, article: 'a.md', scope: 'hunks', source: 'annotated' });
    expect(String(body.base_sha256)).toMatch(/^[0-9a-f]{64}$/);

    const conflict = mockFetch({ ok: false, error: '正文已被修改' }, 409);
    await expect(applyHunksToDisk({
      article: 'a.md', hunks: [hunk({ status: 'accepted' })], fetchImpl: conflict,
    })).rejects.toMatchObject({ status: 409 });
  });
});

describe('单条批注改写请求体', () => {
  it('带 annotation_ids 子集 + overwrite:true + confirm:true', () => {
    expect(annotateOneBody('a.md', 'ann-7')).toEqual({
      confirm: true, article: 'a.md', annotation_ids: ['ann-7'], overwrite: true,
    });
  });
});

describe('编辑器 AI 语境桥（ai-action / ghost-write 透传 article）', () => {
  it('只对两条 AI 端点、只在缺 article 时补', () => {
    expect(enrichEditorAiBody('/api/editor/ai-action', JSON.stringify({ confirm: true, text: 'x' }), 'a.md'))
      .toBe(JSON.stringify({ confirm: true, text: 'x', article: 'a.md' }));
    expect(enrichEditorAiBody('/api/editor/ghost-write', JSON.stringify({ doc: 'd' }), 'a.md'))
      .toBe(JSON.stringify({ doc: 'd', article: 'a.md' }));
    const sent = JSON.stringify({ text: 'x', article: 'given.md' });
    expect(enrichEditorAiBody('/api/editor/ai-action', sent, 'a.md')).toBe(sent);
    const other = JSON.stringify({ text: 'x' });
    expect(enrichEditorAiBody('/api/article/save', other, 'a.md')).toBe(other);
    expect(enrichEditorAiBody('/api/editor/ai-action', other, '')).toBe(other);
    expect(enrichEditorAiBody('/api/editor/ai-action', 'not-json', 'a.md')).toBe('not-json');
  });

  it('installEditorAiContextBridge 包装可路由、可卸载，且二次安装不叠套', async () => {
    const seen: Array<{ url: string; body: string }> = [];
    const fakeWin = {
      fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
        seen.push({ url: String(input), body: String(init?.body ?? '') });
        return { ok: true } as Response;
      },
    } as unknown as Window;
    const off = installEditorAiContextBridge(() => 'a.md', fakeWin);
    await fakeWin.fetch('/api/editor/ai-action', { method: 'POST', body: JSON.stringify({ text: 'x' }) });
    expect(seen[0].body).toBe(JSON.stringify({ text: 'x', article: 'a.md' }));
    const noop = installEditorAiContextBridge(() => 'b.md', fakeWin);
    off();
    noop();
    off();
    await fakeWin.fetch('/api/editor/ai-action', { method: 'POST', body: JSON.stringify({ text: 'y' }) });
    expect(seen[1].body).toBe(JSON.stringify({ text: 'y' }));
  });
});

describe('引用溯源（column_citations）', () => {
  const item = (over: Partial<ResolvedCitationItem> = {}): ResolvedCitationItem => ({
    token: '[@m1]', src_id: 'm1', span: null, kind: 'text', line: 3, col: 1, resolved: true,
    material_id: 'm1', title: '素材一', url: 'https://example.org/a', excerpt: '摘录一', timestamp_s: null, ...over,
  });

  it('parse / insert / tokenAtOffset 与 CITATION_RE 同形', () => {
    expect(parseCitationToken('[@m1]')).toEqual({ srcId: 'm1', span: null });
    expect(parseCitationToken('[@vid#04:15]')).toEqual({ srcId: 'vid', span: '04:15' });
    expect(parseCitationToken('不是令牌')).toBeNull();
    expect(insertCitationToken(' m2 ')).toBe('[@m2]');
    expect(insertCitationToken('')).toBe('');

    const text = '第一行\n可见 [@m1] 结束';
    expect(tokenAtOffset(text, text.indexOf('m1'))).toBe('[@m1]');
    expect(tokenAtOffset(text, 0)).toBeNull();
    expect(tokenAtOffset(text, -1)).toBeNull();
    expect(tokenAtOffset(text, text.length + 5)).toBeNull();
  });

  it('fmtTimestamp：mm:ss / h:mm:ss / 非法值空串', () => {
    expect(fmtTimestamp(75)).toBe('1:15');
    expect(fmtTimestamp(3725)).toBe('1:02:05');
    expect(fmtTimestamp(null)).toBe('');
    expect(fmtTimestamp(-1)).toBe('');
    expect(fmtTimestamp(Number.NaN)).toBe('');
  });

  it('trayMaterialIds：materialId + materialIds 去重（无素材条目 → 空）', () => {
    expect(trayMaterialIds([
      { id: 't1', kind: 'material', title: 'A', ref: { materialId: 'm1' }, addedAt: '' },
      { id: 't2', kind: 'book', title: 'B', ref: { materialIds: ['m2', 'm1'] }, addedAt: '' },
      { id: 't3', kind: 'prompt', title: 'C', ref: {}, addedAt: '' },
    ])).toEqual(['m1', 'm2']);
    expect(trayMaterialIds([])).toEqual([]);
  });

  it('buildCitationPool：sources ∪ 正文令牌，计数/断链/行号合并', () => {
    const pool = buildCitationPool(
      [{ id: 'm1', title: '绑定标题', kind: 'clip' }, { material_id: 'm9', title: '未引用' }],
      [item({ line: 5 }), item({ line: 3 }),
        item({ src_id: 'gone', material_id: null, title: '', url: '', excerpt: '', resolved: false })],
    );
    const m1 = pool.find((g) => g.srcId === 'm1');
    expect(m1).toMatchObject({ title: '绑定标题', kind: 'clip', count: 2, broken: false, lines: [3, 5] });
    const m9 = pool.find((g) => g.srcId === 'm9');
    expect(m9).toMatchObject({ count: 0, title: '未引用' });
    expect(pool.find((g) => g.srcId === 'gone')?.broken).toBe(true);
    expect(pool[0].srcId).toBe('m1'); // 引用次数降序
  });

  it('buildCitationPool 容忍脏 shape（非数组 sources / 字符串条目 / null）', () => {
    expect(buildCitationPool(null, [])).toEqual([]);
    expect(buildCitationPool('not-array', [])).toEqual([]);
    const pool = buildCitationPool(['src_a', 42, { no_id: 1 }], []);
    expect(pool.map((g) => g.srcId)).toEqual(['src_a']);
  });

  it('citationCardHtml：断链琥珀提示 + 摘录截断 180 + 无 URL 不渲染外链', () => {
    const broken = citationCardHtml({ srcId: 'x', title: 'X', url: '', excerpt: 'e'.repeat(300),
      kind: 'text', count: 1, broken: true, lines: [1], timestampS: 75 });
    expect(broken).toContain('未解析引用');
    expect(broken).not.toContain('原始链接');
    expect(broken).toContain('1:15');
    expect(broken).toContain('#material?m=x');
    const okCard = citationCardHtml({ srcId: 'y', title: 'Y', url: 'https://e.org/y', excerpt: '',
      kind: 'text', count: 0, broken: false, lines: [], timestampS: null });
    expect(okCard).toContain('已绑定');
    expect(okCard).toContain('原始链接');
    expect(citationCardHtml(null)).toBe('');
  });

  it('HTML 注入防护：标题与摘录一律转义', () => {
    const html = citationCardHtml({ srcId: 'm"><script>x</script>', title: '<img onerror=1>',
      url: '', excerpt: '<b>粗</b>', kind: 'text', count: 1, broken: false, lines: [1], timestampS: null });
    expect(html).not.toContain('<script>');
    expect(html).not.toContain('<img');
    expect(html).not.toContain('<b>粗</b>');
  });
});

// ── B2-S3：#compose 去噪 / 人设选单 / #publish 就绪徽标 ──────────────────

describe('compose 专栏去噪（composeModeOf / LOW_FREQ_DETAILS）', () => {
  it('kind → 三态；缺省/未知一律 none', () => {
    expect(composeModeOf('article')).toBe('article');
    expect(composeModeOf(' novel ')).toBe('novel');
    expect(composeModeOf(undefined)).toBe('none');
    expect(composeModeOf('')).toBe('none');
    expect(composeModeOf('ARTICLE')).toBe('none');
  });

  it('只为 article 收拢低频手风琴，且锚点对齐 compose.html 真实 id', () => {
    expect(shouldCollapseLowFreq('article')).toBe(true);
    expect(shouldCollapseLowFreq('novel')).toBe(false);
    expect(shouldCollapseLowFreq('none')).toBe(false);
    expect([...LOW_FREQ_DETAILS]).toEqual(['cm-visual', 'cm-illus']);
  });

  it('无 #view-compose 时挂载是 no-op（不抛、不注入）', () => {
    expect(mountColumnFocus('compose')).not.toBeNull();
    expect(mountColumnFocus('design')).toBeNull();
    mountColumnFocus('compose')?.destroy();
    mountColumnFocus('publish')?.destroy();
  });
});

describe('文风人设选单（personaOptions）', () => {
  it('空会话 → 仅「跟随档案 + 默认文风」两档', () => {
    expect(personaOptions()).toEqual([
      { id: '', label: '跟随档案人设' },
      { id: DEFAULT_PERSONA_ID, label: '默认文风' },
    ]);
    expect(personaOptions('')).toHaveLength(2);
  });

  it('当前会话人设插在中间且不重复内置 default', () => {
    expect(personaOptions('tech-column')).toEqual([
      { id: '', label: '跟随档案人设' },
      { id: 'tech-column', label: 'tech-column' },
      { id: DEFAULT_PERSONA_ID, label: '默认文风' },
    ]);
    expect(personaOptions('default')).toEqual([
      { id: '', label: '跟随档案人设' },
      { id: DEFAULT_PERSONA_ID, label: '默认文风' },
    ]);
    expect(personaOptions('  tech-column  ')[1]).toEqual({ id: 'tech-column', label: 'tech-column' });
  });
});

describe('同屏审改深链（editorialHref）', () => {
  it('编码路径并固定 tab=editorial；空串不产链接', () => {
    expect(editorialHref('2026-12/demo.md')).toBe('#article?path=2026-12%2Fdemo.md&tab=editorial');
    expect(editorialHref('a b.md')).toBe('#article?path=a%20b.md&tab=editorial');
    expect(editorialHref('')).toBe('');
    expect(editorialHref('   ')).toBe('');
    expect(editorialHref(undefined as unknown as string)).toBe('');
  });
});

describe('publish 就绪徽标（readinessOf / readinessBadgeHtml / pathFromHash）', () => {
  it('FAIL 阻断 → WARN 待复核 → 就绪 三态', () => {
    expect(readinessOf({ fail: 2, warn: 5, pass: 7 })).toEqual({
      level: 'blocked', fail: 2, warn: 5, label: '未就绪 · FAIL 2',
    });
    expect(readinessOf({ fail: 0, warn: 3, pass: 4 })).toEqual({
      level: 'warn', fail: 0, warn: 3, label: '待复核 · WARN 3',
    });
    expect(readinessOf({ fail: 0, warn: 0, pass: 6 })).toEqual({
      level: 'ready', fail: 0, warn: 0, label: '就绪',
    });
  });

  it('容忍脏 shape：null / 字符串 / 负数 / 非数字一律归零，不抛', () => {
    expect(readinessOf(null).level).toBe('ready');
    expect(readinessOf(undefined).level).toBe('ready');
    expect(readinessOf('not-object').level).toBe('ready');
    expect(readinessOf({ fail: -3, warn: 'x' })).toEqual({ level: 'ready', fail: 0, warn: 0, label: '就绪' });
    expect(readinessOf({ fail: '2' })).toMatchObject({ level: 'blocked', fail: 2 });
  });

  it('徽标带 data-cf-ready 与 role=link 深链；空路径返回空串', () => {
    const html = readinessBadgeHtml('2026-12/demo.md', { fail: 1, warn: 0 });
    expect(html).toContain('data-cf-ready="2026-12/demo.md"');
    expect(html).toContain('cf-ready blocked');
    expect(html).toContain('role="link"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain('#article?path=2026-12%2Fdemo.md&amp;tab=editorial');
    expect(html).toContain('同屏审改');
    expect(readinessBadgeHtml('', { fail: 0 })).toBe('');
  });

  it('徽标 HTML 注入防护：路径中的引号/标签被转义', () => {
    const html = readinessBadgeHtml('"><script>alert(1)</script>.md', { warn: 1 });
    expect(html).not.toContain('<script>');
    expect(html).not.toContain('"><');
  });

  it('pathFromHash 反解真实卡片 href 形状；无 query 返回空串', () => {
    expect(pathFromHash('#article?path=2026-12%2Fdemo.md&tab=edit')).toBe('2026-12/demo.md');
    expect(pathFromHash('#article?tab=edit&path=a%20b.md')).toBe('a b.md');
    expect(pathFromHash('#article')).toBe('');
    expect(pathFromHash('')).toBe('');
    expect(pathFromHash('#article?tab=edit')).toBe('');
  });
});

// ── B2-S2 判例 #13：单条批注改写须等 job 终态才开 Diff ──────────────────────
describe('annotateRewriteOutcome：产物就绪才开 Diff（#13）', () => {
  it('job 成功（done）→ 可开 Diff', async () => {
    const { annotateRewriteOutcome } = await import('../column_workbench_panels');
    const r = annotateRewriteOutcome({ status: 'done', result: { output: 'x.annotated.md' } });
    expect(r.ok).toBe(true);
  });

  it('job 失败 → 不开 Diff，带可读错误', async () => {
    const { annotateRewriteOutcome } = await import('../column_workbench_panels');
    const r = annotateRewriteOutcome({ status: 'failed', error: 'AI 未配置' });
    expect(r.ok).toBe(false);
    expect(r.message).toContain('AI 未配置');
  });

  it('无 job（缺 job_id 的非 job 回包）→ 不开 Diff', async () => {
    const { annotateRewriteOutcome } = await import('../column_workbench_panels');
    expect(annotateRewriteOutcome(null).ok).toBe(false);
  });
});

// ── Wave B-2 审计修复回归（#43 P1-1 / P1-3 / P2-1 / P2-2）──────────────────────
describe('Wave B-2 审计修复回归（P1-1 / P1-3 / P2-1 / P2-2）', () => {
  it('P1-1：draft 来源禁落盘；applyHunksToDisk 透传 source；advanceDiskBaseline 推进基准防 2 次编辑 409', async () => {
    expect(perHunkRoute({ saveSt: 'saved', accepted: 1, source: 'draft' })).toBe('editor');
    await expect(applyHunksToDisk({
      article: 'a.md', source: 'draft', hunks: [hunk({ status: 'accepted' })],
    })).rejects.toThrow(/禁止直接落盘/);

    const fetch1 = mockFetch({ ok: true, applied: 1, body: 'l0\nA\nB\nl2\n', body_sha256: 'sha-2' });
    const res = await applyHunksToDisk({
      article: 'a.md', baseSha: 'sha-1', source: 'quality_fix',
      hunks: [hunk({ index: 0, oldStart: 1, oldEnd: 2, newLines: ['A', 'B'], status: 'accepted' })],
      fetchImpl: fetch1,
    });
    expect(sentBody(fetch1).source).toBe('quality_fix');
    const sess = {
      baseText: 'l0\nl1\nl2\n',
      baseSha256: 'sha-1',
      hunks: [
        hunk({ index: 0, oldStart: 1, oldEnd: 2, newLines: ['A', 'B'], status: 'accepted' }),
        hunk({ index: 1, oldStart: 2, oldEnd: 3, newLines: ['C'], status: 'pending' }),
      ],
    };
    advanceDiskBaseline(sess, res.body!, res.bodySha, sess.hunks[0]);
    expect(sess.baseSha256).toBe('sha-2');
    expect(sess.baseText).toBe('l0\nA\nB\nl2\n');
    expect(sess.hunks[1].oldStart).toBe(3); // 行数 +1 后第 2 块自动平移
    expect(sess.hunks[1].oldEnd).toBe(4);
    expect(articleWorkbench.lastSyncedBody).toBe('l0\nA\nB\nl2\n');
    expect(studioStore.getState().articleBaseSha).toBe('sha-2');
  });

  it('P1-1：落盘回灌（markDirty:false）走 resyncCm5 + internalWrite 守卫，不标脏、不置 stale', () => {
    const ta = fakeTextarea('旧正文');
    const sess = { internalWrite: false, stale: false };
    const st = { saveSt: 'saved' };
    let resynced = 0;
    let directSet = 0;
    const cm5 = fakeCm5('旧正文');
    cm5.setValue = (t: string) => {
      directSet += 1;
      cm5.value = t;
      // 模拟 CM5 同步派发 input：若未护卫会误标脏/置 stale
      if (!sess.internalWrite) { st.saveSt = 'dirty'; sess.stale = true; }
    };
    const fakeWin = {
      document: { getElementById: (id: string) => (id === 'edit-area' ? ta : null) },
      __mdpubEditor: {
        cm: cm5,
        activate: (el: HTMLTextAreaElement) => { resynced += 1; cm5.value = el.value; },
      },
      __mdpubArtApply: { _session: sess },
      state: st,
    } as unknown as Window;

    new ArticleEditorAdapter(readEditorWorld(fakeWin)).setValue('落盘正文');
    expect(resynced).toBe(1);
    expect(directSet).toBe(0);
    expect(ta.value).toBe('落盘正文');
    expect(cm5.value).toBe('落盘正文');
    expect(st.saveSt).toBe('saved');
    expect(sess.stale).toBe(false);
    expect(sess.internalWrite).toBe(false);

    // 无 activate 时退回 cm5.setValue，internalWrite 仍兜底保住 saveSt 与 stale
    (fakeWin as unknown as { __mdpubEditor: { activate?: unknown } }).__mdpubEditor.activate = undefined;
    new ArticleEditorAdapter(readEditorWorld(fakeWin)).setValue('二次落盘');
    expect(directSet).toBe(1);
    expect(st.saveSt).toBe('saved');
    expect(sess.stale).toBe(false);
    expect(sess.internalWrite).toBe(false);
  });

  it('P1-3：悬浮引用卡延迟隐藏 + 移入弹层保持打开 + iframe 坐标叠加', () => {
    vi.useFakeTimers();
    try {
      let hidden = true;
      const hover = createPopoverHover((h) => { hidden = h; }, 200);
      expect(hover.onToken(true)).toBe(true);
      expect(hidden).toBe(false);
      // 移出令牌跨过 12px 间隙：200ms 内仍保持可见
      expect(hover.onToken(false)).toBe(false);
      vi.advanceTimersByTime(100);
      expect(hidden).toBe(false);
      // 移入弹层：取消隐藏，期间鼠标移动命中非令牌也不关
      hover.onPopEnter();
      hover.onToken(false);
      vi.advanceTimersByTime(500);
      expect(hidden).toBe(false);
      // 移出弹层：200ms 后隐藏
      hover.onPopLeave();
      vi.advanceTimersByTime(199);
      expect(hidden).toBe(false);
      vi.advanceTimersByTime(1);
      expect(hidden).toBe(true);
      // Escape 立即关闭
      hover.onToken(true);
      expect(hidden).toBe(false);
      hover.hideNow();
      expect(hidden).toBe(true);
      hover.dispose();
    } finally {
      vi.useRealTimers();
    }

    expect(viewportCoords(40, 60, { left: 500, top: 80 })).toEqual({ x: 540, y: 140 });
    expect(viewportCoords(40, 60, null)).toEqual({ x: 40, y: 60 });
  });

  it('P2-1：Slop 竞态 AbortError 静默丢弃，非 AbortError 正常上报', () => {
    const abortErr = Object.assign(new Error('Aborted'), { name: 'AbortError' });
    expect(shouldReportSlopError(abortErr)).toBe(false);
    expect(shouldReportSlopError(new Error('500 Server Error'))).toBe(true);
  });

  it('P2-2：citationCardHtml 拒绝 javascript:/data: 外链（阻断 XSS），放行 http(s)', () => {
    expect(isSafeExternalUrl('https://example.org/a')).toBe(true);
    expect(isSafeExternalUrl('HTTP://example.org')).toBe(true);
    expect(isSafeExternalUrl('javascript:alert(1)')).toBe(false);
    expect(isSafeExternalUrl('  javascript:alert(1)')).toBe(false);
    expect(isSafeExternalUrl('data:text/html,<script>alert(1)</script>')).toBe(false);

    const xssCard = citationCardHtml({
      srcId: 'x', title: '恶意素材', url: 'javascript:alert(1)', excerpt: 'e',
      kind: 'text', count: 1, broken: false, lines: [1], timestampS: null,
    });
    expect(xssCard).not.toContain('javascript:');
    expect(xssCard).not.toContain('原始链接');
  });
});
