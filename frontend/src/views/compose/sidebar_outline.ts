/**
 * `#compose` 右栏「大纲摘要」Tab：大纲拖拽/键盘重排、逐节裁决展开与滚动摘要。
 */

import { escHtml, showToast } from '../../core/dom';
import type { ComposeApiClient, ComposeOutlineSection, ComposeSessionDetail } from './api';
import { moveOutlineSection } from './store';

export interface OutlinePaneDeps {
  api: ComposeApiClient;
  getDetail: () => ComposeSessionDetail | null;
  getSlug: () => string;
  getEpoch: () => number;
  isDisposed: () => boolean;
  onReload: (slug: string) => Promise<void>;
}

export interface OutlinePaneController {
  render(d: ComposeSessionDetail | null): void;
  isEditing(): boolean;
}

export function createOutlinePane(
  olListEl: HTMLElement,
  olNoteEl: HTMLElement,
  olGenBtn: HTMLButtonElement,
  olExpandAllBtn: HTMLButtonElement,
  rollingEl: HTMLElement,
  deps: OutlinePaneDeps,
): OutlinePaneController {
  let editingRollingSummary = false;
  let dragFromId: string | null = null;
  let dragToIdx: number | null = null;

  const renderOutline = (d: ComposeSessionDetail | null): void => {
    const secs: ComposeOutlineSection[] = d?.outline?.sections ?? [];
    const sealed = d?.status !== 'composing';
    const approved = secs.filter((s) => s.status === 'approved').length;
    const expanded = secs.filter((s) => s.status === 'expanded').length;

    olGenBtn.disabled = sealed;
    olExpandAllBtn.disabled = sealed || approved === 0;
    olNoteEl.textContent = secs.length
      ? sealed
        ? '已采纳封版——大纲只读。'
        : `已裁决 ${approved}/${secs.length} 节${expanded ? ` · 已展开 ${expanded} 节` : ''} · 拖手柄或 ↑↓ 调序`
      : '无大纲——点右上「生成大纲」先出骨架，勾选裁决后展开。';

    olListEl.innerHTML = secs
      .map((s, idx) => {
        const st = s.status || 'pending';
        const off = st === 'expanded' || sealed ? ' disabled' : '';
        const badge =
          st === 'expanded'
            ? '<span class="badge done">已展开</span>'
            : st === 'approved'
              ? '<span class="badge pass">已裁决</span>'
              : '<span class="badge queued">待裁决</span>';
        return (
          `<div class="ms-cm2-outline-row" data-ol-row="${escHtml(s.id)}" data-ol-idx="${idx}">` +
          `<div class="ms-cm2-outline-head">` +
          (!sealed
            ? `<button type="button" class="ms-cm2-ol-handle" draggable="true" data-ol-handle="${escHtml(s.id)}" aria-label="拖拽排序 ${escHtml(s.title)}">⠿</button>`
            : '') +
          `<label class="ms-cm2-sec" style="flex:1;color:var(--ink-1);font-weight:600">` +
          `<input type="checkbox" data-ol-approve="${escHtml(s.id)}"${st !== 'pending' ? ' checked' : ''}${off}>${escHtml(s.title)}</label>` +
          `${badge}</div>` +
          `<div class="ms-cm2-outline-fields">` +
          `<input class="input" data-ol-dir="${escHtml(s.id)}" value="${escHtml(s.direction || '')}" placeholder="方向备注"${off}>` +
          `<input class="input tnum" data-ol-chars="${escHtml(s.id)}" value="${escHtml(String(s.target_chars || 0))}" title="目标字数" style="width:58px;flex:none"${off}><span class="ms-cm2-unit">字</span>` +
          `<button type="button" class="btn btn-sm" data-ol-expand="${escHtml(s.id)}"${st !== 'approved' || sealed ? ' disabled' : ''}>展开</button>` +
          `</div>` +
          `</div>`
        );
      })
      .join('');
  };

  const renderRolling = (d: ComposeSessionDetail | null): void => {
    const txt = String(d?.rolling_summary ?? '').trim();
    const chars = Number(d?.rolling_summary_chars || 0);
    const nextAt = (Number(d?.rolling_summary_level || 0) + 1) * 1500;
    const pct = Math.min(100, Math.round((chars / nextAt) * 100));

    if (editingRollingSummary) {
      rollingEl.innerHTML =
        `<div class="ms-cm2-sec-head"><span>📖 滚动摘要</span><span class="tnum">${chars}/${nextAt} 字</span></div>` +
        `<textarea class="input set-area" data-roll-area rows="4">${escHtml(txt)}</textarea>` +
        `<div class="action-row" style="gap:6px">` +
        `<button type="button" class="btn btn-primary btn-sm" data-roll-save>保存</button>` +
        `<button type="button" class="btn btn-sm" data-roll-cancel>取消</button>` +
        `</div>`;
      return;
    }

    rollingEl.innerHTML =
      `<div class="ms-cm2-sec-head"><span>📖 滚动摘要</span><span class="tnum" style="font-weight:400">${chars} / ${nextAt} 字</span></div>` +
      `<div class="pbar-track"><span class="pbar-fill" style="width:${pct}%;background:var(--indigo)"></span></div>` +
      `<p class="ms-cm2-hint" style="white-space:pre-wrap">${escHtml(
        txt || '暂无摘要——正稿跨过 1,500 字自动生成，也可点刷新手动提炼。',
      )}</p>` +
      `<div class="action-row" style="gap:6px">` +
      `<button type="button" class="btn btn-sm" data-roll-refresh>🔄 刷新</button>` +
      `<button type="button" class="btn btn-sm" data-roll-edit>✏️ 编辑</button>` +
      `</div>`;
  };

  const commitOutlineOrder = async (secs: ComposeOutlineSection[], focusId?: string): Promise<void> => {
    const slug = deps.getSlug();
    try {
      await deps.api.outlineAction({ slug, action: 'replace', sections: secs });
      await deps.onReload(slug);
      if (focusId) {
        olListEl.querySelector<HTMLElement>(`[data-ol-handle="${CSS.escape(focusId)}"]`)?.focus({
          preventScroll: true,
        });
      }
    } catch (err) {
      showToast(`大纲调序失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      await deps.onReload(slug);
    }
  };

  olGenBtn.addEventListener('click', async () => {
    const slug = deps.getSlug();
    olGenBtn.disabled = true;
    try {
      await deps.api.outlineAction({ slug, action: 'generate' });
      await deps.onReload(slug);
    } catch (err) {
      showToast(`大纲生成失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      olGenBtn.disabled = false;
    }
  });

  olExpandAllBtn.addEventListener('click', async () => {
    const slug = deps.getSlug();
    const epoch = deps.getEpoch();
    const approved = (deps.getDetail()?.outline?.sections ?? []).filter((s) => s.status === 'approved');
    if (!approved.length) return;
    olExpandAllBtn.disabled = true;
    try {
      for (const s of approved) {
        if (deps.isDisposed() || epoch !== deps.getEpoch()) return;
        await deps.api.outlineAction({ slug, action: 'expand', section: s.id });
      }
      if (!deps.isDisposed() && epoch === deps.getEpoch()) await deps.onReload(slug);
    } catch (err) {
      showToast(`展开大纲失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      olExpandAllBtn.disabled = false;
    }
  });

  olListEl.addEventListener('change', async (ev) => {
    const t = ev.target as HTMLInputElement | null;
    if (!t) return;
    const slug = deps.getSlug();
    const approveId = t.getAttribute('data-ol-approve');
    if (approveId) {
      try {
        await deps.api.outlineAction({ slug, action: 'approve', section: approveId, approved: t.checked });
        await deps.onReload(slug);
      } catch (err) {
        showToast(`大纲裁决失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
      return;
    }
    const row = t.closest<HTMLElement>('[data-ol-row]');
    const secId = row?.getAttribute('data-ol-row');
    if (secId && row) {
      const dir = (row.querySelector<HTMLInputElement>('[data-ol-dir]')?.value || '').trim();
      const chars = Number(row.querySelector<HTMLInputElement>('[data-ol-chars]')?.value || '0') || 0;
      try {
        await deps.api.outlineAction({ slug, action: 'update', section: secId, direction: dir, target_chars: chars });
        await deps.onReload(slug);
      } catch (err) {
        showToast(`大纲更新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      }
    }
  });

  olListEl.addEventListener('click', async (ev) => {
    const btn = (ev.target as HTMLElement | null)?.closest<HTMLButtonElement>('[data-ol-expand]');
    if (!btn) return;
    const slug = deps.getSlug();
    const secId = btn.getAttribute('data-ol-expand') || '';
    btn.disabled = true;
    try {
      await deps.api.outlineAction({ slug, action: 'expand', section: secId });
      await deps.onReload(slug);
    } catch (err) {
      showToast(`展开本节失败：${err instanceof Error ? err.message : String(err)}`, 'err');
    } finally {
      btn.disabled = false;
    }
  });

  olListEl.addEventListener('keydown', (ev) => {
    if (ev.isComposing || (ev.key !== 'ArrowUp' && ev.key !== 'ArrowDown')) return;
    const handle = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-ol-handle]');
    const row = handle?.closest<HTMLElement>('[data-ol-row]');
    if (!handle || !row) return;
    ev.preventDefault();
    const rowId = handle.getAttribute('data-ol-handle') || '';
    const idx = Number(row.getAttribute('data-ol-idx'));
    const secs = deps.getDetail()?.outline?.sections ?? [];
    const targetIdx = ev.key === 'ArrowDown' ? idx + 2 : idx - 1;
    const next = moveOutlineSection(secs, rowId, targetIdx);
    if (next) void commitOutlineOrder(next, rowId);
  });

  olListEl.addEventListener('dragstart', (ev) => {
    const h = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-ol-handle]');
    if (!h) { ev.preventDefault(); return; }
    dragFromId = h.getAttribute('data-ol-handle');
    ev.dataTransfer?.setData('text/plain', dragFromId || '');
    h.closest('[data-ol-row]')?.classList.add('is-drag-src');
  });
  olListEl.addEventListener('dragover', (ev) => {
    if (!dragFromId) return;
    ev.preventDefault();
    const row = (ev.target as HTMLElement | null)?.closest<HTMLElement>('[data-ol-row]');
    if (!row) return;
    olListEl.querySelectorAll('.ms-cm2-outline-row').forEach((r) => r.classList.remove('is-drop-before', 'is-drop-after'));
    const rect = row.getBoundingClientRect();
    const after = ev.clientY > rect.top + rect.height / 2;
    row.classList.add(after ? 'is-drop-after' : 'is-drop-before');
    const base = Number(row.getAttribute('data-ol-idx'));
    dragToIdx = after ? base + 1 : base;
  });
  olListEl.addEventListener('drop', (ev) => {
    if (!dragFromId) return;
    ev.preventDefault();
    const fromId = dragFromId;
    const toIdx = dragToIdx;
    dragFromId = null;
    dragToIdx = null;
    olListEl.querySelectorAll('.ms-cm2-outline-row').forEach((r) => r.classList.remove('is-drop-before', 'is-drop-after', 'is-drag-src'));
    if (toIdx != null) {
      const next = moveOutlineSection(deps.getDetail()?.outline?.sections ?? [], fromId, toIdx);
      if (next) void commitOutlineOrder(next);
    }
  });
  olListEl.addEventListener('dragend', () => {
    dragFromId = null;
    dragToIdx = null;
    olListEl.querySelectorAll('.ms-cm2-outline-row').forEach((r) => r.classList.remove('is-drop-before', 'is-drop-after', 'is-drag-src'));
  });

  rollingEl.addEventListener('click', async (ev) => {
    const t = ev.target as HTMLElement | null;
    const slug = deps.getSlug();
    if (!t || !slug) return;
    if (t.closest('[data-roll-edit]')) { editingRollingSummary = true; renderRolling(deps.getDetail()); return; }
    if (t.closest('[data-roll-cancel]')) { editingRollingSummary = false; renderRolling(deps.getDetail()); return; }
    const refBtn = t.closest<HTMLButtonElement>('[data-roll-refresh]');
    if (refBtn) {
      refBtn.disabled = true;
      try {
        await deps.api.rollingSummaryAction(slug);
        await deps.onReload(slug);
      } catch (err) {
        showToast(`摘要刷新失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        refBtn.disabled = false;
      }
      return;
    }
    const saveBtn = t.closest<HTMLButtonElement>('[data-roll-save]');
    if (saveBtn) {
      const val = rollingEl.querySelector<HTMLTextAreaElement>('[data-roll-area]')?.value || '';
      saveBtn.disabled = true;
      try {
        await deps.api.rollingSummaryAction(slug, val);
        editingRollingSummary = false;
        await deps.onReload(slug);
      } catch (err) {
        showToast(`摘要保存失败：${err instanceof Error ? err.message : String(err)}`, 'err');
      } finally {
        saveBtn.disabled = false;
      }
    }
  });

  return {
    render(d: ComposeSessionDetail | null): void {
      renderOutline(d);
      renderRolling(d);
    },
    isEditing: () => editingRollingSummary,
  };
}
