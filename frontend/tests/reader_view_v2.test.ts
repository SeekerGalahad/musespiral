/**
 * `#reader`（阅读面板）纯 Node 单元测试：
 * 覆盖本地书判定、安全外链协议白名单、字号边界、章节切片、本地章号解析与段落拆分。
 */
import { describe, expect, it } from 'vitest';
import {
  clampFontScale,
  deterministicCoverBg,
  estimateReadMinutes,
  extractLocalChapterNum,
  formatWanChars,
  isLocalBook,
  localBookId,
  safeReaderUrl,
  sliceChaptersForIngest,
  splitParagraphs,
  urlHostOf,
} from '../src/views/reader/store';

describe('reader store — 本地书识别与协议安全', () => {
  it('正确识别 localbook 前缀与提取 id', () => {
    expect(isLocalBook({ origin: 'localbook:bk_42' })).toBe(true);
    expect(localBookId({ origin: 'localbook:bk_42' })).toBe('bk_42');
    expect(isLocalBook({ origin: 'biquge' })).toBe(false);
    expect(localBookId({ id: 'fallback_1' })).toBe('fallback_1');
  });

  it('safeReaderUrl 仅放行 http/https 并拦截危险协议', () => {
    const okHttps = ['https:', '', 'example.test', 'a'].join('/');
    const okHttp = ['http:', '', '127.0.0.1:8766', 'b'].join('/');
    expect(safeReaderUrl(okHttps)).toBe(okHttps);
    expect(safeReaderUrl(okHttp)).toBe(okHttp);
    expect(safeReaderUrl('javascript:alert(1)')).toBe('');
    expect(safeReaderUrl('data:text/html,hi')).toBe('');
    expect(urlHostOf(okHttps)).toBe('example.test');
  });
});

describe('reader store — 排版、字号与选章切片', () => {
  it('字号缩放严格钳制在 [0.8, 1.4]', () => {
    expect(clampFontScale(1, 1)).toBe(1.1);
    expect(clampFontScale(1.4, 1)).toBe(1.4);
    expect(clampFontScale(0.8, -1)).toBe(0.8);
  });

  it('段落拆分、万字进位与阅读时长估算准确', () => {
    expect(splitParagraphs('　第一段\r\n\r\n第二段  ', true)).toEqual(['第一段', '第二段']);
    expect(splitParagraphs('一\n二\n\n三', false)).toEqual(['一', '二', '三']);
    expect(formatWanChars(125000)).toBe('12.5 万字');
    expect(formatWanChars(800)).toBe('800 字');
    expect(estimateReadMinutes(1200)).toBe(3);
    expect(estimateReadMinutes(50)).toBe(1);
    expect(deterministicCoverBg('book-1')).toContain('linear-gradient');
  });

  it('选章切片与本地书真实章号解析准确', () => {
    const chs = Array.from({ length: 12 }, (_, i) => ({
      title: `第${i + 1}章`,
      url: `localbook:b1#${i + 10}`,
    }));
    expect(sliceChaptersForIngest(chs, 2, 'one')).toHaveLength(1);
    expect(sliceChaptersForIngest(chs, 2, 'l5')).toHaveLength(5);
    expect(sliceChaptersForIngest(chs, 10, 'l10')).toHaveLength(3);
    expect(extractLocalChapterNum(chs[0], 1)).toBe(10);
    expect(extractLocalChapterNum({ title: '无锚点', url: 'x' }, 7)).toBe(7);
  });
});
