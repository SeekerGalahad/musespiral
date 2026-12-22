/**
 * `#book` 纯函数、类型与 core 全局桥接（ENG-03 Slice 4）。
 */
export interface BookAlerts {
  hooks_overdue?: number;
}

export interface BookItem {
  slug: string;
  title?: string;
  kind?: string;
  status?: string;
  chars?: number;
  chapters?: number;
  target_chars?: number;
  target?: number;
  updated_at?: string;
  last_node_id?: string;
  last_node_title?: string;
  alerts?: BookAlerts;
}

export interface BookRoute {
  slug: string;
  node?: string;
  scene?: string;
  tab: string;
}

export interface BookDeskHandle {
  flushSave: () => Promise<boolean>;
  destroy: () => void;
}

export interface BookState {
  list: BookItem[] | null;
  seq: number;
  slug: string;
  slugFor: string;
  route: BookRoute | null;
  handle: BookDeskHandle | null;
  lastFocus: Element | null;
  bound: boolean;
  q: string;
  f: string;
  sort: string;
  zen: boolean;
  preZenTree: boolean;
  preZenPanel: boolean;
}

export interface BookHosts {
  head: HTMLElement | null;
  tree: HTMLElement | null;
  editor: HTMLElement | null;
  panel: HTMLElement | null;
  msg: HTMLElement | null;
  dialog: HTMLElement | null;
}

export interface BookWin extends Omit<Window, '__msDist'> {
  esc: (v: unknown) => string;
  toast: (msg: string, kind?: string) => void;
  OK: string;
  ER: string;
  WN: string;
  I: (name: string) => string;
  getJSON: <T = any>(path: string) => Promise<T>;
  postJSON: <T = any>(path: string, body?: unknown) => Promise<T>;
  waitForJob: (id: string) => Promise<{ status: string; error?: string; result?: Record<string, any> }>;
  skelCards: (n: number) => string;
  skelRows: (n: number) => string;
  routeInfo: () => { name: string; params: URLSearchParams };
  mountChrome?: () => void;
  VAPI?: Record<string, any>;
  BK?: BookState;
  __msDist?: {
    loadBookDesk?: () => Promise<{
      mountBookDesk: (opts: {
        route: BookRoute;
        hosts: BookHosts;
        onRoute: (patch: Partial<BookRoute>) => void;
        msg: (text: string, kind?: string, action?: { label: string; run: () => void }) => void;
      }) => Promise<BookDeskHandle>;
    }>;
    views?: {
      loadD1Panels?: () => Promise<{
        loadProvenanceCard: () => Promise<{
          mountProvenanceCard: (
            host: HTMLElement,
            opts: { targetType: string; target: string },
          ) => { destroy?: () => void };
        }>;
      }>;
    };
  };
}

export const BK_TABS = ['scene', 'codex', 'hooks', 'props', 'derive'];

export function bkWin(): BookWin {
  return window as unknown as BookWin;
}

export function elById<T extends HTMLElement = HTMLElement>(id: string): T | null {
  return document.getElementById(id) as T | null;
}

export function onBtn(id: string, fn: () => void): void {
  elById(id)?.addEventListener('click', fn);
}

export function bkState(): BookState {
  const w = bkWin();
  if (!w.BK) {
    w.BK = {
      list: null,
      seq: 0,
      slug: '',
      slugFor: '',
      route: null,
      handle: null,
      lastFocus: null,
      bound: false,
      q: '',
      f: 'all',
      sort: 'recent',
      zen: false,
      preZenTree: false,
      preZenPanel: false,
    };
  }
  return w.BK;
}

export function bkHosts(): BookHosts {
  return {
    head: elById('bk-desk-head'),
    tree: elById('bk-tree'),
    editor: elById('bk-editor'),
    panel: elById('bk-panel'),
    msg: elById('bk-msg'),
    dialog: elById('bk-dlg-host'),
  };
}

export function bkMsg(
  text: string,
  kind?: string,
  action?: { label: string; run: () => void },
): void {
  const w = bkWin();
  const m = elById('bk-msg');
  if (!m) {
    w.toast(text, kind === 'err' ? w.ER : w.OK);
    return;
  }
  m.innerHTML = '';
  m.setAttribute('data-k', kind || '');
  m.setAttribute('role', kind === 'err' ? 'alert' : 'status');
  if (text) m.appendChild(document.createTextNode(text));
  if (action) {
    const b = document.createElement('button');
    b.className = 'btn btn-sm';
    b.type = 'button';
    b.textContent = action.label;
    b.addEventListener('click', () => {
      m.innerHTML = '';
      m.setAttribute('data-k', '');
      action.run();
    });
    m.appendChild(b);
  }
}

export function bkParseRoute(params: URLSearchParams): BookRoute | null {
  const slug = (params.get('slug') || '').trim();
  if (!slug) return null;
  const rawTab = params.get('tab') || '';
  const tab = BK_TABS.indexOf(rawTab) >= 0 ? rawTab : 'scene';
  return {
    slug,
    node: params.get('node') || undefined,
    scene: params.get('scene') || undefined,
    tab,
  };
}

export function bkSerializeRoute(r: BookRoute): string {
  let s = 'slug=' + encodeURIComponent(r.slug);
  if (r.node) s += '&node=' + encodeURIComponent(r.node);
  if (r.scene) s += '&scene=' + encodeURIComponent(r.scene);
  if (r.tab && r.tab !== 'scene') s += '&tab=' + encodeURIComponent(r.tab);
  return s;
}

export function bkOnRoute(patch: Partial<BookRoute>): void {
  const st = bkState();
  if (!st.route) return;
  Object.assign(st.route, patch);
  history.replaceState(null, '', '#book?' + bkSerializeRoute(st.route));
}

export function bkSlug(text: string): string {
  let s = String(text || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  if (!s || !/^[a-z0-9]/.test(s)) {
    let h = 5381;
    const t = String(text || 'book');
    for (let i = 0; i < t.length; i++) {
      h = ((h << 5) + h + t.charCodeAt(i)) >>> 0;
    }
    s = 'book-' + h.toString(36);
  }
  return s;
}

export function bkRelTime(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  const now = new Date();
  const pad = (x: number) => String(x).padStart(2, '0');
  const hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((today.getTime() - day.getTime()) / 86400000);
  if (diff === 0) return '今天 ' + hm;
  if (diff === 1) return '昨天 ' + hm;
  return d.getMonth() + 1 + ' 月 ' + d.getDate() + ' 日';
}

export function bkFilterBooks(list: BookItem[] | null, qRaw: string, f: string, sort: string): BookItem[] {
  const q = (qRaw || '').trim().toLowerCase();
  let out = (list || []).filter((b) => {
    if (f === 'overdue' && !(b.alerts && (b.alerts.hooks_overdue || 0) > 0)) return false;
    if (f === 'drafting' && b.status === 'locked') return false;
    if (q) {
      const t = String(b.title || '').toLowerCase();
      const s = String(b.slug || '').toLowerCase();
      if (t.indexOf(q) < 0 && s.indexOf(q) < 0) return false;
    }
    return true;
  });
  if (sort === 'chars') {
    out = out.slice().sort((a, b) => Number(b.chars || 0) - Number(a.chars || 0));
  } else if (sort === 'title') {
    out = out
      .slice()
      .sort((a, b) =>
        String(a.title || a.slug).localeCompare(String(b.title || b.slug), 'zh-CN'),
      );
  }
  return out;
}

export function bkCheckRow(level: string, title: string, detail?: string): string {
  const w = bkWin();
  const ico = level === 'ok' ? 'check' : level === 'error' ? 'error' : 'warning';
  return (
    '<div class="bk-check" data-k="' +
    level +
    '"><span class="bk-check-ico">' +
    w.I(ico) +
    '</span>' +
    '<div class="bk-check-t"><strong>' +
    w.esc(title) +
    '</strong>' +
    (detail ? '<small>' + w.esc(detail) + '</small>' : '') +
    '</div></div>'
  );
}
