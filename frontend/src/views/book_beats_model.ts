/**
 * book_beats 数据模型与纯函数（从 book_beats.ts 拆出，Wave 3 ≤ 500L 治理）。
 * 纯函数正典（frontend/tests/book_beats.test.ts 通过 book_beats.ts re-export 锁行为）。
 */

// ── 服务端视图形状（契约 §3.29.2 / §3.29） ──────────────────────────────

export interface SceneSpanView {
  sid: string;
  start_line: number;
  end_line: number;
  attrs: Record<string, string>;
}

export interface BeatSpan {
  start_line: number;
  end_line: number;
}

export interface BeatView {
  id: string;
  title: string;
  purpose: string;
  summary: string;
  target_chars: number;
  must_include: string[];
  must_not_include: string[];
  delta: string;
  handoff_to_next: string;
  hook_refs: string[];
  status: string;
  binding: string; // bound | empty | unbound
}

export interface BeatSheetView {
  brief: string;
  beats: BeatView[];
}

export interface BeatIssueRow {
  code: string;
  node_id: string;
  message: string;
  severity: string;
}

export interface ChecksView {
  must_include: { missing: string[]; ok: boolean };
  must_not_include: { hits: string[]; ok: boolean; risk: string };
  chars: { target: number; actual: number; tolerance: number; ok: boolean };
  slop: { score: number; grade: string };
  hooks: Array<{ id: string; keywords: Array<{ kw: string; found: boolean }> }>;
}

export interface CandidateView {
  name: string;
  node_id: string;
  bid: string;
  model: string;
  chars: number;
  target_chars: number;
  created: string;
  checks: ChecksView;
  text: string;
}

export interface LayerRowView {
  name: string;
  cap: number;
  used: number;
  shrunk_tier: number | null;
  trimmed: string[];
}

export interface ContextView {
  manifest: {
    budget: number;
    used: number;
    overflow: boolean;
    floor: number;
    layers: LayerRowView[];
    excluded_secrets: { count?: number; holders?: string[] };
    layer_status: Record<string, string>;
  };
  layers: Record<string, string>;
}

// ── 纯函数（vitest 锁；与后端口径逐条对齐） ─────────────────────────────

export type BeatChipState = 'done' | 'drafting' | 'todo' | 'dropped';

/** 节拍芯片状态映射（04 §4.3：已写绿字 / 起草中蓝边 / 待写灰；dropped 弃用）。 */
export function beatChip(beat: Pick<BeatView, 'status' | 'binding'>): {
  state: BeatChipState;
  label: string;
} {
  if (beat.status === 'dropped') return { state: 'dropped', label: '弃用' };
  if (beat.status === 'done') return { state: 'done', label: '已写' };
  if (beat.binding === 'bound') return { state: 'done', label: '已写' };
  if (beat.status === 'drafting') return { state: 'drafting', label: '起草中' };
  return { state: 'todo', label: '待写' };
}

/** 字数口径镜像（core/tree/count.py::count_chars cjk）：剥 HTML 注释后数非空白字符。 */
export function countCharsStrip(text: string): number {
  let total = 0;
  let inside = false;
  for (const rawLine of String(text ?? '').split('\n')) {
    let line = rawLine;
    if (inside) {
      const end = line.indexOf('-->');
      if (end < 0) continue;
      inside = false;
      line = line.slice(end + 3);
    }
    for (;;) {
      const start = line.indexOf('<!--');
      if (start < 0) break;
      const end = line.indexOf('-->', start + 4);
      if (end < 0) {
        inside = true;
        line = line.slice(0, start);
        break;
      }
      line = line.slice(0, start) + line.slice(end + 3);
    }
    for (const ch of line) {
      if (!/\s/.test(ch)) total += 1;
    }
  }
  return total;
}

/** 场景正文字数（围栏行与闭围栏行不算；锚是注释，剥注释后自然消失）。 */
export function sceneBodyChars(text: string, scene: { start_line: number; end_line: number }): number {
  const lines = String(text ?? '').split('\n');
  const body = lines.slice(scene.start_line, Math.max(scene.start_line, scene.end_line - 1));
  return countCharsStrip(body.join('\n'));
}

/** 预算条分子 = 各层字数之和（硬性口径：不用 manifest.used，前端自行求和）。 */
export function sumLayerChars(rows: ReadonlyArray<LayerRowView>): number {
  return rows.reduce((acc, r) => acc + (Number(r.used) || 0), 0);
}

export function budgetPct(used: number, budget: number): number {
  if (!(budget > 0)) return 100;
  return Math.max(0, Math.min(100, Math.round((used / budget) * 100)));
}

const LAYER_NAMES: Record<string, string> = {
  style: '风格',
  world_rules: '世界规则',
  pov_card: '视角卡',
  facts: '事实',
  hooks: '伏笔',
  cast: '在场卡',
  places: '地点卡',
  recalled: '语义召回',
  recent: '本章尾部',
};

const LAYER_ELASTIC: Record<string, string> = { recent: '弹性 ①', places: '弹性 ②', cast: '弹性 ③' };
const LAYER_NEVER_DROP = new Set(['pov_card', 'hooks']);

export function layerName(key: string): string {
  return LAYER_NAMES[key] || key;
}

/** 一句说明（04 §4.4 ③：如「在场卡 · 弹性 ③ · 收缩至 500 字」）。 */
export function layerNote(
  key: string,
  row: Pick<LayerRowView, 'cap' | 'used' | 'shrunk_tier' | 'trimmed'>,
  status?: string,
): string {
  const parts: string[] = [];
  if (LAYER_ELASTIC[key]) parts.push(LAYER_ELASTIC[key]);
  else if (LAYER_NEVER_DROP.has(key)) parts.push('永不丢弃');
  else parts.push('固定');
  if (status === 'absent') return `${layerName(key)} · ${parts.join('')} · 缺席`;
  if (row.shrunk_tier !== null && row.shrunk_tier !== undefined) {
    parts.push(`收缩至 ${Number(row.cap)} 字`);
  }
  if (row.trimmed && row.trimmed.length) parts.push(`另有 ${row.trimmed.length} 条未展开`);
  return `${layerName(key)} · ${parts.join(' · ')}`;
}

export interface ContractReport {
  passed: number;
  total: number;
  ok: boolean;
  fails: string[];
  leaks: string[];
}

/** 契约检查徽章口径（01 §4.3 后检：must_include / must_not / 字数 / 伏笔关键词）。 */
export function contractReport(checks: ChecksView): ContractReport {
  const fails: string[] = [];
  let total = 0;
  let passed = 0;
  const inc = (ok: boolean, failText: string): void => {
    total += 1;
    if (ok) passed += 1;
    else fails.push(failText);
  };
  inc(checks.must_include.ok, `缺「${checks.must_include.missing.join('」「')}」`);
  inc(checks.must_not_include.ok, '出现禁写词');
  inc(
    checks.chars.ok,
    `字数 ${checks.chars.actual} 超出目标 ${checks.chars.target} ±${Math.round(checks.chars.tolerance * 100)}%`,
  );
  for (const row of checks.hooks || []) {
    const kws = row.keywords || [];
    if (!kws.length) continue;
    const missing = kws.filter((k) => !k.found).map((k) => k.kw);
    inc(!missing.length, `伏笔 ${row.id} 关键词未出现「${missing.join('」「')}」`);
  }
  return { passed, total, ok: passed === total, fails, leaks: [...(checks.must_not_include.hits || [])] };
}

/** 文风徽章（score_slop 档位；展示口径：分级 · 分数）。 */
export function slopBadge(checks: ChecksView): string {
  const g = checks.slop && checks.slop.grade ? checks.slop.grade : '—';
  const s = Number(checks.slop && checks.slop.score) || 0;
  return `文风 ${g} 级 · ${s} 分`;
}

/** 候选正文两行摘要（卡内两行，超长截断）。 */
export function candidateSummary(text: string, maxLines = 2, maxChars = 120): string {
  const lines = String(text ?? '')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  const picked = lines.slice(0, maxLines).join(' ');
  const s = picked.length > maxChars ? `${picked.slice(0, maxChars)}…` : picked;
  return s || '（空）';
}

/** 插入位（0 基行号）：节拍锚行之后一行。start_line 是 1 基的「锚后第一行」。 */
export function insertLineAfterAnchor(
  beats: Record<string, BeatSpan>,
  bid: string,
): number | null {
  const span = beats[bid];
  if (!span || !Number.isFinite(span.start_line) || span.start_line < 1) return null;
  return span.start_line - 1;
}

/** 正文里找 `<!-- ms:beat <bid> -->` 锚行（0 基行号；找不到 null）。 */
export function findAnchorLine(docText: string, bid: string): number | null {
  const needle = `<!-- ms:beat ${bid} -->`;
  const lines = String(docText ?? '').split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].trim() === needle) return i;
  }
  return null;
}

/** 候选稿 → apply hunk（kind: insert，0 基半开 [L, L) + 新行；契约 §3.29）。 */
export function buildInsertHunk(
  text: string,
  line0: number,
): { old_start: number; old_end: number; new_lines: string[] } {
  const norm = String(text ?? '').replace(/\r\n/g, '\n').trim();
  return { old_start: line0, old_end: line0, new_lines: norm ? norm.split('\n') : [''] };
}

/** 左栏对照文本：插入点之前的末尾几行（上一段结尾）。 */
export function contextTail(text: string, line0: number, maxLines = 8): string {
  const lines = String(text ?? '').split('\n');
  const slice = lines.slice(Math.max(0, line0 - maxLines), Math.max(0, line0));
  const body = slice.join('\n').trim();
  return body || '（此处还没有正文）';
}

/** 围栏属性解析（镜像 core/tree/scene_parse.py::_parse_fence 的单引号规则）。 */
export function parseFenceLine(line: string): { sid: string; attrs: Record<string, string> } {
  const s = String(line ?? '').trim();
  const open = '<!-- ms:scene ';
  const close = '-->';
  if (!s.startsWith(open) || !s.endsWith(close)) return { sid: '', attrs: {} };
  const inner = s.slice(open.length, -close.length).trim();
  const tokens: string[] = [];
  let buf = '';
  let inQuotes = false;
  for (const ch of inner) {
    if (ch === '"') {
      inQuotes = !inQuotes;
      continue;
    }
    if (/\s/.test(ch) && !inQuotes) {
      if (buf) tokens.push(buf);
      buf = '';
      continue;
    }
    buf += ch;
  }
  if (buf) tokens.push(buf);
  if (!tokens.length) return { sid: '', attrs: {} };
  const attrs: Record<string, string> = {};
  for (const token of tokens.slice(1)) {
    const i = token.indexOf('=');
    if (i <= 0) continue;
    attrs[token.slice(0, i)] = token.slice(i + 1);
  }
  return { sid: tokens[0], attrs };
}

/** 围栏行序列化（值含空格加双引号；与 parseFenceLine 往返一致）。 */
export function serializeFenceLine(sid: string, attrs: Record<string, string>): string {
  const parts = [`<!-- ms:scene ${sid}`];
  for (const [k, v] of Object.entries(attrs)) {
    if (!k) continue;
    parts.push(/\s/.test(v) ? `${k}="${v}"` : `${k}=${v}`);
  }
  return `${parts.join(' ')} -->`;
}

/** 「看完整提示词」文本：镜像 expand_service._context_section（空层跳过）。 */
export function contextPreviewText(layers: Record<string, string>): string {
  const parts = Object.entries(layers || {})
    .filter(([, text]) => String(text || '').trim())
    .map(([key, text]) => `### ${key}\n${String(text).trim()}`);
  return parts.join('\n\n') || '（本章尚无已写正文与设定）';
}

/** 幽灵段落标题行：「b04 匕首 · 待写 · 目标 380 字」。 */
export function ghostTitle(beat: BeatView): string {
  const st = beatChip(beat);
  return `${beat.id} ${beat.title} · ${st.label} · 目标 ${beat.target_chars} 字`;
}

// ── B1-S3 按拍扩写字数闸门（复用后端既有 expand_max_chars：前端只提示、不重复校验） ──
export const DEFAULT_EXPAND_MAX_CHARS = 1200;
export const HARD_EXPAND_MAX_CHARS = 3000;
export const OVER_EXPAND_TEXT = '超出单次扩写上限，请减少勾选拍数';

/** `GET /api/book` 的 `book.fiction.expand_max_chars`（缺省/坏值回落 1200，按硬顶 3000 收口）。 */
export function expandMaxFromBook(book: unknown): number {
  const fiction = (book as { fiction?: unknown } | null)?.fiction;
  const raw = fiction && typeof fiction === 'object' ? (fiction as Record<string, unknown>).expand_max_chars : null;
  const n = Number(raw);
  return !Number.isFinite(n) || n <= 0 ? DEFAULT_EXPAND_MAX_CHARS : Math.min(n, HARD_EXPAND_MAX_CHARS);
}

export interface ExpandGate {
  picked: number;
  total: number;
  max: number;
  over: boolean;
  label: string;
}

/** 纯函数：勾选拍的 `sum(target_chars)` 与上限比较（后端 400 是兜底闸；这里只提前拦住无效请求）。 */
export function expandGate(beats: readonly BeatView[], pickedIds: readonly string[], maxChars: number): ExpandGate {
  const max = Number.isFinite(maxChars) && maxChars > 0 ? maxChars : DEFAULT_EXPAND_MAX_CHARS;
  const picked = new Set(pickedIds);
  const chosen = beats.filter((b) => picked.has(b.id));
  const total = chosen.reduce((acc, b) => acc + (Number(b.target_chars) || 0), 0);
  const num = (v: number): string => v.toLocaleString('zh-CN');
  const label = chosen.length ? `已选 ${chosen.length} 拍 · 合计 ${num(total)} / ${num(max)} 字` : '';
  return { picked: chosen.length, total, max, over: chosen.length > 0 && total > max, label };
}

/** 纯函数：勾选/取消一拍（顺序按点击先后，取消即移除）。 */
export function toggleExpandPick(picked: readonly string[], bid: string): string[] {
  return picked.includes(bid) ? picked.filter((x) => x !== bid) : [...picked, bid];
}
