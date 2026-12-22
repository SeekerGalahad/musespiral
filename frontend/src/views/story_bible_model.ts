/**
 * 逆向设定集（Story Bible）· 纯模型层（SB-M3 + 出口 A 增量更新 + 出口 D 直通写作台）。
 * 类型 + 纯函数 + 请求薄封装；DOM 在 `story_bible_view.ts` 与二级懒加载块 `story_bible_bridge.ts`。
 */

import type { MatrixNode } from './book_plot_matrix_model';
import type { PlotSnapshot } from './book_plot_matrix';
import { getJSON, postJSON, type RequestOptions } from '../core/api';

// ── 后端返回形状（studio/bible_actions.py + services/fiction/bible_library.py）──

export type AdoptStatus = 'none' | 'synced' | 'changed';
export type AdoptStatusFilter = 'all' | AdoptStatus;
export type BookImportMode = 'skeleton' | 'full';

export interface BibleCardRow {
  id: string;
  item_id: string;
  sub_type: string;
  path: string;
  label: string;
  role: string;
  summary: string;
  evidence_chapters: number[];
  adopt_status?: AdoptStatus;
  material_id?: string;
}

export interface BibleColumn {
  id: string;
  label: string;
  items: BibleCardRow[];
}

export interface BibleScorecard {
  chapter_coverage_ratio?: number;
  quote_grounding_ratio?: number;
  alias_merge_count?: number;
  plotlines_count?: number;
  failed_cards_count?: number;
  pass_coverage?: boolean;
  pass_grounding?: boolean;
  [key: string]: unknown;
}

export interface BibleLibrary {
  ok: boolean;
  book_hash: string;
  book_title: string;
  status: string;
  manifest: Record<string, unknown>;
  usage?: Record<string, unknown> | null;
  quota_plan?: Record<string, unknown> | null;
  scorecard: BibleScorecard | null;
  columns: BibleColumn[];
  totals: Record<string, number>;
}

export interface BibleCardDetail {
  ok: boolean;
  sub_type: string;
  item_id: string;
  card: Record<string, unknown>;
  yaml: string;
}

export interface FieldDiff {
  field: string;
  label: string;
  before: string;
  after: string;
}

export interface AdoptDiffItem {
  sub_type: string;
  item_id: string;
  label: string;
  material_id: string;
  status: AdoptStatus;
  diffs: FieldDiff[];
}

export interface AdoptDiffResponse {
  ok: boolean;
  book_hash: string;
  items: AdoptDiffItem[];
  summary: { total: number; new: number; synced: number; changed: number };
}

export interface BookListItem {
  slug: string;
  title?: string;
  kind?: string;
  chars?: number;
}

export interface BookPreviewCodexRow {
  sub_type: string;
  item_id: string;
  label: string;
  codex_type: string;
  codex_id: string;
  action: 'create' | 'update' | 'skip' | 'rename_create';
  renamed_from: string;
}

export interface BookPreviewHookRow {
  id: string;
  title: string;
  summary: string;
  tier: 'major' | 'minor';
  selected: boolean;
  action: 'create' | 'update' | 'skip';
  existing_hook_id: string;
}

export interface BookImportPreview {
  ok: boolean;
  book_hash: string;
  slug: string;
  book_exists: boolean;
  mode: BookImportMode;
  on_conflict: 'skip' | 'replace';
  codex: BookPreviewCodexRow[];
  codex_counts: { create: number; update: number; skip: number; rename_create: number; unsupported: number };
  hooks: BookPreviewHookRow[];
  hooks_total: number;
  hook_counts: { create: number; update: number; skip: number };
}

/** 矩阵节点 = 复用模块的 `MatrixNode` + 后端多带的 `chapter`（供章号→节点 id 命中）。 */
export type BibleMatrixNode = MatrixNode & { chapter?: number };

export interface BibleMatrix {
  nodes: readonly BibleMatrixNode[];
  cards: PlotSnapshot['cards'];
  hooks: PlotSnapshot['hooks'];
  appearances?: PlotSnapshot['appearances'];
  axis?: string;
  currentChapter?: number;
  [key: string]: unknown;
}

export interface BibleListItem {
  book_hash: string;
  book_title: string;
  status: string;
  chapters_total: number;
  cards_count?: number;
  updated_at: string;
}

const BIBLE_URL = '/api/deconstruct/bible';

// ── 纯函数（vitest 锁行为）────────────────────────────────────────────

export const BIBLE_COLUMNS_FALLBACK: ReadonlyArray<{ id: string; label: string }> = [
  { id: 'characters', label: '人物' },
  { id: 'main', label: '主线' },
  { id: 'subplots', label: '支线' },
  { id: 'world', label: '世界观' },
  { id: 'hooks', label: '伏笔' },
  { id: 'craft', label: '技法' },
];

/** 六栏计数（列序恒为后端 COLUMNS 顺序；缺栏补 0，不多不少六栏）。 */
export function columnSubtotals(lib: Pick<BibleLibrary, 'columns'>): Array<{ id: string; label: string; count: number }> {
  const byId = new Map((lib.columns || []).map((c) => [c.id, c]));
  return BIBLE_COLUMNS_FALLBACK.map((base) => {
    const col = byId.get(base.id);
    return { id: base.id, label: (col && col.label) || base.label, count: (col && col.items ? col.items.length : 0) };
  });
}

/** 六栏卡片纯前端过滤（同步状态 + 关键词，零请求）。 */
export function filterColumnItems(
  items: readonly BibleCardRow[],
  statusFilter: AdoptStatusFilter,
  query: string,
): BibleCardRow[] {
  const q = String(query || '').trim().toLowerCase();
  return (items || []).filter((row) => {
    const st: AdoptStatus = row.adopt_status || 'none';
    if (statusFilter !== 'all' && st !== statusFilter) return false;
    if (!q) return true;
    const hay = `${row.label || ''} ${row.role || ''} ${row.summary || ''} ${row.item_id || ''}`.toLowerCase();
    return hay.includes(q);
  });
}

/** 勾选键（同 id 跨栏不撞：`sub_type/item_id`，与后端 adopt 选择器同形态）。 */
export function selectionKey(subType: string, itemId: string): string {
  return `${String(subType || '').trim()}/${String(itemId || '').trim()}`;
}

/** 勾选集合 → 请求体条目（去重 + 稳定排序：同一勾选任意次请求逐字节相等）。 */
export function selectionItems(picked: Iterable<string>): Array<{ sub_type: string; item_id: string }> {
  return Array.from(new Set(picked))
    .filter((key) => key.indexOf('/') > 0 && key.indexOf('/') < key.length - 1)
    .map((key) => ({ sub_type: key.slice(0, key.indexOf('/')), item_id: key.slice(key.indexOf('/') + 1) }))
    .sort((a, b) => `${a.sub_type}/${a.item_id}`.localeCompare(`${b.sub_type}/${b.item_id}`));
}

export interface AdoptPayloadOptions {
  onConflict?: 'skip' | 'replace' | 'error';
  perItemPolicy?: Record<string, 'skip' | 'replace'>;
}

export function adoptPayload(
  bookHash: string,
  picked: Iterable<string>,
  opts?: AdoptPayloadOptions,
): Record<string, unknown> {
  const body: Record<string, unknown> = { confirm: true, book_hash: String(bookHash), items: selectionItems(picked) };
  if (opts?.onConflict) body.on_conflict = opts.onConflict;
  if (opts?.perItemPolicy && Object.keys(opts.perItemPolicy).length) body.per_item_policy = opts.perItemPolicy;
  return body;
}

export function adoptConfirmMessage(count: number, bookTitle: string): string {
  return `将把 ${count} 张设定卡入素材库《${String(bookTitle || '未命名')}》· 逆向设定集` +
    `（幂等 URI，重复采纳零重复行；可随时墓碑删除）。确认入库？`;
}

export interface ImportBookParams {
  bookHash: string;
  slug: string;
  createBook?: { title: string; kind?: string };
  mode: BookImportMode;
  onConflict: 'skip' | 'replace';
  pickedKeys: Iterable<string>;
  hookIds?: string[];
}

export function importBookPayload(params: ImportBookParams): Record<string, unknown> {
  const body: Record<string, unknown> = {
    confirm: true,
    book_hash: String(params.bookHash),
    slug: String(params.slug).trim(),
    mode: params.mode,
    on_conflict: params.onConflict,
    items: selectionItems(params.pickedKeys),
  };
  if (params.createBook) body.create_book = params.createBook;
  if (params.hookIds && params.hookIds.length) body.hook_ids = params.hookIds;
  return body;
}

export function suggestBookSlug(title: string): string {
  const ascii = String(title || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  if (ascii && /^[a-z0-9]/.test(ascii)) return ascii.slice(0, 40);
  return 'new-book';
}

export function resolvePayload(bookHash: string, yaml: string, resume: boolean): Record<string, unknown> {
  const body: Record<string, unknown> = { confirm: true, book_hash: String(bookHash), yaml: String(yaml ?? '') };
  if (resume) body.resume = true;
  return body;
}

export function resumeConfirmMessage(): string {
  return '保存消歧表并续跑 Phase 3 合成 + Phase 4 核验（Phase 1 账本缓存零调用、Phase 2 零重跑，' +
    '人工修正不会被重裁决覆盖）——将发起 LLM 调用，确认？';
}

/** 运行期/终态消耗摘要（实耗调用/Token/缓存命中/耗时；旧产物回退读缓存指纹）。 */
export function usageHeadline(lib: Pick<BibleLibrary, 'usage' | 'manifest'>): string {
  const u = (lib.usage || (lib.manifest?.usage as Record<string, unknown> | undefined)) ?? null;
  const fmt = (v: unknown): string => {
    const n = Number(v || 0);
    if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
    if (n >= 10_000) return `${(n / 10_000).toFixed(1)}万`;
    return Math.round(n).toLocaleString('zh-CN');
  };
  if (u && typeof u === 'object' && (Number(u.calls || 0) > 0 || Number(u.cache_hits || 0) > 0)) {
    const parts: string[] = [`实耗：调用 ${Number(u.calls || 0)} 次`];
    const tokIn = Number(u.tokens_in || 0);
    const tokOut = Number(u.tokens_out || 0);
    const tokReas = Number(u.tokens_reasoning || 0);
    if (tokIn > 0 || tokOut > 0) {
      parts.push(`Token 入 ${fmt(tokIn)} / 出 ${fmt(tokOut)}${tokReas > 0 ? `（含思考 ${fmt(tokReas)}）` : ''}`);
    } else if (Number(u.chars_in || 0) > 0 || Number(u.chars_out || 0) > 0) {
      parts.push(`字符 入 ${fmt(u.chars_in)} / 出 ${fmt(u.chars_out)}`);
    }
    if (Number(u.cache_hits || 0) > 0) parts.push(`缓存命中 ${Number(u.cache_hits)}`);
    const sec = Number(u.elapsed_s || 0);
    if (sec > 0) parts.push(sec >= 60 ? `耗时 ${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s` : `耗时 ${Math.round(sec)}s`);
    return parts.join(' · ');
  }
  const fp = lib.manifest?.cache_fingerprint as Record<string, unknown> | undefined;
  const finished = String(lib.manifest?.finished_at || lib.manifest?.updated_at || '').replace('T', ' ');
  if (fp && (fp.ledger_chapters || fp.cards)) {
    return `缓存指纹：账本 ${Number(fp.ledger_chapters || 0)} 章 · 设定卡 ${Number(fp.cards || 0)} 张${finished ? ` · 更新于 ${finished}` : ''}`;
  }
  return '';
}

/** 体检卡 → 一行体检文案（缺项如实写「未测」，绝不编造达标）。 */
export function scoreHeadline(lib: Pick<BibleLibrary, 'scorecard'>): string {
  const s = lib.scorecard;
  if (!s) return '体检卡：未跑 Phase 4（先跑完四阶段）';
  const pct = (v: unknown): string => (typeof v === 'number' ? `${Math.round(v * 1000) / 10}%` : '未测');
  const ok = Boolean(s.pass_coverage) && Boolean(s.pass_grounding);
  return `覆盖率 ${pct(s.chapter_coverage_ratio)} · 引证接地率 ${pct(s.quote_grounding_ratio)} · ` +
    `别名合并 ${s.alias_merge_count ?? 0} · 脉络 ${s.plotlines_count ?? 0}` +
    `（合格线 98% / 80%：${ok ? '双达标' : '未双达标'}）`;
}

/** 消歧表前端形状校验（真校验在后端 YAML 解析；这里只挡明显不完整的文本，省一次往返）。 */
export function resolutionCheck(text: string): { ok: boolean; message: string } {
  const raw = String(text ?? '');
  if (!raw.trim()) return { ok: false, message: '消歧表为空——先跑到 awaiting_review 再校正' };
  if (!/^characters\s*:/m.test(raw) && !/^name_map\s*:/m.test(raw)) {
    return { ok: false, message: '缺少 characters/name_map 顶层键——人工消歧表应保留 Phase 2 的骨架' };
  }
  return { ok: true, message: '' };
}

/** matrix 响应 → `openPlotMatrix({load})` 期望的 `PlotSnapshot`（scenes 为空，完整透传 appearances）。 */
export function buildMatrixSnapshot(matrix: BibleMatrix | null, warnings: string[] = []): PlotSnapshot {
  const nodes = (matrix && matrix.nodes) || [];
  const currentChapter = Number((matrix && matrix.currentChapter) || 0);
  return {
    nodes,
    cards: (matrix && matrix.cards) || [],
    hooks: (matrix && matrix.hooks) || [],
    appearances: (matrix && matrix.appearances) || [],
    scenes: [],
    currentNodeId: nodeIdOfChapter(nodes, currentChapter),
    currentChapter,
    warnings: warnings.length ? warnings : undefined,
  };
}

/** 章号 → 矩阵节点 id（卷/章两级树按章号命中；找不到回空串，不猜）。 */
export function nodeIdOfChapter(nodes: readonly BibleMatrixNode[], chapter: number): string {
  for (const node of nodes) {
    if (node.kind === 'chapter' && Number(node.chapter) === chapter) return node.id;
    const hit = node.children ? nodeIdOfChapter(node.children, chapter) : '';
    if (hit) return hit;
  }
  return '';
}

/** 矩阵节点 id（`ch12`）→ 章号；解析不出 → 0（调用方据此不回跳）。 */
export function chapterOfNodeId(nodeId: string): number {
  const m = /^ch(\d+)$/.exec(String(nodeId || ''));
  return m ? Number(m[1]) : 0;
}

/** 章锚文案（卡片行右侧小字）。 */
export function chapterSpanLabel(chapters: number[]): string {
  const list = (chapters || []).filter((c) => Number.isFinite(c));
  if (!list.length) return '无章锚';
  const min = Math.min(...list);
  const max = Math.max(...list);
  return min === max ? `第 ${min} 章` : `第 ${min}–${max} 章（${list.length} 处）`;
}

// ── 网络动作（薄封装便于桩测） ───────────────────────────────────────

export function listBiblesRequest(opts?: RequestOptions): Promise<{ ok: boolean; items: BibleListItem[] }> {
  return getJSON<{ ok: boolean; items: BibleListItem[] }>(`${BIBLE_URL}?section=list`, opts);
}

export function listBooksRequest(opts?: RequestOptions): Promise<{ ok: boolean; books: BookListItem[] }> {
  return getJSON<{ ok: boolean; books: BookListItem[] }>('/api/books', opts);
}

export function libraryRequest(bookHash: string, opts?: RequestOptions): Promise<BibleLibrary> {
  return getJSON<BibleLibrary>(`${BIBLE_URL}?book_hash=${encodeURIComponent(bookHash)}`, opts);
}

export function resolutionRequest(bookHash: string, opts?: RequestOptions): Promise<{ yaml: string; exists: boolean }> {
  return getJSON(`${BIBLE_URL}?book_hash=${encodeURIComponent(bookHash)}&section=resolution`, opts);
}

export function cardRequest(bookHash: string, subType: string, itemId: string, opts?: RequestOptions): Promise<BibleCardDetail> {
  return getJSON<BibleCardDetail>(`${BIBLE_URL}?book_hash=${encodeURIComponent(bookHash)}&section=card` +
    `&sub_type=${encodeURIComponent(subType)}&item_id=${encodeURIComponent(itemId)}`, opts);
}

export function matrixRequest(bookHash: string, opts?: RequestOptions): Promise<BibleMatrix> {
  return getJSON<BibleMatrix>(`${BIBLE_URL}?book_hash=${encodeURIComponent(bookHash)}&section=matrix&lens=characters`, opts);
}

export function adoptDiffRequest(
  bookHash: string,
  pickedKeys?: Iterable<string>,
  opts?: RequestOptions,
): Promise<AdoptDiffResponse> {
  const keys = pickedKeys ? Array.from(new Set(pickedKeys)).join(',') : '';
  const q = keys ? `&items=${encodeURIComponent(keys)}` : '';
  return getJSON<AdoptDiffResponse>(`${BIBLE_URL}?book_hash=${encodeURIComponent(bookHash)}&section=adopt_diff${q}`, opts);
}

export function bookPreviewRequest(
  bookHash: string,
  params: {
    slug?: string;
    mode?: BookImportMode;
    onConflict?: 'skip' | 'replace';
    pickedKeys?: Iterable<string>;
    hookIds?: string[];
  },
  opts?: RequestOptions,
): Promise<BookImportPreview> {
  const qs = new URLSearchParams({
    book_hash: String(bookHash),
    section: 'book_preview',
    mode: params.mode || 'skeleton',
    on_conflict: params.onConflict || 'skip',
  });
  if (params.slug) qs.set('slug', params.slug);
  if (params.pickedKeys) {
    const keys = Array.from(new Set(params.pickedKeys)).join(',');
    if (keys) qs.set('items', keys);
  }
  if (params.hookIds !== undefined) qs.set('hook_ids', params.hookIds.join(','));
  return getJSON<BookImportPreview>(`${BIBLE_URL}?${qs.toString()}`, opts);
}

export function resolveRequest(bookHash: string, yaml: string, resume: boolean, opts?: RequestOptions): Promise<Record<string, unknown>> {
  return postJSON('/api/deconstruct/bible/resolve', resolvePayload(bookHash, yaml, resume), opts);
}

export function adoptRequest(
  bookHash: string,
  picked: Iterable<string>,
  payloadOpts?: AdoptPayloadOptions,
  reqOpts?: RequestOptions,
): Promise<Record<string, unknown>> {
  // 兼容旧调用签名 adoptRequest(hash, picked, { fetchImpl })
  if (payloadOpts && 'fetchImpl' in payloadOpts) {
    return postJSON('/api/deconstruct/bible/adopt', adoptPayload(bookHash, picked), payloadOpts as RequestOptions);
  }
  return postJSON('/api/deconstruct/bible/adopt', adoptPayload(bookHash, picked, payloadOpts), reqOpts);
}

export function importBookRequest(params: ImportBookParams, opts?: RequestOptions): Promise<Record<string, unknown>> {
  return postJSON('/api/deconstruct/bible/import-book', importBookPayload(params), opts);
}

export function retryFailedCardsRequest(bookHash: string, opts?: RequestOptions): Promise<Record<string, unknown>> {
  return postJSON('/api/deconstruct/run', {
    confirm: true,
    mode: 'story_bible',
    book_hash: String(bookHash),
    retry_failed_cards: true,
  }, opts);
}
