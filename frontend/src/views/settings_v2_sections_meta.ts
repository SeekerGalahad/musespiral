/**
 * Studio 2.0 Phase 1 · 分区 4–6 渲染体（Lane 2 / S3，正典 §4.2-3）。
 *
 *  - publish（4）发布通道与图床：`GET /api/health` 三态灯（凭证/四平台/图床/磁盘）；
 *  - maintain（5）数据维护与灾备：**Wave D-1「Git 灾备」宿主无损承接**
 *    （`#backup-host` 租约由调用方移入）+ 重建向量索引；
 *  - appearance（6）外观与快捷键：亮/暗/跟随系统三态 + 快捷键速查。
 *
 * 与 `settings_v2_sections` 拆开的理由同 `ai`/`ai_tabs`：单文件行数门。
 */
import { btn, el, msgOf } from './settings_v2_dom';
import type { TabEnv } from './settings_v2_contract';
import {
  SHORTCUTS,
  THEMES,
  applyThemeChoice,
  healthLights,
  normalizeTheme,
  type HealthView,
  type ThemeId,
} from './settings_v2_model';

export interface MetaEnv extends TabEnv {
  /** 发布分区三态灯的数据面（懒取，失败即 null → 灯全灰并提示读取失败）。 */
  health(): HealthView | null;
  /** 承接经典 Wave D-1 宿主（`#backup-host`）；租约由调用方统一释放。 */
  adopt(id: string): HTMLElement;
}

const head = (body: HTMLElement, title: string, note?: string): void => {
  body.append(el('h3', 'ms-set2-h', title));
  if (note) body.append(el('p', 'ms-set2-note', note));
};

// ── 分区 4：发布通道与图床 ──────────────────────────────────────────

export function renderPublishSection(body: HTMLElement, env: MetaEnv): void {
  head(body, '发布通道三态',
    '只显示布尔与名称：凭证数量、登录态、图床主机名——任何 secret 值都不进页面。');
  const table = el('table', 'ms-set2-table');
  const trh = el('tr');
  for (const h of ['通道', '状态', '说明']) trh.append(el('th', 'nowrap', h));
  table.append(trh);
  for (const light of healthLights(env.health())) {
    const tr = el('tr');
    const dot = el('span',
      `health-dot ${light.state === 'ok' ? 'ok' : light.state === 'err' ? 'down' : 'unknown'}`);
    const statusCell = el('td', 'nowrap');
    const statusWrap = el('span', 'ms-set2-status');
    statusWrap.append(dot, el('span', 'nowrap', light.state));
    statusCell.append(statusWrap);
    tr.append(el('td', 'nowrap', light.label), statusCell, el('td', 'nowrap ms-set2-url', light.detail));
    table.append(tr);
  }
  body.append(table);
  body.append(el('p', 'ms-set2-note',
    '登录态失效请到 CLI 重新登录（凭证永不回显）；图床默认 local 时产物存本地。'));
}

// ── 分区 5：数据维护与灾备 ──────────────────────────────────────────

export function renderMaintainSection(body: HTMLElement, env: MetaEnv): void {
  head(body, 'Git 版本灾备',
    '提交本地文本快照、可选推远端；绝不改你的原稿，只做版本留痕。');
  const backupHost = env.adopt('backup-host');
  body.append(backupHost);
  void env.ctx.loaders.backupBadge()
    .then((mod) => {
      if (env.isClosed() || !backupHost.isConnected) return;
      if (backupHost.childNodes.length) return; // 已有挂载内容不重复挂
      mod.mountBackupBadge(backupHost);
    })
    .catch((err: unknown) => env.ctx.toast(`灾备面板装载失败：${msgOf(err)}`, 'err'));

  head(body, '向量索引（本机 embedding）', String(env.payload()?.embedding?.install_hint ?? ''));
  const row = el('div', 'ms-set2-row');
  const rebuild = btn('btn btn-primary', '重建向量索引');
  const status = el('span', 'ms-set2-note', '');
  rebuild.addEventListener('click', () => {
    rebuild.disabled = true;
    status.textContent = '正在重建…';
    void env.ctx.api.postJSON<Record<string, unknown>>('/api/materials/reindex', { confirm: true })
      .then((out) => {
        status.textContent =
          `重建完成：新嵌入 ${Number(out.indexed ?? 0)} 条 · 未变 ${Number(out.skipped_unchanged ?? 0)} 条`;
        env.ctx.toast('向量索引已重建', 'ok');
      })
      .catch((err: unknown) => {
        status.textContent = msgOf(err);
        env.ctx.toast(`重建失败：${msgOf(err)}`, 'err');
      })
      .finally(() => {
        if (!env.isClosed()) rebuild.disabled = false;
      });
  });
  row.append(rebuild, status);
  body.append(row);
  body.append(el('p', 'ms-set2-note',
    '索引是派生数据：删了可重建（重建会重新计算本机 embedding），素材与文稿永不受影响。'));
}

// ── 分区 6：外观与快捷键 ────────────────────────────────────────────

export function renderAppearanceSection(body: HTMLElement, _env: MetaEnv): void {
  head(body, '主题', '三态：浅色 / 深色 / 跟随系统。与顶栏主题按钮同一存储键，切换即时生效。');
  const chips = el('div', 'chips ms-set2-themes');
  const current = normalizeTheme(
    typeof document !== 'undefined' ? document.documentElement.getAttribute('data-theme') : 'auto',
  );
  const buttons = new Map<ThemeId, HTMLButtonElement>();
  for (const theme of THEMES) {
    const chip = btn('chip' + (theme.id === current ? ' is-active' : ''), theme.label);
    chip.setAttribute('data-ms-set2-theme', theme.id);
    chip.addEventListener('click', () => {
      applyThemeChoice(theme.id, typeof document !== 'undefined' ? document : null,
        typeof localStorage !== 'undefined' ? localStorage : null);
      for (const [tid, b] of buttons) b.className = 'chip' + (tid === theme.id ? ' is-active' : '');
    });
    buttons.set(theme.id, chip);
    chips.append(chip);
  }
  body.append(chips);

  head(body, '键盘快捷键速查', '不新增键位，只把既有绑定列成可发现的一张表。');
  const table = el('table', 'ms-set2-table');
  const trh = el('tr');
  for (const h of ['按键', '作用']) trh.append(el('th', 'nowrap', h));
  table.append(trh);
  for (const [keys, desc] of SHORTCUTS) {
    const tr = el('tr');
    const td = el('td', 'nowrap');
    td.append(el('kbd', '', keys));
    tr.append(td, el('td', '', desc));
    table.append(tr);
  }
  body.append(table);
}
