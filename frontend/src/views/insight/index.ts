/**
 * `#insight`（洞察）现代化 TypeScript 入口视图。
 *
 * Strangler Fig 接管契约：
 * - 非破坏式隐藏 `#view-insight` 旧壳子节点（`.ms-ins2-legacy-hidden`），`destroy()` 完整还原；
 * - 原生渲染选题雷达行「⚡ 极速启动」与「🧺 入篮」按钮，彻底消除 `quickstart.js` 与
 *   `insight_radar_tray.ts` 两个 `MutationObserver`；
 * - 使用 `GET /api/materials?limit=200&slim=1` 替代全量素材拉取；
 * - 按需挂载 `loadFeedbackPanel()`（受众反馈导入）与 `loadAttributionPanel()`（发布归因）；
 * - 支持 SSE 300ms 防抖与隐藏态 dirty 标记，保留 `?legacy_insight=1` 一键回退。
 */

import './insight.css';
import { escHtml, showToast } from '../../core/dom';
import * as sse from '../../core/sse';
import { stagingTray } from '../../core/staging_tray';
import { loadFeedbackPanel, viewRegistry } from '../views_registry';
import {
  defaultInsightApi,
  type InsightApiClient,
  type InsightArticleItem,
  type InsightHealthPayload,
  type InsightJobItem,
  type InsightMaterialItem,
  type InsightPlatformItem,
  type InsightSourceItem,
  type InsightStatsPayload,
  type RadarCandidate,
  type RadarSnapshot,
  type WritingStatsPayload,
} from './api';
import { openQuickstartModal } from './quickstart_modal';
import {
  buildAiUsage,
  buildComposeActivity,
  buildIdeaFunnel,
  buildInsightHash,
  buildPublishTrend,
  buildScoreDistribution,
  buildSourceContrib,
  buildStatsBuckets,
  buildStatsTrendSvg,
  buildWritingBarsSvg,
  countPendingArticles,
  parseInsightHash,
  PLATFORM_NAMES,
  safeExternalUrl,
  type InsightRange,
  type StatsGranularity,
} from './store';

const SSE_INSIGHT_KINDS = new Set([
  'publish',
  'sync_stats',
  'compose_generate',
  'ingest',
  'topic_radar',
  'pipeline',
]);

const RADAR_KIND_COLORS: Record<string, string> = {
  radar: 'var(--viz-1,#2c5f8a)',
  kb: 'var(--viz-5,#5d6d7e)',
  star: 'var(--jade,#2f9e6e)',
};

const COOKIE_PLATFORMS: Array<[string, string]> = [
  ['channels', '视频号'],
  ['douyin', '抖音'],
  ['xhs', '小红书'],
  ['kuaishou', '快手'],
];

export interface InsightViewController {
  refresh(force?: boolean): Promise<void>;
  destroy(): void;
}

let activeController: InsightViewController | null = null;

function readRootParam(): string {
  if (typeof window === 'undefined') return '';
  return new URLSearchParams(window.location.search).get('root') || '';
}

export function mountInsightView(
  api: InsightApiClient = defaultInsightApi,
): InsightViewController | null {
  if (typeof document === 'undefined') return null;
  const host = document.getElementById('view-insight');
  if (!host) return null;

  if (activeController) {
    void activeController.refresh(false);
    return activeController;
  }

  // 非破坏式隐藏旧壳子节点（保留背景氛围层 .amb）
  const legacyHidden: HTMLElement[] = [];
  for (const child of Array.from(host.children)) {
    const el = child as HTMLElement;
    if (el.classList.contains('amb') || el.classList.contains('ms-ins2')) continue;
    el.classList.add('ms-ins2-legacy-hidden');
    legacyHidden.push(el);
  }

  const root = document.createElement('div');
  root.className = 'ms-ins2';
  root.innerHTML = `
    <div class="ms-ins2-head">
      <div>
        <h1 class="ms-ins2-title">洞察</h1>
        <p class="ms-ins2-sub">什么在变好：创意漏斗 · 源贡献 · 创作节奏 · AI 用量</p>
      </div>
      <div class="chips" data-ins-range aria-label="时间范围">
        <button class="chip is-active" type="button" data-irange="30">30 天</button>
        <button class="chip" type="button" data-irange="90">90 天</button>
      </div>
    </div>

    <div class="ms-ins2-card">
      <div class="ms-ins2-card-head">
        <h3 class="ms-ins2-card-title">选题雷达</h3>
        <div style="display:flex;gap:8px;align-items:center">
          <button class="btn" type="button" data-ins-fb-btn>导入受众反馈</button>
          <button class="btn btn-ghost" type="button" data-ins-radar-hint>重新生成</button>
        </div>
      </div>
      <div data-ins-fb-panel hidden></div>
      <div data-ins-radar-body><p class="action-hint">加载选题雷达中…</p></div>
    </div>

    <div class="ms-ins2-card">
      <div class="ms-ins2-card-head">
        <h3 class="ms-ins2-card-title">写作约束治理</h3>
        <button class="btn btn-ghost btn-sm" type="button" data-ins-fb-btn style="min-height:28px">导入受众反馈</button>
      </div>
      <div data-ins-constraints-host><p class="action-hint">加载写作约束中…</p></div>
    </div>

    <div class="ms-ins2-tiles" data-ins-tiles></div>

    <div class="ms-ins2-card">
      <h3 class="ms-ins2-card-title">创意漏斗</h3>
      <div class="ms-ins2-funnel" data-ins-funnel aria-label="创意漏斗"></div>
    </div>

    <div class="ms-ins2-grid">
      <div class="ms-ins2-col">
        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title" data-ins-trend-title>发布趋势（近 30 天）</h3>
          <div class="ms-ins2-trend" data-ins-trend></div>
          <div class="ms-ins2-trend-x"><span data-ins-trend-from>30 天前</span><span>今天</span></div>
        </div>

        <div class="ms-ins2-card">
          <div class="ms-ins2-card-head">
            <h3 class="ms-ins2-card-title">阅读趋势</h3>
            <div class="chips" data-ins-srange aria-label="趋势粒度">
              <button class="chip is-active" type="button" data-srange="week">按周</button>
              <button class="chip" type="button" data-srange="month">按月</button>
            </div>
          </div>
          <div class="stats-trend" data-ins-stats-trend></div>
          <p class="action-hint" data-ins-stats-note></p>
        </div>

        <div class="ms-ins2-card">
          <div class="ms-ins2-card-head">
            <h3 class="ms-ins2-card-title">写作节奏</h3>
            <span class="streak-badge" data-ins-writing-streak role="status" aria-live="polite"></span>
          </div>
          <div class="writing-chart" data-ins-writing-chart></div>
          <div class="writing-goal" data-ins-writing-goal></div>
          <p class="action-hint" data-ins-writing-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">源贡献</h3>
          <div data-ins-contrib></div>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">按平台分布</h3>
          <div data-ins-platforms></div>
        </div>
      </div>

      <div class="ms-ins2-col">
        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">创作节奏</h3>
          <div class="ms-ins2-dots" data-ins-compose-dots></div>
          <p class="action-hint" data-ins-compose-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">评分分布</h3>
          <div class="ms-ins2-score" data-ins-score></div>
          <p class="action-hint" data-ins-score-note></p>
        </div>

        <div class="ms-ins2-card">
          <h3 class="ms-ins2-card-title">AI 用量</h3>
          <div data-ins-usage></div>
        </div>
      </div>
    </div>

    <div class="ms-ins2-card">
      <h3 class="ms-ins2-card-title">发布归因</h3>
      <div data-ins-attribution></div>
    </div>

    <details class="ms-ins2-card">
      <summary style="cursor:pointer;font-weight:600;font-size:14px">环境健康（运维前提，默认收起）</summary>
      <div class="ms-ins2-health-grid" data-ins-health><p class="action-hint">加载中…</p></div>
    </details>
  `;
  host.appendChild(root);

  let range: InsightRange = parseInsightHash(window.location.hash).range;
  let granularity: StatsGranularity = 'week';
  let loaded = false;
  let dirty = false;
  let sseTimer: ReturnType<typeof setTimeout> | null = null;
  let abortCtrl: AbortController | null = null;
  let attrHandle: { destroy: () => void } | null = null;
  let attrTicket = 0;

  let stats: InsightStatsPayload | null = null;
  let statsErr = '';
  let platforms: InsightPlatformItem[] = [];
  let platErr = '';
  let articles: InsightArticleItem[] = [];
  let mats: InsightMaterialItem[] = [];
  let sources: InsightSourceItem[] = [];
  let sessions: Array<{ slug: string }> = [];
  let jobs: InsightJobItem[] = [];
  let health: InsightHealthPayload | null = null;
  let radar: RadarSnapshot | null = null;
  let writing: WritingStatsPayload | null = null;

  const q = <T extends HTMLElement>(sel: string): T | null => root.querySelector<T>(sel);

  function renderTiles(): void {
    const el = q<HTMLElement>('[data-ins-tiles]');
    if (!el) return;
    const pub = Number(stats?.total_publish ?? 0);
    if (!pub) {
      if (statsErr) {
        el.innerHTML = `<div class="ms-ins2-card" style="grid-column:1/-1"><strong>加载统计数据失败：${escHtml(statsErr)}</strong><button class="btn" type="button" data-ins-retry style="align-self:flex-start">重试</button></div>`;
      } else {
        el.innerHTML = `<div class="ms-ins2-card" style="grid-column:1/-1;text-align:center;align-items:center">
          <strong>发布第一篇后，此处显示漏斗与趋势</strong>
          <p class="action-hint">素材与草稿已在积累，发布后四项指标在此生长。</p>
          <a class="btn btn-primary" href="#publish">去发布中心</a>
        </div>`;
      }
      return;
    }
    const items: Array<[string, string | number]> = [
      ['已发布', pub],
      ['待审', countPendingArticles(articles)],
      ['总阅读', stats?.total_reads ?? 0],
      ['平台数', platforms.length],
    ];
    el.innerHTML = items
      .map(
        ([label, val]) =>
          `<div class="ms-ins2-tile"><div class="ms-ins2-tile-val">${escHtml(String(val))}</div><div class="ms-ins2-tile-lab">${label}</div></div>`,
      )
      .join('');
  }

  function renderRadarRow(c: RadarCandidate): string {
    const r = c.refs ?? {};
    const score = Number(c.score ?? 0);
    const reasons = c.reasons ?? [];
    const kindColor = RADAR_KIND_COLORS[c.kind || ''] || 'var(--ink-2)';
    const safeUrl = safeExternalUrl(r.url);
    const titleHtml = r.material_id
      ? `<a class="ms-ins2-radar-title" href="#material?m=${encodeURIComponent(r.material_id)}">${escHtml(c.title)}</a>`
      : safeUrl
        ? `<a class="ms-ins2-radar-title" href="${escHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">${escHtml(c.title)}</a>`
        : `<span class="ms-ins2-radar-title">${escHtml(c.title)}</span>`;
    const scoreCls = score > 79 ? 'hi' : score > 59 ? 'mid' : 'lo';
    return `<div class="ms-ins2-radar-row">
      <span class="badge" style="color:${kindColor}">${escHtml(c.kind || 'radar')}</span>
      ${titleHtml}
      <span class="dc-bar ${scoreCls}"><i style="width:${Math.min(score, 100)}%"></i></span>
      ${reasons[0] ? `<span class="action-hint">${escHtml(reasons[0])}</span>` : ''}
      ${reasons.length > 1 ? `<details><summary>+${reasons.length - 1}</summary>${escHtml(reasons.slice(1).join('；'))}</details>` : ''}
      ${r.path ? `<code>${escHtml(r.path)}</code>` : ''}
      ${c.excluded ? `<span class="action-hint">≈${Math.round(Number(c.excluded.similarity ?? 0) * 100) / 100} ${escHtml(c.excluded.matched_title || '')}</span>` : ''}
      <div class="ms-ins2-radar-actions">
        <button class="btn btn-sm" type="button" data-ins-qs="${escHtml(c.title)}">⚡ 极速启动</button>
        <button class="btn btn-sm btn-ghost" type="button" data-ins-tray-title="${escHtml(c.title)}" data-ins-tray-mid="${escHtml(r.material_id || '')}" data-ins-tray-kind="${escHtml(c.kind || 'radar')}">🧺 入篮</button>
      </div>
      ${c.ai_angle ? `<em class="ms-ins2-radar-angle">AI 角度：${escHtml(c.ai_angle)}</em>` : ''}
    </div>`;
  }

  function renderRadar(): void {
    const el = q<HTMLElement>('[data-ins-radar-body]');
    if (!el) return;
    if (!radar) {
      el.innerHTML = `<div class="empty">
        <div class="empty-title">尚无选题快照</div>
        <div class="empty-text">可点击「刷新快照」读取最新结果，或复制终端命令 <code>musespiral topic-radar --refresh</code> 立即生成；也可直接从素材库挑选灵感开写。</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">
          <button class="btn btn-primary empty-action" type="button" data-ins-radar-hint>刷新快照 / 复制命令</button>
          <a class="btn" href="#material">去素材库选材</a>
        </div>
      </div>`;
      return;
    }
    const down = radar.inputs?.down_sources ?? [];
    const cands = radar.candidates ?? [];
    const kept = cands.filter((c) => !c.excluded);
    const excluded = cands.filter((c) => Boolean(c.excluded));
    const genAt = String(radar.generated_at || '').replace('T', ' ');
    const head = `<p class="action-hint">${down.length ? `<span style="color:var(--amber,#d97706)">外部腿缺失（${escHtml(down.join('、'))}）</span> · ` : ''}${escHtml(genAt)} · AI 增强 ${radar.ai_enhanced_n ?? 0}${kept.length > 8 ? ` · 前 8 / ${kept.length} 候选（全量见 CLI）` : ''}</p>`;
    const rows = kept.slice(0, 8).map(renderRadarRow).join('');
    const exHtml = excluded.length
      ? `<details style="margin-top:8px"><summary class="action-hint">已写过排除 ${excluded.length} 项（相似度 ≥0.6，点开回看）</summary><div style="display:flex;flex-direction:column;gap:6px;margin-top:6px">${excluded.map(renderRadarRow).join('')}</div></details>`
      : '';
    el.innerHTML = `${head}<div style="display:flex;flex-direction:column;gap:6px">${rows}</div>${exHtml}`;
  }

  function renderFunnel(): void {
    const el = q<HTMLElement>('[data-ins-funnel]');
    if (!el) return;
    const segs = buildIdeaFunnel(mats, articles);
    el.innerHTML = segs
      .map(
        (s, i) =>
          `<a class="ms-ins2-fseg" href="${escHtml(s.href)}" title="${escHtml(s.desc)}">
            <span class="ms-ins2-fnum" style="color:${s.color}">${s.count}</span>
            <span class="ms-ins2-ftext">${s.label}${i ? ` · ←${s.rate}` : ''}</span>
          </a>`,
      )
      .join('');
  }

  function renderTrend(): void {
    const titleEl = q<HTMLElement>('[data-ins-trend-title]');
    const fromEl = q<HTMLElement>('[data-ins-trend-from]');
    const chartEl = q<HTMLElement>('[data-ins-trend]');
    if (titleEl) titleEl.textContent = `发布趋势（近 ${range} 天）`;
    if (fromEl) fromEl.textContent = `${range} 天前`;
    if (!chartEl) return;
    const days = buildPublishTrend(stats, range);
    const max = Math.max(1, ...days.map((d) => d.total));
    chartEl.innerHTML = days
      .map((d) => {
        const h = d.total ? Math.max(8, Math.round((d.total / max) * 100)) : 4;
        const tip = `${d.date} · ${d.total ? `${d.total} 条（发表 ${d.publishes} · 草稿 ${d.drafts}）` : '无记录'}`;
        return `<i${d.total ? ' class="on"' : ''} style="height:${h}%" title="${escHtml(tip)}"></i>`;
      })
      .join('');
  }

  function renderStatsTrend(): void {
    const chartEl = q<HTMLElement>('[data-ins-stats-trend]');
    const noteEl = q<HTMLElement>('[data-ins-stats-note]');
    root.querySelectorAll<HTMLButtonElement>('[data-srange]').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.srange === granularity);
    });
    const buckets = buildStatsBuckets(stats, granularity).slice(-8);
    if (chartEl) chartEl.innerHTML = buildStatsTrendSvg(buckets);
    if (noteEl) {
      if (!buckets.length) {
        noteEl.textContent = '暂无回填数据（发表后自动回采，或点环境健康「回采」）';
      } else {
        const reads = buckets.reduce((s, x) => s + x.reads, 0);
        const zaikan = buckets.reduce((s, x) => s + x.zaikan, 0);
        const shares = buckets.reduce((s, x) => s + x.shares, 0);
        noteEl.textContent = `${granularity === 'month' ? '按月' : '按周'}聚合 · 最近 ${buckets.length} 个${granularity === 'month' ? '月' : '周'} · 阅读 ${reads} / 在看 ${zaikan} / 分享 ${shares}`;
      }
    }
  }

  function renderWriting(): void {
    const chartEl = q<HTMLElement>('[data-ins-writing-chart]');
    const goalEl = q<HTMLElement>('[data-ins-writing-goal]');
    const streakEl = q<HTMLElement>('[data-ins-writing-streak]');
    const noteEl = q<HTMLElement>('[data-ins-writing-note]');
    if (!chartEl) return;
    const daily = writing?.daily ?? [];
    if (!writing || writing.empty || !daily.length) {
      chartEl.innerHTML = `<div class="empty wr-empty"><div class="empty-title">还没有写作记录</div><div class="empty-text">在创作工坊生成第一轮草稿后，这里会按天累计你的字数节奏。</div><a class="btn btn-primary empty-action" href="#compose">去创作工坊</a></div>`;
      if (goalEl) goalEl.innerHTML = '';
      if (streakEl) streakEl.textContent = '';
      if (noteEl) noteEl.textContent = '近 30 天暂无字数增量（无会话/无轮次历史）';
      return;
    }
    chartEl.innerHTML = buildWritingBarsSvg(daily);
    const cur = writing.streak?.current ?? 0;
    const longest = writing.streak?.longest ?? 0;
    if (streakEl) {
      streakEl.textContent = cur ? `🔥 ${cur} 天连续` : `最长 ${longest} 天`;
      streakEl.className = `streak-badge${cur >= 3 ? ' hot' : ''}`;
    }
    const wrote = writing.weekly?.written ?? 0;
    const tgt = writing.weekly?.target ?? 0;
    const pct = writing.weekly?.pct ?? 0;
    if (goalEl) {
      goalEl.innerHTML = `<div class="ms-ins2-bar-row"><span class="ms-ins2-bar-name">本周目标</span><span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${tgt > 0 ? Math.min(100, pct) : 0}%"></span></span><span class="ms-ins2-bar-val">${wrote} / ${tgt} 字${pct >= 100 ? ' ✓' : ''}</span></div>`;
    }
    const sum = daily.reduce((s, d) => s + d.chars_added, 0);
    const activeDays = daily.filter((d) => d.chars_added > 0).length;
    if (noteEl) {
      noteEl.textContent = `近 30 天共 ${sum} 字 · 活跃 ${activeDays} 天 · 历史最长连续 ${longest} 天`;
    }
  }

  function renderContrib(): void {
    const el = q<HTMLElement>('[data-ins-contrib]');
    if (!el) return;
    const rows = buildSourceContrib(mats, sources);
    if (!rows.length) {
      el.innerHTML = '<p class="action-hint">暂无素材（采集后此处见源贡献）</p>';
      return;
    }
    el.innerHTML = rows
      .map(
        (r) =>
          `<a class="ms-ins2-bar-row" href="#sources?src=${encodeURIComponent(r.sourceId)}" title="查看源详情">
            <span class="ms-ins2-bar-name">${escHtml(r.label)}</span>
            <span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${r.pct}%"></span></span>
            <span class="ms-ins2-bar-val">${r.count} 条 · 收藏 ${r.starred}</span>
          </a>`,
      )
      .join('');
  }

  function renderPlatformBars(): void {
    const el = q<HTMLElement>('[data-ins-platforms]');
    if (!el) return;
    if (!platforms.length) {
      el.innerHTML = platErr
        ? `<p class="action-hint">平台列表加载失败：${escHtml(platErr)}</p>`
        : '<p class="action-hint">平台列表为空</p>';
      return;
    }
    const bp = stats?.by_platform ?? {};
    const rows = platforms.map((p) => {
      const g = bp[p.code] ?? {};
      return {
        name: p.name || PLATFORM_NAMES[p.code] || p.code,
        pub: g.publishes ?? 0,
        dft: g.drafts ?? 0,
      };
    });
    const max = Math.max(1, ...rows.map((r) => r.pub));
    el.innerHTML = rows
      .map(
        (r) =>
          `<div class="ms-ins2-bar-row">
            <span class="ms-ins2-bar-name">${escHtml(r.name)}</span>
            <span class="ms-ins2-bar-track"><span class="ms-ins2-bar-fill" style="width:${Math.round((r.pub / max) * 100)}%"></span></span>
            <span class="ms-ins2-bar-val">${r.pub} 篇${r.dft ? ` · 草稿 ${r.dft}` : ''}</span>
          </div>`,
      )
      .join('');
  }

  function renderScoreDist(): void {
    const el = q<HTMLElement>('[data-ins-score]');
    const noteEl = q<HTMLElement>('[data-ins-score-note]');
    if (!el) return;
    const buckets = buildScoreDistribution(mats);
    el.innerHTML = buckets
      .map(
        (b) =>
          `<div class="ms-ins2-sd-col">
            <span class="ms-ins2-sd-bar" style="height:${b.pct}%"></span>
            <span class="ms-ins2-sd-n">${b.count}</span>
            <span class="ms-ins2-sd-l">${b.label}</span>
          </div>`,
      )
      .join('');
    if (noteEl) {
      noteEl.textContent = `评分素材 ${mats.length} 条（radar_signal 整分 / kb text 四维现算；其余类型无分沉底）`;
    }
  }

  function renderAiUsage(): void {
    const el = q<HTMLElement>('[data-ins-usage]');
    if (!el) return;
    const rows = buildAiUsage(jobs);
    if (!rows.length) {
      el.innerHTML = '<p class="action-hint">暂无任务历史</p>';
      return;
    }
    el.innerHTML = rows
      .map(
        (r) =>
          `<div class="ms-ins2-usage-row"><span>${r.label}</span><strong>${r.count} 次</strong></div>`,
      )
      .join('');
  }

  function renderComposeAct(): void {
    const dotsEl = q<HTMLElement>('[data-ins-compose-dots]');
    const noteEl = q<HTMLElement>('[data-ins-compose-note]');
    if (!dotsEl) return;
    const { days, total } = buildComposeActivity(jobs);
    dotsEl.innerHTML = days
      .map(
        (d) =>
          `<i class="ms-ins2-dot${d.count ? ' on' : ''}" title="${escHtml(d.date)}${d.count ? ` · ${d.count} 次再生成` : ' · 无'}"></i>`,
      )
      .join('');
    if (noteEl) {
      noteEl.textContent = `近 30 天再生成 ${total} 次 · 会话 ${sessions.length} 个`;
    }
  }

  function renderHealth(): void {
    const el = q<HTMLElement>('[data-ins-health]');
    if (!el) return;
    if (!health) {
      el.innerHTML = '<div class="ms-ins2-hcard is-warn"><strong>环境健康</strong><span>健康信息不可用</span></div>';
      return;
    }
    const card = (ok: boolean, label: string, detail: string, fix = ''): string =>
      `<div class="ms-ins2-hcard ${ok ? 'is-ok' : 'is-warn'}">
        <div><strong>${ok ? '✓' : '⚠'} ${label}</strong>${detail ? ` <span class="action-hint">${escHtml(detail)}</span>` : ''}</div>
        ${!ok && fix ? `<code class="ms-ins2-fix">$ ${escHtml(fix)}</code>` : ''}
      </div>`;

    const c = health.credentials ?? {};
    const a = health.ai ?? {};
    const im = health.imagehost ?? {};
    const ck = health.cookies ?? {};
    const j = health.jobs ?? {};
    const cards = [
      card(Boolean(c.configured), '凭证', `${c.accounts ?? 0} 账号`, 'musespiral config set …'),
      card(Boolean(a.configured), 'AI', a.model || '', 'musespiral ai config …'),
      card(Boolean(im.default), '图床', (im.hosts ?? []).join('、'), 'musespiral imagehost config …'),
      card((j.queued ?? 0) < 10, '任务', `排队 ${j.queued ?? 0} / 运行 ${j.running ?? 0}`),
      card((health.disk_free_gb ?? 0) >= 5, '磁盘', `${health.disk_free_gb ?? '—'} GB`),
      ...COOKIE_PLATFORMS.map(([code, name]) =>
        card(Boolean(ck[code]), name, '', 'musespiral upload login …'),
      ),
      `<div class="ms-ins2-hcard is-ok"><div style="display:flex;align-items:center;justify-content:space-between"><strong>数据回采</strong><button class="btn btn-sm" type="button" data-ins-sync-stats>回采</button></div></div>`,
    ];
    el.innerHTML = cards.join('');
  }

  function mountAttribution(): void {
    const attrHost = q<HTMLElement>('[data-ins-attribution]');
    if (!attrHost) return;
    if (attrHandle) {
      attrHandle.destroy();
      attrHandle = null;
    }
    const ticket = ++attrTicket;
    void viewRegistry
      .loadD1Panels()
      .then((p) => p.loadAttributionPanel())
      .then((mod) => {
        if (ticket !== attrTicket || !attrHost.isConnected) return;
        attrHandle = mod.mountAttributionPanel(attrHost, { days: range });
      })
      .catch((err) => {
        if (attrHost.isConnected) {
          attrHost.innerHTML = `<p class="action-hint">归因面板装载失败：${escHtml(err instanceof Error ? err.message : String(err))}</p>`;
        }
      });
  }

  function renderAll(): void {
    root.querySelectorAll<HTMLButtonElement>('[data-irange]').forEach((b) => {
      b.classList.toggle('is-active', Number(b.dataset.irange) === range);
    });
    renderTiles();
    renderRadar();
    renderFunnel();
    renderTrend();
    renderStatsTrend();
    renderWriting();
    renderContrib();
    renderPlatformBars();
    renderScoreDist();
    renderAiUsage();
    renderComposeAct();
    renderHealth();
  }

  async function refresh(force = true): Promise<void> {
    if (loaded && !force && !dirty) {
      renderAll();
      return;
    }
    dirty = false;
    abortCtrl?.abort();
    abortCtrl = new AbortController();
    const signal = abortCtrl.signal;

    const results = await Promise.allSettled([
      api.getStats({ signal }),
      api.getPlatforms({ signal }),
      api.getArticles(readRootParam(), { signal }),
      api.getSlimMaterials(200, 'recent', { signal }),
      api.getSources({ signal }),
      api.getComposeSessions({ signal }),
      api.getJobs({ signal }),
      api.getHealth({ signal }),
      api.getRadar({ signal }),
      api.getWritingStats({ signal }),
    ]);

    if (signal.aborted) return;

    if (results[0].status === 'fulfilled') {
      stats = results[0].value;
      statsErr = '';
    } else {
      stats = null;
      statsErr = results[0].reason instanceof Error ? results[0].reason.message : String(results[0].reason);
    }
    if (results[1].status === 'fulfilled') {
      platforms = results[1].value;
      platErr = '';
    } else {
      platforms = [];
      platErr = results[1].reason instanceof Error ? results[1].reason.message : String(results[1].reason);
    }
    articles = results[2].status === 'fulfilled' ? results[2].value : [];
    mats = results[3].status === 'fulfilled' ? results[3].value : [];
    sources = results[4].status === 'fulfilled' ? results[4].value : [];
    sessions = results[5].status === 'fulfilled' ? results[5].value : [];
    jobs = results[6].status === 'fulfilled' ? results[6].value : [];
    health = results[7].status === 'fulfilled' ? results[7].value : null;
    radar = results[8].status === 'fulfilled' ? results[8].value : null;
    writing = results[9].status === 'fulfilled' ? results[9].value : null;

    loaded = true;
    renderAll();
    mountAttribution();
    const cHost = q<HTMLElement>('[data-ins-constraints-host]');
    if (cHost) {
      void import('../insight_feedback_loop')
        .then((m) => m.mountActiveConstraintsList(cHost))
        .catch(() => {});
    }
  }

  const onClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement;

    const rangeBtn = target.closest<HTMLButtonElement>('[data-irange]');
    if (rangeBtn) {
      range = Number(rangeBtn.dataset.irange) === 90 ? 90 : 30;
      const hash = buildInsightHash(range);
      if (window.location.hash !== hash) window.history.replaceState(null, '', hash);
      renderAll();
      mountAttribution();
      return;
    }

    const srangeBtn = target.closest<HTMLButtonElement>('[data-srange]');
    if (srangeBtn) {
      granularity = srangeBtn.dataset.srange === 'month' ? 'month' : 'week';
      renderStatsTrend();
      return;
    }

    if (target.closest('[data-ins-radar-hint]')) {
      void api
        .getRadar()
        .then((snap) => {
          if (snap) {
            radar = snap;
            renderRadar();
            showToast('已刷新选题雷达快照', 'ok');
          } else {
            const cmd = 'musespiral topic-radar --refresh';
            if (navigator.clipboard?.writeText) {
              void navigator.clipboard.writeText(cmd).catch(() => {});
            }
            showToast(`尚无快照，已复制命令：${cmd}（可在终端运行或等周一 08:20 自动生成）`, 'info');
          }
        })
        .catch(() => showToast('请运行 musespiral topic-radar --refresh 生成选题快照', 'info'));
      return;
    }

    if (target.closest('[data-ins-fb-btn]')) {
      const panel = q<HTMLElement>('[data-ins-fb-panel]');
      if (!panel) return;
      panel.hidden = !panel.hidden;
      if (!panel.hidden) {
        void loadFeedbackPanel()
          .then((m) =>
            m.mountFeedbackPanel(panel, {
              onImported: () => {
                void api.getRadar().then((snap) => {
                  radar = snap;
                  renderRadar();
                });
              },
            }),
          )
          .catch((err) => showToast(`加载受众反馈模块失败：${err instanceof Error ? err.message : String(err)}`, 'err'));
      }
      return;
    }

    const qsBtn = target.closest<HTMLButtonElement>('[data-ins-qs]');
    if (qsBtn) {
      const title = qsBtn.dataset.insQs || '';
      if (title) void openQuickstartModal(api, title);
      return;
    }

    const trayBtn = target.closest<HTMLButtonElement>('[data-ins-tray-title]');
    if (trayBtn) {
      const title = (trayBtn.dataset.insTrayTitle || '').trim();
      if (!title) return;
      const mid = (trayBtn.dataset.insTrayMid || '').trim();
      const kind = (trayBtn.dataset.insTrayKind || 'radar').trim();
      const res = stagingTray.add({
        id: mid ? `radar:${mid}` : `radar:${title}`,
        kind: 'material',
        title,
        subtitle: `选题雷达 · ${kind}`,
        ref: mid ? { materialId: mid } : { source: 'topic_radar' },
      });
      showToast(
        res.truncated
          ? '创作篮已满（最多 50 条），最旧一条已移出'
          : res.replaced
            ? '创作篮里已有该选题，已刷新条目'
            : '已加入创作篮',
        res.truncated ? 'info' : 'ok',
      );
      return;
    }

    if (target.closest('[data-ins-retry]')) {
      void refresh(true);
      return;
    }

    const syncBtn = target.closest<HTMLButtonElement>('[data-ins-sync-stats]');
    if (syncBtn) {
      syncBtn.disabled = true;
      void api
        .syncStats()
        .then(() => {
          showToast('已提交数据回采任务（进度见右上任务中心）', 'ok');
          return refresh(true);
        })
        .catch((err) => showToast(`回采失败：${err instanceof Error ? err.message : String(err)}`, 'err'))
        .finally(() => {
          syncBtn.disabled = false;
        });
    }
  };

  const scheduleRefresh = (): void => {
    if (host.hidden) {
      dirty = true;
      return;
    }
    if (sseTimer) clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      sseTimer = null;
      void refresh(true);
    }, 300);
  };

  const onInsightChanged = (): void => scheduleRefresh();
  const onHashChange = (): void => {
    if (/[?&]legacy_insight=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
    }
  };
  const onViewEnter = (ev: Event): void => {
    if (/[?&]legacy_insight=(1|true)\b/i.test(window.location.hash)) {
      controller.destroy();
      return;
    }
    const detail = (ev as CustomEvent<{ view?: string }>).detail;
    if (detail?.view === 'insight') {
      range = parseInsightHash(window.location.hash).range;
      if (dirty || !loaded) void refresh(true);
      else renderAll();
    }
  };

  const unsubSse = sse.on('job.done', (data) => {
    const nested = data?.job && typeof data.job === 'object' ? (data.job as { kind?: string }) : null;
    const kind = String((data as { kind?: string } | null)?.kind ?? nested?.kind ?? '');
    if (!kind || SSE_INSIGHT_KINDS.has(kind)) {
      scheduleRefresh();
    }
  });

  root.addEventListener('click', onClick);
  window.addEventListener('ms:insight-changed', onInsightChanged);
  window.addEventListener('hashchange', onHashChange);
  window.addEventListener('ms:view-enter', onViewEnter);

  const controller: InsightViewController = {
    refresh,
    destroy() {
      abortCtrl?.abort();
      if (sseTimer) clearTimeout(sseTimer);
      if (attrHandle) {
        attrHandle.destroy();
        attrHandle = null;
      }
      unsubSse();
      root.removeEventListener('click', onClick);
      window.removeEventListener('ms:insight-changed', onInsightChanged);
      window.removeEventListener('hashchange', onHashChange);
      window.removeEventListener('ms:view-enter', onViewEnter);
      root.remove();
      for (const el of legacyHidden) {
        el.classList.remove('ms-ins2-legacy-hidden');
      }
      if (activeController === controller) {
        activeController = null;
      }
    },
  };

  activeController = controller;
  void refresh(true);
  return controller;
}

export default mountInsightView;
