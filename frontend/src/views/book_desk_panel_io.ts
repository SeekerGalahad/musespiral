/**
 * #book 右栏页签与数据面加载 / 采纳 / 快速操作（从 book_desk.ts 拆出，Wave 3 ≤ 500L 治理）。
 */

import { getJSON, postJSON } from '../core/api';
import { qs } from '../core/dom';
import { applyExternalChange, type Cm6ShellHandle } from '../editor/cm6_shell';
import type { AdoptOutcome, EnrichedProposalView } from './book_patch_drawer';
import type {
  AuditState,
  BookPanelOpts,
  CodexCardView,
  HooksFaceState,
  PanelFaceState,
  ProposalView,
} from './book_panels';
import {
  contextPreviewText,
  openFullPromptDialog,
  parseFenceLine,
  renderScenePanelBody,
  type ContextView,
  type SceneSpanView,
} from './book_beats';
import { nextHookId, renderSurfacingPanel, surfacingFromContext } from './book_surfacing';
import { el, fenceLineWithPov, type BookDeskOptions, type BookRoute } from './book_desk_types';

export interface BookPanelIoDeps {
  slug: string;
  route: BookRoute;
  hosts: BookDeskOptions['hosts'];
  onRoute: BookDeskOptions['onRoute'];
  msg: BookDeskOptions['msg'];
  faces: PanelFaceState;
  facePending: Partial<Record<'codex' | 'hooks' | 'props', Promise<void>>>;
  panels: typeof import('./book_panels');
  isDestroyed: () => boolean;
  getCurNodeId: () => string;
  getCurStatus: () => string;
  getDeriveStale: () => boolean;
  getCm: () => Cm6ShellHandle | null;
  getScenes: () => SceneSpanView[];
  getCurScene: () => string;
  getAudit: () => AuditState;
  setDirty: (v: boolean) => void;
  paintStatus: () => void;
  paintTree: () => void;
  paintBeats: () => void;
  saveNow: () => Promise<boolean>;
  editScene: (scene: SceneSpanView) => void;
  auditActions: () => Parameters<typeof import('./book_panels').renderAuditCard>[2];
  panelFaceActions: () => Parameters<typeof import('./book_panels').renderPanelData>[3];
  saveHook: (data: Parameters<Parameters<typeof import('./book_panels').openHookEditDialog>[1]['onSave']>[0]) => Promise<void>;
  ensureDerivePanel: (body: HTMLElement) => Promise<void>;
  paintDeriveBadge: () => void;
}

export function createBookPanelIo(deps: BookPanelIoDeps) {
  const { slug, route, hosts, onRoute, msg, faces, facePending, panels, paintTree, saveNow } = deps;
  const { renderBookPanel, renderPanelData, renderAuditCard, openHookEditDialog } = panels;

  let ctx: ContextView | null = null;
  let ctxState: 'loading' | 'ok' | 'err' = 'loading';
  let ctxError = '';
  let ctxSeq = 0;

  function panelOpts(): BookPanelOpts {
    return {
      tab: route.tab || 'scene',
      locked: deps.getCurStatus() === 'locked',
      badge: faces.props.proposals.filter((p) => p.status === 'pending').length,
      deriveStale: deps.getDeriveStale(),
      onTab: (t) => {
        route.tab = t;
        onRoute({ tab: t });
        paintPanel();
        if (t === 'scene') void loadContext();
        const btn = qs<HTMLElement>(`.bk-tab[data-tab="${t}"]`, hosts.panel);
        if (btn) setTimeout(() => btn.focus(), 0);
      },
    };
  }

  async function loadFace(tab: 'codex' | 'hooks' | 'props'): Promise<void> {
    const f = faces[tab];
    if (f.state === 'loading' && facePending[tab]) return facePending[tab];
    const reqNode = deps.getCurNodeId();
    if (f.state !== 'idle' || !reqNode) return;
    f.state = 'loading';
    f.err = '';
    if ((route.tab || 'scene') === tab) paintPanel();
    let task!: Promise<void>;
    task = (async () => {
      try {
        if (tab === 'codex') {
          const r = await getJSON<{ cards?: CodexCardView[] }>(
            `/api/book/codex?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (deps.isDestroyed() || deps.getCurNodeId() !== reqNode) return;
          const cf = faces.codex;
          cf.cards = Array.isArray(r.cards) ? r.cards : [];
          if (!cf.picked || !cf.cards.some((c) => c.id === cf.picked)) {
            cf.picked = cf.cards.length ? cf.cards[0].id : '';
          }
        } else if (tab === 'hooks') {
          const r = await getJSON<HooksFaceState['data']>(
            `/api/book/hooks?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (deps.isDestroyed() || deps.getCurNodeId() !== reqNode) return;
          faces.hooks.data = r;
        } else {
          const r = await getJSON<{ proposals?: ProposalView[] }>(
            `/api/book/patches?slug=${encodeURIComponent(slug)}&node=${encodeURIComponent(reqNode)}`,
          );
          if (deps.isDestroyed() || deps.getCurNodeId() !== reqNode) return;
          faces.props.proposals = Array.isArray(r.proposals) ? r.proposals : [];
          faces.props.locked = deps.getCurStatus() === 'locked';
        }
        f.state = 'ok';
      } catch (err) {
        if (deps.isDestroyed() || deps.getCurNodeId() !== reqNode) return;
        f.state = 'err';
        f.err = err instanceof Error ? err.message : '未知错误';
      } finally {
        if (facePending[tab] === task) delete facePending[tab];
      }
      if (!deps.isDestroyed() && deps.getCurNodeId() === reqNode) {
        paintPanel();
        if (tab === 'hooks') paintTree();
      }
    })();
    facePending[tab] = task;
    return task;
  }

  async function adoptProposals(ids: string[]): Promise<AdoptOutcome> {
    if (!ids.length) return { adopted: [], stale: [] };
    try {
      const r = await postJSON<{ adopted?: string[]; stale?: string[]; skipped?: string[] }>(
        '/api/book/patch/adopt',
        { confirm: true, slug, ids },
      );
      const adopted = Array.isArray(r.adopted) ? r.adopted : [];
      const stale = Array.isArray(r.stale) ? r.stale : [];
      msg(
        stale.length
          ? `已采纳 ${adopted.length} 条；${stale.length} 条双陈旧检查未过，已作废（请重新抽取）`
          : `已采纳 ${adopted.length} 条（每条都已留快照）`,
        stale.length ? 'err' : 'ok',
      );
      faces.codex.state = 'idle';
      faces.hooks.state = 'idle';
      faces.props.state = 'idle';
      await loadFace('props');
      if (!deps.isDestroyed()) paintPanel();
      return { adopted, stale, proposals: faces.props.proposals as EnrichedProposalView[] };
    } catch (err) {
      if (deps.isDestroyed()) return { adopted: [], stale: [] };
      msg(`采纳失败：${err instanceof Error ? err.message : '未知错误'}（设定未改）`, 'err');
      throw err;
    }
  }

  async function quickSetPov(scene: SceneSpanView, charId: string): Promise<void> {
    const cm = deps.getCm();
    if (!cm || !charId) return;
    const doc = cm.view.state.doc;
    if (scene.start_line < 1 || scene.start_line > doc.lines) return;
    const line = doc.line(scene.start_line);
    const attrs = { ...parseFenceLine(line.text).attrs, pov: charId };
    applyExternalChange(
      cm.view,
      { from: line.from, to: line.to, insert: fenceLineWithPov(scene.sid, line.text, charId) },
      { addToHistory: false },
    );
    scene.attrs = attrs;
    deps.setDirty(true);
    deps.paintStatus();
    deps.paintBeats();
    const ok = await saveNow();
    if (deps.isDestroyed() || !ok) return;
    if ((route.tab || 'scene') === 'scene') await loadContext();
  }

  async function quickAddHook(): Promise<void> {
    if (faces.hooks.state !== 'ok' && deps.getCurNodeId()) {
      if (faces.hooks.state === 'err') faces.hooks.state = 'idle';
      await loadFace('hooks');
    }
    if (deps.isDestroyed()) return;
    if (faces.hooks.state !== 'ok') {
      msg('伏笔列表尚未载入，为避免覆盖已有编号请稍后重试', 'err');
      return;
    }
    const existing = (faces.hooks.data?.hooks || []).map((h) => h.id);
    openHookEditDialog(hosts.dialog, {
      hook: { id: nextHookId(existing), title: '', priority: 2, status: 'open', derived: 'planted' },
      onSave: (data) => { void deps.saveHook(data); },
    });
  }

  function paintPanel(): void {
    renderBookPanel(hosts.panel, panelOpts());
    const tab = (route.tab || 'scene') as string;
    const body = qs('[role="tabpanel"]', hosts.panel);
    if (!body) return;
    const curNodeId = deps.getCurNodeId();
    if (tab === 'scene') {
      if (faces.codex.state === 'idle' && curNodeId) void loadFace('codex');
      if (faces.hooks.state === 'idle' && curNodeId) void loadFace('hooks');
      const scenes = deps.getScenes();
      const curScene = deps.getCurScene();
      const legacy = el('div', { className: 'bk-surf-legacy' });
      renderScenePanelBody(
        legacy,
        { scenes, currentSid: curScene, ctx, ctxState, ctxError },
        {
          onEditScene: (scene) => deps.editScene(scene),
          onRefreshContext: () => { void loadContext(); },
          onShowFullPrompt: () => openFullPromptDialog(hosts.dialog, contextPreviewText(ctx ? ctx.layers : {})),
        },
      );
      const audit = deps.getAudit();
      let auditNode: HTMLElement | null = null;
      if (audit.ran || audit.running || audit.err) {
        auditNode = el('div', { className: 'bk-surf-audit' });
        renderAuditCard(auditNode, audit, deps.auditActions());
      } else {
        renderAuditCard(legacy, audit, deps.auditActions());
      }
      renderSurfacingPanel(body, {
        scene: scenes.find((s) => s.sid === curScene) || null,
        surfacing: surfacingFromContext(ctx),
        characters: faces.codex.cards.filter((c) => c.type === 'character').map((c) => ({ id: c.id, name: c.name || c.id })),
        legacyDetailsNode: legacy,
        auditNode,
        onQuickSetPov: (s, id) => { void quickSetPov(s, id); },
        onOpenHooks: () => panelOpts().onTab('hooks'),
        onQuickAddHook: () => { void quickAddHook(); },
        onOpenCodex: (entityId) => { faces.codex.picked = entityId; panelOpts().onTab('codex'); },
        onOpenCodexTab: () => panelOpts().onTab('codex'),
      });
      return;
    }
    if (tab === 'codex' || tab === 'hooks' || tab === 'props') {
      renderPanelData(body, tab, faces, deps.panelFaceActions());
      if (faces[tab].state === 'idle') void loadFace(tab);
    }
    if (tab === 'derive') {
      void deps.ensureDerivePanel(body);
    }
    deps.paintDeriveBadge();
  }

  async function loadContext(): Promise<void> {
    const curNodeId = deps.getCurNodeId();
    if (!curNodeId) return;
    const seq = ++ctxSeq;
    ctxState = 'loading';
    ctxError = '';
    paintPanel();
    try {
      const q = new URLSearchParams({ slug, node: curNodeId });
      const curScene = deps.getCurScene();
      if (curScene) q.set('scene', curScene);
      const res = await getJSON<ContextView & { empty_scene?: boolean }>(`/api/book/context?${q.toString()}`);
      if (seq !== ctxSeq || deps.isDestroyed()) return;
      ctx = res.empty_scene || !res.manifest ? null : res;
      ctxState = 'ok';
    } catch (err) {
      if (seq !== ctxSeq || deps.isDestroyed()) return;
      ctxState = 'err';
      ctxError = err instanceof Error ? err.message : '未知错误';
    }
    if (!deps.isDestroyed()) paintPanel();
  }

  return { panelOpts, loadFace, adoptProposals, paintPanel, loadContext };
}
