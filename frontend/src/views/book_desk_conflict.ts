/**
 * #book 写作台 · 409 冲突对话框与草稿恢复条（从 book_desk.ts 拆出，ENG-02）。
 */

import { getJSON, postJSON } from '../core/api';
import { draftGuard } from '../core/draft_guard';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import { el, fmtInt, type BookDeskOptions, type NodeViewPayload } from './book_desk_types';

export interface ConflictDeps {
  slug: string;
  dialogHost: HTMLElement;
  getStatusEl: () => HTMLElement | null;
  getCurNodeId: () => string;
  getCm: () => Cm6ShellHandle | null;
  getDirty: () => boolean;
  getCurChars: () => number;
  setDirty: (v: boolean) => void;
  setConflictPending: (v: boolean) => void;
  setBaseSha: (v: string) => void;
  setCurChars: (v: number) => void;
  paintStatus: () => void;
  scheduleSave: () => void;
  msg: BookDeskOptions['msg'];
}

/** 本地 IndexedDB 草稿恢复条（仅在 baseHash 与当前磁盘 sha 一致且内容不同时提示）。 */
export async function offerDraftRestore(deps: ConflictDeps, diskSha: string): Promise<void> {
  const curNodeId = deps.getCurNodeId();
  const key = `book:${deps.slug}:${curNodeId}`;
  let rec: Awaited<ReturnType<typeof draftGuard.get>> = null;
  try {
    rec = await draftGuard.get(key);
  } catch {
    return;
  }
  if (!rec || typeof rec.content !== 'string' || rec.baseHash !== diskSha) return;
  const cm = deps.getCm();
  const cur = cm ? cm.getValue() : '';
  if (rec.content === cur) {
    void draftGuard.remove(key);
    return;
  }
  const row = el('div', { className: 'bk-draft-row', role: 'status' });
  const when = new Date(rec.updatedAt);
  const hh = String(when.getHours()).padStart(2, '0');
  const mm = String(when.getMinutes()).padStart(2, '0');
  row.appendChild(document.createTextNode(`有一份未保存的草稿（${hh}:${mm}）`));
  const recover = el('button', { className: 'btn btn-sm', type: 'button' }, '恢复');
  recover.addEventListener('click', () => {
    const activeCm = deps.getCm();
    if (activeCm && rec) {
      activeCm.setValueExternal(rec.content);
      deps.setDirty(true);
      deps.paintStatus();
      deps.scheduleSave();
    }
    row.remove();
    void draftGuard.remove(key);
  });
  const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃');
  drop.addEventListener('click', () => {
    row.remove();
    void draftGuard.remove(key);
  });
  row.appendChild(recover);
  row.appendChild(drop);
  const statusEl = deps.getStatusEl();
  if (statusEl) statusEl.insertBefore(row, statusEl.firstChild);
}

/** 409 冲突对话框（默认焦点「留在这里」；无覆盖磁盘版按钮）。 */
export async function openConflictDialog(
  deps: ConflictDeps,
  diskInfo?: { chars?: number; updated_at?: string },
): Promise<void> {
  const diskChars = diskInfo && diskInfo.chars ? fmtInt(diskInfo.chars) : '—';
  const diskAt = diskInfo && diskInfo.updated_at ? diskInfo.updated_at : '刚刚';
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: 'bk-dlg',
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bk-dlg-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, '这一章在别处被改过了'));
  dlg.appendChild(
    el(
      'p',
      {},
      '你打开之后，这个文件又被改了一次，可能是外部编辑器，也可能是另一扇窗口。你正在编辑的内容还在，但没有直接覆盖上去。',
    ),
  );
  const kv = el('dl', { className: 'bk-kv' });
  kv.appendChild(el('dt', {}, '磁盘上的'));
  kv.appendChild(el('dd', {}, `${diskAt} · ${diskChars} 字`));
  kv.appendChild(el('dt', {}, '你的版本'));
  const cm = deps.getCm();
  kv.appendChild(
    el('dd', {}, (deps.getDirty() ? '还没保存 · ' : '') + fmtInt(cm ? cm.getValue().length : deps.getCurChars()) + ' 字'),
  );
  dlg.appendChild(kv);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const stay = el('button', { className: 'btn', type: 'button' }, '留在这里');
  const reload = el('button', { className: 'btn btn-primary', type: 'button' }, '把我的版本存成快照，再加载磁盘版');
  foot.appendChild(stay);
  foot.appendChild(reload);
  dlg.appendChild(foot);
  backdrop.appendChild(dlg);
  deps.dialogHost.innerHTML = '';
  deps.dialogHost.appendChild(backdrop);

  stay.addEventListener('click', () => {
    backdrop.remove();
    stay.focus();
  });
  reload.addEventListener('click', () => {
    void (async () => {
      try {
        const curNodeId = deps.getCurNodeId();
        await postJSON('/api/book/snapshot/create', {
          confirm: true,
          slug: deps.slug,
          node_id: curNodeId,
        });
        const nv = await getJSON<NodeViewPayload>(
          `/api/book/node?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(curNodeId)}`,
        );
        deps.setBaseSha(String(nv.sha256 || ''));
        deps.setCurChars(Number(nv.chars || 0));
        deps.setConflictPending(false);
        deps.setDirty(false);
        const activeCm = deps.getCm();
        if (activeCm) activeCm.setValueExternal(String(nv.text || ''));
        deps.paintStatus();
        backdrop.remove();
        deps.msg('已存快照并加载磁盘版', 'ok');
      } catch (err) {
        deps.msg(`快照恢复失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    })();
  });
  stay.focus();
}
