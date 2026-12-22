/**
 * #book 写作台 · F1 场景条 / 节拍条绘制与场景切换子模块（从 book_desk.ts 拆出，ENG-02）。
 */

import { getJSON } from '../core/api';
import { qs } from '../core/dom';
import { applyExternalChange, type Cm6ShellHandle } from '../editor/cm6_shell';
import {
  expandMaxFromBook,
  findAnchorLine,
  openSceneEditDialog,
  paintBeatBar,
  paintBeatWork,
  paintSceneStrip,
  sceneBodyChars,
  serializeFenceLine,
  toggleExpandPick,
  type BeatIssueRow,
  type BeatSheetView,
  type BeatSpan,
  type BeatView,
  type CandidateView,
  type SceneSpanView,
} from './book_beats';
import type { BookDeskOptions, BookRoute, BookViewPayload, NodeViewPayload } from './book_desk_types';
import { createBookExpandOps } from './book_desk_expand';

export interface BookBeatsDeps {
  slug: string;
  route: BookRoute;
  dialogHost: HTMLElement;
  onRoute: BookDeskOptions['onRoute'];
  msg: BookDeskOptions['msg'];
  chrome: typeof import('./book_desk_chrome');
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
  getStripEl: () => HTMLElement | null;
  getBeatsBarEl: () => HTMLElement | null;
  getBeatWorkEl: () => HTMLElement | null;
  getScenes: () => SceneSpanView[];
  getNvBeatSpans: () => Record<string, BeatSpan>;
  getCurScene: () => string;
  setCurScene: (sid: string) => void;
  getSheet: () => BeatSheetView | null;
  setSheet: (s: BeatSheetView | null) => void;
  getCandidates: () => CandidateView[];
  getExpandPicked: () => string[];
  setExpandPicked: (v: string[]) => void;
  getTensionSpark: () => Node | null;
  setTensionSpark: (n: Node | null) => void;
  getPickMode: () => boolean;
  setPickMode: (v: boolean) => void;
  getWorkOpen: () => boolean;
  setWorkOpen: (v: boolean) => void;
  absorbNodePayload: (nv: NodeViewPayload) => void;
  saveNow: () => Promise<boolean>;
  scheduleSave: () => void;
  openNode: (id: string) => Promise<void>;
  paintStatus: () => void;
  paintPanel: () => void;
  loadContext: () => Promise<void>;
}

export function createBookBeatsOps(deps: BookBeatsDeps) {
  let sheetIssues: BeatIssueRow[] = [];
  let beatsCandidates: string[] = [];

  const expandOps = createBookExpandOps({
    slug: deps.slug,
    dialogHost: deps.dialogHost,
    msg: deps.msg,
    isDestroyed: deps.isDestroyed,
    getBook: deps.getBook,
    getCurNodeId: deps.getCurNodeId,
    getCurStatus: deps.getCurStatus,
    getBaseSha: deps.getBaseSha,
    setBaseSha: deps.setBaseSha,
    getDirty: deps.getDirty,
    setDirty: deps.setDirty,
    getCm: deps.getCm,
    docText: deps.docText,
    getNvBeatSpans: deps.getNvBeatSpans,
    getSheet: deps.getSheet,
    getExpandPicked: deps.getExpandPicked,
    setExpandPicked: deps.setExpandPicked,
    setTensionSpark: deps.setTensionSpark,
    saveNow: deps.saveNow,
    openNode: deps.openNode,
    paintStatus: deps.paintStatus,
    paintBeats,
    reloadBeats,
    reloadNodeExtras,
  });

  function sceneBeatsFor(): BeatView[] {
    const sheet = deps.getSheet();
    if (!sheet) return [];
    const scenes = deps.getScenes();
    const curScene = deps.getCurScene();
    const nvBeatSpans = deps.getNvBeatSpans();
    const scene = scenes.find((s) => s.sid === curScene) || null;
    if (!scene) return sheet.beats;
    return sheet.beats.filter((b) => {
      const span = nvBeatSpans[b.id];
      // 尚未在正文落锚的拍也归入当前场展示，避免新生成/保存的节拍表被节拍条隐藏
      if (!span) return true;
      const anchor0 = span.start_line - 1;
      return anchor0 >= scene.start_line - 1 && anchor0 <= scene.end_line - 1;
    });
  }

  function paintBeats(): void {
    const stripEl = deps.getStripEl();
    const beatsBarEl = deps.getBeatsBarEl();
    const beatWorkEl = deps.getBeatWorkEl();
    if (!stripEl || !beatsBarEl || !beatWorkEl) return;
    const lockedNow = deps.getCurStatus() === 'locked';
    const text = deps.docText();
    const scenes = deps.getScenes();
    const book = deps.getBook();
    paintSceneStrip(
      stripEl,
      scenes,
      deps.getCurScene(),
      (scene) => sceneBodyChars(text, scene),
      (sid) => pickScene(sid),
    );
    paintBeatBar(
      beatsBarEl,
      {
        sheet: deps.getSheet(),
        issues: sheetIssues,
        beatsCandidates,
        sceneBeats: sceneBeatsFor(),
        busyExpand: expandOps.isBusyExpand(),
        busyBeats: expandOps.isBusyBeats(),
        locked: lockedNow,
        hasScenes: scenes.length > 0,
        expandMaxChars: expandMaxFromBook(book && book.book),
        expandPicked: deps.getExpandPicked(),
        tensionSpark: deps.getTensionSpark(),
        pickMode: deps.getPickMode(),
      },
      {
        onGenerateBeats: () => { void expandOps.generateBeats(); },
        onBeatJump: (bid) => jumpToBeat(bid),
        onOpenTemplatePicker: () => { void expandOps.openTemplatePickerDialog(); },
        onInsertStarterBeats: () => { void expandOps.insertStarterBeats(); },
        onTogglePick: (bid) => {
          deps.setExpandPicked(toggleExpandPick(deps.getExpandPicked(), bid));
          paintBeats();
        },
        onExpandPicked: () => { void expandOps.startExpandPicked(); },
        onTogglePickMode: () => {
          deps.setPickMode(!deps.getPickMode());
          paintBeats();
        },
      },
    );
    paintBeatWork(
      beatWorkEl,
      {
        sheet: deps.getSheet(),
        sceneBeats: sceneBeatsFor(),
        candidates: deps.getCandidates(),
        expandBid: expandOps.getExpandBid(),
        busyExpand: expandOps.isBusyExpand(),
        locked: lockedNow,
        hasScenes: scenes.length > 0,
      },
      {
        onExpand: (bid) => { void expandOps.startExpand(bid); },
        onCancelExpand: () => { void expandOps.cancelExpand(); },
        onAdopt: (cand) => expandOps.adoptCandidate(cand),
        onDiscard: (cand) => { void expandOps.discardCandidate(cand); },
      },
    );
    deps.chrome.decorateBeatWorkDrawer(beatWorkEl, deps.getWorkOpen(), (next) => {
      deps.setWorkOpen(next);
      paintBeats();
    });
  }

  async function reloadBeats(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId) return;
    try {
      const res = await getJSON<{
        sheet: BeatSheetView | null;
        issues: BeatIssueRow[];
        candidates: string[];
      }>(`/api/book/beats?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(curNodeId)}`);
      deps.setSheet(res.sheet || null);
      sheetIssues = Array.isArray(res.issues) ? res.issues : [];
      beatsCandidates = Array.isArray(res.candidates) ? res.candidates : [];
    } catch (err) {
      deps.setSheet(null);
      sheetIssues = [];
      beatsCandidates = [];
      deps.msg(`节拍表读取失败：${err instanceof Error ? err.message : '未知错误'}`, 'err');
    }
    paintBeats();
  }

  async function reloadNodeExtras(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId || deps.isDestroyed()) return;
    try {
      const nv = await getJSON<NodeViewPayload>(
        `/api/book/node?slug=${encodeURIComponent(deps.slug)}&node=${encodeURIComponent(curNodeId)}`,
      );
      if (deps.isDestroyed()) return;
      deps.absorbNodePayload(nv);
    } catch {
      /* 增益读面：失败保留现有状态 */
    }
    await reloadBeats();
    deps.paintStatus();
  }

  function jumpToBeat(bid: string): void {
    const cm = deps.getCm();
    if (!cm) return;
    const nvBeatSpans = deps.getNvBeatSpans();
    let line0 = findAnchorLine(deps.docText(), bid);
    if (line0 === null && nvBeatSpans[bid]) line0 = nvBeatSpans[bid].start_line - 1;
    if (line0 === null || line0 < 0) {
      deps.msg(`节拍 ${bid} 还没有在正文里放锚（<!-- ms:beat ${bid} -->）`, 'err');
      return;
    }
    cm.jumpToLine(line0 + 1);
    const beat = deps.getSheet()?.beats.find((b) => b.id === bid);
    if (beat && beat.binding !== 'bound') {
      const card = qs(`.bk-ghost[data-bid="${bid}"]`, deps.getBeatWorkEl() || undefined);
      if (card) {
        card.scrollIntoView({ block: 'nearest' });
        const btn = qs<HTMLButtonElement>('button', card);
        if (btn) btn.focus();
      }
    }
  }

  function pickScene(sid: string): void {
    deps.setCurScene(sid);
    deps.onRoute({ scene: sid || undefined });
    const scene = deps.getScenes().find((s) => s.sid === sid);
    const cm = deps.getCm();
    if (scene && cm) cm.jumpToLine(scene.start_line);
    paintBeats();
    if ((deps.route.tab || 'scene') === 'scene') void deps.loadContext();
  }

  function editScene(scene: SceneSpanView): void {
    openSceneEditDialog(deps.dialogHost, {
      scene,
      onConfirm: (sid, attrs) => {
        const cm = deps.getCm();
        if (!cm) return;
        const doc = cm.view.state.doc;
        if (scene.start_line < 1 || scene.start_line > doc.lines) return;
        const line = doc.line(scene.start_line);
        applyExternalChange(
          cm.view,
          { from: line.from, to: line.to, insert: serializeFenceLine(sid, attrs) },
          { addToHistory: false },
        );
        scene.attrs = attrs;
        deps.setDirty(true);
        deps.paintStatus();
        deps.scheduleSave();
        paintBeats();
        if ((deps.route.tab || 'scene') === 'scene') deps.paintPanel();
      },
    });
  }

  return {
    paintBeats,
    reloadBeats,
    reloadNodeExtras,
    pickScene,
    editScene,
  };
}
