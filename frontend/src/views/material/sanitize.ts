/**
 * `#material` 数据洁净化与语义派生工具（方案 B §4.5）：
 * - 剥离爬虫 HTML 广告片段（如 `<div id="center_tip">...`）与 YAML frontmatter 头部
 * - 清洗 `作者：` 重复前缀，避免 `作者：作 者：本地书架`
 * - 映射友好中文来源名与创作域，隐藏无意义 `UNKNOWN` 许可
 * - 解析 StoryBible 设定卡结构化字段，供 Reading Folio 直读展示
 */

import type { MaterialItem } from './api';

export const SOURCE_LABELS: Record<string, string> = {
  kb: '知识库',
  ai_gen: 'AI 生图',
  localbook: '本地书架',
  bookengine: '网络书源',
  manual: '手工录入',
  book: '书籍提炼',
  story_bible: '逆向设定集',
  synthesis: 'AI 综合',
  radarhub: '雷达枢纽',
  radar: '雷达信号',
  article: '文章反哺',
  upload: '本地上传',
  video: '视频素材',
  spark: '灵感速记',
  capture: '移动端捕获',
};

const ENTITY_MAP: Record<string, string> = {
  '&nbsp;': ' ',
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#39;': "'",
  '&apos;': "'",
};

/** 剥离 YAML frontmatter、HTML 广告/标签噪音与多余空白，产出干净纯文本摘要。 */
export function stripPreviewNoise(raw: unknown, maxChars = 140): string {
  let text = String(raw ?? '').replace(/\r\n?/g, '\n');
  if (!text.trim()) return '';

  // 1. 剥离顶部 YAML frontmatter（--- ... ---，限制前 40 行内闭合）
  if (/^\s*---\s*\n/.test(text)) {
    const lines = text.split('\n');
    const closeIdx = lines.slice(1, 41).findIndex((l) => /^\s*---\s*$/.test(l));
    if (closeIdx >= 0) {
      text = lines.slice(closeIdx + 2).join('\n');
    }
  }

  // 2. 剥离爬虫常见提示块与 HTML 标签
  text = text
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<div[^>]*id=["']?center_tip["']?[^>]*>[\s\S]*?<\/div>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&(nbsp|amp|lt|gt|quot|#39|apos);/gi, (m) => ENTITY_MAP[m.toLowerCase()] ?? ' ');

  // 3. 过滤网页站点提示短语与零碎前缀
  text = text
    .replace(/(?:最新网址|手机阅读|请收藏本站|记住网址|本章未完)[^。\n\r]{0,60}/g, ' ')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/\s+/g, ' ')
    .trim();

  if (maxChars > 0 && text.length > maxChars) {
    return `${text.slice(0, maxChars - 1).trimEnd()}…`;
  }
  return text;
}

/** 清洗书卡作者/来源行，防止出现「作者：作 者：本地书架」重复前缀。 */
export function formatBookAuthor(author?: string, sourceName?: string): string {
  const cleanSrc = String(sourceName ?? '').trim();
  let cleanAuthor = String(author ?? '').replace(/^(?:\s*作\s*者\s*[:：]\s*)+/g, '').trim();
  if (cleanAuthor && cleanAuthor === cleanSrc) cleanAuthor = '';
  if (cleanAuthor) return `作者：${cleanAuthor}`;
  if (cleanSrc) return `来源：${cleanSrc}`;
  return '';
}

/** 友好中文来源名（优先使用 dict 映射，其次保留有效 label）。 */
export function formatSourceLabel(sourceId?: string, label?: string): string {
  const sid = String(sourceId ?? '').trim();
  const mapped = SOURCE_LABELS[sid];
  if (mapped) return mapped;
  const rawLabel = String(label ?? '').trim();
  if (rawLabel && rawLabel !== sid) return rawLabel;
  return sid || '未标来源';
}

/** UNKNOWN 或空许可不在界面暴露调试枚举。 */
export function shouldShowLicense(license?: string): boolean {
  const clean = String(license ?? '').trim().toUpperCase();
  return Boolean(clean && clean !== 'UNKNOWN');
}

/** 判定是否为 StoryBible 逆向设定集卡片素材（URI `bible://...` 或 source/sub_type 匹配）。 */
export function isStoryBibleItem(m: MaterialItem): boolean {
  const uri = String(m.origin?.uri ?? '');
  const sid = String(m.origin?.source_id ?? '');
  const sub = String(m.payload?.meta?.sub_type ?? '');
  return uri.startsWith('bible://') || sid === 'story_bible' || sub.startsWith('bible_');
}

export interface ParsedStoryBibleDossier {
  bookName: string;
  role: string;
  chapters: string;
  summary: string;
  progressions: Array<{ stage: string; desc: string }>;
  quotes: string[];
  rawText: string;
}

/** 将 StoryBible 入库素材正文整理为结构化档案读面（无损回退全文）。 */
export function parseStoryBibleDossier(m: MaterialItem): ParsedStoryBibleDossier {
  const raw = String(m.payload?.text ?? m.payload?.excerpt ?? '').trim();
  const bookName = String(m.payload?.meta?.book?.name ?? '');
  const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  let role = '';
  let chapters = '';
  let summary = '';
  const progressions: Array<{ stage: string; desc: string }> = [];
  const quotes: string[] = [];

  for (const line of lines) {
    const mRole = /^(?:定位|身份|角色|role)[:：]\s*(.+)$/i.exec(line);
    if (mRole && !role) { role = mRole[1]; continue; }
    const mChap = /^(?:章节|出现章|证据章|evidence_chapters)[:：]\s*(.+)$/i.exec(line);
    if (mChap && !chapters) { chapters = mChap[1]; continue; }
    const mSum = /^(?:摘要|概述|简介|summary)[:：]\s*(.+)$/i.exec(line);
    if (mSum && !summary) { summary = mSum[1]; continue; }
    const mProg = /^(?:-\s*)?(第\s*\d+[-–]\d+\s*章[^:：]*|Ch\.\d+[-–]\d+[^:：]*)[:：]\s*(.+)$/i.exec(line);
    if (mProg) { progressions.push({ stage: mProg[1], desc: mProg[2] }); continue; }
    const mQuote = /^(?:引证|原文|语录|>)[:：]?\s*(.+)$/.exec(line);
    if (mQuote) { quotes.push(mQuote[1]); continue; }
  }

  if (!summary) {
    summary = stripPreviewNoise(raw, 220);
  }
  return { bookName, role, chapters, summary, progressions, quotes, rawText: raw };
}
