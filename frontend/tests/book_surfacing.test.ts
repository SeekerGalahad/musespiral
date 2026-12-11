/**
 * B1-S2 右栏「🎯 本场焦点」纯函数（Wave B-1 §3.5.2 / §四 B1-S2）。
 *
 * vitest 为 node 环境、无 jsdom——只测纯函数（findSceneAtLine 边界、POV 三态、
 * 人物最新状态、伏笔超期、下一伏笔 id）；DOM 渲染由 §八走查清单覆盖。
 *
 * 口径对齐后端 B1-S1（`core/fiction/surfacing.py::build_surfacing`）。
 */
import { describe, expect, it } from 'vitest';
import {
  entityCardModel,
  findSceneAtLine,
  hookRowModel,
  nextHookId,
  povShieldModel,
  surfacingFromContext,
  type PovGuardView,
  type SceneSpanView,
  type SurfacingEntityView,
  type SurfacingHookView,
} from '../src/views/book_surfacing';

function scene(sid: string, start: number, end: number): SceneSpanView {
  return { sid, start_line: start, end_line: end, attrs: {} };
}

const SCENES: SceneSpanView[] = [scene('s01', 1, 5), scene('s02', 6, 12), scene('s03', 20, 30)];

describe('findSceneAtLine（双向闭区间）', () => {
  it('hits the containing scene for interior lines', () => {
    expect(findSceneAtLine(SCENES, 3)?.sid).toBe('s01');
    expect(findSceneAtLine(SCENES, 9)?.sid).toBe('s02');
  });

  it('includes both boundary lines of each span (closed interval)', () => {
    expect(findSceneAtLine(SCENES, 1)?.sid).toBe('s01');
    expect(findSceneAtLine(SCENES, 5)?.sid).toBe('s01');
    expect(findSceneAtLine(SCENES, 6)?.sid).toBe('s02');
    expect(findSceneAtLine(SCENES, 12)?.sid).toBe('s02');
  });

  it('returns null in the gap and before/after all spans', () => {
    expect(findSceneAtLine(SCENES, 0)).toBeNull();
    expect(findSceneAtLine(SCENES, 13)).toBeNull(); // 12 与 20 之间的空档
    expect(findSceneAtLine(SCENES, 19)).toBeNull();
    expect(findSceneAtLine(SCENES, 31)).toBeNull();
  });

  it('returns null for empty input or non-finite line', () => {
    expect(findSceneAtLine([], 3)).toBeNull();
    expect(findSceneAtLine(SCENES, Number.NaN)).toBeNull();
    expect(findSceneAtLine(SCENES, Number.POSITIVE_INFINITY)).toBeNull();
  });
});

describe('povShieldModel（无 POV / 有秘密隔离 / 零隔离三态）', () => {
  it('warns and offers the dropdown when unprotected', () => {
    const m = povShieldModel({ protected: false, pov_id: null, pov_name: null, source: 'none', excluded_count: 0, excluded_holders: [] });
    expect(m.tone).toBe('warn');
    expect(m.needDropdown).toBe(true);
  });

  it('warns when guard is null/absent (legacy response without surfacing)', () => {
    expect(povShieldModel(null).tone).toBe('warn');
    expect(povShieldModel(null).needDropdown).toBe(true);
  });

  it('shows a shield with holders when secrets are isolated', () => {
    const guard: PovGuardView = {
      protected: true,
      pov_id: 'lin_wan',
      pov_name: '林晚',
      source: 'scene',
      excluded_count: 2,
      excluded_holders: ['顾岩', '沈舟'],
    };
    const m = povShieldModel(guard);
    expect(m.tone).toBe('shield');
    expect(m.text).toContain('林晚');
    expect(m.text).toContain('2');
    expect(m.detail).toContain('顾岩');
    expect(m.detail).toContain('沈舟');
    expect(m.needDropdown).toBe(false);
  });

  it('shows a light shield when protected but nothing to isolate', () => {
    const m = povShieldModel({ protected: true, pov_id: 'gu_yan', pov_name: '顾岩', source: 'chapter_default', excluded_count: 0, excluded_holders: [] });
    expect(m.tone).toBe('ok');
    expect(m.text).toContain('顾岩');
    expect(m.needDropdown).toBe(false);
  });
});

describe('entityCardModel（人物最新状态展示）', () => {
  const base: SurfacingEntityView = {
    id: 'lin_wan',
    name: '林晚',
    type: 'character',
    reason: 'pov',
    identity: '情报商',
    latest_progression: null,
    latest_at: null,
  };

  it('renders identity and joins latest progression with its chapter', () => {
    const m = entityCardModel({ ...base, latest_progression: '位置: 江陵客栈', latest_at: '第3章' });
    expect(m.name).toBe('林晚');
    expect(m.identity).toBe('情报商');
    expect(m.latest).toBe('位置: 江陵客栈 · 第3章');
  });

  it('falls back to placeholder identity and empty latest when absent', () => {
    const m = entityCardModel({ ...base, identity: '', latest_progression: null });
    expect(m.identity).toBe('（尚无身份设定）');
    expect(m.latest).toBe('');
  });
});

describe('hookRowModel（超期伏笔置顶判定）', () => {
  const hook: SurfacingHookView = {
    id: 'h002',
    title: '匕首的来历',
    derived: 'overdue',
    priority: 1,
    is_overdue: true,
    planted_chapter_display: 2,
    linked_entities: ['lin_wan'],
  };

  it('flags overdue hooks and names the planted chapter', () => {
    const m = hookRowModel(hook);
    expect(m.overdue).toBe(true);
    expect(m.title).toBe('匕首的来历');
    expect(m.note).toContain('超期');
    expect(m.note).toContain('第 2 章');
  });

  it('non-overdue hook keeps a plain planted note', () => {
    const m = hookRowModel({ ...hook, is_overdue: false, derived: 'planted' });
    expect(m.overdue).toBe(false);
    expect(m.note).toBe('埋于第 2 章');
  });
});

describe('nextHookId（镜像后端 next_hook_id = 最大 +1，h 三位补零）', () => {
  it('starts at h001 with no existing hooks', () => {
    expect(nextHookId([])).toBe('h001');
  });
  it('takes max+1 and zero-pads to three digits', () => {
    expect(nextHookId(['h001', 'h004', 'h003'])).toBe('h005');
  });
  it('ignores non-conforming ids', () => {
    expect(nextHookId(['x', 'h', 'hook', 'h009'])).toBe('h010');
  });
});

describe('surfacingFromContext（旧响应降级）', () => {
  it('returns the surfacing object when present', () => {
    const ctx = { manifest: {}, layers: {}, surfacing: { active_entities: [], total_included: 0, active_hooks: [], overdue_total: 0, pov_guard: { protected: false } } };
    expect(surfacingFromContext(ctx)).toBe(ctx.surfacing);
  });
  it('returns null when the field is missing or malformed', () => {
    expect(surfacingFromContext(null)).toBeNull();
    expect(surfacingFromContext({})).toBeNull();
    expect(surfacingFromContext({ surfacing: 5 })).toBeNull();
  });
});
