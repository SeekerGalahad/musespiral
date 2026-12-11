/**
 * P1-1 写作期相关旧素材主动浮现（懒加载 chunk，零新增后端路由）。
 *
 * 复用既有 GET /api/materials/search（mode=hybrid，Lane B exclude_ids）。
 * 纯函数 extractActiveSectionQuery 供 vitest 锁行为；挂载经
 * column_workbench_panels（#article 右栏）与 column_compose_focus（#compose 右栏）
 * 动态 import —— 绝不进首屏 app.js、绝不改 views_registry/main/compose.js。
 * 状态守卫：防抖 1200ms + 指纹去重 + AbortController + 递增 ticket；
 * 折叠记忆 localStorage，折叠不发请求；destroy 清定时器与监听。
 */
import { getJSON, isAbortError } from '../core/api';
import { escHtml, showToast } from '../core/dom';
import { stagingTray } from '../core/staging_tray';
import './material_resurface.css';

export const RESURFACE_COLLAPSED_KEY = 'musespiral.resurface_collapsed.v1';
export const RESURFACE_DEBOUNCE_MS = 1200;
export const RESURFACE_MIN_QUERY_CHARS = 12;
const PARAGRAPH_MAX_CHARS = 160;

export interface ResurfaceItem {
  id: string;
  title: string;
  matched_snippet?: string;
  score?: number;
  relevance?: number;
}

export interface ResurfaceSearchResponse {
  ok?: boolean;
  items?: ResurfaceItem[];
  semantic_ready?: boolean;
}

export interface ResurfaceDeps {
  /** 取当前编辑器全文（null=无编辑器面）。 */
  getText: () => string | null;
  /** 取光标偏移（字符下标）；无游标面时回退文末。 */
  getCursorOffset: () => number;
  /** 在光标处插入文本；返回是否成功。 */
  insertAtCursor: (text: string) => boolean;
  /** 已绑定/当前上下文 id（exclude_ids）。 */
  boundIds?: () => string[];
  fetchImpl?: (path: string, signal: AbortSignal) => Promise<ResurfaceSearchResponse>;
}

const stripMd = (s: string): string =>
  s.replace(/[#*_`[\]()>\s]+/g, ' ').replace(/\s+/g, ' ').trim();

/** 纯函数：光标前最近 H2/H3 标题 + 当前段落首 160 字（剥 Markdown）；<12 字返回 ""。 */
export function extractActiveSectionQuery(markdownText: string, cursorOffset: number): string {
  const text = String(markdownText ?? '');
  const cur = Math.max(0, Math.min(Number(cursorOffset) || 0, text.length));
  const before = text.slice(0, cur);
  const lines = before.split('\n');
  let heading = '';
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const m = /^(#{2,3})\s+(.+)$/.exec(lines[i]);
    if (m) { heading = m[2]; break; }
  }
  const paraStart = before.lastIndexOf('\n\n');
  const para = before.slice(paraStart < 0 ? 0 : paraStart + 2).split('\n')
    .filter((l) => !/^#{1,3}\s/.test(l)).join(' ').trim();
  const query = stripMd([heading, para.slice(0, PARAGRAPH_MAX_CHARS)].filter(Boolean).join(' '));
  return query.length >= RESURFACE_MIN_QUERY_CHARS ? query : '';
}

/** 搜索路径构造（纯函数）：hybrid + limit 3 + exclude_ids（上限 200）。 */
export function resurfaceSearchPath(query: string, excludeIds: string[] = []): string {
  const ex = [...new Set(excludeIds.map((x) => String(x).trim()).filter(Boolean))].slice(0, 200);
  const qs = new URLSearchParams({ q: query, mode: 'hybrid', limit: '3' });
  if (ex.length) qs.set('exclude_ids', ex.join(','));
  return `/api/materials/search?${qs.toString()}`;
}

const relevanceBadge = (item: ResurfaceItem): string => {
  const v = typeof item.relevance === 'number' ? item.relevance
    : typeof item.score === 'number' ? item.score : null;
  return v !== null && Number.isFinite(v) ? `<span class="badge">相关 ${Math.round(v * 100)}%</span>` : '';
};

export interface ResurfaceHandle { refresh: () => void; destroy: () => void }

function readCollapsed(): boolean {
  try { return localStorage.getItem(RESURFACE_COLLAPSED_KEY) === '1'; } catch { return false; }
}
function writeCollapsed(v: boolean): void {
  try { localStorage.setItem(RESURFACE_COLLAPSED_KEY, v ? '1' : '0'); } catch { /* 私密模式静默 */ }
}

/** 挂载浮现面板到 host（幂等：已有则只刷新）。deps 由宿主提供编辑器面。 */
export function mountMaterialResurface(host: HTMLElement, deps: ResurfaceDeps): ResurfaceHandle {
  const existing = host.querySelector<HTMLElement>('[data-resurface-root]');
  if (existing) {
    const prev = (existing as unknown as { __handle?: ResurfaceHandle }).__handle;
    prev?.refresh();
    return prev ?? { refresh: () => undefined, destroy: () => undefined };
  }
  let collapsed = readCollapsed();
  let timer: ReturnType<typeof setTimeout> | null = null;
  let ticket = 0;
  let lastFingerprint = '';
  const ctrl = new AbortController();

  const root = document.createElement('section');
  root.className = 'resurface-panel';
  root.dataset.resurfaceRoot = '1';
  root.setAttribute('aria-label', '相关旧素材');
  const paintStatic = (): void => {
    root.innerHTML =
      `<div class="resurface-head"><button type="button" class="btn btn-ghost" data-res-toggle aria-expanded="${collapsed ? 'false' : 'true'}">${collapsed ? '▸' : '▾'} 相关旧素材</button>` +
      `<span class="badge queued" data-res-mode hidden>关键词匹配模式</span></div>` +
      `<div class="resurface-body" ${collapsed ? 'hidden' : ''}><p class="action-hint" data-res-hint>在正文写作时，相关旧素材会出现在这里。</p><div data-res-list></div></div>`;
  };
  paintStatic();

  const runSearch = async (): Promise<void> => {
    if (collapsed || !root.isConnected) return;
    const text = deps.getText();
    if (text === null) return;
    const query = extractActiveSectionQuery(text, deps.getCursorOffset());
    if (!query) { lastFingerprint = ''; return; }
    const bound = deps.boundIds?.() ?? [];
    const fingerprint = `${query}|${bound.join(',')}`;
    if (fingerprint === lastFingerprint) return;
    lastFingerprint = fingerprint;
    const my = ++ticket;
    try {
      const path = resurfaceSearchPath(query, bound);
      const res = deps.fetchImpl
        ? await deps.fetchImpl(path, ctrl.signal)
        : await getJSON<ResurfaceSearchResponse>(path, { signal: ctrl.signal });
      if (my !== ticket || !root.isConnected) return; // 旧响应丢弃
      const list = root.querySelector<HTMLElement>('[data-res-list]');
      const mode = root.querySelector<HTMLElement>('[data-res-mode]');
      const hint = root.querySelector<HTMLElement>('[data-res-hint]');
      if (mode) mode.hidden = res.semantic_ready !== false;
      const items = Array.isArray(res.items) ? res.items : [];
      if (hint) hint.hidden = items.length > 0;
      if (list) {
        list.innerHTML = items.map((it) =>
          `<article class="resurface-card" data-res-id="${escHtml(it.id)}">` +
          `<div class="resurface-title">${escHtml(it.title || it.id)} ${relevanceBadge(it)}</div>` +
          (it.matched_snippet ? `<p class="resurface-snippet">${escHtml(it.matched_snippet)}</p>` : '') +
          `<div class="resurface-acts"><button type="button" class="btn btn-ghost" data-res-insert="${escHtml(it.id)}">插入引文</button>` +
          `<button type="button" class="btn btn-ghost" data-res-tray="${escHtml(it.id)}">🧺 放创作篮</button></div></article>`,
        ).join('');
      }
    } catch (err) {
      if (isAbortError(err) || my !== ticket) return;
      const hint = root.querySelector<HTMLElement>('[data-res-hint]');
      if (hint) hint.textContent = `浮现查询失败：${(err as Error).message}`;
    }
  };

  const schedule = (): void => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void runSearch(), RESURFACE_DEBOUNCE_MS);
  };
  const onInput = (): void => schedule();
  const onClick = (ev: Event): void => {
    const t = ev.target as HTMLElement | null;
    if (!t || !root.contains(t)) return;
    if (t.closest('[data-res-toggle]')) {
      collapsed = !collapsed;
      writeCollapsed(collapsed);
      paintStatic();
      if (!collapsed) void runSearch();
      return;
    }
    const ins = t.closest<HTMLElement>('[data-res-insert]');
    if (ins) {
      const ok = deps.insertAtCursor(`[@${ins.dataset.resInsert}]`);
      showToast(ok ? '已插入引文标记' : '当前编辑器不可插入', ok ? 'ok' : 'info');
      return;
    }
    const tray = t.closest<HTMLElement>('[data-res-tray]');
    if (tray) {
      const card = tray.closest<HTMLElement>('[data-res-id]');
      const id = tray.dataset.resTray ?? '';
      const title = card?.querySelector('.resurface-title')?.textContent?.trim() || id;
      const snippet = card?.querySelector('.resurface-snippet')?.textContent?.trim() || undefined;
      stagingTray.add({ id, kind: 'material', title, subtitle: snippet, ref: { material_id: id } });
      showToast('已放入创作篮', 'ok');
    }
  };
  document.addEventListener('input', onInput, true);
  root.addEventListener('click', onClick);
  host.appendChild(root);

  const handle: ResurfaceHandle = {
    refresh: () => schedule(),
    destroy: () => {
      if (timer) clearTimeout(timer);
      ticket += 1;
      ctrl.abort();
      document.removeEventListener('input', onInput, true);
      root.removeEventListener('click', onClick);
      root.remove();
    },
  };
  (root as unknown as { __handle?: ResurfaceHandle }).__handle = handle;
  return handle;
}
