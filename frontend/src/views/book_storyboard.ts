/**
 * Tier C F3：衍生页签 · 分镜表 / 关键帧审片 / 动态分镜（Doc 04 §4.4 衍生行、§4.5 #7、
 * §4.6 C；行为契约 = TierC-03 §一/§二；后端 = C5 + F3 后端数据面已落地面：
 * GET /api/book/derive(+file) 与 POST storyboard/{build,save,render,approve,animatic}）。
 *
 * 硬性点（03 §2.1/§2.2/§2.4）：
 *  - 关键帧生成是计费动作：先 `dry_run` 出计划（零费用），确认对话框逐字「还没有发
 *    任何请求，确认后才会出图」，主按钮「确认，生成 N 次」；缺参考图的镜「先不出」。
 *  - 重抽是显式动作、**每次 +1 计数**（`media.calls` 先计数后调用），绝无自动重试；
 *    界面呈现「已用 U / M 次调用」。
 *  - 动态分镜前置 = 「至少一镜确认」（`approved ≥ 1`）才可用。
 *
 * 纯函数正典在本文件（frontend/tests/book_derive.test.ts 锁行为）；DOM 渲染函数由
 * book_derive.ts 调（vitest 为 node 环境、无 jsdom，DOM 行为不入单测）。
 */

import { el as elBase } from '../core/dom';

/** dom.el 窄包装（语义同 core/dom.el / book_panels.el；本块不静态依赖 book_desk）。 */
function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（derive_actions._board_view / keyframe_service 计划） ──

export interface ShotMediaView {
  status?: string;
  version?: number;
  calls?: number;
  preview?: boolean;
  asset?: boolean;
  asset_path?: string;
  keyframe_path?: string;
}

export interface ShotCastView {
  id: string;
  expression?: string;
  position?: string;
  body_facing?: string;
  head_facing?: string;
}

export interface ShotDialogueView {
  speaker?: string;
  text?: string;
  mode?: string;
}

export interface ShotView {
  id: string;
  scene?: string;
  source_span?: { start?: number; end?: number };
  adaptation_added?: boolean;
  purpose?: string;
  shot_size?: string;
  angle?: string;
  camera_move?: string;
  start?: string;
  action?: string;
  end?: string;
  cast?: ShotCastView[];
  dialogue?: ShotDialogueView[];
  sfx?: string[];
  music_cue?: string;
  duration_s?: number;
  ref?: { kind?: string; entity?: string };
  keyframe_prompt?: string;
  lettering?: string;
  media?: ShotMediaView;
}

export interface BoardView {
  schema_version?: number;
  source_sha256?: string;
  project?: { aspect_ratio?: string; style_lock?: string; era_anchor?: string; prompt_language?: string };
  characters?: Array<{ id?: string; names?: string[]; lock_words?: string[] }>;
  locations?: Array<{ id?: string; name?: string; views?: string[]; anchors?: string[] }>;
  shots?: ShotView[];
}

export interface KeyframesCountView {
  empty?: number;
  pending_review?: number;
  approved?: number;
  skipped?: number;
  failed?: number;
}

export interface KeyframePlanView {
  dry_run?: boolean;
  slug?: string;
  node_id?: string;
  shots: number;
  calls: number;
  refs?: Array<{ shot_id: string; shot_size?: string; ref_kind?: string; ref_source?: string; asset_present?: boolean }>;
  missing_assets?: Array<{ shot_id: string; ref_kind?: string; reason?: string }>;
}

export interface AnimaticPlanView {
  dry_run?: boolean;
  slug?: string;
  node_id?: string;
  shots: Array<{ shot_id: string; duration_s?: number; has_line?: boolean; voice_cached?: boolean }>;
  calls: number;
  est_seconds: number;
  missing_frames?: Array<{ shot_id: string; reason?: string }>;
  unconfirmed?: Array<{ shot_id: string; status?: string }>;
  with_voice?: boolean;
}

// ── 常量（03 §2.2） ──────────────────────────────────────

export const MAX_CALLS_DEFAULT = 12;
export const MAX_CALLS_HARD = 40;

export const SHOT_SIZE_LABELS: Record<string, string> = {
  EWS: '大远景',
  WS: '远景',
  FS: '全景',
  MS: '中景',
  MCU: '中近景',
  CU: '近景',
  ECU: '特写',
};

export const KEYFRAME_STATES: Record<string, { label: string; tone: '' | 'ok' | 'warn' | 'err' }> = {
  empty: { label: '未生成', tone: '' },
  pending_review: { label: '待审', tone: 'warn' },
  approved: { label: '已确认', tone: 'ok' },
  skipped: { label: '已跳过', tone: '' },
  failed: { label: '生成失败', tone: 'err' },
};

export const REF_KIND_LABELS: Record<string, string> = {
  face: '面部板',
  sheet: '全身板',
  prev_frame: '上一镜已确认首帧',
  location_view: '场景视角图',
  master_plate: '场景母图',
};

// ── 纯函数（vitest 正典） ────────────────────────────────

export function shotSizeLabel(size?: string): string {
  const key = String(size || '').trim();
  return SHOT_SIZE_LABELS[key] || key || '未标景别';
}

export function keyframeStatusLabel(status?: string): string {
  return (KEYFRAME_STATES[String(status || 'empty')] || KEYFRAME_STATES.empty).label;
}

export function keyframeStatusTone(status?: string): '' | 'ok' | 'warn' | 'err' {
  return (KEYFRAME_STATES[String(status || 'empty')] || KEYFRAME_STATES.empty).tone;
}

export function shotRefLabel(shot: ShotView): string {
  const kind = String((shot.ref || {}).kind || '');
  const label = REF_KIND_LABELS[kind] || kind || '未定参考图';
  const entity = String((shot.ref || {}).entity || '');
  return entity ? `${label} · ${entity}` : label;
}

/** 已用调用次数 = 逐镜 `media.calls` 求和（03 §2.2：先计数后调用）。 */
export function usedCalls(board: BoardView | null | undefined): number {
  if (!board || !Array.isArray(board.shots)) return 0;
  return board.shots.reduce((n, s) => n + (Number((s.media || {}).calls) || 0), 0);
}

export function callsCounterText(used: number, max: number): string {
  return `已用 ${used} / ${max} 次调用`;
}

/** 重抽后该镜计数的呈现值 = 现有 calls + 1（03 §2.2：重抽每次 +1 计数，无自动重试）。 */
export function nextCalls(media?: ShotMediaView | null): number {
  return (Number((media || {}).calls) || 0) + 1;
}

export function approvedCount(board: BoardView | null | undefined): number {
  if (!board || !Array.isArray(board.shots)) return 0;
  return board.shots.filter((s) => String((s.media || {}).status || '') === 'approved').length;
}

/** 动态分镜前置：至少一镜确认（04 §4.6 C / 03 §2.4）。 */
export function animaticReady(board: BoardView | null | undefined): boolean {
  return approvedCount(board) >= 1;
}

export function planHeadline(plan: KeyframePlanView): string {
  const shots = Number(plan.shots) || 0;
  const calls = Number(plan.calls) || 0;
  return `${shots} 镜待生成 · 将发起 ${calls} 次调用`;
}

/** 计划里缺参考图的镜头（03 §2.2「缺资产」行）——「先不出」。 */
export function missingAssetLines(plan: KeyframePlanView): string[] {
  const rows = plan.missing_assets || [];
  if (!rows.length) return [];
  return rows.map((m) => {
    const kind = REF_KIND_LABELS[String(m.ref_kind || '')] || String(m.ref_kind || '参考图');
    return `${m.shot_id}：缺 ${kind}（先不出）`;
  });
}

export function animaticHeadline(plan: AnimaticPlanView): string {
  const shots = plan.shots ? plan.shots.length : 0;
  const est = Number(plan.est_seconds) || 0;
  const un = (plan.unconfirmed || []).length;
  const miss = (plan.missing_frames || []).length;
  let text = `${shots} 镜已确认 · 约 ${est.toFixed(1)} 秒`;
  if (un) text += ` · ${un} 镜未确认（先不入）`;
  if (miss) text += ` · ${miss} 镜缺帧`;
  return text;
}

/** 分镜表手工编辑的可改字段模型（04 §4.6 C：镜号 / 景别 / 人物 / 画面描述 / 台词）。 */
export interface ShotEdit {
  size: string;
  cast: string;
  action: string;
  dialogue: string;
}

export function shotEditModel(shot: ShotView): ShotEdit {
  return {
    size: String(shot.shot_size || ''),
    cast: (shot.cast || []).map((c) => c.id).filter(Boolean).join('、'),
    action: String(shot.action || ''),
    dialogue: (shot.dialogue || []).map((d) => String(d.text || '')).filter(Boolean).join('\n'),
  };
}

/** 把界面编辑写回分镜表（纯函数；已保存前不动其余字段，keyframe_prompt 由服务端重编）。 */
export function applyShotEdits(board: BoardView, edits: Record<string, ShotEdit>): BoardView {
  const shots = (board.shots || []).map((shot) => {
    const e = edits[shot.id];
    if (!e) return shot;
    const ids = e.cast
      .split(/[、,，\/\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const oldCast = shot.cast || [];
    const cast = ids.map((id) => oldCast.find((c) => c.id === id) || { id });
    const lines = e.dialogue
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const oldDlg = shot.dialogue || [];
    const dialogue = lines.map((text, i) => ({
      speaker: String((oldDlg[i] || {}).speaker || ''),
      text,
      mode: String((oldDlg[i] || {}).mode || 'on'),
    }));
    return {
      ...shot,
      shot_size: e.size.trim() || shot.shot_size,
      cast,
      action: e.action.trim() || shot.action,
      dialogue,
    };
  });
  return { ...board, shots };
}

/** 关键帧字节流 URL（GET /api/book/derive/file）；`v` 取 calls 破缓存（同 id 不复用）。 */
export function shotFrameSrc(
  slug: string,
  nodeId: string,
  shot: ShotView,
  kind: 'preview' | 'asset',
): string {
  const q = new URLSearchParams({ slug, node: nodeId, shot: shot.id, kind });
  const v = Number((shot.media || {}).calls) || 0;
  if (v) q.set('v', String(v));
  return `/api/book/derive/file?${q.toString()}`;
}

// ── 渲染（DOM；由 book_derive.ts 调） ─────────────────────

export function shotsOf(board: BoardView | null | undefined): ShotView[] {
  return Array.isArray(board?.shots) ? (board?.shots as ShotView[]) : [];
}

function par(tag: 'h3' | 'p', text: string, cls?: string): HTMLElement {
  return el(tag, cls ? { className: cls } : {}, text);
}

/** 分镜表（可改可存）。act.onSave 收全表编辑。 */
export function renderStoryboardTable(
  container: HTMLElement,
  ctx: { board: BoardView; nodeId: string; slug: string },
  act: { onSave: (edits: Record<string, ShotEdit>) => void },
): void {
  const shots = shotsOf(ctx.board);
  if (!shots.length) {
    container.appendChild(par('p', '分镜表是空的。先「拆镜」，或换一章。', 'bk-der-note'));
    return;
  }
  const tbl = el('table', { className: 'bk-shot-tbl' });
  const head = el('thead');
  const hr = el('tr');
  for (const t of ['镜号', '景别', '人物', '画面描述', '台词']) hr.appendChild(el('th', {}, t));
  head.appendChild(hr);
  tbl.appendChild(head);
  const body = el('tbody');
  const collect: Array<{ id: string; read: () => ShotEdit }> = [];
  for (const shot of shots) {
    const model = shotEditModel(shot);
    const row = el('tr');
    row.appendChild(el('td', { className: 'bk-shot-c-id' }, shot.id));
    const sizeSel = el('select', { className: 'bk-shot-c-in', 'aria-label': `${shot.id} 景别` });
    for (const s of ['', 'EWS', 'WS', 'FS', 'MS', 'MCU', 'CU', 'ECU']) {
      sizeSel.appendChild(el('option', { value: s }, s ? `${s} · ${SHOT_SIZE_LABELS[s]}` : '（不填）'));
    }
    sizeSel.value = model.size;
    const c1 = el('td');
    c1.appendChild(sizeSel);
    row.appendChild(c1);
    const castIn = el('input', { className: 'bk-shot-c-in', type: 'text', value: model.cast, 'aria-label': `${shot.id} 人物` });
    const c2 = el('td');
    c2.appendChild(castIn);
    c2.appendChild(el('div', { className: 'bk-shot-ref' }, shotRefLabel(shot)));
    row.appendChild(c2);
    const actTa = el('textarea', { className: 'bk-shot-c-ta', 'aria-label': `${shot.id} 画面描述` });
    actTa.value = model.action;
    const c3 = el('td');
    c3.appendChild(actTa);
    row.appendChild(c3);
    const dlgTa = el('textarea', { className: 'bk-shot-c-ta', 'aria-label': `${shot.id} 台词` });
    dlgTa.value = model.dialogue;
    const c4 = el('td');
    c4.appendChild(dlgTa);
    row.appendChild(c4);
    collect.push({
      id: shot.id,
      read: () => ({
        size: sizeSel.value,
        cast: castIn.value,
        action: actTa.value,
        dialogue: dlgTa.value,
      }),
    });
    body.appendChild(row);
  }
  tbl.appendChild(body);
  container.appendChild(tbl);
  const foot = el('div', { className: 'bk-der-acts' });
  foot.style.marginTop = 'var(--space-sm)';
  const save = el('button', { className: 'btn btn-sm', type: 'button' }, '保存分镜表');
  save.addEventListener('click', () => {
    const edits: Record<string, ShotEdit> = {};
    for (const it of collect) edits[it.id] = it.read();
    act.onSave(edits);
  });
  foot.appendChild(save);
  foot.appendChild(par('p', '保存只改分镜表；已确认的关键帧不受影响。', 'bk-der-note'));
  container.appendChild(foot);
}

/** 关键帧审片：缩略图 + 确认 / 重抽 / 跳过 + 计数。 */
export function renderKeyframeReview(
  container: HTMLElement,
  ctx: { board: BoardView; slug: string; nodeId: string; used: number; max: number },
  act: { onApprove: (shotId: string, action: 'approve' | 'skip' | 'rescan') => void },
): void {
  const shots = shotsOf(ctx.board);
  const grid = el('div', { className: 'bk-frames' });
  for (const shot of shots) {
    const media = shot.media || {};
    const status = String(media.status || 'empty');
    const card = el('div', { className: 'bk-frame', 'data-s': status });
    const top = el('div', { className: 'bk-frame-top' });
    top.appendChild(el('span', { className: 'bk-frame-id' }, shot.id));
    const st = el('span', { className: 'bk-frame-st', 'data-s': status }, `${keyframeStatusLabel(status)} · ${shotSizeLabel(shot.shot_size)}`);
    top.appendChild(st);
    card.appendChild(top);
    const has = status === 'pending_review' || status === 'approved';
    if (has && (media.preview || media.asset)) {
      const kind = status === 'approved' && media.asset ? 'asset' : 'preview';
      const img = el('img', {
        className: 'bk-frame-img',
        src: shotFrameSrc(ctx.slug, ctx.nodeId, shot, kind),
        alt: `${shot.id} 关键帧`,
        loading: 'lazy',
      });
      card.appendChild(img);
    } else {
      card.appendChild(el('div', { className: 'bk-frame-img', 'data-empty': '1' }, has ? '预览已过期（24h）' : '还没有图'));
    }
    card.appendChild(el('div', { className: 'bk-frame-calls' }, `本镜已用 ${Number(media.calls) || 0} 次调用`));
    const acts = el('div', { className: 'bk-frame-acts' });
    const approve = el('button', { className: 'btn btn-sm', type: 'button' }, '确认');
    approve.disabled = status !== 'pending_review';
    if (status !== 'pending_review') approve.title = '只有「待审」的关键帧可确认';
    approve.addEventListener('click', () => act.onApprove(shot.id, 'approve'));
    const rescan = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '重抽');
    rescan.disabled = status === 'empty';
    rescan.title = '重抽是显式动作、每次 +1 计数（计费）；不做任何自动重试';
    rescan.addEventListener('click', () => act.onApprove(shot.id, 'rescan'));
    const skip = el('button', { className: 'btn btn-ghost btn-sm', type: 'button' }, '跳过');
    skip.disabled = status === 'empty' || status === 'skipped';
    skip.addEventListener('click', () => act.onApprove(shot.id, 'skip'));
    acts.appendChild(approve);
    acts.appendChild(rescan);
    acts.appendChild(skip);
    card.appendChild(acts);
    grid.appendChild(card);
  }
  container.appendChild(grid);
  container.appendChild(par('p', callsCounterText(ctx.used, ctx.max), 'bk-der-count'));
}
