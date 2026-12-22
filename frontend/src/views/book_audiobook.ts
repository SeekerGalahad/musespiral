/**
 * Tier C F3：衍生页签 · 多声线有声书工作台（Doc 04 §4.4 衍生行、§4.6 D；
 * 行为契约 = TierC-03 §四；后端 = C5 已落地面：GET /api/book/derive 的书级
 * `audiobook` 面（cast / script 逐行 / progress / output）与
 * POST audiobook/{speakers,script/save,cast,render}）。
 *
 * 硬性点（03 §4.2/§4.3）：
 *  - 台词归属三层：确定性层（零 LLM）+ LLM 层（**只送 unknown 与低置信行**，约占七成）
 *    + 人工指认（`speaker_source: human`，重跑永不被覆盖）——界面把 unknown 与低置信
 *    行标黄待指认，调用前显示待处理行数。
 *  - 音色表：角色 / 音色 / 语速 / 音高，音高范围 ±50Hz（`normalize_pitch` 只收
 *    `±NHz` 且 |N| ≤ 50）；音色白名单 = edge-tts 中文 14 个。
 *  - 进度走 `fiction.audiobook_progress` 事件（行级 done/total），完成后给出 M4B 路径。
 *  - 披露固定一行：语音来自 edge-tts（非官方接口）。
 *
 * 纯函数正典在本文件（frontend/tests/book_derive.test.ts 锁行为）；DOM 渲染函数由
 * book_derive.ts 调（vitest 为 node 环境、无 jsdom，DOM 行为不入单测）。
 */

import { el as elBase } from '../core/dom';

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | boolean | number | null | undefined> = {},
  children?: string | Node | Array<string | Node>,
): HTMLElementTagNameMap[K] {
  const kids: Array<Node | string> =
    children === undefined ? [] : Array.isArray(children) ? children : [children];
  return elBase(tag, attrs, kids);
}

// ── 服务端视图形状（derive_actions._audiobook_payload） ──

export interface CastRowView {
  id: string;
  voice: string;
  rate: string;
  pitch: string;
}

export interface ScriptRowView {
  node: string;
  line_id: string;
  kind: string;
  text: string;
  speaker: string;
  speaker_source: string;
  confidence: string;
}

export interface AudiobookView {
  cast: CastRowView[];
  cast_defaults?: Record<string, number> | null;
  script: ScriptRowView[];
  progress: { chapters_done?: number; total?: number };
  output: string;
}

// ── 常量（core/tts/voice.py VOICES：普通话 6 + 方言 2 + 粤语 3 + 台湾 3 = 14） ──

export const NARRATOR = 'narrator';
export const PITCH_MAX_HZ = 50;
export const RATE_MAX_PERCENT = 100;
export const DEFAULT_VOICE = 'zh-CN-YunxiNeural';

export const VOICE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = Object.freeze([
  { value: 'zh-CN-YunxiNeural', label: '云希 · 男声自然' },
  { value: 'zh-CN-YunjianNeural', label: '云健 · 男声解说' },
  { value: 'zh-CN-YunyangNeural', label: '云扬 · 男声新闻' },
  { value: 'zh-CN-YunxiaNeural', label: '云夏 · 男声少年' },
  { value: 'zh-CN-XiaoxiaoNeural', label: '晓晓 · 女声温柔' },
  { value: 'zh-CN-XiaoyiNeural', label: '晓伊 · 女声活泼' },
  { value: 'zh-CN-liaoning-XiaobeiNeural', label: '晓北 · 女声东北' },
  { value: 'zh-CN-shaanxi-XiaoniNeural', label: '晓妮 · 女声陕历' },
  { value: 'zh-HK-HiuMaanNeural', label: '曉曼 · 女声粤语' },
  { value: 'zh-HK-HiuGaaiNeural', label: '曦嘉 · 女声粤语' },
  { value: 'zh-HK-WanLungNeural', label: '雲龍 · 男声粤语' },
  { value: 'zh-TW-HsiaoChenNeural', label: '曉臻 · 女声台湾' },
  { value: 'zh-TW-HsiaoYuNeural', label: '曉雨 · 女声台湾' },
  { value: 'zh-TW-YunJheNeural', label: '雲哲 · 男声台湾' },
]);

export const SOURCE_LABELS: Record<string, string> = {
  explicit: '显式',
  inferred: '隐式',
  alternated: '轮替',
  narrator: '旁白',
  llm: '模型',
  human: '人工',
  unknown: '未定',
};

// ── 纯函数（vitest 正典） ────────────────────────────────

/** 音高形态校验（03 §4.3 / `normalize_pitch`：必须带符号、|N| ≤ 50Hz）。 */
export function pitchOk(pitch: string): boolean {
  const m = /^([+-])(\d{1,3})Hz$/.exec(String(pitch || '').trim());
  if (!m) return false;
  return Number(m[2]) <= PITCH_MAX_HZ;
}

/** 语速形态校验（`normalize_rate`：可省符号、|N| ≤ 100%）。 */
export function rateOk(rate: string): boolean {
  const m = /^([+-]?)(\d{1,3})%$/.exec(String(rate || '').trim());
  if (!m) return false;
  return Number(m[2]) <= RATE_MAX_PERCENT;
}

/** 待指认行：unknown 或低置信（03 §4.2 第④层；界面标黄）。 */
export function isPendingAttribution(row: ScriptRowView): boolean {
  return String(row.speaker_source || '') === 'unknown' || String(row.confidence || '') === 'low';
}

export function pendingLineCount(script: ScriptRowView[] | undefined): number {
  return (script || []).filter(isPendingAttribution).length;
}

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[String(source || '')] || String(source || '');
}

/** 语义核对过的音色标签（供下拉；未知值原样回显，绝不静默改）。 */
export function voiceLabel(voice: string): string {
  const hit = VOICE_OPTIONS.find((v) => v.value === voice);
  return hit ? hit.label : String(voice || '未设');
}

/** 可指认的说话人选项 = 音色表里的角色 + 脚本里已解析出的说话人 + 旁白。 */
export function speakerChoices(script: ScriptRowView[] | undefined, cast: CastRowView[] | undefined): string[] {
  const out = new Set<string>();
  for (const row of script || []) {
    const s = String(row.speaker || '').trim();
    if (s) out.add(s);
  }
  for (const c of cast || []) {
    if (c.id && c.id !== NARRATOR) out.add(c.id);
  }
  return [...out].sort();
}

/** 章节进度文案（03 §4.6 D「7 / 21 章」）。 */
export function progressText(progress: { chapters_done?: number; total?: number } | undefined): string {
  const done = Number(progress?.chapters_done) || 0;
  const total = Number(progress?.total) || 0;
  return `已合成 ${done} / ${total} 章`;
}

/** 行级进度文案（`fiction.audiobook_progress` 事件 payload：{done,total} 行为单位）。 */
export function lineProgressText(done: number, total: number): string {
  return `已合成 ${Number(done) || 0} / ${Number(total) || 0} 行`;
}

/** cast 行 → 保存用的映射（narrator 与角色同形；defaults 缺省由服务端补）。 */
export function castRowsToPayload(rows: CastRowView[]): Record<string, { voice: string; rate: string; pitch: string }> {
  const out: Record<string, { voice: string; rate: string; pitch: string }> = {};
  for (const row of rows) {
    if (!row.id) continue;
    out[row.id] = {
      voice: row.voice || DEFAULT_VOICE,
      rate: row.rate || '+0%',
      pitch: row.pitch || '+0Hz',
    };
  }
  return out;
}

// ── 渲染（DOM；由 book_derive.ts 调） ─────────────────────

function note(text: string): HTMLElement {
  return el('p', { className: 'bk-der-note' }, text);
}

/** 音色表（角色 / 音色 / 语速 / 音高）。act.onSave 收全表；cast 为空时自动补叙述者与脚本说话人默认行。 */
export function renderCastTable(
  container: HTMLElement,
  ctx: { cast: CastRowView[]; script?: ScriptRowView[] },
  act: { onSave: (cast: Record<string, { voice: string; rate: string; pitch: string }>) => void },
): void {
  const existing = (ctx.cast || []).filter((c) => c && c.id);
  const seen = new Set(existing.map((c) => c.id));
  const seeded: CastRowView[] = [...existing];
  if (!seen.has(NARRATOR)) {
    seeded.unshift({ id: NARRATOR, voice: DEFAULT_VOICE, rate: '+0%', pitch: '+0Hz' });
    seen.add(NARRATOR);
  }
  const speakers = speakerChoices(ctx.script, existing);
  let voiceIdx = 4; // 从晓晓/晓伊等常用角色声线起轮分配
  for (const sp of speakers) {
    if (!sp || seen.has(sp)) continue;
    const v = VOICE_OPTIONS[voiceIdx % VOICE_OPTIONS.length]?.value || DEFAULT_VOICE;
    voiceIdx += 1;
    seeded.push({ id: sp, voice: v, rate: '+0%', pitch: '+0Hz' });
    seen.add(sp);
  }
  const rows: Array<{ id: string; row: CastRowView }> = seeded.map((c) => ({ id: c.id, row: c }));
  const tbl = el('table', { className: 'bk-voice-tbl' });
  const head = el('thead');
  const hr = el('tr');
  for (const t of ['角色', '音色', '语速', '音高（±50Hz）']) hr.appendChild(el('th', {}, t));
  head.appendChild(hr);
  tbl.appendChild(head);
  const tbody = el('tbody');
  const reads: Array<() => CastRowView> = [];
  for (const { id, row } of rows) {
    const tr = el('tr');
    tr.appendChild(el('td', {}, id === NARRATOR ? '叙述者' : id));
    const voiceSel = el('select', { 'aria-label': `${id} 音色` });
    for (const v of VOICE_OPTIONS) voiceSel.appendChild(el('option', { value: v.value }, v.label));
    if (row.voice) voiceSel.value = row.voice;
    const c1 = el('td');
    c1.appendChild(voiceSel);
    const rateIn = el('input', { className: 'bk-voice-in', type: 'text', value: row.rate || '+0%', 'aria-label': `${id} 语速` });
    const pitchIn = el('input', { className: 'bk-voice-in', type: 'text', value: row.pitch || '+0Hz', 'aria-label': `${id} 音高` });
    const c2 = el('td');
    c2.appendChild(rateIn);
    const c3 = el('td');
    c3.appendChild(pitchIn);
    tr.appendChild(c1);
    tr.appendChild(c2);
    tr.appendChild(c3);
    reads.push(() => ({ id, voice: voiceSel.value, rate: rateIn.value.trim(), pitch: pitchIn.value.trim() }));
    tbody.appendChild(tr);
  }
  tbl.appendChild(tbody);
  container.appendChild(tbl);
  container.appendChild(
    note('音色白名单 = edge-tts 中文 14 个（普通话女 2 / 男 4 / 方言 2 / 粤语 3 / 台湾 3）；同一音色配 ±15Hz 可派生年轻角色。'),
  );
  const foot = el('div', { className: 'bk-der-acts' });
  foot.style.marginTop = 'var(--space-sm)';
  const save = el('button', { className: 'btn btn-sm', type: 'button' }, '保存音色表');
  save.addEventListener('click', () => {
    const gathered = reads.map((f) => f());
    const bad = gathered.filter((r) => r.id && (!rateOk(r.rate) || !pitchOk(r.pitch)));
    if (bad.length) {
      save.title = `语速须 ±0..100% 且音高须 ±0..50Hz（带符号）：${bad.map((b) => b.id).join('、')}`;
      return;
    }
    act.onSave(castRowsToPayload(gathered));
  });
  foot.appendChild(save);
  container.appendChild(foot);
}

/** 台词归属：黄底 = 待指认行；逐行选说话人后「保存指认」。 */
export function renderAttribution(
  container: HTMLElement,
  ctx: { script: ScriptRowView[]; cast: CastRowView[]; pending: number },
  act: { onAssign: (lines: Array<{ line_id: string; speaker: string }>) => void },
): void {
  const script = ctx.script || [];
  if (!script.length) {
    container.appendChild(note('还没有台词脚本。先「归属台词」，确定性层会先跑，未知行再送模型。'));
    return;
  }
  const choices = speakerChoices(script, ctx.cast);
  const tbl = el('table', { className: 'bk-attr-tbl' });
  const tbody = el('tbody');
  const reads: Array<{ line_id: string; read: () => string; orig: string }> = [];
  for (const row of script) {
    const pending = isPendingAttribution(row);
    const tr = el('tr', { className: 'bk-attr-row', 'data-p': pending ? '1' : '0' });
    const c0 = el('td', { className: 'bk-attr-txt' }, String(row.text || '').slice(0, 240));
    const c1 = el('td', { className: 'bk-attr-who' });
    const sel = el('select', { 'aria-label': `${row.line_id} 说话人` });
    sel.appendChild(el('option', { value: '' }, '（旁白）'));
    for (const name of choices) sel.appendChild(el('option', { value: name }, name));
    sel.value = String(row.speaker || '');
    c1.appendChild(sel);
    const c2 = el('td', { className: 'bk-attr-src' }, sourceLabel(row.speaker_source));
    tr.appendChild(c0);
    tr.appendChild(c1);
    tr.appendChild(c2);
    tbody.appendChild(tr);
    reads.push({ line_id: row.line_id, read: () => sel.value, orig: String(row.speaker || '') });
  }
  tbl.appendChild(tbody);
  container.appendChild(tbl);
  const foot = el('div', { className: 'bk-der-acts' });
  foot.style.marginTop = 'var(--space-sm)';
  const save = el('button', { className: 'btn btn-sm', type: 'button' }, '保存指认');
  save.disabled = !ctx.pending;
  if (!ctx.pending) save.title = '没有待指认的黄色行';
  save.addEventListener('click', () => {
    const lines = reads
      .filter((r) => r.read() !== r.orig)
      .map((r) => ({ line_id: r.line_id, speaker: r.read() || NARRATOR }));
    if (lines.length) act.onAssign(lines);
  });
  foot.appendChild(save);
  foot.appendChild(note(`待指认 ${ctx.pending} 行（黄底）；人工指认的行重跑时永不被覆盖。`));
  container.appendChild(foot);
}

/** 进度条 + 产物路径 + 披露。
 *  合成进行中：进度条由 `fiction.audiobook_progress` 事件（**行级** done/total）驱动；
 *  其余时刻：进度条取书级章进度（payload.progress，03 §4.6 D「7 / 21 章」）。 */
export function renderProgress(
  container: HTMLElement,
  ctx: {
    progress: { chapters_done?: number; total?: number };
    output: string;
    disclosure: string;
    live?: { done: number; total: number } | null;
    running?: boolean;
  },
): void {
  const live = ctx.live;
  const total = live ? Number(live.total) || 0 : Number(ctx.progress?.total) || 0;
  const done = live ? Number(live.done) || 0 : Number(ctx.progress?.chapters_done) || 0;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  const bar = el('div', { className: 'bk-der-bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(pct) });
  const fill = el('span');
  fill.style.width = `${pct}%`;
  bar.appendChild(fill);
  container.appendChild(bar);
  container.appendChild(note(live ? lineProgressText(done, total) : progressText(ctx.progress)));
  if (live && (ctx.progress?.total || 0) > 0) container.appendChild(note(progressText(ctx.progress)));
  if (ctx.running) container.appendChild(note('合成进行中；限流时任务会暂停而失败，给「继续」后再跑。'));
  if (ctx.output) {
    container.appendChild(el('p', { className: 'bk-der-out' }, `M4B：${ctx.output}`));
  }
  container.appendChild(el('p', { className: 'bk-der-disc' }, ctx.disclosure || '语音来自 edge-tts（非官方接口）；稳定性与商用授权不由本项目保证。'));
}
