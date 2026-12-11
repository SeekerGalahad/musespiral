/**
 * `#material` →「⚡ 送入流水线」弹窗的**前置过滤渲染**（Lane 3 / S4，正典 §4.2-6）。
 *
 * 从 `material_books_panel.ts` 拆出（原文件已 419 行 > 400 行门；正典明文
 * 「若超过 400 行，将弹窗过滤渲染拆至同级 `material_pipeline_picker.ts`」）。
 *
 * 行为：并拉 `GET /api/pipelines/recipes` 与 `GET /api/pipelines`——
 *  - 官方配方按当前选中素材类型**前置**：命中类型的排最前并高亮「推荐匹配」，
 *    每条标「单文件处理 / 兼容数」；
 *  - 不兼容的配方与用户自建流水线灰显并写明原因（不删除，仍可点）。
 *
 * 选中素材只有 `type`（video/audio/text/image/...），没有扩展名——扩展名级的
 * 深层兼容判定归画布页的 `GET /api/pipelines/preflight`（本弹窗只做类型级
 * 前置过滤，不猜测后缀）。
 */
import { getJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { buildWorkflowHash } from '../core/workflow_context';
import type { PipelineListEntry } from './material_books_panel';
import type { RecipeView } from './pipeline_recipes_view';

export interface PickedRecipe extends RecipeView {
  compatible: boolean;
  reason: string;
  /** 选中素材中类型命中本条配方的条数 / 选中总数（「兼容数」口径）。 */
  compatibleCount: number;
  totalCount: number;
}

export interface PickedPipeline extends PipelineListEntry {
  compatible: boolean;
}

/** 官方配方按选中素材类型排序 + 兼容判定（纯函数，vitest 锁行为）。 */
export function pickRecipesForTypes(recipes: RecipeView[], materialTypes: string[]): PickedRecipe[] {
  const types = new Set(materialTypes.map((t) => t.toLowerCase()).filter(Boolean));
  return recipes
    .map((r) => {
      const accepts = new Set((r.accepts_material_types ?? []).map((t) => String(t).toLowerCase()));
      const total = materialTypes.length;
      const compatibleCount = materialTypes.filter((t) => accepts.has(String(t).toLowerCase())).length;
      const compatible = types.size === 0 ? Boolean(r.ready !== false) : compatibleCount > 0;
      const reason = compatible
        ? ''
        : `当前选中的素材类型（${Array.from(types).join(' / ') || '未知'}）不在它接受的范围内`;
      return { ...r, compatible, reason, compatibleCount, totalCount: total };
    })
    .sort((a, b) => Number(b.compatible) - Number(a.compatible));
}

export function recipeBatchLabel(recipe: RecipeView): string {
  return recipe.batch_mode === 'single_first' ? '单文件处理' : '批量处理';
}

/** 用户自建流水线的类型级兼容排序（与 `filterCompatiblePipelines` 同语义，弹窗用）。 */
export function rankUserPipelines(
  pipelines: PipelineListEntry[],
  materialTypes: string[],
  compatibleOf: (p: PipelineListEntry, types: string[]) => boolean,
): PickedPipeline[] {
  return pipelines
    .map((p) => ({ ...p, compatible: compatibleOf(p, materialTypes) }))
    .sort((a, b) => Number(b.compatible) - Number(a.compatible));
}

export interface PipelinePickerOptions {
  get?: typeof getJSON;
  onPick?: (pipelineId: string) => void;
}

function closeOverlay(overlay: HTMLElement): void {
  overlay.remove();
}

/** 送出目的地：带 `from=material&mids=` 的画布深链（画布页据此跑预检）。 */
export function pipelineEntryHash(pipelineId: string, materialIds: string[]): string {
  return buildWorkflowHash('plugin-run', { id: pipelineId, from: 'material', mids: materialIds });
}

/**
 * 打开「送入流水线」弹窗：官方配方前置高亮，不兼容项灰显说明原因。
 * `compatibleOf` 由调用方注入（`material_books_panel.filterCompatiblePipelines`
 * 的判定复用，避免本模块反向依赖面板实现细节）。
 */
export function openPipelinePicker(
  materialIds: string[],
  materialTypes: string[],
  compatibleOf: (p: PipelineListEntry, types: string[]) => boolean,
  options: PipelinePickerOptions = {},
): void {
  if (!materialIds.length) {
    showToast('请先选择至少 1 条素材', 'err');
    return;
  }
  const get = options.get ?? getJSON;
  document.getElementById('mat-pipe-modal')?.remove();
  const overlay = document.createElement('div');
  overlay.id = 'mat-pipe-modal';
  overlay.className = 'mat-pipe-modal';
  overlay.innerHTML =
    `<div class="mat-pipe-box" role="dialog" aria-modal="true" aria-label="选择目标流水线">` +
    `<div style="display:flex;justify-content:space-between;align-items:center">` +
    `<b>⚡ 送入流水线（已选 ${materialIds.length} 项）</b>` +
    `<button class="btn btn-ghost" type="button" id="mat-pipe-close">✕</button></div>` +
    `<div id="mat-pipe-list" style="margin-top:8px">正在加载流水线…</div>` +
    `</div>`;
  document.body.appendChild(overlay);

  const close = (): void => closeOverlay(overlay);
  overlay.querySelector('#mat-pipe-close')?.addEventListener('click', close);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) close();
  });

  const go = (pid: string): void => {
    close();
    if (options.onPick) options.onPick(pid);
    else window.location.hash = pipelineEntryHash(pid, materialIds);
  };

  void Promise.all([
    get<{ recipes?: RecipeView[] }>('/api/pipelines/recipes').catch(() => ({ recipes: [] })),
    get<{ pipelines?: PipelineListEntry[] }>('/api/pipelines').catch(() => ({ pipelines: [] })),
  ])
    .then(([recipesRes, pipesRes]) => {
      const listEl = overlay.querySelector<HTMLElement>('#mat-pipe-list');
      if (!listEl) return;
      const recipes = pickRecipesForTypes(recipesRes.recipes ?? [], materialTypes);
      const pipes = rankUserPipelines(pipesRes.pipelines ?? [], materialTypes, compatibleOf);
      if (!recipes.length && !pipes.length) {
        listEl.innerHTML = '<p class="action-hint">暂无可用流水线或官方配方。</p>';
        return;
      }
      const recipeHtml = recipes
        .map(
          (r) =>
            `<div class="mat-pipe-item${r.compatible ? ' is-compat' : ' is-off'}" data-pipe-kind="recipe">` +
            `<div><b>${escHtml(r.name || r.id)}</b>` +
            (r.compatible ? ' <span class="badge pass">推荐匹配</span>' : '') +
            ` <span class="badge">${escHtml(recipeBatchLabel(r))}</span>` +
            ` <span class="badge">兼容 ${r.compatibleCount}/${r.totalCount} 项</span>` +
            (typeof r.ai_nodes_count === 'number'
              ? `<span class="badge">${r.uses_ai ? `${r.ai_nodes_count} 个 AI 节点` : '本地免费'}</span>`
              : '') +
            (r.summary ? `<div class="action-hint">${escHtml(r.summary)}</div>` : '') +
            (!r.compatible && r.reason ? `<div class="action-hint">${escHtml(r.reason)}</div>` : '') +
            `</div>` +
            `<button class="btn${r.compatible ? ' btn-primary' : ''}" type="button" data-go-pipe="${escHtml(r.id)}">送入</button>` +
            `</div>`,
        )
        .join('');
      const pipeHtml = pipes
        .map(
          (p) =>
            `<div class="mat-pipe-item${p.compatible ? ' is-compat' : ' is-off'}" data-pipe-kind="custom">` +
            `<div><b>${escHtml(p.name || p.id)}</b>` +
            (p.compatible ? ' <span class="badge pass">类型匹配</span>' : ' <span class="badge">可能不兼容</span>') +
            (p.description ? `<div class="action-hint">${escHtml(p.description)}</div>` : '') +
            `</div>` +
            `<button class="btn${p.compatible ? ' btn-primary' : ''}" type="button" data-go-pipe="${escHtml(p.id)}">送入</button>` +
            `</div>`,
        )
        .join('');
      listEl.innerHTML =
        (recipeHtml ? `<p class="action-hint">官方配方（按当前素材类型优先）</p>${recipeHtml}` : '') +
        (pipeHtml ? `<p class="action-hint">我保存的流水线</p>${pipeHtml}` : '');
      listEl.querySelectorAll<HTMLButtonElement>('[data-go-pipe]').forEach((btn) => {
        btn.addEventListener('click', () => go(btn.getAttribute('data-go-pipe') ?? ''));
      });
    })
    .catch((err: unknown) => {
      const listEl = overlay.querySelector<HTMLElement>('#mat-pipe-list');
      if (listEl) listEl.textContent = `加载失败：${err instanceof Error ? err.message : String(err)}`;
    });
}
