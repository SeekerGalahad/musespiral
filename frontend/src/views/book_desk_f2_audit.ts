/**
 * #book 写作台 · F2 出场矩阵 / POV 审计 / 定稿与重开子模块（从 book_desk_f2.ts 拆出，ENG-02）。
 */

import { ApiError, getJSON, postJSON, waitForJob } from '../core/api';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import type { BeatSheetView, CandidateView, SceneSpanView } from './book_beats';
import type {
  AuditState,
  CodexCardView,
  PanelFaceState,
  PovAuditPayload,
  ReopenImpactPayload,
} from './book_panels';
import type { BookDeskOptions, BookTreeNode } from './book_desk_types';

export interface BookF2AuditDeps {
  slug: string;
  dialogHost: HTMLElement;
  msg: BookDeskOptions['msg'];
  panels: typeof import('./book_panels');
  faces: PanelFaceState;
  isDestroyed: () => boolean;
  getCurNodeId: () => string;
  getCurTitle: () => string;
  getCurStatus: () => string;
  setCurStatus: (s: string) => void;
  getDirty: () => boolean;
  setDeriveStale: (v: boolean) => void;
  getCm: () => Cm6ShellHandle | null;
  getScenes: () => SceneSpanView[];
  getSheet: () => BeatSheetView | null;
  getCandidates: () => CandidateView[];
  getNodeIssues: () => Array<{ code?: string; message?: string }>;
  getAudit: () => AuditState;
  setAudit: (a: AuditState) => void;
  getAuditLlmJobId: () => string;
  setAuditLlmJobId: (id: string) => void;
  nextMatrixToken: () => number;
  getMatrixToken: () => number;
  flatChapters: () => BookTreeNode[];
  loadFace: (tab: 'codex' | 'hooks' | 'props') => Promise<void>;
  saveNow: () => Promise<boolean>;
  remountEditor: (text: string, readOnly: boolean) => Promise<void>;
  refreshTree: () => Promise<void>;
  paintHead: () => void;
  paintStatus: () => void;
  paintPanel: () => void;
}

export function createBookF2AuditOps(deps: BookF2AuditDeps) {
  const {
    auditToAnnotations, buildMatrix, finalizeCheckRows,
    impactRows, openFinalizeDialog, openReopenDialog,
  } = deps.panels;
  let extractJobId = '';

  async function loadMatrix(): Promise<void> {
    const m = deps.faces.codex.matrix;
    const token = deps.nextMatrixToken();
    m.on = true;
    m.state = 'loading';
    m.err = '';
    delete m.grid;
    deps.paintPanel();
    if (deps.faces.codex.state !== 'ok') {
      deps.faces.codex.state = 'idle';
      await deps.loadFace('codex');
      if (token !== deps.getMatrixToken() || deps.isDestroyed()) return;
    }
    try {
      const chapters = deps.flatChapters().map((n) => ({ id: n.id, title: n.title || n.id }));
      const chars = deps.faces.codex.cards.filter((c) => c.type === 'character');
      const mentionsByNode: Record<string, Record<string, number>> = {};
      const queue = chapters.slice();
      const worker = async (): Promise<void> => {
        for (;;) {
          const ch = queue.shift();
          if (!ch || token !== deps.getMatrixToken()) return;
          try {
            const r = await getJSON<{ cards?: CodexCardView[] }>(
              `/api/book/codex?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(ch.id)}`,
            );
            const hits: Record<string, number> = {};
            for (const c of r.cards || []) {
              const n = Number(c.mentions);
              if (n > 0) hits[c.id] = n;
            }
            mentionsByNode[ch.id] = hits;
          } catch {
            mentionsByNode[ch.id] = {};
          }
        }
      };
      await Promise.all([worker(), worker(), worker(), worker()]);
      if (token !== deps.getMatrixToken() || deps.isDestroyed()) return;
      m.grid = buildMatrix(chapters, chars, mentionsByNode, deps.getScenes(), deps.getCurNodeId());
      m.state = 'ok';
    } catch (err) {
      if (deps.isDestroyed()) return;
      m.state = 'err';
      m.err = err instanceof Error ? err.message : '未知错误';
    }
    if (!deps.isDestroyed()) deps.paintPanel();
  }

  function applyAuditAnnotations(): void {
    const cm = deps.getCm();
    if (!cm) return;
    const total = cm.view.state.doc.lines;
    const list = auditToAnnotations(deps.getAudit().findings, total);
    cm.setAnnotations(list as unknown as Parameters<Cm6ShellHandle['setAnnotations']>[0]);
  }

  async function runPovAudit(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    const audit = deps.getAudit();
    if (!curNodeId || audit.running) return;
    audit.running = true;
    audit.err = '';
    deps.paintStatus();
    deps.paintPanel();
    try {
      const r = await getJSON<PovAuditPayload>(
        `/api/book/pov/audit?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(curNodeId)}`,
      );
      if (deps.isDestroyed()) return;
      audit.findings = Array.isArray(r.annotations) ? r.annotations : [];
      audit.scenes = Array.isArray(r.scenes) ? r.scenes : [];
      audit.coverage = Number(r.ledger_coverage && r.ledger_coverage.facts) || 0;
      audit.ran = true;
      audit.err = '';
    } catch (err) {
      if (deps.isDestroyed()) return;
      audit.err = err instanceof Error ? err.message : '未知错误';
      audit.ran = false;
      audit.findings = [];
    }
    audit.running = false;
    if (!deps.isDestroyed()) {
      applyAuditAnnotations();
      deps.paintStatus();
      deps.paintPanel();
    }
  }

  async function runPovAuditLlm(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    const audit = deps.getAudit();
    if (!curNodeId || deps.getAuditLlmJobId() || !audit.ran) return;
    try {
      const r = await postJSON<{ job_id?: string }>('/api/book/pov/audit_llm', {
        confirm: true, slug: deps.slug, node_id: curNodeId,
      });
      const jid = String(r.job_id || '');
      deps.setAuditLlmJobId(jid);
      deps.paintStatus();
      deps.paintPanel();
      const job = await waitForJob(jid);
      deps.setAuditLlmJobId('');
      if (deps.isDestroyed()) return;
      if (job.status === 'failed') {
        deps.msg(`模型二遍失败：${String(job.error || '未知原因')}（第一遍规则结果仍在）`, 'err');
      } else {
        const res = (job.result || {}) as {
          annotations?: PovAuditPayload['annotations'];
          dropped_unanchored?: number;
        };
        const kept = Array.isArray(res.annotations) ? res.annotations : [];
        const seen = new Set(audit.findings.map((f) => `${f.code}|${f.line}|${f.snippet}`));
        for (const f of kept) {
          const key = `${f.code}|${f.line}|${f.snippet}`;
          if (!seen.has(key)) {
            seen.add(key);
            audit.findings.push(f);
          }
        }
        const dropped = Number(res.dropped_unanchored) || 0;
        deps.msg(
          `模型二遍完成：新增 ${kept.length} 条${dropped ? `，${dropped} 条锚不上原文被丢弃` : ''}（已合并进 gutter）`,
          'ok',
        );
      }
      applyAuditAnnotations();
      deps.paintStatus();
      deps.paintPanel();
    } catch (err) {
      deps.setAuditLlmJobId('');
      deps.paintStatus();
      if (deps.isDestroyed()) return;
      if (err instanceof ApiError && err.status === 409) {
        deps.msg('该书已有正在执行的 POV 审计任务，等它完成后再试', 'err');
      } else {
        deps.msg(`模型二遍发起失败：${err instanceof Error ? err.message : '未知错误'}（将重新发起 1 次调用）`, 'err');
      }
    }
  }

  function openFinalizeFlow(): void {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || deps.getCurStatus() === 'locked') return;
    const sheet = deps.getSheet();
    const audit = deps.getAudit();
    const rows = finalizeCheckRows(
      deps.getNodeIssues(),
      sheet ? { beats: sheet.beats.map((b) => ({ id: b.id, title: b.title, status: b.status })) } : null,
      deps.getCandidates().length,
      audit.ran ? { ran: true, findings: audit.findings, coverage: audit.coverage } : null,
      deps.getScenes().length,
    );
    openFinalizeDialog(deps.dialogHost, {
      title: `定稿前检查 · ${deps.getCurTitle() || curNodeId}`,
      rows,
      onConfirm: () => { void doFinalize(); },
    });
  }

  async function doFinalize(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId) return;
    if (deps.getDirty()) {
      const ok = await deps.saveNow();
      if (!ok && deps.getDirty()) {
        deps.msg('先解决保存，再定稿（抽取读的是磁盘上的正文）', 'err');
        return;
      }
    }
    try {
      const r = await postJSON<{ job_id?: string; extract_error?: string }>('/api/book/finalize', {
        confirm: true, slug: deps.slug, node_id: curNodeId,
      });
      if (deps.isDestroyed()) return;
      deps.setCurStatus('locked');
      deps.faces.props.locked = true;
      deps.faces.props.extractErr = '';
      deps.faces.props.extracting = !!r.job_id && !r.extract_error;
      if (r.extract_error) {
        deps.faces.props.extractErr = String(r.extract_error);
        deps.msg(`定稿完成，但抽取入队失败：${r.extract_error}（正文已锁定，设定未更新）`, 'err');
      }
      deps.faces.codex.state = 'idle';
      deps.faces.hooks.state = 'idle';
      deps.faces.props.state = 'idle';
      deps.paintHead();
      deps.paintStatus();
      const cm = deps.getCm();
      await deps.remountEditor(cm ? cm.getValue() : '', true);
      await deps.refreshTree();
      deps.paintPanel();
      if (r.job_id && !r.extract_error) {
        extractJobId = String(r.job_id);
        deps.msg('已定稿并锁定；模型正在读这一章，结果只产提案', 'ok');
        const job = await waitForJob(extractJobId);
        extractJobId = '';
        deps.faces.props.extracting = false;
        if (deps.isDestroyed()) return;
        if (job.status === 'failed') {
          deps.faces.props.extractErr = String(job.error || '两次输出都未通过解析或校验（原始输出已留存）');
          deps.msg(`抽取失败：正文已定稿，设定未更新（${deps.faces.props.extractErr}）`, 'err');
        } else {
          const n = Number(((job.result || {}) as { proposals?: number }).proposals) || 0;
          deps.msg(n ? `抽取完成：${n} 条待裁决提案` : '抽取完成：本章没有提出新提案', 'ok');
        }
        deps.faces.codex.state = 'idle';
        deps.faces.hooks.state = 'idle';
        deps.faces.props.state = 'idle';
        deps.paintPanel();
      }
    } catch (err) {
      if (deps.isDestroyed()) return;
      deps.faces.props.extracting = false;
      deps.paintPanel();
      deps.msg(`定稿失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  function openReopenFlow(): void {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || deps.getCurStatus() !== 'locked') return;
    const title = `重开 ${deps.getCurTitle() || curNodeId}？`;
    const show = (rows: ReturnType<typeof impactRows>, loading: boolean): void => {
      openReopenDialog(deps.dialogHost, { title, rows, loading, onConfirm: () => { void doReopen(); } });
    };
    show([], true);
    void (async () => {
      try {
        const imp = await getJSON<ReopenImpactPayload>(
          `/api/book/reopen/impact?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(curNodeId)}`,
        );
        if (!deps.isDestroyed()) show(impactRows(imp), false);
      } catch (err) {
        if (!deps.isDestroyed()) deps.msg(`影响分析失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
      }
    })();
  }

  async function doReopen(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId) return;
    try {
      const r = await postJSON<{ stale_proposals?: string[] }>('/api/book/reopen', {
        confirm: true, slug: deps.slug, node_id: curNodeId,
      });
      if (deps.isDestroyed()) return;
      const stale = Array.isArray(r.stale_proposals) ? r.stale_proposals : [];
      deps.setCurStatus('revising');
      deps.setDeriveStale(true);
      deps.faces.props.locked = false;
      deps.faces.props.extracting = false;
      deps.faces.props.extractErr = '';
      deps.faces.codex.state = 'idle';
      deps.faces.hooks.state = 'idle';
      deps.faces.props.state = 'idle';
      deps.setAudit({ running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 });
      deps.paintHead();
      deps.paintStatus();
      const cm = deps.getCm();
      await deps.remountEditor(cm ? cm.getValue() : '', false);
      await deps.refreshTree();
      deps.paintPanel();
      deps.msg(stale.length ? `已重开：${stale.length} 条提案随正文改动标为作废` : '已重开这一章（重开前已自动存快照）', 'ok');
    } catch (err) {
      if (!deps.isDestroyed()) deps.msg(`重开失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
  }

  return { loadMatrix, runPovAudit, runPovAuditLlm, openFinalizeFlow, openReopenFlow };
}
