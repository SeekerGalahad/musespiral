/**
 * Tier C F0：#book 三栏写作台懒加载块（编排门面，ENG-02 + Wave 3 ≤ 500L 模块化拆分）。
 *
 * 冻结接缝（04 §2.4）：
 *   mountBookDesk(opts) → BookDeskHandle { open / refresh / isDirty / flushSave / destroy }
 */

import { getJSON } from '../core/api';
import { qs } from '../core/dom';
import type { Cm6ShellHandle } from '../editor/cm6_shell';
import type { AuditState, PanelFaceState } from './book_panels';
import {
  countCharsStrip,
  type BeatSheetView,
  type BeatSpan,
  type CandidateView,
  type SceneSpanView,
} from './book_beats';
import { createSceneSwitchScheduler, type SceneSwitchScheduler } from './book_surfacing';
import {
  el,
  type BookDeskHandle,
  type BookDeskOptions,
  type BookRoute,
  type BookViewPayload,
  type NodeViewPayload,
  type ScenePayloadRow,
} from './book_desk_types';
import { offerDraftRestore, type ConflictDeps } from './book_desk_conflict';
import { createBookTreeOps } from './book_desk_tree_ops';
import { createDeriveAndPlotOps } from './book_desk_derive_plot';
import { createBookPanelIo } from './book_desk_panel_io';
import { createBookEditorIo } from './book_desk_editor';
import { bindBookDeskSse } from './book_desk_sse';

import './book_desk.css';

export {
  BOOK_TABS, el, fenceLineWithPov, fmtInt, needsBookFlush, parseBookRoute, serializeBookRoute, statusLabel,
  type BookDeskHandle, type BookDeskOptions, type BookPreflightIssue, type BookRoute, type BookTab,
  type BookTreeNode, type BookViewPayload, type NodeViewPayload, type ScenePayloadRow,
} from './book_desk_types';

export async function mountBookDesk(opts: BookDeskOptions): Promise<BookDeskHandle> {
  const { route, hosts, onRoute, msg } = opts;
  const slug = route.slug;

  const [panels, chrome, f2Mod, beatsMod] = await Promise.all([
    import('./book_panels'),
    import('./book_desk_chrome'),
    import('./book_desk_f2'),
    import('./book_desk_beats'),
  ]);
  const { createBookF2Ops } = f2Mod;
  const { createBookBeatsOps } = beatsMod;

  let book: BookViewPayload | null = null;
  let curNodeId = '';
  let curTitle = '';
  let curStatus = 'drafting';
  let baseSha = '';
  let curChars = 0;
  let curTarget = 0;
  let dirty = false;
  let conflictPending = false;
  let destroyed = false;
  let cm: Cm6ShellHandle | null = null;
  let statusEl: HTMLElement | null = null;
  let stripEl: HTMLElement | null = null;
  let beatsBarEl: HTMLElement | null = null;
  let beatWorkEl: HTMLElement | null = null;

  let scenes: SceneSpanView[] = [];
  let nvBeatSpans: Record<string, BeatSpan> = {};
  let curScene = '';
  let sheet: BeatSheetView | null = null;
  let candidates: CandidateView[] = [];
  let expandPicked: string[] = [];
  let tensionSpark: Node | null = null;
  let pickMode = false;
  const uiPrefs = chrome.readBookUiPrefs();
  let proseFontSize = uiPrefs.fontSize;
  let workOpen = uiPrefs.workOpen;
  chrome.applyProseFontSize(hosts.editor, proseFontSize);

  let nodeIssues: Array<{ code?: string; message?: string }> = [];
  const faces: PanelFaceState = {
    codex: { state: 'idle', err: '', cards: [], filter: 'all', picked: '', matrix: { on: false, state: 'idle', err: '' } },
    hooks: { state: 'idle', err: '', data: null },
    props: { state: 'idle', err: '', locked: false, extracting: false, extractErr: '', proposals: [] },
  };
  const facePending: Partial<Record<'codex' | 'hooks' | 'props', Promise<void>>> = {};
  let audit: AuditState = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
  let auditLlmJobId = '';
  let deriveStale = false;
  let matrixToken = 0;

  const docText = (): string => (cm ? cm.getValue() : '');

  async function loadBook(): Promise<BookViewPayload> {
    book = await getJSON<BookViewPayload>(`/api/book?slug=${encodeURIComponent(slug)}`);
    return book;
  }

  const sceneSwitcher: SceneSwitchScheduler = createSceneSwitchScheduler({
    getScenes: () => scenes,
    getCurrentSid: () => curScene,
    onSwitch: (sid) => {
      if (destroyed || !scenes.some((s) => s.sid === sid)) return;
      curScene = sid;
      onRoute({ scene: sid });
      beatsOps.paintBeats();
      if ((route.tab || 'scene') === 'scene') void panelIo.loadContext();
    },
  });

  const treeOps = createBookTreeOps({
    slug,
    hosts,
    msg,
    faces,
    getBook: () => book,
    getCurNodeId: () => curNodeId,
    setCurTitle: (t) => { curTitle = t; },
    getDirty: () => dirty,
    getDeriveStale: () => deriveStale,
    loadBook,
    saveNow: () => editorIo.saveNow(),
    openNode,
    paintHead: () => editorIo.paintHead(),
    onSelectTab: (t) => panelIo.panelOpts().onTab(t),
  });
  const { bookTitle, findNode, flatChapters, paintTree, openChapter, refreshTree, createFirstChapter } = treeOps;

  const conflictDeps: ConflictDeps = {
    slug,
    dialogHost: hosts.dialog,
    getStatusEl: () => statusEl,
    getCurNodeId: () => curNodeId,
    getCm: () => cm,
    getDirty: () => dirty,
    getCurChars: () => curChars,
    setDirty: (v) => { dirty = v; },
    setConflictPending: (v) => { conflictPending = v; },
    setBaseSha: (v) => { baseSha = v; },
    setCurChars: (v) => { curChars = v; },
    paintStatus: () => editorIo.paintStatus(),
    scheduleSave: () => editorIo.scheduleSave(),
    msg,
  };

  const editorIo = createBookEditorIo({
    slug,
    hosts,
    msg,
    chrome,
    conflictDeps,
    sceneSwitcher,
    isDestroyed: () => destroyed,
    bookTitle,
    getCurNodeId: () => curNodeId,
    getCurTitle: () => curTitle,
    getCurStatus: () => curStatus,
    getBaseSha: () => baseSha,
    setBaseSha: (v) => { baseSha = v; },
    getCurChars: () => curChars,
    setCurChars: (v) => { curChars = v; },
    getCurTarget: () => curTarget,
    getDirty: () => dirty,
    setDirty: (v) => { dirty = v; },
    getConflictPending: () => conflictPending,
    setConflictPending: (v) => { conflictPending = v; },
    getProseFontSize: () => proseFontSize,
    setProseFontSize: (n) => { proseFontSize = n; },
    getAudit: () => audit,
    getAuditLlmJobId: () => auditLlmJobId,
    getStatusEl: () => statusEl,
    getCm: () => cm,
    setCm: (next) => { cm = next; },
    paintTree,
    runPovAudit: () => f2Ops.runPovAudit(),
    runPovAuditLlm: () => f2Ops.runPovAuditLlm(),
  });

  const f2Ops = createBookF2Ops({
    slug,
    dialogHost: hosts.dialog,
    msg,
    panels,
    faces,
    isDestroyed: () => destroyed,
    getCurNodeId: () => curNodeId,
    getCurTitle: () => curTitle,
    getCurStatus: () => curStatus,
    setCurStatus: (s) => { curStatus = s; },
    getDirty: () => dirty,
    setDeriveStale: (v) => { deriveStale = v; },
    getCm: () => cm,
    docText,
    getScenes: () => scenes,
    getSheet: () => sheet,
    getCandidates: () => candidates,
    getNodeIssues: () => nodeIssues,
    getAudit: () => audit,
    setAudit: (a) => { audit = a; },
    getAuditLlmJobId: () => auditLlmJobId,
    setAuditLlmJobId: (id) => { auditLlmJobId = id; },
    nextMatrixToken: () => ++matrixToken,
    getMatrixToken: () => matrixToken,
    flatChapters,
    loadFace: (tab) => panelIo.loadFace(tab),
    adoptProposals: (ids) => panelIo.adoptProposals(ids),
    saveNow: () => editorIo.saveNow(),
    remountEditor: (text, ro) => editorIo.remountEditor(text, ro),
    refreshTree,
    paintHead: () => editorIo.paintHead(),
    paintStatus: () => editorIo.paintStatus(),
    paintPanel: () => panelIo.paintPanel(),
  });

  const beatsOps = createBookBeatsOps({
    slug,
    route,
    dialogHost: hosts.dialog,
    onRoute,
    msg,
    chrome,
    isDestroyed: () => destroyed,
    getBook: () => book,
    getCurNodeId: () => curNodeId,
    getCurStatus: () => curStatus,
    getBaseSha: () => baseSha,
    setBaseSha: (v) => { baseSha = v; },
    getDirty: () => dirty,
    setDirty: (v) => { dirty = v; },
    getCm: () => cm,
    docText,
    getStripEl: () => stripEl,
    getBeatsBarEl: () => beatsBarEl,
    getBeatWorkEl: () => beatWorkEl,
    getScenes: () => scenes,
    getNvBeatSpans: () => nvBeatSpans,
    getCurScene: () => curScene,
    setCurScene: (sid) => { curScene = sid; },
    getSheet: () => sheet,
    setSheet: (s) => { sheet = s; },
    getCandidates: () => candidates,
    getExpandPicked: () => expandPicked,
    setExpandPicked: (v) => { expandPicked = v; },
    getTensionSpark: () => tensionSpark,
    setTensionSpark: (n) => { tensionSpark = n; },
    getPickMode: () => pickMode,
    setPickMode: (v) => { pickMode = v; },
    getWorkOpen: () => workOpen,
    setWorkOpen: (v) => { workOpen = v; },
    absorbNodePayload,
    saveNow: () => editorIo.saveNow(),
    scheduleSave: () => editorIo.scheduleSave(),
    openNode,
    paintStatus: () => editorIo.paintStatus(),
    paintPanel: () => panelIo.paintPanel(),
    loadContext: () => panelIo.loadContext(),
  });

  const derivePlotOps = createDeriveAndPlotOps({
    slug,
    route,
    hosts,
    msg,
    faces,
    isDestroyed: () => destroyed,
    getBook: () => book,
    getCurNodeId: () => curNodeId,
    getCurStatus: () => curStatus,
    getScenes: () => scenes,
    loadBook,
    loadFace: (tab) => panelIo.loadFace(tab),
    flatChapters,
    openNode,
    paintPanel: () => panelIo.paintPanel(),
  });

  const panelIo = createBookPanelIo({
    slug,
    route,
    hosts,
    onRoute,
    msg,
    faces,
    facePending,
    panels,
    isDestroyed: () => destroyed,
    getCurNodeId: () => curNodeId,
    getCurStatus: () => curStatus,
    getDeriveStale: () => deriveStale,
    getCm: () => cm,
    getScenes: () => scenes,
    getCurScene: () => curScene,
    getAudit: () => audit,
    setDirty: (v) => { dirty = v; },
    paintStatus: () => editorIo.paintStatus(),
    paintTree,
    paintBeats: () => beatsOps.paintBeats(),
    saveNow: () => editorIo.saveNow(),
    editScene: (scene) => beatsOps.editScene(scene),
    auditActions: () => f2Ops.auditActions(),
    panelFaceActions: () => f2Ops.panelFaceActions(),
    saveHook: (data) => f2Ops.saveHook(data),
    ensureDerivePanel: (body) => derivePlotOps.ensureDerivePanel(body),
    paintDeriveBadge: () => derivePlotOps.paintDeriveBadge(),
  });

  function absorbNodePayload(nv: NodeViewPayload): void {
    scenes = [];
    for (const item of nv.scenes || []) {
      const row = item as ScenePayloadRow;
      if (row && typeof row.sid === 'string') {
        scenes.push({ sid: row.sid, start_line: Number(row.start_line) || 0, end_line: Number(row.end_line) || 0, attrs: row.attrs || {} });
      }
    }
    nvBeatSpans = {};
    for (const [aid, span] of Object.entries(nv.beats || {})) {
      nvBeatSpans[aid] = { start_line: Number(span.start_line) || 0, end_line: Number(span.end_line) || 0 };
    }
    candidates = Array.isArray(nv.candidates) ? nv.candidates : [];
    nodeIssues = Array.isArray(nv.issues)
      ? nv.issues.map((i) => ({ code: String(i.code || ''), message: String(i.message || '') }))
      : [];
    if (!scenes.some((s) => s.sid === curScene)) curScene = scenes.length ? scenes[0].sid : '';
  }

  async function openNode(nodeId: string): Promise<void> {
    const nv = await getJSON<NodeViewPayload>(
      `/api/book/node?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(nodeId)}`,
    );
    if (destroyed) return;
    sceneSwitcher.cancel();
    const meta = (nv.meta || {}) as { id?: string; title?: string; status?: string; target_chars?: number };
    curNodeId = String(nv.node_id || meta.id || nodeId);
    curTitle = String(meta.title || '');
    curStatus = String(meta.status || 'drafting');
    baseSha = String(nv.sha256 || '');
    curChars = countCharsStrip(String(nv.text || ''));
    curTarget = Number(meta.target_chars || 0);
    dirty = false;
    conflictPending = false;
    expandPicked = [];
    pickMode = false;
    tensionSpark = null;
    deriveStale = false;
    const wanted = route.scene;
    curScene = wanted && (nv.scenes || []).some((s) => (s as ScenePayloadRow).sid === wanted) ? wanted : '';
    absorbNodePayload(nv);
    delete facePending.codex;
    delete facePending.hooks;
    delete facePending.props;
    faces.codex.state = 'idle';
    faces.hooks.state = 'idle';
    faces.props.state = 'idle';
    faces.props.extractErr = '';
    faces.props.extracting = false;
    faces.props.locked = curStatus === 'locked';
    faces.codex.matrix = { on: false, state: 'idle', err: '' };
    matrixToken += 1;
    audit = { running: false, ran: false, err: '', findings: [], scenes: [], coverage: 0 };
    editorIo.paintHead();
    paintTree();
    await editorIo.remountEditor(String(nv.text || ''), curStatus === 'locked');
    editorIo.paintStatus();
    await offerDraftRestore(conflictDeps, baseSha);
    editorIo.registerDirtySource();
    beatsOps.paintBeats();
    void beatsOps.reloadBeats();
    if ((route.tab || 'scene') === 'scene') void panelIo.loadContext();
    else panelIo.paintPanel();
    if (faces.codex.state === 'idle') void panelIo.loadFace('codex');
    if (faces.hooks.state === 'idle') void panelIo.loadFace('hooks');
    if (route.node !== curNodeId) onRoute({ node: curNodeId });
  }

  const unsubs = bindBookDeskSse({
    slug,
    faces,
    conflictDeps,
    getCurNodeId: () => curNodeId,
    getBaseSha: () => baseSha,
    getDirty: () => dirty,
    getConflictPending: () => conflictPending,
    setConflictPending: (v) => { conflictPending = v; },
    setCurStatus: (s) => { curStatus = s; },
    setDeriveStale: (v) => { deriveStale = v; },
    setAudit: (a) => { audit = a; },
    getCm: () => cm,
    paintHead: () => editorIo.paintHead(),
    paintStatus: () => editorIo.paintStatus(),
    paintPanel: () => panelIo.paintPanel(),
    openNode,
    refreshTree,
    remountEditor: (text, ro) => editorIo.remountEditor(text, ro),
    loadFace: (tab) => panelIo.loadFace(tab),
    reloadNodeExtras: () => beatsOps.reloadNodeExtras(),
    onKeyframeReady: (p) => derivePlotOps.onKeyframeReady(p),
    onAudiobookProgress: (p) => derivePlotOps.onAudiobookProgress(p),
  });

  hosts.editor.innerHTML = '';
  stripEl = el('div', { className: 'bk-scene-strip', hidden: true });
  beatsBarEl = el('div', { className: 'bk-beats-bar', hidden: true });
  beatWorkEl = el('div', { className: 'bk-beat-work', hidden: true });
  const editorClip = el('div', { className: 'bk-editor-clip' });
  statusEl = el('div', { className: 'bk-editor-status' });
  hosts.editor.append(stripEl, beatsBarEl, beatWorkEl, editorClip, statusEl);
  hosts.dialog.innerHTML = '';

  const finBtn = qs<HTMLButtonElement>('#bk-finalize-btn', hosts.head);
  let healthBtn: HTMLButtonElement | null = null;
  if (finBtn) {
    healthBtn = el('button', { id: 'bk-health-btn', className: 'btn btn-ghost btn-sm', type: 'button', title: '零 LLM 章节设定一致性与伏笔体检' }, '🩺 体检');
    healthBtn.hidden = true;
    healthBtn.addEventListener('click', () => {
      if (!curNodeId) return;
      void import('./book_health_check').then((m) =>
        m.openChapterHealthDrawer(slug, curNodeId, { onProceedFinalize: f2Ops.openFinalizeFlow }),
      );
    });
    finBtn.parentElement?.insertBefore(healthBtn, finBtn);
    finBtn.addEventListener('click', () => f2Ops.openFinalizeFlow());
  }
  qs<HTMLButtonElement>('#bk-reopen-btn', hosts.head)?.addEventListener('click', () => f2Ops.openReopenFlow());
  const plotBtn = qs<HTMLButtonElement>('#bk-plot-matrix', hosts.head);
  const onPlotMatrix = derivePlotOps.createPlotMatrixHandler(plotBtn);
  plotBtn?.addEventListener('click', onPlotMatrix);

  await loadBook();
  paintTree();
  panelIo.paintPanel();
  const target = route.node || (flatChapters()[0]?.id ?? '');
  if (target && findNode(target)) {
    await openNode(target);
  } else {
    curNodeId = '';
    curTitle = '';
    dirty = false;
    conflictPending = false;
    editorIo.paintHead();
    editorIo.paintStatus();
    const mk = el('button', { className: 'btn btn-primary', type: 'button' }, '新建第一章');
    mk.addEventListener('click', () => { void createFirstChapter(); });
    editorClip.appendChild(el('div', { className: 'bk-empty-editor' }, [el('p', {}, '这本书还没有任何一章。'), mk]));
  }

  return {
    open: async (patch: Partial<BookRoute>) => {
      if (destroyed) return;
      if (patch.node && patch.node !== curNodeId) { await openChapter(patch.node); return; }
      if (patch.scene !== undefined) {
        if (patch.scene && patch.scene !== curScene) beatsOps.pickScene(patch.scene);
        return;
      }
      if (patch.tab) {
        route.tab = patch.tab;
        panelIo.paintPanel();
        if (patch.tab === 'scene') void panelIo.loadContext();
      }
    },
    refresh: async (scope) => {
      if (destroyed) return;
      if (scope === 'tree') await refreshTree();
      if (scope === 'node' && curNodeId) await openNode(curNodeId);
      if (scope === 'panel' || scope === 'derive') {
        if (scope === 'panel') {
          faces.codex.state = 'idle';
          faces.hooks.state = 'idle';
          faces.props.state = 'idle';
        }
        panelIo.paintPanel();
        if (scope === 'panel' && (route.tab || 'scene') === 'scene') void panelIo.loadContext();
        if (scope === 'derive') derivePlotOps.refreshDerive();
      }
    },
    isDirty: () => dirty || conflictPending,
    flushSave: async () => {
      if (conflictPending) { await editorIo.writeDraft(); return false; }
      if (!dirty) return true;
      const ok = await editorIo.saveNow();
      if (!ok) await editorIo.writeDraft();
      return ok;
    },
    destroy: () => {
      destroyed = true;
      healthBtn?.remove();
      plotBtn?.removeEventListener('click', onPlotMatrix);
      sceneSwitcher.cancel();
      editorIo.destroy();
      unsubs.splice(0).forEach((off) => off());
      derivePlotOps.destroyDerive();
      if (cm) { cm.destroy(); cm = null; }
    },
  };
}
