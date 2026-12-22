/**
 * #book 写作台 SSE 订阅接线（从 book_desk.ts 拆出，Wave 3 ≤ 500L 治理）。
 */

import { on as sseOn } from '../core/sse';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import type { AuditState, PanelFaceState } from './book_panels';
import { openConflictDialog, type ConflictDeps } from './book_desk_conflict';

export interface BookDeskSseDeps {
  slug: string;
  faces: PanelFaceState;
  conflictDeps: ConflictDeps;
  getCurNodeId: () => string;
  getBaseSha: () => string;
  getDirty: () => boolean;
  getConflictPending: () => boolean;
  setConflictPending: (v: boolean) => void;
  setCurStatus: (s: string) => void;
  setDeriveStale: (v: boolean) => void;
  setAudit: (a: AuditState) => void;
  getCm: () => Cm6ShellHandle | null;
  paintHead: () => void;
  paintStatus: () => void;
  paintPanel: () => void;
  openNode: (nodeId: string) => Promise<void>;
  refreshTree: () => Promise<void>;
  remountEditor: (text: string, readOnly: boolean) => Promise<void>;
  loadFace: (tab: 'codex' | 'hooks' | 'props') => Promise<void>;
  reloadNodeExtras: () => Promise<void>;
  onKeyframeReady: (p: Record<string, unknown>) => void;
  onAudiobookProgress: (p: Record<string, unknown>) => void;
}

export function bindBookDeskSse(deps: BookDeskSseDeps): Array<() => void> {
  const { slug, faces } = deps;
  return [
    sseOn('book.node_changed', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== deps.getCurNodeId()) return;
      const sha = String(p.sha256 || '');
      if (sha && sha === deps.getBaseSha()) return;
      if (deps.getDirty() || deps.getConflictPending()) {
        deps.setConflictPending(true);
        deps.paintStatus();
        void openConflictDialog(deps.conflictDeps);
      } else {
        void deps.openNode(deps.getCurNodeId());
      }
    }),
    sseOn('book.tree_changed', (p: Record<string, unknown>) => {
      if (p.slug === slug) void deps.refreshTree();
    }),
    sseOn('book.node_locked', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== deps.getCurNodeId()) return;
      deps.setCurStatus('locked');
      faces.props.locked = true;
      faces.props.state = 'idle';
      deps.paintHead();
      const cm = deps.getCm();
      void deps.remountEditor(cm ? cm.getValue() : '', true).then(() => {
        deps.paintStatus();
        deps.paintPanel();
      });
      void deps.refreshTree();
    }),
    sseOn('book.node_reopened', (p: Record<string, unknown>) => {
      if (p.slug !== slug || p.node_id !== deps.getCurNodeId()) return;
      deps.setCurStatus('revising');
      deps.setDeriveStale(true);
      faces.props.locked = false;
      faces.props.state = 'idle';
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      deps.setAudit({ running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 });
      deps.paintHead();
      const cm = deps.getCm();
      void deps.remountEditor(cm ? cm.getValue() : '', false).then(() => {
        deps.paintStatus();
        deps.paintPanel();
      });
      void deps.refreshTree();
    }),
    sseOn('job.*', (p: Record<string, unknown>) => {
      if (p.kind !== 'fiction_extract' || (p.status !== 'done' && p.status !== 'failed')) return;
      faces.props.state = 'idle';
      faces.props.extracting = false;
      deps.paintPanel();
      void deps.loadFace('props');
    }),
    sseOn('fiction.candidate_ready', (p: Record<string, unknown>) => {
      if (p.slug === slug && p.node_id === deps.getCurNodeId()) void deps.reloadNodeExtras();
    }),
    sseOn('fiction.patch_applied', (p: Record<string, unknown>) => {
      if (p.slug !== slug) return;
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      deps.paintPanel();
    }),
    sseOn('fiction.keyframe_ready', (p: Record<string, unknown>) => {
      if (p.slug === slug) deps.onKeyframeReady(p);
    }),
    sseOn('fiction.audiobook_progress', (p: Record<string, unknown>) => {
      if (p.slug === slug) deps.onAudiobookProgress(p);
    }),
  ];
}
