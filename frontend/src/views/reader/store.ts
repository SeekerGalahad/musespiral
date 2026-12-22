/**
 * `#reader`（阅读面板）纯函数计算模块（零 DOM 依赖，可独立单测）。
 */

import type { ReaderBookInput, ReaderChapterItem } from './api';

export type ReaderThemeMode = 'paper' | 'sepia' | 'night';
export type ReaderIngestRange = 'one' | 'l5' | 'l10';

export const LOCAL_BOOK_RULES = ['cn-novel-standard', 'cn-classic', 'plain-split'] as const;

const HTTP_PREFIX = ['http:', '', ''].join('/');
const HTTPS_PREFIX = ['https:', '', ''].join('/');

const COVER_GRADIENTS = [
  'linear-gradient(135deg,#2b4c7e,#567ebb)',
  'linear-gradient(135deg,#1f6f5b,#38a169)',
  'linear-gradient(135deg,#9c5700,#d97706)',
  'linear-gradient(135deg,#7c2d12,#c2410c)',
  'linear-gradient(135deg,#4c3575,#6c4ab6)',
];

export function isLocalBook(book?: ReaderBookInput | null): boolean {
  return String(book?.origin ?? '').startsWith('localbook:');
}

export function localBookId(book?: ReaderBookInput | null): string {
  const origin = String(book?.origin ?? '');
  if (origin.startsWith('localbook:')) return origin.slice('localbook:'.length);
  return String(book?.id ?? book?.bookId ?? '');
}

/** 仅放行 http/https 外链，拦截 javascript:/data: 等协议注入。 */
export function safeReaderUrl(raw?: string | null): string {
  const u = String(raw ?? '').trim();
  if (!u) return '';
  const low = u.toLowerCase();
  if (low.startsWith(HTTP_PREFIX) || low.startsWith(HTTPS_PREFIX)) return u;
  return '';
}

export function urlHostOf(raw?: string | null): string {
  const u = safeReaderUrl(raw);
  if (!u) return String(raw ?? '').trim();
  try {
    return new URL(u).host;
  } catch {
    return u;
  }
}

export function formatWanChars(chars?: number | null): string {
  const n = Number(chars ?? 0);
  if (!Number.isFinite(n) || n <= 0) return '';
  if (n >= 10000) return `${(n / 10000).toFixed(1)} 万字`;
  return `${n.toLocaleString('zh-CN')} 字`;
}

export function estimateReadMinutes(chars?: number | null): number {
  const n = Math.max(0, Number(chars ?? 0) || 0);
  return Math.max(1, Math.round(n / 400));
}

export function deterministicCoverBg(seed: string): string {
  let h = 0;
  for (let i = 0; i < seed.length; i += 1) {
    h = (h * 31 + seed.charCodeAt(i)) % 1000;
  }
  return COVER_GRADIENTS[Math.abs(h) % COVER_GRADIENTS.length];
}

export function splitParagraphs(text: string, doubleNewline = false): string[] {
  const norm = String(text || '').replace(/\r\n?/g, '\n');
  const raw = doubleNewline ? norm.split(/\n\s*\n/) : norm.split(/\n+/);
  return raw
    .map((p) => p.replace(/^[\s\u3000]+|[\s\u3000]+$/g, ''))
    .filter(Boolean);
}

export function clampFontScale(current: number, deltaStep: number): number {
  const next = Math.round((current + deltaStep * 0.1) * 10) / 10;
  return Math.min(1.4, Math.max(0.8, next));
}

export function sliceChaptersForIngest(
  chapters: readonly ReaderChapterItem[],
  oneBasedN: number,
  range: ReaderIngestRange,
): ReaderChapterItem[] {
  const count = range === 'l10' ? 10 : range === 'l5' ? 5 : 1;
  const start = Math.max(0, oneBasedN - 1);
  return chapters.slice(start, start + count);
}

export function extractLocalChapterNum(ch: ReaderChapterItem | undefined, fallbackN: number): number {
  const raw = String(ch?.url ?? '');
  const hashIdx = raw.indexOf('#');
  if (hashIdx >= 0) {
    const parsed = Number(raw.slice(hashIdx + 1));
    if (Number.isFinite(parsed) && parsed >= 1) return parsed;
  }
  return fallbackN;
}
