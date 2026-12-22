/**
 * `#material` 批量选择动作（AI 综合 / 流水线 / 创作篮 / 批量已读 / 批量删除）与视频登记/采集动作（Wave 3 拆出）。
 */

import { askDialogPrompt } from '../../core/dialogs';
import { showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import { openMaterialPipelinePicker } from '../material_books_panel';
import type { MaterialApiClient, MaterialTriage } from './api';
import type { MaterialStore } from './store';

type MediaModalsModule = typeof import('./media_modals');

export interface MaterialBatchContext {
  root: HTMLElement;
  api: MaterialApiClient;
  store: MaterialStore;
  isDestroyed: () => boolean;
  loadMediaModals: () => Promise<MediaModalsModule>;
  loadFacets: () => Promise<void>;
  loadList: (opts?: { invalidate?: boolean }) => Promise<void>;
  handleTriage: (id: string, changes: Partial<MaterialTriage>) => Promise<void>;
  isBatchDeleteArmed: () => boolean;
  setBatchDeleteArmed: (armed: boolean) => void;
  repaint: () => void;
}

export function runMaterialSelectionAction(selAct: string, ctx: MaterialBatchContext): void {
  const { root, api, store } = ctx;
  const ids = store.getSnapshot().selectedIds;
  if (selAct === 'clear') {
    ctx.setBatchDeleteArmed(false);
    store.clearSelection();
  } else if (selAct === 'synth') {
    void ctx.loadMediaModals().then((mod) => {
      if (!ctx.isDestroyed()) {
        mod.openSynthesisModal(root, ids, async () => {
          store.clearSelection();
          await Promise.all([ctx.loadFacets(), ctx.loadList({ invalidate: true })]);
        });
      }
    });
  } else if (selAct === 'pipe') {
    const types = ids.map((id) => store.findById(id)?.type ?? 'text');
    openMaterialPipelinePicker(ids, types);
  } else if (selAct === 'tray') {
    const added = stagingTray.addMany(
      ids.map((id) => {
        const m = store.findById(id);
        return {
          id: `mat:${id}`,
          kind: 'material' as const,
          title: m?.title || m?.origin?.title || id,
          subtitle: m?.type || 'material',
          ref: { materialId: id, mtype: m?.type || 'text' },
        };
      }),
    );
    showToast(`已将 ${ids.length} 条素材放入创作篮（新增 ${added} 条）`, 'ok');
  } else if (selAct === 'read') {
    void Promise.all(ids.map((id) => ctx.handleTriage(id, { read: true }))).then(() => {
      store.clearSelection();
      showToast(`已将 ${ids.length} 条标为已读`, 'ok');
    });
  } else if (selAct === 'delete') {
    if (!ctx.isBatchDeleteArmed()) {
      ctx.setBatchDeleteArmed(true);
      ctx.repaint();
      return;
    }
    ctx.setBatchDeleteArmed(false);
    void Promise.all(ids.map((id) => api.deleteMaterial(id).then(() => store.removeItem(id))))
      .then(async () => {
        store.clearSelection();
        showToast(`已删除 ${ids.length} 条素材（墓碑保留）`, 'ok');
        await ctx.loadFacets();
      })
      .catch((err: unknown) => showToast(`批量删除失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
  }
}

export function runMaterialVideoRegister(ctx: Pick<MaterialBatchContext, 'api' | 'loadFacets' | 'loadList'>): void {
  const clipOpen = (window as { clipOpen?: (tab?: string) => void }).clipOpen;
  if (typeof clipOpen === 'function') {
    clipOpen('video');
    return;
  }
  void (async () => {
    const url = await askDialogPrompt({
      title: '登记视频素材',
      hint: '请输入视频 URL 或本地路径：',
      placeholder: '粘贴视频链接或本地文件路径',
      confirmText: '下一步',
      validate: (v) => (v ? null : '请输入有效的视频 URL 或本地路径'),
    });
    if (!url) return;
    const title =
      (await askDialogPrompt({
        title: '视频标题（可选）',
        hint: '可留空，系统将自动提取标题：',
        placeholder: '留空自动提取',
        confirmText: '登记入库',
      })) ?? '';
    try {
      await ctx.api.registerVideo(url.trim(), title.trim());
      showToast('视频已登记入库', 'ok');
      await Promise.all([ctx.loadFacets(), ctx.loadList({ invalidate: true })]);
    } catch (err: unknown) {
      showToast(`登记失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    }
  })();
}
