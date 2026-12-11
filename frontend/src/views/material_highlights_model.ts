/**
 * P2-1 Highlight 纯逻辑模型（零 DOM——vitest 直测；挂载面见
 * material_highlights.ts，同 design_*_model / book_plot_matrix_model 先例）。
 * 正典=素材架构 P2 详细设计 §1.2/§3.2：坐标口径=宿主正文的 Unicode 码点
 * （JS String.length/Range 是 UTF-16 单元口径，前后端互转防 Emoji 错位）。
 *
 * 唯一外部依赖=core/staging_tray（静态引用，落点 `addHighlightToTray`）。
 */
import { stagingTray } from '../core/staging_tray';

export const MIN_SELECTION_CP = 4;
export const HL_COLORS = ['vermilion', 'indigo', 'jade', 'amber', 'slate'] as const;

export interface HighlightRow {
  id: string;
  quote: string;
  note?: string;
  color?: string;
  start?: number | null;
  end?: number | null;
  anchored?: boolean;
  drifted?: boolean;
  match_kind?: string;
}

/** 划词采集（start/end 为宿主正文码点区间；采集口已做换行归一）。 */
export interface SelectionCapture {
  quote: string;
  start: number;
  end: number;
  context_prefix: string;
  context_suffix: string;
}

export interface MarkRange { start: number; end: number; hlId: string; color?: string }

/** 挂载依赖契约（纯类型面；生产缺省走 DOM Selection/动态 import core/*）。 */
export interface HighlightsDeps {
  materialId: () => string | null;
  parentTitle?: () => string;
  fetchImpl?: (path: string) => Promise<unknown>;
  postImpl?: (path: string, body: unknown) => Promise<unknown>;
  copyImpl?: (text: string) => boolean | Promise<boolean>;
  trayAddImpl?: (input: Record<string, unknown>) => unknown;
  /** 缺省走 DOM Selection（生产）；测试注入选区。 */
  selectionImpl?: (host: HTMLElement) => SelectionCapture | null;
}

export interface HighlightsHandle {
  refresh: () => Promise<void>;
  destroy: () => void;
}

/** UTF-16 偏移 → 码点数（提交后端 start/end 前必转，§1.2.2）。 */
export function utf16ToCodePoint(text: string, utf16Idx: number): number {
  const idx = Math.max(0, Math.min(Math.floor(utf16Idx || 0), String(text ?? '').length));
  return Array.from(String(text ?? '').slice(0, idx)).length;
}

/** 码点数 → UTF-16 偏移（后端回传坐标的还原）。 */
export function codePointToUtf16(text: string, cpIdx: number): number {
  const cps = Array.from(String(text ?? ''));
  const n = Math.max(0, Math.min(Math.floor(cpIdx || 0), cps.length));
  return cps.slice(0, n).reduce((acc, ch) => acc + ch.length, 0);
}

export const normalizeTextNewlines = (text: string): string =>
  String(text ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');

export const highlightCitationToken = (mid: string, hlId: string): string => `[@${mid}#hl:${hlId}]`;

/** add 动作载荷（纯构造）：confirm 闸门 + 码点坐标 + 上下文快照。 */
export function addHighlightPayload(
  materialId: string, cap: SelectionCapture, color: string, note = '',
): Record<string, unknown> {
  return { confirm: true, action: 'add', material_id: materialId, quote: cap.quote,
    start: cap.start, end: cap.end, context_prefix: cap.context_prefix,
    context_suffix: cap.context_suffix, note, color };
}

/** 高亮入创作篮（§1.5.4 精确形状；零修改 staging_tray.ts 的 kind 白名单）。 */
export function trayInputForHighlight(
  materialId: string, hl: HighlightRow, parentTitle = '',
): Record<string, unknown> {
  return { id: `hl:${materialId}:${hl.id}`, kind: 'material',
    title: String(hl.quote ?? '').slice(0, 40),
    subtitle: hl.note || parentTitle || undefined,
    ref: { material_id: materialId, highlight_id: hl.id, sub_kind: 'highlight',
      quote: hl.quote, note: hl.note ?? '' } };
}

/** 高亮入创作篮的落点（挂载面缺省走此处）：**静态**引用 staging_tray，避免在
 *  P2 chunk 里动态 import 入口 chunk 的模块——那会迫使 app.js 额外导出一个
 *  staging_tray 命名空间对象（+~150 字符原始 / +~66 B gzip），撑破 11,878 B 硬门。 */
export function addHighlightToTray(input: Record<string, unknown>): void {
  stagingTray.add(input as never);
}

/** 纯函数：按码点区间把各文本节点切成有序段（hlId=null 为未标记段）。 */
export function splitSegments(
  nodeTexts: string[], marks: MarkRange[],
): Array<Array<{ text: string; hlId: string | null }>> {
  const chars = nodeTexts.map((t) => Array.from(String(t ?? '')));
  const starts: number[] = [];
  let acc = 0;
  for (const c of chars) { starts.push(acc); acc += c.length; }
  const at = (abs: number): MarkRange | null => marks.find((m) => abs >= m.start && abs < m.end) ?? null;
  return chars.map((c, i) => {
    const out: Array<{ text: string; hlId: string | null }> = [];
    let idx = 0;
    while (idx < c.length) {
      const cur = at(starts[i] + idx);
      let j = idx + 1;
      while (j < c.length && at(starts[i] + j) === cur) j += 1;
      out.push({ text: c.slice(idx, j).join(''), hlId: cur ? cur.hlId : null });
      idx = j;
    }
    return out;
  });
}

/** 纯函数：行 → 宿主码点区间（精确位优先，其次首现；脱锚 null）。 */
export function resolveMarkRange(hostText: string, hl: HighlightRow): MarkRange | null {
  const quote = String(hl.quote ?? '');
  if (!quote || hl.anchored === false) return null;
  const cps = Array.from(String(hostText ?? ''));
  const s = typeof hl.start === 'number' ? hl.start : -1;
  const e = typeof hl.end === 'number' ? hl.end : -1;
  if (s >= 0 && e > s && cps.slice(s, e).join('') === quote) {
    return { start: s, end: e, hlId: hl.id, color: hl.color };
  }
  const idx = String(hostText ?? '').indexOf(quote);
  if (idx < 0) return null;
  const cpStart = utf16ToCodePoint(String(hostText ?? ''), idx);
  return { start: cpStart, end: cpStart + Array.from(quote).length, hlId: hl.id, color: hl.color };
}
