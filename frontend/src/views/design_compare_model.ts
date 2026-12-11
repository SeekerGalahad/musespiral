/**
 * B3-S3 `#design` 多图对比 / 情绪板**纯视图模型 / 转换器**（无 DOM、除入参外无 IO）——
 * 从 `design_compare_grid.ts` 拆出以守「单文件 ≤ 400 行」（与 A3 拆 `design_deck_model.ts`
 * 同先例）。数据源三路合并（同 key 先到先得）：预览版本树 `GET /api/media/preview/tree?id=`、
 * 文章 Deck 已渲染图卡（`GET /api/xhs_deck`）、创作篮 `kind=material` 图片素材；就地修图
 * （自动拼 `style_lock.prompt_prefix` → `POST /api/action/edit_image`）、采纳
 * （`POST /api/action/adopt_generated`，先确认）、入篮的**载荷构造**亦在此。
 * `design_compare_grid.ts` 顶层 re-export 这些符号，既有消费面
 * （design_grids.test / design_workbench 兄弟块）零改动。
 */
import { withStylePrefix, type StyleLock } from './design_style_lock';
import { toDeckCards } from './design_deck_model';

/** Pin 上限（设计 §3.5.3-3）；预览 id 形状与 `preview_tree` 同口径（16 位小写 hex）。 */
export const COMPARE_PIN_MAX = 4;
export const PREVIEW_ID_RE = /^[0-9a-f]{16}$/;
export const MATERIAL_ID_RE = /^[0-9a-f]{12}$/;
const PREVIEW_TITLE_MAX = 40;
const TITLE_MAX = 80;
const EMPTY_HINT = '暂无可对比的图：先生成预览图（素材库/提示词中心），或渲染一组多页图卡，或从创作篮带入图片素材。';

export type CompareSource = 'tree' | 'deck' | 'tray';

/** 一张可对比的图：`editBase`=修图父节点；`adoptable`=未采纳的预览 id（否则 ''）。 */
export interface CompareItem {
  key: string; source: CompareSource; id: string; title: string; imageUrl: string;
  editBase: string; adoptable: string; adopted: boolean; version: number;
}
export interface CompareGridSummary { count: number; pinned: number; starred: number; emptyHint: string }
export interface CompareLoadInput { article: string; treeRef?: string }

const asStr = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const materialUrl = (mid: string): string =>
  `/api/materials/file?id=${encodeURIComponent(mid)}&variant=full`;

/** 预览版本树节点 → 对比项（已采纳节点以素材文件为图；修图父节点随之切到素材）。 */
export function treeNodesToItems(payload: unknown): CompareItem[] {
  const nodes = (payload as { nodes?: unknown } | null | undefined)?.nodes;
  if (!Array.isArray(nodes)) return [];
  return nodes.flatMap((row): CompareItem[] => {
    if (!row || typeof row !== 'object') return [];
    const n = row as Record<string, unknown>;
    const pid = asStr(n.preview_id);
    if (!PREVIEW_ID_RE.test(pid)) return [];
    const mid = asStr(n.material_id);
    const adopted = n.adopted === true && MATERIAL_ID_RE.test(mid);
    const instruction = asStr(n.edit_instruction);
    return [{
      key: `tree:${pid}`, source: 'tree', id: pid,
      title: instruction ? `修图：${instruction.slice(0, PREVIEW_TITLE_MAX)}` : `生成 ${String(n.w ?? 0)}×${String(n.h ?? 0)}`,
      imageUrl: adopted ? materialUrl(mid) : `/api/media/preview?id=${encodeURIComponent(pid)}`,
      editBase: adopted ? mid : pid, adoptable: adopted ? '' : pid, adopted, version: 0,
    }];
  });
}

/** 文章 Deck 图卡 → 对比项（只收已渲染 PNG 的卡；图卡非预览，不可采纳/修图）。 */
export const deckPayloadToItems = (payload: unknown): CompareItem[] =>
  toDeckCards(payload)
    .filter((c) => Boolean(c.pngUrl))
    .map((c) => ({
      key: `deck:${c.slideId}`, source: 'deck' as const, id: c.slideId,
      title: c.title, imageUrl: c.pngUrl, editBase: '', adoptable: '',
      adopted: false, version: c.version,
    }));

/** 创作篮图片素材 → 对比项（`kind=material` 且 `ref.materialId` 为 12 位 hex）。 */
export const trayItemsToItems = (
  items: Array<{ kind: string; title?: string; ref?: Record<string, unknown> }>,
): CompareItem[] => items.flatMap((it) => {
  const mid = asStr(it?.ref?.materialId);
  if (!it || it.kind !== 'material' || !MATERIAL_ID_RE.test(mid)) return [];
  return [{
    key: `tray:${mid}`, source: 'tray' as const, id: mid, title: asStr(it.title) || mid,
    imageUrl: materialUrl(mid), editBase: mid, adoptable: '', adopted: true, version: 0,
  }];
});

/** 多路合并去重（同 key 先到先得，保持传入顺序）。 */
export const mergeCompareItems = (...lists: CompareItem[][]): CompareItem[] => {
  const seen = new Set<string>();
  return lists.flat().filter((it) => !seen.has(it.key) && Boolean(seen.add(it.key)));
};

export function togglePin(pinned: readonly string[], key: string): string[] {
  if (pinned.includes(key)) return pinned.filter((k) => k !== key);
  return pinned.length >= COMPARE_PIN_MAX ? [...pinned] : [...pinned, key];
}

/** 视图筛选：`starredOnly` 只留标星；已 Pin 的项恒保留（对比区不因筛选消失）。 */
export const filterCompareItems = (
  items: readonly CompareItem[],
  o: { starredOnly: boolean; starred: ReadonlySet<string>; pinned: readonly string[] },
): CompareItem[] => (!o.starredOnly
  ? [...items]
  : items.filter((it) => o.starred.has(it.key) || o.pinned.includes(it.key)));

export const pinColumnCount = (pinned: number, mode: '2' | '4'): number =>
  Math.max(1, Math.min(pinned, mode === '2' ? 2 : COMPARE_PIN_MAX));

export const compareSummary = (
  items: readonly CompareItem[], pinned: readonly string[], starred: ReadonlySet<string>,
): CompareGridSummary => ({
  count: items.length, pinned: pinned.length, starred: starred.size,
  emptyHint: items.length ? '' : EMPTY_HINT,
});

export const composeEditPrompt = (instruction: string, lock?: StyleLock | null): string =>
  withStylePrefix(instruction, lock);

/** `edit_image` 载荷（`base` 恰一个父节点：预览 id 或素材 id）。 */
export function buildEditRequest(item: CompareItem, prompt: string): Record<string, unknown> {
  const text = String(prompt ?? '').trim();
  if (!text) throw new Error('先写一句修图指令');
  if (!item.editBase) throw new Error('这张图不支持就地修图（没有可回溯的父节点）');
  return { confirm: true, prompt: text, base: item.editBase };
}

/** `adopt_generated` 载荷（标题上限 80 与后端 TITLE_MAX_CHARS 同口径）。 */
export function buildAdoptRequest(item: CompareItem, title = ''): Record<string, unknown> {
  if (!item.adoptable) throw new Error('这张图不可再采纳（已入库或无预览 id）');
  const t = String(title ?? '').trim();
  return { confirm: true, preview_id: item.adoptable, ...(t ? { title: t.slice(0, TITLE_MAX) } : {}) };
}

export interface TrayInput {
  id: string; kind: 'material'; title: string; subtitle: string; ref: Record<string, unknown>;
}

/** 创作篮条目（`id` 稳定去重：同一预览/素材重复入篮只刷新条目）。 */
export const buildTrayInput = (item: CompareItem): TrayInput => {
  const materialId = item.adopted && MATERIAL_ID_RE.test(item.editBase)
    ? item.editBase
    : (item.adopted && MATERIAL_ID_RE.test(item.id) ? item.id : '');
  return {
    id: `design:${item.key}`, kind: 'material', title: item.title.slice(0, TITLE_MAX),
    subtitle: `设计工作台 · ${{ deck: '多页图卡', tree: '预览版本', tray: '素材' }[item.source]}`,
    ref: { materialId, previewId: item.adoptable, source: item.source },
  };
};

/** 网格装载所需的只读辅助（供 `design_compare_grid.ts` 内部调用，非公共面）。 */
export { asStr, materialUrl };
