/**
 * B3-S3 `#design` 多页图卡**纯视图模型**（无 DOM、无 IO）——从 `design_deck_grid.ts`
 * 拆出以守「单文件 ≤ 400 行」（与 A2 拆 `column_editor_ai_bridge` 同先例；#27 接线
 * 需在不越界的前提下把风格锚点带入 deck 重建）。
 *
 * 口径 100% 对齐后端 `studio/xhs_deck_actions._xhs_deck_payload`（WaveB3 §3.5.3-2）：
 * `slides[].png_url`=`/media/<rel>?v=<version>`、B3-S1 `overflow_issues` 形状。
 * `design_deck_grid.ts` 顶层 re-export 这些符号，既有消费面（design_compare_grid /
 * design_grids.test / 兄弟块）零改动。
 */
import type { XhsDeckPayload } from './multimodal_panel';

/** `deck.XHS_HARD_MAX_SLIDES` 兜底（读面未给 `slide_hard_max` 时用）。 */
export const DECK_HARD_MAX_FALLBACK = 18;

export interface DeckOverflowIssue {
  slide_id: string; index: number; estimated_chars: number; budget_chars: number;
  bullet_count: number; budget_bullets: number; estimated_lines: number; max_lines: number;
  severity: string; reason: string;
}

export interface DeckCard {
  slideId: string; title: string; bullets: string[]; version: number;
  pngUrl: string; overflowWarn: boolean; overflowReason: string;
}

export interface DeckGridSummary {
  count: number; hardMax: number; overflow: boolean; issueCount: number; hint: string;
}

/** 读面 `GET /api/xhs_deck`（B3-S1 起含 `overflow_issues`，旧 TS 接口未声明）。 */
export interface DeckGridPayload extends XhsDeckPayload { overflow_issues?: DeckOverflowIssue[] }

const num = (v: unknown, fallback = 0): number =>
  typeof v === 'number' && Number.isFinite(v) ? v : fallback;
export { num };

/** `overflow_issues` 归一：非数组/缺 `slide_id` 的脏项丢弃（不画假告警）。 */
export function parseOverflowIssues(payload: unknown): DeckOverflowIssue[] {
  const raw = (payload as { overflow_issues?: unknown } | null | undefined)?.overflow_issues;
  if (!Array.isArray(raw)) return [];
  const out: DeckOverflowIssue[] = [];
  for (const row of raw) {    if (!row || typeof row !== 'object') continue;
    const o = row as Record<string, unknown>;
    const slide_id = String(o.slide_id ?? '').trim();
    if (!slide_id) continue;
    out.push({
      slide_id, index: num(o.index), estimated_chars: num(o.estimated_chars),
      budget_chars: num(o.budget_chars, 180), bullet_count: num(o.bullet_count),
      budget_bullets: num(o.budget_bullets, 4), estimated_lines: num(o.estimated_lines),
      max_lines: num(o.max_lines), severity: String(o.severity ?? 'warn'),
      reason: String(o.reason ?? ''),
    });
  }
  return out;
}

/** 读面 slides → 卡片视图模型（各字段自兜底；`png_url` 缺失=尚未渲染）。 */
export function toDeckCards(payload: unknown): DeckCard[] {
  const slides = (payload as { slides?: unknown } | null | undefined)?.slides;
  if (!Array.isArray(slides)) return [];
  const issues = new Map(parseOverflowIssues(payload).map((i) => [i.slide_id, i]));
  const out: DeckCard[] = [];
  for (const row of slides) {
    if (!row || typeof row !== 'object') continue;
    const s = row as Record<string, unknown>;
    const slideId = String(s.slide_id ?? '').trim();
    if (!slideId) continue;
    const issue = issues.get(slideId);
    out.push({
      slideId,
      title: String(s.title ?? '').trim() || slideId,
      bullets: Array.isArray(s.bullets)
        ? s.bullets.map((b) => String(b ?? '').trim()).filter(Boolean)
        : [],
      version: Math.max(1, num(s.version, 1)),
      pngUrl: String(s.png_url ?? ''),
      overflowWarn: s.overflow_warn === true || Boolean(issue),
      overflowReason: issue ? issue.reason : '',
    });
  }
  return out;
}

/** 状态条：卡数 / 超单帖上限友好提示 / 溢出预检告警计数。 */
export function deckGridSummary(payload: unknown): DeckGridSummary {
  const cards = toDeckCards(payload);
  const issueCount = parseOverflowIssues(payload).length;
  const src = payload as { slide_hard_max?: unknown; slide_overflow?: unknown } | null;
  const hardMax = Math.max(1, num(src?.slide_hard_max, DECK_HARD_MAX_FALLBACK));
  const overflow = src?.slide_overflow === true || cards.length > hardMax;
  const hint = !cards.length
    ? '尚未生成图卡大纲：点「生成/重建大纲」再「批量渲染 3:4」。'
    : overflow
      ? `⚠ 共 ${cards.length} 张，超小红书单帖上限 ${hardMax} 张——导出前请精选（拆卡不截断，任何 H2 都不丢）。`
      : `共 ${cards.length} 张 3:4 图卡（单帖上限 ${hardMax} 张）。`;
  return { count: cards.length, hardMax, overflow, issueCount, hint };
}

/** 行内编辑表单 → 单卡 `updates`（标题 trim；要点按行拆、去空行）。 */
export function buildSlideUpdates(params: {
  title: string;
  bulletsText: string;
}): Record<string, unknown> {
  const bullets = String(params.bulletsText ?? '').split(/\r?\n/).map((b) => b.trim()).filter(Boolean);
  return { title: String(params.title ?? '').trim(), bullets };
}
