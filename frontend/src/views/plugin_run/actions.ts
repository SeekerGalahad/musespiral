/**
 * `#plugin-run` 视图交互动作委托模块（从 `plugin_run/index.ts` 拆分，守 ≤ 500L 工程红线）。
 * 负责配方克隆、产物回流素材库/创作篮、AI 裁决、行内重生成触发、原声试听与逐段编辑保存。
 */

import { showToast } from '../../core/dom';
import { stagingTray } from '../../core/staging_tray';
import type {
  PipelineDefResponse,
  PipelineRangeItem,
  PipelineRecipeItem,
  PipelineSegmentItem,
  PluginRunApiClient,
} from './api';
import { applyRangeChanges, applySegEdits } from './store';

export interface PluginRunActionsContext {
  root: HTMLElement;
  audio: HTMLAudioElement;
  api: PluginRunApiClient;
  getPipeId: () => string;
  getRunId: () => string;
  getDef: () => PipelineDefResponse | null;
  getRecipes: () => PipelineRecipeItem[];
  getSegs: () => PipelineSegmentItem[] | null;
  getRanges: () => PipelineRangeItem[] | null;
  getEdits: () => Record<number, string>;
  getRngDel: () => Record<number, boolean>;
  getRngAdd: () => Record<number, PipelineRangeItem>;
  resetRangeChanges: () => void;
  setEditIdx: (idx: number) => void;
  isRegenBusy: () => boolean;
  setRegenOpen: (v: '' | 'ks' | 'aw') => void;
  clearBinding: () => void;
  clearRunState: () => void;
  paint: () => void;
  enterFromHash: () => Promise<void>;
  loadPreflight: () => Promise<void>;
  handleRun: () => Promise<void>;
  handleAdjudicate: (action: 'adopt' | 'discard', step: 'ks' | 'aw', idx?: number) => Promise<void>;
  handleRegenSubmit: (step: 'ks' | 'aw', feedback: string) => Promise<void>;
}

export function createPluginRunClickHandler(ctx: PluginRunActionsContext): (ev: MouseEvent) => void {
  return (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement;

    const openBtn = target.closest<HTMLElement>('[data-pr-open]');
    if (openBtn) {
      const id = openBtn.dataset.prOpen || '';
      if (id) window.location.hash = `#plugin-pipeline?id=${encodeURIComponent(id)}`;
      return;
    }

    const cloneBtn = target.closest<HTMLButtonElement>('[data-pr-clone]');
    if (cloneBtn) {
      const id = cloneBtn.dataset.prClone || '';
      const rec = ctx.getRecipes().find((r) => r.id === id);
      if (!rec) return;
      cloneBtn.disabled = true;
      const suffix = Date.now().toString(36).slice(-4);
      const base = rec.id.replace(/[^A-Za-z0-9_-]+/g, '-');
      const newId = `${base}-${suffix}`;
      const newName = `${rec.name || base}（微调副本）`;
      void ctx.api
        .clonePipeline({
          id: newId,
          name: newName,
          nodes: (rec.nodes ?? []).map((n) => ({ id: String(n.id), plugin: String(n.plugin) })),
        })
        .then(() => {
          showToast(`已克隆为「${newName}」`, 'ok');
          window.location.hash = `#plugin-pipeline?id=${encodeURIComponent(newId)}`;
        })
        .catch((err) => {
          showToast(`克隆失败：${err instanceof Error ? err.message : String(err)}`, 'err');
          cloneBtn.disabled = false;
        });
      return;
    }

    if (target.closest('[data-pr-retry]')) {
      void ctx.enterFromHash();
      return;
    }

    if (target.closest('[data-pr-back-pick]')) {
      window.location.hash = '#plugin-run';
      return;
    }

    if (target.closest('[data-pr-clear-bind]')) {
      ctx.clearBinding();
      void ctx.loadPreflight();
      return;
    }

    if (target.closest('[data-pr-reset]')) {
      ctx.clearRunState();
      ctx.paint();
      return;
    }

    if (target.closest('[data-pr-run]')) {
      void ctx.handleRun();
      return;
    }

    const runId = ctx.getRunId();
    const pipeId = ctx.getPipeId();
    const def = ctx.getDef();

    const saveArtBtn = target.closest<HTMLButtonElement>('[data-pr-save-art]');
    if (saveArtBtn && runId) {
      const art = saveArtBtn.dataset.prSaveArt || '';
      saveArtBtn.disabled = true;
      void ctx.api
        .saveMaterial({ run_id: runId, artifact: art, tags: pipeId ? [`pipeline:${pipeId}`] : [] })
        .then((res) => {
          showToast(res.dedup ? `该产物已在素材库中（${art}）` : `已存入素材库：${res.title || art}`, 'ok');
          window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'plugin-run' } }));
        })
        .catch((err) => showToast(`存入失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => {
          saveArtBtn.disabled = false;
        });
      return;
    }

    const trayArtBtn = target.closest<HTMLButtonElement>('[data-pr-tray-art]');
    if (trayArtBtn && runId) {
      const art = trayArtBtn.dataset.prTrayArt || '';
      trayArtBtn.disabled = true;
      void ctx.api
        .saveMaterial({ run_id: runId, artifact: art, tags: pipeId ? [`pipeline:${pipeId}`] : [] })
        .then((res) => {
          stagingTray.add({
            id: `mat:${res.id}`,
            kind: 'material',
            title: res.title || art,
            subtitle: '流水线产物',
            ref: { materialId: res.id, runId, artifact: art },
          });
          showToast(`已放入创作篮：${res.title || art}`, 'ok');
        })
        .catch((err) => showToast(`放入创作篮失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => {
          trayArtBtn.disabled = false;
        });
      return;
    }

    const saveInlineBtn = target.closest<HTMLButtonElement>('[data-pr-save-inline]');
    if (saveInlineBtn && runId) {
      const port = saveInlineBtn.dataset.prSaveInline || 'segments';
      const targetNode = (def?.nodes ?? []).slice().reverse().find((n) => n.id)?.id ?? '';
      saveInlineBtn.disabled = true;
      void ctx.api
        .saveMaterial({ run_id: runId, node_id: targetNode, port, tags: pipeId ? [`pipeline:${pipeId}`] : [] })
        .then((res) => {
          showToast(res.dedup ? '该产出已在素材库中' : `已存入素材库：${res.title || port}`, 'ok');
          window.dispatchEvent(new CustomEvent('ms:materials-changed', { detail: { source: 'plugin-run' } }));
        })
        .catch((err) => showToast(`存入失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => {
          saveInlineBtn.disabled = false;
        });
      return;
    }

    const trayInlineBtn = target.closest<HTMLButtonElement>('[data-pr-tray-inline]');
    if (trayInlineBtn && runId) {
      const port = trayInlineBtn.dataset.prTrayInline || 'segments';
      const targetNode = (def?.nodes ?? []).slice().reverse().find((n) => n.id)?.id ?? '';
      trayInlineBtn.disabled = true;
      void ctx.api
        .saveMaterial({ run_id: runId, node_id: targetNode, port, tags: pipeId ? [`pipeline:${pipeId}`] : [] })
        .then((res) => {
          stagingTray.add({
            id: `mat:${res.id}`,
            kind: 'material',
            title: res.title || port,
            subtitle: '流水线产物',
            ref: { materialId: res.id, runId, port },
          });
          showToast(`已放入创作篮：${res.title || port}`, 'ok');
        })
        .catch((err) => showToast(`放入创作篮失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => {
          trayInlineBtn.disabled = false;
        });
      return;
    }

    const adjBtn = target.closest<HTMLButtonElement>('[data-pr-adj]');
    if (adjBtn) {
      const [action, step, idxStr] = (adjBtn.dataset.prAdj || '').split(':');
      if ((action === 'adopt' || action === 'discard') && (step === 'ks' || step === 'aw')) {
        void ctx.handleAdjudicate(action, step, idxStr !== undefined ? Number(idxStr) : undefined);
      }
      return;
    }

    const regenOpenBtn = target.closest<HTMLButtonElement>('[data-pr-regen-open]');
    if (regenOpenBtn && !ctx.isRegenBusy()) {
      ctx.setRegenOpen(regenOpenBtn.dataset.prRegenOpen === 'aw' ? 'aw' : 'ks');
      ctx.paint();
      ctx.root.querySelector<HTMLInputElement>('[data-pr-regen-in]')?.focus();
      return;
    }

    const regenGoBtn = target.closest<HTMLButtonElement>('[data-pr-regen-go]');
    if (regenGoBtn) {
      const step = regenGoBtn.dataset.prRegenGo === 'aw' ? 'aw' : 'ks';
      const fb = ctx.root.querySelector<HTMLInputElement>('[data-pr-regen-in]')?.value.trim() ?? '';
      void ctx.handleRegenSubmit(step, fb);
      return;
    }

    if (target.closest('[data-pr-regen-cancel]')) {
      ctx.setRegenOpen('');
      ctx.paint();
      return;
    }

    const segs = ctx.getSegs();
    const playBtn = target.closest<HTMLButtonElement>('[data-pr-play]');
    if (playBtn && segs) {
      const seg = segs[Number(playBtn.dataset.prPlay)];
      if (seg && runId) {
        ctx.audio.src = `/api/pipelines/runs/${encodeURIComponent(runId)}/audio?start=${encodeURIComponent(String(seg.start))}&end=${encodeURIComponent(String(seg.end))}`;
        ctx.audio.onerror = () => {
          showToast('裁段音频播放失败（源媒体不可达或 ffmpeg 不可用）', 'info');
          ctx.audio.onerror = null;
        };
        void ctx.audio.play().catch(() => undefined);
      }
      return;
    }

    const editBtn = target.closest<HTMLButtonElement>('[data-pr-edit]');
    if (editBtn) {
      ctx.setEditIdx(Number(editBtn.dataset.prEdit));
      ctx.paint();
      ctx.root.querySelector<HTMLInputElement>('[data-pr-edit-in]')?.focus();
      return;
    }

    const saveEditBtn = target.closest<HTMLButtonElement>('[data-pr-save-edit]');
    if (saveEditBtn) {
      const i = Number(saveEditBtn.dataset.prSaveEdit);
      const inp = ctx.root.querySelector<HTMLInputElement>('[data-pr-edit-in]');
      const edits = ctx.getEdits();
      if (inp) {
        const val = inp.value.replace(/\s+/g, ' ').trim();
        if (val) edits[i] = val;
        else delete edits[i];
      }
      ctx.setEditIdx(-1);
      ctx.paint();
      return;
    }

    if (target.closest('[data-pr-cancel-edit]')) {
      ctx.setEditIdx(-1);
      ctx.paint();
      return;
    }

    const addRngBtn = target.closest<HTMLButtonElement>('[data-pr-add-rng]');
    if (addRngBtn && segs) {
      const i = Number(addRngBtn.dataset.prAddRng);
      const s = segs[i];
      const rngAdd = ctx.getRngAdd();
      if (s && !rngAdd[i]) {
        rngAdd[i] = { start: s.start, end: s.end };
        ctx.paint();
      }
      return;
    }

    const delRngBtn = target.closest<HTMLButtonElement>('[data-pr-del-rng]');
    if (delRngBtn) {
      ctx.getRngDel()[Number(delRngBtn.dataset.prDelRng)] = true;
      ctx.paint();
      return;
    }

    if (target.closest('[data-pr-save-segs]') && segs && runId) {
      void ctx.api
        .saveSegments({
          run_id: runId,
          segments: applySegEdits(segs, ctx.getEdits()),
          ranges: applyRangeChanges(ctx.getRanges() ?? [], ctx.getRngDel(), Object.values(ctx.getRngAdd())),
        })
        .then(() => {
          showToast('已保存：segments.edited / ranges.edited（原始不覆盖）', 'ok');
          ctx.resetRangeChanges();
          ctx.paint();
        })
        .catch((err) => showToast(`保存失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
    }
  };
}

export function createPluginRunKeydownHandler(root: HTMLElement): (ev: KeyboardEvent) => void {
  return (ev: KeyboardEvent): void => {
    if (ev.isComposing || (ev as unknown as { keyCode?: number }).keyCode === 229) return;
    if (ev.key !== 'Enter') return;
    const t = ev.target as HTMLElement;
    if (t?.matches?.('[data-pr-edit-in]')) {
      ev.preventDefault();
      root.querySelector<HTMLButtonElement>('[data-pr-save-edit]')?.click();
    } else if (t?.matches?.('[data-pr-regen-in]')) {
      ev.preventDefault();
      root.querySelector<HTMLButtonElement>('[data-pr-regen-go]')?.click();
    }
  };
}
