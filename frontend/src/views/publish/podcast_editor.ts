/**
 * 双人播客脚本逐轮编辑器（Phase 5B · Slice B2 / HR-04）。
 *
 * 支持在合成音频前对每一轮对谈进行审阅、切换主讲/追问角色、修改文案、
 * 调整停顿毫秒数、增删轮次，避免 TTS 合成后才发现口播不自然而重复返工。
 */

import { escHtml } from '../../core/dom';
import type { PodcastTurn } from './api';

export function renderPodcastScriptEditor(turns: PodcastTurn[]): string {
  if (!turns.length) {
    return '<p class="ms-pub2-modal-subhint">暂无可编辑脚本，请先点击「① 生成脚本」。</p>';
  }
  const rows = turns
    .map((t, idx) => {
      const sp = t.speaker === 'guest' ? 'guest' : 'host';
      const pause = Number.isFinite(Number(t.pause_ms)) ? Number(t.pause_ms) : 350;
      return `<div class="ms-pod-turn" data-pod-idx="${idx}" style="display:flex;gap:8px;align-items:flex-start;margin-bottom:8px">
        <select class="input" data-pod-speaker style="width:86px;flex-shrink:0;padding:4px 6px;font-size:12px" aria-label="角色">
          <option value="host"${sp === 'host' ? ' selected' : ''}>主讲</option>
          <option value="guest"${sp === 'guest' ? ' selected' : ''}>追问</option>
        </select>
        <textarea class="input" data-pod-text rows="2" style="flex:1;font-size:12px;line-height:1.5;resize:vertical">${escHtml(t.text || '')}</textarea>
        <input class="input" data-pod-pause type="number" min="100" max="3000" step="50" value="${pause}" title="轮次后停顿（毫秒）" style="width:68px;flex-shrink:0;padding:4px 6px;font-size:12px">
        <button class="btn btn-ghost btn-sm" type="button" data-pod-del title="删除该轮">✕</button>
      </div>`;
    })
    .join('');

  return `<div class="ms-pod-editor" data-pod-editor>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
      <span class="ms-pub2-modal-subhint">共 <b>${turns.length}</b> 轮对谈（可直接改字、切角色、调停顿后合成音频）</span>
      <button class="btn btn-sm" type="button" data-pod-add>+ 新增一轮</button>
    </div>
    <div class="ms-pod-turns" data-pod-turns style="max-height:240px;overflow-y:auto;padding-right:4px">${rows}</div>
  </div>`;
}

export function collectPodcastTurns(root: ParentNode): PodcastTurn[] {
  const rows = Array.from(root.querySelectorAll<HTMLElement>('.ms-pod-turn'));
  const out: PodcastTurn[] = [];
  for (const row of rows) {
    const sp = row.querySelector<HTMLSelectElement>('[data-pod-speaker]')?.value === 'guest' ? 'guest' : 'host';
    const text = row.querySelector<HTMLTextAreaElement>('[data-pod-text]')?.value.trim() || '';
    const rawPause = Number(row.querySelector<HTMLInputElement>('[data-pod-pause]')?.value || 350);
    const pause_ms = Math.max(100, Math.min(3000, Number.isFinite(rawPause) ? Math.round(rawPause) : 350));
    if (text) {
      out.push({ speaker: sp, text, pause_ms });
    }
  }
  return out;
}

export function bindPodcastEditorEvents(
  container: HTMLElement,
  onChange?: (turns: PodcastTurn[]) => void,
): void {
  container.addEventListener('click', (ev) => {
    const target = ev.target as HTMLElement;
    const delBtn = target.closest<HTMLButtonElement>('[data-pod-del]');
    if (delBtn) {
      delBtn.closest('.ms-pod-turn')?.remove();
      onChange?.(collectPodcastTurns(container));
      return;
    }
    const addBtn = target.closest<HTMLButtonElement>('[data-pod-add]');
    if (addBtn) {
      const list = container.querySelector<HTMLElement>('[data-pod-turns]');
      if (!list) return;
      const existing = collectPodcastTurns(container);
      const nextSpeaker = existing.length % 2 === 0 ? 'host' : 'guest';
      const wrapper = document.createElement('div');
      wrapper.innerHTML = renderPodcastScriptEditor([
        { speaker: nextSpeaker, text: '', pause_ms: 350 },
      ]);
      const newRow = wrapper.querySelector('.ms-pod-turn');
      if (newRow) {
        list.appendChild(newRow);
        newRow.querySelector<HTMLTextAreaElement>('[data-pod-text]')?.focus();
      }
      onChange?.(collectPodcastTurns(container));
    }
  });
}
