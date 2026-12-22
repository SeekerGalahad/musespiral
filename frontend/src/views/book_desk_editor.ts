/**
 * #book 编辑区头栏、状态栏、CM6 重挂与自动保存管线（从 book_desk.ts 拆出，Wave 3 ≤ 500L 治理）。
 */

import { ApiError, postJSON } from '../core/api';
import { draftGuard } from '../core/draft_guard';
import { qs } from '../core/dom';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import type { AuditState } from './book_panels';
import type { SceneSwitchScheduler } from './book_surfacing';
import { el, fmtInt, statusLabel, type BookDeskOptions } from './book_desk_types';
import { openConflictDialog, type ConflictDeps } from './book_desk_conflict';

type Cm6Module = typeof import('../editor/cm6_shell');
let cachedCm6: Promise<Cm6Module> | null = null;
function loadCm6Module(): Promise<Cm6Module> {
  if (!cachedCm6) cachedCm6 = import('../editor/cm6_shell');
  return cachedCm6;
}

const AUTO_SAVE_MS = 1500;

export interface BookEditorIoDeps {
  slug: string;
  hosts: BookDeskOptions['hosts'];
  msg: BookDeskOptions['msg'];
  chrome: typeof import('./book_desk_chrome');
  conflictDeps: ConflictDeps;
  sceneSwitcher: SceneSwitchScheduler;
  isDestroyed: () => boolean;
  bookTitle: () => string;
  getCurNodeId: () => string;
  getCurTitle: () => string;
  getCurStatus: () => string;
  getBaseSha: () => string;
  setBaseSha: (v: string) => void;
  getCurChars: () => number;
  setCurChars: (v: number) => void;
  getCurTarget: () => number;
  getDirty: () => boolean;
  setDirty: (v: boolean) => void;
  getConflictPending: () => boolean;
  setConflictPending: (v: boolean) => void;
  getProseFontSize: () => number;
  setProseFontSize: (n: number) => void;
  getAudit: () => AuditState;
  getAuditLlmJobId: () => string;
  getStatusEl: () => HTMLElement | null;
  getCm: () => Cm6ShellHandle | null;
  setCm: (cm: Cm6ShellHandle | null) => void;
  paintTree: () => void;
  runPovAudit: () => Promise<void>;
  runPovAuditLlm: () => Promise<void>;
}

export function createBookEditorIo(deps: BookEditorIoDeps) {
  const { slug, hosts, msg, chrome } = deps;
  let editorHost: HTMLElement | null = null;
  let saveTimer: ReturnType<typeof setTimeout> | null = null;
  let saveChain: Promise<unknown> = Promise.resolve();
  let unregisterDirty: (() => void) | null = null;

  function paintHead(): void {
    const crumb = qs('#bk-crumb', hosts.head);
    if (!crumb) return;
    const curTitle = deps.getCurTitle();
    const curStatus = deps.getCurStatus();
    const curNodeId = deps.getCurNodeId();
    crumb.innerHTML = '';
    crumb.appendChild(el('span', { className: 'bk-crumb-book' }, `《${deps.bookTitle()}》`));
    if (curTitle) {
      crumb.appendChild(el('span', { className: 'bk-crumb-sep' }, ' / '));
      crumb.appendChild(el('span', {}, curTitle));
      crumb.appendChild(el('span', { className: 'badge bk-st-badge', 'data-bkstatus': curStatus }, statusLabel(curStatus)));
    }
    const fin = qs<HTMLButtonElement>('#bk-finalize-btn', hosts.head);
    if (fin) fin.hidden = curStatus === 'locked' || !curNodeId;
    const hbtn = qs<HTMLButtonElement>('#bk-health-btn', hosts.head);
    if (hbtn) hbtn.hidden = curStatus === 'locked' || !curNodeId;
    const reop = qs<HTMLButtonElement>('#bk-reopen-btn', hosts.head);
    if (reop) reop.hidden = curStatus !== 'locked' || !curNodeId;
  }

  function paintStatus(): void {
    const statusEl = deps.getStatusEl();
    if (!statusEl) return;
    const dirty = deps.getDirty();
    const conflictPending = deps.getConflictPending();
    const curNodeId = deps.getCurNodeId();
    const curStatus = deps.getCurStatus();
    const audit = deps.getAudit();
    statusEl.innerHTML = '';
    const save = el('span', { className: 'bk-savestate', 'data-dirty': dirty ? '1' : '0' });
    if (conflictPending) save.appendChild(document.createTextNode('保存已暂停（这一章在别处被改过）'));
    else if (dirty) save.appendChild(document.createTextNode('有未保存修改'));
    else {
      const t = new Date();
      save.appendChild(document.createTextNode(`已保存 ${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}`));
    }
    statusEl.appendChild(save);
    const curTarget = deps.getCurTarget();
    statusEl.appendChild(
      el('span', { className: 'bk-status-chars num' }, fmtInt(deps.getCurChars()) + (curTarget ? ` / ${fmtInt(curTarget)}` : '') + ' 字'),
    );
    statusEl.appendChild(
      chrome.createFontCycleButton(() => deps.getProseFontSize(), (next) => {
        deps.setProseFontSize(next);
        chrome.applyProseFontSize(hosts.editor, next);
      }),
    );
    statusEl.appendChild(el('span', { className: 'bk-status-grow' }));
    const auditBox = el('span', { className: 'bk-status-audit' });
    const aBtn = el(
      'button',
      { className: 'btn btn-ghost btn-sm', type: 'button' },
      audit.running ? '审计中…' : audit.ran ? `视角审计 · ${audit.findings.length} 处` : '视角审计',
    );
    aBtn.disabled = audit.running || !curNodeId;
    aBtn.title = '零费用：读本地已保存正文做规则审计（零 LLM 调用）';
    aBtn.addEventListener('click', () => { void deps.runPovAudit(); });
    auditBox.appendChild(aBtn);
    const llmBtn = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '让模型再审一遍');
    llmBtn.disabled = audit.running || !audit.ran || !!deps.getAuditLlmJobId() || !curNodeId;
    llmBtn.title = '将发起 1 次调用（计费）：只审规则判不了的那几类（A6/B4/C2/D 与 A5 确认）';
    llmBtn.addEventListener('click', () => { void deps.runPovAuditLlm(); });
    auditBox.appendChild(llmBtn);
    auditBox.appendChild(el('span', { className: 'bk-cost-hint' }, '将发起 1 次调用'));
    statusEl.appendChild(auditBox);
    if (curStatus === 'locked') statusEl.appendChild(el('span', { className: 'badge badge-ok' }, '已定稿 · 只读'));
  }

  async function remountEditor(text: string, readOnly: boolean): Promise<void> {
    const mod = await loadCm6Module();
    if (deps.isDestroyed()) return;
    const prev = deps.getCm();
    if (prev) { prev.destroy(); deps.setCm(null); }
    if (editorHost) editorHost.remove();
    editorHost = el('div', { className: 'bk-editor-host' });
    const clip = qs('.bk-editor-clip', hosts.editor);
    if (clip) clip.insertBefore(editorHost, clip.firstChild);
    const nextCm = mod.mountCm6Shell({
      parent: editorHost,
      doc: text,
      readOnly,
      onUserChange: () => {
        if (deps.isDestroyed()) return;
        deps.setDirty(true);
        paintStatus();
        scheduleSave();
      },
      onSave: () => { void saveNow(); },
      onCursorLineChange: (line1) => { if (!deps.isDestroyed()) deps.sceneSwitcher.onCursorLine(line1); },
      onSelectAnnotation: (ann) => {
        const line = Number((ann as unknown as { line_start?: number }).line_start) || 1;
        const cur = deps.getCm();
        if (cur) cur.jumpToLine(line);
        msg(String(ann.comment || ''), 'info');
      },
    });
    deps.setCm(nextCm);
  }

  function scheduleSave(): void {
    if (deps.getConflictPending()) return;
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { saveTimer = null; void saveNow(); }, AUTO_SAVE_MS);
  }

  async function saveNow(): Promise<boolean> {
    const cm = deps.getCm();
    const curNodeId = deps.getCurNodeId();
    if (!cm || !curNodeId || deps.getConflictPending()) return false;
    if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
    const text = cm.getValue();
    const run = saveChain.then(async () => {
      try {
        const res = await postJSON<{ sha256?: string; chars?: number }>(
          '/api/book/node/save',
          { confirm: true, slug, node_id: curNodeId, text, base_sha256: deps.getBaseSha() },
        );
        if (deps.isDestroyed()) return false;
        deps.setBaseSha(String(res.sha256 || deps.getBaseSha()));
        deps.setCurChars(Number(res.chars || deps.getCurChars()));
        deps.setDirty(false);
        paintStatus();
        deps.paintTree();
        return true;
      } catch (err) {
        if (deps.isDestroyed()) return false;
        if (err instanceof ApiError && err.status === 409) {
          deps.setConflictPending(true);
          deps.setDirty(true);
          paintStatus();
          const disk = (err.payload && (err.payload.disk as Record<string, unknown>)) || {};
          await openConflictDialog(deps.conflictDeps, {
            chars: typeof disk.chars === 'number' ? disk.chars : undefined,
            updated_at: typeof disk.updated_at === 'string' ? disk.updated_at : undefined,
          });
          return false;
        }
        paintStatus();
        msg(`保存失败：${err instanceof Error ? err.message : '未知错误'}（正文未丢，可重试）`, 'err');
        return false;
      }
    });
    saveChain = run.catch(() => undefined);
    return run;
  }

  async function writeDraft(): Promise<void> {
    const cm = deps.getCm();
    const curNodeId = deps.getCurNodeId();
    if (!cm || !curNodeId) return;
    try {
      const baseSha = deps.getBaseSha();
      await draftGuard.put({
        key: `book:${slug}:${curNodeId}`,
        kind: 'book',
        root: slug,
        path: curNodeId,
        content: cm.getValue(),
        cursor: null,
        baseHash: baseSha,
        baseLength: baseSha.length,
        updatedAt: Date.now(),
      });
    } catch { /* IndexedDB 不可用时不阻塞离开 */ }
  }

  function registerDirtySource(): void {
    if (unregisterDirty) unregisterDirty();
    const curNodeId = deps.getCurNodeId();
    unregisterDirty = draftGuard.register(`book:${slug}:${curNodeId}`, {
      category: 'book',
      label: `《${deps.bookTitle()}》${deps.getCurTitle() || curNodeId}`,
      isDirty: () => deps.getDirty() || deps.getConflictPending(),
      flush: () => { void saveNow(); },
    });
  }

  function destroy(): void {
    if (saveTimer) clearTimeout(saveTimer);
    if (unregisterDirty) unregisterDirty();
  }

  return { paintHead, paintStatus, remountEditor, scheduleSave, saveNow, writeDraft, registerDirtySource, destroy };
}
