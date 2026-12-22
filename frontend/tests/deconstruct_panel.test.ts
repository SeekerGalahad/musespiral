/**
 * 拆书实验室 #books 面板纯函数（拆书设计 §7.2；vitest node 环境、无 jsdom——
 * 只测纯函数，DOM 行为由 panel 挂载走查覆盖）。
 *
 * 口径对齐后端（契约 §3.32 + D1 已落地面）：
 * - buildPlanPayload ↔ plan body {confirm, source, sourceUrl?, bookUrl?, book_id?, max_chapters}
 * - planHeadline / structureHint ↔ plan 返回 {chapters, calls, structure, notes}
 * - tensionPoints ↔ compute_tension 的 rhythm.tension（0–1，可复算）
 * - collectBeats ↔ _done_indexes 按章序拼接
 * - keptBeats ↔ save_template 的作者删拍（beats 显式优先）
 * - templateNameValid / defaultTemplateName ↔ SLUG_RE 同形态
 */
import { describe, expect, it, vi } from 'vitest';
import {
  buildPlanPayload,
  buildStoryBibleRunPayload,
  collectBeats,
  defaultTemplateName,
  hookLabel,
  hooksLine,
  keptBeats,
  overviewRequest,
  planBudgetWarning,
  planRequest,
  planHeadline,
  purposeLabel,
  saveTemplateRequest,
  storyBibleRunRequest,
  structureHint,
  templateNameValid,
  tensionPoints,
  type BeatRow,
  type ChapterJson,
} from '../src/views/deconstruct_panel';

function mockFetch(body: Record<string, unknown> = { ok: true }) {
  return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as unknown as typeof fetch;
}

describe('buildPlanPayload（来源二选一，与后端 _source_of 同形）', () => {
  it('bookengine needs sourceUrl + bookUrl', () => {
    expect(
      buildPlanPayload({ sourceKind: 'bookengine', sourceUrl: 'u', bookUrl: 'b', maxChapters: 5 }),
    ).toEqual({ confirm: true, source: 'bookengine', sourceUrl: 'u', bookUrl: 'b', max_chapters: 5 });
  });

  it('local needs book_id (no path input — 拆书只读外部书、零写入书目录)', () => {
    expect(buildPlanPayload({ sourceKind: 'local', bookId: 'abc123' })).toEqual({
      confirm: true,
      source: 'local',
      book_id: 'abc123',
    });
  });

  it('rejects missing source coordinates', () => {
    expect(() => buildPlanPayload({ sourceKind: 'bookengine', sourceUrl: '', bookUrl: '' })).toThrow();
    expect(() => buildPlanPayload({ sourceKind: 'local', bookId: '  ' })).toThrow();
  });
});

describe('planHeadline / structureHint（§六 结构可靠性如实标注）', () => {
    it('headline states chapter count and call count', () => {
    expect(planHeadline({ chapters: 10, calls: 10 })).toBe('将拆 10 章 · 预计 10 次 LLM 调用');
  });

  it('chapters → reliable; fallback_chunks → warn and surface notes', () => {
    expect(structureHint({ structure: 'chapters' }).ok).toBe(true);
    const fb = structureHint({ structure: 'fallback_chunks', notes: '按 5000 字切块——不可靠' });
    expect(fb.ok).toBe(false);
    expect(fb.text).toContain('不可靠');
    // 缺 notes 也如实说不可靠（不冒充可靠）
    expect(structureHint({ structure: 'fallback_chunks' }).text).toContain('不可靠');
  });
});

describe('tensionPoints（确定性张力曲线 → SVG 点，逐字符可复算）', () => {
  it('empty / single-point → empty string (no SVG)', () => {
    expect(tensionPoints([], 240, 40)).toBe('');
    expect(tensionPoints([0.5], 240, 40)).toBe('');
    expect(tensionPoints(undefined, 240, 40)).toBe('');
  });

  it('maps 0–1 to y-inverted points; high value is on top', () => {
    const pts = tensionPoints([0, 1], 100, 40).split(' ');
    expect(pts[0]).toBe('0,40'); // value 0 → bottom
    expect(pts[1]).toBe('100,0'); // value 1 → top
  });

  it('is deterministic (same input → identical output)', () => {
    const vals = [0.1, 0.8, 0.3, 0.9];
    expect(tensionPoints(vals, 240, 40)).toBe(tensionPoints(vals, 240, 40));
  });
});

describe('purposeLabel / hookLabel / hooksLine（九类功能位 + 四类钩子）', () => {
  it('maps the nine purposes and passes unknown through', () => {
    expect(purposeLabel('hook')).toBe('钩子');
    expect(purposeLabel('payoff')).toBe('回收');
    expect(purposeLabel('mystery')).toBe('mystery');
  });

  it('hook distribution counts types and sorts by count desc', () => {
    expect(hooksLine([{ type: 'mystery' }, { type: 'mystery' }, { type: 'threat' }])).toBe(
      '悬念 2 · 威胁 1',
    );
    expect(hooksLine([])).toBe('无钩子');
    expect(hookLabel('promise')).toBe('承诺');
  });
});

describe('collectBeats / keptBeats（模板缺省合并面 + 作者删拍）', () => {
  const ch = (index: number, status: string, beats: BeatRow[]): ChapterJson => ({
    index,
    status,
    beats,
  });

  it('collects done chapters only, ordered by index', () => {
    const beats = collectBeats([
      ch(2, 'done', [{ id: 'b02', purpose: 'turn' }]),
      ch(1, 'done', [{ id: 'b01', purpose: 'hook' }]),
      ch(3, 'failed', [{ id: 'b03', purpose: 'climax' }]),
    ]);
    expect(beats.map((b) => b.id)).toEqual(['b01', 'b02']);
  });

  it('keptBeats drops by id (and index fallback for id-less beats)', () => {
    const all: BeatRow[] = [{ id: 'b01' }, { id: 'b02' }, { purpose: 'setup' }];
    const kept = keptBeats(all, new Set(['b02', '#2']));
    expect(kept.map((b) => b.id ?? b.purpose)).toEqual(['b01']);
  });
});

describe('templateNameValid / defaultTemplateName（SLUG_RE 同形态）', () => {
  it('accepts lowercase slug, rejects spaces/uppercase/CJK', () => {
    expect(templateNameValid('demo-template')).toBe(true);
    expect(templateNameValid('Demo Template')).toBe(false);
    expect(templateNameValid('拆书模板')).toBe(false);
  });

  it('slugifies an ASCII label; falls back to run tail for CJK', () => {
    expect(defaultTemplateName('Night Visit', 'RUNID123ABC')).toBe('night-visit');
    // 纯中文标签自然滑落 → decon-<run 尾六位小写>
    expect(defaultTemplateName('夜访', 'XX0123456789')).toBe('decon-456789');
    expect(templateNameValid(defaultTemplateName('夜访', 'XX0123456789'))).toBe(true);
  });
});

describe('网络动作显式 confirm（契约 §1.2 全 POST 必带 confirm）', () => {
  it('plan posts confirm:true to /api/deconstruct/plan', async () => {
    const fetchImpl = mockFetch({ ok: true, run_id: 'r', chapters: 3, calls: 3, chars_total: 0, structure: 'chapters' });
    await planRequest({ sourceKind: 'local', bookId: 'id1' }, { fetchImpl });
    const [url, init] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct/plan');
    expect(JSON.parse(String(init?.body))).toMatchObject({ confirm: true, source: 'local', book_id: 'id1' });
  });

  it('save posts confirm:true with name + kept beats', async () => {
    const fetchImpl = mockFetch({ ok: true, name: 'tpl', beats: 2 });
    await saveTemplateRequest({ run_id: 'r', name: 'tpl', beats: [{ id: 'b01' }] }, { fetchImpl });
    const [url, init] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct/template/save');
    expect(JSON.parse(String(init?.body))).toMatchObject({ confirm: true, run_id: 'r', name: 'tpl' });
  });

  it('overview GET carries limit query', async () => {
    const fetchImpl = mockFetch({ ok: true, runs: [], templates: [] });
    await overviewRequest({ fetchImpl });
    const [url] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct?limit=50');
  });
});

describe('三模式（classic / funnel / story_bible）与预算预警（R3）', () => {
  it('buildPlanPayload forwards mode, chapter range and pause_after_resolve only when provided', () => {
    expect(
      buildPlanPayload({
        sourceKind: 'local',
        bookId: 'bk1',
        mode: 'story_bible',
        chapterStart: 5,
        chapterEnd: 30,
        pauseAfterResolve: true,
      }),
    ).toEqual({
      confirm: true,
      source: 'local',
      book_id: 'bk1',
      mode: 'story_bible',
      chapter_start: 5,
      chapter_end: 30,
      pause_after_resolve: true,
    });
  });

  it('buildStoryBibleRunPayload pins mode=story_bible and preserves confirm', () => {
    expect(buildStoryBibleRunPayload({ sourceKind: 'local', bookId: 'bk1', maxChapters: 20 })).toMatchObject({
      confirm: true,
      source: 'local',
      book_id: 'bk1',
      mode: 'story_bible',
      max_chapters: 20,
    });
  });

  it('planBudgetWarning reads direct field or nested cost_plan.budget_warning', () => {
    expect(planBudgetWarning({ budget_warning: '超出每日上限' })).toBe('超出每日上限');
    expect(planBudgetWarning({ cost_plan: { budget_warning: '需要 200 次调用' } })).toBe('需要 200 次调用');
    expect(planBudgetWarning({})).toBe('');
  });

  it('storyBibleRunRequest posts confirm:true to /api/deconstruct/run with mode=story_bible', async () => {
    const fetchImpl = mockFetch({ ok: true, job_id: 'j1', book_hash: 'h1' });
    await storyBibleRunRequest({ sourceKind: 'local', bookId: 'bk1', pauseAfterResolve: true }, { fetchImpl });
    const [url, init] = (fetchImpl as unknown as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/deconstruct/run');
    expect(JSON.parse(String(init?.body))).toMatchObject({
      confirm: true,
      source: 'local',
      book_id: 'bk1',
      mode: 'story_bible',
      pause_after_resolve: true,
    });
  });
});
