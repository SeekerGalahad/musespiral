/**
 * Tier C F1：#book 中栏的场景条 / 节拍步进条 / 幽灵段落 / 候选稿与对照采纳（门面模块）。
 *
 * 子模块分工（Wave 3 ≤ 500L 治理）：
 *   - `book_beats_model.ts`   服务端视图类型与纯函数（vitest 锁行为）
 *   - `book_beats_dialogs.ts` 右栏「场景与上下文」页签与对话框
 *   - `book_beats.ts`         中栏场景条 / 节拍步进条 / 节拍工作区绘制 + 全量向后兼容 re-export
 */

import { el as elBase } from '../core/dom';
import {
  DEFAULT_EXPAND_MAX_CHARS,
  OVER_EXPAND_TEXT,
  beatChip,
  candidateSummary,
  contractReport,
  expandGate,
  ghostTitle,
  slopBadge,
  type BeatIssueRow,
  type BeatSheetView,
  type BeatView,
  type CandidateView,
  type SceneSpanView,
} from './book_beats_model';

export * from './book_beats_model';
export {
  dlgClose,
  openAdoptDialog,
  openFullPromptDialog,
  openSceneEditDialog,
  renderScenePanelBody,
  type ScenePanelActions,
  type ScenePanelState,
} from './book_beats_dialogs';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

/** 「📐 套用拆书配方」按钮（空表与有表共用；有回调才渲染）。 */
function appendTemplateButton(
  host: HTMLElement,
  st: Pick<BeatBarState, 'locked' | 'busyBeats'>,
  actions: { onOpenTemplatePicker?: () => void },
  emptyTable: boolean,
): void {
  if (!actions.onOpenTemplatePicker) return;
  const tpl = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '📐 套用拆书配方');
  tpl.disabled = st.locked || (!emptyTable && st.busyBeats);
  tpl.title = emptyTable ? '从拆书实验室存下的配方一键灌入本章节拍表' : '从拆书实验室存下的配方一键灌入本章节拍表（覆盖节拍表，不动正文）';
  tpl.addEventListener('click', () => actions.onOpenTemplatePicker?.());
  host.appendChild(tpl);
}

// ── DOM 绘制（宿主与动作由 book_desk.ts 提供；本文件不碰 hash / toast） ──

export interface BeatFlowActions {
  locked: () => boolean;
  jumpToLine: (line1based: number) => void;
  onPickScene: (sid: string) => void;
  onGenerateBeats: () => void;
  onBeatJump: (bid: string) => void;
  onExpand: (bid: string) => void;
  onCancelExpand: () => void;
  onAdopt: (cand: CandidateView) => void;
  onDiscard: (cand: CandidateView) => void;
  onRefreshContext: () => void;
  onEditScene: (scene: SceneSpanView) => void;
  onShowFullPrompt: () => void;
}

/** 场景条（role=tablist；「s02 对坐 · 1,180 字」，未写显示「未写」）。 */
export function paintSceneStrip(
  host: HTMLElement,
  scenes: SceneSpanView[],
  currentSid: string,
  charsOfScene: (scene: SceneSpanView) => number,
  onPick: (sid: string) => void,
): void {
  host.innerHTML = '';
  host.setAttribute('role', 'tablist');
  host.setAttribute('aria-label', '本章场景');
  if (!scenes.length) {
    host.hidden = true;
    return;
  }
  host.hidden = false;
  for (const scene of scenes) {
    const n = charsOfScene(scene);
    const title = (scene.attrs.title || '').trim();
    const tab = el('button', {
      className: 'bk-scene-tab',
      role: 'tab',
      type: 'button',
      'data-sid': scene.sid,
      title: `场景 ${scene.sid} · 第 ${scene.start_line}–${scene.end_line} 行`,
    });
    tab.setAttribute('aria-selected', scene.sid === currentSid ? 'true' : 'false');
    tab.tabIndex = scene.sid === currentSid ? 0 : -1;
    tab.appendChild(document.createTextNode(title && title !== scene.sid ? `${scene.sid} ${title}` : scene.sid));
    tab.appendChild(el('span', { className: 'bk-scene-n' }, n > 0 ? `${n.toLocaleString('zh-CN')} 字` : '未写'));
    tab.addEventListener('click', () => onPick(scene.sid));
    host.appendChild(tab);
  }
}

export interface BeatBarState {
  sheet: BeatSheetView | null;
  issues: BeatIssueRow[];
  beatsCandidates: string[];
  sceneBeats: BeatView[];
  busyExpand: boolean;
  busyBeats: boolean;
  locked: boolean;
  hasScenes: boolean;
  expandMaxChars?: number;
  expandPicked?: readonly string[];
  tensionSpark?: Node | null;
  pickMode?: boolean;
}

/**
 * 节拍步进条（flex-wrap 换行不滚动；空表时「AI 起节拍」是主按钮——文案写明
 * 1 次 AI 调用；有表时的再次起节拍收为次按钮，结果进候选区不覆盖现有表）。
 */
export function paintBeatBar(
  host: HTMLElement,
  st: BeatBarState,
  actions: Pick<BeatFlowActions, 'onGenerateBeats' | 'onBeatJump'> & {
    onOpenTemplatePicker?: () => void;
    onInsertStarterBeats?: () => void;
    onTogglePick?: (bid: string) => void;
    onExpandPicked?: () => void;
    onTogglePickMode?: () => void;
  },
): void {
  host.innerHTML = '';
  host.hidden = false;
  host.classList.toggle('is-pick-mode', !!st.pickMode);
  host.setAttribute('role', 'group');
  host.setAttribute('aria-label', '本章节拍');
  host.appendChild(el('span', { className: 'bk-beats-cap' }, '节拍'));
  const chips = el('span', { className: 'bk-beats-chips' });
  if (!st.sheet || !st.sheet.beats.length) {
    chips.appendChild(el('span', { className: 'bk-beats-empty' }, '本章还没有节拍表。'));
    host.appendChild(chips);
    const gen = el('button', { className: 'btn btn-primary btn-sm', type: 'button' }, 'AI 起节拍');
    gen.disabled = st.locked || st.busyBeats;
    gen.title = '将发起 1 次 AI 调用（计费）';
    gen.addEventListener('click', () => actions.onGenerateBeats());
    host.appendChild(gen);
    if (actions.onInsertStarterBeats) {
      const starter = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '插入 3 拍模板');
      starter.disabled = st.locked || st.busyBeats;
      starter.title = '零调用插入「入局 / 推进 / 留钩」3 拍基础节拍表，可立即按拍扩写';
      starter.addEventListener('click', () => actions.onInsertStarterBeats?.());
      host.appendChild(starter);
    }
    appendTemplateButton(host, st, actions, true);
    if (st.busyBeats) host.appendChild(el('span', { className: 'bk-beats-busy' }, '起节拍中…'));
    return;
  }
  const picked = new Set(st.expandPicked || []);
  for (const beat of st.sceneBeats) {
    const chip = beatChip(beat);
    const b = el('button', {
      className: 'bk-beat-chip',
      type: 'button',
      'data-bid': beat.id,
      'data-state': chip.state,
      'data-binding': beat.binding,
      title: `${beat.id} ${beat.title} · ${chip.label} · 目标 ${beat.target_chars} 字${
        beat.binding === 'unbound' ? ' · 尚未在正文里放锚' : ''
      }`,
    });
    b.setAttribute('aria-pressed', picked.has(beat.id) ? 'true' : 'false');
    b.appendChild(el('span', { className: 'bk-beat-chk', 'aria-hidden': 'true' }, picked.has(beat.id) ? '✓' : ''));
    b.appendChild(document.createTextNode(`${beat.id} ${beat.title}`));
    b.appendChild(el('span', { className: 'bk-beat-st' }, ` · ${chip.label}`));
    b.addEventListener('click', (ev) => {
      const mev = ev as MouseEvent;
      if (actions.onTogglePick && (st.pickMode || mev.shiftKey || mev.metaKey || mev.ctrlKey)) {
        mev.preventDefault();
        actions.onTogglePick(beat.id);
        return;
      }
      actions.onBeatJump(beat.id);
    });
    chips.appendChild(b);
  }
  host.appendChild(chips);
  if (actions.onTogglePickMode && st.sceneBeats.length) {
    const pm = el('button', { className: 'btn btn-ghost btn-sm', type: 'button', 'aria-pressed': st.pickMode ? 'true' : 'false' }, '多选扩写');
    pm.title = '切换节拍多选模式（也可用 Shift/⌘ + 点击）';
    pm.addEventListener('click', () => actions.onTogglePickMode?.());
    host.appendChild(pm);
  }
  const again = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, 'AI 重起节拍');
  again.disabled = st.locked || st.busyBeats || st.busyExpand;
  again.title = '将发起 1 次 AI 调用；结果进候选区，不覆盖现有表';
  again.addEventListener('click', () => actions.onGenerateBeats());
  host.appendChild(again);
  appendTemplateButton(host, st, actions, false);
  const gate = expandGate(st.sheet.beats, Array.from(picked), st.expandMaxChars ?? DEFAULT_EXPAND_MAX_CHARS);
  if (gate.picked > 0) {
    host.appendChild(el('span', { className: `bk-expand-gate num${gate.over ? ' badge-err' : ''}`, title: gate.over ? OVER_EXPAND_TEXT : '' }, gate.label));
    if (actions.onExpandPicked) {
      const go = el('button', { className: 'btn btn-primary btn-sm', type: 'button' }, `按拍扩写（${gate.picked} 拍）`);
      go.disabled = gate.over || st.busyExpand || st.busyBeats || st.locked;
      go.title = gate.over ? OVER_EXPAND_TEXT : '将发起 1 次 AI 调用（计费）';
      go.addEventListener('click', () => actions.onExpandPicked?.());
      host.appendChild(go);
    }
    if (gate.over) host.appendChild(el('span', { className: 'bk-beats-issue' }, OVER_EXPAND_TEXT));
  }
  if (st.tensionSpark) {
    const wrap = el('span', { className: 'bk-beats-tension', title: '拆书配方的参考张力曲线（只作节奏参考）' }, ['参考张力']);
    wrap.appendChild(st.tensionSpark);
    host.appendChild(wrap);
  }
  if (st.busyExpand) {
    host.appendChild(el('span', { className: 'bk-beats-busy' }, '扩写任务进行中，其余扩写已暂停'));
  }
  if (st.sheet.beats.length && !st.sceneBeats.length) {
    host.appendChild(
      el(
        'span',
        { className: 'bk-beats-busy' },
        st.hasScenes ? '当前场没有节拍锚（拍在别的场，或还没有放锚）' : '本章还没有场景围栏',
      ),
    );
  }
  for (const issue of st.issues) {
    if (issue.severity === 'error') {
      host.appendChild(el('span', { className: 'bk-beats-issue' }, `节拍表：${issue.message}`));
    }
  }
}

export interface BeatWorkState {
  sheet: BeatSheetView | null;
  sceneBeats: BeatView[];
  candidates: CandidateView[];
  expandBid: string;
  busyExpand: boolean;
  locked: boolean;
  hasScenes: boolean;
}

/** 解析正在扩写的节拍 id 集（兼容单拍 `'b01'` 与多拍 `'b01,b02'`）。 */
export function expandBidSet(expandBid: string): Set<string> {
  return new Set(
    String(expandBid || '')
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean),
  );
}

/** 返回当前正在扩写的节拍列表（单拍或多拍；非 busyExpand 时为空）。 */
export function expandingBeats(all: readonly BeatView[], expandBid: string, busyExpand: boolean): BeatView[] {
  if (!busyExpand) return [];
  const ids = expandBidSet(expandBid);
  return ids.size ? all.filter((b) => ids.has(b.id)) : [];
}

/**
 * 节拍工作区（幽灵段落 / 进行态 / 候选卡的落点；同章单扩写 job 期间其余「扩写」置灰）。
 */
export function paintBeatWork(
  host: HTMLElement,
  st: BeatWorkState,
  actions: Pick<BeatFlowActions, 'onExpand' | 'onCancelExpand' | 'onAdopt' | 'onDiscard'>,
): void {
  host.innerHTML = '';
  if (st.locked) {
    host.hidden = true;
    return;
  }
  host.hidden = false;
  const beatsWithCards = new Set(st.candidates.map((c) => c.bid));
  const all = st.sheet ? st.sheet.beats : [];
  const expandBeats = expandingBeats(all, st.expandBid, st.busyExpand);
  const expandingIds = new Set(expandBeats.map((b) => b.id));
  const ghosts = st.sceneBeats.filter((b) => !expandingIds.has(b.id) && (b.binding !== 'bound' || beatsWithCards.has(b.id)));
  if (!ghosts.length && !st.candidates.length && !expandBeats.length) {
    host.hidden = true;
    return;
  }
  if (expandBeats.length) {
    host.appendChild(busyCard(expandBeats, actions));
    for (const cand of st.candidates.filter((c) => expandingIds.has(c.bid))) {
      host.appendChild(candidateCard(cand, true, actions));
    }
    return;
  }
  for (const beat of ghosts) {
    host.appendChild(ghostCard(beat, st.busyExpand, actions));
    for (const cand of st.candidates.filter((c) => c.bid === beat.id)) {
      host.appendChild(candidateCard(cand, st.busyExpand, actions));
    }
  }
  const anchored = new Set(ghosts.map((b) => b.id));
  for (const cand of st.candidates) {
    if (anchored.has(cand.bid)) continue;
    host.appendChild(candidateCard(cand, st.busyExpand, actions));
  }
}

function ghostCard(
  beat: BeatView,
  busyExpand: boolean,
  actions: Pick<BeatFlowActions, 'onExpand'>,
): HTMLElement {
  const box = el('div', { className: 'bk-ghost', 'data-bid': beat.id });
  box.appendChild(el('strong', { className: 'bk-ghost-t' }, ghostTitle(beat)));
  if (beat.binding === 'unbound') {
    box.appendChild(
      el('p', { className: 'bk-ghost-note' }, '这一拍还没有在正文里放锚（<!-- ms:beat … -->），扩写稿暂不能自动落位。'),
    );
  }
  if (beat.summary) box.appendChild(el('p', { className: 'bk-ghost-sum' }, beat.summary));
  const foot = el('div', { className: 'bk-ghost-foot' });
  const btn = el('button', { className: 'btn btn-primary btn-sm', type: 'button' }, '扩写这一拍');
  btn.disabled = busyExpand;
  btn.title = busyExpand ? '已有扩写任务在进行（同章一次一个）' : '将发起 1 次 AI 调用（计费）';
  btn.addEventListener('click', () => actions.onExpand(beat.id));
  foot.appendChild(btn);
  foot.appendChild(el('span', { className: 'bk-ghost-cost' }, '1 次 AI 调用'));
  box.appendChild(foot);
  return box;
}

function busyCard(
  beats: BeatView[],
  actions: Pick<BeatFlowActions, 'onCancelExpand'>,
): HTMLElement {
  const first = beats[0];
  const label = beats.length === 1
    ? `${first.id} ${first.title} · 扩写中…`
    : `${beats.map((b) => b.id).join(' + ')}（共 ${beats.length} 拍）· 扩写中…`;
  const box = el('div', { className: 'bk-ghost bk-ghost-busy', 'data-bid': beats.map((b) => b.id).join(',') });
  box.appendChild(el('strong', { className: 'bk-ghost-t' }, label));
  const foot = el('div', { className: 'bk-ghost-foot' });
  const cancel = el('button', { className: 'btn btn-sm', type: 'button' }, '取消（已发起的调用仍会计费）');
  cancel.addEventListener('click', () => actions.onCancelExpand());
  foot.appendChild(cancel);
  box.appendChild(foot);
  return box;
}

function candidateCard(
  cand: CandidateView,
  busyExpand: boolean,
  actions: Pick<BeatFlowActions, 'onAdopt' | 'onDiscard'>,
): HTMLElement {
  const box = el('div', { className: 'bk-cand', 'data-cand': cand.name });
  const head = el('div', { className: 'bk-cand-head' });
  head.appendChild(el('strong', {}, `${cand.bid} 候选稿 · ${Number(cand.chars).toLocaleString('zh-CN')} 字`));
  head.appendChild(
    el('span', { className: 'bk-cand-meta' }, `目标 ${cand.target_chars} 字 · ${cand.model || '模型'} · ${cand.created || ''}`),
  );
  box.appendChild(head);
  const badges = el('div', { className: 'bk-cand-badges' });
  const rep = contractReport(cand.checks);
  badges.appendChild(
    el('span', { className: `badge ${rep.ok ? 'badge-ok' : 'badge-warn'}`, title: rep.fails.join('；') || '全部通过' },
      `契约检查 ${rep.passed}/${rep.total} 通过`),
  );
  if (!rep.ok) {
    for (const f of rep.fails) badges.appendChild(el('span', { className: 'badge badge-warn' }, f));
  }
  for (const w of rep.leaks) {
    badges.appendChild(el('span', { className: 'badge badge-err' }, `泄漏风险：${w}`));
  }
  badges.appendChild(el('span', { className: 'badge' }, slopBadge(cand.checks)));
  box.appendChild(badges);
  box.appendChild(el('p', { className: 'bk-cand-sum' }, candidateSummary(cand.text)));
  const foot = el('div', { className: 'bk-cand-foot' });
  const adopt = el('button', { className: 'btn btn-primary btn-sm', type: 'button' }, '对照采纳');
  adopt.disabled = busyExpand;
  adopt.addEventListener('click', () => actions.onAdopt(cand));
  const drop = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '丢弃');
  drop.disabled = busyExpand;
  drop.addEventListener('click', () => actions.onDiscard(cand));
  foot.appendChild(adopt);
  foot.appendChild(drop);
  box.appendChild(foot);
  return box;
}
