/**
 * `#books` 书籍视图纯逻辑与响应式状态存储（SWR 缓存 + 深链解析 + 卷分组 + 整书聚合阈值）。
 */

import type { BookChapter, BookEngineStatus, BookSearchItem, BookSourceSub, LocalBookItem } from './api';

export type BooksTab = 'search' | 'local' | 'subs' | 'decon';

export interface BooksRouteState {
  tab: BooksTab;
  legacy: boolean;
  search: string;
  bookUrl: string;
  sourceUrl: string;
  name: string;
  localBookId: string;
}

export interface VolumeGroup {
  name: string;
  chapters: Array<BookChapter & { idx: number }>;
}

const VALID_TABS = new Set<BooksTab>(['search', 'local', 'subs', 'decon']);
const VOLUME_RE = /^\s*(第[零一二三四五六七八九十百千万0-9]+[卷部集篇]|卷[零一二三四五六七八九十百千万0-9]+|番外|序幕|终章)/;

/** 解析 `#books?...` 深链，完全向后兼容旧 `books.js` 与 `deconstruct_panel.ts` 全部参数。 */
export function parseBooksHash(hash: string): BooksRouteState {
  const raw = String(hash || '').replace(/^#/, '');
  const qIdx = raw.indexOf('?');
  const qs = qIdx >= 0 ? raw.slice(qIdx + 1) : '';
  const params = new URLSearchParams(qs);

  const legacy = params.get('legacy_books') === '1' || params.get('legacy_books') === 'true';
  const rawTab = (params.get('tab') || '').trim() as BooksTab;
  const bookUrl = (params.get('book') || params.get('bookUrl') || '').trim();
  const sourceUrl = (params.get('source') || params.get('sourceUrl') || '').trim();
  const name = (params.get('name') || params.get('title') || '').trim();
  const localBookId = (params.get('localBookId') || params.get('book_id') || '').trim();
  const search = (params.get('search') || params.get('q') || '').trim();

  let tab: BooksTab = VALID_TABS.has(rawTab) ? rawTab : 'search';
  if (!rawTab && (localBookId || (params.get('sourceUrl') && params.get('bookUrl')))) {
    tab = 'decon';
  }

  return { tab, legacy, search, bookUrl, sourceUrl, name, localBookId };
}

/** 序列化 `#books` 状态为稳定深链 hash。 */
export function serializeBooksHash(state: Partial<BooksRouteState>): string {
  const params = new URLSearchParams();
  const tab = state.tab && VALID_TABS.has(state.tab) ? state.tab : 'search';

  if (tab === 'decon') {
    params.set('tab', 'decon');
    if (state.localBookId) params.set('localBookId', state.localBookId);
    if (state.sourceUrl) params.set('sourceUrl', state.sourceUrl);
    if (state.bookUrl) params.set('bookUrl', state.bookUrl);
    if (state.name) params.set('name', state.name);
  } else if (tab === 'local' || tab === 'subs') {
    params.set('tab', tab);
  } else {
    if (state.bookUrl && state.sourceUrl) {
      params.set('book', state.bookUrl);
      params.set('source', state.sourceUrl);
      if (state.name) params.set('name', state.name);
    } else if (state.search) {
      params.set('search', state.search);
    }
  }

  const qs = params.toString();
  return qs ? `#books?${qs}` : '#books';
}

/** 按「第N卷/部/集」或 `isVolume` 标记将章节表分组；无卷标时全部归入默认卷。 */
export function groupChaptersByVolume(chapters: readonly BookChapter[]): VolumeGroup[] {
  const groups: VolumeGroup[] = [];
  let current: VolumeGroup = { name: '正文目录', chapters: [] };

  chapters.forEach((ch, idx) => {
    const title = String(ch.title || `第 ${idx + 1} 章`).trim();
    const isVolHeader = Boolean(ch.isVolume) || (!ch.url && VOLUME_RE.test(title));
    if (isVolHeader) {
      if (current.chapters.length > 0) groups.push(current);
      current = { name: title, chapters: [] };
      return;
    }
    current.chapters.push({ ...ch, title, idx });
  });

  if (current.chapters.length > 0 || groups.length === 0) {
    groups.push(current);
  }
  return groups;
}

/** 根据快捷预设或起止范围（1-based 闭区间）计算选中章节索引集合。 */
export function selectChapterPreset(
  chapters: readonly BookChapter[],
  preset: 'all' | 'l5' | 'l10' | 'none' | 'range',
  range?: { start: number; end: number },
): Set<number> {
  const out = new Set<number>();
  if (preset === 'none') return out;
  const selectableIdx: number[] = [];
  chapters.forEach((ch, idx) => {
    if (!ch.isVolume && ch.url) selectableIdx.push(idx);
  });

  if (preset === 'all') {
    for (const i of selectableIdx) out.add(i);
    return out;
  }
  if (preset === 'l5') {
    for (const i of selectableIdx.slice(0, 5)) out.add(i);
    return out;
  }
  if (preset === 'l10') {
    for (const i of selectableIdx.slice(0, 10)) out.add(i);
    return out;
  }
  const s = Math.max(1, Math.floor(range?.start ?? 1));
  const e = Math.max(s, Math.floor(range?.end ?? selectableIdx.length));
  for (let pos = s; pos <= Math.min(e, selectableIdx.length); pos += 1) {
    out.add(selectableIdx[pos - 1]);
  }
  return out;
}

/** 按关键词过滤章节标题，返回匹配章节列表（不修改原数组与选中集）。 */
export function filterChapters(
  chapters: readonly (BookChapter & { idx: number })[],
  query: string,
): Array<BookChapter & { idx: number }> {
  const q = query.trim().toLowerCase();
  if (!q) return [...chapters];
  return chapters.filter((ch) => String(ch.title || '').toLowerCase().includes(q));
}

/** 与 `books_bridge.ts` 完全一致的整书聚合阈值：勾选或选中 >30 章即启用 bundle 模式。 */
export function shouldUseBundleMode(selectedCount: number, bundleChecked: boolean): boolean {
  return Boolean(bundleChecked) || selectedCount > 30;
}

/** 编码徽章配色：UTF-8 竹绿 / GB 系琥珀 / Big5 青黛 / 其余灰。 */
export function formatEncodingClass(charset: string | undefined): string {
  const c = String(charset || '').toLowerCase();
  if (!c) return '';
  if (c.startsWith('utf')) return 'jade';
  if (c.startsWith('gb')) return 'amber';
  if (c.startsWith('big5')) return 'indigo';
  return '';
}

/** 字数「万」进位格式（中文书籍习惯）。 */
export function formatWanChars(chars: number | undefined): string {
  const n = Number(chars) || 0;
  if (n >= 10000) return `${(n / 10000).toFixed(1)} 万字`;
  return n > 0 ? `${n.toLocaleString('zh-CN')} 字` : '';
}

const COVER_GRADIENTS: readonly string[] = [
  'linear-gradient(135deg,#3b5bdb,#8b5cf6)',
  'linear-gradient(135deg,#2f9e6e,#0d9488)',
  'linear-gradient(135deg,#d97706,#c9452c)',
  'linear-gradient(135deg,#c9452c,#e07a4f)',
  'linear-gradient(135deg,#5b3bbd,#3b5bdb)',
];

/** 按 id 稳定生成渐变封面背景，同一本书每次渲染颜色一致。 */
export function deterministicCoverGradient(id: string): string {
  const s = String(id || '');
  let h = 0;
  for (let i = 0; i < s.length; i += 1) {
    h = (h * 31 + s.charCodeAt(i)) % 1000;
  }
  return COVER_GRADIENTS[h % COVER_GRADIENTS.length];
}

/** 将 bookengine 常见底层错误翻译为可读中文引导（与 `books_bridge.ts` 同口径）。 */
export function formatBookEngineError(raw: unknown): string {
  const msg = raw instanceof Error ? raw.message : String(raw || '未知错误');
  if (/503|service unavailable|bookengine.*not|未启动|absent/i.test(msg)) {
    return '书源引擎（bookengine）未就绪：可点击顶栏「一键开启演示模式」体验，或检查书源服务状态。';
  }
  if (/timeout|timed out|超时/i.test(msg)) {
    return '书源响应超时：部分外部书源可能较慢，建议更换书源或减少单次拉取章数后重试。';
  }
  return msg;
}

const BOOKS_REFRESH_JOB_KINDS = new Set(['book_export_txt', 'book_fetch', 'localbook_add']);

/** 判断 `job.done` SSE 事件是否应触发 `#books` 静默刷新（如导出 TXT 注册本地书后刷书架）。 */
export function isBooksRefreshJob(data: Record<string, unknown> | null | undefined): boolean {
  if (!data || typeof data !== 'object') return false;
  const nested = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
  const kind = String(data.kind ?? nested?.kind ?? '').trim().toLowerCase();
  return BOOKS_REFRESH_JOB_KINDS.has(kind);
}

export interface BooksStoreSnapshot {
  tab: BooksTab;
  engine: BookEngineStatus | null;
  engineLoading: boolean;
  searchQuery: string;
  searchLoading: boolean;
  searchError: string;
  searchResults: BookSearchItem[];
  searchTotal: number;
  searchHasRun: boolean;
  activeBook: { sourceUrl: string; bookUrl: string; name: string } | null;
  localBooks: LocalBookItem[];
  localLoading: boolean;
  localError: string;
  subs: BookSourceSub[];
  subsLoading: boolean;
  subsError: string;
}

export class BooksStore {
  private snap: BooksStoreSnapshot = {
    tab: 'search',
    engine: null,
    engineLoading: false,
    searchQuery: '',
    searchLoading: false,
    searchError: '',
    searchResults: [],
    searchTotal: 0,
    searchHasRun: false,
    activeBook: null,
    localBooks: [],
    localLoading: false,
    localError: '',
    subs: [],
    subsLoading: false,
    subsError: '',
  };

  private listeners = new Set<() => void>();
  private swrLocalTs = 0;
  private swrSubsTs = 0;
  private swrEngineTs = 0;

  getSnapshot(): BooksStoreSnapshot {
    return this.snap;
  }

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private emit(): void {
    for (const fn of this.listeners) fn();
  }

  patch(partial: Partial<BooksStoreSnapshot>): void {
    this.snap = { ...this.snap, ...partial };
    this.emit();
  }

  isLocalFresh(ttlMs = 15_000): boolean {
    return this.swrLocalTs > 0 && Date.now() - this.swrLocalTs < ttlMs;
  }

  markLocalLoaded(books: LocalBookItem[]): void {
    this.swrLocalTs = Date.now();
    this.patch({ localBooks: books, localLoading: false, localError: '' });
  }

  isSubsFresh(ttlMs = 15_000): boolean {
    return this.swrSubsTs > 0 && Date.now() - this.swrSubsTs < ttlMs;
  }

  markSubsLoaded(subs: BookSourceSub[]): void {
    this.swrSubsTs = Date.now();
    this.patch({ subs, subsLoading: false, subsError: '' });
  }

  isEngineFresh(ttlMs = 15_000): boolean {
    return this.swrEngineTs > 0 && Date.now() - this.swrEngineTs < ttlMs;
  }

  markEngineLoaded(engine: BookEngineStatus): void {
    this.swrEngineTs = Date.now();
    this.patch({ engine, engineLoading: false });
  }

  invalidateSwr(): void {
    this.swrLocalTs = 0;
    this.swrSubsTs = 0;
    this.swrEngineTs = 0;
  }
}
