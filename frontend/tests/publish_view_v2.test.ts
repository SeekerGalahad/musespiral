/**
 * `#publish`（发布中心）纯 Node 单元测试：
 * 覆盖四段漏斗计数、状态口径、搜索与排序、网格游标步进、正文摘录净化、
 * 就绪徽标（零 MutationObserver）、封面路径拼接、反哺 slug、URL 同步与样式 token 守卫。
 */
import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  articleHref,
  buildPublishHash,
  cardStatus,
  cleanArticleExcerpt,
  conversionPct,
  coverAssetUrl,
  coverHref,
  editorialHref,
  fbSlug,
  filterArticles,
  formatMetaSummary,
  parsePublishHash,
  parsePublishStateHash,
  pubCounts,
  queryAndSortArticles,
  readinessOf,
  stepGridCursor,
} from '../src/views/publish/store';
import type { PublishArticle } from '../src/views/publish/api';

const SAMPLE_ARTICLES: PublishArticle[] = [
  {
    path: 'articles/2026/a-draft-fail.md',
    title: '草稿含错误',
    date: '2026-12-01',
    chars: 1200,
    status: 'draft',
    checks: { fail: 2, warn: 1, pass: 3 },
    flags: {},
  },
  {
    path: 'articles/2026/b-pending.md',
    title: '待审草稿',
    date: '2026-12-03',
    chars: 450,
    status: 'draft',
    checks: { fail: 0, warn: 0, pass: 6 },
    flags: {},
    media: { images: 2 },
  },
  {
    path: 'articles/2026/c-reviewed.md',
    title: '已审文章',
    date: '2026-12-02',
    chars: 3200,
    status: 'reviewed',
    checks: { fail: 0, warn: 1, pass: 5 },
    flags: { review: true },
  },
  {
    path: 'articles/2026/d-published.md',
    title: '已发布文章',
    date: '2026-12-04',
    chars: 2100,
    status: 'draft',
    checks: { fail: 0, warn: 0, pass: 6 },
    flags: { published: true, pack: true, variants: ['xhs', 'zhihu'] },
    media: { video: true, images: 1 },
  },
  {
    path: 'articles/2026/e-archived.md',
    title: '已归档文章',
    date: '2026-11-20',
    chars: 100,
    status: 'archived',
    checks: { fail: 0, warn: 0, pass: 6 },
    flags: {},
  },
];

describe('publish store — 状态口径与四段漏斗', () => {
  it('cardStatus 严格遵循 published > reviewed > pending(无FAIL/WARN草稿) > archived/draft', () => {
    expect(cardStatus(SAMPLE_ARTICLES[0])).toBe('draft');
    expect(cardStatus(SAMPLE_ARTICLES[1])).toBe('pending');
    expect(cardStatus(SAMPLE_ARTICLES[2])).toBe('reviewed');
    expect(cardStatus(SAMPLE_ARTICLES[3])).toBe('published');
    expect(cardStatus(SAMPLE_ARTICLES[4])).toBe('archived');
  });

  it('pubCounts 与 filterArticles 口径一致', () => {
    const counts = pubCounts(SAMPLE_ARTICLES);
    expect(counts).toEqual({
      all: 5,
      draft: 2,
      pending: 1,
      reviewed: 1,
      published: 1,
      fail: 1,
    });
    expect(filterArticles(SAMPLE_ARTICLES, 'all')).toHaveLength(5);
    expect(filterArticles(SAMPLE_ARTICLES, 'draft').map((x) => x.path)).toEqual([
      'articles/2026/a-draft-fail.md',
      'articles/2026/b-pending.md',
    ]);
    expect(filterArticles(SAMPLE_ARTICLES, 'pending').map((x) => x.path)).toEqual([
      'articles/2026/b-pending.md',
    ]);
    expect(filterArticles(SAMPLE_ARTICLES, 'reviewed').map((x) => x.path)).toEqual([
      'articles/2026/c-reviewed.md',
    ]);
    expect(filterArticles(SAMPLE_ARTICLES, 'published').map((x) => x.path)).toEqual([
      'articles/2026/d-published.md',
    ]);
    expect(filterArticles(SAMPLE_ARTICLES, 'fail').map((x) => x.path)).toEqual([
      'articles/2026/a-draft-fail.md',
    ]);
  });

  it('conversionPct 正确计算漏斗转化率并处理零分母', () => {
    expect(conversionPct(0, 0)).toBe('');
    expect(conversionPct(1, 3)).toBe('←33%');
    expect(conversionPct(5, 4)).toBe('←100%');
  });
});

describe('publish store — 搜索、排序、网格步进与摘录净化', () => {
  it('queryAndSortArticles 支持按标题/路径检索与多维排序', () => {
    expect(queryAndSortArticles(SAMPLE_ARTICLES, 'all', 'b-pending').map((x) => x.path)).toEqual([
      'articles/2026/b-pending.md',
    ]);
    expect(queryAndSortArticles(SAMPLE_ARTICLES, 'all', '错误').map((x) => x.path)).toEqual([
      'articles/2026/a-draft-fail.md',
    ]);
    expect(queryAndSortArticles(SAMPLE_ARTICLES, 'all', '', 'fail')[0].path).toBe(
      'articles/2026/a-draft-fail.md',
    );
    expect(queryAndSortArticles(SAMPLE_ARTICLES, 'all', '', 'date')[0].path).toBe(
      'articles/2026/d-published.md',
    );
    expect(queryAndSortArticles(SAMPLE_ARTICLES, 'all', '', 'chars')[0].path).toBe(
      'articles/2026/c-reviewed.md',
    );
  });

  it('formatMetaSummary 压缩字数、媒体、变体与打包状态', () => {
    expect(formatMetaSummary(SAMPLE_ARTICLES[3])).toBe('2,100 字 · 视频 · 变体 2 · 已打包');
    expect(formatMetaSummary(SAMPLE_ARTICLES[1])).toBe('450 字 · 含图 2');
    expect(formatMetaSummary({ path: 'x.md' })).toBe('纯文本草稿');
  });

  it('cleanArticleExcerpt 剥离块锚点、video 块与图片语法并限制长度', () => {
    const raw = `<!--b:b1-->\n:::video{src="a.mp4"}\n:::\n![](img.png)\n# 正文标题\n\n\n第一段文字。`;
    expect(cleanArticleExcerpt(raw, 200)).toBe('[视频片段]\n[插图]\n# 正文标题\n\n第一段文字。');
    expect(cleanArticleExcerpt('1234567890', 5)).toBe('12345…');
  });

  it('stepGridCursor 正确处理 3 列网格上下左右与 j/k 循环', () => {
    expect(stepGridCursor(-1, 5, 'j', 3)).toBe(0);
    expect(stepGridCursor(-1, 5, 'ArrowUp', 3)).toBe(4);
    expect(stepGridCursor(0, 5, 'ArrowDown', 3)).toBe(3);
    expect(stepGridCursor(3, 5, 'ArrowUp', 3)).toBe(0);
    expect(stepGridCursor(4, 5, 'j', 3)).toBe(0);
    expect(stepGridCursor(0, 5, 'k', 3)).toBe(4);
    expect(stepGridCursor(0, 0, 'j', 3)).toBe(-1);
  });
});

describe('publish store — 原生就绪徽标与链接工具', () => {
  it('readinessOf 输出三态（blocked / warn / ready）', () => {
    expect(readinessOf({ fail: 1, warn: 2 }).level).toBe('blocked');
    expect(readinessOf({ fail: 0, warn: 1 }).level).toBe('warn');
    expect(readinessOf({ fail: 0, warn: 0, pass: 5 }).level).toBe('ready');
    expect(readinessOf(undefined).level).toBe('ready');
  });

  it('fbSlug、coverAssetUrl 与各类深链生成准确', () => {
    expect(fbSlug('articles/2026/my-post.MD')).toBe('my-post');
    expect(coverAssetUrl('articles/2026/post.md', './cover.png')).toBe(
      '/asset?path=articles%2F2026%2Fcover.png',
    );
    expect(coverAssetUrl('articles/2026/post.md', '')).toBe('');
    expect(articleHref('articles/a.md', 'checks')).toBe(
      '#article?path=articles%2Fa.md&tab=checks',
    );
    expect(editorialHref('articles/a.md')).toBe(
      '#article?path=articles%2Fa.md&tab=editorial',
    );
    expect(coverHref('articles/a.md')).toBe('#design?article=articles%2Fa.md');
  });

  it('parsePublishHash 与 buildPublishHash 往返幂等并兼容旧别名 #queue', () => {
    expect(parsePublishHash('#queue?filter=pending&view=list')).toEqual({
      filter: 'pending',
      view: 'list',
    });
    expect(parsePublishHash('#publish?filter=unknown&view=grid')).toEqual({
      filter: 'all',
      view: 'grid',
    });
    expect(buildPublishHash('all', 'grid')).toBe('#publish');
    expect(buildPublishHash('pending', 'list')).toBe('#publish?filter=pending&view=list');
    expect(buildPublishHash('fail', 'grid', '星河', 'chars')).toBe(
      '#publish?filter=fail&q=%E6%98%9F%E6%B2%B3&sort=chars',
    );
    expect(parsePublishStateHash('#publish?filter=fail&q=%E6%98%9F%E6%B2%B3&sort=chars')).toEqual({
      filter: 'fail',
      view: 'grid',
      query: '星河',
      sort: 'chars',
    });
  });

  it('publish.css 严格使用 core.css 变量且不含未定义旧别名', () => {
    const cssPath = path.resolve(__dirname, '../src/views/publish/publish.css');
    const css = fs.readFileSync(cssPath, 'utf-8');
    expect(css).not.toMatch(/var\(--(?:ink|surface|surface-2|line|accent)\s*[,)]/);
    expect(css).toContain('var(--paper-1');
    expect(css).toContain('var(--ink-1');
    expect(css).toContain('var(--vermilion');
  });
});
