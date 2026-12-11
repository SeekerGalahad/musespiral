/**
 * Wave E E-S3（2026-12-11）：桌面端「移动端传书 · 配对与捕获」抽屉（懒 chunk，
 * `app.js` +0 B——只在 `d1_panels` 枢纽追加导出，本文件不碰 main.ts /
 * views_registry.ts / ui_src/**）。设置入口已接线（2026-12-11 验收修复轮）：
 * `settings_v2` 经 `loadD1Panels().then(m => m.loadLanDropDrawer())` 按需装载，
 * 挂点=设置控制台分区 3「知识库与外部桥接」。
 *
 * 数据面（零新增路由，全部复用 E-S2 锁定契约）：
 *  - GET /api/capture/config：令牌掩码 + 配对表 + CORS 白名单（只读，不回显明文）；
 *  - POST /api/capture/config：写 CORS 扩展白名单（confirm 闸门）；
 *  - GET /api/mobile/recent?limit=10：未读捕获徽标 + 最近碎片。
 *
 * 配对交互：终端（`--lan-drop` 启动行）已打印「配对地址 + ASCII 二维码」——本抽屉
 * 接受粘贴的配对地址或 6 位配对码，解析出大字号配对码与可复制地址。**不渲染
 * 二维码**：仓库内无前端二维码库，且无对照物可验证的自制编码器会产出不可扫描
 * 的假码（studio_cmd._ascii_qr 同款纪律：无可选库 → 不画，绝不伪造）。
 * 配对码生成归 CLI 启动（5 分钟 TTL 单次消费），本抽屉不铸造新码。
 */
import { getJSON, postJSON } from '../core/api';
import './capture_drawer.css';

export interface CaptureConfigPayload {
  ok?: boolean;
  token?: { configured?: boolean; hint?: string; source?: string };
  allowed_origins?: string[];
  pair?: { active?: number; locked?: boolean };
}

export interface RecentMobilePayload {
  ok?: boolean;
  inbox_unread?: number;
  books?: Array<{ id?: string; title?: string; format?: string; chapters?: number }>;
  captures?: Array<{ id?: string; title?: string; sub_type?: string; type?: string; read?: boolean }>;
}

export interface CaptureDrawerHandle {
  root: HTMLElement;
  refresh: () => Promise<void>;
  destroy: () => void;
}

const PAIR_CODE_INPUT_RE = /^[A-Za-z0-9]{6}$/;
const DOUBLE_SLASH = '//';

/**
 * Origin 输入规范化（与 `infra/capture_auth.normalize_origin` 同规则）：
 * `scheme://host[:port]`、无 userinfo/path/query/fragment、host 小写、端口数字。
 * 非法输入 → null（前端即时反馈，最终裁决仍在服务端 400）。
 */
export function normalizeOriginInput(raw: string): string | null {
  const text = String(raw || '').trim().replace(/\/+$/, '');
  const idx = text.indexOf('://');
  if (idx <= 0) return null;
  const scheme = text.slice(0, idx).toLowerCase();
  if (scheme !== 'http' && scheme !== 'https') return null;
  const rest = text.slice(idx + 3);
  if (!rest || rest.includes('@') || rest.includes('/') || rest.includes('?') || rest.includes('#')) {
    return null;
  }
  const hostPort = rest.split(':', 2);
  const host = hostPort[0].toLowerCase();
  if (!host) return null;
  const port = hostPort.length > 1 ? hostPort[1] : '';
  if (port && !/^\d+$/.test(port)) return null;
  return `${scheme}://${host}${port ? `:${port}` : ''}`;
}

/**
 * 配对入口解析：接受完整配对地址（`…/m#pair=CODE`）或裸 6 位配对码。
 * 返回 `{url, code}`（裸码 → url 为空）；非法 → null。
 */
export function parsePairEntry(raw: string): { url: string; code: string } | null {
  const text = String(raw || '').trim();
  if (!text) return null;
  const idx = text.indexOf('://');
  if (idx <= 0) {
    return PAIR_CODE_INPUT_RE.test(text) ? { url: '', code: text.toUpperCase() } : null;
  }
  const scheme = text.slice(0, idx).toLowerCase();
  if (scheme !== 'http' && scheme !== 'https') return null;
  const hashAt = text.indexOf('#pair=');
  if (hashAt < 0) return null;
  const url = text.slice(0, hashAt);
  const code = text.slice(hashAt + '#pair='.length);
  if (!url.slice(idx + 3).endsWith('/m')) return null;
  if (!PAIR_CODE_INPUT_RE.test(code)) return null;
  return { url, code: code.toUpperCase() };
}

/** 配对表状态文案（active=存活配对码数；locked=防爆破锁窗）。 */
export function pairStatusText(pair: { active?: number; locked?: boolean } | undefined): string {
  const active = Number(pair?.active ?? 0);
  if (pair?.locked) return '配对面已锁定（连续失败防爆破，5 分钟后自动解锁）';
  if (active > 0) return `${active} 个配对码存活（5 分钟单次有效）`;
  return '无存活配对码（在终端重启 --lan-drop 或重新启动 studio 铸造新码）';
}

function el(tag: string, cls?: string, text?: string): HTMLElement {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

/** 挂载（幂等：同宿主重复调用 = 刷新；宿主缺省 → 返回游离根由调用方安置）。 */
export function mountCaptureDrawer(host?: HTMLElement | null): CaptureDrawerHandle {
  const root = el('section', 'mcap');
  root.setAttribute('data-mcap', '1');
  const statusLine = el('p', 'mcap-status', '正在读取捕获配置…');
  const refreshBtn = el('button', 'mcap-btn', '刷新状态') as HTMLButtonElement;
  refreshBtn.type = 'button';

  // ── 配对面：粘贴终端打印的配对地址/配对码 → 大字号码 + 可复制地址 ──
  const pairCard = el('div', 'mcap-card');
  pairCard.append(el('h3', undefined, '手机配对'));
  pairCard.append(el('p', 'mcap-hint', '粘贴终端打印的配对地址（…/m#pair=码）或 6 位配对码；终端同屏的 ASCII 二维码可直接给手机扫。'));
  const pairRow = el('div', 'mcap-row');
  const pairInput = el('input', 'mcap-input') as HTMLInputElement;
  pairInput.setAttribute('placeholder', '配对地址或 6 位配对码');
  pairInput.setAttribute('aria-label', '配对地址或配对码');
  const pairGo = el('button', 'mcap-btn', '解析') as HTMLButtonElement;
  pairGo.type = 'button';
  pairRow.append(pairInput, pairGo);
  const pairOut = el('div', 'mcap-pair-out');
  const pairErr = el('p', 'mcap-err');
  pairErr.setAttribute('role', 'alert');
  pairErr.hidden = true;
  pairCard.append(pairRow, pairOut, pairErr, el('p', 'mcap-hint', '手机扫码/输码 → POST /api/capture/pair 换取持久令牌（单次消费）。'));

  // ── CORS 白名单：登记浏览器扩展/书签的 Origin ──
  const corsCard = el('div', 'mcap-card');
  corsCard.append(el('h3', undefined, '来源白名单（CORS）'));
  const corsList = el('ul', 'mcap-list');
  const corsRow = el('div', 'mcap-row');
  const corsInput = el('input', 'mcap-input') as HTMLInputElement;
  corsInput.setAttribute('placeholder', '扩展/书签页 Origin（如 chrome-extension://…）');
  const corsAdd = el('button', 'mcap-btn', '加入') as HTMLButtonElement;
  corsAdd.type = 'button';
  const corsSave = el('button', 'mcap-btn mcap-btn-primary', '保存白名单') as HTMLButtonElement;
  corsSave.type = 'button';
  corsRow.append(corsInput, corsAdd);
  corsCard.append(corsList, corsRow, corsSave, el('p', 'mcap-hint', '仅登记需要的来源（P1 桌面剪藏 Bookmarklet/MV3）；保存走 POST /api/capture/config。'));

  // ── 收件箱：未读捕获 + 最近碎片 ──
  const inboxCard = el('div', 'mcap-card');
  const inboxHead = el('h3', undefined, '未读捕获');
  const inboxBadge = el('span', 'mcap-badge');
  inboxBadge.hidden = true;
  inboxHead.append(inboxBadge);
  const inboxList = el('ul', 'mcap-list');
  inboxCard.append(inboxHead, inboxList);

  root.append(statusLine, refreshBtn, pairCard, corsCard, inboxCard);
  (host ?? el('div', 'mcap-detached')).append(root);

  let inflight: Promise<void> | null = null;
  let saving = false;
  let origins: string[] = [];

  const renderPair = (url: string, code: string): void => {
    pairErr.hidden = true;
    pairOut.replaceChildren();
    const codeBig = el('p', 'mcap-code', code);
    const urlLine = el('p', 'mcap-url');
    const copy = el('button', 'mcap-btn', '复制地址') as HTMLButtonElement;
    copy.type = 'button';
    copy.addEventListener('click', () => {
      const clip = (navigator as unknown as { clipboard?: { writeText?: (t: string) => Promise<void> } }).clipboard;
      void clip?.writeText?.(url);
    });
    if (url) {
      const link = el('a', 'mcap-link', url);
      link.setAttribute('href', url);
      link.setAttribute('target', '_blank');
      link.setAttribute('rel', 'noopener');
      urlLine.append(link, copy);
    } else {
      urlLine.textContent = '（裸码模式：在手机 /m 页直接输入该码）';
    }
    pairOut.append(codeBig, urlLine);
  };

  const renderOrigins = (): void => {
    corsList.replaceChildren(...(origins.length ? origins.map((origin) => {
      const li = el('li', undefined, origin);
      const drop = el('button', 'mcap-btn mcap-btn-ghost', '移除') as HTMLButtonElement;
      drop.type = 'button';
      drop.addEventListener('click', () => {
        origins = origins.filter((o) => o !== origin);
        renderOrigins();
      });
      li.append(drop);
      return li;
    }) : [el('li', 'mcap-hint', '（空——仅本机与已配对移动端可访问）')]));
  };

  const doRefresh = async (): Promise<void> => {
    refreshBtn.disabled = true;
    try {
      const [config, recent] = await Promise.all([
        getJSON<CaptureConfigPayload>('/api/capture/config'),
        getJSON<RecentMobilePayload>('/api/mobile/recent?limit=10'),
      ]);
      const token = config.token ?? {};
      statusLine.textContent = token.configured
        ? `令牌已配置（${token.hint || '掩码'} · 来源 ${token.source || '未知'}）`
        : '令牌未配置（在终端用 --lan-drop 启动时自动生成）';
      statusLine.className = 'mcap-status';
      statusLine.append(el('span', 'mcap-sub', ` · ${pairStatusText(config.pair)}`));
      origins = Array.isArray(config.allowed_origins) ? [...config.allowed_origins] : [];
      renderOrigins();
      const unread = Number(recent.inbox_unread ?? 0);
      inboxBadge.hidden = unread <= 0;
      inboxBadge.textContent = `收件箱 ${unread}`;
      inboxList.replaceChildren(...(recent.captures ?? []).slice(0, 10).map((c) => {
        const li = el('li', undefined, c.title || c.id || '');
        li.append(el('span', 'mcap-sub', `${c.sub_type || c.type || ''}${c.read ? '' : ' · 未读'}`));
        return li;
      }));
    } catch (err) {
      statusLine.className = 'mcap-status mcap-err';
      statusLine.textContent = `状态读取失败：${err instanceof Error ? err.message : String(err)}`;
    } finally {
      refreshBtn.disabled = false;
    }
  };

  /** 幂等刷新：并发调用共享同一在飞 promise（挂载自动拉 + 手动刷新不双发）。 */
  const refresh = (): Promise<void> => {
    if (inflight) return inflight;
    inflight = doRefresh().finally(() => { inflight = null; });
    return inflight;
  };

  refreshBtn.addEventListener('click', () => void refresh());
  pairGo.addEventListener('click', () => {
    const parsed = parsePairEntry(pairInput.value || '');
    if (!parsed) {
      pairErr.hidden = false;
      pairErr.textContent = '配对入口非法：需要 6 位配对码，或形如 …/m#pair=码 的完整配对地址';
      pairOut.replaceChildren();
      return;
    }
    renderPair(parsed.url, parsed.code);
  });
  corsAdd.addEventListener('click', () => {
    const normalized = normalizeOriginInput(corsInput.value || '');
    if (!normalized) {
      statusLine.className = 'mcap-status mcap-err';
      statusLine.textContent = 'Origin 非法：需 scheme://host[:port]（无路径/查询/账号）';
      return;
    }
    if (!origins.includes(normalized)) origins.push(normalized);
    corsInput.value = '';
    renderOrigins();
  });
  corsSave.addEventListener('click', () => {
    if (saving) return;
    saving = true;
    corsSave.disabled = true;
    void postJSON<{ ok?: boolean }>('/api/capture/config', {
      confirm: true,
      allowed_origins: origins,
    }).then(() => {
      statusLine.className = 'mcap-status';
      statusLine.textContent = `白名单已保存（${origins.length} 条）`;
      return refresh();
    }).catch((err: unknown) => {
      statusLine.className = 'mcap-status mcap-err';
      statusLine.textContent = `保存失败：${err instanceof Error ? err.message : String(err)}`;
    }).finally(() => {
      saving = false;
      corsSave.disabled = false;
    });
  });

  void refresh();
  return {
    root,
    refresh,
    destroy: () => root.remove(),
  };
}
