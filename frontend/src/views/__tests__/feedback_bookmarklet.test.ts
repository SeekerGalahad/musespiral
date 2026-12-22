import { describe, expect, it } from 'vitest';
import { buildFeedbackBookmarklet } from '../feedback_bookmarklet';

describe('DEF-04 feedback_bookmarklet', () => {
  it('builds a javascript: bookmarklet targeting /api/feedback/import with platform selectors', () => {
    const bm = buildFeedbackBookmarklet('');
    expect(bm.startsWith('javascript:(function(){')).toBe(true);
    expect(bm).toContain('/api/feedback/import');
    expect(bm).toContain('bilibili');
    expect(bm).toContain('zhihu');
    expect(bm).toContain('xiaohongshu');
    expect(bm).toContain('persist:true');
    expect(bm).toContain('confirm:true');
  });

  it('trims trailing slashes from the origin argument', () => {
    const bm = buildFeedbackBookmarklet('/studio///');
    expect(bm).toContain('"/studio/api/feedback/import"');
  });
});
