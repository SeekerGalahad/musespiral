import { describe, expect, it } from 'vitest';
import { beatWorkSummary, nextProseFontSize } from '../src/views/book_desk_chrome';

describe('book_desk_chrome 纯函数（Stage 3 写作台工效）', () => {
  it('cycles prose font size 15 → 17 → 19 → 15 and maps default 16 → 17', () => {
    expect(nextProseFontSize(15)).toBe(17);
    expect(nextProseFontSize(17)).toBe(19);
    expect(nextProseFontSize(19)).toBe(15);
    expect(nextProseFontSize(16)).toBe(17);
  });

  it('formats beatWorkSummary with pending count', () => {
    expect(beatWorkSummary(0)).toBe('节拍工作区');
    expect(beatWorkSummary(3)).toBe('节拍工作区 · 3 项待处理');
  });
});
