/**
 * B2-S2 引用溯源块（正典=WaveB2 §3.5.3，≤280 行；随 `#article` 懒加载块装载，零首屏字节、
 * 零 article.html/article.js 改动）。① 左栏「本文已绑定引文」池 = GET /api/article/citations
 * ∪ GET /api/article 的 meta.sources（已绑定未引用也露面）；② 一键插入 `[@src_id]`（替代
 * 老版纯文本 `> 引用：`），经 ArticleEditorAdapter 写入（CM6/CM5/textarea 同帧同步）；
 * ③ 悬浮引用卡 `.col-cite-popover`（textarea / CM6 / 实时预览令牌悬停 → 标题、180 字摘录、
 * URL、时间戳、「跳至素材库」）。纯函数正典在本文件，vitest 锁行为。
 */
import { getJSON, postJSON } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray, type TrayItem } from '../core/staging_tray';
import type { ResolvedCitationItem } from './multimodal_panel';
import type { ArticleEditorAdapter } from './column_workbench';


/** 与 `core/content/citations.py::CITATION_RE` 同形（前端只读判定，不另立语法）。 */
export const CITATION_TOKEN_RE = /\[@([A-Za-z0-9_.-]{1,64})(?:#([A-Za-z0-9_.:-]{1,32}))?\]/g;

export interface CitationGroup {
  /** 引用键（`[@srcId]` 里的 id）；count = 正文出现次数（0 = 仅绑定未引用）。 */
  srcId: string; title: string; url: string; excerpt: string; kind: string;
  count: number;
  /** 正文里出现过但 sources 与素材库都解析不到。 */
  broken: boolean;
  /** 1 基行号（去重升序）。 */
  lines: number[];
  timestampS: number | null;
}
export interface CitationMountOptions {
  getPath: () => string;
  getAdapter: () => ArticleEditorAdapter | null;
  /** 绑定池变化（工作台据此刷新「🔗 引文」胶囊角标）。 */
  onPoolChange?: (groups: readonly CitationGroup[]) => void;
}
export interface CitationMountHandle { refresh: () => Promise<void>; destroy: () => void }

const two = (n: number): string => String(n).padStart(2, '0');
const q = <T extends Element = HTMLElement>(sel: string): T | null => document.querySelector<T>(sel);
const tokenRe = (flags: string): RegExp => new RegExp(CITATION_TOKEN_RE.source, flags);
const blank = (id: string): CitationGroup => ({ srcId: id, title: '', url: '', excerpt: '', kind: 'material', count: 0, broken: false, lines: [], timestampS: null });

export function parseCitationToken(token: string): { srcId: string; span: string | null } | null {
  const m = tokenRe('').exec(String(token ?? '').trim());
  return m ? { srcId: m[1], span: m[2] ?? null } : null;
}

export const insertCitationToken = (srcId: string): string => (String(srcId ?? '').trim() ? `[@${String(srcId).trim()}]` : '');

/** 文本 offset 处的令牌（不在任何令牌内 → null）。 */
export function tokenAtOffset(text: string, offset: number): string | null {
  const src = String(text ?? '');
  if (!Number.isFinite(offset) || offset < 0 || offset > src.length) return null;
  for (const m of src.matchAll(tokenRe('g'))) {
    if (m.index > offset) return null;
    if (offset <= m.index + m[0].length) return m[0];
  }
  return null;
}

export function fmtTimestamp(sec: number | null | undefined): string {
  if (typeof sec !== 'number' || !Number.isFinite(sec) || sec < 0) return '';
  const m = Math.floor((sec % 3600) / 60), s = two(Math.floor(sec % 60)), h = Math.floor(sec / 3600);
  return h > 0 ? `${h}:${two(m)}:${s}` : `${m}:${s}`;
}

/** 创作篮带 materialId 的条目 → 去重素材 id（`+ 从创作篮引入` 数据面）。 */
export function trayMaterialIds(items: readonly TrayItem[]): string[] {
  const out: string[] = [];
  const push = (v: unknown): void => {
    const id = typeof v === 'string' ? v.trim() : '';
    if (id && !out.includes(id)) out.push(id);
  };
  for (const it of items ?? []) {
    const ref = (it?.ref ?? {}) as Record<string, unknown>;
    push(ref.materialId);
    if (Array.isArray(ref.materialIds)) ref.materialIds.forEach(push);
  }
  return out;
}

/** 绑定池 = frontmatter.sources（绑定事实）∪ 正文令牌（引用事实）。 */
export function buildCitationPool(sources: unknown, items: readonly ResolvedCitationItem[]): CitationGroup[] {
  const byId = new Map<string, CitationGroup>();
  const put = (id: string, patch: Partial<CitationGroup>): void => {
    const next = { ...(byId.get(id) ?? blank(id)) } as CitationGroup;
    for (const [k, v] of Object.entries(patch)) if (v !== '' && v != null) (next as unknown as Record<string, unknown>)[k] = v;
    byId.set(id, next);
  };
  for (const raw of Array.isArray(sources) ? sources : []) {
    const o = (typeof raw === 'string' ? { id: raw } : raw) as Record<string, unknown> | null;
    if (!o || typeof o !== 'object') continue;
    const id = String(o.material_id || o.id || '').trim();
    if (id) put(id, { title: String(o.title || ''), url: String(o.url || ''), excerpt: String(o.excerpt || ''), kind: String(o.kind || 'material') });
  }
  for (const it of items ?? []) {
    if (!it?.src_id) continue;
    const cur = byId.get(it.src_id) ?? blank(it.src_id);
    put(it.src_id, {
      title: cur.title || it.title || it.src_id, url: cur.url || it.url || '', excerpt: cur.excerpt || it.excerpt || '',
      kind: cur.kind !== 'material' ? cur.kind : it.kind || 'material', count: cur.count + 1,
      broken: cur.broken || !it.resolved, timestampS: cur.timestampS ?? it.timestamp_s ?? null,
      lines: Array.from(new Set([...cur.lines, it.line])).sort((a, b) => a - b),
    });
  }
  return Array.from(byId.values()).sort((a, b) => b.count - a.count || a.srcId.localeCompare(b.srcId));
}

export const isSafeExternalUrl = (url: string | null | undefined): boolean =>
  /^https?:\/\//i.test(String(url ?? '').trim());

export function citationCardHtml(group: CitationGroup | null): string {
  if (!group) return '';
  const parts = [`<code>${escHtml(insertCitationToken(group.srcId))}</code>`];
  const ts = fmtTimestamp(group.timestampS);
  if (group.kind) parts.push(escHtml(group.kind));
  if (ts) parts.push(`⏱ ${escHtml(ts)}`);
  parts.push(group.broken ? '<span class="badge warn">未解析引用，可点击绑定</span>' : '<span class="badge pass">已绑定</span>');
  const excerpt = String(group.excerpt || '').slice(0, 180);
  const safeUrl = isSafeExternalUrl(group.url) ? group.url.trim() : '';
  const link = safeUrl ? `<a class="col-cite-link" href="${escHtml(safeUrl)}" target="_blank" rel="noreferrer">原始链接 ↗</a>` : '';
  const jump = `<a class="col-cite-link" href="#material?m=${encodeURIComponent(group.srcId)}">跳至素材库 →</a>`;
  const title = escHtml(group.title || group.srcId);
  return `<div class="col-cite-card${group.broken ? ' is-broken' : ''}"><div class="col-cite-card-head"><b>${title}</b></div><div class="col-cite-card-meta">${parts.join('<span class="meta-dot">·</span>')}</div>${excerpt ? `<p class="col-cite-excerpt">${escHtml(excerpt)}</p>` : ''}<div class="col-cite-card-foot">${link}${jump}</div></div>`;
}

function rowHtml(g: CitationGroup): string {
  const jump = g.lines[0] ?? 0;
  const warn = g.broken ? '<span class="badge warn" title="令牌在 sources 与素材库都解析不到">断链</span>' : '';
  const id = escHtml(g.srcId);
  return `<div class="col-cite-row${g.broken ? ' is-broken' : ''}" data-col-src="${id}" title="${escHtml(g.title || g.srcId)}"><span class="col-cite-id"><code>${escHtml(insertCitationToken(g.srcId))}</code></span><span class="col-cite-title">${escHtml(g.title || g.srcId)}</span><span class="badge queued" title="正文引用次数">×${g.count}</span>${warn}<button class="btn btn-ghost" type="button" data-col-ins="${id}" title="在光标处插入引用令牌">插入</button><button class="btn btn-ghost" type="button" data-col-jump="${jump}"${jump ? '' : ' disabled'} title="跳到首次引用行">定位</button></div>`;
}

const PANEL_HTML = '<div class="col-cite-head"><b>本文已绑定引文</b><span class="badge queued" id="col-cite-n">0</span><span class="col-cite-grow"></span><button class="btn btn-ghost" type="button" id="col-cite-tray">+ 从创作篮引入</button></div><div id="col-cite-list" class="col-cite-list"><p class="action-hint">加载中…</p></div>';

const ask = (o: { title: string; message: string; confirmText?: string }): Promise<boolean> => {
  const fn = (window as { askConfirm?: (o: unknown) => Promise<boolean> }).askConfirm;
  return typeof fn === 'function' ? fn(o) : Promise.resolve(true);
};

/** 屏幕点 → (节点, 偏移)：contenteditable 内是纯 Text 节点，offset 即字符偏移。 */
function hitAtPoint(doc: Document, x: number, y: number): { node: Node; offset: number } | null {
  type Pos = { offsetNode: Node; offset: number };
  const d = doc as Document & { caretPositionFromPoint?: (x: number, y: number) => Pos | null; caretRangeFromPoint?: (x: number, y: number) => Range | null };
  const pos = d.caretPositionFromPoint?.(x, y);
  if (pos) return { node: pos.offsetNode, offset: pos.offset };
  const r = d.caretRangeFromPoint?.(x, y);
  return r ? { node: r.startContainer, offset: r.startOffset } : null;
}

/** 将事件坐标换算到父窗口视口（iframe 内事件叠加 frame.getBoundingClientRect）。 */
export function viewportCoords(
  clientX: number,
  clientY: number,
  frameRect?: { left: number; top: number } | null,
): { x: number; y: number } {
  return { x: clientX + (frameRect?.left ?? 0), y: clientY + (frameRect?.top ?? 0) };
}

export interface PopoverHoverController {
  onToken: (hasGroup: boolean) => boolean;
  onPopEnter: () => void;
  onPopLeave: () => void;
  hideNow: () => void;
  dispose: () => void;
}

/** 悬浮卡滞留控制器：移出令牌延迟 200ms 隐藏，移入弹层取消，离开弹层再收起。 */
export function createPopoverHover(setHidden: (hidden: boolean) => void, delayMs = 200): PopoverHoverController {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let overPop = false;
  const clear = (): void => { if (timer !== null) { clearTimeout(timer); timer = null; } };
  const scheduleHide = (): void => {
    if (overPop || timer !== null) return;
    timer = setTimeout(() => { timer = null; if (!overPop) setHidden(true); }, delayMs);
  };
  return {
    onToken: (hasGroup: boolean) => {
      if (hasGroup) { clear(); setHidden(false); return true; }
      scheduleHide();
      return false;
    },
    onPopEnter: () => { overPop = true; clear(); },
    onPopLeave: () => { overPop = false; scheduleHide(); },
    hideNow: () => { overPop = false; clear(); setHidden(true); },
    dispose: () => { overPop = false; clear(); },
  };
}

/** 令牌悬停三宿主：CM6 文档 / 预览 iframe（DOM 文本节点）＋ textarea（selectionStart）。 */
function bindHoverHosts(
  show: (token: string | null, x: number, y: number) => void,
  hide: () => void,
): () => void {
  const off: Array<() => void> = [];
  const bindDom = (doc: Document, getRect?: () => { left: number; top: number } | null): void => {
    const onMove = (ev: MouseEvent): void => {
      const hit = hitAtPoint(doc, ev.clientX, ev.clientY);
      const { x, y } = viewportCoords(ev.clientX, ev.clientY, getRect?.());
      show(hit ? tokenAtOffset(String(hit.node.textContent ?? ''), hit.offset) : null, x, y);
    };
    doc.addEventListener('mousemove', onMove);
    off.push(() => doc.removeEventListener('mousemove', onMove));
  };
  const ta = q<HTMLTextAreaElement>('#edit-area');
  const taUp = (ev: MouseEvent): void => {
    if (ta && (ev.target as HTMLElement | null)?.id === 'edit-area') show(tokenAtOffset(ta.value, ta.selectionStart), ev.clientX, ev.clientY);
  };
  const frame = q<HTMLIFrameElement>('#live-frame');
  const frameLoad = (): void => { const doc = frame?.contentDocument; if (doc) bindDom(doc, () => frame?.getBoundingClientRect() ?? null); };
  const onKey = (ev: KeyboardEvent): void => { if (ev.key === 'Escape') hide(); };
  if (q('#ed-cm6-host')) bindDom(document);
  ta?.addEventListener('mouseup', taUp);
  if (frame?.contentDocument?.body) frameLoad();
  frame?.addEventListener('load', frameLoad);
  document.addEventListener('keydown', onKey);
  return () => {
    off.forEach((f) => f());
    ta?.removeEventListener('mouseup', taUp);
    frame?.removeEventListener('load', frameLoad);
    document.removeEventListener('keydown', onKey);
  };
}

/** 挂载左栏绑定池 + 悬浮卡。幂等：重复调用只刷新数据，不重复注入 DOM。 */
export function mountColumnCitations(opts: CitationMountOptions): CitationMountHandle {
  if (q('#col-cite-bind')) return { refresh: async () => undefined, destroy: () => undefined };
  const host = q('#wb-left-materials');
  const pop = Object.assign(document.createElement('div'),
    { className: 'col-cite-popover', id: 'col-cite-pop', hidden: true });
  document.body.appendChild(pop);
  let groups: CitationGroup[] = [];
  let disposed = false;
  const path = (): string => String(opts.getPath() || '').trim();
  if (host) {
    const box = Object.assign(document.createElement('div'), { id: 'col-cite-bind', className: 'col-cite-bind', innerHTML: PANEL_HTML });
    host.insertBefore(box, host.firstChild);
  }
  const render = (): void => {
    const n = q('#col-cite-n');
    const list = q('#col-cite-list');
    if (n) {
      n.textContent = String(groups.filter((g) => g.count > 0).length);
      n.className = `badge ${groups.some((g) => g.broken) ? 'warn' : groups.length ? 'pass' : 'queued'}`;
    }
    if (list) list.innerHTML = groups.length ? groups.map(rowHtml).join('')
      : '<p class="action-hint">暂无绑定引文。用下方搜索插入素材，或「+ 从创作篮引入」批量绑定。</p>';
  };
  const refresh = async (): Promise<void> => {
    const rel = path();
    if (!rel) return;
    try {
      const [cites, detail] = await Promise.all([
        getJSON<{ citations?: ResolvedCitationItem[] }>(`/api/article/citations?article=${encodeURIComponent(rel)}`,
          { abortKey: `article:col-cites:${rel}` }),
        getJSON<{ meta?: Record<string, unknown> }>(`/api/article?path=${encodeURIComponent(rel)}`,
          { abortKey: `article:col-sources:${rel}` }),
      ]);
      if (disposed) return;
      groups = buildCitationPool(detail?.meta?.sources, cites?.citations ?? []);
      render();
      opts.onPoolChange?.(groups);
    } catch {
      if (!disposed) {
        const list = q('#col-cite-list');
        if (list) list.innerHTML = '<p class="action-hint">引用池读取失败（可稍后重试）。</p>';
      }
    }
  };
  const bindTray = (): void => {
    const ids = trayMaterialIds(stagingTray.list());
    const rel = path();
    if (!ids.length) return showToast('创作篮里没有素材条目（先到素材库「放入创作篮」）', 'info');
    if (!rel) return;
    const message = `将 ${ids.length} 条素材写入本文 frontmatter.sources（正文零改动，旧版留 .md.bak）。`;
    void ask({ title: '从创作篮引入引文', message, confirmText: '引入' }).then(async (ok) => {
      if (!ok) return;
      try {
        const res = await postJSON<{ added?: number; skipped?: string[] }>('/api/article/bind-sources',
          { confirm: true, article: rel, material_ids: ids });
        const n = res?.skipped?.length ?? 0;
        showToast(`已绑定 ${Number(res?.added ?? 0)} 条引文${n ? `（${n} 条无效已跳过）` : ''}`, 'ok');
        await refresh();
      } catch (err) {
        showToast(`绑定失败：${(err as Error).message}`, 'err');
      }
    });
  };
  const onClick = (ev: Event): void => {
    const t = ev.target as HTMLElement | null;
    const ins = t?.closest<HTMLElement>('[data-col-ins]');
    if (t?.closest('#col-cite-tray')) return bindTray();
    if (ins) {
      const token = insertCitationToken(ins.dataset.colIns ?? '');
      if (!token) return;
      if (!opts.getAdapter()?.insertAtCursor(token)) return showToast('编辑器尚未就绪', 'info');
      return showToast(`已插入 ${token}`, 'ok');
    }
    const line = Number(t?.closest<HTMLElement>('[data-col-jump]')?.dataset.colJump ?? 0);
    if (line > 0) opts.getAdapter()?.jumpToLine(line);
  };
  const clamp = (v: number, max: number): number => Math.max(12, Math.min(v, max - 12));
  const hover = createPopoverHover((h) => { pop.hidden = h; });
  pop.addEventListener('mouseenter', hover.onPopEnter);
  pop.addEventListener('mouseleave', hover.onPopLeave);
  const showAt = (token: string | null, x: number, y: number): void => {
    const id = token ? parseCitationToken(token)?.srcId ?? '' : '';
    const group = id ? groups.find((g) => g.srcId === id) ?? null : null;
    if (!hover.onToken(Boolean(group)) || !group) return;
    pop.innerHTML = citationCardHtml(group);
    pop.style.left = `${clamp(x + 12, window.innerWidth - pop.offsetWidth)}px`;
    pop.style.top = `${clamp(y + 14, window.innerHeight - pop.offsetHeight)}px`;
  };
  const unbindHover = bindHoverHosts(showAt, hover.hideNow);
  host?.addEventListener('click', onClick);
  return {
    refresh,
    destroy: () => {
      disposed = true;
      host?.removeEventListener('click', onClick);
      pop.removeEventListener('mouseenter', hover.onPopEnter);
      pop.removeEventListener('mouseleave', hover.onPopLeave);
      hover.dispose();
      unbindHover();
      pop.remove();
      q('#col-cite-bind')?.remove();
    },
  };
}
