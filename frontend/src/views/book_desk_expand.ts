/**
 * #book 写作台 · F1 起节拍 / 扩写 / 候选采纳与丢弃子模块（从 book_desk_beats.ts 拆出，ENG-02）。
 */

import { ApiError, postJSON, waitForJob } from '../core/api';
import { applyExternalChange, type Cm6ShellHandle } from '../editor/cm6_shell';
import {
  buildInsertHunk,
  contextTail,
  contractReport,
  expandGate,
  expandMaxFromBook,
  findAnchorLine,
  insertLineAfterAnchor,
  openAdoptDialog,
  type BeatSheetView,
  type BeatSpan,
  type CandidateView,
} from './book_beats';
import type { BookDeskOptions, BookViewPayload } from './book_desk_types';

export interface BookExpandDeps {
  slug: string;
  dialogHost: HTMLElement;
  msg: BookDeskOptions['msg'];
  isDestroyed: () => boolean;
  getBook: () => BookViewPayload | null;
  getCurNodeId: () => string;
  getCurStatus: () => string;
  getBaseSha: () => string;
  setBaseSha: (v: string) => void;
  getDirty: () => boolean;
  setDirty: (v: boolean) => void;
  getCm: () => Cm6ShellHandle | null;
  docText: () => string;
  getNvBeatSpans: () => Record<string, BeatSpan>;
  getSheet: () => BeatSheetView | null;
  getExpandPicked: () => string[];
  setExpandPicked: (v: string[]) => void;
  setTensionSpark: (n: Node | null) => void;
  saveNow: () => Promise<boolean>;
  openNode: (id: string) => Promise<void>;
  paintStatus: () => void;
  paintBeats: () => void;
  reloadBeats: () => Promise<void>;
  reloadNodeExtras: () => Promise<void>;
}

export function createBookExpandOps(deps: BookExpandDeps) {
  let expandBid = '';
  let expandJobId = '';
  let beatsJobId = '';
  let templatePicker: typeof import('./book_template_picker') | null = null;

  async function generateBeats(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || beatsJobId || expandJobId || deps.getCurStatus() === 'locked') return;
    try {
      const res = await postJSON<{ job_id?: string }>('/api/book/beats/generate', {
        confirm: true, slug: deps.slug, node_id: curNodeId,
      });
      beatsJobId = String(res.job_id || '');
      deps.paintBeats();
      const job = await waitForJob(beatsJobId);
      beatsJobId = '';
      if (deps.isDestroyed()) return;
      if (job.status === 'failed') {
        deps.msg(`起节拍失败：${String(job.error || '两次输出都未通过解析或校验（原始输出已留存）')}`, 'err');
      } else {
        const r = (job.result || {}) as { beats?: number; candidate?: boolean };
        const n = Number(r.beats) || 0;
        deps.msg(
          r.candidate
            ? `新节拍表（${n} 拍）已存入候选区，未覆盖现有表`
            : `已生成节拍表（${n} 拍）。待写拍在节拍条里，点「扩写这一拍」开始`,
          'ok',
        );
      }
      await deps.reloadNodeExtras();
    } catch (err) {
      beatsJobId = '';
      deps.paintBeats();
      if (deps.isDestroyed()) return;
      if (err instanceof ApiError && err.status === 409) {
        deps.msg('该章已有正在执行的起节拍任务，等它完成后再试', 'err');
      } else {
        deps.msg(`起节拍发起失败：${err instanceof Error ? err.message : '未知错误'}（可重试，将重新发起 1 次调用）`, 'err');
      }
    }
  }

  async function runExpand(bids: string[]): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || !bids.length || expandJobId || beatsJobId || deps.getCurStatus() === 'locked') return;
    if (deps.getDirty()) {
      const ok = await deps.saveNow();
      if (!ok && deps.getDirty()) {
        deps.msg('先解决保存，再扩写（候选落位校验需要最新正文）', 'err');
        return;
      }
    }
    try {
      const res = await postJSON<{ job_id?: string }>('/api/book/expand', {
        confirm: true, slug: deps.slug, node_id: curNodeId, bids,
      });
      expandBid = bids.length === 1 ? bids[0] : bids.join(',');
      expandJobId = String(res.job_id || '');
      deps.paintBeats();
      const job = await waitForJob(expandJobId);
      expandJobId = '';
      expandBid = '';
      if (deps.isDestroyed()) return;
      if (job.status === 'failed') {
        deps.msg(`扩写失败：${String(job.error || '未知原因')}（可重试，将重新发起 1 次调用）`, 'err');
      } else {
        const r = (job.result || {}) as { note?: string; landed?: unknown[] };
        if (r.note) deps.msg(String(r.note));
        else if (Array.isArray(r.landed) && r.landed.length) deps.msg('扩写完成，候选稿已就绪，请对照后采纳', 'ok');
        else deps.msg('扩写完成，但没有候选稿落盘（该拍可能因正文变化被跳过）', 'err');
      }
      await deps.reloadNodeExtras();
    } catch (err) {
      expandJobId = '';
      expandBid = '';
      deps.paintBeats();
      if (deps.isDestroyed()) return;
      if (err instanceof ApiError && err.status === 409) {
        deps.msg('该章已有正在执行的扩写任务（同章一次一个），等它完成后再试', 'err');
      } else {
        deps.msg(`扩写发起失败：${err instanceof Error ? err.message : '未知错误'}（可重试，将重新发起 1 次调用）`, 'err');
      }
    }
  }

  async function startExpand(bid: string): Promise<void> {
    await runExpand([bid]);
  }

  async function startExpandPicked(): Promise<void> {
    const sheet = deps.getSheet();
    if (!sheet) return;
    const book = deps.getBook();
    const picked = deps.getExpandPicked();
    const gate = expandGate(sheet.beats, picked, expandMaxFromBook(book && book.book));
    if (!gate.picked || gate.over) return;
    await runExpand([...picked]);
  }

  async function openTemplatePickerDialog(): Promise<void> {
    try {
      if (!templatePicker) templatePicker = await import('./book_template_picker');
      const sheet = deps.getSheet();
      await templatePicker.openTemplatePickerDialog({
        dialogHost: deps.dialogHost,
        hasExistingBeats: !!(sheet && sheet.beats.length),
        onApply: async (tplSheet, curve) => {
          await postJSON('/api/book/beats/save', { slug: deps.slug, node_id: deps.getCurNodeId(), sheet: tplSheet });
          deps.setTensionSpark(templatePicker?.renderTensionSparkline(curve) ?? null);
          deps.setExpandPicked([]);
          await deps.reloadBeats();
          deps.msg('已灌入拆书配方节拍表（正文未改动）', 'ok');
        },
        onMsg: (text, kind) => deps.msg(text, kind === 'ok' ? 'ok' : 'err'),
      });
    } catch (err) {
      deps.msg(`配方选择器装载失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function cancelExpand(): Promise<void> {
    if (!expandJobId) return;
    try {
      await postJSON('/api/jobs/cancel', { job_id: expandJobId });
      deps.msg('已请求取消：已发起的调用仍会计费，未开始的扩写会放弃');
    } catch (err) {
      deps.msg(`取消失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  async function discardCandidate(cand: CandidateView): Promise<void> {
    try {
      await postJSON('/api/book/expand/discard', {
        confirm: true, slug: deps.slug, node_id: deps.getCurNodeId(), name: cand.name,
      });
      deps.msg(`已丢弃 ${cand.bid} 的候选稿（正文与节拍表未动）`, 'ok');
      await deps.reloadNodeExtras();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        deps.msg('这份候选稿已经不存在（可能已被裁决）', 'err');
        await deps.reloadNodeExtras();
        return;
      }
      deps.msg(`丢弃失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function adoptCandidate(cand: CandidateView): void {
    const cm = deps.getCm();
    const curNodeId = deps.getCurNodeId();
    if (!cm || !curNodeId) return;
    void (async () => {
      if (deps.getDirty()) {
        const ok = await deps.saveNow();
        if (!ok && deps.getDirty()) {
          deps.msg('先解决保存，再采纳候选稿', 'err');
          return;
        }
      }
      const text = deps.docText();
      const anchor = findAnchorLine(text, cand.bid);
      const at = anchor === null ? insertLineAfterAnchor(deps.getNvBeatSpans(), cand.bid) : anchor + 1;
      if (at === null || at < 0 || at > text.split('\n').length) {
        deps.msg(
          `节拍 ${cand.bid} 还没有锚点行，无法定位插入位置；先在正文里放 <!-- ms:beat ${cand.bid} -->`,
          'err',
        );
        return;
      }
      openAdoptDialog(deps.dialogHost, {
        bid: cand.bid,
        leftText: contextTail(text, at),
        candText: cand.text.trim(),
        report: contractReport(cand.checks),
        checks: cand.checks,
        onConfirm: () => { void doAdopt(cand, at); },
      });
    })();
  }

  async function doAdopt(cand: CandidateView, at: number): Promise<void> {
    const hunk = buildInsertHunk(cand.text, at);
    const curNodeId = deps.getCurNodeId();
    try {
      const res = await postJSON<{ sha256?: string }>('/api/book/node/apply', {
        confirm: true, slug: deps.slug, node_id: curNodeId, base_sha256: deps.getBaseSha(), hunks: [hunk],
      });
      const cm = deps.getCm();
      if (cm) {
        const doc = cm.view.state.doc;
        const pos = at >= doc.lines ? doc.length : doc.line(Math.min(at + 1, doc.lines)).from;
        const insertText = hunk.new_lines.length ? `${hunk.new_lines.join('\n')}\n` : '';
        applyExternalChange(cm.view, { from: pos, to: pos, insert: insertText }, { addToHistory: false });
      }
      deps.setBaseSha(String(res.sha256 || deps.getBaseSha()));
      deps.setDirty(false);
      deps.paintStatus();
      try {
        await postJSON('/api/book/expand/discard', { confirm: true, slug: deps.slug, node_id: curNodeId, name: cand.name });
      } catch (err) {
        deps.msg(
          `候选卡收除失败：${err instanceof Error ? err.message : '未知错误'}；刷新后它会再出现，可再丢弃`,
          'err',
        );
      }
      await deps.reloadNodeExtras();
      deps.msg(`已采纳 ${cand.bid}（已自动存快照）`, 'ok');
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        deps.msg('正文已被别处改过（base_sha256 过期），已重新载入；请重新对照后再采纳', 'err');
        await deps.openNode(curNodeId);
        return;
      }
      deps.msg(`采纳失败：${err instanceof Error ? err.message : '未知错误'}（候选稿保留，正文未动）`, 'err');
    }
  }

  async function insertStarterBeats(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || deps.getCurStatus() === 'locked') return;
    try {
      await postJSON('/api/book/beats/save', {
        confirm: true,
        slug: deps.slug,
        node_id: curNodeId,
        sheet: {
          schema_version: 1,
          chapter: curNodeId,
          brief: '基础三拍推进',
          beats: [
            { id: 'b01', title: '入局定调', purpose: 'hook', summary: '交代场景氛围与人物当下目标', target_chars: 400, status: 'todo' },
            { id: 'b02', title: '冲突升级', purpose: 'escalate', summary: '阻力出现并推动人物做出选择', target_chars: 500, status: 'todo' },
            { id: 'b03', title: '转折留钩', purpose: 'turn', summary: '给出本场结果并抛向下一场悬念', target_chars: 400, status: 'todo' },
          ],
        },
      });
      deps.setExpandPicked([]);
      await deps.reloadBeats();
      deps.msg('已插入 3 拍基础节拍表，可直接按拍扩写', 'ok');
    } catch (err) {
      deps.msg(`插入模板失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  return {
    getExpandBid: () => expandBid,
    isBusyExpand: () => !!expandJobId,
    isBusyBeats: () => !!beatsJobId,
    generateBeats,
    insertStarterBeats,
    startExpand,
    startExpandPicked,
    openTemplatePickerDialog,
    cancelExpand,
    discardCandidate,
    adoptCandidate,
  };
}
