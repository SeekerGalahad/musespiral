/**
 * `#article` 纯函数与常量（ENG-03 Slice 3，自 ui_src/views/article.js 迁出）。
 */

export const LIVE_CSS =
  'body{margin:0;padding:24px 20px;font:15px/1.85 -apple-system,"PingFang SC",sans-serif;color:#1a1a1a;word-break:break-word}'
  + 'h1,h2,h3{line-height:1.35;margin:1.2em 0 .5em}h1{font-size:22px}h2{font-size:19px}h3{font-size:17px}'
  + 'img{max-width:100%}a{color:#c0392b}pre{background:#f4f4f2;padding:10px;border-radius:6px;overflow:auto;font:13px/1.6 Menlo,monospace}'
  + 'code{background:#f4f4f2;padding:1px 5px}blockquote{margin:1em 0;padding:2px 14px;border-left:3px solid #c0392b;color:#555}';

export const LIVE_CSS_DARK =
  'body{background:#211f1e;color:#e6e2dc}a{color:#e8604f}pre,code{background:#262423}blockquote{border-left-color:#e8604f;color:#a09a92}';

export const EDLH = 20;
export const EDPT = 12;
export const PVS = 'p,h1,h2,h3,h4,pre,blockquote,ul,figure';

export const ST4: Record<string, { c: string; t: string }> = {
  saved: { c: 'done', t: '已保存' },
  saving: { c: 'warn', t: '保存中…' },
  dirty: { c: 'queued', t: '有未保存修改' },
  failed: { c: 'fail', t: '保存失败' },
};

export const RENDER_RE = /渲染|外链|外域|协议|宽高比|禁止标签|mermaid|LaTeX|图片来源/;

export const VALID_TABS = [
  'edit', 'variants', 'checks', 'preview', 'review',
  'versions', 'actions', 'editorial', 'multimodal',
];

export interface ArticleLegacyWindow {
  state: Record<string, any>;
  EA: HTMLTextAreaElement | null;
  HL: HTMLElement | null;
  LF: HTMLIFrameElement | null;
  AB: HTMLElement | null;
  AA: HTMLButtonElement | null;
  PB: HTMLButtonElement | null;
  EG: HTMLElement | null;
  ES: HTMLButtonElement | null;
  BANCHOR: RegExp;
  MVID_OPEN: RegExp;
  PN: Record<string, string>;
  MG_COVER: Record<string, [number, number, string, string]>;
  MG?: { mountDrawer: (opts: Record<string, any>) => void };
  VAPI?: Record<string, any>;
  jobsPoll?: ReturnType<typeof setInterval> | null;
  __mdpubArtApply?: Record<string, any>;
  __mdpubEditor?: { article?: string; activate?: (el: HTMLTextAreaElement) => void; cm?: any };
  __mdpubTts?: { boot?: () => void };
  __mdpubVersions?: { boot?: () => void };
  __ms?: {
    dirty?: { register: (key: string, entry: Record<string, any>) => void };
    drafts?: { flushSync?: (key: string) => void };
  };
  __msDist?: {
    workbench?: {
      openArticle: (path: string, body: string) => void;
      applyAnnotationSuggestion: (ann: any) => Promise<boolean>;
      lastSyncedBody?: string;
      getShell: () => { getValue: () => string; onChange?: (cb: (t: string) => void) => void } | null;
      mount: (host: HTMLElement, body: string, opts: Record<string, any>) => Promise<any>;
    };
    loadMultimodalPanel?: () => Promise<any>;
  };
  esc: (v: unknown) => string;
  I: (name: string) => string;
  dirOf: (p: string) => string;
  mdToHtml: (md: string, dir: string) => string;
  htmlPath: (p: string) => string;
  reviewPath: (p: string, note: string) => string;
  variantFile: (article: string, code: string) => string;
  detailTitle: (p: string) => string;
  themeDark: () => boolean;
  toast: (msg: string, kind?: string, action?: { label: string; fn: () => void }) => void;
  askConfirm: (opts: Record<string, any>) => Promise<boolean>;
  getJSON: (url: string) => Promise<any>;
  postJSON: (url: string, body: Record<string, any>) => Promise<any>;
  waitForJob: (id: string) => Promise<any>;
  trackJob: (id: string) => Promise<any>;
  refreshJobs: () => Promise<void>;
  jobsPollStop: () => void;
  refreshArticleState: () => Promise<void>;
  loadArticles: (force?: boolean) => Promise<void>;
  loadPlatforms: (force?: boolean) => Promise<void>;
  loadDetail: (path: string, force?: boolean) => Promise<any>;
  handleAdapt: (platform: string, btn: HTMLElement | null) => Promise<void>;
  handlePack: (platform: string, variant: string | null, btn: HTMLElement | null) => Promise<void>;
  handlePublish: (btn: HTMLElement | null) => Promise<void>;
  handleBatch: (btn: HTMLElement | null) => Promise<void>;
  handleMarkReviewed: () => Promise<void>;
  renderSys: () => void;
  renderHl: (sel?: any) => void;
  hideBubble: () => void;
  pPaint: () => void;
  cpFire: (act: string) => void;
  viewRepaint: (view: string) => Promise<void> | undefined;
  mgLoad: () => Promise<void>;
  closeDlg: (id: string) => void;
  bindEditorRefs?: () => void;
  mountChrome?: () => void;
  __loadScript: (src: string) => Promise<void>;
}

export function artWin(): ArticleLegacyWindow {
  return window as unknown as ArticleLegacyWindow;
}

export function elById<T extends HTMLElement = HTMLElement>(id: string): T | null {
  return document.getElementById(id) as T | null;
}

export function getApplySession(): Record<string, any> {
  const w = artWin();
  if (!w.__mdpubArtApply) w.__mdpubArtApply = {};
  return w.__mdpubArtApply;
}

export function sbsEsc(s: unknown): string {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' } as Record<string, string>)[c]
  ));
}

export function mdBlocks(md: string, bAnchor: RegExp, mvidOpen: RegExp): Array<[number, number]> {
  const ls = String(md).replace(/\r/g, '').split('\n');
  const o: Array<[number, number]> = [];
  let ps = -1;
  let as = -1;
  let i = 0;
  const cp = (end: number) => {
    if (ps >= 0) o.push([ps, end]);
    ps = -1;
  };
  while (i < ls.length) {
    const L = ls[i];
    if (bAnchor.test(L)) {
      if (as < 0 && ps < 0) as = i;
      i++;
      continue;
    }
    if (mvidOpen.test(L)) {
      cp(i);
      const va = as >= 0 ? as : i;
      let j = i + 1;
      while (j < ls.length && !/^:::[ \t]*$/.test(ls[j])) j++;
      o.push([va, Math.min(j + 1, ls.length)]);
      as = -1;
      i = Math.min(j + 1, ls.length);
      continue;
    }
    if (/^```/.test(L)) {
      cp(i);
      const a = as >= 0 ? as : i;
      let j = i + 1;
      while (j < ls.length && !/^```/.test(ls[j])) j++;
      o.push([a, Math.min(j + 1, ls.length)]);
      as = -1;
      i = Math.min(j + 1, ls.length);
      continue;
    }
    if (/^(#{1,4})\s+/.test(L)) {
      cp(i);
      o.push([as >= 0 ? as : i, i + 1]);
      as = -1;
      i++;
      continue;
    }
    if (/^>\s?/.test(L)) {
      cp(i);
      const q = as >= 0 ? as : i;
      while (i < ls.length && /^>\s?/.test(ls[i])) i++;
      o.push([q, i]);
      as = -1;
      continue;
    }
    if (/^\s*(?:[-*]|\d+\.)\s+/.test(L)) {
      cp(i);
      const u = as >= 0 ? as : i;
      while (i < ls.length && /^\s*(?:[-*]|\d+\.)\s+/.test(ls[i])) i++;
      o.push([u, i]);
      as = -1;
      continue;
    }
    if (!L.trim()) {
      cp(i);
      i++;
      continue;
    }
    if (ps < 0) ps = as >= 0 ? as : i;
    as = -1;
    i++;
  }
  cp(ls.length);
  return o;
}

export function fixCmd(m: string): string {
  if (/摘要/.test(m)) return 'musespiral digest <文章>';
  if (/主题/.test(m)) return 'musespiral theme list';
  return 'musespiral check --render <文章>';
}

export function pubGaps(detail: Record<string, any> | null, credsOK: boolean | null): number {
  const d = detail || {};
  let n = 0;
  if (!(d.meta && d.meta.cover)) n++;
  if (Array.isArray(d.checks) && d.checks.some((x: any) => (x.level || x[0]) === 'FAIL')) n++;
  if (credsOK === false) n++;
  return n;
}

export function variantLocal(t: string): { title: string; chars: number; ok: boolean; msg: string } {
  const n = t.replace(/\s+/g, '').length;
  const m = t.match(/^#\s+(.+)$/m);
  const h = m ? m[1].trim() : '';
  if (!h) return { title: '', chars: n, ok: false, msg: '无 # 一级标题' };
  if (n < 30) return { title: h, chars: n, ok: false, msg: `正文过短（${n} 字）` };
  return { title: h, chars: n, ok: true, msg: '本地校验通过' };
}

export function sbsOptions(platforms: Array<any>, packs: Record<string, boolean> | null): string {
  const map = packs || {};
  return (Array.isArray(platforms) ? platforms : []).map((p) => {
    const code = String((p && p.code) || p || '');
    const name = String((p && p.name) || code || '');
    const has = map[code] === true;
    return `<option value="${sbsEsc(code)}">${sbsEsc(name)}（${sbsEsc(code)}）${has ? ' ✓' : ''}</option>`;
  }).join('');
}

export function sbsMeta(payload: Record<string, any> | null): string {
  if (!payload) return '';
  const bits: string[] = [];
  if (payload.title) bits.push(`<span class="tag">标题 ${sbsEsc(payload.title)}</span>`);
  if (payload.desc) bits.push(`<span class="tag">描述 ${sbsEsc(payload.desc)}</span>`);
  if (Array.isArray(payload.tags) && payload.tags.length) {
    bits.push(`<span class="tag accent">${payload.tags.map((t: any) => `#${sbsEsc(t)}`).join(' ')}</span>`);
  }
  return bits.length ? `<div class="sbs-meta">${bits.join('')}</div>` : '';
}

export function sbsBytes(n: number): string {
  const v = +n || 0;
  if (v < 1048576) return `${Math.round(v / 1024)} KB`;
  return `${(v / 1048576).toFixed(1)} MB`;
}

export function sbsMedia(media: Array<any> | null): string {
  return (Array.isArray(media) ? media : [])
    .map((x) => `<span class="tag">📦 ${sbsEsc(x.file)} · ${sbsBytes(x.bytes)}</span>`)
    .join('');
}

export function sbsEmptyNote(note?: string): string {
  return `<div class="empty sbs-empty"><div class="empty-title">尚未适配</div><div class="empty-text">${sbsEsc(note || '该平台还没有物料包——在「操作」页「生成物料包」后回来看并排对照。')}</div></div>`;
}
