/**
 * Tier C F1：#book 中栏的场景条 / 节拍步进条 / 幽灵段落 / 候选稿与对照采纳，
 * 以及右栏「场景与上下文」页签数据面（Doc 04 §4.3 中栏全部 / §4.4 页签表首行 /
 * §4.6 交互流 A / §五接线；后端契约 = TierC-01 §四 + mdpub-API契约 §3.29.2）。
 *
 * 与 C3 真后端对接的端点（调用点在 book_desk.ts 收口）：
 *   GET  /api/book/beats            节拍表 + 每拍 binding（幽灵段落的判定面）
 *   POST /api/book/beats/generate   AI 起节拍 → job fiction_beats
 *   POST /api/book/expand           按拍扩写 → job fiction_expand（同章单 job，409）
 *   POST /api/book/expand/discard   丢弃候选稿（服务端动作，刷新不复活）
 *   POST /api/book/node/apply       候选稿按 hunk 采纳（采纳/拒绝后调 discard 收卡，契约 §3.29.2 注）
 *   GET  /api/book/context          上下文预览（manifest + 每层正文，纯读零 LLM）
 *
 * 结构裁决（与 04 §4.3 的一处呈现偏离，已在 §14.1 回写）：幽灵段落与候选卡
 * 不是 CM6 widget 装饰，而是编辑区上方「节拍工作区」里的卡片——cm6_shell.ts
 * 不在本 Wave 文件归属表（00 §4.2）、无扩展注入点，装饰机制不可用；五步交互
 * （扩写→进行态/取消→候选卡→对照采纳→丢弃→刷新复原）的可用性与契约一致
 * 性不受影响。采纳仍走 applyExternalChange（不进 CM6 撤销栈，§4.3 第 4 步）。
 *
 * 纯函数正典在本文件（frontend/tests/book_beats.test.ts 锁行为）；DOM 行为
 * 不在 vitest（node 环境无 jsdom），由 §八走查清单人工/浏览器面覆盖。
 */

import { el as elBase, qs } from '../core/dom';

/** dom.el 的窄包装：children 直接收 string（语义同 core/dom.el / book_desk.el）。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（契约 §3.29.2 / §3.29） ──────────────────────────────

export interface SceneSpanView {
  sid: string;
  start_line: number;
  end_line: number;
  attrs: Record<string, string>;
}

export interface BeatSpan {
  start_line: number;
  end_line: number;
}

export interface BeatView {
  id: string;
  title: string;
  purpose: string;
  summary: string;
  target_chars: number;
  must_include: string[];
  must_not_include: string[];
  delta: string;
  handoff_to_next: string;
  hook_refs: string[];
  status: string;
  binding: string; // bound | empty | unbound
}

export interface BeatSheetView {
  brief: string;
  beats: BeatView[];
}

export interface BeatIssueRow {
  code: string;
  node_id: string;
  message: string;
  severity: string;
}

export interface ChecksView {
  must_include: { missing: string[]; ok: boolean };
  must_not_include: { hits: string[]; ok: boolean; risk: string };
  chars: { target: number; actual: number; tolerance: number; ok: boolean };
  slop: { score: number; grade: string };
  hooks: Array<{ id: string; keywords: Array<{ kw: string; found: boolean }> }>;
}

export interface CandidateView {
  name: string;
  node_id: string;
  bid: string;
  model: string;
  chars: number;
  target_chars: number;
  created: string;
  checks: ChecksView;
  text: string;
}

export interface LayerRowView {
  name: string;
  cap: number;
  used: number;
  shrunk_tier: number | null;
  trimmed: string[];
}

export interface ContextView {
  manifest: {
    budget: number;
    used: number;
    overflow: boolean;
    floor: number;
    layers: LayerRowView[];
    excluded_secrets: { count?: number; holders?: string[] };
    layer_status: Record<string, string>;
  };
  layers: Record<string, string>;
}

// ── 纯函数（vitest 锁；与后端口径逐条对齐） ─────────────────────────────

export type BeatChipState = 'done' | 'drafting' | 'todo' | 'dropped';

/** 节拍芯片状态映射（04 §4.3：已写绿字 / 起草中蓝边 / 待写灰；dropped 弃用）。 */
export function beatChip(beat: Pick<BeatView, 'status' | 'binding'>): {
  state: BeatChipState;
  label: string;
} {
  if (beat.status === 'dropped') return { state: 'dropped', label: '弃用' };
  if (beat.status === 'done') return { state: 'done', label: '已写' };
  // 锚后有正文（binding=bound）= 这一拍写出了——04 §4.3「已写（绿字）」的可信判据
  // 是「拍下有正文」，不是节拍表里的 status（采纳候选稿不重写节拍表；§八 #11 口径）。
  if (beat.binding === 'bound') return { state: 'done', label: '已写' };
  if (beat.status === 'drafting') return { state: 'drafting', label: '起草中' };
  return { state: 'todo', label: '待写' };
}

/** 字数口径镜像（core/tree/count.py::count_chars cjk）：剥 HTML 注释后数非空白字符。 */
export function countCharsStrip(text: string): number {
  let total = 0;
  let inside = false;
  for (const rawLine of String(text ?? '').split('\n')) {
    let line = rawLine;
    if (inside) {
      const end = line.indexOf('-->');
      if (end < 0) continue;
      inside = false;
      line = line.slice(end + 3);
    }
    for (;;) {
      const start = line.indexOf('<!--');
      if (start < 0) break;
      const end = line.indexOf('-->', start + 4);
      if (end < 0) {
        inside = true;
        line = line.slice(0, start);
        break;
      }
      line = line.slice(0, start) + line.slice(end + 3);
    }
    for (const ch of line) {
      if (!/\s/.test(ch)) total += 1;
    }
  }
  return total;
}

/** 场景正文字数（围栏行与闭围栏行不算；锚是注释，剥注释后自然消失）。 */
export function sceneBodyChars(text: string, scene: { start_line: number; end_line: number }): number {
  const lines = String(text ?? '').split('\n');
  const body = lines.slice(scene.start_line, Math.max(scene.start_line, scene.end_line - 1));
  return countCharsStrip(body.join('\n'));
}

/** 预算条分子 = 各层字数之和（硬性口径：不用 manifest.used，前端自行求和）。 */
export function sumLayerChars(rows: ReadonlyArray<LayerRowView>): number {
  return rows.reduce((acc, r) => acc + (Number(r.used) || 0), 0);
}

export function budgetPct(used: number, budget: number): number {
  if (!(budget > 0)) return 100;
  return Math.max(0, Math.min(100, Math.round((used / budget) * 100)));
}

const LAYER_NAMES: Record<string, string> = {
  style: '风格',
  world_rules: '世界规则',
  pov_card: '视角卡',
  facts: '事实',
  hooks: '伏笔',
  cast: '在场卡',
  places: '地点卡',
  recalled: '语义召回',
  recent: '本章尾部',
};

const LAYER_ELASTIC: Record<string, string> = { recent: '弹性 ①', places: '弹性 ②', cast: '弹性 ③' };
const LAYER_NEVER_DROP = new Set(['pov_card', 'hooks']);

export function layerName(key: string): string {
  return LAYER_NAMES[key] || key;
}

/** 一句说明（04 §4.4 ③：如「在场卡 · 弹性 ③ · 收缩至 500 字」）。 */
export function layerNote(
  key: string,
  row: Pick<LayerRowView, 'cap' | 'used' | 'shrunk_tier' | 'trimmed'>,
  status?: string,
): string {
  const parts: string[] = [];
  if (LAYER_ELASTIC[key]) parts.push(LAYER_ELASTIC[key]);
  else if (LAYER_NEVER_DROP.has(key)) parts.push('永不丢弃');
  else parts.push('固定');
  if (status === 'absent') return `${layerName(key)} · ${parts.join('')} · 缺席`;
  if (row.shrunk_tier !== null && row.shrunk_tier !== undefined) {
    parts.push(`收缩至 ${Number(row.cap)} 字`);
  }
  if (row.trimmed && row.trimmed.length) parts.push(`另有 ${row.trimmed.length} 条未展开`);
  return `${layerName(key)} · ${parts.join(' · ')}`;
}

export interface ContractReport {
  passed: number;
  total: number;
  ok: boolean;
  fails: string[];
  leaks: string[];
}

/** 契约检查徽章口径（01 §4.3 后检：must_include / must_not / 字数 / 伏笔关键词）。 */
export function contractReport(checks: ChecksView): ContractReport {
  const fails: string[] = [];
  let total = 0;
  let passed = 0;
  const inc = (ok: boolean, failText: string): void => {
    total += 1;
    if (ok) passed += 1;
    else fails.push(failText);
  };
  inc(checks.must_include.ok, `缺「${checks.must_include.missing.join('」「')}」`);
  inc(checks.must_not_include.ok, '出现禁写词');
  inc(
    checks.chars.ok,
    `字数 ${checks.chars.actual} 超出目标 ${checks.chars.target} ±${Math.round(checks.chars.tolerance * 100)}%`,
  );
  for (const row of checks.hooks || []) {
    const kws = row.keywords || [];
    if (!kws.length) continue; // 伏笔没有可查关键词 → 不计项
    const missing = kws.filter((k) => !k.found).map((k) => k.kw);
    inc(!missing.length, `伏笔 ${row.id} 关键词未出现「${missing.join('」「')}」`);
  }
  return { passed, total, ok: passed === total, fails, leaks: [...(checks.must_not_include.hits || [])] };
}

/** 文风徽章（score_slop 档位；展示口径：分级 · 分数）。 */
export function slopBadge(checks: ChecksView): string {
  const g = checks.slop && checks.slop.grade ? checks.slop.grade : '—';
  const s = Number(checks.slop && checks.slop.score) || 0;
  return `文风 ${g} 级 · ${s} 分`;
}

/** 候选正文两行摘要（卡内两行，超长截断）。 */
export function candidateSummary(text: string, maxLines = 2, maxChars = 120): string {
  const lines = String(text ?? '')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  const picked = lines.slice(0, maxLines).join(' ');
  const s = picked.length > maxChars ? `${picked.slice(0, maxChars)}…` : picked;
  return s || '（空）';
}

/** 插入位（0 基行号）：节拍锚行之后一行。start_line 是 1 基的「锚后第一行」。 */
export function insertLineAfterAnchor(
  beats: Record<string, BeatSpan>,
  bid: string,
): number | null {
  const span = beats[bid];
  if (!span || !Number.isFinite(span.start_line) || span.start_line < 1) return null;
  return span.start_line - 1;
}

/** 正文里找 `<!-- ms:beat <bid> -->` 锚行（0 基行号；找不到 null）。 */
export function findAnchorLine(docText: string, bid: string): number | null {
  const needle = `<!-- ms:beat ${bid} -->`;
  const lines = String(docText ?? '').split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].trim() === needle) return i;
  }
  return null;
}

/** 候选稿 → apply hunk（kind: insert，0 基半开 [L, L) + 新行；契约 §3.29）。 */
export function buildInsertHunk(
  text: string,
  line0: number,
): { old_start: number; old_end: number; new_lines: string[] } {
  const norm = String(text ?? '').replace(/\r\n/g, '\n').trim();
  return { old_start: line0, old_end: line0, new_lines: norm ? norm.split('\n') : [''] };
}

/** 左栏对照文本：插入点之前的末尾几行（上一段结尾）。 */
export function contextTail(text: string, line0: number, maxLines = 8): string {
  const lines = String(text ?? '').split('\n');
  const slice = lines.slice(Math.max(0, line0 - maxLines), Math.max(0, line0));
  const body = slice.join('\n').trim();
  return body || '（此处还没有正文）';
}

/** 围栏属性解析（镜像 core/tree/scene_parse.py::_parse_fence 的单引号规则）。 */
export function parseFenceLine(line: string): { sid: string; attrs: Record<string, string> } {
  const s = String(line ?? '').trim();
  const open = '<!-- ms:scene ';
  const close = '-->';
  if (!s.startsWith(open) || !s.endsWith(close)) return { sid: '', attrs: {} };
  const inner = s.slice(open.length, -close.length).trim();
  const tokens: string[] = [];
  let buf = '';
  let inQuotes = false;
  for (const ch of inner) {
    if (ch === '"') {
      inQuotes = !inQuotes;
      continue;
    }
    if (/\s/.test(ch) && !inQuotes) {
      if (buf) tokens.push(buf);
      buf = '';
      continue;
    }
    buf += ch;
  }
  if (buf) tokens.push(buf);
  if (!tokens.length) return { sid: '', attrs: {} };
  const attrs: Record<string, string> = {};
  for (const token of tokens.slice(1)) {
    const i = token.indexOf('=');
    if (i <= 0) continue;
    attrs[token.slice(0, i)] = token.slice(i + 1);
  }
  return { sid: tokens[0], attrs };
}

/** 围栏行序列化（值含空格加双引号；与 parseFenceLine 往返一致）。 */
export function serializeFenceLine(sid: string, attrs: Record<string, string>): string {
  const parts = [`<!-- ms:scene ${sid}`];
  for (const [k, v] of Object.entries(attrs)) {
    if (!k) continue;
    parts.push(/\s/.test(v) ? `${k}="${v}"` : `${k}=${v}`);
  }
  return `${parts.join(' ')} -->`;
}

/** 「看完整提示词」文本：镜像 expand_service._context_section（空层跳过）。 */
export function contextPreviewText(layers: Record<string, string>): string {
  const parts = Object.entries(layers || {})
    .filter(([, text]) => String(text || '').trim())
    .map(([key, text]) => `### ${key}\n${String(text).trim()}`);
  return parts.join('\n\n') || '（本章尚无已写正文与设定）';
}

/** 幽灵段落标题行：「b04 匕首 · 待写 · 目标 380 字」。 */
export function ghostTitle(beat: BeatView): string {
  const st = beatChip(beat);
  return `${beat.id} ${beat.title} · ${st.label} · 目标 ${beat.target_chars} 字`;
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
    const label = scene.attrs.title || scene.sid;
    const tab = el('button', {
      className: 'bk-scene-tab',
      role: 'tab',
      type: 'button',
      'data-sid': scene.sid,
      title: `场景 ${scene.sid} · 第 ${scene.start_line}–${scene.end_line} 行`,
    });
    tab.setAttribute('aria-selected', scene.sid === currentSid ? 'true' : 'false');
    tab.tabIndex = scene.sid === currentSid ? 0 : -1;
    tab.appendChild(document.createTextNode(`${scene.sid} ${label}`));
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
}

/**
 * 节拍步进条（flex-wrap 换行不滚动；空表时「AI 起节拍」是主按钮——文案写明
 * 1 次 AI 调用；有表时的再次起节拍收为次按钮，结果进候选区不覆盖现有表）。
 */
export function paintBeatBar(
  host: HTMLElement,
  st: BeatBarState,
  actions: Pick<BeatFlowActions, 'onGenerateBeats' | 'onBeatJump'>,
): void {
  host.innerHTML = '';
  host.hidden = false; // 节拍条常驻（空表时给「AI 起节拍」主按钮）；宿主初始 hidden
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
    if (st.busyBeats) host.appendChild(el('span', { className: 'bk-beats-busy' }, '起节拍中…'));
    return;
  }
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
    b.appendChild(document.createTextNode(`${beat.id} ${beat.title}`));
    b.appendChild(el('span', { className: 'bk-beat-st' }, ` · ${chip.label}`));
    b.addEventListener('click', () => actions.onBeatJump(beat.id));
    chips.appendChild(b);
  }
  host.appendChild(chips);
  const again = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, 'AI 重起节拍');
  again.disabled = st.locked || st.busyBeats || st.busyExpand;
  again.title = '将发起 1 次 AI 调用；结果进候选区，不覆盖现有表';
  again.addEventListener('click', () => actions.onGenerateBeats());
  host.appendChild(again);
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
  expandBid: string; // 正在扩写的拍（进行态）；空串 = 无
  busyExpand: boolean;
  locked: boolean;
  hasScenes: boolean;
}

/**
 * 节拍工作区（幽灵段落 / 进行态 / 候选卡的落点；呈现位置见文件头偏离说明）。
 * 硬性点：同章单扩写 job 期间其余「扩写」置灰（busyExpand）。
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
  const expandBeat = st.busyExpand && st.expandBid ? all.find((b) => b.id === st.expandBid) : null;
  const ghosts = st.sceneBeats.filter((b) => b.id !== st.expandBid && (b.binding !== 'bound' || beatsWithCards.has(b.id)));
  if (!ghosts.length && !st.candidates.length && !expandBeat) {
    host.hidden = true;
    return;
  }
  if (expandBeat) {
    host.appendChild(busyCard(expandBeat, actions));
    // 重写（rewrite）已写拍时，该拍可能已有别的未裁决候选——照常并列呈现
    for (const cand of st.candidates.filter((c) => c.bid === expandBeat.id)) {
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
  // 无锚拍的候选卡也要能裁决（候选按 bid 聚在 ghost 下；无 ghost 时独立呈现）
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
  beat: BeatView,
  actions: Pick<BeatFlowActions, 'onCancelExpand'>,
): HTMLElement {
  const box = el('div', { className: 'bk-ghost bk-ghost-busy', 'data-bid': beat.id });
  box.appendChild(el('strong', { className: 'bk-ghost-t' }, `${beat.id} ${beat.title} · 扩写中…`));
  const foot = el('div', { className: 'bk-ghost-foot' });
  const cancel = el(
    'button',
    { className: 'btn btn-sm', type: 'button' },
    '取消（已发起的调用仍会计费）',
  );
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
  head.appendChild(
    el('strong', {}, `${cand.bid} 候选稿 · ${Number(cand.chars).toLocaleString('zh-CN')} 字`),
  );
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

// ── 右栏「场景与上下文」页签（04 §4.4 首行：场景卡/预算条/分层清单/已隔离/按钮） ──

export interface ScenePanelState {
  scenes: SceneSpanView[];
  currentSid: string;
  ctx: ContextView | null;
  ctxState: 'loading' | 'ok' | 'err';
  ctxError: string;
}

/** 页签体整体重绘（book_desk 在 renderBookPanel 之后以本函数替换 scene 页签内容）。 */
export function renderScenePanelBody(
  body: HTMLElement,
  st: ScenePanelState,
  actions: Pick<BeatFlowActions, 'onEditScene' | 'onRefreshContext' | 'onShowFullPrompt'>,
): void {
  body.innerHTML = '';
  body.setAttribute('aria-label', '场景与上下文');
  const scene = st.scenes.find((s) => s.sid === st.currentSid) || null;

  // ① 场景卡：视角 / 在场 / 地点 / 时间（取自围栏属性）
  const card = el('div', { className: 'bk-card bk-scene-card' });
  card.appendChild(el('h3', {}, scene ? `场景 ${scene.sid}${scene.attrs.title ? ` · ${scene.attrs.title}` : ''}` : '场景'));
  if (!scene) {
    card.appendChild(
      el(
        'p',
        { className: 'bk-panel-note' },
        '本章还没有场景围栏（<!-- ms:scene s01 … -->）。围栏给出视角与在场，是上下文装配与 POV 防火墙的判据。',
      ),
    );
  } else {
    const kv = el('dl', { className: 'bk-kv' });
    const rows: Array<[string, string]> = [
      ['视角', scene.attrs.pov || '—'],
      ['在场', scene.attrs.present || '—'],
      ['地点', scene.attrs.place || '—'],
      ['时间', scene.attrs.time || '—'],
    ];
    for (const [k, v] of rows) {
      kv.appendChild(el('dt', {}, k));
      kv.appendChild(el('dd', {}, v));
    }
    card.appendChild(kv);
    const edit = el('button', { className: 'btn btn-sm', type: 'button' }, '编辑');
    edit.title = '改的是正文里的场景围栏行，改完照常自动保存';
    edit.addEventListener('click', () => actions.onEditScene(scene));
    card.appendChild(edit);
  }
  body.appendChild(card);

  // ②–④ 上下文预览（GET /api/book/context；失败不影响写作）
  const prev = el('div', { className: 'bk-card' });
  prev.appendChild(el('h3', {}, '将发给模型的上下文'));
  if (st.ctxState === 'loading') {
    for (const s of ['w45', 'w70', 'w90', 'w45']) {
      prev.appendChild(el('div', { className: `skel-line ${s}`, 'aria-hidden': 'true' }));
    }
    body.appendChild(prev);
    return;
  }
  if (st.ctxState === 'err') {
    const row = el('p', { className: 'bk-panel-note' }, `预览失败：${st.ctxError || '未知错误'}（不影响写作）`);
    const retry = el('button', { className: 'btn btn-sm', type: 'button' }, '重试');
    retry.addEventListener('click', () => actions.onRefreshContext());
    row.appendChild(retry);
    prev.appendChild(row);
    body.appendChild(prev);
    return;
  }
  const ctx = st.ctx;
  if (!ctx) {
    prev.appendChild(el('p', { className: 'bk-panel-note' }, '还没有预览数据。'));
    body.appendChild(prev);
    return;
  }
  const rows = ctx.manifest.layers || [];
  const used = sumLayerChars(rows); // 预算条数字 = 各层字数之和（硬性口径）
  const budget = Number(ctx.manifest.budget) || 0;
  const pct = budgetPct(used, budget);
  const barwrap = el('div', { className: 'bk-budget' });
  const bar = el('div', {
    className: 'bar',
    role: 'img',
    'aria-label': `上下文已用 ${used.toLocaleString('zh-CN')} 字，预算 ${budget.toLocaleString('zh-CN')} 字`,
  });
  bar.appendChild(el('span', { style: `width:${pct}%` }));
  barwrap.appendChild(bar);
  barwrap.appendChild(
    el('span', { className: 'bk-budget-n num' }, `${used.toLocaleString('zh-CN')} / ${budget.toLocaleString('zh-CN')} 字`),
  );
  if (ctx.manifest.overflow) {
    barwrap.appendChild(el('span', { className: 'badge badge-warn' }, '超预算：弹性层已压到最低'));
  }
  prev.appendChild(barwrap);
  const list = el('ul', { className: 'bk-layer-list' });
  for (const row of rows) {
    const li = el('li', { className: 'bk-layer-row' });
    li.appendChild(el('span', { className: 'bk-layer-name' }, layerName(row.name)));
    li.appendChild(el('span', { className: 'bk-layer-used num' }, `${Number(row.used).toLocaleString('zh-CN')} 字`));
    li.appendChild(el('span', { className: 'bk-layer-note' }, layerNote(row.name, row, ctx.manifest.layer_status[row.name])));
    list.appendChild(li);
  }
  prev.appendChild(list);
  const excluded = ctx.manifest.excluded_secrets || {};
  const exclCount = Number(excluded.count) || 0;
  if (exclCount > 0) {
    const holders = Array.isArray(excluded.holders) ? excluded.holders.filter(Boolean) : [];
    prev.appendChild(
      el(
        'p',
        { className: 'bk-panel-note' },
        `因视角被隔离：${exclCount} 条${holders.length ? `（${holders.join('、')}知道，但这一场的视角不知道）` : ''}`,
      ),
    );
  }
  const foot = el('div', { className: 'bk-panel-actions' });
  const refresh = el('button', { className: 'btn btn-sm', type: 'button' }, '刷新预览');
  refresh.addEventListener('click', () => actions.onRefreshContext());
  const full = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '看完整提示词');
  full.addEventListener('click', () => actions.onShowFullPrompt());
  foot.appendChild(refresh);
  foot.appendChild(full);
  prev.appendChild(foot);
  body.appendChild(prev);
}

// ── 对话框（渲染进 book_desk 的 hosts.dialog；焦点默认落在安全项） ──────

function dlgBackdrop(dialogHost: HTMLElement, title: string, wide: boolean): HTMLDivElement {
  const backdrop = el('div', { className: 'bk-dlg-backdrop' });
  const dlg = el('div', {
    className: `bk-dlg${wide ? ' bk-dlg-wide' : ''}`,
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': 'bk-dlg-title',
  });
  dlg.appendChild(el('h2', { id: 'bk-dlg-title' }, title));
  backdrop.appendChild(dlg);
  dialogHost.innerHTML = '';
  dialogHost.appendChild(backdrop);
  const prevFocus = document.activeElement as HTMLElement | null;
  const close = (): void => {
    backdrop.remove();
    if (prevFocus && document.contains(prevFocus)) prevFocus.focus();
  };
  backdrop.addEventListener('keydown', (ev) => {
    const kev = ev as KeyboardEvent;
    if (kev.key === 'Escape') {
      kev.preventDefault();
      close();
    } else if (kev.key === 'Tab') {
      const f = Array.from(
        dlg.querySelectorAll('button,input,select,textarea,[href]'),
      ).filter((x) => !(x as HTMLButtonElement).disabled && (x as HTMLElement).offsetParent !== null) as HTMLElement[];
      if (!f.length) return;
      const i = f.indexOf(document.activeElement as HTMLElement);
      if (kev.shiftKey && i <= 0) {
        kev.preventDefault();
        f[f.length - 1].focus();
      } else if (!kev.shiftKey && (i < 0 || i === f.length - 1)) {
        kev.preventDefault();
        f[0].focus();
      }
    }
  });
  dlg.dataset.close = '1';
  (dlg as unknown as { __close: () => void }).__close = close;
  return dlg;
}

function dlgClose(dlg: HTMLDivElement): void {
  (dlg as unknown as { __close?: () => void }).__close?.();
}

/** 对照采纳宽对话框：左「现在（上一段结尾）」右「采纳后新增一段」(<ins>)。 */
export function openAdoptDialog(
  dialogHost: HTMLElement,
  payload: {
    bid: string;
    leftText: string;
    candText: string;
    report: ContractReport;
    checks: ChecksView;
    onConfirm: () => void;
  },
): void {
  const dlg = dlgBackdrop(dialogHost, `对照采纳 · ${payload.bid}`, true);
  const cols = el('div', { className: 'bk-adopt-cols' });
  const left = el('div', { className: 'bk-adopt-col' });
  left.appendChild(el('h3', {}, '现在（上一段结尾）'));
  const pre1 = el('pre', { className: 'bk-adopt-pre' }, payload.leftText);
  left.appendChild(pre1);
  const right = el('div', { className: 'bk-adopt-col' });
  right.appendChild(el('h3', {}, '采纳后新增一段'));
  const pre2 = el('pre', { className: 'bk-adopt-pre' });
  const ins = el('ins', {}, payload.candText);
  pre2.appendChild(ins);
  right.appendChild(pre2);
  cols.appendChild(left);
  cols.appendChild(right);
  dlg.appendChild(cols);
  const line = el('p', { className: 'bk-adopt-checks' });
  line.appendChild(
    document.createTextNode(
      payload.report.ok
        ? `契约检查 ${payload.report.passed}/${payload.report.total} 通过 · ${slopBadge(payload.checks)}`
        : `契约检查 ${payload.report.passed}/${payload.report.total}：${payload.report.fails.join('；')}`,
    ),
  );
  dlg.appendChild(line);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '再想想');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '采纳这一段');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    dlgClose(dlg);
    payload.onConfirm();
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus(); // 默认焦点 = 安全项（04 §4.5 共同规则）
}

/** 「看完整提示词」只读弹层：原样显示将发送的上下文文本。 */
export function openFullPromptDialog(dialogHost: HTMLElement, text: string): void {
  const dlg = dlgBackdrop(dialogHost, '看完整提示词', true);
  dlg.appendChild(
    el('p', { className: 'bk-prompt-note' }, '下面是把这一场的设定与已写正文原样发给模型的内容（扩写请求的第 ① 节；每次扩写照此发送）。'),
  );
  const pre = el('pre', { className: 'bk-prompt-pre' }, text);
  dlg.appendChild(pre);
  const foot = el('div', { className: 'bk-dlg-foot' });
  const close = el('button', { className: 'btn', type: 'button' }, '关闭');
  close.addEventListener('click', () => dlgClose(dlg));
  foot.appendChild(close);
  dlg.appendChild(foot);
  close.focus();
}

/** 场景卡「编辑」：改的是围栏行；attrs 之外的键原样保留。 */
export function openSceneEditDialog(
  dialogHost: HTMLElement,
  payload: {
    scene: SceneSpanView;
    onConfirm: (sid: string, attrs: Record<string, string>) => void;
  },
): void {
  const dlg = dlgBackdrop(dialogHost, `编辑场景 ${payload.scene.sid}`, false);
  const fields: Array<{ key: string; label: string; hint: string }> = [
    { key: 'pov', label: '视角', hint: '实体 id（如 lin_wan）；也是 POV 防火墙的判据' },
    { key: 'present', label: '在场', hint: '空格分隔的实体 id 列表' },
    { key: 'place', label: '地点', hint: '地点实体 id' },
    { key: 'time', label: '时间', hint: '故事内时间标记（自由文本）' },
  ];
  for (const f of fields) {
    const wrap = el('div', { className: 'bk-field' });
    const input = el('input', { className: 'input', id: `bk-scene-${f.key}`, type: 'text' });
    input.value = payload.scene.attrs[f.key] || '';
    wrap.appendChild(el('label', { for: `bk-scene-${f.key}` }, f.label));
    wrap.appendChild(input);
    wrap.appendChild(el('p', { className: 'hint' }, f.hint));
    dlg.appendChild(wrap);
  }
  dlg.appendChild(el('p', { className: 'hint' }, '改动写回场景围栏行（正文里的 <!-- ms:scene … -->），随后照常自动保存。'));
  const foot = el('div', { className: 'bk-dlg-foot' });
  const cancel = el('button', { className: 'btn', type: 'button' }, '取消');
  const ok = el('button', { className: 'btn btn-primary', type: 'button' }, '保存改动');
  cancel.addEventListener('click', () => dlgClose(dlg));
  ok.addEventListener('click', () => {
    const attrs: Record<string, string> = { ...payload.scene.attrs };
    for (const f of fields) {
      const input = qs<HTMLInputElement>(`#bk-scene-${f.key}`, dlg);
      const v = (input && input.value ? input.value : '').trim();
      if (v) attrs[f.key] = v;
      else delete attrs[f.key];
    }
    dlgClose(dlg);
    payload.onConfirm(payload.scene.sid, attrs);
  });
  foot.appendChild(cancel);
  foot.appendChild(ok);
  dlg.appendChild(foot);
  cancel.focus();
}

export { dlgClose };
