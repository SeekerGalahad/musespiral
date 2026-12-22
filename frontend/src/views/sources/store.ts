/**
 * `#sources` 源中枢纯逻辑、表单校验规则与 SWR 响应式状态存储。
 */

import type { SourceEngineInfo, SourceItem, SourcesFacetsSummary } from './api';

export type SourceScope = 'all' | 'local' | 'net' | 'attention';
export type SourceAddType = 'rss' | 'radar_hub' | 'kb' | 'dir' | 'favvault_nexus';

export interface SourceTypeMeta {
  name: string;
  name2?: string;
  gets: string;
  net: boolean;
  mtype: string;
  hint: string;
}

export interface SourceFieldDef {
  k: string;
  label: string;
  req?: boolean;
  ph?: string;
  value?: string;
  ta?: boolean;
  help: string;
}

const DEFAULT_RADAR_BASE = ['http:', '', '127.0.0.1:8787'].join('/');
const DEFAULT_FAVVAULT_BASE = ['http:', '', '127.0.0.1:47615'].join('/');

export const SRC_TYPES: Record<string, SourceTypeMeta> = {
  rss: {
    name: 'RSS 订阅',
    name2: '订阅地址',
    gets: '文章链接',
    net: true,
    mtype: 'link',
    hint: '填一个 RSS 或 Atom 地址，每次刷新取回新文章的链接。',
  },
  radar_hub: {
    name: '雷达枢纽',
    gets: '开源仓库信号',
    net: false,
    mtype: 'radar_signal',
    hint: '读你本机的雷达枢纽，按筛选条件把值得关注的仓库登记成素材。',
  },
  kb: {
    name: '知识库',
    gets: '文档条目',
    net: false,
    mtype: 'text',
    hint: '把知识库目录里的文档登记成素材。正文不复制，只记引用。',
  },
  dir: {
    name: '本地目录',
    gets: '文档条目',
    net: false,
    mtype: 'text',
    hint: '扫一个本地文件夹里的 .md 文档，记成素材（只记路径，不复制正文）。',
  },
  booksource: {
    name: '书源',
    gets: '可搜索的书',
    net: true,
    mtype: 'text',
    hint: '订阅书源包后，用书名搜索、挑章节，再选章入素材库。',
  },
  web: {
    name: '网页',
    gets: '网页正文',
    net: true,
    mtype: 'text',
    hint: '粘贴网址，读完再决定存不存。不点确认就不会入库。',
  },
  favvault_nexus: {
    name: 'FavVault-Nexus',
    gets: '知识火花流',
    net: false,
    mtype: 'text',
    hint: '连接本机或 Tailscale 上的 FavVault-Nexus 知识总线，拉取当日火花入池。',
  },
};

export const SRC_ADD_TYPES: readonly SourceAddType[] = ['rss', 'radar_hub', 'kb', 'dir', 'favvault_nexus'];
export const SRC_CATALOG: readonly string[] = ['web', 'booksource', 'rss', 'radar_hub', 'kb', 'dir', 'favvault_nexus'];

export const SRC_FIELDS: Record<SourceAddType, readonly SourceFieldDef[]> = {
  rss: [
    {
      k: 'url',
      label: '订阅地址',
      req: true,
      ph: '博客的 feed 地址（https 开头）',
      help: 'RSS 或 Atom 地址。博客页面上的「订阅」链接就是它。',
    },
  ],
  radar_hub: [
    {
      k: 'base',
      label: '雷达服务地址',
      req: true,
      value: DEFAULT_RADAR_BASE,
      help: '只认本机地址（127.0.0.1 / localhost 回环），不接受外网地址。',
    },
    {
      k: 'subs',
      label: '订阅筛选',
      ta: true,
      help: '每行一条筛选条件；留空就全部拉取。',
    },
  ],
  kb: [
    {
      k: 'root',
      label: '知识库文件夹',
      req: true,
      ph: '/Users/你/Documents/notes',
      help: '填文件夹的完整路径。目录里的文档会登记成素材，正文不复制。',
    },
  ],
  dir: [
    {
      k: 'path',
      label: '本地文件夹',
      req: true,
      ph: '/Users/你/Documents/写的东西',
      help: '填文件夹的完整路径。扫描其中的 .md 文档，只记路径不复制正文。',
    },
  ],
  favvault_nexus: [
    {
      k: 'base',
      label: '服务地址',
      req: false,
      value: DEFAULT_FAVVAULT_BASE,
      help: '仅限本机回环或 Tailscale（100.64.0.0/10）地址；令牌请通过环境变量 FAVVAULT_NEXUS_TOKEN 或 ~/.config/favvault/musespiral.token 配置。',
    },
    {
      k: 'limit',
      label: '每次拉取上限',
      req: false,
      value: '20',
      help: '单次刷新拉取的火花条数（1–100，默认 20）。',
    },
  ],
};

export interface SourcesRouteState {
  legacy: boolean;
  scope: SourceScope;
  q: string;
}

const VALID_SCOPES = new Set<SourceScope>(['all', 'local', 'net', 'attention']);

export function parseSourcesHash(hash: string): SourcesRouteState {
  const raw = String(hash || '').replace(/^#/, '');
  const idx = raw.indexOf('?');
  const params = new URLSearchParams(idx >= 0 ? raw.slice(idx + 1) : '');
  const legacy = params.get('legacy_sources') === '1' || params.get('legacy_sources') === 'true';
  const sc = (params.get('scope') || '').trim() as SourceScope;
  return {
    legacy,
    scope: VALID_SCOPES.has(sc) ? sc : 'all',
    q: (params.get('q') || '').trim(),
  };
}

export function srcStatusText(s: SourceItem): string {
  if (s.enabled === false) return '已停用 · 不参与刷新';
  const h = s.health?.status || 'unknown';
  if (h === 'ok') return '正常';
  if (h === 'down') return '异常';
  return '还没验证';
}

export function srcGives(s: SourceItem): string {
  const cfg = s.config ?? {};
  const meta = SRC_TYPES[s.type];
  if (s.type === 'radar_hub') {
    const n = (s.subscriptions ?? []).length;
    return n > 0 ? `${n} 条订阅筛选` : '雷达服务';
  }
  if (s.type === 'kb') {
    const seg = cfg.root ? String(cfg.root).split('/').filter(Boolean).pop() : '';
    return seg ? `文件夹 ${seg}` : '未配置目录';
  }
  if (s.type === 'dir') {
    const seg = cfg.path ? String(cfg.path).split('/').filter(Boolean).pop() : '';
    return seg ? `文件夹 ${seg}` : '未配置目录';
  }
  if (s.type === 'rss') {
    if (cfg.url) {
      try {
        return new URL(String(cfg.url)).host;
      } catch {
        // fallback below
      }
    }
    return '订阅地址';
  }
  if (s.type === 'internal') return '文章目录';
  if (s.type === 'favvault_nexus') return '知识火花总线';
  return meta?.name || s.type;
}

export function srcInScope(s: SourceItem, scope: SourceScope): boolean {
  if (scope === 'local') return !SRC_TYPES[s.type]?.net;
  if (scope === 'net') return Boolean(SRC_TYPES[s.type]?.net);
  if (scope === 'attention') return s.health?.status === 'down' || s.enabled === false;
  return true;
}

/** 校验添加源表单字段（与后端安全约束同口径：radar_hub 只认回环地址、目录必须绝对路径）。 */
export function validateSourceField(type: SourceAddType, key: string, rawValue: string): string {
  const def = SRC_FIELDS[type]?.find((f) => f.k === key);
  if (!def) return '';
  const v = rawValue.trim();
  if (def.req && !v) return '这一项要填。';
  if (!v) return '';
  if (key === 'url' && !/^https?:\/\/[^\s]+\.[^\s]+/.test(v)) {
    return '请填完整网址，以 http 或 https 开头。';
  }
  if (key === 'base') {
    if (type === 'favvault_nexus') {
      const m = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\]|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(:\d+)?(\/|$)/.test(v);
      if (!m) return '仅限本机回环（127.0.0.1 / localhost）或 Tailscale（100.64.0.0/10）地址。';
    } else if (!/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/|$)/.test(v)) {
      return '只认本机地址：应以本机回环地址（127.0.0.1 或 localhost）开头。';
    }
  }
  if (key === 'limit' && type === 'favvault_nexus') {
    const n = Number(v);
    if (!Number.isInteger(n) || n < 1 || n > 100) return '拉取上限必须是 1 到 100 的整数。';
  }
  if ((key === 'root' || key === 'path') && !v.startsWith('/')) {
    return '请填以 / 开头的完整路径。';
  }
  return '';
}

export function isUrlQuery(q: string): boolean {
  return /^(https?:\/\/)?([\w-]+\.)+[a-z]{2,}(:\d+)?([/?#]\S*)?$/i.test(q.trim());
}

export function isSymbolOnlyQuery(q: string): boolean {
  const s = q.trim();
  return s.length > 0 && /^[\s\p{P}\p{S}]+$/u.test(s);
}

const SOURCES_REFRESH_JOBS = new Set(['ingest', 'book_fetch', 'clip', 'crawl', 'sources_verify']);

export function isSourcesRefreshJob(data: Record<string, unknown> | null | undefined): boolean {
  if (!data || typeof data !== 'object') return false;
  const nested = data.job && typeof data.job === 'object' ? (data.job as Record<string, unknown>) : null;
  const kind = String(data.kind ?? nested?.kind ?? '').trim().toLowerCase();
  return SOURCES_REFRESH_JOBS.has(kind);
}

export interface SourcesStoreSnapshot {
  sources: SourceItem[];
  sourceCounts: Record<string, number>;
  facets: SourcesFacetsSummary;
  engine: SourceEngineInfo | null;
  articlesLoaded: boolean;
  articlesCount: number;
  loading: boolean;
  error: string;
  scope: SourceScope;
  busyIds: Record<string, boolean>;
  pipelineFolded: boolean;
}

export class SourcesStore {
  private snap: SourcesStoreSnapshot = {
    sources: [],
    sourceCounts: {},
    facets: { total: 0, unread: 0, bySource: {} },
    engine: null,
    articlesLoaded: false,
    articlesCount: 0,
    loading: false,
    error: '',
    scope: 'all',
    busyIds: {},
    pipelineFolded: false,
  };

  private listeners = new Set<() => void>();
  private swrTs = 0;

  getSnapshot(): SourcesStoreSnapshot {
    return this.snap;
  }

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private emit(): void {
    for (const fn of this.listeners) fn();
  }

  patch(partial: Partial<SourcesStoreSnapshot>): void {
    this.snap = { ...this.snap, ...partial };
    this.emit();
  }

  setBusy(id: string, on: boolean): void {
    const next = { ...this.snap.busyIds };
    if (on) next[id] = true;
    else delete next[id];
    this.patch({ busyIds: next });
  }

  isFresh(ttlMs = 15_000): boolean {
    return this.swrTs > 0 && Date.now() - this.swrTs < ttlMs;
  }

  markFresh(): void {
    this.swrTs = Date.now();
  }

  invalidate(): void {
    this.swrTs = 0;
  }
}
