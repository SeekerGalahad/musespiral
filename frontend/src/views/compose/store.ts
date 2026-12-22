/**
 * `#compose` 纯逻辑工具与单一真值状态工具（零外部依赖）：
 * - 工作副本（`slug + round` 双键防串台 + `loc-*` 本地块非破坏合并）
 * - N-1 ↔ N 按块对照与状态筛选统计
 * - 中文标题自动生成 slug 与真实字符预算估算
 * - 大纲拖拽/键盘重排纯函数、人物关系解析 + 确定性 SVG 力导向图
 * - 安全 Markdown 块预览与非原生确认/输入弹窗
 */

import { escHtml } from '../../core/dom';
import type {
  ComposeBlock,
  ComposeCharacter,
  ComposeDecision,
  ComposeOutlineSection,
  ComposeRelation,
  ComposeRound,
  ComposeSessionDetail,
  ComposeSessionSummary,
  MyMaterialCandidate,
} from './api';

export type ComposeMode = 'article' | 'novel' | 'none';
export type BlockFilter = 'all' | 'pending' | 'keep' | 'adopt_edited' | 'discard';
export type RightTab = 'outline' | 'novel' | 'dual' | 'visual';
export type SupplyTab = 'mine' | 'disc' | 'tray';

export interface PersonaOption {
  id: string;
  label: string;
}

export interface ComposeWorkCopy {
  slug: string;
  round: number;
  locN: number;
  seq: number;
  list: ComposeBlock[];
}

export interface BlockDiffRow {
  kind: 'add' | 'del' | 'chg';
  blockId: string;
  label: string;
}

export interface MaterialMeta {
  title: string;
  chars?: number;
  sourceLabel?: string;
}

export interface BudgetStats {
  usedChars: number;
  maxChars: number;
  percent: number;
  level: 'ok' | 'warn' | 'over';
}

export const DEFAULT_PERSONA_ID = 'default';
export const SESSION_BUDGET_CHARS = 8000;
export const PER_SOURCE_BUDGET_CHARS = 2000;

export function composeModeOf(kind: unknown): ComposeMode {
  const k = String(kind ?? '').trim();
  return k === 'article' ? 'article' : k === 'novel' ? 'novel' : 'none';
}

export function personaOptions(current = ''): PersonaOption[] {
  const out: PersonaOption[] = [{ id: '', label: '跟随档案人设' }];
  for (const raw of [current, DEFAULT_PERSONA_ID]) {
    const id = String(raw ?? '').trim();
    if (id && !out.some((o) => o.id === id)) {
      out.push({ id, label: id === DEFAULT_PERSONA_ID ? '默认文风' : id });
    }
  }
  return out;
}

export function editorialHref(article: string): string {
  const rel = String(article ?? '').trim();
  return rel ? `#article?path=${encodeURIComponent(rel)}&tab=editorial` : '';
}

export function parseComposeHash(hash = ''): { slug: string; round: number } {
  const raw = hash.replace(/^#/, '');
  const idx = raw.indexOf('?');
  if (idx < 0) return { slug: '', round: 0 };
  const params = new URLSearchParams(raw.slice(idx + 1));
  const slug = params.get('s') || params.get('slug') || '';
  const r = Number(params.get('r') || '0');
  return { slug, round: Number.isFinite(r) && r > 0 ? r : 0 };
}

/** 将中文/混排标题确定性映射为小写 ASCII 短名 slug。 */
export function slugifyTitle(raw: string): string {
  const s = String(raw ?? '').trim();
  const ascii = s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  if (ascii.length >= 3) return ascii.slice(0, 32);
  let h = 2166136261;
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const suffix = (h >>> 0).toString(36).slice(0, 6);
  return ascii ? `${ascii}-${suffix}` : `draft-${suffix}`;
}

/** 未显式指定 `?s=` 时优先落位有素材或轮次的活跃会话（其次首个进行中会话 → 列表首条），避免空白着陆页。 */
export function pickInitialSessionSlug(
  sessions: ComposeSessionSummary[],
  requestedSlug?: string,
): string {
  const req = String(requestedSlug ?? '').trim();
  if (req) return req;
  if (!sessions.length) return '';
  const substantive = sessions.find(
    (s) => s.status === 'composing' && ((s.sources ?? 0) > 0 || (s.rounds ?? 0) > 0),
  );
  if (substantive) return substantive.slug;
  const active = sessions.find((s) => s.status === 'composing');
  return (active ?? sessions[0]).slug;
}

export function budgetPercent(sourceCount: number): number {
  return Math.min(
    100,
    Math.round(((sourceCount * PER_SOURCE_BUDGET_CHARS) / SESSION_BUDGET_CHARS) * 100),
  );
}

/** 按章节勾选比例与素材实字符估算上下文预算（含三档预警）。 */
export function computeBudgetStats(
  sources: Array<{ path: string; sections: string[] }>,
  knownSections: Record<string, string[]>,
  metaMap: Map<string, MaterialMeta>,
): BudgetStats {
  let usedChars = 0;
  for (const s of sources) {
    const meta = metaMap.get(s.path) ?? metaMap.get(s.path.replace(/^material:\/\//, ''));
    const baseChars = meta?.chars && meta.chars > 0 ? meta.chars : PER_SOURCE_BUDGET_CHARS;
    const known = knownSections[s.path] ?? [];
    if (s.sections.length > 0 && known.length > 0 && s.sections.length < known.length) {
      usedChars += Math.max(400, Math.round(baseChars * (s.sections.length / known.length)));
    } else if (s.sections.length > 0 && known.length === 0) {
      usedChars += Math.max(400, Math.min(baseChars, s.sections.length * 600));
    } else {
      usedChars += baseChars;
    }
  }
  const percent = Math.round((usedChars / SESSION_BUDGET_CHARS) * 100);
  const level: 'ok' | 'warn' | 'over' = percent > 100 ? 'over' : percent >= 75 ? 'warn' : 'ok';
  return { usedChars, maxChars: SESSION_BUDGET_CHARS, percent, level };
}

export function resolveSourceLabel(
  path: string,
  metaMap: Map<string, MaterialMeta>,
): { id: string; title: string; isMaterial: boolean; chars?: number; sourceLabel?: string } {
  const raw = String(path ?? '');
  const isMaterial = raw.startsWith('material://');
  const id = isMaterial ? raw.slice('material://'.length) : raw;
  const meta = metaMap.get(raw) ?? metaMap.get(id);
  const fallback = isMaterial ? `素材 #${id.slice(0, 8)}` : raw.split('/').pop() || raw;
  return {
    id,
    title: meta?.title || fallback,
    isMaterial,
    chars: meta?.chars,
    sourceLabel: meta?.sourceLabel ?? (isMaterial ? '我的素材' : '路径素材'),
  };
}

export function isEligibleMyMaterial(m: MyMaterialCandidate): boolean {
  const hasText = Boolean(m.payload?.text || m.preview);
  const uri = String(m.origin?.uri ?? '');
  return (
    hasText ||
    uri.startsWith('localbook:') ||
    m.type === 'text' ||
    m.type === 'crawled' ||
    m.type === 'derived'
  );
}

export function findRound(
  detail: ComposeSessionDetail | null,
  roundNum: number,
): ComposeRound | null {
  if (!detail?.rounds?.length) return null;
  return detail.rounds.find((r) => r.n === roundNum) ?? null;
}

export function prevRoundBlockIds(
  detail: ComposeSessionDetail | null,
  round: ComposeRound,
): Record<string, boolean> {
  const ids: Record<string, boolean> = {};
  const prev = round.n > 1 ? findRound(detail, round.n - 1) : null;
  const list = prev ? prev.blocks : detail?.draft ?? [];
  for (const b of list) ids[b.id] = true;
  return ids;
}

export function computeRoundDiff(detail: ComposeSessionDetail | null): {
  prevN: number;
  lastN: number;
  rows: BlockDiffRow[];
} | null {
  const rounds = detail?.rounds ?? [];
  if (rounds.length < 2) return null;
  const prev = rounds[rounds.length - 2];
  const last = rounds[rounds.length - 1];
  const prevMap = new Map<string, ComposeBlock>();
  for (const b of prev.blocks) prevMap.set(b.id, b);

  const rows: BlockDiffRow[] = [];
  for (const b of prev.blocks) {
    if (!last.blocks.some((x) => x.id === b.id)) {
      rows.push({ kind: 'del', blockId: b.id, label: `− ${b.id} 上轮块未再现` });
    }
  }
  for (const b of last.blocks) {
    const old = prevMap.get(b.id);
    if (!old) {
      rows.push({ kind: 'add', blockId: b.id, label: `+ ${b.id} 新块` });
    } else if (old.text !== b.text) {
      rows.push({ kind: 'chg', blockId: b.id, label: `~ ${b.id} 改写（锚继承）` });
    }
  }
  return { prevN: prev.n, lastN: last.n, rows };
}

/** 工作副本以 `slug + round` 双键隔离，杜绝跨会话同轮号串台。 */
export function ensureWorkCopy(
  current: ComposeWorkCopy | null,
  slug: string,
  round: ComposeRound,
): ComposeWorkCopy {
  if (current && current.slug === slug && current.round === round.n) {
    return current;
  }
  return {
    slug,
    round: round.n,
    locN: 0,
    seq: 0,
    list: (round.blocks ?? []).map((b) => ({
      id: b.id,
      kind: b.kind ?? 'para',
      text: b.text ?? '',
    })),
  };
}

/**
 * Q3 事务合并：同一 `slug + round` 重载或 SSE 刷新时，保留尚未并入正式块的 `loc-*` 本地块
 * 及其在邻近正式块后的相对位置，防止 `sp`/`i0`/`i1` 产生的本地段被 `reloadSession` 清空。
 */
export function mergeWorkCopy(
  current: ComposeWorkCopy | null,
  slug: string,
  round: ComposeRound,
): ComposeWorkCopy {
  const fresh = ensureWorkCopy(null, slug, round);
  if (!current || current.slug !== slug || current.round !== round.n || current.locN === 0) {
    return fresh;
  }
  const merged: ComposeBlock[] = fresh.list.slice();
  let locCount = 0;
  let lastAnchor = '';
  const pendingLocs: Array<{ anchor: string; block: ComposeBlock }> = [];
  for (const b of current.list) {
    if (b.loc) {
      pendingLocs.push({ anchor: lastAnchor, block: { ...b } });
      locCount += 1;
    } else {
      lastAnchor = b.id;
    }
  }
  // 从后向前插入以保同一锚点下多个本地块的相对顺序
  for (let i = pendingLocs.length - 1; i >= 0; i -= 1) {
    const { anchor, block } = pendingLocs[i];
    if (!anchor) {
      merged.unshift(block);
    } else {
      const idx = merged.findIndex((x) => x.id === anchor);
      if (idx >= 0) merged.splice(idx + 1, 0, block);
      else merged.push(block);
    }
  }
  return {
    slug,
    round: round.n,
    locN: locCount,
    seq: Math.max(current.seq, fresh.seq),
    list: merged,
  };
}

export function filterBlocks(
  blocks: ComposeBlock[],
  decMap: Record<string, ComposeDecision>,
  filter: BlockFilter,
): { visible: ComposeBlock[]; counts: Record<BlockFilter, number>; totalChars: number } {
  const counts: Record<BlockFilter, number> = {
    all: blocks.length,
    pending: 0,
    keep: 0,
    adopt_edited: 0,
    discard: 0,
  };
  let totalChars = 0;
  const visible: ComposeBlock[] = [];
  for (const b of blocks) {
    totalChars += (b.text ?? '').length;
    const act = decMap[b.id]?.action;
    if (!b.loc) {
      if (!act) counts.pending += 1;
      else if (act === 'keep' || act === 'adopt_edited' || act === 'discard') counts[act] += 1;
    }
    if (
      filter === 'all' ||
      (filter === 'pending' && !b.loc && !act) ||
      (filter !== 'pending' && act === filter)
    ) {
      visible.push(b);
    }
  }
  return { visible, counts, totalChars };
}

/** 大纲拖拽 / 键盘重排纯函数（索引按移除前数组语义计算）。 */
export function moveOutlineSection(
  sections: ComposeOutlineSection[],
  fromId: string,
  toIdx: number,
): ComposeOutlineSection[] | null {
  const list = sections.slice();
  const idx = list.findIndex((s) => s.id === fromId);
  if (idx < 0) return null;
  const clamped = Math.max(0, Math.min(list.length, toIdx));
  const eff = clamped > idx ? clamped - 1 : clamped;
  if (eff === idx) return null;
  const [moved] = list.splice(idx, 1);
  list.splice(eff, 0, moved);
  return list;
}

/** 人物关系文本解析：每行「人物名=关系」（无 `=` 则关系留空）。 */
export function parseCharacterRelations(text: string): ComposeRelation[] {
  return String(text || '')
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
    .map((line) => {
      const i = line.indexOf('=');
      return i < 0
        ? { to: line, relation: '' }
        : { to: line.slice(0, i).trim(), relation: line.slice(i + 1).trim() };
    });
}

/** 确定性力导向布局（排斥 × 弹簧 × 向心 × 阻尼，零随机性）。 */
export function forceLayout(
  nn: number,
  edges: Array<[number, number]>,
  w: number,
  h: number,
  iters = 140,
): Array<[number, number]> {
  const px: number[] = [];
  const py: number[] = [];
  const vx: number[] = [];
  const vy: number[] = [];
  const cx = w / 2;
  const cy = h / 2;
  const radius = Math.min(w, h) / 2 - 34;

  for (let i = 0; i < nn; i += 1) {
    const angle = (2 * Math.PI * i) / nn - Math.PI / 2;
    px.push(cx + radius * Math.cos(angle));
    py.push(cy + radius * Math.sin(angle));
    vx.push(0);
    vy.push(0);
  }

  for (let k = 0; k < iters; k += 1) {
    const fx = new Array<number>(nn);
    const fy = new Array<number>(nn);
    for (let i = 0; i < nn; i += 1) {
      fx[i] = (cx - px[i]) * 0.02;
      fy[i] = (cy - py[i]) * 0.02;
    }
    for (let i = 0; i < nn; i += 1) {
      for (let j = i + 1; j < nn; j += 1) {
        const dx = px[j] - px[i];
        const dy = py[j] - py[i];
        const d2 = dx * dx + dy * dy || 0.01;
        const d = Math.sqrt(d2);
        const f = 2600 / d2;
        const ux = dx / d;
        const uy = dy / d;
        fx[i] -= ux * f;
        fy[i] -= uy * f;
        fx[j] += ux * f;
        fy[j] += uy * f;
      }
    }
    for (const [a, b] of edges) {
      const dx = px[b] - px[a];
      const dy = py[b] - py[a];
      const dlen = Math.sqrt(dx * dx + dy * dy) || 0.01;
      const f2 = (dlen - 72) * 0.02;
      const ux = dx / dlen;
      const uy = dy / dlen;
      fx[a] += ux * f2;
      fy[a] += uy * f2;
      fx[b] -= ux * f2;
      fy[b] -= uy * f2;
    }
    for (let i = 0; i < nn; i += 1) {
      vx[i] = (vx[i] + fx[i]) * 0.85;
      vy[i] = (vy[i] + fy[i]) * 0.85;
      px[i] = Math.max(28, Math.min(w - 28, px[i] + vx[i]));
      py[i] = Math.max(20, Math.min(h - 20, py[i] + vy[i]));
    }
  }
  return px.map((x, i) => [x, py[i]]);
}

export function renderRelationGraphSvg(cards: ComposeCharacter[]): string {
  const by = new Map<string, number>();
  const nodes: Array<{ name: string; ghost: boolean }> = [];
  const edges: Array<{ a: number; b: number; relation: string }> = [];

  for (const c of cards ?? []) {
    if (!c?.name) continue;
    if (!by.has(c.name)) {
      by.set(c.name, nodes.length);
      nodes.push({ name: c.name, ghost: false });
    }
    const fromIdx = by.get(c.name)!;
    for (const r of c.relations ?? []) {
      const to = String(r.to ?? '').trim();
      if (!to) continue;
      if (!by.has(to)) {
        by.set(to, nodes.length);
        nodes.push({ name: to, ghost: true });
      }
      edges.push({ a: fromIdx, b: by.get(to)!, relation: String(r.relation ?? '') });
    }
  }

  if (nodes.length < 2) {
    return '<p class="ms-cm2-hint">挂两张以上带「关系」的人物卡后此处显示力导向关系图（在「新建人物」里按「人物名=关系」逐行登记）。</p>';
  }

  const w = 300;
  const h = 216;
  const pos = forceLayout(
    nodes.length,
    edges.map((e) => [e.a, e.b]),
    w,
    h,
    140,
  );
  const lines = edges
    .map((e) => {
      const p = pos[e.a];
      const q = pos[e.b];
      const tip = `${nodes[e.a].name} ↔ ${nodes[e.b].name}${e.relation ? `：${e.relation}` : ''}`;
      return `<line x1="${p[0].toFixed(1)}" y1="${p[1].toFixed(1)}" x2="${q[0].toFixed(1)}" y2="${q[1].toFixed(1)}" class="ms-cm2-g-edge"><title>${escHtml(tip)}</title></line>`;
    })
    .join('');

  const circles = nodes
    .map((nd, i) => {
      const p = pos[i];
      const r = nd.ghost ? 5 : 8;
      const ty = p[1] - (nd.ghost ? 9 : 13);
      return (
        `<g class="ms-cm2-g-node${nd.ghost ? ' ghost' : ''}">` +
        `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${r}"><title>${escHtml(nd.name + (nd.ghost ? '（关系提及·未挂卡）' : ''))}</title></circle>` +
        `<text x="${p[0].toFixed(1)}" y="${ty.toFixed(1)}" text-anchor="middle">${escHtml(nd.name)}</text>` +
        `</g>`
      );
    })
    .join('');

  return (
    `<svg class="ms-cm2-graph" viewBox="0 0 ${w} ${h}" role="img" aria-label="人物关系力导向图">${lines}${circles}</svg>` +
    `<p class="ms-cm2-hint">实心=挂卡人物 · 虚线=关系提及（未挂卡）；悬停边看关系描述。</p>`
  );
}

/** 轻量安全 Markdown 块预览（优先复用全局 mdToHtml，退化为本地纯渲染）。 */
export function renderBlockMarkdown(md: string): string {
  const legacy = (window as unknown as { mdToHtml?: (m: string, d: string) => string }).mdToHtml;
  if (typeof legacy === 'function') return legacy(md, '');
  const lines = String(md ?? '').replace(/\r/g, '').split('\n');
  const out: string[] = [];
  let buf: string[] = [];
  const flush = (): void => {
    if (!buf.length) return;
    const html = buf
      .map((s) =>
        escHtml(s)
          .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
          .replace(/`([^`\n]+)`/g, '<code>$1</code>'),
      )
      .join('<br>');
    out.push(`<p>${html}</p>`);
    buf = [];
  };
  for (const line of lines) {
    if (/^<!--b:[A-Za-z0-9_-]+-->[ \t]*$/.test(line)) continue;
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      flush();
      out.push(`<h${h[1].length}>${escHtml(h[2])}</h${h[1].length}>`);
      continue;
    }
    if (!line.trim()) {
      flush();
      continue;
    }
    buf.push(line.trim());
  }
  flush();
  return out.join('\n');
}

export function formatDualUsage(u?: {
  profile?: string;
  chars_in?: number;
  chars_out?: number;
  cache_hit?: boolean;
}): string {
  const x = u ?? {};
  return `${x.profile || ''} · 入 ${x.chars_in || 0} 字 · 出 ${x.chars_out || 0} 字${x.cache_hit ? ' · 缓存' : ''}`;
}

/** 非原生确认弹窗（优先复用全局 askConfirm，绝不用 window.confirm）。 */
export function askComposeConfirm(opts: {
  title: string;
  message: string;
  confirmText: string;
  cancelText?: string;
}): Promise<boolean> {
  const askConfirm = (window as unknown as {
    askConfirm?: (o: { title: string; message: string; confirmText: string }) => Promise<boolean>;
  }).askConfirm;
  if (typeof askConfirm === 'function') {
    return askConfirm({ title: opts.title, message: opts.message, confirmText: opts.confirmText });
  }
  if (typeof document === 'undefined') return Promise.resolve(false);
  return new Promise((resolve) => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="${escHtml(opts.title)}">` +
      `<h3 class="modal-title">${escHtml(opts.title)}</h3>` +
      `<p class="modal-message">${escHtml(opts.message)}</p>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-cm2-c-no>${escHtml(opts.cancelText ?? '取消')}</button>` +
      `<button type="button" class="btn btn-primary" data-cm2-c-ok>${escHtml(opts.confirmText)}</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    const finish = (ok: boolean): void => {
      document.removeEventListener('keydown', onEsc);
      ov.remove();
      resolve(ok);
    };
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') finish(false);
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => {
      if (e.target === ov) finish(false);
    });
    ov.querySelector('[data-cm2-c-no]')?.addEventListener('click', () => finish(false));
    ov.querySelector<HTMLButtonElement>('[data-cm2-c-ok]')?.addEventListener('click', () => finish(true));
    ov.querySelector<HTMLButtonElement>('[data-cm2-c-ok]')?.focus();
  });
}

/** 非原生输入弹窗（取代 window.prompt）。 */
export function askComposePrompt(opts: {
  title: string;
  placeholder: string;
  hint?: string;
  initialValue?: string;
  confirmText?: string;
  validate?: (val: string) => string | null;
}): Promise<string | null> {
  if (typeof document === 'undefined') return Promise.resolve(null);
  return new Promise((resolve) => {
    const ov = document.createElement('div');
    ov.className = 'modal-overlay';
    ov.innerHTML =
      `<div class="modal" role="dialog" aria-modal="true" aria-label="${escHtml(opts.title)}">` +
      `<h3 class="modal-title">${escHtml(opts.title)}</h3>` +
      (opts.hint ? `<p class="modal-message">${escHtml(opts.hint)}</p>` : '') +
      `<input class="input" data-cm2-p-in placeholder="${escHtml(opts.placeholder)}" value="${escHtml(opts.initialValue ?? '')}" style="width:100%;margin-bottom:8px">` +
      `<p class="ms-cm2-err" data-cm2-p-err hidden></p>` +
      `<div class="modal-actions">` +
      `<button type="button" class="btn" data-cm2-p-no>取消</button>` +
      `<button type="button" class="btn btn-primary" data-cm2-p-ok>${escHtml(opts.confirmText ?? '确定')}</button>` +
      `</div></div>`;
    document.body.appendChild(ov);
    const inp = ov.querySelector<HTMLInputElement>('[data-cm2-p-in]')!;
    const errEl = ov.querySelector<HTMLElement>('[data-cm2-p-err]')!;
    inp.focus();
    const finish = (val: string | null): void => {
      document.removeEventListener('keydown', onEsc);
      ov.remove();
      resolve(val);
    };
    const submit = (): void => {
      const val = inp.value.trim();
      const err = opts.validate ? opts.validate(val) : null;
      if (err) {
        errEl.textContent = err;
        errEl.hidden = false;
        inp.focus();
        return;
      }
      finish(val);
    };
    const onEsc = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') finish(null);
    };
    document.addEventListener('keydown', onEsc);
    ov.addEventListener('click', (e) => {
      if (e.target === ov) finish(null);
    });
    inp.addEventListener('keydown', (e) => {
      if (!e.isComposing && e.key === 'Enter') {
        e.preventDefault();
        submit();
      }
    });
    ov.querySelector('[data-cm2-p-no]')?.addEventListener('click', () => finish(null));
    ov.querySelector('[data-cm2-p-ok]')?.addEventListener('click', submit);
  });
}
